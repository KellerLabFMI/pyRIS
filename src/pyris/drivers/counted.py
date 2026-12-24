"""What the boards have in common that number their samples: samples that got lost are noticed and filled."""

from __future__ import annotations

import time

import numpy as np

from ..engine.ephys.device import ElectrodeBoard

LONGEST_GAP_S = 10.0  # a longer one is an error


class CountedBoard(ElectrodeBoard):
    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self._next, self._first, self._seen = 0, 0, None

    def begin(self, first: int | None) -> None:
        """Sampling has started. first: number that the board gives to the first sample, None if any."""
        self._next, self._first = first, first or 0
        self.lost, self._last, self._seen = 0, None, time.perf_counter()

    def ended(self) -> None:
        self._seen = None

    def in_order(self, at: np.ndarray, samples: np.ndarray) -> np.ndarray:
        """The samples with the numbers at (int64). What is missing gets the values before it, so that the time stays right."""
        self._seen = time.perf_counter()
        if self._next is None:
            self._next = self._first = int(at[0])
        steps = np.diff(at, prepend=self._next - 1)
        self._next = int(at[-1]) + 1
        if (steps == 1).all():
            self._last = samples[-1:]
            return samples
        missing = int(steps.sum()) - len(at)
        if (steps < 1).any() or missing > LONGEST_GAP_S * self.rate:
            raise RuntimeError("The samples of the board are not in order.")
        before = samples[:1] if self._last is None else self._last
        self.lost += missing
        self._last = samples[-1:]
        repeat = np.ones(len(samples) + 1, int)
        repeat[:-1] = steps  # the sample before each step stands for those that are missing
        return np.repeat(np.concatenate([before, samples]), repeat, axis=0)[1:]

    def now(self) -> int:
        """Boards do not tell it: counted on from the newest samples."""
        taken = (self._next or self._first) - self._first
        return taken if self._seen is None else taken + int((time.perf_counter() - self._seen) * self.rate)
