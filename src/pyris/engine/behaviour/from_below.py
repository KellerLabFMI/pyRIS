"""A drawn mouse that walks on a transparent floor, as a camera under it sees it: for the simulated behaviour camera (simulation.view: below), and to measure how well a
network follows each paw while the animal turns. No Qt. It is a drawing, not a model of how mice walk.
"""

from __future__ import annotations

import math

import numpy as np

LENGTH = 0.36  # of the body, as a part of the height of the image
STEP_S = 0.25  # from one landing of a paw to its next one
STANCE = 0.6  # part of it in which the paw is on the floor
PAWS = {"left_front_paw": (0.27, 0.17, 0.0), "right_front_paw": (0.27, -0.17, 0.5),  # ahead of the middle and to its left, in lengths of the body; when it lands, in steps
        "left_hind_paw": (-0.27, 0.2, 0.5), "right_hind_paw": (-0.27, -0.2, 0.0)}  # those across from each other go together
PARTS = ("snout", *PAWS, "tail_base")


class Mouse:
    def __init__(self, width: int, height: int):
        self.width, self.height, self.long = width, height, LENGTH * height
        rng = np.random.default_rng(6)
        self._floor = rng.integers(18, 34, (height, width), dtype=np.uint8)
        self._fur = rng.integers(0, 22, (height, width), dtype=np.uint8)
        self._noise = [rng.integers(0, 8, (height, width), dtype=np.uint8) for _ in range(5)]

    def _pose(self, t: float) -> tuple[float, float, float]:
        """x, y of the middle and where it goes, in radians. Around the floor, and through every direction."""
        def at(t):
            a = 0.7 * t
            return (0.5 * self.width + (0.5 * self.width - 0.8 * self.long) * math.cos(a), 0.5 * self.height + (0.5 * self.height - 0.8 * self.long) * math.sin(a + 0.3 * math.sin(1.7 * a)))
        (x, y), (x1, y1) = at(t), at(t + 0.01)
        return x, y, math.atan2(y1 - y, x1 - x)

    def _place(self, pose, ahead: float, left: float) -> tuple[float, float]:
        """From below, the left of an animal that goes upwards in the image is at the right."""
        x, y, way = pose
        c, s = math.cos(way), math.sin(way)
        return x + self.long * (ahead * c - left * s), y + self.long * (ahead * s + left * c)

    def truth(self, t: float) -> dict[str, tuple[float, float]]:
        """Where each part is at this time, in pixels."""
        pose = self._pose(t)
        out = {"snout": self._place(pose, 0.52, 0), "tail_base": self._place(pose, -0.48, 0)}
        for part, (ahead, left, lands) in PAWS.items():
            k = math.floor(t / STEP_S - lands)
            along = t / STEP_S - lands - k
            here, there = (self._place(self._pose((k + n + lands + STANCE / 2) * STEP_S), ahead, left) for n in (0, 1))
            go = max(0.0, along - STANCE) / (1 - STANCE)  # on the floor it does not move
            out[part] = tuple(a + go * (b - a) for a, b in zip(here, there))
        return {part: out[part] for part in PARTS}

    def draw(self, t: float) -> np.ndarray:
        image, r = self._floor.copy(), 0.62 * self.long
        x, y, way = self._pose(t)
        x0, x1, y0, y1 = max(0, int(x - r)), min(self.width, int(x + r) + 1), max(0, int(y - r)), min(self.height, int(y + r) + 1)
        rows, cols = np.ogrid[y0:y1, x0:x1]
        dx, dy = (cols - x).astype(np.float32), (rows - y).astype(np.float32)
        ahead, side = (dx * math.cos(way) + dy * math.sin(way)) / self.long, (dy * math.cos(way) - dx * math.sin(way)) / self.long
        wide = 0.17 - 0.1 * np.clip(ahead - 0.15, 0, 1) / 0.35  # the head is narrower
        body = (ahead / 0.5) ** 2 + (side / wide) ** 2 < 1
        part = image[y0:y1, x0:x1]
        part[body] = 70 + self._fur[y0:y1, x0:x1][body]
        at = self.truth(t)
        end = self._place((x, y, way), -0.95, 0.12 * math.sin(3 * t))
        for k in np.linspace(0, 1, 24):
            self._disc(image, *(a + k * (b - a) for a, b in zip(at["tail_base"], end)), (0.022 - 0.012 * k) * self.long, 105)
        self._disc(image, *at["snout"], 0.03 * self.long, 150)
        for paw in PAWS:
            self._disc(image, *at[paw], (0.055 if "front" in paw else 0.07) * self.long, 190)
        image += self._noise[round(1000 * t) % 5]
        return image

    def _disc(self, image, x, y, r, value):
        x0, x1, y0, y1 = max(0, int(x - r - 2)), min(self.width, int(x + r + 3)), max(0, int(y - r - 2)), min(self.height, int(y + r + 3))
        rows, cols = np.ogrid[y0:y1, x0:x1]
        inside = np.clip(r - np.hypot(cols - x, rows - y) + 0.5, 0, 1)
        part = image[y0:y1, x0:x1]
        part[...] = part + (value - part.astype(np.float32)) * inside
