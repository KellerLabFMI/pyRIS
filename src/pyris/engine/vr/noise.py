"""Sparse noise on the wall around the animal, in place of noise_VR.py (VR_core): a few black and white dots on grey, others every quarter of a second."""

from __future__ import annotations

import numpy as np

from .stimuli import NOISE

SIDE = 256  # pixels of the picture: first over the 270 degrees of the wall, from the right to the left end, then over its height, from below
DOTS = 24  # at most in a picture, with the smallest size (settings.LEAST)


def dots_of(rng, size: int) -> list[tuple]:
    """[(around, up, colour)], colour 1: white, 0: black. Each new dot keeps the places within twice its size from all others, along both axes, and
    there are as many as find a place, as in TextureGenerator.getSparseFrame. The numbers are those of the old .vrd files: the first corner
    + size / 2 along both, though a dot is twice as many pixels high (which makes it about square on the wall)."""
    free, out = [np.arange(SIDE - size), np.arange(SIDE - size)], []
    while free[0].size and free[1].size:
        corner = [int(rng.choice(f)) for f in free]
        out.append((corner[0] + size / 2, corner[1] + size / 2, int(rng.integers(2))))
        free = [f[abs(f - c) > 2 * size] for f, c in zip(free, corner)]
    return out


def packed(dots: list, size: int, grey: float) -> tuple:
    """For the process that draws and the replica: always as many numbers."""
    numbers = [x for d in dots[:DOTS] for x in d]
    return (float(size), float(grey), float(len(dots)), *numbers, *[0.0] * (3 * DOTS - len(numbers)))


def pixels(spots: tuple) -> np.ndarray:
    """[around x up], grey values."""
    size, grey, n = int(spots[0]), int(spots[1]), int(spots[2])
    out = np.full((SIDE, SIDE), grey, np.uint8)
    for k in range(n):
        around, up, colour = spots[3 + 3 * k:6 + 3 * k]
        a, u = round(around - size / 2), round(up - size / 2)
        out[a:a + size, u:u + 2 * size] = 255 * int(colour)
    return out


class SparseNoise:
    """Call it with the time of every picture."""

    def __init__(self, cfg: dict, rng=None):
        self.cfg, self.rng = cfg, rng or np.random.default_rng()
        self.shown = 0  # pictures so far
        self.dots: list[tuple] = []
        self.over = False
        self._start = None
        self._spots: tuple = ()

    def __call__(self, now: float) -> bool:
        """True when other dots begin with this picture."""
        if self._start is None:
            self._start = now
        self.over = now - self._start >= float(self.cfg["total_s"])
        if self.over or now < self._start + self.shown * float(self.cfg["frame_s"]):
            return False
        self.shown += 1
        self.dots = dots_of(self.rng, int(self.cfg["size"]))
        self._spots = packed(self.dots, int(self.cfg["size"]), self.cfg["blank"])
        return True

    def volts(self) -> float:
        """For the one picture in which the dots are new: 2 V, 1 V more if the first dot is white, 0.5 V more if the second is."""
        return 2.0 + self.dots[0][2] + (0.5 * self.dots[1][2] if len(self.dots) > 1 else 0.0)

    def picture(self) -> dict:
        return {"scene": NOISE, "spots": self._spots}
