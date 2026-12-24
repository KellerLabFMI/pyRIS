"""Finished recordings of the ePhys program, to be shown in line with the images of the same stack ID. Read only, no Qt.

    sources = find("S1-T350012", folders)      # EEG, LFP, patch clamp: whatever is there
    sources[0].line_up(seconds)                # how long the images lasted, by the clock of the imaging computer
    reader = Reader(sources[0])
    reader.want(channel, first_s, last_s)      # returns at once
    t, values = reader.take()                  # once it has been read, else None

Times are s from the start trigger, as in the traces of the images. That trigger is recorded by the board, so the beginning is exact to a sample (or to
about 5 ms, where the program watches it). The clocks of two boards differ by some ten millionths: 0.1 s after an hour. The end of the
trigger shows by how much, and the times are stretched by that.

A file is long (30 kHz, many channels), so the lowest and the highest value of each BIN samples are read first, of all channels together. Any
stretch of the recording can then be drawn at once, without missing a spike; a short one is read from the file itself.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

import numpy as np

from ..files import record_folder

BIN = 256  # samples
AT_ONCE = 4_000_000  # bytes that are read before the reader looks whether something else is wanted
CLOCKS = 3e-4  # two clocks differ by less than this share
END_S = 0.03  # the trigger goes low so much earlier or later than the last image ends


class Source:
    """The raw data of one board in one recording."""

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
        self.start, self.stop = trigger.get("high_at_sample"), trigger.get("low_at_sample")
        self.known = self.start is not None  # when the start trigger came
        self.start = int(self.start or 0)
        self.stretch, self.words = 1.0, ""
        self.line_up(None)

    def line_up(self, seconds: float | None) -> None:
        """seconds: how long the images lasted, by their own clock. None: not known."""
        self.stretch = 1.0
        if not self.known:
            self.words = "Not lined up: its files do not say when the start trigger came. The first sample is at 0 s"
            return
        high = 0.0 if self.stop is None else (self.stop - self.start) / self.rate
        if high <= 0 or not seconds:
            self.words = "Lined up by the start trigger"
        elif abs(seconds - high) <= END_S + CLOCKS * seconds:
            self.stretch = seconds / high
            self.words = "Lined up by the start trigger and its end"
        else:
            self.words = f"Lined up by the start trigger. Its end is not used: it was high for {high:.2f} s, the images last {seconds:.2f} s"

    @property
    def span(self) -> tuple[float, float]:
        """First and last time."""
        return self.time(0), self.time(self.samples)

    def time(self, sample):
        return (sample - self.start) / self.rate * self.stretch

    def sample(self, t: float) -> int:
        return int(np.clip(round(t / self.stretch * self.rate) + self.start, 0, self.samples))


def folders_of(text: str) -> list[Path]:
    """The setting ephys_folders: one or several, with ; between them."""
    return [Path(f.strip()) for f in str(text or "").split(";") if f.strip()]


def find(base: str, folders) -> tuple[list[Source], list[str]]:
    """The ePhys files of the recording `base` in these folders or in the subfolder of its stack ID, and what is wrong with others."""
    out, problems, seen = [], [], set()
    for folder in dict.fromkeys(f for one in folders for f in (Path(one), record_folder(one, base))):
        try:
            paths = sorted(folder.glob(f"{base}_*.oebin"))
        except OSError:
            continue
        for path in paths:
            if path.name in seen:
                continue
            seen.add(path.name)
            try:
                out.append(Source(path))
            except (OSError, ValueError) as error:
                problems.append(f"the ePhys data cannot be read: {error}")
    return out, problems


class Reader:
    """Reads one source in a thread of its own."""

    IDLE_S = 2.0  # then its thread ends, until something is wanted again

    def __init__(self, source: Source, busy=lambda: False):
        """busy: nothing is read meanwhile."""
        self.source, self.busy, self.error = source, busy, ""
        self.bins = -(-source.samples // BIN)
        self._low = np.zeros((self.bins, source.count), np.int16)
        self._high = np.zeros((self.bins, source.count), np.int16)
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
                self._thread = threading.Thread(target=self._run, name="ephys traces", daemon=True)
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
            data = np.memmap(s.path, "<i2", "r", shape=(s.samples, s.count))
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
        n = max(1, AT_ONCE // (2 * BIN * self.source.count))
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
