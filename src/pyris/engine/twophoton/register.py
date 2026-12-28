"""Where is the field of view of a reference image? Shift and turn between a saved image and the present one.

  1. `coarse`: normalised cross-correlation of the overlapping parts, over all shifts and some angles, in small images.
  2. `refine`: least squares at full size, for fractions of a pixel and of a degree.
  3. `best_depth`: the depth at which the present images are most similar to the reference.

Everything is in pixels of the full field, so the two images may be different imaging regions. `px_per_um` (2 x 2) says how
the image moves with the stage: shift of the image in pixels = px_per_um @ move of the stage in µm. It is measured
(engine.calibrate_stage), so neither the size of a pixel nor the direction of an axis is assumed.
"""

from __future__ import annotations

import threading
from concurrent.futures import Future
from dataclasses import dataclass
from functools import cached_property, partial

import numpy as np

from ..helpers import Pool, recording

MIN_OVERLAP = 0.2  # of the smaller image
APART_PX = 24  # another peak farther than this is another place
CLEAR_LEAD = 1.4
ANGLES = tuple(range(-10, 11, 2))


@dataclass(frozen=True)
class Picture:
    """images [channel, line, pixel] whose first pixel is at (x0, y0) of the full field."""
    images: np.ndarray
    x0: float
    y0: float

    @classmethod
    def of(cls, images, roi, skip_lines: int = 0) -> "Picture":
        """Without the first lines, in which the galvo flies back."""
        return cls(np.asarray(images, float)[:, skip_lines:], float(roi[0]), float(roi[1] + skip_lines))

    @cached_property
    def prepared(self) -> np.ndarray:
        return prepare(self.images)

    @cached_property
    def weight(self) -> np.ndarray:
        """Of each channel; together 1. Zeros: nothing but noise."""
        w = structure(self.images)
        w = np.where(w > 0.1 * w.max(), w, 0.0) if w.max() > 0.03 else np.zeros(len(w))
        return w / max(w.sum(), 1e-9)


@dataclass
class Match:
    """reference(p) looks like present(A (p - centre) + centre + shift), A: turned by `angle`."""
    shift: np.ndarray  # px
    angle: float  # degrees, in the plane of the stage
    score: float  # correlation of the overlapping parts, 1: the same
    overlap: float  # part of the smaller image
    lead: float  # how much better than any other place, 1: another one is as good
    settled: bool = True  # the refinement came to an end

    def shift_at(self, p, ref: Picture, px_per_um=None) -> np.ndarray:
        """The shift at another point of the full field than the middle of the reference: not the same if it is turned."""
        c = _centre(ref)
        return turned(self.angle, px_per_um) @ (np.asarray(p, float) - c) + c + self.shift - p

    @property
    def clear(self) -> bool:
        """One place that is better than all others."""
        return self.settled and self.score >= 0.15 and self.lead >= CLEAR_LEAD and self.overlap >= MIN_OVERLAP


# ---------------------------------------------------------------------- images
def _blur(a: np.ndarray, *sigmas: float):
    """Gaussian along the last two axes; the edge counts only what is inside. With several widths a list, for hardly more than one."""
    shape = a.shape[-2:]
    size = tuple(_fast(n + int(6 * max(sigmas)) + 1) for n in shape)
    spectrum, out = np.fft.rfft2(a, size), []
    for sigma in sigmas:
        passed, inside = spectrum, 1.0
        for axis, across in ((0, np.fft.fftfreq(size[0])[:, None]), (1, np.fft.rfftfreq(size[1]))):
            passed = passed * np.exp(-2 * (np.pi * sigma * across) ** 2).astype(a.dtype)
            f = np.exp(-2 * (np.pi * sigma * np.fft.rfftfreq(size[axis])) ** 2)
            share = np.fft.irfft(np.fft.rfft(np.ones(shape[axis]), size[axis]) * f, size[axis])[:shape[axis]]
            inside = inside * (share if axis else share[:, None])
        out.append(np.fft.irfft2(passed, size)[..., :shape[0], :shape[1]] / inside.astype(a.dtype))
    return out if len(out) > 1 else out[0]


def _fast(n: int) -> int:
    """The next size that is a product of 2, 3 and 5."""
    while True:
        m = n
        for p in (2, 3, 5):
            while m % p == 0:
                m //= p
        if m == 1:
            return n
        n += 1


def prepare(images: np.ndarray, size: int = 1) -> np.ndarray:
    """Cells without the slow background, and single bright ones not much stronger than the rest."""
    images = images.astype(np.float32)
    fine, slow = _blur(images, 1.0, 16.0) if size == 1 else (images, _blur(images, 16.0 / size))
    x = fine - slow
    power = _blur(x ** 2, 24.0 / size)
    return x / np.sqrt(power + power.mean(axis=(-1, -2), keepdims=True) + 1e-12)


def structure(images: np.ndarray) -> np.ndarray:
    """0 to 1 for each channel: how much of the image is more than noise from pixel to pixel."""
    x = images.astype(np.float32)
    x -= _blur(x, 16.0)
    x = x - x.mean(axis=(-1, -2), keepdims=True)
    v = (x ** 2).mean(axis=(-1, -2)) + 1e-12
    return np.clip((x[..., :-2] * x[..., 2:]).mean(axis=(-1, -2)) / v, 0, 1)


def _binned(p: Picture, n: int) -> Picture:
    c, h, w = p.images.shape
    a = p.images[:, :h // n * n, :w // n * n].reshape(c, h // n, n, w // n, n)
    return Picture(a.mean(axis=(2, 4)), p.x0, p.y0)


def _at(images: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Values between the pixels (linear) at places that are all inside: [..., place]."""
    h, w = images.shape[-2:]
    i, j = np.minimum(y.astype(np.intp), h - 2), np.minimum(x.astype(np.intp), w - 2)
    fy, fx = (y - i).astype(images.dtype), (x - j).astype(images.dtype)
    flat, first = images.reshape(*images.shape[:-2], h * w), i * w + j

    def line(at):
        left = flat.take(at, -1)
        return left + (flat.take(at + 1, -1) - left) * fx
    upper = line(first)
    return upper + (line(first + w) - upper) * fy


def _sample(images: np.ndarray, x: np.ndarray, y: np.ndarray):
    """Values between the pixels, and where these are inside; 0 elsewhere."""
    inside = _inside(images, x, y)
    out = np.zeros((*images.shape[:-2], *x.shape), images.dtype)
    out[..., inside] = _at(images, x[inside], y[inside])
    return out, inside


def _inside(images, x, y) -> np.ndarray:
    h, w = images.shape[-2:]
    return (x >= 0) & (y >= 0) & (x <= w - 1) & (y <= h - 1)


def _places(ref: Picture, turn: np.ndarray, to=(0.0, 0.0)) -> np.ndarray:
    """turn (2 x 2) @ (p - centre) + to for every pixel p of the reference: [x or y, line, pixel]."""
    c, (h, w) = _centre(ref), ref.images.shape[-2:]
    x, y = ref.x0 + np.arange(w) - c[0], (ref.y0 + np.arange(h) - c[1])[:, None]
    return np.stack([turn[k, 0] * x + turn[k, 1] * y + to[k] for k in (0, 1)])


def turned(angle: float, px_per_um: np.ndarray | None) -> np.ndarray:
    """A turn in the plane of the stage, as it changes places in the image (pixels need not be square)."""
    a = np.deg2rad(angle)
    r = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
    return r if px_per_um is None else px_per_um @ r @ np.linalg.inv(px_per_um)


# ---------------------------------------------------------------------- shift
def _correlation(f1, m1, f2, m2):
    """Normalised correlation for every shift u: first(p) with second(p + u), of what overlaps (Padfield 2012).
    f [channel, line, pixel], m [line, pixel]. Returns scores [channel, ...] and the number of overlapping pixels."""
    size = tuple(_fast(a + b - 1) for a, b in zip(f1.shape[-2:], f2.shape[-2:]))
    def ft(a): return np.fft.rfft2(a, size)
    def back(a): return np.fft.irfft2(a, size)
    f1, f2 = f1 * m1, f2 * m2
    a, a2, ma = ft(f1), ft(f1 ** 2), ft(m1)
    b, b2, mb = ft(f2), ft(f2 ** 2), ft(m2)
    n = np.maximum(back(ma.conj() * mb), 0)
    safe = np.maximum(n, 1)
    s1, s2 = back(a.conj() * mb), back(ma.conj() * b)
    top = back(a.conj() * b) - s1 * s2 / safe
    v1, v2 = back(a2.conj() * mb) - s1 ** 2 / safe, back(ma.conj() * b2) - s2 ** 2 / safe
    floor = 1e-6 * safe
    return top / np.sqrt(np.maximum(v1, floor) * np.maximum(v2, floor)), n


def _centre(ref: Picture) -> np.ndarray:
    h, w = ref.images.shape[-2:]
    return np.array([ref.x0 + (w - 1) / 2, ref.y0 + (h - 1) / 2])


def small(p: Picture, size: int = 4) -> Picture:
    """`size` times smaller and prepared: what the angles are tried with."""
    b = _binned(p, size)
    return Picture(prepare(b.images, size).astype(np.float32), b.x0, b.y0)


def coarse(ref: Picture, now: Picture, px_per_um=None, angles=(0.0,), size: int = 4) -> Match:
    """The best shift to a few pixels, in images `size` times smaller, for the best of the angles."""
    a, b = small(ref, size), small(now, size)
    return _best(ref, a, b, px_per_um, angles, [_at_angle(ref, a, b, px_per_um, angle, size) for angle in angles], size)


def _at_angle(ref: Picture, a: Picture, b: Picture, px_per_um, angle: float, size: int = 4):
    """For one angle: how sure each shift is, and the part of the images that overlaps at the best one. a, b: small."""
    fa, fb = a.images, b.images
    c, mid = _centre(ref), (size - 1) / 2  # of a small pixel
    ma = np.ones(fa.shape[-2:], np.float32)
    h, w = fb.shape[-2:]
    if angle:  # the present image, turned back
        px, py = np.meshgrid(b.x0 + mid + size * np.arange(w), b.y0 + mid + size * np.arange(h))
        q = np.tensordot(turned(angle, px_per_um), np.stack([px - c[0], py - c[1]]), 1)
        g, inside = _sample(fb, (q[0] + c[0] - b.x0 - mid) / size, (q[1] + c[1] - b.y0 - mid) / size)
        g, mb = g.astype(np.float32), inside.astype(np.float32)
    else:
        g, mb = fb, np.ones((h, w), np.float32)
    scores, n = _correlation(fa, ma, g, mb)
    share = np.minimum(n / min(ma.size, h * w), 1)
    sure = np.tensordot(ref.weight, scores, 1) * np.sqrt(share)  # a small overlap reaches a high score by chance
    sure[share < MIN_OVERLAP] = 0
    return sure, float(share.flat[int(np.argmax(sure))])


def _best(ref: Picture, a: Picture, b: Picture, px_per_um, angles, tried: list, size: int = 4) -> Match:
    """tried: what _at_angle gave for each angle. Changes it."""
    corner, (h, w) = np.array([b.x0 - a.x0, b.y0 - a.y0]), b.images.shape[-2:]
    best, maps = None, []
    for angle, (sure, share) in zip(angles, tried):
        turn = turned(angle, px_per_um)
        k = np.unravel_index(int(np.argmax(sure)), sure.shape)
        # shifts run from -(size of the first - 1) to size of the second - 1, the negative ones at the end
        u = np.array([k[1] - (sure.shape[1] if k[1] >= w else 0), k[0] - (sure.shape[0] if k[0] >= h else 0)])
        maps.append((turn, sure))
        if best is None or sure[k] > best[0]:
            best = (float(sure[k]), turn @ (size * u + corner), float(angle), share)
    sure, t, angle, overlap = best
    second, r = 0.0, int(np.ceil(APART_PX / size))
    for turn, m in maps:  # without the same place, which other angles see as well
        u = np.round((np.linalg.solve(turn, t) - corner) / size).astype(int)
        around = np.arange(-r, r + 1)
        m[np.ix_((u[1] + around) % m.shape[0], (u[0] + around) % m.shape[1])] = 0
        second = max(second, float(m.max()))
    return Match(t, angle, sure / np.sqrt(overlap), overlap, sure / max(second, 1e-6))


def likeness(ref: Picture, a: Picture, b: Picture, at: Match, px_per_um=None) -> tuple[float, float]:
    """Correlation of two images of the same place (even and odd frames) with the reference, as it would be without their noise.
    To compare depths: noise makes a correlation smaller, and a plane with fewer or dimmer cells has more of it than the next one, so
    the plain correlation is highest beside the true depth. How much noise there is, the two images say by how alike they are."""
    q = _places(ref, turned(at.angle, px_per_um), _centre(ref) + at.shift - (a.x0, a.y0))
    inside = _inside(a.images, *q)
    if inside.sum() < 500:
        return 0.0, 0.0
    out, use = np.zeros(2), np.flatnonzero(ref.weight)
    x, y = q[:, inside]
    ga, gb = _at(a.prepared[use], x, y), _at(b.prepared[use], x, y)
    for k, f, one, other in zip(ref.weight[use], ref.prepared[use], ga, gb):
        r = np.corrcoef([f[inside], one, other])
        out += k * r[0, 1:] / np.sqrt(max(r[1, 2], 0.1))  # almost only noise: it stays small
    return float(out[0]), float(out[1])


def refine(ref: Picture, now: Picture, start: Match, px_per_um=None, turn: bool = True) -> Match:
    """Fractions of a pixel: the shift (and angle) with the smallest squared difference of the two prepared images."""
    use = np.flatnonzero(ref.weight)
    if not len(use):
        return Match(start.shift, start.angle, 0.0, start.overlap, start.lead, False)
    weight, fa, fb = ref.weight[use], ref.prepared[use], now.prepared[use]
    gy, gx = np.gradient(fb, axis=(-2, -1))
    layers = np.stack([fb, gx, gy])
    w = fa.shape[-1]
    middle = _centre(ref) - (now.x0, now.y0)
    t, angle, step = np.array(start.shift, float), float(start.angle), 1.0
    score, share = start.score, start.overlap
    for _ in range(25):
        q = _places(ref, turned(angle, px_per_um), middle + t)
        inside = _inside(fb, *q)
        n = int(np.count_nonzero(inside))
        share = n / min(inside.size, fb[0].size)
        if n < 500:
            return Match(t, angle, 0.0, float(share), start.lead, False)
        g, dx, dy = _at(layers, *q[:, inside])
        by = _places(ref, turned(angle + 90, px_per_um) * np.pi / 180)[:, inside].astype(np.float32)  # by a degree
        rows, right, score = np.zeros((3, 3)), np.zeros(3), 0.0
        for k in range(len(use)):
            f, m, ex, ey = fa[k][inside], g[k], dx[k], dy[k]
            f, m0 = (f - f.mean()) / f.std(), m.mean()
            s = m.std()
            j = np.stack([ex, ey, ex * by[0] + ey * by[1]]) / s
            j -= j.mean(axis=1, keepdims=True)
            m = (m - m0) / s
            r = float((f * m).mean())
            score += weight[k] * r
            rows += weight[k] * r * r * (j @ j.T)  # f = r m + noise: noise does not pull the result
            right += weight[k] * r * (j @ (f - r * m))
        d = np.linalg.solve(rows, right) if turn else np.append(np.linalg.solve(rows[:2, :2], right[:2]), 0.0)
        size = np.hypot(*d[:2])
        if size > 3:
            d *= 3 / size
        t, angle = t + d[:2], angle + d[2]
        step = float(np.hypot(*d[:2]) + abs(d[2]) * np.deg2rad(1) * w / 2)
        if step < 0.002:
            break
    if np.hypot(*(t - start.shift)) > APART_PX or not np.isfinite(t).all():
        return Match(np.array(start.shift), start.angle, start.score, start.overlap, start.lead, False)
    return Match(t, float(angle), float(score), float(share), start.lead, step < 0.05)


def find(ref: Picture, now: Picture, px_per_um=None, turn: bool = True) -> Match:
    m = coarse(ref, now, px_per_um, ANGLES if turn else (0.0,))
    return refine(ref, now, m, px_per_um, turn)


class Comparer:
    """Compares pictures with one reference in processes of their own (helpers.py), on as many cores as there are, so that the window
    stays quick meanwhile. Each method gives a Future. This setup cannot record during a search; if another program does, there is less at once."""

    def __init__(self, ref: Picture, px_per_um=None, most: int = len(ANGLES)):
        """most: processes. There is never more to do at once than all angles of one picture: the next one comes long after."""
        _ = ref.prepared, ref.weight  # computed once, and sent with it
        self.ref, self.px_per_um, self._small = ref, px_per_um, small(ref)
        self.pool = Pool(_keep, (ref, px_per_um, self._small), most)
        self.job = self.pool.job()

    def coarse(self, now, angles) -> Future:
        """All angles at the same time, or one after the other while something is recorded on this computer."""
        out, b = Future(), small(now)
        parts = [self.job.submit(_compare_angles, b, some) for some in ([angles] if recording() else [(a,) for a in angles])]
        left = [len(parts)]
        lock = threading.Lock()

        def one_done(_):
            with lock:
                left[0] -= 1
                if left[0]:
                    return
            try:
                out.set_result(_best(self.ref, self._small, b, self.px_per_um, angles, [x for p in parts for x in p.result()]))
            except BaseException as error:  # also that it was cancelled
                out.set_exception(error)
        for p in parts:
            p.add_done_callback(one_done)
        return out

    def refine(self, now, start, turn: bool = True): return self.job.submit(_compare, partial(refine, turn=turn), now, (start,))
    def likeness(self, halves, at): return self.job.submit(_compare, likeness, halves[0], (halves[1], at))

    def close(self) -> None:
        self.pool.close()


_reference: list = []  # in the processes of a Comparer


def _keep(ref, px_per_um, a) -> None:
    _reference[:] = [ref, px_per_um, a]


def _compare(f, now, more):
    ref, px_per_um, _ = _reference
    return f(ref, now, *more, px_per_um)


def _compare_angles(b, angles):
    ref, px_per_um, a = _reference
    return [_at_angle(ref, a, b, px_per_um, angle) for angle in angles]


def move_for(shift, px_per_um) -> np.ndarray:
    """The move of the stage (x, y in µm) that takes a shift of the image away."""
    return -np.linalg.solve(np.asarray(px_per_um, float), np.asarray(shift, float))


# ---------------------------------------------------------------------- depth
def best_depth(z, scores) -> tuple[float, bool]:
    """Depth of the highest score between the measured ones, and whether it is inside of them. A parabola through the scores
    around the highest one."""
    z, s = np.asarray(z, float), np.asarray(scores, float)
    order = np.argsort(z)
    z, s = z[order], s[order]
    k = int(np.argmax(s))
    if len(z) < 3 or k in (0, len(z) - 1):
        return float(z[k]), False
    half = min(2, k, len(z) - 1 - k)  # as many on both sides; few, because the curve is not the same on both sides
    part = slice(k - half, k + half + 1)
    a, b, _ = np.polyfit(z[part] - z[k], s[part], 2)
    if a >= 0:
        return float(z[k]), True
    return float(z[k] + np.clip(-b / (2 * a), z[k - 1] - z[k], z[k + 1] - z[k])), True
