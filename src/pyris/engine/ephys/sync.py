"""The random pulse that aligns two recordings. HACER-MAN gave it to the EEG board and to the auxiliary recorder, and load_EEG.m of calliope looks
for its rising edges in both. In a recording of the lab the line was high and low for a random time each, evenly spread from 0.5 to 1 s, so any
stretch of some pulses is found in only one place of the other recording.
"""

from __future__ import annotations

import numpy as np


class RandomPulses:
    def __init__(self, s: dict, rng=None):
        self.times = float(s["shortest_s"]), float(s["longest_s"])
        self.rng = rng or np.random.default_rng()
        self.high, self._next = False, None

    def due(self, now: float) -> bool | None:
        """The new state of the line if it has to change now, else None. now: any clock in s."""
        if self._next is None:
            self._next = now
        if now < self._next:
            return None
        self.high = not self.high
        self._next = now + self.rng.uniform(*self.times)
        return self.high
