"""The photons of a recording in an NWB file: the .ptu files that pyRIS wrote (twophoton/flim/ptu.py) as PhotonArrivals, and what was made of them as LifetimeDecays.

A .ptu file is a head and a list of records of 32 bits: photons, markers, and overflows of the counter of the laser pulses. Here each photon and marker is a row with
its whole number of pulses, and only what is not in these rows is kept beside them, in general/pyris/originals/<name>:

    head, tail       the bytes before and after the records
    overflow         the records of the overflows, as they are
    overflow_after   for each of them the events since the one before (or since the beginning)

With that the .ptu comes out again byte for byte. A file INSIDE an NWB file has a path like S1-T5.nwb/S1-T5_photons.ptu: ptu.read_header and ptu.read_records take it.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .. import foreign
from ..twophoton.flim import ptu
from ..twophoton.flim.records import CHANNELS, OVERFLOW, SPECIAL, WRAP, Decoder, Lines, raster_of
from . import types

KEPT = "photons"  # how an original is kept, see combine.py
AT_ONCE = 1 << 21  # records
CHUNK = 1 << 17  # events
OVER = SPECIAL >> 25 | OVERFLOW  # the first 7 bits of an overflow
MARKER = SPECIAL >> 25  # a source from here on is a marker
COLUMNS = ("laser_pulse", "arrival_step", "source")


def is_ours(path) -> bool:
    """Photons that pyRIS has recorded. Those of other programs are kept as they are."""
    try:
        tags, _ = ptu.read_header(path)
        details = json.loads(tags[ptu.DETAILS])
        return tags.get("TTResultFormat_BitsPerRecord") == 32 and {"unit", "inputs", "scan", "digitizer", "channels", "line_offset", "shift_us"} <= details.keys()
    except (OSError, ValueError, KeyError, AttributeError):
        return False


def _empty(dtype):
    from hdmf.backends.hdf5.h5_utils import H5DataIO
    return H5DataIO(shape=(0,), maxshape=(None,), dtype=np.dtype(dtype), chunks=(CHUNK,), compression="gzip", compression_opts=1, shuffle=True)


def container(name: str, path):
    """PhotonArrivals without its events: `fill` puts them in."""
    from ..twophoton.flim.offline import plan_of
    tags, _ = ptu.read_header(path)
    d = json.loads(tags[ptu.DETAILS])
    unit, plan = d["unit"], plan_of(d)
    r = raster_of(plan, d["digitizer"], d["line_offset"], {"shift_us": d["shift_us"]})
    used = [(k, int(n)) for k, n in enumerate(d["inputs"]) if n is not None]
    markers = [(1 << int(unit[k]) - 1, words) for k, words in (("line_marker", "line"), ("frame_marker", "frame"), ("lens_marker", "lens")) if unit.get(k)]
    scan = {"pixels": plan.shape[1], "lines": plan.shape[0], "line_rate_hz": plan.line_rate_hz, "first_pixel_us": r.delay_us, "pixel_us": r.pixel_us, "full_width": r.width,
            "first_column": r.x0, "both_directions": True, "lines_per_scan": plan.swept_lines, "line_average": plan.line_average, "layers": plan.layers,
            "dark_scans": int(d.get("dark_frames", 0)), "pieces": d.get("segments") or []}
    return types()["PhotonArrivals"](
        name=name, description="Every photon of the recording and the marker pulses of the scanner, also from the time before the first and after the last image",
        starting_time=float("nan"), laser_rate_hz=float(unit["sync_hz"]), laser_divider=int(unit["divider"]), unit_model=str(tags.get("HW_Type", "")),
        unit_serial=str(tags.get("HW_SerialNo", "")), scan=json.dumps(scan),
        laser_pulse=_empty("<i8"), laser_pulse__resolution=float(tags["MeasDesc_GlobalResolution"]), arrival_step=_empty("<u2"),
        arrival_step__resolution=float(tags["MeasDesc_Resolution"]), source=_empty("u1"),
        detector_inputs=np.array([n for _, n in used], np.uint8), detector_names=[str(d["channels"][k]) for k, _ in used],
        marker_bits=np.array([bit for bit, _ in markers], np.uint8), marker_names=[words for _, words in markers])


# ------------------------------------------------------------------ in
class _First:
    """Finds the laser pulse at which the first image that was saved begins, from the pulses of the lines."""

    LINES = 24  # pulses that show how far apart they are

    def __init__(self, details: dict):
        from ..twophoton.flim.offline import plan_of
        pieces = details.get("segments")
        self.line = None if not pieces else (int(details.get("dark_frames", 0)) + pieces[0][0]) * plan_of(details).swept_lines
        self.bit, self.pulse = 1 << int(details["unit"]["line_marker"]) - 1, None
        self._lines, self._waiting = None, np.zeros(0, np.int64)

    def feed(self, block) -> None:
        if self.line is None or self.pulse is not None:
            return
        at = np.concatenate([self._waiting, block.marker[(block.bits & self.bit) != 0]])
        if self._lines is None:
            if len(at) < self.LINES:
                self._waiting = at
                return
            self._lines, self._waiting = Lines(float(np.median(np.diff(at)))), self._waiting[:0]
        number = self._lines.feed(at)
        there = np.flatnonzero(number >= self.line)
        if len(there):  # its own pulse may be missing
            k = there[0]
            self.pulse = float(at[k] - (number[k] - self.line) * self._lines.per_line)


def fill(path, series, kept, first_s: float | None, wait=lambda: None) -> None:
    """The events of the file into the datasets of PhotonArrivals, and the rest of it into the group `kept`. first_s: when the first image began, None: not known."""
    _, at = ptu.read_header(path)
    decoder, first = Decoder(), _First(ptu.details_of(path))
    more = {"chunks": (CHUNK,), "maxshape": (None,), "compression": "gzip", "shuffle": True}
    over, after = (kept.create_dataset(name, (0,), "<u4", **more) for name in ("overflow", "overflow_after"))
    since = done = 0  # events since the last overflow; bytes of records
    waiting: list = []  # whole chunks are written: a part of one would be compressed again and again

    def put(columns):
        n = len(series["source"])
        for name, values in zip(COLUMNS, columns):
            series[name].resize((n + len(values),))
            series[name][n:] = values
    for records in ptu.read_records(path, AT_ONCE):
        wait()
        base, done = decoder.base, done + records.nbytes
        block = decoder.feed(records)
        first.feed(block)
        source = (records >> 25).astype(np.uint8)
        turns = source == OVER
        where = np.flatnonzero(turns)
        count = (records & (WRAP - 1)).astype(np.int64)
        pulse = (base + WRAP * np.cumsum(np.where(turns, np.maximum(count, 1), 0)) + count)[~turns]
        waiting.append((pulse, (records >> 10 & (CHANNELS - 1)).astype(np.uint16)[~turns], source[~turns]))
        before = where - np.arange(len(where))  # events in this piece before each overflow
        if len(where):
            steps = np.diff(before, prepend=0)
            steps[0] += since
            for data, values in ((over, records[where]), (after, steps)):
                n = len(data)
                data.resize((n + len(values),))
                data[n:] = values
        since = len(source) - len(where) - int(before[-1]) if len(where) else since + len(source)
        have = sum(len(w[2]) for w in waiting)
        if have >= CHUNK:
            whole = [np.concatenate(c) for c in zip(*waiting)]
            cut = have // CHUNK * CHUNK
            put([c[:cut] for c in whole])
            waiting = [tuple(c[cut:] for c in whole)]
    if waiting:
        put([np.concatenate(c) for c in zip(*waiting)])
    with open(path, "rb") as f:
        head = f.read(at)
        f.seek(at + done)
        tail = f.read()
    for name, data in (("head", head), ("tail", tail)):
        kept.create_dataset(name, data=np.frombuffer(data, np.uint8))
    if first_s is not None and first.pulse is not None:
        series.attrs["starting_time"] = first_s - first.pulse * float(series["laser_pulse"].attrs["resolution"])


# ------------------------------------------------------------------ out
def records(series, kept, wait=lambda: None):
    """Pieces of the records as the unit gave them."""
    n = len(series["source"])
    over, before = kept["overflow"][()], np.cumsum(kept["overflow_after"][()], dtype=np.int64)
    for a in range(0, max(n, 1), AT_ONCE):
        wait()
        b = min(n, a + AT_ONCE)
        pulse, step, source = (series[name][a:b] for name in COLUMNS)
        events = source.astype(np.uint32) << 25 | step.astype(np.uint32) << 10 | (pulse % WRAP).astype(np.uint32)
        i, j = np.searchsorted(before, a), np.searchsorted(before, b) if b < n else len(before)
        out = np.insert(events, before[i:j] - a, over[i:j]).astype("<u4")
        if len(out):
            yield out


def pieces(f, kept, wait=lambda: None):
    """The bytes of the .ptu file."""
    yield kept["head"][()].tobytes()
    for some in records(f[kept.attrs["numbers"]], kept, wait):
        yield some.tobytes()
    yield kept["tail"][()].tobytes()


class Inside:
    """A .ptu file in an NWB file."""

    def __init__(self, path):
        path = Path(path)
        self._f = foreign.open_h5(path.parent)
        try:
            self.kept = self._f[f"general/pyris/originals/{path.name}"]
            self.series = self._f[self.kept.attrs["numbers"]]
        except KeyError:
            self._f.close()
            raise FileNotFoundError(2, "There are no photons with this name", str(path)) from None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self._f.close()

    @property
    def count(self) -> int:
        return len(self.series["source"]) + len(self.kept["overflow"])


def first_in(nwb) -> Path | None:
    """The path of the photons (of the first board) in a file that pyRIS made of a recording. None: it has none, or was not made by pyRIS."""
    try:
        with foreign.open_h5(nwb) as f:
            names = sorted((n for n, g in f["general/pyris/originals"].items() if g.attrs.get("kept") == KEPT), key=lambda n: (len(n), n))
    except (OSError, KeyError, ValueError):
        return None
    return Path(nwb) / names[0] if names else None
