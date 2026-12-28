"""Images of a resonant scanner, two galvos or a MEMS mirror are scanned in both directions. If the phase offset was not right during a recording, every second
line lies beside its neighbours, and edges look like a comb. It is by the same number of pixels everywhere on a line, because the pixels of a line are equal in time.

    found = measure(movie)                          # one shift for the whole recording, in parts of a pixel
    image = straight(image, found.px, movie.skip)   # for the screen: each direction goes half the way

The file is never changed. PhaseWatch does the first for the live images, to tell when the phase has moved.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

import numpy as np

from .scan import line_shift

MOMENTS, FRAMES = 20, 30  # so many moments of a recording, so many frames averaged at each: an animal that moves is blurred only within a moment
SURE = 0.1  # the lines of both directions have to be as alike as this (correlation); of noise alone they are alike by less than 0.03
AGREE_PX = 0.4  # and the first and the second half of the recording have to give the same shift
LEAST_PX = 0.1  # less is not worth it: moving an image by parts of a pixel blurs it a little
APART_PX = 0.5  # live view: from here on it is said
EVERY_S = 10.0  # live view: from one measurement to the next


@dataclass(frozen=True)
class Found:
    """px: odd(x) looks like even(x + px), as line_shift() has it. 0 if it is too small to matter, or could not be measured (clear is False then)."""
    px: float
    clear: bool
    sure: float


def measure(movie, go_on=lambda n_bytes: True) -> Found | None:
    """go_on(bytes read) is asked after each frame. None: it said no."""
    there = np.flatnonzero(~movie.blank)
    if not len(there):
        return Found(0.0, False, 0.0)
    moments = max(1, min(MOMENTS, len(there) // FRAMES))
    each = min(FRAMES, len(there))
    means = np.empty((moments, movie.height, movie.width), np.float32)
    for mean, first in zip(means, np.linspace(0, len(there) - each, moments).astype(int)):
        total = np.zeros(mean.shape, np.int32)
        for image in movie.rows(there[first:first + each], 0, movie.height):
            total += image
            if not go_on(image.nbytes):
                return None
        mean[:] = total / np.float32(each)
    px, sure = line_shift(means, movie.skip)
    halves = [line_shift(part, movie.skip)[0] for part in (means[:moments // 2], means[moments // 2:])] if moments > 1 else [px]
    clear = sure >= SURE and max(halves) - min(halves) <= AGREE_PX
    return Found(px if clear and abs(px) >= LEAST_PX else 0.0, clear, sure)


def straight(image: np.ndarray, px: float, first_line: int = 0) -> np.ndarray:
    """A new image. first_line: which line of the frame it begins with. Beyond the ends of a line its last pixel is repeated."""
    w = image.shape[1]
    out = np.empty(image.shape, np.float32)
    for way in (0, 1):
        x = np.clip(np.arange(w) + (px / 2 if (way + first_line) % 2 == 0 else -px / 2), 0, w - 1)
        i = np.minimum(x.astype(int), max(0, w - 2))
        part = (x - i).astype(np.float32)
        lines = image[way::2]
        out[way::2] = lines[:, i] * (1 - part) + lines[:, np.minimum(i + 1, w - 1)] * part
    return out if image.dtype.kind == "f" else np.rint(out).astype(image.dtype)


class PhaseWatch:
    """Looks now and then whether the lines of the live images still fit. give() is called with what is on the screen and returns at once; the rest is done
    in a thread. Nothing is measured while something is recorded: the window gives no images then."""

    def __init__(self, every_s: float = EVERY_S):
        self.every_s = every_s
        self.apart: float | None = None  # pixels, if the lines were too far apart at the last two measurements
        self._key, self._sums, self._n, self._seen = None, [], 0, None
        self._next, self._before, self._thread = 0.0, None, None

    def give(self, images: list, key, first_line: int) -> None:
        """key: what changes the lines or the images; everything begins again when it does. first_line: which line of the frame the images begin with."""
        if key != self._key:
            self.forget()
            self._key = key
        if not images or self._thread is not None and self._thread.is_alive() or time.monotonic() < self._next:
            return
        if self._seen is images[0]:
            return  # no new image since
        self._seen = images[0]
        if not self._n:
            self._sums = [np.zeros(a.shape, np.float32) for a in images]
        if [a.shape for a in images] != [a.shape for a in self._sums]:
            self._n = 0
            return
        for total, a in zip(self._sums, images):
            total += a
        self._n += 1
        if self._n >= FRAMES // 2:
            sums, self._sums, self._n = self._sums, [], 0
            self._next = time.monotonic() + self.every_s
            self._thread = threading.Thread(target=self._measure, args=(sums, self._key, first_line), name="phase of the lines", daemon=True)
            self._thread.start()

    def forget(self) -> None:
        self.apart = self._before = self._seen = self._key = None
        self._sums, self._n, self._next = [], 0, 0.0

    def _measure(self, sums, key, first_line) -> None:
        px, sure = max((line_shift(a, first_line) for a in sums), key=lambda found: found[1])
        if key != self._key or sure < SURE:
            return  # too little to see: what was said stays
        now = px if abs(px) > APART_PX else None
        both = now is not None and self._before is not None and abs(now - self._before) <= AGREE_PX
        self.apart, self._before = now if both else None, now
