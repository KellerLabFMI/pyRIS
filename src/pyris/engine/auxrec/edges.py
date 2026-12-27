"""When the digital channels of the auxiliary recorder went up and down, told to the other programs on the same computer. No Qt.

A behaviour camera gives a pulse for each exposure. The recorder has it on a channel like any other signal, and here the camera's program gets the edges, counted in
samples of the board, so that a time is exact against everything else that the recorder has (behaviour/exposures.py).

    recorder:  tells = EdgeTeller(places); tells.begin(rate); tells.feed(high); ...; tells.end()
    other:     hears = EdgeHearer(place(...)); edges, known, since, problem = hears.look()

Each channel has a small piece of memory with a name, as the start signal (start_signal.py, which also says why no lock is needed): nobody waits. All channels but analog
ones are told, so nothing has to be entered at the recorder.
"""

from __future__ import annotations

import re
import secrets
import time

import numpy as np

from .start_signal import SILENT_BLOCKS, SILENT_S, BlockClock, memory

TRIGGER = "trigger"  # the channel with the start signal is told under this name, whatever it is called
PLACES = 16384  # edges that are kept: 16 s at 500 pulses per second
_OWNER, _LISTENS, _COUNT, _ROUND, _FIRST, _NUMBERS = range(6)
_KNOWN, _START, _RATE, _BLOCK_S, _AT, _TIMES = range(6)  # known: samples; start: time of the first one; at: when that was written
SIZE = 8 * (_NUMBERS + _TIMES + PLACES)


def place(teller: str, name: str) -> str:
    """The name of the memory for a channel. teller: start_signal.name_for() of the recorder."""
    return f"{teller}-{re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')}"


class _Shared:
    def __init__(self, name: str):
        shared = memory(name, SIZE)
        self.numbers = np.ndarray((_NUMBERS,), np.int64, shared)
        self.times = np.ndarray((_TIMES,), np.float64, shared, 8 * _NUMBERS)
        self.edges = np.ndarray((PLACES,), np.int64, shared, 8 * (_NUMBERS + _TIMES))  # 2 x sample, and 1 more if it went up

    def heard(self, now: float) -> bool:
        silent = max(SILENT_S, SILENT_BLOCKS * float(self.times[_BLOCK_S]))
        return bool(self.numbers[_LISTENS]) and -silent < now - float(self.times[_AT]) < silent


class _Channel(_Shared):
    """The side of the recorder, for one channel."""

    def begin(self, me: int, rate: float, block_s: float) -> None:
        if self.numbers[_OWNER] != me and self.heard(time.perf_counter()):
            raise RuntimeError("another recorder on this computer does that already")
        self.high = None
        self.numbers[_LISTENS] = 0
        self.times[:] = 0
        self.times[_RATE], self.times[_BLOCK_S] = rate, block_s
        self.numbers[_OWNER] = me
        self.numbers[_FIRST] = self.numbers[_COUNT]
        self.numbers[_ROUND] += 1

    def feed(self, high: np.ndarray, before: int, start: float, now: float) -> None:
        """before: samples before these"""
        if len(high):
            at = np.flatnonzero(high[1:] != high[:-1]) + 1
            if self.high is not None and self.high != high[0]:
                at = np.concatenate([[0], at])
            if len(at):
                at, n = at[-PLACES:], int(self.numbers[_COUNT])
                self.edges[(n + np.arange(len(at))) % PLACES] = 2 * (before + at) + high[at]
                self.numbers[_COUNT] = n + len(at)
            self.high = bool(high[-1])
        self.times[_START] = start
        self.times[_KNOWN] = before + len(high)
        self.times[_AT] = now
        self.numbers[_LISTENS] = 1


class EdgeTeller:
    """The side of the recorder."""

    def __init__(self, places):
        """places: place() of each channel, in the order of feed()."""
        self._me = 1 + secrets.randbits(62)
        self._channels = [_Channel(p) for p in places]

    def begin(self, rate: float, block_s: float) -> None:
        """Listening starts. RuntimeError if another recorder on this computer tells already."""
        self._clock, self._samples = BlockClock(rate), 0
        for c in self._channels:
            c.begin(self._me, rate, block_s)

    def feed(self, high: np.ndarray, now: float | None = None) -> None:
        """The next samples [samples x channels], as soon as they have been read. now: for tests"""
        now = time.perf_counter() if now is None else now
        before, self._samples = self._samples, self._samples + len(high)
        start = self._clock.start(self._samples, now)
        for k, c in enumerate(self._channels):
            c.feed(high[:, k], before, start, now)

    def end(self) -> None:
        for c in self._channels:
            if c.numbers[_OWNER] == self._me:
                c.numbers[_LISTENS] = 0


class Edges:
    """samples: when the channel changed, counted from the first sample of the recorder; up: whether it went up. start: time of that first sample
    (time.perf_counter), as it is known now; rate: samples per second."""

    def __init__(self, coded: np.ndarray, start: float, rate: float):
        self.samples, self.up, self.start, self.rate = coded >> 1, (coded & 1).astype(bool), start, rate

    @property
    def times(self) -> np.ndarray:
        return self.start + self.samples / self.rate


class EdgeHearer(_Shared):
    """The side of a program that needs the edges."""

    SILENT = "the auxiliary recorder on this computer is not listening"

    def __init__(self, name: str):
        """name: as from place()"""
        super().__init__(name)
        self._round, self._next = None, 0

    def look(self, now: float | None = None) -> tuple[Edges, float, float | None, str]:
        """(edges since the last look, known, since, problem). known: there are no others up to this time. since: the recorder counts anew, or edges were missed: what
        was heard before does not go on, and all edges are known from this time on; None: it goes on. problem: why nothing is heard."""
        now = time.perf_counter() if now is None else now
        nothing = np.zeros(0, np.int64)
        if not self.heard(now):
            return Edges(nothing, 0.0, 1.0), 0.0, None, self.SILENT
        this_round, count = int(self.numbers[_ROUND]), int(self.numbers[_COUNT])
        start, rate, known = float(self.times[_START]), float(self.times[_RATE]), float(self.times[_KNOWN])
        since = None
        if this_round != self._round:
            self._round, self._next, since = this_round, int(self.numbers[_FIRST]), start
        if count - self._next > PLACES // 2:  # the older half may be written over just now
            self._next = count - PLACES // 2
            since = start + (int(self.edges[self._next % PLACES]) >> 1) / rate
        coded = self.edges[np.arange(self._next, count) % PLACES].copy() if count > self._next else nothing
        self._next = count
        return Edges(coded, start, rate), start + known / rate, since, ""
