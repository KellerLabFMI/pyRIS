"""The EEG of people: a file of any common amplifier as a Source for the data viewer, and what is usually done with it. No Qt.

    eeg = Eeg("sub-01_task-motor_eeg.vhdr")
    eeg.markers                    # {name: s from its first sample}; those of the scanner too
    eeg.positions                  # {electrode: x, y, z in mm}, empty if the file and its folder do not say them
    eeg.clean(volume_s=pulses, heart=True)       # replaces the values in memory, never the file

Artefact of the scanner: the mean of the volumes around it is taken off each volume (Allen et al. 2000, NeuroImage 12:230), then the signals are kept at
RATE_CLEAN. This needs a sampling rate of some kHz, and an amplifier that runs with the clock of the scanner. Artefact of the heartbeat: the same with the beats
around each beat (Allen et al. 1998, NeuroImage 8:229). It is never taken out completely.

Values are µV, other channels have their own unit.
"""

from __future__ import annotations

import csv
import json
import re
import threading
from pathlib import Path, PureWindowsPath

import numpy as np
from scipy import ndimage, signal

from .. import foreign
from ..ephys.trace import Source
from ..resources import free_memory
from ..stim.rows import Row
from . import library

READERS = {".vhdr": "brainvision", ".ahdr": "brainvision", ".edf": "edf", ".bdf": "bdf", ".gdf": "gdf", ".set": "eeglab", ".cnt": "cnt", ".fif": "fif", ".nxe": "eximia",
           ".lay": "persyst", ".eeg": "nihon", ".mff": "egi"}
BANDS = {"Delta": (1.0, 4.0), "Theta": (4.0, 8.0), "Alpha": (8.0, 13.0), "Beta": (13.0, 30.0), "Gamma": (30.0, 45.0)}
KEPT = ("eeg", "eog", "ecg", "emg", "misc", "stim", "bio", "resp", "gsr", "temperature", "seeg", "ecog", "dbs", "ref_meg")
NO_EEG_UV = 1e5  # no electrode on a head changes by a tenth of a volt
AT_FIRST = 12
AROUND_VOLUMES, AROUND_BEATS = 25, 21  # so many are averaged for the artefact of one
RATE_CLEAN = 250.0  # Hz, after the artefact of the scanner is out
CLEAN_BELOW = 70.0  # Hz: above it, what is left of that artefact is larger than the EEG
BEAT_S = 0.21  # the artefact in the EEG comes so much later than the beat in the ECG
STEP_S = 0.1  # of the power of a band
HEART = re.compile(r"^(ecg|ekg|heart|cardio)", re.I)
OTHERS = re.compile(r"^(v?eog|heog|emg|resp|gsr|erg|plet|temp$|aux|trig|status|photo)", re.I)


def check(path) -> None:
    """ValueError if this is no such file. Reads only its beginning."""
    path = Path(path)
    if path.suffix.lower() == ".eeg" and path.with_suffix(".vhdr").exists():
        raise ValueError(f"{path.name} holds only the values. Open {path.with_suffix('.vhdr').name}.")
    _raw(path)


def _named(path: Path) -> None:
    """ValueError if the head of a BrainVision file names values or markers that are not beside it."""
    data = path.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    for line in text.split("\n"):
        key, *name = re.split("[=:]", line, maxsplit=1)  # as the configparser of Python, with which MNE reads it
        if key.strip().lower() in ("datafile", "markerfile") and name and (name := name[0].strip()):
            foreign.beside(path, name)


_parts = threading.local()  # .read: the parts of the .fif that this thread opens


def _only_beside() -> None:
    """MNE opens the files that a .set or .fif names, wherever they are. From here on it gets only names of files beside them.
    These are inner functions of MNE: if a new version has others, no such file is opened, and tests/test_foreign.py says so."""
    from mne.io.eeglab import eeglab
    from mne.io.fiff import raw
    values, following = eeglab._check_eeglab_fname, raw._get_next_fname
    if getattr(values, "beside", False):
        return

    def values_beside(fname, dataname):
        if str(dataname) == str(fname):  # they are in the .set itself
            return values(fname, dataname)
        name = PureWindowsPath(str(dataname)).name  # EEGLAB often keeps the folder where it was saved
        foreign.beside(fname, name)
        return values(fname, name)

    def following_beside(fid, fname, tree):
        to = following(fid, fname, tree)
        if to is None:
            return None
        if to.parent != fname.parent or not foreign.is_name(to.name):
            raise ValueError(f"{fname.name} goes on in a file that is not in its folder.")
        read = _parts.__dict__.setdefault("read", set())
        read.add(fname)
        if to in read:
            raise ValueError(f"The parts of {fname.name} go round in a circle.")
        return to
    values_beside.beside = True
    eeglab._check_eeglab_fname, raw._get_next_fname = values_beside, following_beside


def _raw(path: Path):
    mne = library("mne")
    ending = path.suffix.lower()
    if ending in (".vhdr", ".ahdr"):
        _named(path)
    if ending in (".set", ".fif"):
        _only_beside()
        _parts.read = set()
    if ending == ".set":
        import h5py
        if h5py.is_hdf5(path):  # MATLAB 7.3
            foreign.open_h5(path).close()
    kind = READERS.get(path.suffix.lower())
    if kind is None:
        raise ValueError(f"{path.name} is no EEG file that this can read.")
    try:
        with mne.utils.use_log_level("ERROR"):
            return getattr(mne.io, f"read_raw_{kind}")(path, preload=False)
    except Exception as error:  # the readers raise what comes up
        raise ValueError(f"{path.name} cannot be read: {type(error).__name__} {error}") from None


def electrodes_file(path: Path) -> Path | None:
    """Digitised places beside the recording, as in BIDS: sub-01_electrodes.tsv, sub-01_task-x_electrodes.tsv, or <base>_EEG_electrodes.tsv of pyRIS."""
    stem = path.stem.removesuffix("_eeg")
    names = [f"{path.stem}_electrodes.tsv", f"{stem}_electrodes.tsv"]
    words = stem.split("_")
    names += ["_".join([*words[:k], "electrodes.tsv"]) for k in range(len(words) - 1, 0, -1)]
    return next((p for n in names if (p := path.with_name(n)).exists()), None)


def read_electrodes(path: Path) -> dict[str, tuple]:
    """mm. The unit is in the coordsystem.json beside it; without one, by their size: no head is smaller than 1 cm or larger than 1 m."""
    out = {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            try:
                out[str(r["name"])] = tuple(float(r[k]) for k in "xyz")
            except (KeyError, TypeError, ValueError):
                continue  # n/a: this one was not measured
    if not out:
        return {}
    unit = ""
    about = path.with_name(path.name.replace("_electrodes.tsv", "_coordsystem.json"))
    if about.exists():
        try:
            unit = str(json.loads(about.read_text(encoding="utf-8")).get("EEGCoordinateUnits", ""))
        except (ValueError, AttributeError):
            pass
    far = float(np.median(np.linalg.norm(list(out.values()), axis=1)))
    k = {"m": 1000.0, "cm": 10.0, "mm": 1.0}.get(unit) or (1000.0 if far < 1 else 10.0 if far < 20 else 1.0)
    return {n: tuple(k * v for v in p) for n, p in out.items()}


class Eeg(Source):
    kind = label = "EEG"
    dtype = np.dtype("<f4")

    def __init__(self, path):
        """OSError or ValueError if it cannot be read."""
        self.path = path = Path(path)
        check(path)
        raw = _raw(path)
        types = raw.get_channel_types()
        keep = [k for k, t in enumerate(types) if t in KEPT]
        if not keep or not raw.n_times:
            raise ValueError(f"{path.name} has no signals.")
        self.rate, self.samples, self.count = float(raw.info["sfreq"]), int(raw.n_times), len(keep)
        if 4.0 * self.samples * self.count > 0.6 * free_memory():
            raise ValueError(f"{path.name} needs {4e-9 * self.samples * self.count:.1f} GB of memory. Close other programs, or cut the file into parts.")
        names = [raw.ch_names[k] for k in keep]
        self.types = ["ecg" if HEART.match(n) else "misc" if types[k] == "eeg" and OTHERS.match(n) else types[k] for n, k in zip(names, keep)]
        volts = np.array([types[k] not in ("misc", "stim", "resp", "temperature", "gsr") for k in keep])
        self.channels = [(n, "uV" if v else "") for n, v in zip(names, volts)]
        self._values = np.empty((self.samples, self.count), np.float32)
        step = max(1, 4_000_000 // self.count)
        for a in range(0, self.samples, step):
            b = min(self.samples, a + step)
            self._values[a:b] = (raw.get_data(picks=keep, start=a, stop=b) * np.where(volts, 1e6, 1.0)[:, None]).T
        eeg = self.electrodes()
        no_unit = bool(eeg) and float(np.median(self._values[:200_000, eeg].std(0))) > NO_EEG_UV
        if no_unit:  # EDF without a unit, as OpenViBE writes it: MNE takes such numbers as volts
            self._values[:, volts] /= 1e6
        notes = raw.annotations
        first = raw.first_time if notes.orig_time is not None else 0.0
        self.markers: dict[str, np.ndarray] = {}
        self._long: dict[str, np.ndarray] = {}
        for name in dict.fromkeys(notes.description):
            these = notes.description == name
            self.markers[str(name)] = notes.onset[these] - first
            self._long[str(name)] = notes.duration[these]
        self._stim_channels(names)
        self._places(raw, names)
        self.bads = set(raw.info["bads"])
        self.per_bit = np.ones(self.count)
        self.start, self.stop = 0, None
        self.done: list[str] = ["taken as µV, the file names no unit"] * no_unit  # what was done with the values, in words
        self._ready()
        self.at_first = (eeg or list(range(self.count)))[:AT_FIRST]
        self.put(0.0, 1.0, "; ".join(["Its first sample is at 0 s", *self.done]), True)

    @classmethod
    def of(cls, source, folders=()) -> "Eeg":
        """An EEG that pyRIS has recorded itself (trace.Board), for the same functions. In memory."""
        if isinstance(source, cls):
            return source
        self = cls.__new__(cls)
        self.path, self.rate = source.path, float(source.rate)
        if 4.0 * source.samples * source.count > 0.6 * free_memory():
            raise ValueError(f"{source.path.name} needs {4e-9 * source.samples * source.count:.1f} GB of memory. Close other programs.")
        self.channels, self.samples, self.count = list(source.channels), source.samples, source.count
        self.types = ["ecg" if HEART.match(n) else "eeg" if source.together(k) and not OTHERS.match(n) else "misc" for k, (n, _) in enumerate(self.channels)]
        self._values, data = np.empty((self.samples, self.count), np.float32), source.data()
        for a in range(0, self.samples, 200_000):
            self._values[a:a + 200_000] = data[a:a + 200_000] * source.per_bit
        self.fiducials, self.positions = {}, {}
        if (file := electrodes_file(source.path)) is not None:
            low = {n.lower(): p for n, p in read_electrodes(file).items()}
            self._sort(low, [n for n, _ in self.channels])
        self.per_bit, self.start, self.stop, self.done, self.bads, self._long = np.ones(self.count), 0, None, [], set(), {}
        self._ready()
        self.put(float(source.time(0)), source.stretch, source.words, source.exact)
        self.markers = {r.name: (np.asarray(r.on) - self.offset_s) / self.stretch for r in source.events(folders)}
        return self

    def _sort(self, low: dict, names) -> None:
        """low: places by names in small letters."""
        self.fiducials = {k: low[w] for k, ws in (("nasion", ("nas", "nasion", "nz")), ("lpa", ("lpa",)), ("rpa", ("rpa",))) for w in ws if w in low}
        self.positions = {n: low[n.lower()] for n in names if n.lower() in low}

    def _stim_channels(self, names) -> None:
        """Triggers that were recorded as a channel of numbers (BioSemi, FIF): each number that comes is a marker."""
        for k, kind in enumerate(self.types):
            if kind != "stim":
                continue
            v = np.rint(self._values[:, k]).astype(np.int64) & 0xFFFF
            at = np.flatnonzero(np.diff(v, prepend=v[:1])) if len(v) else []
            for number in np.unique(v[at]) if len(at) else ():
                if number:
                    self.markers.setdefault(f"{names[k]} {number}", at[v[at] == number] / self.rate)

    def _places(self, raw, names) -> None:
        """mm of each electrode, and of nasion and ears."""
        if (file := electrodes_file(self.path)) is not None and (found := read_electrodes(file)):
            return self._sort({n.lower(): p for n, p in found.items()}, names)
        at = montage.get_positions() if (montage := raw.get_montage()) is not None else {"ch_pos": {}}
        self.positions = {n: tuple(1000 * p) for n, p in at["ch_pos"].items() if n in names and np.isfinite(p).all() and np.linalg.norm(p) > 0.01}
        self.fiducials = {k: tuple(1000 * at[k]) for k in ("nasion", "lpa", "rpa") if at.get(k) is not None}

    # ------------------------------------------------------------------ as a Source
    def put(self, offset_s: float, stretch: float, words: str, exact: bool) -> None:
        """Its first sample is at offset_s of the recording that it is shown with, and its clock runs so much slower than that one."""
        self.offset_s, self.stretch, self.words, self.exact = float(offset_s), float(stretch), words, exact
        self.start = -self.offset_s / self.stretch * self.rate

    def line_up(self, seconds, of="") -> None:
        """Whatever it is shown with has no start trigger that it knows: put() says how it is lined up."""

    def data(self):
        return self._values

    def electrodes(self) -> list[int]:
        return [k for k, t in enumerate(self.types) if t == "eeg"]

    def together(self, channel: int) -> bool:
        return self.types[channel] == "eeg"

    def signals(self) -> dict[str, list[int]]:
        return {"uV": e} if (e := self.electrodes()) else {}

    def events(self, places) -> list[Row]:
        out = []
        for name, at in self.markers.items():
            on = self.from_file(at)
            out.append(Row(name, on, on + self._long.get(name, np.zeros(len(at))) * self.stretch))
        return out

    def from_file(self, seconds):
        """The time in the recording, of something so long after the first sample of this file."""
        return self.offset_s + np.asarray(seconds, float) * self.stretch

    # ------------------------------------------------------------------ what is done with it
    def heart_channel(self) -> int | None:
        return next((k for k, t in enumerate(self.types) if t == "ecg"), None)

    def clean(self, volumes_s=None, heart: bool = False, wait=lambda: None) -> None:
        """volumes_s: pulses of the scanner, s from the first sample. ValueError if it cannot be done."""
        if volumes_s is not None:
            self._values, self.rate = without_scanner(self._values, self.rate, volumes_s, wait)
            self.samples = len(self._values)
            self.done.append(f"scanner artefact taken out ({len(volumes_s)} volumes), now {self.rate:g} samples per second")
            self.put(self.offset_s, self.stretch, self.words, self.exact)
        if heart:
            k = self.heart_channel()
            if k is None:
                raise ValueError("no channel with the heartbeat (ECG) was recorded, so its artefact stays")
            beats = heartbeats(self._values[:, k], self.rate)
            self._values = without_heart(self._values, self.rate, beats, self.electrodes(), wait)
            self.done.append(f"heartbeat artefact taken out ({len(beats)} beats)")


class Bands(Source):
    """The power of some bands in the mean over some electrodes, as signals of their own."""

    kind, label = "EEG power", "EEG power"
    dtype = np.dtype("<f4")

    def __init__(self, eeg: Eeg, wanted: list[dict]):
        """wanted: {"low", "high", "electrodes": names} each."""
        self.path, self.rate, self.count, names = eeg.path, 1 / STEP_S, len(wanted), [n for n, _ in eeg.channels]
        self.channels, columns = [], []
        for w in wanted:
            these = [names.index(n) for n in w["electrodes"] if n in names]
            if not these:
                raise ValueError(f"no electrode {', '.join(w['electrodes'])} in {eeg.path.name}")
            columns.append(band_power(eeg.data()[:, these], eeg.rate, w["low"], w["high"]).mean(1))
            some = ", ".join(w["electrodes"][:3]) + (f" and {len(these) - 3} more" if len(these) > 3 else "")
            self.channels.append((f"{w['low']:g} to {w['high']:g} Hz, {some}", "uV²"))
        self._values = np.column_stack(columns).astype(np.float32)
        self.samples, self.per_bit = len(self._values), np.ones(self.count)
        self.start, self.stop = 0, None
        self._ready()
        self.stretch, self.words, self.exact = eeg.stretch, eeg.words, eeg.exact
        self.start = -(eeg.offset_s / eeg.stretch + STEP_S / 2) * self.rate  # a value is in the middle of its step

    def line_up(self, seconds, of="") -> None:
        pass

    def data(self):
        return self._values


def without_scanner(x: np.ndarray, rate: float, volumes_s, wait=lambda: None) -> tuple[np.ndarray, float]:
    """(values without the artefact at about RATE_CLEAN, their rate). x: [samples x channels]."""
    at = np.rint(np.asarray(volumes_s, float) * rate).astype(np.int64)
    if len(at) < 8:
        raise ValueError("fewer than 8 scanner pulses: the scanner artefact cannot be averaged")
    if rate < 1000:
        raise ValueError(f"{rate:g} samples per second are too few to take the scanner artefact out: it needs 1000 at least, best 5000")
    steps = np.diff(at)
    n = int(np.median(steps))
    at = at[(at >= 0) & (at + n <= len(x))]
    half, out = AROUND_VOLUMES // 2, x.copy()
    for c in range(x.shape[1]):
        wait()
        some = x[at[:, None] + np.arange(n), c].astype(np.float64)
        some -= some.mean(1, keepdims=True)
        total = np.vstack([np.zeros(n), np.cumsum(some, 0)])
        for k, a in enumerate(at):
            first, last = max(0, min(k - half, len(at) - AROUND_VOLUMES)), min(len(at), max(k + half + 1, AROUND_VOLUMES))
            shape = (total[last] - total[first] - some[k]) / (last - first - 1)  # not with itself: the EEG of this volume would be taken off too
            scale = (shape @ some[k]) / max(shape @ shape, 1e-12)
            out[a:a + n, c] -= (scale * shape).astype(np.float32)
    by = max(1, int(rate // RATE_CLEAN))
    low = signal.butter(4, min(CLEAN_BELOW, 0.4 * rate / by), fs=rate, output="sos")
    for c in range(x.shape[1]):
        wait()
        out[:, c] = signal.sosfiltfilt(low, out[:, c])
    return np.ascontiguousarray(out[::by]), rate / by


def heartbeats(ecg: np.ndarray, rate: float) -> np.ndarray:
    """The sample of each beat. ValueError if they cannot be found."""
    x = signal.sosfiltfilt(signal.butter(2, (5, min(30, 0.45 * rate)), "band", fs=rate, output="sos"), ecg.astype(float))
    strong = signal.sosfiltfilt(signal.butter(2, 5, fs=rate, output="sos"), np.abs(x))
    # compared with the seconds around it: when the person moves, or the scanner starts, everything is larger for a while
    wide = max(3, int(6 * rate / 10))
    top = ndimage.percentile_filter(strong[::10], 90, size=wide)
    around = np.interp(np.arange(len(strong)), np.arange(len(top)) * 10, ndimage.uniform_filter1d(top, wide))
    peaks, _ = signal.find_peaks(strong, distance=int(0.45 * rate), height=0.5 * around)
    gaps = np.diff(peaks) / rate
    if len(peaks) < 10 or not 0.4 < np.median(gaps) < 1.7:
        raise ValueError("the heartbeats cannot be found in the ECG")
    # all at the same place of the beat: moved to where they fit their mean best
    w = int(0.12 * rate)
    peaks = peaks[(peaks > 3 * w) & (peaks < len(x) - 3 * w)]
    for _ in range(3):
        mean = np.median(x[peaks[:, None] + np.arange(-w, w + 1)], 0)
        shifts = np.arange(-w, w + 1)
        score = np.stack([x[np.clip(peaks[:, None] + s + shifts, 0, len(x) - 1)] @ mean for s in range(-w // 2, w // 2 + 1)], 1)
        peaks = np.unique(np.clip(peaks + score.argmax(1) - w // 2, w, len(x) - w - 1))
    return peaks[np.r_[True, np.diff(peaks) > 0.35 * rate]]


def without_heart(x: np.ndarray, rate: float, beats: np.ndarray, channels, wait=lambda: None) -> np.ndarray:
    n = int(np.median(np.diff(beats)))
    first = int(BEAT_S * rate) - n // 2
    at = beats + first
    good = (at >= 0) & (at + n <= len(x))
    at, half, out = at[good], AROUND_BEATS // 2, x.copy()
    ends = np.append(np.minimum(at[1:], at[:-1] + n), at[-1] + n)  # a quicker beat has a shorter artefact, and none is taken off twice
    fade = np.minimum(1, np.minimum(np.arange(n) + 1, n - np.arange(n)) / max(1, 0.05 * n))
    slow = signal.butter(2, 0.5, "high", fs=rate, output="sos")
    for c in channels:
        wait()
        some = signal.sosfiltfilt(slow, x[:, c].astype(float))[at[:, None] + np.arange(n)]
        some -= some.mean(1, keepdims=True)
        for k, a in enumerate(at):
            around = np.arange(max(0, min(k - half, len(at) - AROUND_BEATS)), min(len(at), max(k + half + 1, AROUND_BEATS)))
            shape = np.median(some[around[around != k]], 0)
            m = ends[k] - a
            out[a:ends[k], c] -= (shape * fade)[:m].astype(np.float32)
    return out


def fewer(x: np.ndarray, rate: float, wanted: float = 500.0) -> tuple[np.ndarray, float]:
    """(signals with at least so many samples per second, how many): enough for the bands of the EEG, and much quicker."""
    k = int(rate // wanted)
    return (x, rate) if k < 2 else (signal.decimate(x.astype(float), k, axis=0, ftype="fir").astype(np.float32), rate / k)


def spectrum(x: np.ndarray, rate: float, seconds: float = 4.0) -> tuple[np.ndarray, np.ndarray]:
    """(Hz, µV²/Hz [frequencies x channels]), Welch's method."""
    n = min(len(x), int(seconds * rate))
    f, p = signal.welch(x, rate, nperseg=n, axis=0, detrend="linear")
    return f, p


def power_over_time(x: np.ndarray, rate: float, top_hz: float = 45.0, seconds: float = 2.0, most: int = 1500) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(s, Hz, µV²/Hz [frequencies x times]) of one signal."""
    n = min(len(x), max(8, int(seconds * rate)))
    step = max(n // 4, (len(x) - n) // most, 1)
    f, t, p = signal.spectrogram(x, rate, nperseg=n, noverlap=n - min(step, n), detrend="linear")
    keep = f <= top_hz
    return t, f[keep], p[keep]


def band_power(x: np.ndarray, rate: float, low: float, high: float) -> np.ndarray:
    """µV² in steps of STEP_S [steps x channels]."""
    if not 0 < low < high < rate / 2:
        raise ValueError(f"a band from {low:g} to {high:g} Hz is not possible with {rate:g} samples per second")
    sos = signal.butter(4, (low, high), "band", fs=rate, output="sos")
    n = int(len(x) / rate / STEP_S)
    edges = np.rint(np.arange(n + 1) * STEP_S * rate).astype(int)
    out = np.empty((n, x.shape[1]))
    for c in range(x.shape[1]):
        power = np.abs(signal.hilbert(signal.sosfiltfilt(sos, x[:, c].astype(float)))) ** 2 / 2
        out[:, c] = np.add.reduceat(power, edges[:-1])[:n] / np.diff(edges)
    return out


def bad_electrodes(x: np.ndarray, rate: float) -> list[int]:
    """Flat ones, and those that are much louder than the others or have nothing in common with any of them. x: [samples x electrodes]."""
    slow, rate = fewer(x, rate, 250.0)
    some = signal.sosfiltfilt(signal.butter(2, (1, min(40, 0.45 * rate)), "band", fs=rate, output="sos"), slow.astype(float), axis=0)
    loud = 1.4826 * np.median(np.abs(some - np.median(some, 0)), 0)
    flat = loud < 0.1
    if (~flat).sum() < 4:
        return np.flatnonzero(flat).tolist()
    log = np.log(np.maximum(loud, 1e-6))
    middle = np.median(log[~flat])
    wide = max(1.4826 * np.median(np.abs(log[~flat] - middle)), 0.1)
    like = np.abs(np.corrcoef(some[:, ~flat].T))
    np.fill_diagonal(like, 0)
    alone = np.zeros(len(loud), bool)
    alone[~flat] = np.percentile(like, 98, axis=0) < 0.4
    return np.flatnonzero(flat | (np.abs(log - middle) / wide > 5) | alone).tolist()


def evoked(x: np.ndarray, rate: float, at, before_s: float, after_s: float, low: float = 1.0, high: float = 40.0) -> tuple[np.ndarray, np.ndarray, int, np.ndarray]:
    """(s, mean around the moments [samples x channels], how many, what was before them [samples x channels] of all) of band-passed signals, less the mean before.
    at: s from the first sample. Those with more than 150 µV from top to bottom at the median electrode are left out."""
    sos = signal.butter(2, (low, min(high, 0.45 * rate)), "band", fs=rate, output="sos")
    y = signal.sosfiltfilt(sos, x.astype(float), axis=0)
    k = np.arange(-round(before_s * rate), round(after_s * rate) + 1)
    first = np.rint(np.asarray(at, float) * rate).astype(int)
    first = first[(first + k[0] >= 0) & (first + k[-1] < len(y))]
    total, n, noise = np.zeros((len(k), x.shape[1])), 0, []
    for a in first:
        one = y[a + k]
        one = one - one[k <= 0].mean(0)
        if np.median(np.ptp(one, axis=0)) < 150:
            total, n = total + one, n + 1
            noise.append(one[k <= 0])
    if not n:
        raise ValueError("there is no such event with enough EEG around it, or all have large artefacts. The scanner artefact can be taken out with Show with it, in the panel with the files")
    return k / rate, total / n, n, np.concatenate(noise)


def layout(names, positions: dict, fiducials: dict) -> dict[str, np.ndarray]:
    """Places of the electrodes in mm: right, front, top. The digitised ones, else those of the 10-05 system by their names."""
    if len(positions) >= 4:
        if len(fiducials) == 3:  # some programs have x to the front
            n, a, b = (np.array(fiducials[k], float) for k in ("nasion", "lpa", "rpa"))
            right = (b - a) / np.linalg.norm(b - a)
            front = n - a
            front = front - (front @ right) * right
            front /= np.linalg.norm(front)
            turn, middle = np.stack([right, front, np.cross(right, front)]), (a + b) / 2
            return {k: turn @ (np.array(p) - middle) for k, p in positions.items()}
        return {k: np.array(p, float) for k, p in positions.items()}
    known = {k.lower(): 1000 * p for k, p in library("mne").channels.make_standard_montage("colin27_1005").get_positions()["ch_pos"].items()}
    known.update({old: known[new] for old, new in (("t3", "t7"), ("t4", "t8"), ("t5", "p7"), ("t6", "p8")) if old not in known})
    return {n: known[plain(n)] for n in names if plain(n) in known}


def plain(name: str) -> str:
    """EEG Fp1-Ref, Fp1., FP1-LE: fp1."""
    name = name.lower().strip().removeprefix("eeg").strip(" .:_-")
    return name.split("-")[0].strip(" .")
