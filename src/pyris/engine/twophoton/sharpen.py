"""Sharpens a z series with the point spread function (PSF) that was measured on the same setup (data viewer, experimental).

Richardson-Lucy deconvolution: the light is looked for that, blurred by the PSF, gives the images. The PSF is that of a focused
beam with the widths that psf.py finds with the beads, so that it needs not be on the same grid as the images. Noise gets stronger with every round. So the rounds
end when the blurred result differs from the images by no more than their noise, which is estimated from the images themselves.

What it cannot do: show what the images do not contain. Along an axis whose voxels are larger than 0.6 times the width of the PSF nothing is
changed (`axes`): with made-up images it was no gain any more at 0.6, and a loss at 0.75. In tissue the PSF is wider than that of beads on a slide, so some blur stays.
"""

from __future__ import annotations

import numpy as np
from scipy import fft, ndimage

FWHM = 2 * np.sqrt(2 * np.log(2))  # of a Gaussian with sigma 1
MAX_VOXELS = 150e6  # six copies of the stack are in memory
MOST = 40  # rounds
MOST_GUESSED = 20  # with an inferred PSF: further rounds brought little in made-up tissue (likeness to the truth 0.78, after 40 0.79), but more dark grain
BEAM = 1.287  # width in z of what two photons excite in a focused beam, in its Rayleigh lengths
FAR = 3  # Rayleigh lengths from the focus: a tenth of the light of the focus
WIDEST = 0.6  # voxel, in widths of the PSF
_KERNEL = np.outer((1, -2, 1), (1, -2, 1)) / 6.0  # blind to slopes and curves; gives white noise its own spread (Immerkaer 1996)


def axes(size_um, fwhm_um) -> tuple:
    """For z, y, x: is the PSF wide enough in voxels? Both arguments z, y, x."""
    return tuple(bool(w > 0 and d <= WIDEST * w * 1.001) for d, w in zip(size_um, fwhm_um))


def too_coarse(size_um, fwhm_um) -> list[str]:
    """What is said of the axes along which nothing is done."""
    return [f"Not in {name}: {d:.3g} µm from one {'depth' if name == 'z' else 'pixel'} to the next is too coarse for this PSF."
            for name, d, use in zip("zyx", size_um, axes(size_um, fwhm_um)) if not use]


def noise_of(images: np.ndarray) -> float:
    """Variance of the noise, mean of all voxels. With pixels as large as the PSF it is too high, and fewer rounds are made."""
    return float(np.mean([np.square(ndimage.convolve(a, _KERNEL.astype(np.float32), mode="nearest")).mean() for a in images]))


class _Blur:
    """With the PSF of a focused beam: as wide as fwhm_um in focus, wider and dimmer away from it (squared Gaussian beam). A Gaussian that is as wide at every
    depth made dark and double lines of what lies out of focus. Mirrored at the edges, by which it is its own transpose, as the method needs it."""

    def __init__(self, shape, size_um, fwhm_um, use, wait):
        self.wait = wait
        n, *plane = shape
        rayleigh = fwhm_um[0] / BEAM / size_um[0]  # in depths
        far = min(n, int(np.ceil(FAR * rayleigh))) if use[0] else 0
        wider = 1 + (np.arange(far + 1) / rayleigh) ** 2 if use[0] else np.ones(1)
        share = 1 / wider
        share /= share[0] + 2 * share[1:].sum()
        rows, columns = ((np.arange(m) / (2 * m) * (w / FWHM / d if u else 0)) ** 2 for m, w, d, u in zip(plane, fwhm_um[1:], size_um[1:], use[1:]))
        waves = 2 * np.pi ** 2 * (rows[:, None] + columns[None]).astype(np.float32)
        self.parts = [np.float32(a) * np.exp(-waves * np.float32(w)) for a, w in zip(share, wider)]  # for each distance in depths, of each wave

    def __call__(self, a: np.ndarray) -> np.ndarray:
        n = len(a)
        waves, out = np.empty_like(a), np.empty_like(a)
        for k in range(n):
            self.wait()
            waves[k] = fft.dctn(a[k], norm="ortho")
        mirrored = [*range(n), *range(n - 1, -1, -1)]
        for k in range(n):
            self.wait()
            total = waves[k] * self.parts[0]
            for d, part in enumerate(self.parts[1:], 1):
                total += part * (waves[mirrored[(k - d) % (2 * n)]] + waves[mirrored[(k + d) % (2 * n)]])
            out[k] = fft.idctn(total, norm="ortho")
        return np.maximum(out, 0, out=out)


def sharpen(images: np.ndarray, size_um, fwhm_um, rounds: int = 0, step=lambda done, of: None, at_most: int = MOST) -> tuple[np.ndarray, int]:
    """images [depth, line, pixel]; size_um of a voxel and fwhm_um of the PSF, both z, y, x. rounds 0: as many as the noise allows, and no more than at_most.
    Gives the images, with the same sum and background, and the number of rounds. step() is called often, and may wait."""
    use = axes(size_um, fwhm_um)
    if not any(use):
        raise ValueError("The voxels are too large for the PSF: there is nothing to sharpen.")
    if images.size > MAX_VOXELS:
        raise ValueError("The stack is too large to be sharpened. Choose a region.")
    most, done = rounds or at_most, 0

    def wait():
        step(done, most)
    low = float(np.percentile(images[:, ::3, ::3], 0.1))  # the method needs light, not the offset of the detector
    seen = np.maximum(images - low, 0).astype(np.float32)
    noise = noise_of(images)
    small = max(1e-6, 1e-4 * float(seen.mean()))
    blurred = _Blur(seen.shape, size_um, fwhm_um, use, wait)
    light = blurred(seen) + small  # a calm start: the noise is not taken over
    while done < most:
        again = blurred(light)
        if not rounds and float(np.mean([np.square(a - b).mean() for a, b in zip(seen, again)])) <= noise:
            break
        np.divide(seen, again + small, out=again)
        light *= blurred(again)
        done += 1
    return (light + low, done) if done else (images, 0)  # 0: the PSF is lost in the noise
