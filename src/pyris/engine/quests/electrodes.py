"""Finds the electrodes of the EEG probe (roi_templates/eeg_electrodes.yaml) in a widefield image. Then it is known where any template lies that has a place on the brain, without a network and
without vessels, which the electrodes hide.

The pattern of dark discs is looked for in many sizes and directions, then laid on the middles of the discs that are there. Front and back follow from the pattern, which is narrow in front; left
and right do not, because it is the same in a mirror. That the grid of the brain follows from it assumes that the probe was put with its zero on bregma, which nothing in the image proves: it is a proposal.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from ..brainalign import Stopped
from ..config import REPO_ROOT
from . import recipe, template
from .own_making import smaller

PROBE = REPO_ROOT / recipe.FOLDER / "eeg_electrodes.yaml"
FEWEST, FARTHEST = 0.9, 0.06  # share of the electrodes that are seen at their place, and their median distance in mm. In 25 recordings with a probe at worst 0.97 and 0.028, in 64 without at best 0.87, and 0.09 for those with many
SIDE = 700  # px: larger images are made smaller, by whole numbers
SIZES = np.arange(75, 126, 5) / 1200  # px per mm that are tried, for an image whose longer side is 1: it shows 10 to 16 mm
TURNS = np.radians(np.r_[np.arange(-18, 19, 6), np.arange(162, 199, 6)])  # the front up or down, and a little turned
DARK, DISC = 100.0, 0.32  # counts of a camera without light, at most; mm from its expected place in which a disc is looked for


@dataclass(frozen=True)
class Place:
    a: complex  # position in the image, from the corner of the first pixel = a * z + b, z in mm: x to the side, y to the back
    b: complex
    seen: int
    off: float  # mm, median, of the search: what the limit is for, not how well each ROI lies


@lru_cache(maxsize=1)
def probe() -> template.Template:
    return template.read(PROBE)


def _middles(t: template.Template) -> np.ndarray:
    return np.array([np.mean([complex(*c) for c in s]) for s in t.shapes])


def on(image: np.ndarray, rois: template.Template, mirrored: bool = False, stop=lambda: False, step=lambda share: None) -> np.ndarray | None:
    """Where this template lies by the electrodes, in pixels from the corner of the first one, as auto_rois.find gives it. None: no probe is seen. ValueError: the template has no place on the brain."""
    t = probe()
    if not fits(rois):
        raise ValueError("The template has no place on the brain")
    mm = t.mm / 2  # of a unit of the template
    found = find(image, _middles(t) * mm, stop, step)
    if found is None:
        return None
    a, b = found.a * mm, found.b
    return template.carried(np.array([a.real, a.imag, b.real, b.imag, float(mirrored)]), t, rois)


def fits(rois: template.Template) -> bool:
    return template.on_brain(rois) is not None


def find(image: np.ndarray, at: np.ndarray, stop=lambda: False, step=lambda share: None) -> Place | None:
    """at: the middles of the electrodes in mm. Stopped: stop() said so."""
    by = max(1, int(np.ceil(max(np.shape(image)) / SIDE)))
    v = np.nan_to_num(np.asarray(smaller(np.asarray(image), by), float))
    if min(v.shape) < 100:
        return None
    seen, off, a, b = _best(v, at, stop, step)
    return Place(a * by, by * (b + 0.5 + 0.5j), seen, off) if seen >= FEWEST * len(at) and off <= FARTHEST else None


# ------------------------------------------------------------------ steps
def _blurred(v: np.ndarray, s: float) -> np.ndarray:
    """Gaussian, by its transform; beyond the edge as in a mirror."""
    n = min(int(3 * s) + 1, min(v.shape) - 1)
    p = np.pad(v, n, mode="reflect")
    fy, fx = np.fft.fftfreq(p.shape[0])[:, None], np.fft.rfftfreq(p.shape[1])[None]
    return np.fft.irfft2(np.fft.rfft2(p) * np.exp(-2 * (np.pi * s) ** 2 * (fy ** 2 + fx ** 2)), p.shape)[n:-n, n:-n]


def _dark(v: np.ndarray, zero: float, px: float) -> np.ndarray:
    """How much darker than around it each place is, for discs of about 0.5 mm. px: of this image in one of an image of 1200, for which the numbers are."""
    light = np.log(np.maximum(v - zero + 10, 3))
    d = np.max([_blurred(light, 1.6 * s * px) - _blurred(light, 0.6 * s * px) for s in (12, 16, 20)], 0)
    return _blurred(np.clip(d / np.sqrt(np.maximum(_blurred(d * d, 120 * px), 0) + 1e-6), -1, 3), 6 * px)


def _tried(d: np.ndarray, q: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    """[y, x]: the mean darkness at the electrodes q, with the middle of the pattern at each of these places."""
    h, w = d.shape
    total = np.zeros((len(ys), len(xs)))
    for k in q:
        y, x = np.round(ys + k.imag).astype(int), np.round(xs + k.real).astype(int)
        inside = ((y >= 0) & (y < h))[:, None] & ((x >= 0) & (x < w))[None]
        total += np.where(inside, d[np.clip(y, 0, h - 1)[:, None], np.clip(x, 0, w - 1)[None]], -0.3)
    return total / len(q)


def _discs(v: np.ndarray, q: np.ndarray, size: float, zero: float) -> np.ndarray:
    """The middle of the dark disc near each expected place, nan where there is none. size: px per mm."""
    r, out = DISC * size, np.full(len(q), np.nan + 0j)
    n = int(1.5 * r)
    yy, xx = np.mgrid[-n:n + 1, -n:n + 1]
    away = np.hypot(xx, yy)
    for k, z in enumerate(q):
        x, y = int(round(z.real)), int(round(z.imag))
        if x < n or y < n or x >= v.shape[1] - n or y >= v.shape[0] - n:
            continue
        p = v[y - n:y + n + 1, x - n:x + n + 1]
        ring, low = np.median(p[(away > 1.05 * r) & (away < 1.5 * r)]), np.percentile(p[away < r], 8)
        dark = (p < (ring + low) / 2) & (away < 1.15 * r)
        if (ring - low) / max(ring - zero, 1) < 0.15 or not dark.any():
            continue
        c = np.median(xx[dark]) + 1j * np.median(yy[dark])
        for _ in range(3):  # what belongs to another disc or a wire falls out
            near = dark & (np.abs(xx + 1j * yy - c) < 0.9 * r)
            c = xx[near].mean() + 1j * yy[near].mean() if near.any() else c
        if 0.06 < near.sum() / size ** 2 < 0.45:
            out[k] = x + 1j * y + c
    return out


def _fitted(z: np.ndarray, w: np.ndarray) -> tuple[complex, complex]:
    a, b = np.linalg.lstsq(np.stack([z, np.ones_like(z)], 1), w, rcond=None)[0]
    return a, b


def _best(v: np.ndarray, at: np.ndarray, stop, step) -> tuple[int, float, complex, complex]:
    """(electrodes seen, distance in mm, a, b) of the best place."""
    (h, w), px, zero = v.shape, max(v.shape) / 1200, min(DARK, float(np.percentile(v, 1)))
    d, smooth = _dark(v, zero, px), _blurred(v, 1.5 * px)
    middle = at.mean()
    z, tried = at - middle, []
    xs, ys = np.arange(0.25 * w, 0.76 * w, 14 * px), np.arange(0.25 * h, 0.76 * h, 14 * px)
    for i, size in enumerate(SIZES * max(v.shape)):
        step(0.8 * i / len(SIZES))
        for turn in TURNS:
            if stop():
                raise Stopped("a recording has started")
            a = size * np.exp(1j * turn)
            t = _tried(d, a * z, xs, ys)
            y, x = np.unravel_index(t.argmax(), t.shape)
            tried.append((t[y, x], a, xs[x] + 1j * ys[y]))
    tried.sort(key=lambda t: -t[0])
    found = (0, np.inf, 1 + 0j, 0j)
    for i, (_, a, b) in enumerate(tried[:8]):
        step(0.8 + 0.2 * i / 8)
        for size, turn, reach in ((0.02, 0.03, 8), (0.008, 0.01, 4)):  # nearer and nearer
            some = [a * (1 + i * size) * np.exp(1j * j * turn) for i in (-1, 0, 1) for j in (-1, 0, 1)]
            grid = np.arange(-2, 3) * reach * px
            t = [_tried(d, k * z, b.real + grid, b.imag + grid) for k in some]
            k = int(np.argmax([u.max() for u in t]))
            y, x = np.unravel_index(t[k].argmax(), t[k].shape)
            a, b = some[k], b + grid[x] + 1j * grid[y]
        for _ in range(5):
            if stop():
                raise Stopped("a recording has started")
            c = _discs(smooth, a * z + b, abs(a), zero)
            ok = np.isfinite(c)
            for _ in range(3):
                if ok.sum() < 6:
                    break
                a, b = _fitted(z[ok], c[ok])
                off = np.abs(a * z + b - c)
                ok = ok & (off < max(0.12 * abs(a), 3 * np.median(off[ok])))
            if ok.sum() < 6:
                break
            now = int(ok.sum()), float(np.median(off[ok]) / abs(a)), a, b - a * middle
            if (now[0], -now[1]) > (found[0], -found[1]):
                found = now
    if found[0]:  # the smallest median may leave a few of them beside their ROI: last of all, all count alike
        _, _, a, b = found
        b = b + a * middle
        c = _discs(smooth, a * z + b, abs(a), zero)
        ok = np.isfinite(c) & (np.abs(a * z + b - c) < 0.2 * abs(a))
        if ok.sum() >= found[0]:
            a, b = _fitted(z[ok], c[ok])
            found = *found[:2], a, b - a * middle  # whether it is a probe is told by the numbers before
    return found
