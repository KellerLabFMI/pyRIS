"""The newest images in shared memory: from the camera process to the network, and from the network with its points to the window.

Nobody waits for anybody: the camera process writes one place after the other, and whoever reads takes the newest one. Reading would
have to take as long as PLACES - 1 images do before it is written over meanwhile; that is seen, and the image is left out.

The images of a recording that does not keep them all wait in a Line instead, until their values are saved.
"""

from __future__ import annotations

import time
from multiprocessing import shared_memory
from typing import NamedTuple

import numpy as np

PLACES = 4
MANY, MANY_BYTES = 128, 100e6  # places of a line: 4 s at 30 images per second, but not more memory than this
WAIT_S = 4.0  # the longest that an image waits in a line
MOST_PARTS = 64  # body parts of one network
MOST_OTHERS = 8  # other values of one image
_VALUES = 6  # of a frame, before the points


class Frame(NamedTuple):
    count: int  # 0, 1, ... in the order in which they were put here
    image: np.ndarray
    number: int  # of the camera
    t: float  # when it arrived, time.perf_counter()
    file: int  # of the recording, 0: none
    index: int  # in this recording, from 0
    saved: int  # in its .eye file, from 0; -1: not saved, or not yet
    waits: bool  # it is in the Line too, and the tracking takes it from there
    points: np.ndarray | None  # [body parts x (x, y, likelihood)], in pixels of the camera image
    others: list | None  # other values, see trackers.py


class Frames:
    def __init__(self, max_pixels: int, name: str | None = None, places: int = PLACES, new_image=None):
        """name: of one that another process has made, with as many places. new_image: a semaphore for whoever takes the images, released with each one."""
        self.max_pixels, self.places, self.new_image = max_pixels, places, new_image
        numbers = 1 + 6 * places
        floats = _VALUES + 3 * MOST_PARTS + MOST_OTHERS
        self.shm = shared_memory.SharedMemory(name=name, create=name is None, size=8 * (numbers + places * floats) + places * max_pixels)
        whole = np.ndarray((numbers,), np.int64, self.shm.buf)
        self._count = whole[:1]
        self._places = whole[1:].reshape(places, 6)  # of each place: count, rows, columns, body parts, others, count of the last one that was done (Line)
        self._values = np.ndarray((places, floats), np.float64, self.shm.buf, 8 * numbers)
        self._pixels = np.ndarray((places, max_pixels), np.uint8, self.shm.buf, 8 * (numbers + places * floats))
        self._made = name is None
        if self._made:
            whole[:] = 0
            self._places[:, [0, 5]] = -1

    @property
    def shared(self) -> tuple[int, str, int]:
        """What another process opens it with."""
        return self.max_pixels, self.shm.name, self.places

    def put(self, image: np.ndarray, number: int, t: float, file: int = 0, index: int = -1, saved: int = -1, points=None, others=(), waits: bool = False) -> int:
        """Its count."""
        n = int(self._count[0])
        k = n % self.places
        self._places[k, 0] = -1  # not to be read now
        values = [number, t, file, index, saved, waits, *(() if points is None else np.ravel(points).tolist()), *others]
        self._places[k, 1:5] = (*image.shape, 0 if points is None else len(points), len(others))
        self._values[k, :len(values)] = values
        self._pixels[k, :image.size] = image.ravel()
        self._places[k, 0] = n
        self._count[0] = n + 1
        if self.new_image is not None:
            self.new_image.release()  # never waits, whatever the other process does
        return n

    def newest(self, after: int = -1) -> Frame | None:
        """A copy of the newest one. None if there is none newer than the count `after`."""
        n = int(self._count[0]) - 1
        return self._copy(n) if n > after else None

    def _copy(self, n: int) -> Frame | None:
        k = n % self.places
        h, w, parts, others = (int(v) for v in self._places[k, 1:5])
        values = self._values[k, :_VALUES + 3 * parts + others].copy()
        image = self._pixels[k, :h * w].reshape(h, w).copy()
        if int(self._places[k, 0]) != n:
            return None
        number, t, file, index, saved, waits = values[:_VALUES].tolist()
        return Frame(n, image, int(number), t, int(file), int(index), int(saved), bool(waits),
                     values[_VALUES:_VALUES + 3 * parts].reshape(-1, 3) if parts else None, values[_VALUES + 3 * parts:].tolist() if parts else None)

    def close(self) -> None:
        self._count = self._places = self._values = self._pixels = None  # they hold the memory
        try:
            self.shm.close()
            if self._made:
                self.shm.unlink()
        except (OSError, BufferError):
            pass


class Line(Frames):
    """Images that wait for their values, first in, first out.

    The camera process puts every image in. The tracking takes one after the other, the oldest first. When the values of an image are in their file, or if it
    is not to be followed, it is done and leaves the line. If that has not happened after WAIT_S, or when its place is needed, the camera process saves the
    image itself (camera.py). So whatever happens to the tracking or to the window, there are the values or the image."""

    TAKEN = 0.75  # of the wait. The tracking begins with no image that has less than the rest of it left: it would be saved itself meanwhile

    def __init__(self, max_pixels: int, name: str | None = None, places: int = 0, new_image=None):
        """places: 0: as many as this size of the images allows."""
        super().__init__(max_pixels, name, places or max(PLACES, min(MANY, int(MANY_BYTES // max_pixels))), new_image)

    def next(self, after: int = -1) -> Frame | None:
        """For the tracking: a copy of the oldest image that waits and has a higher count than `after`. None if there is none."""
        end, late = int(self._count[0]), time.perf_counter() - self.TAKEN * WAIT_S
        for n in range(max(after + 1, end - int(self.TAKEN * self.places)), end):
            if not self.is_done(n) and self._values[n % self.places, 1] > late and (frame := self._copy(n)) is not None:
                return frame
        return None

    def done(self, n: int) -> None:
        """The image with this count leaves the line. Nothing happens to another one that has its place by now."""
        self._places[n % self.places, 5] = n

    def is_done(self, n: int) -> bool:
        return int(self._places[n % self.places, 5]) == n

    def must_go(self, n: int, t: float) -> bool:
        """For the camera process, before it puts the next image in: this one, which arrived at t, has waited long enough, or its place is needed."""
        return n <= int(self._count[0]) - self.places or time.perf_counter() - t > WAIT_S

    def image(self, n: int) -> np.ndarray:
        """For the camera process: the pixels of an image that waits. They stay until another one is put into its place."""
        k = n % self.places
        h, w = (int(v) for v in self._places[k, 1:3])
        return self._pixels[k, :h * w].reshape(h, w)
