"""Bright pupil and whisker pad without a network: the tracker of the eye tracker, as it is in pull request 42 (engine/eyetracker/tracker.py,
commit e7fd567). When that is in master, this copy goes and trackers.py takes it from there. Please change it there, not here.

Where the pupil and the whisker pad are in one image of the eye camera. Only arrays in and numbers out.

The pupil is bright: during two-photon imaging the infrared light of the laser comes out through it. Without that light
there is no bright pupil, and none is reported.

Pupil:
  1. Start from the last image. Without one, or when that fails, search the image for spots that are brighter
     than their surround on every side, at all sizes that are allowed.
  2. Follow 64 rays from there outwards and take the steepest fall in brightness of each as the edge. No fixed threshold,
     so slow changes of the brightness do not change the diameter.
  3. Rays that end at an eyelid, a whisker or a reflection do not lie on the circle that most of the others agree on. They
     are left out, and an ellipse is fitted to the rest.
If too few rays agree, the pupil is not found in this image: the values are NaN, never those of the image before.

Whisker pad: a region that the user draws. Its shift against a reference image (normalised cross-correlation, parts of a
pixel) is the position; the mean change from one image to the next is the movement.

Positions are in pixels of the whole camera image, 0 is the centre of the first pixel.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np

NAN = float("nan")
RAYS = 64
STEP = 0.5  # px between two samples on a ray
NEW_QUALITY = 0.6  # at least, for a pupil that was not in the last image
SPOTS, MOST_SPOTS = 3, 8  # places where the search looks more closely: of each size, in all
UNEVEN = 0.2  # median deviation inside the pupil, at most, as part of its contrast
_ANGLES = np.arange(RAYS) * 2 * np.pi / RAYS
_COS, _SIN = np.cos(_ANGLES), np.sin(_ANGLES)
# triples of rays about 120 degrees apart, or closer together: a circle through each is a guess
_TRIPLES = np.array([(i, (i + a) % RAYS, (i + b) % RAYS) for a, b in ((21, 42), (13, 26), (10, 30)) for i in range(RAYS)])


class Pupil(NamedTuple):
    x: float = NAN
    y: float = NAN
    diameter: float = NAN  # of the circle with the same area
    long_axis: float = NAN
    short_axis: float = NAN
    brightness: float = NAN  # median inside the pupil
    quality: float = 0.0  # part of the rays that agree, 0 to 1

    @property
    def found(self) -> bool:
        return self.diameter == self.diameter


class Pad(NamedTuple):
    x: float = NAN
    y: float = NAN
    match: float = NAN  # correlation with the reference, up to 1
    motion: float = NAN  # mean absolute change since the last image, in grey levels


def crop(frame: np.ndarray, region) -> tuple[np.ndarray, int, int]:
    """(part of the image, its x, its y). region: [x, y, width, height] or None for all."""
    if not region:
        return frame, 0, 0
    h, w = frame.shape
    x, y, rw, rh = (int(round(v)) for v in region)
    x0, y0 = min(max(x, 0), w), min(max(y, 0), h)
    return frame[y0:max(y0, min(y + rh, h)), x0:max(x0, min(x + rw, w))], x0, y0


class PupilTracker:
    def __init__(self, region=None, min_diameter: float = 10, max_diameter: float = 150, min_contrast: float = 10,
                 min_quality: float = 0.4):
        self.region = region
        self.min_d, self.max_d = float(min_diameter), float(max_diameter)
        self.min_contrast, self.min_quality = float(min_contrast), float(min_quality)
        self.last: Pupil | None = None

    def find(self, frame: np.ndarray) -> Pupil:
        image, x0, y0 = crop(frame, self.region)
        if min(image.shape) < 8:
            return Pupil()
        out = Pupil()
        if self.last is not None:
            out = self._refine(image, self.last.x - x0, self.last.y - y0, self.last.diameter / 2)
        if not out.found:
            new = []
            for start in self._search(image):  # the clearest one first
                new.append(self._refine(image, *start))
                if new[-1].found and new[-1].quality > 0.9:
                    break
            out = max(new, key=lambda p: p.quality * np.sqrt(p.diameter) if p.found else 0, default=out)
            if out.quality < NEW_QUALITY:  # nothing says yet that it is the pupil
                out = Pupil(brightness=out.brightness, quality=out.quality)
        if out.found:
            out = out._replace(x=out.x + x0, y=out.y + y0)
            self.last = out
        else:
            self.last = None
        return out

    # ------------------------------------------------------------------ first guess
    def _search(self, image) -> list[tuple[float, float, float]]:
        """Spots that are brighter than what lies around them on every side, as (x, y, radius), up to SPOTS of each size. On
        every side: fur in bright light can be brighter than the pupil, but it goes on in some direction."""
        b = max(1, int(min(self.min_d / 5, max(image.shape) / 100)))
        h, w = image.shape[0] // b, image.shape[1] // b
        small = image[:h * b, :w * b].reshape(h, b, w, b).mean((1, 3), dtype=np.float32)
        found = []
        r = self.min_d / 2 / b
        largest = min(self.max_d / 2 / b, min(h, w) / 2)
        pad = int(2.5 * largest) + 3
        total = np.pad(np.pad(small, pad, mode="edge").cumsum(0, dtype=np.float64).cumsum(1), ((1, 0), (1, 0)))
        while r <= largest * 1.01:
            inner, side, away = max(1, round(0.6 * r)), max(1, round(0.35 * r)), max(2, round(1.7 * r))
            around = self._mean(total, side, pad - away, h + 2 * away, w + 2 * away)
            slant = round(0.71 * away)
            brightest = np.full((h, w), -np.inf)
            for dy, dx in ((0, away), (0, -away), (away, 0), (-away, 0), (slant, slant), (slant, -slant), (-slant, slant), (-slant, -slant)):
                np.maximum(brightest, around[away + dy:away + dy + h, away + dx:away + dx + w], out=brightest)
            score = self._mean(total, inner, pad, h, w) - brightest
            for _ in range(SPOTS):
                k = int(score.argmax())
                if not score.flat[k] > self.min_contrast / 2:
                    break
                j, i = k // w, k % w
                found.append((float(score.flat[k]), (i + 0.5) * b - 0.5, (j + 0.5) * b - 0.5, r * b))
                clear = max(1, round(r))
                score[max(0, j - clear):j + clear + 1, max(0, i - clear):i + clear + 1] = -np.inf
            r *= 1.25
        out = []
        for _, x, y, r in sorted(found, reverse=True):  # the same spot at about the same size only once
            if all(np.hypot(x - x1, y - y1) > 0.3 * r1 or not 0.7 < r / r1 < 1.4 for x1, y1, r1 in out):
                out.append((x, y, r))
        return out[:MOST_SPOTS]

    @staticmethod
    def _mean(total, n, start, h, w):
        """Mean of the square with 2 n + 1 pixels on each side, around each of h x w pixels from start on (in the padded image)."""
        a, b = start - n, start + n + 1
        return (total[b:b + h, b:b + w] - total[a:a + h, b:b + w] - total[b:b + h, a:a + w] + total[a:a + h, a:a + w]) / (2 * n + 1) ** 2

    # ------------------------------------------------------------------ the edge
    def _refine(self, image, x, y, r) -> Pupil:
        out = Pupil()
        for _ in range(4):
            new = self._edge(image, x, y, r)
            if not new.found:
                return new
            moved = abs(new.x - x) + abs(new.y - y) + abs(new.diameter / 2 - r)
            out, x, y, r = new, new.x, new.y, new.diameter / 2
            if moved < 0.3:
                break
        return out

    def _edge(self, image, x, y, r) -> Pupil:
        h, w = image.shape
        reach = min(1.7 * r + 5, 0.55 * self.max_d + 5)
        d = np.arange(0, reach, STEP)
        px, py = x + d[:, None] * _COS, y + d[:, None] * _SIN  # [sample, ray]
        inside = (px >= 0) & (px <= w - 1) & (py >= 0) & (py <= h - 1)
        ix, iy = np.clip(px.astype(int), 0, w - 2), np.clip(py.astype(int), 0, h - 2)
        fx, fy = np.clip(px - ix, 0, 1), np.clip(py - iy, 0, 1)
        v = ((1 - fy) * ((1 - fx) * image[iy, ix] + fx * image[iy, ix + 1])
             + fy * ((1 - fx) * image[iy + 1, ix] + fx * image[iy + 1, ix + 1]))
        core = max(2, int(0.6 * r / STEP))
        bright = float(np.median(v[:core]))
        far = v[int(1.3 * r / STEP):]
        dark = float(np.median(far)) if far.size else bright
        contrast = bright - dark
        spots = v[:core // 4 * 4].reshape(-1, 4, RAYS // 4, 4).mean((1, 3)) if core >= 4 else v[:core]  # without the noise
        if contrast < self.min_contrast or np.median(np.abs(spots - bright)) > UNEVEN * contrast:  # or it is fur
            return Pupil(brightness=bright)
        v = np.clip(v, dark - 0.2 * contrast, bright + 0.1 * contrast)  # reflections make no edge of their own
        total = np.vstack([np.zeros(RAYS), v.cumsum(0)])
        for width in (min(4.0, max(1.5, 0.25 * r)), min(10.0, 0.4 * r)):  # px on each side of the edge; wide: out of focus
            n = max(2, int(round(width / STEP)))
            k = np.arange(n, len(d) - n + 1)
            if len(k) < 3:
                return Pupil(brightness=bright)
            fall = (2 * total[k] - total[k - n] - total[k + n]) / n
            fall[~(inside[k - n] & inside[np.minimum(k + n, len(d) - 1)])] = -np.inf
            top = np.clip(fall.argmax(0), 1, len(k) - 2)
            ray = np.arange(RAYS)
            a, m, c = fall[top - 1, ray], fall[top, ray], fall[top + 1, ray]
            good = np.isfinite(a) & np.isfinite(c) & (m > 0.45 * contrast)
            if good.sum() > 0.6 * RAYS:
                break
        a, m, c = (np.where(good, q, 0.0) for q in (a, m, c))
        bend = a - 2 * m + c
        shift = np.where(bend < 0, 0.5 * (a - c) / np.where(bend < 0, bend, -1.0), 0.0)
        edge = (k[top] - 0.5 + np.clip(shift, -1, 1)) * STEP  # between sample k - 1 and sample k
        ex, ey = edge * _COS, edge * _SIN
        agree, shape = self._outline(ex, ey, good)
        if agree is None:
            return Pupil(brightness=bright)
        quality = float(agree.sum()) / RAYS
        cx, cy, long, short = shape
        size = float(np.sqrt(long * short))
        if quality < self.min_quality or not self.min_d <= size <= self.max_d or np.hypot(cx, cy) > 1.5 * r + 3:
            return Pupil(brightness=bright, quality=quality)
        return Pupil(float(x + cx), float(y + cy), size, float(long), float(short), bright, quality)

    def _outline(self, ex, ey, good):
        """(the rays that agree, (centre x, y, long axis, short axis)), or (None, None)."""
        best = None, None
        for agree in (self._circle(ex, ey, good), good):  # a pupil that is seen from the side is no circle: from all rays
            shape = None
            for _ in range(5):
                if agree is None or agree.sum() < 8:
                    shape = None
                    break
                # an ellipse through a part of the outline is a guess: a circle then
                shape = _ellipse(ex[agree], ey[agree]) if agree.sum() > 0.65 * RAYS else None
                shape = shape or _circle_as_ellipse(ex[agree], ey[agree])
                off = np.abs(_distance(ex, ey, shape))
                now = good & (off < 0.7 + 0.02 * shape[2])
                if np.array_equal(now, agree):
                    break
                agree = now
            # much better, not a little: an ellipse can also take in the edge of a lid
            if shape is not None and (best[0] is None or agree.sum() > best[0].sum() + 0.15 * RAYS):
                best = agree, shape
        return best[0], best[1] and best[1][:4]

    def _circle(self, ex, ey, good):
        """The rays whose edges lie on the circle that most of them agree on."""
        t = _TRIPLES[good[_TRIPLES].all(1)]
        if good.sum() < 8 or not len(t):
            return None
        (x1, x2, x3), (y1, y2, y3) = ex[t].T, ey[t].T
        det = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
        det[np.abs(det) < 1e-6] = np.nan
        s1, s2, s3 = x1**2 + y1**2, x2**2 + y2**2, x3**2 + y3**2
        cx = (s1 * (y2 - y3) + s2 * (y3 - y1) + s3 * (y1 - y2)) / det
        cy = (s1 * (x3 - x2) + s2 * (x1 - x3) + s3 * (x2 - x1)) / det
        rc = np.hypot(x1 - cx, y1 - cy)
        ok = (rc >= 0.4 * self.min_d) & (rc <= 0.6 * self.max_d)  # NaN is not
        if not ok.any():
            return None
        cx, cy, rc = cx[ok, None], cy[ok, None], rc[ok, None]
        off, room = np.abs(np.hypot(ex - cx, ey - cy) - rc), 1.0 + 0.08 * rc  # room: also for a pupil seen from the side
        near = (off < room) & good
        agree = near[int(np.argmax((near * (1 - 0.5 * off / room)).sum(1)))]
        return agree if agree.sum() >= 8 else None


def _circle_as_ellipse(x, y):
    p, q, c = np.linalg.lstsq(np.column_stack([x, y, np.ones(len(x))]), x**2 + y**2, rcond=None)[0]
    d = 2 * float(np.sqrt(max(c + (p**2 + q**2) / 4, 1e-9)))
    return p / 2, q / 2, d, d, np.eye(2)


def _ellipse(x, y):
    """(centre x, y, long axis, short axis, its directions), least squares; None if the points do not make a sensible one."""
    scale = max(np.abs(x).max(), np.abs(y).max(), 1e-9)
    x, y = x / scale, y / scale
    a = np.column_stack([x**2 - y**2, 2 * x * y, x, y, np.ones(len(x))])
    p = np.linalg.lstsq(a, x**2 + y**2, rcond=None)[0]
    m = np.array([[1 - p[0], -p[1]], [-p[1], 1 + p[0]]])
    if np.linalg.det(m) <= 0.1:
        return None
    centre = np.linalg.solve(m, p[2:4] / 2)
    size = p[4] + centre @ m @ centre
    values, directions = np.linalg.eigh(m)  # the smallest value first: the long axis
    if size <= 0 or values[0] <= 0:
        return None
    long, short = 2 * np.sqrt(size / values) * scale
    return None if short < 0.5 * long else (centre[0] * scale, centre[1] * scale, long, short, directions)


def _distance(x, y, shape):
    """From the outline, seen from its centre: negative inside."""
    cx, cy, long, short, directions = shape
    u, v = directions.T @ np.stack([x - cx, y - cy])
    far = np.hypot(u, v)
    return far * (1 - 1 / np.maximum(np.hypot(2 * u / long, 2 * v / short), 1e-9))


class PadTracker:
    """The whisker pad (cheek)."""

    def __init__(self, region=None, max_shift: float = 20):
        self.region = list(region) if region else None
        self.max_shift = float(max_shift)
        self.reference: np.ndarray | None = None  # the region in an image
        self._spectrum = None
        self._before = None

    def set_reference(self, frame: np.ndarray) -> None:
        self.reference = crop(frame, self.region)[0].copy() if self.region else None
        self._spectrum = None

    def forget_last(self) -> None:
        """Images are missing: the next one has no movement."""
        self._before = None

    def find(self, frame: np.ndarray) -> Pad:
        if not self.region:
            return Pad()
        part, x0, y0 = crop(frame, self.region)
        if min(part.shape) < 16:
            return Pad()
        now = part.astype(np.float32)
        motion = NAN if self._before is None or self._before.shape != now.shape else float(np.abs(now - self._before).mean())
        self._before = now
        if self.reference is None or self.reference.shape != part.shape:
            self.set_reference(frame)
        if self._spectrum is None:
            self._window = np.outer(*(np.hanning(n + 2)[1:-1] for n in part.shape)).astype(np.float32)
            self._shape = tuple(2 * n for n in part.shape)
            self._spectrum = np.conj(np.fft.rfft2(self._flat(self.reference.astype(np.float32)), self._shape))
        c = np.fft.irfft2(np.fft.rfft2(self._flat(now), self._shape) * self._spectrum, self._shape)
        reach = [int(min(self.max_shift, n // 2 - 1)) for n in part.shape]
        c = np.roll(c, reach, (0, 1))[:2 * reach[0] + 1, :2 * reach[1] + 1]
        j, i = np.unravel_index(int(c.argmax()), c.shape)
        dy = j - reach[0] + (_top(c[j - 1:j + 2, i]) if 0 < j < c.shape[0] - 1 else 0)
        dx = i - reach[1] + (_top(c[j, i - 1:i + 2]) if 0 < i < c.shape[1] - 1 else 0)
        return Pad(float(x0 + (part.shape[1] - 1) / 2 + dx), float(y0 + (part.shape[0] - 1) / 2 + dy), float(c[j, i]), motion)

    def _flat(self, a):
        """Without its mean, fading out to the sides, and of size 1: brightness and contrast do not count."""
        a = (a - (a * self._window).sum() / self._window.sum()) * self._window
        size = float(np.sqrt((a * a).sum()))
        return a / size if size > 0 else a


def _top(three) -> float:
    """Where the parabola through three values has its top, from the middle one."""
    a, m, c = (float(v) for v in three)
    bend = a - 2 * m + c
    return 0.5 * (a - c) / bend if bend < 0 else 0.0
