"""Signals of finished recordings, to be shown in line with the images of the same stack ID, or alone. Read only, no Qt.

    sources, problems = find("S1-T350012", folders)      # EEG, LFP, patch clamp, fibers, auxiliary recorder, behaviour camera: whatever is there
    sources[0].line_up(seconds)                # how long the images lasted, by the clock of the imaging computer
    reader = Reader(sources[0])
    reader.want(channel, first_s, last_s)      # returns at once
    t, values = reader.take()                  # once it has been read, else None

  Board      raw data of electrodes and patch clamp (.oebin and .dat, see oefile.py)
  Recorder   the auxiliary recorder (.lvd and .ach, see auxrec/lvdfile.py), also of the LabVIEW program AuxRec
  Fibers     the traces of a fiber recording (_aux.h5, see fiber/fiberfile.py)
  Lights     fibre photometry with a detector (_photometry.csv, see photometry/engine.py)
  Head       head orientation, light and focus of a miniscope (_miniscope.csv, see framevalues.py)
  Camera     body parts, pupil and images of the behaviour camera (see behaviour/film.py)

Times are s from the start trigger of the images, as in their traces. That trigger is recorded by the board, so the beginning is exact to a sample (or to
about 5 ms, where the program watches it). The clocks of two boards differ by some ten millionths: 0.1 s after an hour. The end of the
trigger shows by how much, and the times are stretched by that. If the board has started the recording, the images began a little later than
itself, and its list of the pulses counts from its own start: from_start().

A file is long (30 kHz, many channels), so the lowest and the highest value of each BIN samples are read first, of all channels together. Any
stretch of the recording can then be drawn at once, without missing a spike; a short one is read from the file itself.

Signals that are drawn filtered, or less a reference, (filters.py) have such values of their own, for as many samples of what is drawn. They are computed
piece by piece, first those on the screen, then the others. No file is changed.
"""

from __future__ import annotations

import contextlib
import csv
import glob
import json
import threading
from importlib import import_module
from pathlib import Path

import numpy as np

from .. import formats
from ..auxrec.lvdfile import HEAD, read_ach, read_head
from ..endings import raw_beside
from ..files import record_folder
from ..stim.rows import Row, source_nm
from .filters import Filter
from .oefile import format_of

BIN = 256  # samples
AT_ONCE = 4_000_000  # bytes that are read before the reader looks whether something else is wanted
FILTERED = 8_000_000  # samples of all channels together that are filtered before it does
SHORTEST = 1 << 17  # samples of a piece that is filtered
CLOCKS = 3e-4  # two clocks differ by less than this share
END_S = 0.03  # the trigger goes low so much earlier or later than the last image ends
lowest, highest = np.fmin.reduce, np.fmax.reduce  # of the values that are there: NaN only where there is none


class Nothing(ValueError):
    """The file is as it should be, and has no signals."""


class Source:
    """Signals of one device in one recording. A class for each kind of file sets path, kind, rate, count, channels, per_bit, samples, start and stop."""

    dtype, offset = np.dtype("<i2"), 0  # of the numbers in the file, all channels of one sample next to each other
    channels: list[tuple[str, str]]  # name and unit
    start: int | None  # samples at which the start trigger went high, and low again. None: not known
    stop: int | None
    own: int | None = None  # and the one of its own start, if that was another one
    rough = False  # it has started the recording, and does not know when the images began
    label = ""  # what the device is called, if that is not clear from its kind
    at_first: list[int] | None = None  # the channels that are drawn before somebody chooses. None: all
    nm: dict[int, float] = {}  # channel: wavelength of the light that it was measured with
    part: dict[int, int] = {}  # channel: number of the body part that it belongs to
    film = None  # images, see behaviour/film.py
    problems: list[str] = []  # that it had during the recording, if its files say so

    def _ready(self) -> None:
        self.known = self.start is not None  # when the start trigger came
        self.start = int(self.start or 0)
        self.own = self.start if self.own is None else int(self.own)
        self.stretch, self.words, self.exact = 1.0, "", True
        self.line_up(None)

    @property
    def high_s(self) -> float | None:
        """How long the start trigger was high, by its own clock."""
        return (self.stop - self.start) / self.rate if self.known and self.stop is not None and self.stop > self.start else None

    def line_up(self, seconds: float | None, of: str = "") -> None:
        """seconds: how long the images lasted, by their own clock. None: there are none. of: another device lasted so long, in words, not the images."""
        self.stretch, self.exact = 1.0, self.known and (not self.rough or bool(of) or not seconds)
        if not self.known:
            self.words = "Not lined up: its files do not say when the start trigger came. The first sample is at 0 s"
            return
        if not self.exact:
            self.words = ("Lined up only roughly: it has started the recording, and the start trigger of the images did not come to its board. They began "
                          "some tenths of a second after 0 s")
            return
        high = self.high_s
        if high is None or not seconds:
            self.words = "Lined up by the start trigger"
        elif abs(seconds - high) <= END_S + CLOCKS * seconds:
            self.stretch = seconds / high
            self.words = "Lined up by the start trigger and its end"
        else:
            self.words = f"Lined up by the start trigger. Its end is not used: it was high for {high:.2f} s, {of or 'the images last'} {seconds:.2f} s"

    @property
    def span(self) -> tuple[float, float]:
        """First and last time."""
        return self.time(0), self.time(self.samples)

    def time(self, sample, channel: int = 0):
        return (sample - self.start) / self.rate * self.stretch

    def from_start(self, seconds):
        """The time of something that was so long after its own start, as the pulses that it has given."""
        return self.time(self.own + seconds * self.rate)

    def sample(self, t: float) -> int:
        return int(np.clip(round(t / self.stretch * self.rate) + self.start, 0, self.samples))

    def between(self, first_s: float, last_s: float) -> tuple[int, int]:
        """The samples to draw, for a plot from first_s to last_s."""
        return self.sample(first_s), self.sample(last_s)

    def data(self):
        """All samples [samples x channels], read when they are used."""
        return np.memmap(self.path, self.dtype, "r", offset=self.offset, shape=(self.samples, self.count))

    def together(self, channel: int) -> bool:
        """It is one of many electrodes, which are drawn on one scale."""
        return False

    def light(self, channel: int) -> bool:
        """It is the brightness of something, of which a ΔF/F can be made."""
        return False

    def signals(self) -> dict[str, list[int]]:
        """The channels of electrodes or of a cell, by their unit. Only these are filtered: other inputs are triggers, or positions."""
        return {}

    def events(self, places) -> list[Row]:
        """What was recorded beside the signals as moments and not as samples. places: folders that may have the files. OSError or ValueError if
        one cannot be read."""
        return []


class Board(Source):
    """Raw data of electrodes or patch clamp."""

    def __init__(self, oebin):
        """OSError or ValueError if it cannot be read."""
        path = Path(oebin)
        try:
            about = json.loads(path.read_text(encoding="utf-8"))
            stream = about["continuous"][0]
            self.dtype = format_of(about)
            self.rate, self.count = float(stream["sample_rate"]), int(stream["num_channels"])
            self.channels = [(str(c["channel_name"]), str(c.get("units") or "uV")) for c in stream["channels"]]
            self._lfp = {k for k, c in enumerate(stream["channels"]) if str(c.get("input") or "").lower().endswith("lfp")}  # a band beside the electrode
            self.per_bit = np.array([float(c["bit_volts"]) for c in stream["channels"]])
        except (KeyError, IndexError, TypeError, ValueError) as error:
            raise ValueError(f"{path.name} is not a description of raw data: {type(error).__name__} {error}") from None
        if len(self.channels) != self.count or self.count < 1 or self.rate <= 0:
            raise ValueError(f"{path.name} contradicts itself")
        self.path = raw_beside(path)
        self.kind = path.stem.rpartition("_")[2]  # EEG, LFP, patch
        self.samples = self.path.stat().st_size // (self.dtype.itemsize * self.count)
        trigger = about.get("start_trigger") or {}
        self.own = trigger.get("high_at_sample")
        if "start_trigger_of_images" in about:  # it was started here
            self.rough = about["start_trigger_of_images"] is None
            trigger = about["start_trigger_of_images"] or trigger
        self.start, self.stop = trigger.get("high_at_sample"), trigger.get("low_at_sample")
        self._ready()

    def together(self, channel: int) -> bool:
        return self.kind != "patch" and self.channels[channel][1] == "uV" and channel not in self._lfp

    def signals(self) -> dict[str, list[int]]:
        out: dict = {}
        for channel, (_, unit) in enumerate(self.channels):
            if unit != "V":
                out.setdefault(unit, []).append(channel)
        return out

    def events(self, places) -> list[Row]:
        base = self.path.stem.removesuffix(f"_{self.kind}")
        return self._inputs(base) + self._found(places, base)

    def _inputs(self, base) -> list[Row]:
        """The digital inputs that changed."""
        names = (f"{base}_{self.kind}", *([base] if self.kind == "EEG" else []))
        states = next((p for n in names if (p := self.path.with_name(f"{n}_DIs.npy")).exists()), None)
        if states is None:
            return []
        lines, when = np.load(states), np.load(states.with_name(states.name[:-len("s.npy")] + "t.npy"))
        n = min(len(lines), len(when))
        if not n:
            return []
        first = float(np.load(self.path.with_suffix(".npy"), mmap_mode="r")[0])  # the times count from the start of listening
        lines, t = lines[:n], self.time((when[:n] - first) * self.rate)
        out = []
        for line in np.unique(np.abs(lines)):
            up, down = t[lines == line], t[lines == -line]
            if len(down) and not (len(up) and up[0] < down[0]):
                up = np.r_[self.span[0], up]  # high from the beginning
            if len(up) > len(down):
                down = np.r_[down, self.span[1]]
            out.append(Row(f"{self.kind} input {line}", up, down[:len(up)]))
        return out

    def _found(self, places, base) -> list[Row]:
        """Events, and spikes: one row for each detector, and what was done by hand or by the program."""
        name = f"{base}_{self.kind}_events.csv"
        path = next((p for f in (self.path.parent, *places_of(base, places)) if (p := f / name).exists()), None)
        if path is None:
            return []
        groups: dict = {}
        with open(path, encoding="utf-8", newline="") as f:
            for r in csv.reader(f):
                if len(r) == 6 and r[2] != "rule" and r[0] != "sample":  # what a rule gave is in the list of the pulses
                    groups.setdefault((r[2], r[3] if r[2] in ("event", "spike") else ""), []).append(int(r[0]))
        out = []
        for (kind, what), samples in groups.items():
            at = self.time(np.sort(np.array(samples)))  # they count from the first sample of the file
            out.append(Row(what if kind in ("event", "spike") else kind[:1].upper() + kind[1:], at, at))
        return out


class Recorder(Source):
    """The signals of the auxiliary recorder."""

    kind, dtype, offset = "Aux", np.dtype(">f8"), HEAD
    LOOK = 2_000_000  # samples at both ends in which the start trigger is looked for, if the .ach file does not say when it came

    def __init__(self, lvd):
        """OSError or ValueError if it cannot be read."""
        self.path = Path(lvd)
        self.rate, self.count = read_head(self.path)
        self.samples = (self.path.stat().st_size - HEAD) // (8 * self.count)
        self.per_bit = np.ones(self.count)
        try:
            about = read_ach(self.path.with_suffix(".ach"))
        except OSError:
            about = {}
        self.about = about
        names = [about.get(f"auxrec.channel{k}") or f"Channel {k}" for k in range(self.count)]
        self.channels = [(n, "V") for n in names]
        self.start = self.stop = None
        before, high = about.get("pyris.samples_before_trigger", ""), about.get("pyris.samples_trigger_high", "")
        trigger, lower = about.get("pyris.trigger_channel", "shutter").lower(), [n.lower() for n in names]
        if before.isdecimal():
            self.start = int(before)
            self.stop = self.start + int(high) if high.isdecimal() else None
        elif trigger in lower:
            self._look(lower.index(trigger))
        self._ready()

    def _look(self, channel: int, threshold: float = 2.5) -> None:
        """A file of the LabVIEW program: the trigger is one of its channels."""
        data = self.data()
        high = np.flatnonzero(data[:self.LOOK // self.count, channel] > threshold)
        if len(high) and high[0]:
            self.start = int(high[0])
            at = max(self.start, self.samples - self.LOOK // self.count)
            high = np.flatnonzero(data[at:, channel] > threshold)
            if len(high) and at + high[-1] + 1 < self.samples:
                self.stop = int(at + high[-1] + 1)


class Fibers(Source):
    """The mean of each fiber, one sample for each image."""

    kind, dtype = "Fibers", np.dtype("<f8")

    def __init__(self, h5):
        """OSError or ValueError if it cannot be read."""
        import h5py
        self.path = Path(h5)
        try:
            with h5py.File(self.path, "r") as f:
                if "roi_traces" not in f:
                    raise Nothing(f"{self.path.name}: no fibers were marked")
                traces = f["roi_traces/values"]
                self._values = np.asarray(traces, dtype=float)
                names, self.rate = [str(n) for n in np.atleast_1d(traces.attrs["roi_names"])], float(traces.attrs["sampling_rate_hz"])
                unit = str(traces.attrs.get("unit", "counts")).removeprefix("camera ")
        except KeyError as error:
            raise ValueError(f"{self.path.name} has no traces: {error}") from None
        if self._values.ndim != 2 or self._values.shape[1] != len(names) or not names or self.rate <= 0:
            raise ValueError(f"{self.path.name} contradicts itself")
        self.samples, self.count = self._values.shape
        self.channels, self.per_bit = [(n, unit) for n in names], np.ones(self.count)
        self.start, self.stop = 0, None
        self._ready()

    def line_up(self, seconds, of="") -> None:
        self.words = "The traces that were saved with the images"

    def light(self, channel: int) -> bool:
        return True

    def data(self):
        return self._values


class Timed(Source):
    """A table in which every line, or every value, has a time of its own. All of it is in memory."""

    dtype = np.dtype("<f8")
    GAP_S = 1.0  # a longer time without a line, and much longer than usual, is a gap in the trace, not a straight line

    def _fill(self, at: np.ndarray, values: np.ndarray, high_s: float | None = None) -> None:
        """at: s since the start trigger by the clock of the device [lines x channels, or x 1], rising. NaN in values: there was none. high_s: how long the
        trigger was high."""
        self._at, self._values, self._high = *self._with_gaps(at, values), high_s
        self.samples, self.count = self._values.shape
        took = float(self._at[-1, 0] - self._at[0, 0]) if self.samples > 1 else 0.0
        self.rate, self.per_bit = (self.samples - 1) / took if took > 0 else 1.0, np.ones(self.count)
        self.start, self.stop = 0, None
        self._ready()

    def _with_gaps(self, at, values) -> tuple[np.ndarray, np.ndarray]:
        """As many empty lines in each gap as there would have been, so that it is seen at every zoom."""
        steps = np.diff(at, axis=0, append=at[-1:])
        usual = np.median(steps[:-1, 0]) if len(at) > 2 else np.inf
        more = np.where(steps[:, 0] > max(self.GAP_S, 5 * usual), np.clip(steps[:, 0] / max(usual, 1e-6) - 1, 1, 10_000), 0).astype(int)
        if not more.any():
            return at, values
        line = np.repeat(np.arange(len(at)), more + 1)
        after = np.arange(len(line)) - np.flatnonzero(np.diff(line, prepend=-1))[line]
        return at[line] + (after / (more[line] + 1))[:, None] * steps[line], np.where(after[:, None], np.nan, values[line])

    @property
    def high_s(self) -> float | None:
        return self._high

    def time(self, sample, channel: int = 0):
        at = self._at[:, channel if self._at.shape[1] > 1 else 0]
        return np.interp(sample, np.arange(len(at)), at) * self.stretch

    def from_start(self, seconds):
        return seconds * self.stretch

    def sample(self, t: float) -> int:
        return int(np.searchsorted(self._at[:, 0], t / self.stretch))

    def between(self, first_s, last_s):
        """One more on both sides: there are few of them, and the line should reach the edge of the plot."""
        return max(0, self.sample(first_s) - 1), min(self.samples, self.sample(last_s) + 1)

    def data(self):
        return self._values


class Lights(Timed):
    """Fibre photometry with a detector: the ΔF/F of each light, corrected with the control light as in the live window, and the volts of all of them,
    one value in each round. The table was made from the file of the auxiliary recorder with the same name, and has its clock."""

    kind, ENDING = "Photometry", "_photometry.csv"

    def __init__(self, table):
        """OSError or ValueError if it cannot be read."""
        self.path = Path(table)
        try:
            with open(self.path, encoding="utf-8", newline="") as f:
                rows = [(r["light"], float(r["time_s"]), float(r["volts"])) for r in csv.DictReader(f)]
        except (KeyError, TypeError) as error:
            raise ValueError(f"{self.path.name} is not a table of pulses: {error}") from None
        if not rows:
            raise Nothing(f"{self.path.name} is empty")
        lvd = _lvd_of(self.path.parent, self.path.name[:-len(self.ENDING)])
        self._recorder = Recorder(lvd[0]) if lvd else None
        about = self._recorder.about if self._recorder else {}
        lights = list(dict.fromkeys(r[0] for r in rows))
        light = np.array([lights.index(r[0]) for r in rows])
        turn = np.cumsum(np.diff(light, prepend=len(lights)) <= 0) - 1  # a new round begins with a light that does not come after the one before
        at, volts = (np.full((turn[-1] + 1, len(lights)), np.nan) for _ in range(2))
        at[turn, light], volts[turn, light] = np.array([r[1:] for r in rows]).T
        told, k = {}, 0  # where the .ach file has each light
        while (name := about.get(f"pyris.photometry.light{k}")) is not None:
            told[name], k = f"pyris.photometry.light{k}", k + 1
        control = next((k for k, name in enumerate(lights) if about.get(f"{told.get(name)}.control") == "1"), None)
        others = [k for k in range(len(lights)) if k != control]
        values = np.column_stack([*(self._corrected(at, volts, k, control) for k in others), volts])
        for k in range(len(lights)):  # where a light is missing in a round, its time is in between
            there = np.flatnonzero(np.isfinite(at[:, k]))
            at[:, k] = np.interp(np.arange(len(at)), there, at[there, k])
        self.channels = [*((f"{lights[k]} ΔF/F", "") for k in others), *((name, "V") for name in lights)]
        order = [*others, *range(len(lights))]
        nm = [float(about.get(f"{told.get(name)}.wavelength_nm") or 0) or source_nm({}, "", name) for name in lights]
        self.nm = {c: nm[k] for c, k in enumerate(order) if nm[k]}
        r = self._recorder
        self._fill(at[:, order] - (r.start / r.rate if r else 0.0), values, r and r.high_s)

    def light(self, channel: int) -> bool:
        return self.channels[channel][1] == "V"  # the others are ΔF/F already

    def of_light(self, name: str) -> dict:
        """What the files say about one light: its wavelength in nm, whether it is the control, its power, and the channel of the detector."""
        about = self._recorder.about if self._recorder else {}
        k = 0
        while (told := about.get(f"pyris.photometry.light{k}")) not in (name, None):
            k += 1
        here = f"pyris.photometry.light{k}"
        out = {"nm": next((self.nm.get(c) for c, (n, _) in enumerate(self.channels) if n == name), None), "control": told is not None and about.get(f"{here}.control") == "1",
               "detector": about.get("pyris.photometry.detector")}
        with contextlib.suppress(ValueError):  # "set by hand"
            out["watt"] = float(about.get(f"{here}.power_mw") or 0) / 1000
        return out

    @staticmethod
    def _corrected(at, volts, k, control) -> np.ndarray:
        from ..photometry.demultiplex import corrected
        from ..playback import divide_by_median
        out, there = np.full(len(volts), np.nan), np.isfinite(volts[:, k])
        t, v = at[there, k], volts[there, k]
        if control is None:
            out[there] = divide_by_median(v)
        else:
            c = np.isfinite(volts[:, control])
            out[there] = corrected(t, v, at[c, control], volts[c, control])
        return out

    def line_up(self, seconds, of="") -> None:
        r = self._recorder
        if r is None:
            self.stretch, self.exact, self.known = 1.0, False, False
            self.words = "Not lined up: the .lvd file with the same name is not there. Its first sample is at 0 s"
            return
        r.line_up(seconds, of)
        self.stretch, self.words, self.exact, self.known = r.stretch, r.words, r.exact, r.known


class Head(Timed):
    """The table of a miniscope: how the head was held, and light, focus and trigger input. One line for each saved image, so it is in line with the images."""

    kind, ENDING = "Miniscope", "_miniscope.csv"
    SHOWN = (("heading", "Heading", "°"), ("pitch", "Pitch", "°"), ("roll", "Roll", "°"), ("led_percent", "Light", "%"), ("led2_percent", "LED 2", "%"),
             ("focus", "Focus", ""), ("trigger", "Trigger input", ""))

    def __init__(self, table):
        from ..framevalues import read
        from ..miniscope.orientation import unwrapped
        self.path = Path(table)
        got = read(self.path)
        if not got.get("time_s"):
            raise Nothing(f"{self.path.name} is empty")
        at = np.array(got["time_s"], float)
        there = [(name, words, unit) for name, words, unit in self.SHOWN if name in got]
        values = np.array([[float(v) if v != "" else np.nan for v in got[name]] for name, _, _ in there]).T
        if there[0][0] == "heading":
            values[:, 0] = unwrapped(values[:, 0])
            self.at_first = [0, 1, 2]
        self.channels = [(words, unit) for _, words, unit in there]
        step = float(np.median(np.diff(at))) if len(at) > 1 else 0.0
        self._fill((at - at[0])[:, None], values, float(at[-1] - at[0]) + step)

    def line_up(self, seconds, of="") -> None:
        self.stretch = seconds / self._high if seconds and not of and self._high else 1.0
        self.words, self.exact = "In line with the images: one value for each", True


def folders_of(text: str) -> list[Path]:
    """The setting ephys_folders: one or several, with ; between them."""
    return [Path(f.strip()) for f in str(text or "").split(";") if f.strip()]


KINDS = ((Board, "_*.oebin", "the ephys data"), (Fibers, "_aux.h5", "the traces of the fibers"), (Lights, "_photometry.csv", "the fibre photometry"),
         (Head, "_miniscope.csv", "the head orientation"))


def _lvd_of(folder: Path, base: str) -> list[Path]:
    """The file of the auxiliary recorder, which can have another ending. None or one."""
    path = raw_beside(folder / f"{base}.ach")
    return [path] if path.exists() else []


def places_of(base: str, folders) -> list[Path]:
    """These folders, and in each of them the subfolder of the stack ID."""
    return list(dict.fromkeys(f for one in folders for f in (Path(one), record_folder(one, base))))


def find(base: str, folders, zero: float = 0.0) -> tuple[list[Source], list[str]]:
    """The signals of the recording `base` in these folders or in the subfolder of its stack ID, and what is wrong with others. A file that was not made by
    pyRIS has the signals that are in itself. zero: time of the first image by their clock."""
    if (kind := next((k for f in folders if (path := Path(f) / base).suffix and path.is_file() and (k := formats.kind_of(path))), None)):
        if kind[1] not in formats.WITH_SIGNALS:
            return [], []
        try:
            return import_module(f"..formats.{kind[1]}", __package__).signals_of(next(path for f in folders if (path := Path(f) / base).is_file()), zero)
        except (OSError, ValueError, KeyError) as error:
            return [], [f"its signals cannot be read: {error}"]
    from ..behaviour import film  # it needs Timed
    kinds = [(make, lambda folder, ending=ending: sorted(folder.glob(glob.escape(base) + ending)), words) for make, ending, words in KINDS]
    kinds.append((Recorder, lambda folder: _lvd_of(folder, base), "the auxiliary recording"))
    kinds.append((film.Camera, lambda folder: film.cameras_of(folder, base), "the behaviour camera"))
    out, problems, seen = [], [], set()
    for make, files, words in kinds:
        for folder in places_of(base, folders):
            try:
                paths = files(folder)
            except OSError:
                continue
            for path in paths:
                if path.name in seen:
                    continue
                seen.add(path.name)
                try:
                    out.append(make(path))
                except Nothing:
                    continue
                except (OSError, ValueError) as error:
                    problems.append(f"{words} cannot be read: {error}")
    return out, problems


class _Later(Exception):
    """Something more important came up while a piece was read."""


class _Filtered:
    """One channel as a filter leaves it: the lowest and the highest value of each BIN samples, NaN where they are not computed yet."""

    def __init__(self, bins: int, pieces: int):
        self.low, self.high = (np.full(bins, np.nan, np.float32) for _ in range(2))
        self.there = np.zeros(pieces, bool)  # these pieces are computed


class Reader:
    """Reads one source in a thread of its own."""

    IDLE_S = 2.0  # then its thread ends, until something is wanted again

    def __init__(self, source: Source, busy=lambda: False):
        """busy: nothing is read meanwhile."""
        self.source, self.busy, self.error = source, busy, ""
        self.bins = -(-source.samples // BIN)
        kept = np.int16 if source.dtype.kind == "i" else np.float32
        self._low, self._high = (np.zeros((self.bins, source.count), kept) for _ in range(2))
        self.done = 0  # bins that are read
        self.share = 0.0 if self.bins else 1.0  # so much of what is on the screen is read and filtered
        self._filtered: dict[tuple[int, Filter], _Filtered] = {}
        self._few: dict[tuple[int, Filter], np.ndarray] = {}  # the samples of _span, filtered
        self._span = None  # from which sample to which one the plot is drawn from the file itself. None: it is drawn from the bins
        self._want = self._got = self._last = self._thread = None
        self._lock, self._wake, self._closing = threading.Lock(), threading.Event(), False

    def want(self, channels, first_s: float, last_s: float, most: int = 2000, filters: dict[int, Filter] | None = None) -> None:
        """These channels between two times, with at most about `most` points each. filters: of those that are filtered. The newest wish counts."""
        if self.error or self._closing:
            return
        with self._lock:
            self._want = (tuple(channels), float(first_s), float(last_s), int(most), {c: f for c, f in (filters or {}).items() if c in channels})
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="signals", daemon=True)
                self._thread.start()
        self._wake.set()

    def take(self) -> dict | None:
        """{channel: (seconds, values)} once for each wish, and again while more is being read or filtered. A channel of which nothing is filtered yet is
        not among them. Else None."""
        with self._lock:
            got, self._got = self._got, None
        return got

    def close(self) -> None:
        self._closing = True
        self._wake.set()

    # ------------------------------------------------------------------ thread
    def _run(self) -> None:
        s, told = self.source, 0.0
        try:
            if not s.samples:
                raise ValueError("it is empty")
            data = s.data()
            while not self._closing:
                if self.busy():
                    self._wake.wait(0.2)
                    self._wake.clear()
                    continue
                with self._lock:
                    want, self._want = self._want, None
                if want:
                    self._begin(want)
                elif self._go_on(data):
                    pass
                elif not self._wake.wait(self.IDLE_S):
                    with self._lock:
                        if self._want is None:
                            self._thread = None
                            return
                else:
                    self._wake.clear()
                    continue
                self.share = self._share()
                if self._last and (want or self.share - told > 0.05 or self.share == 1 and told < 1):
                    told = self.share
                    got = self._read(data, *self._last)
                    with self._lock:
                        self._got = got
        except (OSError, ValueError) as error:
            self.error = f"{s.path.name} cannot be read: {error}"

    def _begin(self, want) -> None:
        self._last = _, first_s, last_s, most, filters = want
        a, b = self.source.between(first_s, last_s)
        span = (a, b) if a < b and (b - a) // BIN < most // 2 else None  # the bins would be too coarse for so few samples
        if span != self._span:
            self._span, self._few = span, {}
        used = set(filters.values())
        self._filtered = {key: v for key, v in self._filtered.items() if key[1] in used}

    def _go_on(self, data) -> bool:
        """One step of what is still to be done, first of all for the screen. False: nothing is."""
        reading = self.done < self.bins
        try:
            if few := self._few_missing():
                self._filter_few(data, *few)
            elif reading and self._raw_is_shown():
                self._overview(data)
            elif (missing := self._missing(*self._on_screen())) or not reading and (missing := self._missing(0, self.bins)):
                self._filter(data, *missing)
            elif reading:
                self._overview(data)
            else:
                return False
        except _Later:
            pass  # this piece is still missing, so it is done again
        return True

    def _raw_is_shown(self) -> bool:
        return any(c not in self._last[4] for c in self._last[0])

    def _on_screen(self) -> tuple[int, int]:
        """The bins that the plot is drawn from."""
        if self._span:
            return 0, 0
        a, b = self.source.between(*self._last[1:3])
        return a // BIN, -(-b // BIN)

    def _share(self) -> float:
        raw = self.done / self.bins if self.bins and self._raw_is_shown() else 1.0
        filters = self._last[4]
        if self._span:
            there = [(c, f) in self._few for c, f in filters.items()]
        else:
            there = [t for c, f in filters.items() for t in self._pieces(c, f, *self._on_screen())[1]]
        return min(raw, sum(there) / len(there) if there else 1.0)

    def _overview(self, data) -> None:
        """The next piece of it."""
        n = max(1, AT_ONCE // (self.source.dtype.itemsize * BIN * self.source.count))
        a, b = self.done, min(self.bins, self.done + n)
        block = np.asarray(data[a * BIN:b * BIN])
        whole = len(block) // BIN
        parts = block[:whole * BIN].reshape(whole, BIN, self.source.count)
        self._low[a:a + whole], self._high[a:a + whole] = lowest(parts, axis=1), highest(parts, axis=1)
        if whole < b - a:
            self._low[b - 1], self._high[b - 1] = lowest(block[whole * BIN:], axis=0), highest(block[whole * BIN:], axis=0)
        self.done = b

    # ------------------------------------------------------------------ filtered signals
    def _pieces(self, channel: int, f: Filter, first: int, last: int) -> tuple[int, np.ndarray]:
        """The pieces with these bins: the number of the first one, and which of them are there."""
        size = self._size(f)
        if (channel, f) not in self._filtered:
            self._filtered[channel, f] = _Filtered(self.bins, -(-self.bins // size))
        return first // size, self._filtered[channel, f].there[first // size:-(-last // size)]

    def _size(self, f: Filter) -> int:
        """Bins of a piece: with what the filter needs at both ends it is long enough that little is computed twice, and has a length that is quick."""
        lead = self._lead(f)
        return (max(SHORTEST, 1 << int(np.ceil(np.log2(8 * lead)))) - 2 * lead) // BIN

    def _lead(self, f: Filter) -> int:
        """Samples that the filter needs before and after the ones that are wanted."""
        return int(np.ceil(f.lead_s * self.source.rate)) + 1

    def _missing(self, first: int, last: int) -> tuple | None:
        """(filter, number of the piece, channels) that is still to be computed for these bins."""
        filters = self._last[4]
        for f in dict.fromkeys(filters.values()):
            channels = [c for c, g in filters.items() if g == f]
            pieces = [self._pieces(c, f, first, last) for c in channels]
            there = np.array([t for _, t in pieces])
            if not there.all():
                k = int(np.argmin(there.all(axis=0)))
                return f, pieces[0][0] + k, [c for c, t in zip(channels, there) if not t[k]]
        return None

    def _few_missing(self) -> tuple | None:
        """(filter, channels) that is still to be computed for the samples on the screen."""
        missing = {c: f for c, f in self._last[4].items() if (c, f) not in self._few} if self._span else {}
        return next(((f, [c for c, g in missing.items() if g == f]) for f in missing.values()), None)

    def _filter(self, data, f: Filter, piece: int, channels) -> None:
        """Computes this piece, of as many of the channels as is done quickly."""
        size = self._size(f)
        first, last = piece * size, min(self.bins, (piece + 1) * size)
        channels, y = self._through(data, first * BIN, min(self.source.samples, last * BIN), channels, f)
        starts = np.arange(0, y.shape[1], BIN)
        for c, low, high in zip(channels, np.minimum.reduceat(y, starts, axis=1), np.maximum.reduceat(y, starts, axis=1)):
            kept = self._filtered[c, f]
            kept.low[first:last], kept.high[first:last], kept.there[piece] = low, high, True

    def _filter_few(self, data, f: Filter, channels) -> None:
        channels, y = self._through(data, *self._span, channels, f)
        self._few.update({(c, f): of.copy() for c, of in zip(channels, y)})  # without what the filter needed around it

    def _through(self, data, a: int, b: int, channels, f: Filter) -> tuple[list, np.ndarray]:
        """The first ones of these channels, and their samples from a to b, filtered: [channels x samples]."""
        from scipy.fft import next_fast_len
        lead = self._lead(f)
        n = next_fast_len(b - a + 2 * lead, real=True)
        channels = channels[:max(1, FILTERED // n)]
        return channels, f(self._around(data, a - lead, n, channels, f), self.source.rate)[:, lead:lead + b - a]

    def _around(self, data, first: int, n: int, channels, f: Filter) -> np.ndarray:
        """n samples from this one on [channels x samples]. Before the file begins and after it has ended they go on as if mirrored at its end, so that the
        filter sees no step there. They can be some hundred megabytes, so a recording that begins, or another filter, does not wait for them: _Later."""
        s, a, b = self.source, max(0, first), min(self.source.samples, first + n)
        x, some = np.empty((len(channels), b - a), np.float32), max(1, AT_ONCE // (s.dtype.itemsize * s.count))
        for k in range(a, b, some):
            want = self._want
            if self.busy() or self._closing or want and f not in want[4].values():
                raise _Later
            x[:, k - a:k - a + some] = f.taken(s, data, k, min(b, k + some), channels)
        return np.pad(x, ((0, 0), (a - first, first + n - b)), "reflect", reflect_type="odd") if b - a < n else x

    # ------------------------------------------------------------------ what is drawn
    def _read(self, data, channels, first_s, last_s, most, filters) -> dict:
        s = self.source
        a, b = s.between(first_s, last_s)
        out = {}
        if b <= a:
            return {c: (np.zeros(0), np.zeros(0)) for c in channels}
        if self._span:
            block, step = np.asarray(data[a:b]), max(1, 2 * (b - a) // most)
            for c in channels:
                y = self._few.get((c, filters[c])) if c in filters else block[:, c]
                if y is None:
                    continue
                if step == 1:
                    out[c] = s.time(a + np.arange(len(y)), c), y * s.per_bit[c]
                else:
                    n = len(y) // step
                    parts = y[:n * step].reshape(n, step)
                    out[c] = self._both(a + step * np.arange(n), step, lowest(parts, axis=1), highest(parts, axis=1), c)
            return out
        a, end = a // BIN, -(-b // BIN)
        for c in channels:
            low, high, b = self._low[:, c], self._high[:, c], min(self.done, end)
            if f := filters.get(c):
                if not self._pieces(c, f, a, end)[1].any():
                    continue
                low, high, b = self._filtered[c, f].low, self._filtered[c, f].high, end
            step = max(1, 2 * (b - a) // most)
            n = max(0, b - a) // step
            low, high = low[a:a + n * step].reshape(n, step), high[a:a + n * step].reshape(n, step)
            out[c] = self._both(BIN * (a + step * np.arange(n)), BIN * step, lowest(low, axis=1) if n else low[:, 0:0].ravel(),
                                highest(high, axis=1) if n else high[:, 0:0].ravel(), c)
        return out

    def _both(self, at, width, low, high, channel):
        """The lowest and the highest value of each stretch, one after the other."""
        s = self.source
        return np.repeat(s.time(at + width / 2, channel), 2), np.stack([low, high], axis=1).ravel() * s.per_bit[channel]
