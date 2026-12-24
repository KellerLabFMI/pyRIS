"""Signals of finished recordings, to be shown in line with the images of the same stack ID, or alone. Read only, no Qt.

    sources, problems = find("S1-T350012", folders)      # EEG, LFP, patch clamp, fibers, auxiliary recorder: whatever is there
    sources[0].line_up(seconds)                # how long the images lasted, by the clock of the imaging computer
    reader = Reader(sources[0])
    reader.want(channel, first_s, last_s)      # returns at once
    t, values = reader.take()                  # once it has been read, else None

  Board      raw data of electrodes and patch clamp (.oebin and .dat, see oefile.py)
  Recorder   the auxiliary recorder (.lvd and .ach, see auxrec/lvdfile.py), also of the LabVIEW program AuxRec
  Fibers     the traces of a fiber recording (_aux.h5, see fiber/fiberfile.py)

Times are s from the start trigger of the images, as in their traces. That trigger is recorded by the board, so the beginning is exact to a sample (or to
about 5 ms, where the program watches it). The clocks of two boards differ by some ten millionths: 0.1 s after an hour. The end of the
trigger shows by how much, and the times are stretched by that. If the board has started the recording, the images began a little later than
itself, and its list of the pulses counts from its own start: from_start().

A file is long (30 kHz, many channels), so the lowest and the highest value of each BIN samples are read first, of all channels together. Any
stretch of the recording can then be drawn at once, without missing a spike; a short one is read from the file itself.
"""

from __future__ import annotations

import csv
import glob
import json
import threading
from pathlib import Path

import numpy as np

from ..auxrec.lvdfile import HEAD, read_ach, read_head
from ..files import record_folder
from ..stim.rows import Row

BIN = 256  # samples
AT_ONCE = 4_000_000  # bytes that are read before the reader looks whether something else is wanted
CLOCKS = 3e-4  # two clocks differ by less than this share
END_S = 0.03  # the trigger goes low so much earlier or later than the last image ends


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

    def time(self, sample):
        return (sample - self.start) / self.rate * self.stretch

    def from_start(self, seconds):
        """The time of something that was so long after its own start, as the pulses that it has given."""
        return self.time(self.own + seconds * self.rate)

    def sample(self, t: float) -> int:
        return int(np.clip(round(t / self.stretch * self.rate) + self.start, 0, self.samples))

    def data(self):
        """All samples [samples x channels], read when they are used."""
        return np.memmap(self.path, self.dtype, "r", offset=self.offset, shape=(self.samples, self.count))

    def together(self, channel: int) -> bool:
        """It is one of many electrodes, which are drawn on one scale."""
        return False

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
            self.rate, self.count = float(stream["sample_rate"]), int(stream["num_channels"])
            self.channels = [(str(c["channel_name"]), str(c.get("units") or "uV")) for c in stream["channels"]]
            self.per_bit = np.array([float(c["bit_volts"]) for c in stream["channels"]])
        except (KeyError, IndexError, TypeError, ValueError) as error:
            raise ValueError(f"{path.name} is not a description of raw data: {type(error).__name__} {error}") from None
        if len(self.channels) != self.count or self.count < 1 or self.rate <= 0:
            raise ValueError(f"{path.name} contradicts itself")
        self.path = path.with_suffix(".dat")
        self.kind = path.stem.rpartition("_")[2]  # EEG, LFP, patch
        self.samples = self.path.stat().st_size // (2 * self.count)
        trigger = about.get("start_trigger") or {}
        self.own = trigger.get("high_at_sample")
        if "start_trigger_of_images" in about:  # it was started here
            self.rough = about["start_trigger_of_images"] is None
            trigger = about["start_trigger_of_images"] or trigger
        self.start, self.stop = trigger.get("high_at_sample"), trigger.get("low_at_sample")
        self._ready()

    def together(self, channel: int) -> bool:
        return self.kind != "patch" and self.channels[channel][1] == "uV"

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

    def data(self):
        return self._values


def folders_of(text: str) -> list[Path]:
    """The setting ephys_folders: one or several, with ; between them."""
    return [Path(f.strip()) for f in str(text or "").split(";") if f.strip()]


KINDS = ((Board, "_*.oebin", "the ePhys data"), (Fibers, "_aux.h5", "the traces of the fibers"), (Recorder, ".lvd", "the auxiliary recording"))


def places_of(base: str, folders) -> list[Path]:
    """These folders, and in each of them the subfolder of the stack ID."""
    return list(dict.fromkeys(f for one in folders for f in (Path(one), record_folder(one, base))))


def find(base: str, folders) -> tuple[list[Source], list[str]]:
    """The signals of the recording `base` in these folders or in the subfolder of its stack ID, and what is wrong with others."""
    out, problems, seen = [], [], set()
    for make, ending, words in KINDS:
        for folder in places_of(base, folders):
            try:
                paths = sorted(folder.glob(glob.escape(base) + ending))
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
        self._want = self._got = self._last = self._thread = None
        self._lock, self._wake, self._closing = threading.Lock(), threading.Event(), False

    @property
    def share(self) -> float:
        """Of the recording that is read."""
        return self.done / self.bins if self.bins else 1.0

    def want(self, channels, first_s: float, last_s: float, most: int = 2000) -> None:
        """These channels between two times, with at most about `most` points each. The newest wish counts."""
        if self.error or self._closing:
            return
        with self._lock:
            self._want = (tuple(channels), float(first_s), float(last_s), int(most))
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="signals", daemon=True)
                self._thread.start()
        self._wake.set()

    def take(self) -> dict | None:
        """{channel: (seconds, values)} once for each wish, and again while the overview is being read. Else None."""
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
                    self._last = want
                elif self.done < self.bins:
                    self._overview(data)
                elif not self._wake.wait(self.IDLE_S):
                    with self._lock:
                        if self._want is None:
                            self._thread = None
                            return
                else:
                    self._wake.clear()
                    continue
                if self._last and (want or self.share - told > 0.05 or self.done == self.bins and told < 1):
                    told = self.share
                    got = self._read(data, *self._last)
                    with self._lock:
                        self._got = got
        except (OSError, ValueError) as error:
            self.error = f"{s.path.name} cannot be read: {error}"

    def _overview(self, data) -> None:
        """The next piece of it."""
        n = max(1, AT_ONCE // (self.source.dtype.itemsize * BIN * self.source.count))
        a, b = self.done, min(self.bins, self.done + n)
        block = np.asarray(data[a * BIN:b * BIN])
        whole = len(block) // BIN
        parts = block[:whole * BIN].reshape(whole, BIN, -1)
        self._low[a:a + whole], self._high[a:a + whole] = parts.min(axis=1), parts.max(axis=1)
        if whole < b - a:
            self._low[b - 1], self._high[b - 1] = block[whole * BIN:].min(axis=0), block[whole * BIN:].max(axis=0)
        self.done = b

    def _read(self, data, channels, first_s, last_s, most) -> dict:
        s = self.source
        a, b = s.sample(first_s), s.sample(last_s)
        out = {}
        if b <= a:
            return {c: (np.zeros(0), np.zeros(0)) for c in channels}
        if (b - a) // BIN < most // 2:  # so short that the overview is too coarse
            block = np.asarray(data[a:b])
            step = max(1, 2 * (b - a) // most)
            for c in channels:
                y = block[:, c]
                if step == 1:
                    out[c] = s.time(a + np.arange(len(y))), y * s.per_bit[c]
                else:
                    n = len(y) // step
                    parts = y[:n * step].reshape(n, step)
                    out[c] = self._both(a + step * np.arange(n), step, parts.min(axis=1), parts.max(axis=1), c)
            return out
        a, b = a // BIN, min(self.done, -(-b // BIN))
        step = max(1, 2 * (b - a) // most)
        for c in channels:
            n = max(0, b - a) // step
            low, high = (v[a:a + n * step, c].reshape(n, step) for v in (self._low, self._high))
            out[c] = self._both(BIN * (a + step * np.arange(n)), BIN * step, low.min(axis=1) if n else low[:, 0:0].ravel(),
                                high.max(axis=1) if n else high[:, 0:0].ravel(), c)
        return out

    def _both(self, at, width, low, high, channel):
        """The lowest and the highest value of each stretch, one after the other."""
        s = self.source
        return np.repeat(s.time(at + width / 2), 2), np.stack([low, high], axis=1).ravel() * s.per_bit[channel]
