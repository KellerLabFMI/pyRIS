"""The point spread function (PSF) guessed from a z series itself, for recordings of a setup whose PSF was not measured with beads.

Dendrites and axons that are thinner than the PSF look as wide and as long in z as the PSF makes them. A blurred line is fitted to many places on such
processes, in all depths at once. The thinnest ones of them count, because a process that is thicker than the PSF says more about itself.

What comes out is never less than the PSF, but may be more: it holds the thickness of the processes, and what moved while a depth was recorded. So it is no
measurement of the microscope, and it is not kept as one. The same width is taken for x and y. All widths are full widths at half height.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import ndimage, optimize

from .sharpen import FWHM, noise_of

PLACES, ENOUGH = 600, 100  # that are looked at, until there are so many fits
LEAST = 12  # fits that are needed
SURE = 0.12  # error of a width, at most, as a share of it; with 0.2 dim images gave a PSF that is a sixth too small
ROUGH = 0.3  # what a fit may leave, beside the noise, against the brightness of the process
THINNEST = 0.4  # share of the fits that counts
APART_UM = 3.0
SIDE_UM, DEEP_UM = 1.6, 8.0  # around a place: what a fit sees, to each side and up and down
STEEPEST = 3.0  # µm up or down for each µm sideways
WIDE_UM, LONG_UM = (0.1, 2.5), (0.3, 12.0)  # beyond these it is no PSF of a confocal or two-photon microscope
DEEP_ENOUGH = 1.5  # depth of the z series, in lengths of the PSF, at least. In made-up tissue it was right with 1.0 still
PART = 100e6  # voxels: a larger stack is looked at in parts, because this takes three times the memory of the images
SMOOTH_UM, SMOOTH_DEEP_UM = 0.4, 1.0  # sigma, only to find the processes


@dataclass(frozen=True)
class Guess:
    fwhm_um: tuple = (0.0, 0.0, 0.0)  # z, y, x; 0: none
    spread_um: tuple = (0.0, 0.0)  # z and sideways: between the quarters of the fits
    fits: int = 0
    why: str = ""  # there is none

    def __bool__(self) -> bool:
        return not self.why


def places(images: np.ndarray, size_um, count: int = PLACES, seed: int = 0) -> np.ndarray:
    """Rows (depth, line, pixel) on bright lines, each at the depth where it is brightest, by lot and not near each other."""
    dy, dx = size_um[1:]
    sigma = [max(SMOOTH_UM / d, 0.7) for d in (dy, dx)]
    ridge = np.empty(images.shape, np.float32)
    for k, a in enumerate(ndimage.gaussian_filter1d(images, SMOOTH_DEEP_UM / size_um[0], axis=0, output=np.float32)):
        yy, xx, yx = (ndimage.gaussian_filter(a, sigma, order=o) / s for o, s in (((2, 0), dy * dy), ((0, 2), dx * dx), ((1, 1), dy * dx)))
        middle, off = (yy + xx) / 2, np.hypot((yy - xx) / 2, yx)
        ridge[k] = np.where(np.abs(middle + off) < 0.5 * (off - middle), off - middle, 0)  # darker to both sides, but not along it
    edge = [int(np.ceil(SIDE_UM / d)) + 1 for d in (dy, dx)]
    inside = ridge[:, edge[0]:-edge[0], edge[1]:-edge[1]]
    if min(inside.shape) < 1 or not inside.any():
        return np.empty((0, 3), int)
    level = np.percentile(inside[:, ::2, ::2], 97)
    top = (ridge > level) & (ridge >= ndimage.maximum_filter(ridge, (3, 3, 3)))
    top[:, :edge[0]] = top[:, -edge[0]:] = top[:, :, :edge[1]] = top[:, :, -edge[1]:] = False
    top[[0, -1]] = False  # brighter still beyond the stack, perhaps
    found = np.argwhere(top)
    chosen: list = []
    for p in found[np.random.default_rng(seed).permutation(len(found))]:
        if all(np.hypot((p[1] - q[1]) * dy, (p[2] - q[2]) * dx) > APART_UM or abs(p[0] - q[0]) * size_um[0] > 2 * DEEP_UM for q in chosen):
            chosen.append(p)
            if len(chosen) == count:
                break
    return np.array(chosen, int).reshape(-1, 3)


def fit(images: np.ndarray, size_um, at, noise: float) -> tuple | str:
    """(width, length in z) in µm of the blurred line at a place, or why there is no clear one."""
    got = line_at(images, size_um, at, noise)
    return got if isinstance(got, str) else got[:2]


def line_at(images: np.ndarray, size_um, at, noise: float) -> tuple | str:
    """(width, length in z, turn from the x axis to the y axis in rad) of the blurred line at a place, or why there is no clear one."""
    n = [int(np.ceil(reach / d)) for reach, d in zip((DEEP_UM, SIDE_UM, SIDE_UM), size_um)]
    cut = tuple(slice(max(0, p - k), p + k + 1) for p, k in zip(at, n))
    part = images[cut].astype(np.float64)
    if len(part) < 4:
        return "too few depths"
    z, y, x = np.meshgrid(*((np.arange(c.start, c.start + m) - p) * d for c, m, p, d in zip(cut, part.shape, at, size_um)), indexing="ij")
    round_ = np.hypot(y[0], x[0]) <= SIDE_UM
    z, y, x, v = (a[:, round_] for a in (z, y, x, part))
    flat = v[np.abs(z[:, 0]) <= 1.0].mean(0)
    low = float(np.percentile(flat, 20))
    high = float(flat.max()) - low
    if high <= 0:
        return "dark"
    w = np.maximum(flat - low - 0.3 * high, 0)  # the direction in which it is longest
    y0, x0 = y[0], x[0]
    turn = 0.5 * np.arctan2(2 * (w * y0 * x0).sum(), (w * (x0 ** 2 - y0 ** 2)).sum())
    grey = max(noise, 1e-12) ** 0.5

    def shape(p):
        across, along = y * np.cos(p[2]) - x * np.sin(p[2]) - p[1], y * np.sin(p[2]) + x * np.cos(p[2])
        length = p[5] ** 2 + (p[3] * p[4]) ** 2  # of a line that goes up or down
        return np.exp(-across ** 2 / (2 * p[4] ** 2) - (z - p[0] - p[3] * along) ** 2 / (2 * length))

    def both(p):
        """The best brightness and background for this shape are found at once."""
        s = shape(p)
        a = np.stack([s.ravel(), np.ones(s.size), z.ravel()])
        q = np.linalg.solve(a @ a.T + 1e-9 * np.eye(3), a @ v.ravel())
        return q, (q @ a - v.ravel()) / high
    #        depth, beside, turn, slope, sigma sideways, sigma in z
    start = np.array([0.0, 0.0, turn, 0.0, 0.4, 1.2])
    least = np.array([-1.5 * size_um[0], -0.8, turn - 1.6, -STEEPEST, WIDE_UM[0] / FWHM, LONG_UM[0] / FWHM])
    most = np.array([1.5 * size_um[0], 0.8, turn + 1.6, STEEPEST, WIDE_UM[1] / FWHM, LONG_UM[1] / FWHM])
    got = optimize.least_squares(lambda p: both(p)[1], start, bounds=(least, most), x_scale=(1, 0.3, 0.5, 0.5, 0.3, 1), max_nfev=25, xtol=1e-3, ftol=1e-4)
    (bright, _low, _slope), rest = both(got.x)
    near = np.minimum(got.x - least, most - got.x)[[0, 1, 3, 4, 5]] < 1e-3
    left = float(np.mean(rest ** 2)) * high ** 2
    if near.any():
        return "at a limit: " + ", ".join(name for name, there in zip(("depth", "place", "slope", "width", "length"), near) if there)
    if bright < 2 * grey:
        return "dim"
    if left > 2.5 * noise + (ROUGH * bright) ** 2:
        return "fits badly"
    try:
        error = np.sqrt(np.diag(np.linalg.inv(got.jac.T @ got.jac)) * np.mean(rest ** 2))
    except np.linalg.LinAlgError:
        return "unsure"
    if error[4] > SURE * got.x[4] or error[5] > SURE * got.x[5]:
        return "unsure"
    return got.x[4] * FWHM, got.x[5] * FWHM, got.x[2]


def fits_in(images: np.ndarray, size_um, step=lambda done, of: None, lost: list | None = None) -> np.ndarray:
    """Rows (width, length in z) in µm, the thinnest first. lost: gets for each other place why it was left out."""
    parts = int(np.ceil(images.size / PART))
    if parts > 1:
        side = 1 + int(np.argmax(images.shape[1:]))
        fits = [_fits(a, size_um, lambda done, of, k=k: step(k + done, parts), lost, parts) for k, a in enumerate(np.array_split(images, parts, side))]
        return np.array(sorted(tuple(f) for some in fits for f in some)).reshape(-1, 2)
    return _fits(images, size_um, step, lost, 1)


def _fits(images, size_um, step, lost, parts: int) -> np.ndarray:
    """Of one of so many parts, each with its share of the places."""
    some = places(images, size_um, PLACES // parts)
    noise = noise_of(images) if len(some) else 0.0
    enough = -(-ENOUGH // parts)
    fits = []
    for k, at in enumerate(some):
        if len(fits) == enough:
            break
        step(max(k / len(some), len(fits) / enough), 1)
        one = fit(images, size_um, at, noise)
        if not isinstance(one, str):
            fits.append(one)
        elif lost is not None:
            lost.append(one)
    return np.array(sorted(fits)).reshape(-1, 2)


def guess(images: np.ndarray, size_um, step=lambda done, of: None) -> Guess:
    """images [depth, line, pixel], one for each depth, in line with each other; size_um of a voxel in z, y, x."""
    if len(images) < 5:
        return Guess(why="the z series has too few depths")
    fits = fits_in(images, size_um, step)
    if len(fits) < LEAST:
        return Guess(fits=len(fits), why=f"it shows too few thin, bright dendrites or axons ({len(fits)} of the {LEAST} that are needed)")
    thin = fits[:max(LEAST, int(len(fits) * THINNEST))]
    wide, long_ = np.median(thin, 0)
    if size_um[0] * len(images) < DEEP_ENOUGH * long_:
        return Guess(fits=len(fits), why=f"the z series is not deep enough: {size_um[0] * len(images):.3g} µm, and the blur is about {long_:.2g} µm long")
    quarters = np.percentile(thin, (25, 75), axis=0)
    spread = quarters[1] - quarters[0]
    return Guess((float(long_), float(wide), float(wide)), (float(spread[1]), float(spread[0])), len(fits))
