"""Signals of a file that was not made by pyRIS, of a fixed rate, read when they are used: Pieces, for the recordings of electrodes and cells of other programs.

A recording can have pauses: a new file every minute, sweeps, triggers, lost samples. Its samples are counted through without them, and each piece between
two pauses knows the time of its first one. So a trace has its gaps at the right time, however long they were.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np

from ..ephys.trace import Source
from ..stim.rows import Row
from .signals import AT_FIRST

MOST_CHANNELS = 20_000  # of a file: more are a damaged one
MOST_PIECES = 20_000
MOST_WORDS = 30  # so many different words are a line each. More are one line together
MOST_TO_SEARCH = 2 << 30  # bytes that are read to find when a digital line changed, before anything is shown
MOST_CHANGES = 1_000_000
AT_ONCE = 1 << 20
BIN_S = 0.1  # in which spikes are counted
MOST_COUNTS = 50_000_000  # in memory
FROM_FIRST = "Times from the first sample"
MICRO = {"µv": "uV", "μv": "uV", "microvolts": "uV", "volts": "V", "millivolts": "mV"}


@dataclass
class Piece:
    count: int  # samples
    at: float  # time of the first one, s
    read: Callable  # (first, behind the last): [samples x channels], as they are in the file


class Pieces(Source):
    """The channels of one device that have the same rate."""

    def __init__(self, path, kind: str, channels: list, per_bit, rate: float, pieces: list[Piece], dtype=np.int16, electrodes=(), label: str = "", words: str = FROM_FIRST,
                 rows=(), offset=None, cells=()):
        """channels: name and unit of each. per_bit: what one step of the numbers is. offset: is added to the numbers before that, of each channel.
        electrodes: the numbers of the channels that are one of many electrodes. cells: of those that can be filtered, too, but have a scale of their own. rows: what was recorded beside them as moments."""
        self.path, self.kind, self.label, self.rate = Path(path), kind, label or kind, float(rate)
        pieces = [p for p in pieces if p.count > 0]
        if not 0 < self.rate < 1e9 or not channels or len(channels) > MOST_CHANNELS or len(pieces) > MOST_PIECES:
            raise ValueError(f"{self.path.name} is damaged: it says that it has {len(channels):,} channels at {self.rate:g} Hz, in {len(pieces):,} parts.")
        self.channels, self.count = [(str(name), MICRO.get(str(unit).lower(), str(unit))) for name, unit in channels], len(channels)
        self.per_bit = np.broadcast_to(np.asarray(per_bit, float), self.count).copy()
        self._shift = None if offset is None or not np.any(offset) else np.broadcast_to(np.asarray(offset, float), self.count)
        dtype = np.dtype(dtype)
        if self._shift is not None and dtype == np.uint16 and (self._shift == -32768).all():
            dtype = np.dtype(np.int16)  # the same numbers, with 0 in the middle
        elif self._shift is not None or dtype not in (np.dtype(np.int16), np.dtype(np.int8), np.dtype(np.float32)):
            dtype = np.dtype(float)
        self.dtype, self._pieces, self._words, self._rows = dtype, sorted(pieces, key=lambda p: p.at), words, list(rows)
        self._starts = np.cumsum([0, *(p.count for p in self._pieces)])
        self._at = np.array([p.at for p in self._pieces] or [0.0])
        self.samples, self._electrodes, self._cells = int(self._starts[-1]), set(electrodes), set(cells)
        self.at_first = list(range(min(AT_FIRST, self.count)))
        self.start, self.stop = 0, None
        self._ready()

    def line_up(self, seconds, of="") -> None:
        self.words = self._words

    def _piece(self, sample):
        return np.clip(np.searchsorted(self._starts, sample, "right") - 1, 0, len(self._at) - 1)

    def time(self, sample, channel: int = 0):
        k = self._piece(sample)
        return self._at[k] + (sample - self._starts[k]) / self.rate

    def from_start(self, seconds):
        return seconds

    def sample(self, t: float) -> int:
        k = max(0, int(np.searchsorted(self._at, t, "right")) - 1)
        return int(np.clip(self._starts[k] + round((t - self._at[k]) * self.rate), self._starts[k], self._starts[min(k + 1, len(self._starts) - 1)]))

    def data(self):
        return self

    def __getitem__(self, some):
        """[samples x channels] of some samples, or of some samples and channels, as those of a table."""
        some, channels = some if isinstance(some, tuple) else (some, slice(None))
        a, b, step = some.indices(self.samples)
        out, at = np.empty((max(0, b - a), self.count), self.dtype), 0
        for k in range(int(self._piece(a)), len(self._pieces)):
            first, p = int(self._starts[k]), self._pieces[k]
            if first >= b:
                break
            here = np.asarray(p.read(max(a - first, 0), min(b - first, p.count))).reshape(-1, self.count)
            if self._shift is not None:
                here = (here ^ 0x8000).view(np.int16) if self.dtype == np.int16 else here + self._shift
            out[at:at + len(here)], at = here, at + len(here)
        if at < len(out):
            raise ValueError("samples are missing at its end")
        return out[::step, channels]

    def together(self, channel: int) -> bool:
        return channel in self._electrodes

    def signals(self) -> dict[str, list[int]]:
        out: dict = {}
        for c in sorted(self._electrodes | self._cells):
            out.setdefault(self.channels[c][1], []).append(c)
        return out

    def events(self, places) -> list[Row]:
        return self._rows


def raw(path, count: int, dtype="<i2", offset: int = 0, samples: int | None = None) -> tuple[int, Callable]:
    """(how many samples there are, read) of numbers that lie in a file one sample after the other. samples: so many the file says that there are; it can be
    shorter, if it was cut off."""
    path, dtype = Path(path), np.dtype(dtype)
    if not 0 < count <= MOST_CHANNELS:
        raise ValueError(f"{path.name} is damaged: it says that it has {count:,} channels.")
    there = max(0, path.stat().st_size - offset) // (dtype.itemsize * count)
    n = there if samples is None else min(there, samples)
    values = np.memmap(path, dtype, "r", offset=offset, shape=(n, count)) if n else np.zeros((0, count), dtype)
    return n, lambda a, b: values[a:b]


def runs(numbers) -> list[tuple[int, int]]:
    """(place, number) of the first sample after each gap, and of the very first one. numbers: of all samples, one more each time except at a gap. Found by
    halves: they need not all be read."""
    n = len(numbers)
    if not n:
        return []
    found, parts = [(0, int(numbers[0]))], [(0, n - 1, int(numbers[0]), int(numbers[n - 1]))]
    while parts:
        a, b, first, last = parts.pop()
        if last - first == b - a:
            continue
        if b - a == 1:
            found.append((b, last))
            if len(found) > MOST_PIECES:
                raise ValueError("samples are missing at too many places")
            continue
        middle = (a + b) // 2
        at = int(numbers[middle])
        parts += [(middle, b, at, last), (a, middle, first, at)]
    return sorted(found)


def regular_times(at) -> tuple[float, float] | None:
    """(time of the first sample, samples per second), if each is where it has to be, to less than one sample."""
    n = at.shape[0]
    if n < 2:
        return None
    first, last = float(at[0]), float(at[n - 1])
    if not np.isfinite(last - first) or last <= first:
        return None
    hz = (n - 1) / (last - first)
    for a in range(0, n, AT_ONCE):
        here = np.asarray(at[a:a + AT_ONCE], float)
        if not np.all(np.abs((here - first) * hz - np.arange(a, a + len(here))) < 1):
            return None
    return first, hz


def changes_in(parts, rate: float, bits: int = 16) -> dict:
    """{(bit, column): (times, high)} of all digital lines that change. parts: (samples, time of the first one, read) of each piece, with a line in each bit."""
    found: dict = {}
    before = None  # also from one piece to the next
    for count, start, read in parts:
        for a in range(0, count, AT_ONCE):
            words = np.asarray(read(a, min(count, a + AT_ONCE))).astype(np.uint16)
            here = np.vstack([words[:1] if before is None else before, words])
            at, column = np.nonzero(here[1:] ^ here[:-1])
            before = words[-1:]
            for c in np.unique(column):
                rows = at[column == c]
                new, old = here[rows + 1, c], here[rows, c]
                for bit in range(bits):
                    changed = (new ^ old) >> bit & 1 != 0
                    if changed.any():
                        found.setdefault((bit, int(c)), []).append((start + (a + rows[changed]) / rate, new[changed] >> bit & 1 != 0))
    out = {key: tuple(np.concatenate(x) for x in zip(*found[key])) for key in sorted(found, key=lambda k: k[::-1])}
    return {key: some for key, some in out.items() if len(some[0]) <= MOST_CHANGES}


def lines_of(name: str, at, high) -> Row:
    """The row of a digital input. at: when it changed, rising. high: to what. It is taken to go on as it is, if its end was not seen."""
    at, high = np.asarray(at, float), np.asarray(high, bool)
    new = np.r_[True, high[1:] != high[:-1]] if len(high) else high
    at, high = at[new], high[new]
    if len(high) and not high[0]:  # high from before
        at, high = at[1:], high[1:]
    on, off = at[high], at[~high]
    return Row(name, on, np.r_[off, on[len(off):]])


def rows_of_words(at, words, name: str = "Events") -> list[Row]:
    """A line for each different word: messages, comments, markers."""
    at, words = np.asarray(at, float), [" ".join(str(w).split())[:60] or name for w in words]
    n = min(len(at), len(words))
    order = np.argsort(at[:n], kind="stable")
    order = order[np.isfinite(at[order])]
    different = list(dict.fromkeys(words[k] for k in order))
    if len(different) > MOST_WORDS:
        return [Row(name, at[order], at[order])]
    of = np.array([words[k] for k in order])
    return [Row(word, at[order][of == word], at[order][of == word]) for word in different]


def counts_of(path, rows: list[Row], words: str, kind: str = "Spikes per second", span=None) -> Pieces:
    """How often each of these rows came, so that spikes can be seen as a signal, too. The rows are its events. span: first and last time."""
    rows = [r for r in rows if len(r.on)]
    first, last = min(0.0, *(float(r.on[0]) for r in rows)), max(float(np.max(r.on)) for r in rows)
    if span is not None:
        first, last = min(first, span[0]), max(last, span[1])
    every = next((s for s in (BIN_S, 1.0, 10.0) if ((last - first) / s + 1) * len(rows) <= MOST_COUNTS), None)
    if every is None:
        raise ValueError(f"the times of the spikes in {Path(path).name} cannot be right: from {first:g} to {last:g} s.")
    n = int((last - first) / every) + 1
    counts = np.zeros((n, len(rows)), np.float32)
    for k, r in enumerate(rows):
        counts[:, k] = np.bincount(np.clip(((r.on - first) / every).astype(int), 0, n - 1), minlength=n)
    return Pieces(path, kind, [(r.name, "/s") for r in rows], 1 / every, 1 / every, [Piece(n, first, lambda a, b: counts[a:b])], np.float32, words=words, rows=rows)
