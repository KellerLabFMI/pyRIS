"""Finds the moment of a trigger in the inputs, block by block. The result does not depend on the size of the blocks."""

from __future__ import annotations

import math

import numpy as np

from ..licks.task import Steady
from ..stim.events import Events
from .settings import ABOVE, BELOW, TRACE


class Crossing:
    """A trace goes above or below a level, or comes between two, and stays there."""

    def __init__(self, t: dict, names: list[str], rate: float):
        self.column, self.goes = names.index(t["channel"]), t["goes"]
        self.low, self.high = float(t["level_v"]), float(t["to_v"])
        self._last = math.nan
        self._steady = Steady(round(float(t["stays_ms"]) / 1000 * rate))

    def there(self, v: np.ndarray) -> np.ndarray:
        return v > self.low if self.goes == ABOVE else v < self.low if self.goes == BELOW else (v >= self.low) & (v <= self.high)

    def feed(self, block: np.ndarray) -> np.ndarray:
        """block: values, [samples x channels]. Returns the samples of this block at which the trigger comes. A value that is missing (nan) is taken to be as the
        one before it, and until there is one nothing begins."""
        v = block[:, self.column]
        if (gone := np.isnan(v)).any():
            have = np.flatnonzero(~gone)
            if math.isnan(self._last):
                if not len(have):
                    return have
                self._last = v[have[0]]
            before = np.maximum.accumulate(np.where(gone, -1, np.arange(len(v))))
            v = np.where(before >= 0, v[before], self._last)
        if len(v):
            self._last = v[-1]
        return self._steady.feed(self.there(v))[0]


def make(t: dict, cfg: dict, names: list[str], rate: float):
    """The finder for these settings; not for a script (script.py)."""
    if t["starts"] == TRACE:
        return Crossing(t, names, rate)
    return Events({**t, "when": t["starts"]}, {**cfg, "channels": [{"name": n} for n in names]}, rate)
