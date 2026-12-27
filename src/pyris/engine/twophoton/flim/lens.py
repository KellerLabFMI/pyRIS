"""Depths with a TAG lens: a liquid lens in resonance moves the focus up and down as a sine, some 100,000 times per second, while the mirrors scan as always. Every
photon so has a depth of its own, which follows from the time since the last pulse of the lens (records.LensClock).

A pixel of a resonant scanner lasts about 20 ns, a period of the lens 2 to 14 µs. So in one frame each pixel is seen at one depth or two only, and an image of
one depth fills up over many frames, since the lens and the mirrors do not run in step. The focus is slow near both ends of its travel and quick in the middle:
the planes are equally far apart, and those at the ends get more light.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

ALL = -1  # planes: all together


@dataclass(frozen=True)
class Lens:
    planes: int
    range_um: float  # up and down from the middle
    phase: float  # part of a period from the pulse of the lens to one end of the travel
    up: bool  # this is the upper end

    @classmethod
    def of(cls, lifetime: dict) -> "Lens | None":
        if not int(lifetime.get("lens_marker") or 0):
            return None
        return cls(max(1, int(lifetime["lens_planes"])), float(lifetime["lens_range_um"]), float(lifetime["lens_phase"]), bool(lifetime["lens_up"]))

    def plane_of(self, phase: np.ndarray) -> np.ndarray:
        """From 0, the uppermost one, on; ALL where the phase is not known."""
        known = np.isfinite(phase)
        c = np.cos(2 * np.pi * (np.where(known, phase, 0) - self.phase)) * (-1 if self.up else 1)
        return np.where(known, np.clip(((c + 1) / 2 * self.planes).astype(np.int32), 0, self.planes - 1), ALL)

    def z_um(self, plane: int) -> float:
        """Middle of a plane, downwards from where the focus is without the lens."""
        return ((plane + 0.5) / self.planes * 2 - 1) * self.range_um

    def share(self, plane: int) -> float:
        """Part of the time that the focus is in this plane."""
        if plane == ALL:
            return 1.0
        a, b = np.arcsin([plane / self.planes * 2 - 1, (plane + 1) / self.planes * 2 - 1])
        return float((b - a) / np.pi)


class PhaseFinder:
    """At which part of the period the focus turns round: from there on it sees the same depths again, in the other order. So the images before and after the
    turn are alike in pairs. Which of both ends is the upper one, the photons cannot tell."""

    BINS, SIZE = 64, 8  # parts of the period; pixels that are taken together
    ENOUGH = 50_000
    KEEPS = 0.98  # of what it knows, each time that it forgets
    APART = 6  # bins nearer to each other than this are alike anyway, wherever the turn is
    AROUND = 3  # the best place is the top of a curve through so many scores on each side

    def __init__(self, shape):
        self.wide, self.across = shape[1], -(-shape[1] // self.SIZE)
        # Two halves, filled in turn: what is alike in both is the tissue, and not the noise of counting. photons, time: [half, bin, place]
        self.photons, self.time = np.zeros((2, 2, self.BINS, -(-shape[0] // self.SIZE) * self.across), np.float32)
        self.turns = 0

    def add(self, placed) -> None:
        for maps, pixel, phase in ((self.photons, placed.pixel, placed.phase), (self.time, *placed.seen)):
            good = np.isfinite(phase)
            y, x = np.divmod(pixel[good], self.wide)
            k = np.minimum((phase[good] * self.BINS).astype(np.int64), self.BINS - 1)
            m = maps[self.turns % 2]
            m += np.bincount(k * m.shape[1] + y // self.SIZE * self.across + x // self.SIZE, minlength=m.size).reshape(m.shape)
        self.turns += 1

    def forget(self) -> None:
        """Old photons count less and less: the stage may have moved."""
        self.photons *= self.KEEPS
        self.time *= self.KEEPS

    def find(self, near: float) -> tuple[float, float]:
        """(phase of a turn, the one that is nearer to `near`; how sure, 0 to 1). RuntimeError if there are too few photons."""
        if self.photons.sum() < self.ENOUGH:
            raise RuntimeError("There are too few photons yet to find the depths. Average for longer.")
        # Light per time, less its mean over all depths, which tells nothing. The lens and the mirrors beat, so that a place can be lit often at one depth and never at another.
        mean = self.photons.sum(axis=1, keepdims=True) / np.maximum(self.time.sum(axis=1, keepdims=True), 1)
        lit = (self.time > 0.2 * self.time.mean(axis=1, keepdims=True)).all(axis=0)
        one, two = np.where(lit, self.photons / np.maximum(self.time, 1e-6) - mean, 0).astype(float)
        n, k = self.BINS, np.arange(self.BINS)
        alike = one * two
        if alike.sum() <= 5 * np.sqrt(np.square(alike).sum()):  # five times its own error
            return near % 1.0, 0.0
        a, power = one @ two.T, alike @ lit.T.astype(float)  # power: of a bin, at the places that are lit in the other one too
        a, power = a + a.T, power + power.T
        there = [(c - 1 - k) % n for c in range(n)]  # the turn is at c / 2 bins; bin k covers k to k + 1, and lies opposite to c - 1 - k
        far = [np.abs((k - o + n // 2) % n - n // 2) >= self.APART for o in there]
        scores = np.array([a[k[u], o[u]].sum() / max(power[k[u], o[u]].sum(), 1e-12) for o, u in zip(there, far)])
        c, x = int(np.argmax(scores)), np.arange(-self.AROUND, self.AROUND + 1)
        bend, slope, _ = np.polyfit(x, scores[(c + x) % n], 2)
        found = float(c + (np.clip(-slope / 2 / bend, x[0], x[-1]) if bend < 0 else 0.0)) / 2 / n
        ways = [found % 1.0, (found + 0.5) % 1.0]
        return min(ways, key=lambda p: abs((p - near + 0.5) % 1.0 - 0.5)), float(np.clip(scores[c], 0, 1))
