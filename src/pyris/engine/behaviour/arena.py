"""One animal that moves freely, seen from above: where it is, how fast it goes and which way its body points. Without a network.

The floor is learned while the camera runs, pixel by pixel. What differs from it by more than min_contrast, is about as large as a mouse and moves, is the animal.
It has to be darker than the floor (looks: dark) or brighter. The floor is not learned where the animal is, so it stays found while it sits still.

  x_arena, y_arena   cm from the upper left corner of the region (or of the image), as if the camera looked straight down on a flat floor: neither the lens
                     nor a camera that hangs at an angle is corrected
  speed              cm/s, of the middle of the body, over SPEED_S
  body_direction     degrees from the right of the image, downwards, 0 to 360: that of the long axis of the body, not of the head. Which end is the front is
                     known only after the animal has walked. A miniscope with an orientation sensor says how the head is held (miniscope/orientation.py)

Two animals, or a hand in the arena, are not told apart from one: the one that moves is followed.
"""

from __future__ import annotations

import math
from collections import deque

import numpy as np

from .pupil import NAN
from .small import in_the_image, part_of, small

BODY, FRONT = "body", "front"  # the middle of the animal, and the end of its body axis that goes first
VALUES = ("x_arena", "y_arena", "speed", "body_direction")
UNITS = dict(zip(VALUES, ("cm", "cm", "cm/s", "°")))
FLOOR_S = 10.0  # in which the floor follows slow changes of the light
SPEED_S = 0.25
STILL_S = 1.0  # so long without moving: something else that moves is taken for the animal
WALKS = 4.0  # cm/s: from here on the direction in which it goes says where its front is
TURNS_S = 0.3  # so long it has to walk the other way round before front and back change places: it can also walk backwards
SMALLEST, LARGEST = 0.2, 4.0  # of the area of an animal of this length
ALL = 0.5  # of the image is different at once: the light was switched


class Arena:
    at_a_time = 1  # each image goes on from the one before
    t = None  # s, time of the next image. Without it there is no speed

    def __init__(self, settings: dict, width: int, height: int):
        self.region, self.binning, s = settings["region"], int(settings["binning"]), settings["arena"]
        self.dark, self.least = s["looks"] == "dark", float(s["min_contrast"])
        _, _, w, _ = part_of(self.region, width, height, self.binning)
        self.per_cm = w / self.binning / float(s["width_cm"])  # small pixels
        self.long = max(4.0, float(s["length_cm"]) * self.per_cm)
        self.area = math.pi / 4 * 0.4 * self.long ** 2
        self.parts, self.others = [BODY, FRONT], VALUES
        self.about = {"name": "one animal in an arena", "network": "", "trained_on": None, "pupil_points": []}
        self.floor = self.before = None
        self.at = self.way = None  # of the animal: (x, y), and the unit vector to its front
        self.path: deque = deque()  # (t, x, y)
        self.wrong_s, self.moved_t, self.last_t = 0.0, -math.inf, None

    def use(self, settings: dict) -> None:
        """They are all for networks."""

    def look(self, image: np.ndarray):
        return None

    def place(self, image: np.ndarray, seen):
        from scipy import ndimage
        now, self.t = self.t, None
        dt = 0.03 if now is None or self.last_t is None else min(max(now - self.last_t, 0.0), 1.0)
        self.last_t = now
        a = small(image, self.region, self.binning)
        a = ndimage.uniform_filter((255 - a if self.dark else a).astype(np.float32), 3)  # from here on the animal is the bright one
        if self.floor is None or np.mean(np.abs(a - self.floor) > self.least) > ALL:
            self.floor = self._without_animal(a, ndimage)
        found = self._animal(a, now, ndimage)
        self._learn(a, found, dt, ndimage)
        self.before = a
        h, w = image.shape
        nothing = np.array([(NAN, NAN, 0.0)] * 2)
        if found is None:
            self.at = None
            self.path.clear()
            return nothing, (NAN,) * 4
        ys, xs = np.nonzero(found)
        x, y = xs.mean(), ys.mean()
        self.at = x, y
        vx, vy = self._speed(now, x, y)
        speed = math.hypot(vx, vy) / self.per_cm
        self._turn(xs - x, ys - y, vx, vy, speed, dt)
        sure = float(np.clip((a - self.floor)[found].mean() / (2 * self.least), 0, 1))
        points = [(x, y, sure), nothing[1]]
        angle = NAN
        if self.way is not None:
            far = float(np.percentile((xs - x) * self.way[0] + (ys - y) * self.way[1], 98))
            points[1] = x + far * self.way[0], y + far * self.way[1], sure
            angle = math.degrees(math.atan2(self.way[1], self.way[0])) % 360
        return in_the_image(points, self.region, w, h, self.binning), ((x + 0.5) / self.per_cm, (y + 0.5) / self.per_cm, speed, angle)

    # ------------------------------------------------------------------ the steps
    def _without_animal(self, a, ndimage) -> np.ndarray:
        """The first floor: what is bright and narrower than an animal is long is taken out of the image. So it is found before it has moved."""
        wide = max(3, round(0.8 * self.long))
        return ndimage.uniform_filter(ndimage.grey_opening(a, (wide, wide), mode="nearest"), 3)

    def _animal(self, a, now, ndimage):
        """Mask of the animal, or None."""
        mask = a - self.floor > self.least
        r = max(1, round(0.06 * self.long))  # half the width of what is too thin for a body: tail, cable
        disc = np.hypot(*np.mgrid[-r:r + 1, -r:r + 1]) <= r + 0.3
        if mask.sum() < SMALLEST * self.area:
            return None
        mask = ndimage.binary_opening(mask, disc)
        labels, n = ndimage.label(mask)
        if not n:
            return None
        k = np.arange(1, n + 1)
        areas = np.bincount(labels.ravel(), minlength=n + 1)[1:]
        fits = (areas > SMALLEST * self.area) & (areas < LARGEST * self.area)
        if not fits.any():
            return None
        moves = np.zeros(n) if self.before is None else np.bincount(labels.ravel(), np.abs(a - self.before).ravel() > self.least, n + 1)[1:] / areas
        middles = np.array(ndimage.center_of_mass(mask, labels, k))[:, ::-1]
        t = math.inf if now is None else now
        if self.at is None:
            best = max(np.flatnonzero(fits), key=lambda i: (moves[i] > 0.02, areas[i]))
        else:
            away = np.hypot(*(middles - self.at).T)
            best = min(np.flatnonzero(fits), key=lambda i: away[i])
            other = max(np.flatnonzero(fits), key=lambda i: moves[i])
            if moves[best] > 0.02:
                self.moved_t = t
            elif moves[other] > 0.1 and t - self.moved_t > STILL_S:
                best = other
                self.path.clear()
                self.way = None
        if moves[best] > 0.02 or self.at is None:
            self.moved_t = t
        return labels == best + 1

    def _learn(self, a, found, dt, ndimage) -> None:
        free = np.ones(a.shape, bool) if found is None else ~ndimage.maximum_filter(found, 2 * max(2, round(0.15 * self.long)) + 1)
        diff = a - self.floor
        self.floor += np.where(free, diff * (dt / (FLOOR_S + dt)), 0)
        gone = free & (diff < -self.least / 2)  # darker than what was taken for the floor: the animal was there in the first image
        self.floor[gone] += diff[gone] * 0.5

    def _speed(self, now, x, y) -> tuple[float, float]:
        """Small pixels per s, to the right and down: the slope of a line through the last places."""
        if now is None:
            return NAN, NAN
        self.path.append((now, x, y))
        while len(self.path) > 2 and now - self.path[1][0] >= SPEED_S:
            self.path.popleft()
        t, xs, ys = np.array(self.path).T
        t = t - t.mean()
        if len(t) < 2 or not (t @ t) or len(t) < 3 and t[-1] - t[0] < SPEED_S / 2:
            return NAN, NAN
        return float(t @ xs / (t @ t)), float(t @ ys / (t @ t))

    def _turn(self, xs, ys, vx, vy, speed, dt) -> None:
        """The way that the front points."""
        c = np.cov(xs, ys)
        size, axes = np.linalg.eigh(c)
        way, walks = axes[:, 1], speed > WALKS
        if size[1] < 1.3 * max(size[0], 1e-6):  # as round as an animal that sits up or grooms: the axis says nothing
            return
        along = (way[0] * vx + way[1] * vy) / math.hypot(vx, vy) if walks else 0.0
        if self.way is None:
            if abs(along) > 0.5:
                self.way = way * math.copysign(1, along)
            return
        if way @ self.way < 0:
            way, along = -way, -along
        self.wrong_s = self.wrong_s + dt if along < -0.5 else 0.0
        if self.wrong_s > TURNS_S:
            way, self.wrong_s = -way, 0.0
        self.way = way
