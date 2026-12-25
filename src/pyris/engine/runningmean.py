"""The mean of the last frames before the one on screen, for the images of the data viewer, as the live view of the two-photon averages them.

It is kept as a sum: when the next frame is wanted, what is new is added and what has left is taken off again, so that not all frames are read each time.
"""

from __future__ import annotations

import numpy as np


class RunningMean:
    """Of one movie."""

    def __init__(self, movie, whole: bool):
        self.movie, self.whole = movie, whole  # whole: with the lines of the flyback
        self.blank = False  # all of the frames asked for last are blank
        self._sum, self._from, self._to, self._count = None, 0, 0, 0  # of frames _from to _to (not included); blank ones do not count

    def _images(self, frames):
        return self.movie.rows(frames, -self.movie.skip if self.whole else 0, self.movie.height)

    def of(self, first: int, last: int, go_on=lambda n_bytes, part: True) -> np.ndarray | None:
        """Mean of the frames from first to last. go_on(bytes read, share that is done) is asked after each frame. None: it said no, or all are blank."""
        self.blank = False
        wanted = range(first, last + 1)
        there = range(self._from, self._to)
        both = range(max(first, self._from), min(last + 1, self._to))
        new, gone = ([i for i in a if i not in both] for a in (wanted, there))
        if self._sum is None or len(new) + len(gone) >= len(wanted):
            self._sum, self._count, new, gone = None, 0, list(wanted), []
        todo = [(i, sign) for some, sign in ((new, 1), (gone, -1)) for i in some if not self.movie.blank[i]]
        for k, ((_, sign), image) in enumerate(zip(todo, self._images([i for i, _ in todo])), 1):
            if self._sum is None:
                self._sum = np.zeros(image.shape, np.int32)  # enough for 32,000 frames of 16 bits
            (np.add if sign > 0 else np.subtract)(self._sum, image, out=self._sum)
            self._count += sign
            if not go_on(image.nbytes, k / len(todo)):
                self._sum = None  # it is of no use half done
                return None
        self._from, self._to = first, last + 1
        self.blank = not self._count
        if self.blank:
            self._sum = None
            return None
        return (self._sum / np.float32(self._count)).astype(np.float32)
