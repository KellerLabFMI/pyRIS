"""Counts the movements of the frame galvo while it is recorded, so that the next file begins with the right one.

A two-photon Main that goes on scanning lets the start signal drop when a file of images has changed (scanner.file_gap_ms), some images late. The lab's analysis takes
the first movement in an auxiliary file as image 1. So the Main says with how many movements each of its files begins (stackid.write_current), and here is
found at which sample that movement began. The signal says that there is a new file, the count says where.

An image begins when the galvo is at its first line: the first sample below half of the lowest voltage, after one above 75 % of the highest, as in the analysis
(get_frame_times of calliope and callioPY). Nothing is guessed: what cannot be counted for certain is refused, with the reason.
"""

from __future__ import annotations

import numpy as np

HIGH, LOW = 0.75, 0.5  # of the highest and the lowest voltage
KEPT_HZ = 2000.0  # a faster recording is thinned to at least so many samples per second
FEWEST = 8  # samples of a movement
EVEN = 0.25  # movements differ in length by less than this share


class CannotCount(Exception):
    """Why."""


class Movements:
    """Of one file of the recorder, from its first sample on."""

    def __init__(self, rate: float):
        self.step = max(1, int(rate // KEPT_HZ))
        self.whole = True  # the galvo was at rest when the file began; False: the file began with a movement
        self.before = 0  # movements in the files before
        self.plan: list[int] = []  # with how many movements each file of the images begins, as the Main has told it
        self._parts: list[np.ndarray] = []
        self._first = 0  # number of the first sample that is kept

    def feed(self, at: int, volts: np.ndarray) -> None:
        """volts: of the galvo from sample `at` on, directly after those before."""
        skip = -at % self.step  # always the same samples, however long the blocks are
        if len(kept := volts[skip::self.step]):
            if not self._parts:
                self._first = at + skip
            self._parts.append(kept.astype(np.float32))

    def next_file(self) -> tuple[int, int, float]:
        """(sample at which the image began with which the newest file of images begins, movements before it, volts that count as low). The sample is right to
        `step`."""
        if len(self._parts) > 1:
            self._parts = [np.concatenate(self._parts)]
        if not self._parts:
            raise CannotCount("nothing was recorded")
        v = self._parts[0]
        top, bottom = float(v.max()), float(v.min())
        if not top > 0 > bottom:
            raise CannotCount("the galvo signal does not move up and down")
        low = v < LOW * bottom
        at = np.flatnonzero(low | (v > HIGH * top))
        is_low = low[at]
        begins = at[is_low & ~np.concatenate([[False], is_low[:-1]])]
        if len(begins) < 3:
            raise CannotCount("the galvo has hardly moved")
        lengths = np.diff(begins)
        usual = float(np.median(lengths))
        if usual < FEWEST:
            raise CannotCount("the images are too fast for the sampling rate of the recorder")
        if np.abs(lengths - usual).max() > max(2, EVEN * usual):
            raise CannotCount("the galvo has not moved evenly")
        if self.whole:  # else a movement from before the file would be missing in the count
            rest = v[max(0, begins[0] - round(1.5 * usual)):max(0, begins[0] - round(0.25 * usual))]
            if len(rest) < usual or np.ptp(rest) > 0.2 * (top - bottom):
                raise CannotCount("the galvo was not at rest when the recording began")
        n = max((p - self.before for p in self.plan if 0 < p - self.before < len(begins)), default=None)
        if n is None:
            raise CannotCount("the Main has not said with which image the file begins, or has not come to it yet")
        return self._first + int(begins[n]) * self.step, self.before + n, LOW * bottom

    def after(self, sample: int, before: int, plan: list[int]) -> "Movements":
        """For the file that begins with that sample."""
        new = Movements(1.0)
        new.step, new.whole, new.before, new.plan = self.step, False, before, plan
        new.feed_all(self._first, self._parts[0], sample)
        return new

    def feed_all(self, first: int, volts: np.ndarray, sample: int) -> None:
        skip = max(0, -(-(sample - first) // self.step))
        self._first, self._parts = first + skip * self.step, [volts[skip:]]
