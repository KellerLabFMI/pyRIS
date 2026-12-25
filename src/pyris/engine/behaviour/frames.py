"""The newest images in shared memory: from the camera process to the network, and from the network with its points to the window.

Nobody waits for anybody: the camera process writes one place after the other, and whoever reads takes the newest one. Reading would
have to take as long as PLACES - 1 images do before it is written over meanwhile; that is seen, and the image is left out.
"""

from __future__ import annotations

from multiprocessing import shared_memory
from typing import NamedTuple

import numpy as np

PLACES = 4
MOST_PARTS = 64  # body parts of one network
MOST_OTHERS = 8  # other values of one image
_VALUES = 5  # of a frame, before the points


class Frame(NamedTuple):
    count: int  # 0, 1, ... in the order in which they were put here
    image: np.ndarray
    number: int  # of the camera
    t: float  # when it arrived, time.perf_counter()
    file: int  # of the recording, 0: none
    index: int  # in this recording, from 0
    saved: int  # in its .eye file, from 0; -1: not saved
    points: np.ndarray | None  # [body parts x (x, y, likelihood)], in pixels of the camera image
    others: list | None  # other values, see trackers.py


class Frames:
    def __init__(self, max_pixels: int, name: str | None = None):
        """name: of one that another process has made."""
        self.max_pixels = max_pixels
        numbers = 1 + 5 * PLACES
        floats = _VALUES + 3 * MOST_PARTS + MOST_OTHERS
        self.shm = shared_memory.SharedMemory(name=name, create=name is None, size=8 * (numbers + PLACES * floats) + PLACES * max_pixels)
        whole = np.ndarray((numbers,), np.int64, self.shm.buf)
        self._count, self._places = whole[:1], whole[1:].reshape(PLACES, 5)  # of each place: count, rows, columns, body parts, others
        self._values = np.ndarray((PLACES, floats), np.float64, self.shm.buf, 8 * numbers)
        self._pixels = np.ndarray((PLACES, max_pixels), np.uint8, self.shm.buf, 8 * (numbers + PLACES * floats))
        self._made = name is None
        if self._made:
            whole[:] = 0
            self._places[:, 0] = -1

    @property
    def name(self) -> str:
        return self.shm.name

    def put(self, image: np.ndarray, number: int, t: float, file: int = 0, index: int = -1, saved: int = -1, points=None, others=()) -> None:
        n = int(self._count[0])
        k = n % PLACES
        self._places[k, 0] = -1  # not to be read now
        values = [number, t, file, index, saved, *(() if points is None else np.ravel(points).tolist()), *others]
        self._places[k, 1:] = (*image.shape, 0 if points is None else len(points), len(others))
        self._values[k, :len(values)] = values
        self._pixels[k, :image.size] = image.ravel()
        self._places[k, 0] = n
        self._count[0] = n + 1

    def newest(self, after: int = -1) -> Frame | None:
        """A copy of the newest one. None if there is none newer than the count `after`."""
        n = int(self._count[0]) - 1
        if n <= after:
            return None
        k = n % PLACES
        _, h, w, parts, others = (int(v) for v in self._places[k])
        values = self._values[k, :_VALUES + 3 * parts + others].copy()
        image = self._pixels[k, :h * w].reshape(h, w).copy()
        if int(self._places[k, 0]) != n:
            return None
        number, t, file, index, saved = values[:_VALUES].tolist()
        return Frame(n, image, int(number), t, int(file), int(index), int(saved),
                     values[_VALUES:_VALUES + 3 * parts].reshape(-1, 3) if parts else None, values[_VALUES + 3 * parts:].tolist() if parts else None)

    def close(self) -> None:
        self._count = self._places = self._values = self._pixels = None  # they hold the memory
        try:
            self.shm.close()
            if self._made:
                self.shm.unlink()
        except (OSError, BufferError):
            pass
