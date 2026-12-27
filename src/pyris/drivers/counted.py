"""What the boards have in common that number their samples: samples that got lost are noticed and filled."""

from __future__ import annotations

import time

import numpy as np

from ..engine.ephys.device import ElectrodeBoard

LONGEST_GAP_S = 10.0  # a longer one is an error
CLOCK_S = 1.0  # the clocks of board and computer are compared anew after this
WRAP = 1 << 32  # the boards count with 32 bits: after 40 hours at 30 kHz they begin at 0 again


class CountedBoard(ElectrodeBoard):
    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self._next, self._taken, self._seen, self._at = 0, 0, None, None

    def begin(self, first: int | None) -> None:
        """Sampling has started. first: number that the board gives to the first sample, None if any."""
        self._next, self._taken, self._at = first, 0, None
        self.lost, self._last, self._seen = 0, None, time.perf_counter()
        self._first_at, self._firsts, self._newer = self._seen, (np.inf, np.inf), self._seen + CLOCK_S  # when the first sample was taken

    def ended(self) -> None:
        self._seen = None

    def numbers(self, times: np.ndarray, per_s: float) -> np.ndarray:
        """Of the samples, for a board that does not number them but says when it took each (int64, per_s in a second). Counted from sample to sample, because
        its clock is not exactly that of the samples. Two samples are never the same one, also if that clock was set back a little."""
        last, number = self._at or (int(times[0]) - round(per_s / self.rate), -1)
        steps = np.maximum(1, np.rint(np.diff(times, prepend=last) * (self.rate / per_s)).astype(np.int64))
        out = number + np.cumsum(steps)
        self._at = int(times[-1]), int(out[-1])
        return out

    def in_order(self, at: np.ndarray, samples: np.ndarray) -> np.ndarray:
        """The samples with the numbers at (int64). What is missing gets the values before it, so that the time stays right."""
        steps = np.diff(at, prepend=at[0] - 1 if self._next is None else self._next - 1) % WRAP
        missing = int(steps.sum()) - len(at)
        if (steps < 1).any() or missing > LONGEST_GAP_S * self.rate:
            raise RuntimeError("The samples of the board are not in order.")
        self._next = int(at[-1]) + 1
        self._taken += len(at) + missing
        self._compare(time.perf_counter())
        if not missing:
            self._last = samples[-1:]
            return samples
        before = samples[:1] if self._last is None else self._last
        self.lost += missing
        self._last = samples[-1:]
        repeat = np.ones(len(samples) + 1, int)
        repeat[:-1] = steps  # the sample before each step stands for those that are missing
        return np.repeat(np.concatenate([before, samples]), repeat, axis=0)[1:]

    def _compare(self, now: float) -> None:
        """When was the first sample taken, by the clock of the computer? Samples come late by different times, because the board sends many at
        once, so those that came quickest count. Not for ever, because no two clocks go exactly alike."""
        self._seen, at = now, now - self._taken / self.rate
        if now > self._newer:
            self._newer, self._firsts = now + CLOCK_S, (self._firsts[1], np.inf)
        self._firsts = self._firsts[0], min(self._firsts[1], at)
        self._first_at = min(self._firsts)

    def now(self) -> int:
        """Boards do not tell it: from the clock of the computer. The time that the quickest sample needs to get here is not in it."""
        return self._taken if self._seen is None else max(self._taken, int((time.perf_counter() - self._first_at) * self.rate))
