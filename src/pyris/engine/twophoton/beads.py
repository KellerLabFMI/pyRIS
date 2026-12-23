"""Point spread function (PSF) from a stack of images of fluorescent beads of a known size. Only numbers in, numbers out.

  find      single beads: bright spots that are alone, away from the edges and in the depth range
  fit       a 3D Gaussian, blurred by a sphere of the size of the bead, to each of them. The width of the Gaussian is the
            PSF without the bead
  average   the beads on top of each other, moved by fractions of a pixel, with the background taken away

Widths are full widths at half maximum (FWHM) in µm. Axes of all arrays: depth, line, pixel (z, y, x).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

FWHM = 2 * np.sqrt(2 * np.log(2))  # of a Gaussian with sigma 1
NEAR_UM = 2.5  # room around a bead, to each side
EXPLAINED = 0.8  # of the variance, by the fit
APART = 0.2  # a bead that differs from the median by this part is not a single one
BRIGHT = 0.7 * 32767  # mean of the brightest pixel: single images are cut off


@dataclass
class Bead:
    at: tuple  # z µm (as given), line, pixel in the image
    fwhm: tuple  # x, y, z in µm, without the size of the bead
    peak: float  # above the background
    background: float
    explained: float


@dataclass
class Found:
    beads: list
    left_out: dict  # reason -> number
    fwhm: tuple | None = None  # x, y, z: median
    spread: tuple | None = None  # half of the range that holds the middle 68 %
    psf: np.ndarray | None = None  # average, its sum is 1
    fitted: np.ndarray | None = None  # the Gaussian with fwhm on the same grid
    grid_um: tuple | None = None  # z, y, x distance of its points


def sphere(diameter: float) -> np.ndarray:
    """Points (z, y, x) spread evenly in a sphere, with its variance along every axis: d² / 20."""
    if diameter <= 0:
        return np.zeros((1, 3))
    a = np.linspace(-1, 1, 7)
    p = np.stack(np.meshgrid(a, a, a, indexing="ij"), -1).reshape(-1, 3)
    p = p[(p ** 2).sum(1) <= 1]
    return p / np.sqrt((p[:, 0] ** 2).mean()) * diameter / np.sqrt(20)


def _model(p, z, y, x, ball, slopes=True):
    """Spot with background p[0], brightness p[1], centre p[2:5] and log sigma p[5:8] (z, y, x). With its derivatives."""
    value, d_at, d_width = [], [], []
    for k, grid in enumerate((z, y, x)):
        s = np.exp(p[5 + k])
        u = (grid - p[2 + k] - ball[:, k, None]) / s
        g = np.exp(-u * u / 2)
        value.append(g)
        d_at.append(g * u / s)
        d_width.append(g * u * u)

    def product(a, b, c):
        return np.tensordot(a[:, :, None] * b[:, None, :], c, (0, 0)) / len(ball)
    spot = product(*value)
    f = p[0] + p[1] * spot
    if not slopes:
        return f
    j = [np.ones_like(spot), spot]
    for d in (d_at, d_width):
        for k in range(3):
            parts = list(value)
            parts[k] = d[k]
            j.append(p[1] * product(*parts))
    return f, j


def fit(a, z, y, x, bead_um: float, start) -> tuple[np.ndarray, float]:
    """Least squares (Levenberg-Marquardt). start: z, y, x of the centre. Returns the parameters of _model and the part of the
    variance that they explain within the spot."""
    ball = sphere(bead_um)
    low = float(np.median(a))
    p = np.array([low, float(a.max()) - low, *start, np.log(1.5 / FWHM), np.log(0.7 / FWHM), np.log(0.7 / FWHM)])
    p[5] = np.log(max(1.0, np.ptp(z) / 5) / FWHM)
    damp = 1e-2
    f, j = _model(p, z, y, x, ball)
    left = float(((a - f) ** 2).sum())
    for _ in range(60):
        m = np.stack([v.ravel() for v in j])
        h, g = m @ m.T, m @ (a - f).ravel()
        for _ in range(12):
            step = np.linalg.solve(h + damp * np.diag(np.diag(h) + 1e-12), g)
            step[5:] = np.clip(step[5:], -0.5, 0.5)
            new = p + step
            new_f = _model(new, z, y, x, ball, slopes=False)
            new_left = float(((a - new_f) ** 2).sum())
            if new_left < left:
                break
            damp *= 4
        else:
            break
        better, p, left, damp = left - new_left, new, new_left, damp / 5
        if better < 1e-7 * left:
            break
        f, j = _model(p, z, y, x, ball)
    fitted = _model(p, z, y, x, ball, slopes=False)
    spot = fitted - p[0] > 0.1 * (fitted - p[0]).max()
    if p[1] <= 0 or spot.sum() < 10:
        return p, 0.0
    return p, 1 - float(((a - fitted)[spot] ** 2).sum()) / max(1e-12, float(((a - a[spot].mean())[spot] ** 2).sum()))


def _smooth(a: np.ndarray, sigma: float, axis: int) -> np.ndarray:
    n = int(np.ceil(3 * sigma))
    if n < 1:
        return a
    k = np.exp(-(np.arange(-n, n + 1) / sigma) ** 2 / 2).astype(np.float32)
    k /= k.sum()
    pad = [(0, 0)] * a.ndim
    pad[axis] = (n, n)
    b = np.pad(a, pad, mode="edge")
    size = a.shape[axis]
    return sum(w * np.take(b, range(i, i + size), axis=axis) for i, w in enumerate(k))


def _spots(flat: np.ndarray, um) -> list[tuple[int, int]]:
    """Local maxima (line, pixel) that stand out from the noise, the brightest first."""
    low = np.median(flat)
    noise = 1.4826 * np.median(np.abs(flat - low)) + 1e-9
    limit = low + max(8 * noise, 0.1 * (flat.max() - low))
    top = flat
    for axis, size in enumerate(um):  # largest value within 0.5 µm
        n = max(1, int(round(0.5 / size)))
        pad = [(0, 0), (0, 0)]
        pad[axis] = (n, n)
        top = np.lib.stride_tricks.sliding_window_view(np.pad(top, pad, constant_values=-np.inf), 2 * n + 1, axis=axis).max(-1)
    y, x = np.nonzero((flat == top) & (flat > limit))
    order = np.argsort(-flat[y, x])
    return list(zip(y[order].tolist(), x[order].tolist()))


def find(stack: np.ndarray, z, um, bead_um: float, middle: float = 1.0, at_most: int = 40, cancelled=lambda: False) -> Found:
    """stack [z, y, x], z: the depth of every image, um: height and width of a pixel. middle: only beads in this middle part of
    the lines."""
    stack, z = np.asarray(stack, np.float32), np.asarray(z, float)
    if len(z) < 7 or (np.diff(z) <= 0).any():
        raise ValueError("The depths of the stack do not increase evenly.")
    high, wide = stack.shape[1:]
    flat = _smooth(_smooth(stack.max(0), 0.12 / um[0], 0), 0.12 / um[1], 1)
    out, beads = {}, []

    def leave(why):
        out[why] = out.get(why, 0) + 1
    spots = _spots(flat, um)
    low = np.median(flat)
    ny, nx = (int(np.ceil(NEAR_UM / u)) for u in um)
    for n, (y, x) in enumerate(spots):
        if cancelled():
            break
        if len(beads) >= at_most:
            leave("more than needed")
            continue
        if not (ny <= y < high - ny and nx <= x < wide - nx):
            leave("at the edge of the image")
            continue
        if abs(x - (wide - 1) / 2) > middle * wide / 2:
            leave("not in the middle part of the lines")
            continue
        if any(m != n and np.hypot((y - b) * um[0], (x - a) * um[1]) < 1.6 * NEAR_UM and flat[b, a] - low > 0.15 * (flat[y, x] - low)
               for m, (b, a) in enumerate(spots)):
            leave("another bead beside it")
            continue
        box = stack[:, y - ny:y + ny + 1, x - nx:x + nx + 1]
        if box[:, ny - 2:ny + 3, nx - 2:nx + 3].max() > BRIGHT:
            leave("too bright")
            continue
        by = [max(1, int(0.12 / u)) for u in um]  # small pixels together: faster, and nothing is lost
        h, w = (box.shape[1] // by[0]) * by[0], (box.shape[2] // by[1]) * by[1]
        a = box[:, :h, :w].reshape(len(z), h // by[0], by[0], w // by[1], by[1]).mean((2, 4)).astype(float)
        ys = (np.arange(h).reshape(-1, by[0]).mean(1) - ny) * um[0]
        xs = (np.arange(w).reshape(-1, by[1]).mean(1) - nx) * um[1]
        along = _smooth(box[:, ny - by[0]:ny + by[0] + 1, nx - by[1]:nx + by[1] + 1].mean((1, 2)), 1.0, 0)
        try:
            p, explained = fit(a, z, ys, xs, bead_um, (z[int(along.argmax())], 0.0, 0.0))
        except np.linalg.LinAlgError:
            leave("no clear spot")
            continue
        fwhm = FWHM * np.exp(p[5:])
        if min(p[2] - z[0], z[-1] - p[2]) < 0.75 * fwhm[0]:
            leave("not inside the depth range")
        elif explained < EXPLAINED or p[1] <= 0 or np.hypot(*p[3:5]) > 0.7 or not (0.05 < fwhm).all() or (fwhm[1:] > NEAR_UM).any():
            leave("no clear spot")
        else:
            beads.append(Bead((float(p[2]), y + p[3] / um[0], x + p[4] / um[1]), tuple(float(v) for v in fwhm[::-1]), float(p[1]),
                              float(p[0]), float(explained)))
    while len(beads) > 2:  # two beads that touch are wider than one
        w = np.array([b.fwhm for b in beads])
        off = np.abs(w / np.median(w, 0) - 1).max(1)
        if off.max() <= APART:
            break
        beads.pop(int(off.argmax()))
        leave("another size than the others")
    found = Found(beads, out)
    if beads:
        w = np.array([b.fwhm for b in beads])
        found.fwhm = tuple(np.median(w, 0).tolist())
        found.spread = tuple(((np.percentile(w, 84, 0) - np.percentile(w, 16, 0)) / 2).tolist())
        average(found, stack, z, um)
    return found


def _between(a, at, new):
    """Values at new places along the first axis: cubic, also for depths that are not evenly spaced."""
    slope = np.gradient(a, at, axis=0)
    i = np.clip(np.searchsorted(at, new) - 1, 0, len(at) - 2)
    h = at[i + 1] - at[i]
    t = np.clip((new - at[i]) / h, 0, 1)
    t, h = (v.reshape(-1, *[1] * (a.ndim - 1)) for v in (t, h))
    return ((1 + 2 * t) * (1 - t) ** 2 * a[i] + t * (1 - t) ** 2 * h * slope[i]
            + t * t * (3 - 2 * t) * a[i + 1] + t * t * (t - 1) * h * slope[i + 1])


def average(found: Found, stack, z, um) -> None:
    """Every bead moved to the middle of one grid, each with the same weight. The size of the beads is still in it."""
    step, side = float(np.diff(z).mean()), min(um)
    room = min(min(b.at[0] - z[0], z[-1] - b.at[0]) for b in found.beads)
    nz, n = int(room / step), int(NEAR_UM * 0.8 / side)
    gz, g = np.arange(-nz, nz + 1) * step, np.arange(-n, n + 1) * side
    total = np.zeros((len(gz), len(g), len(g)))
    for b in found.beads:
        ny, nx = (int(np.ceil(NEAR_UM / u)) for u in um)
        y, x = (int(round(v)) for v in b.at[1:])
        y0, x0 = max(0, y - ny), max(0, x - nx)
        a = stack[:, y0:y + ny + 1, x0:x + nx + 1].astype(float)
        a = _between(a, z, b.at[0] + gz)
        a = _between(a.transpose(1, 0, 2), (np.arange(a.shape[1]) + y0 - b.at[1]) * um[0], g).transpose(1, 0, 2)
        a = _between(a.transpose(2, 0, 1), (np.arange(a.shape[2]) + x0 - b.at[2]) * um[1], g).transpose(1, 2, 0)
        total += (a - b.background) / b.peak
    total = np.clip(total, 0, None)
    found.psf = (total / total.sum()).astype(np.float32)
    s = np.array(found.fwhm)[::-1] / FWHM
    f = [np.exp(-(v / w) ** 2 / 2) for v, w in zip((gz, g, g), s)]
    f = f[0][:, None, None] * f[1][:, None] * f[2]
    found.fitted = (f / f.sum()).astype(np.float32)
    found.grid_um = (step, side, side)
