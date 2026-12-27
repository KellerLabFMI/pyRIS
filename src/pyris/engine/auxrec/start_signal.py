"""The start signal as the auxiliary recorder sees it, told to the other programs on the same computer. No Qt.

The recorder has the start signal on its trigger channel, so a program beside it (the behaviour camera) needs no wire of its own.

    recorder:  tells = Teller(NAME); tells.begin(rate, block_s); tells.feed(high); ...; tells.end()
    other:     hears = Hearer(NAME); hears.start(); changes, known, problem, gap = hears.look()

- All of it is in a small piece of memory with a name, which either side may make first. No file and no disk: the recorder never waits for anything here.
- The times are those of the edges on the board, on the clock of this computer (time.perf_counter, the same one for all programs). Samples arrive
  in blocks, some of them late, never early: the block that came soonest says best when its samples were taken. Only the last BEST_S count, because the
  clock of the board and that of the computer do not run equally fast.
- `known`: up to this time all changes have been told. Whoever sorts something by the signal waits until its time is known.
- The order of writing (change, their number, known) and of reading (known, their number, change) is what makes it safe without a lock.
"""

from __future__ import annotations

import collections
import mmap
import os
import secrets
import sys
import time

import numpy as np

NAME = "pyris-start-signal"  # one for each computer
PLACES = 64  # changes that are kept: whoever looks more rarely than that misses some, and is told
BEST_S = 10.0
SILENT_S = 1.0  # nothing new for so long, or for SILENT_BLOCKS: the recorder is not heard any more
SILENT_BLOCKS = 5
_OWNER, _LISTENS, _COUNT, _ROUND, _FIRST, _NUMBERS = range(6)  # _ROUND: how often listening began; _FIRST: the first change of the present round
_KNOWN, _BLOCK_S, _TIMES = range(3)
SIZE = 8 * (_NUMBERS + _TIMES + 3 * PLACES)


def name_for(cfg: dict, simulated: bool) -> str:
    """Empty: nothing is told. Simulated devices must not start real recordings. _start_signal: for tests."""
    return cfg.get("_start_signal") or ("" if simulated else NAME)


def _folder() -> str:
    return "/dev/shm" if os.path.isdir("/dev/shm") else "/tmp"


def forget(name: str) -> None:
    """Nobody uses it any more. Windows does this by itself."""
    if sys.platform != "win32" and os.path.exists(f"{_folder()}/{name}"):
        os.unlink(f"{_folder()}/{name}")


def memory(name: str, size: int) -> mmap.mmap:
    """Made if it is not there yet, filled with zeros."""
    if sys.platform == "win32":
        return mmap.mmap(-1, size, tagname=name)
    file = os.open(f"{_folder()}/{name}", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        os.ftruncate(file, size)
        return mmap.mmap(file, size)
    finally:
        os.close(file)


class BlockClock:
    """When the first sample was taken, from when each block of them arrived."""

    def __init__(self, rate: float):
        self._rate = rate
        self._offsets: collections.deque = collections.deque()  # (when, start of the samples as seen from this block), the best one first

    def start(self, samples: int, now: float) -> float:
        """samples: how many there are by now, with the block that has just arrived."""
        offset = now - samples / self._rate
        while self._offsets and self._offsets[-1][1] >= offset:
            self._offsets.pop()
        self._offsets.append((now, offset))
        while now - self._offsets[0][0] > BEST_S:
            self._offsets.popleft()
        return self._offsets[0][1]


class _Shared:
    def __init__(self, name: str):
        shared = memory(name, SIZE)  # goes with the last array that looks at it
        self.numbers = np.ndarray((_NUMBERS,), np.int64, shared)
        self.times = np.ndarray((_TIMES,), np.float64, shared, 8 * _NUMBERS)
        self.changes = np.ndarray((PLACES, 3), np.float64, shared, 8 * (_NUMBERS + _TIMES))  # time, high, was the edge seen

    def heard(self, now: float) -> bool:
        """Is there a recorder that listens?"""
        known = float(self.times[_KNOWN])
        silent = max(SILENT_S, SILENT_BLOCKS * float(self.times[_BLOCK_S]))
        return bool(self.numbers[_LISTENS]) and known > 0 and -silent < now - known < silent  # a time to come: from before a restart of the computer


class Teller(_Shared):
    """The side of the recorder."""

    def __init__(self, name: str = NAME):
        super().__init__(name)
        self._me = 1 + secrets.randbits(62)  # not the time: on Windows two that start together would have the same

    def begin(self, rate: float, block_s: float) -> None:
        """Listening starts. RuntimeError if another recorder on this computer tells already."""
        if self.numbers[_OWNER] != self._me and self.heard(time.perf_counter()):
            raise RuntimeError("another recorder on this computer does that already")
        self._rate, self._samples, self._high = rate, 0, None
        self._clock = BlockClock(rate)
        self.numbers[_LISTENS] = 0
        self.times[_KNOWN], self.times[_BLOCK_S] = 0.0, block_s
        self.numbers[_OWNER] = self._me
        self.numbers[_FIRST] = self.numbers[_COUNT]
        self.numbers[_ROUND] += 1

    def feed(self, high: np.ndarray, now: float | None = None) -> None:
        """The next samples, as soon as they have been read. now: for tests"""
        now = time.perf_counter() if now is None else now
        before, self._samples = self._samples, self._samples + len(high)
        start, known = self._clock.start(self._samples, now), float(self.times[_KNOWN])
        first = self._high is None
        edges = np.flatnonzero(np.diff(high, prepend=not high[0] if first else self._high)) if len(high) else ()
        for k in edges:
            n = int(self.numbers[_COUNT])
            self.changes[n % PLACES] = max(known, start + (before + int(k)) / self._rate), high[k], not (first and k == 0)
            self.numbers[_COUNT] = n + 1
        if len(high):
            self._high = bool(high[-1])
        self.times[_KNOWN] = max(known, start + self._samples / self._rate)
        self.numbers[_LISTENS] = 1

    def end(self) -> None:
        if self.numbers[_OWNER] == self._me:
            self.numbers[_LISTENS] = 0


class Hearer(_Shared):
    """The side of a program that goes by the signal."""

    SILENT = "the auxiliary recorder on this computer is not listening"

    def __init__(self, name: str = NAME):
        super().__init__(name)
        self.start()

    def start(self) -> None:
        """What was before does not matter any more."""
        self._round, self._next = None, 0

    def look(self, now: float | None = None) -> tuple[list[tuple[float, bool, bool]], float, str, bool]:
        """(changes since the last look, known, problem, gap)
        changes: (time, high, was the edge seen, or was it so already), oldest first; the first one is how it is now. known: there are no others up to
        this time. problem: why nothing is heard; known is then the present, so that nobody waits. gap: changes may have been missed."""
        now = time.perf_counter() if now is None else now
        if not self.heard(now):
            return [], now, self.SILENT, False
        this_round, known, count = int(self.numbers[_ROUND]), float(self.times[_KNOWN]), int(self.numbers[_COUNT])
        gap, fresh = False, self._round is None
        if this_round != self._round:
            self._next, gap, self._round = int(self.numbers[_FIRST]), not fresh, this_round
        if count - self._next > PLACES // 2:  # the older half may be written over just now
            self._next, gap = count - PLACES // 2, gap or not fresh
        out = []
        while self._next < count:
            t, high, seen = self.changes[self._next % PLACES].tolist()
            if t > known:
                break
            out.append((t, bool(high), bool(seen)))
            self._next += 1
        if fresh and out:  # how it came to be so was not seen from here
            out = [(known, out[-1][1], False)]
        return out, known, "", gap
