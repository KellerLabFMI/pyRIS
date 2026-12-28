"""SpikeGLX: Neuropixels probes and the inputs of an NI board or a OneBox. Each file of samples (.bin) has its settings in a .meta file. They have signals and no images.

  run_g0_t0.imec0.ap.bin      the spikes of probe 0, 16 bits for each electrode, then the sync input (SY)
  run_g0_t0.imec0.lf.bin      its slow signals
  run_g0_t0.nidq.bin          NI board: analog channels, then digital lines
  run_g0_t0.obx0.obx.bin      OneBox: the same

All files of a run are one recording, also those in the folders of the probes (run_g0_imec0) and of other triggers (t1, t2, ...). What one step of the numbers is, is in the
.meta file, as the makers describe it (billkarsh.github.io/SpikeGLX, "Metadata"). Files that were compressed (.cbin) are not read.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from .other import File
from .pieces import MOST_TO_SEARCH, Piece, Pieces, changes_in, lines_of, raw

NAME = re.compile(r"(?P<run>.+?)(?:_g(?P<gate>\d+))?(?:_t(?P<trigger>\d+|cat))?\.(?P<device>nidq|imec\d*|obx\d+)(?:\.(?P<band>ap|lf|obx))?\.(?:meta|bin)", re.I)
PROBE = re.compile(r"_imec\d+$")  # folder of one probe
KINDS = {"ap": "spikes", "lf": "LFP"}
TEN_BITS = 512  # the largest number of a probe of the first generation, which has a gain for each electrode
MOST_BYTES = 1 << 24  # of a .meta file


def key_of(name: str) -> str | None:
    """The run and its gate, the same for all files of a recording. None: it is not called as SpikeGLX does."""
    m = NAME.fullmatch(name)
    return f"{m['run']}_g{m['gate']}" if m and m["gate"] else m["run"] if m else None


def _order(path: Path) -> tuple:
    """The spikes of the first probe come first, the NI board last."""
    m = NAME.fullmatch(path.name)
    device = m["device"].lower()
    return not device.startswith("imec"), device, (m["band"] or "").lower(), int(m["trigger"]) if (m["trigger"] or "").isdecimal() else -1


def _metas(path) -> list[Path]:
    """All .meta files of the recording: in this folder, in those of its probes, and in the one above a probe."""
    path, key = Path(path), key_of(Path(path).name)
    if key is None:
        return [path]
    top = path.parent.parent if PROBE.search(path.parent.name) and path.parent.name.startswith(key) else path.parent
    folders = [top, *(f for f in sorted(top.glob("*_imec*")) if f.is_dir() and f.name.startswith(key))] if top.is_dir() else [path.parent]
    found = [p for f in dict.fromkeys((path.parent, *folders)) for p in f.glob("*.meta") if key_of(p.name) == key]
    return sorted(dict.fromkeys(found), key=_order) or [path]


def main_in(folder, name: str, names, stop=None) -> Path:
    """The file that stands for the whole recording."""
    return _metas(Path(folder) / name)[0]


def files_of(path) -> list[Path]:
    return [p for meta in _metas(path) for p in (meta, meta.with_suffix(".bin")) if p.exists()]


def read_meta(path) -> dict[str, str]:
    path = Path(path)
    if path.stat().st_size > MOST_BYTES:
        raise ValueError(f"{path.name} is not a file of SpikeGLX.")
    out = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        key, is_one, value = line.partition("=")
        if is_one:
            out[key.strip().removeprefix("~")] = value.strip()
    if "nSavedChans" not in out or "typeThis" not in out:
        raise ValueError(f"{path.name} is not a file of SpikeGLX.")
    return out


def _saved(meta: dict) -> np.ndarray:
    """The numbers of the channels that were saved, of all that were measured."""
    n, text = int(meta["nSavedChans"]), meta.get("snsSaveChanSubset", "all")
    if text.lower() == "all":
        return np.arange(n)
    out = []
    for part in text.split(","):
        a, _, b = part.partition(":")
        if int(b or a) - int(a) > 1_000_000:
            raise ValueError("it has too many channels")
        out += range(int(a), int(b or a) + 1)
    return np.array(out)


def _names(meta: dict, n: int) -> list[str]:
    """In the map all measured channels have a name, or only the saved ones: files were written both ways."""
    named = re.findall(r"\(([^();]+);(\d+):\d+\)", meta.get("snsChanMap", ""))
    if len(named) == n:
        return [name for name, _ in named]
    saved = _saved(meta)
    return [named[k][0] for k in saved] if len(saved) == n and len(named) > saved.max(initial=0) else [f"channel {k + 1}" for k in range(n)]


def _gains(meta: dict, band: str, probe: int) -> np.ndarray:
    """Of the electrodes that were saved (probe of them)."""
    if (one := meta.get("imChan0apGain" if band == "ap" else "imChan0lfGain")) and float(one) > 0:
        return np.full(probe, float(one))
    kind = int(meta.get("imDatPrb_type", 0))
    table = re.findall(r"\(([^()]*)\)", meta.get("imroTbl", ""))[1:]  # the first one is about the probe
    rows = [t.split() for t in table]
    if rows and min(map(len, rows)) >= 5 and int(meta.get("imMaxInt", TEN_BITS)) == TEN_BITS:  # number, bank, reference, gain of the spikes, of the LFP
        gains = np.array([float(r[3 if band == "ap" else 4]) for r in rows])
        electrodes = _saved(meta)[:probe]
        first = int(meta.get("acqApLfSy", "0,0,0").split(",")[0]) if band == "lf" else 0
        electrodes = electrodes - first if first and len(electrodes) and electrodes.min() >= first else electrodes
        if electrodes.max(initial=0) < len(gains):
            return gains[electrodes]
    if kind in (21, 24):
        return np.full(probe, 80.0)
    if kind in (2003, 2004, 2013, 2014, 2020, 2021):
        return np.full(probe, 100.0)
    raise ValueError("it does not say the gain of its probe")


class Stream:
    """What a .meta file says."""

    def __init__(self, path):
        self.path, meta = Path(path), read_meta(path)
        try:
            self._read(meta)
        except (KeyError, IndexError, ValueError, ZeroDivisionError) as error:
            raise ValueError(f"{self.path.name} cannot be read: {type(error).__name__} {error}") from None

    def _read(self, meta: dict) -> None:
        m = NAME.fullmatch(self.path.name)
        what, n = meta["typeThis"].lower(), int(meta["nSavedChans"])
        if not 0 < n < 20_000:
            raise ValueError(f"it says that it has {n} channels")
        self.count, names = n, _names(meta, n)
        self.device = m["device"] if m else what
        self.band = (m["band"] or "").lower() if m else ""
        self.digital, self.electrodes = 0, 0
        if what == "imec":
            ap, lf, sync = map(int, meta["snsApLfSy"].split(","))
            self.band = self.band or ("ap" if ap else "lf")
            self.rate, self.electrodes = float(meta["imSampRate"]), ap + lf
            step = float(meta["imAiRangeMax"]) / int(meta.get("imMaxInt", TEN_BITS)) * 1e6
            gains = np.concatenate([_gains(meta, "ap", ap) if ap else np.zeros(0), _gains(meta, "lf", lf) if lf else np.zeros(0)])
            self.per_bit, units, self.digital = np.r_[step / gains, np.ones(sync)], ["uV"] * (ap + lf), sync
        elif what == "nidq":
            mn, ma, xa, self.digital = map(int, meta["snsMnMaXaDw"].split(","))
            self.rate = float(meta["niSampRate"])
            step = float(meta["niAiRangeMax"]) / int(meta.get("niMaxInt", 32768))
            gains = np.r_[np.full(mn, float(meta.get("niMNGain", 1))), np.full(ma, float(meta.get("niMAGain", 1))), np.ones(xa)]
            self.per_bit, units = np.r_[step / gains, np.ones(self.digital)], ["V"] * (mn + ma + xa)
        elif what == "obx":
            xa, dw, sync = map(int, meta["snsXaDwSy"].split(","))
            self.rate, self.digital = float(meta["obSampRate"]), dw + sync
            self.per_bit, units = np.r_[np.full(xa, float(meta["obAiRangeMax"]) / int(meta["obMaxInt"])), np.ones(dw + sync)], ["V"] * xa
        else:
            raise ValueError(f"it is of an unknown device, {what}")
        if len(self.per_bit) != n or self.rate <= 0:
            raise ValueError("its numbers of channels contradict each other")
        self.channels = list(zip(names, [*units, *["bits"] * self.digital]))
        # the pieces of a run have the same clock; the first sample of the whole run is not said, so the times count from the first file
        self.first = float(meta.get("firstSample", 0)) / self.rate
        self.samples, self.read = raw(self.path.with_suffix(".bin"), n)
        self.what = f"probe {self.device[4:]}".strip() if self.device.lower().startswith("imec") else "OneBox" if what == "obx" else "NI board"
        self.lines = _lines(meta.get("niXDChans1", "")) if what == "nidq" else []


def _lines(text: str) -> list[int]:
    out = []
    for part in filter(None, text.replace(" ", "").split(",")):
        a, _, b = part.partition(":")
        if a.isdecimal() and (not b or b.isdecimal()) and int(b or a) - int(a) < 64:
            out += range(int(a), int(b or a) + 1)
    return out


def _rows(streams: list[Stream], starts: list[float]) -> list:
    """The digital lines that changed: 16 in each number. Those that nothing was at stay out."""
    s = streams[0]
    if not s.digital:
        return []
    out = []
    parts = [(one.samples, start, lambda a, b, one=one: one.read(a, b)[:, one.count - one.digital:]) for one, start in zip(streams, starts)]
    for (bit, column), (at, high) in changes_in(parts, s.rate).items():
        k = 16 * column + bit
        name = f"line {s.lines[k]}" if k < len(s.lines) else "sync" + f" {column + 1}" * (s.digital > 1) if s.what.startswith("probe") and bit == 6 else f"bit {k}"
        out.append(lines_of(f"{s.what}, {name}", at, high))
    return out


class Run(Pieces):
    def __init__(self, streams: list[Stream], starts: list[float], words: str):
        s, self._streams, self._begin = streams[0], streams, starts
        label = " ".join(filter(None, (s.what[:1].upper() + s.what[1:], KINDS.get(s.band))))
        self.searched = False  # for the digital lines
        super().__init__(s.path.with_suffix(".bin"), label, s.channels, s.per_bit, s.rate, [Piece(one.samples, at, one.read) for one, at in zip(streams, starts)],
                         electrodes=range(s.electrodes), words=words)

    def events(self, places) -> list:
        return _rows(self._streams, self._begin) if self.searched else []

    @property
    def size(self) -> int:
        return sum(s.path.with_suffix(".bin").stat().st_size for s in self._streams)


def open_file(path) -> File:
    if not Path(path).with_suffix(".bin").exists():
        packed = Path(path).with_suffix(".cbin").exists()
        raise ValueError(f"{Path(path).with_suffix('.bin').name} is not beside it." + " Its samples are compressed (.cbin), which cannot be read: unpack them with mtscomp." * packed)
    Stream(path)
    return File(path).ready()


def signals_of(path, zero: float = 0.0) -> tuple[list, list[str]]:
    """zero: time of the first image. There are none."""
    groups, problems = {}, []
    for meta in _metas(path):
        try:
            one = Stream(meta)
            groups.setdefault((one.device, one.band, one.count, one.rate, tuple(one.channels)), []).append(one)
        except (OSError, ValueError) as error:
            problems.append(f"{meta.name}: {error}")
    out = []
    for streams in groups.values():
        begin = streams[0].first
        starts = [s.first - begin for s in streams]
        if any(b - a < s.samples / s.rate - 0.5 / s.rate for a, b, s in zip(starts, starts[1:], streams)):  # they overlap: the numbers are not of one clock
            starts = np.cumsum([0, *(s.samples / s.rate for s in streams[:-1])]).tolist()
            problems.append(f"{streams[0].path.name}: the times between its triggers are not known, its parts follow each other")
        try:
            out.append(Run(streams, starts, "Times from the first sample of each device: they began together, to some ms" if len(groups) > 1 else "Times from the first sample"))
        except ValueError as error:
            problems.append(str(error))
    for run in out:  # the sync input of a probe is in both of its files, and the one of the local field potentials is much smaller
        of = run._streams[0]
        if of.band == "lf" or not of.digital:
            continue
        both = [run, *(o for o in out if o._streams[0].device == of.device and o._streams[0].band == "lf")]
        if small := next((o for o in both if o.size <= MOST_TO_SEARCH), None):
            small.searched = True
        else:
            problems.append(f"{of.what}: its files are too large to look through for the changes of the digital lines, which are shown as a signal only")
    return out, problems
