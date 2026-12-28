"""What files with fluorescence lifetimes (FLIM) have in common: for each pixel the photons in each step of time after the laser pulse. The images of the data
viewer are the photons of all steps together; the window Lifetimes takes the steps (twophoton/flim/saved.py)."""

from __future__ import annotations

import numpy as np

from .other import File, Part

UNSURE = "tried only with files made by hand"  # beside a kind of file for which there was no real one


class LifetimeFile(File):
    """histogram() in place of plane()."""

    unit = ""  # that timed the photons, in words

    def __init__(self, path):
        super().__init__(path)
        self._last = (None, None)  # the last histogram, for the images and the lifetimes of the same place

    def clock_of(self, part: Part) -> tuple[float, float, int]:
        """(step in ps, time from one laser pulse to the next in ns, pulses for which the steps go on). 0 ns: the file does not say it."""
        raise NotImplementedError

    def histogram(self, part: Part, channel: int, time: int, depth: int) -> np.ndarray:
        """[line, pixel, step] photons."""
        raise NotImplementedError

    def steps(self, part: Part, channel: int, time: int, depth: int) -> np.ndarray:
        """The same, for any thread, and kept for the next one that asks."""
        with self.lock:
            key = (id(part), channel, time, depth)
            if self._last[0] != key:
                self._last = (None, None)  # not two of them at the same time: one can have 100 MB
                self._last = (key, self.histogram(part, channel, time, depth))
            return self._last[1]

    def summed(self, part: Part, channel: int, times: range, depth: int):
        """Pieces (first line, [line, pixel, step]) that together have all photons of these times at this depth."""
        for time in times:
            if (time, depth) not in part.missing:
                yield 0, self.steps(part, channel, time, depth)

    def plane(self, part, channel, time, depth, y0, y1):
        return self.steps(part, channel, time, depth).sum(axis=2, dtype=np.uint32)
