"""Where is what the image of the first day shows, in an image of today? Shift, turn and zoom between two widefield images.

  1. `register.coarse`: over all shifts and some angles, in small images without the slow background, so that what counts are the blood vessels
     and not how the light falls on the brain.
  2. The best shift, angle and zoom, as the highest correlation of what overlaps, first of blurred images and then of sharp ones.

Everything is in pixels of the sensor, so the two images may have different imaging regions and binnings. A move is z -> a * z + b with complex
numbers, z = x + iy: |a| is the zoom, and its angle the turn.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .twophoton import register
from .twophoton.register import Picture

SIDE = 512  # px, the longer side of what is compared
ANGLES = tuple(range(-20, 21, 2))
MOST_ZOOM = 0.1  # the lenses stay as they are; only the distance to the brain can be a little different
LEAST = 0.2  # correlation
LEAST_OVERLAP = 0.3  # of the smaller image


class Stopped(RuntimeError):
    pass


@dataclass(frozen=True)
class Shot:
    """An image, and which part of the sensor it shows."""
    image: np.ndarray
    roi: tuple  # x0, y0, width, height on the sensor
    binning: int = 1

    @property
    def middle(self) -> complex:
        x, y, w, h = self.roi
        return complex(x + w / 2, y + h / 2)


@dataclass(frozen=True)
class Fit:
    """A point z of the first image is at a * z + b today."""
    a: complex
    b: complex
    likeness: float  # correlation of what overlaps, 1: the same
    lead: float  # how much better than any other place
    overlap: float
    middle: complex  # of the first image

    @property
    def angle(self) -> float:
        return math.degrees(math.atan2(self.a.imag, self.a.real))

    @property
    def zoom(self) -> float:
        return abs(self.a)

    @property
    def shift(self) -> complex:
        """Of the middle of the first image, sensor pixels."""
        return self.a * self.middle + self.b - self.middle

    @property
    def good(self) -> bool:
        return self.likeness >= LEAST and self.lead >= register.CLEAR_LEAD and self.overlap >= LEAST_OVERLAP

    def words(self) -> str:
        s = self.shift
        return (f"likeness {self.likeness:.2f}, moved by {s.real:+.0f}, {s.imag:+.0f} px, turned by {self.angle:+.1f}°, "
                f"zoom {self.zoom:.3f}")

    def to_dict(self) -> dict:
        s = self.shift
        return {"likeness": round(self.likeness, 4), "lead": round(self.lead, 3), "overlap": round(self.overlap, 3),
                "shift_px": [round(s.real, 2), round(s.imag, 2)], "angle_deg": round(self.angle, 3), "zoom": round(self.zoom, 5)}


def _step(first: Shot, now: Shot) -> int:
    """Sensor pixels in one pixel of both images that are compared."""
    unit = math.lcm(first.binning, now.binning)
    return unit * max(1, math.ceil(max(*first.roi[2:], *now.roi[2:]) / unit / SIDE))


def _picture(shot: Shot, step: int) -> Picture:
    n = step // shot.binning
    a = np.asarray(shot.image, np.float32)
    h, w = a.shape[0] // n, a.shape[1] // n
    a = a[:h * n, :w * n].reshape(h, n, w, n).mean(axis=(1, 3))
    x, y = ((v + step / 2) / step for v in shot.roi[:2])  # of the middle of the first pixel
    return Picture(a[None], x, y)


def align(first: Shot, now: Shot, stop=lambda: False) -> Fit:
    """stop: asked again and again; if it says True the search ends with Stopped, because a recording comes first."""
    from scipy.optimize import minimize

    def go_on():
        if stop():
            raise Stopped("a recording has started")
    step = _step(first, now)
    ref, new = _picture(first, step), _picture(now, step)
    if min(*ref.images.shape[1:], *new.images.shape[1:]) < 64:
        raise ValueError("The region is too small to compare the images.")
    for which, picture in (("the first day", ref), ("today", new)):
        if not picture.weight.any():
            raise ValueError(f"The image of {which} shows no blood vessels, only noise or nothing.")
    a, b = register.small(ref), register.small(new)
    tried = []
    for angle in ANGLES:
        go_on()
        tried.append(register._at_angle(ref, a, b, None, angle))
    start = register._best(ref, a, b, None, ANGLES, tried)

    c = complex(*register._centre(ref))
    h, w = ref.images.shape[1:]
    x, y = np.meshgrid(ref.x0 + np.arange(w), ref.y0 + np.arange(h))
    f0, g0, origin = ref.prepared[0], new.prepared[0], complex(new.x0, new.y0)
    reach = max(w, h) / 2  # so that all four numbers move the edge of the image by about so many pixels

    def turn(p):
        return (1 + p[2] / reach) * np.exp(1j * p[3] / reach)

    def best(p, sigma, every):
        f, g = (register._blur(v, sigma) if sigma else v for v in (f0, g0))
        f = f[::every, ::every]
        z = (x + 1j * y)[::every, ::every] - c

        def worse(p):
            go_on()
            if abs(p[2] / reach) > MOST_ZOOM:
                return 1.0
            q = turn(p) * z + c + complex(p[0], p[1]) - origin
            inside = register._inside(g, q.real, q.imag)
            if inside.sum() < 500:
                return 1.0
            return -np.corrcoef(f[inside], register._at(g, q.real[inside], q.imag[inside]))[0, 1]
        simplex = np.array([p, *(np.asarray(p) + d for d in np.eye(4) * max(4 * sigma, 1.0))])
        out = minimize(worse, p, method="Nelder-Mead", options={"initial_simplex": simplex, "xatol": 0.02, "fatol": 1e-5, "maxiter": 400})
        return out.x

    p = [start.shift[0], start.shift[1], 0.0, math.radians(start.angle) * reach]
    for sigma, every in ((4.0, 4), (1.5, 2), (0.0, 2)):
        p = best(p, sigma, every)
    q = turn(p) * (x + 1j * y - c) + c + complex(p[0], p[1]) - origin
    inside = register._inside(g0, q.real, q.imag)
    likeness = float(np.corrcoef(f0[inside], register._at(g0, q.real[inside], q.imag[inside]))[0, 1]) if inside.sum() >= 500 else 0.0
    overlap = float(inside.sum() / min(f0.size, g0.size))
    turned = complex(turn(p))
    return Fit(turned, step * (c + complex(p[0], p[1]) - turned * c), likeness, float(start.lead), overlap, first.middle)
