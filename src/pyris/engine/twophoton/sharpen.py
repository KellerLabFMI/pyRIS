"""Sharpens a z series with the point spread function (PSF) that was measured on the same setup (data viewer, experimental).

Richardson-Lucy deconvolution: the light is looked for that, blurred by the PSF, gives the images. The PSF is the Gaussian that psf.py fits to
the beads, given by its widths, so that it needs not be on the same grid as the images. Noise gets stronger with every round. So the rounds
end when the blurred result differs from the images by no more than their noise, which is estimated from the images themselves.

What it cannot do: show what the images do not contain. Along an axis whose voxels are larger than 0.6 times the width of the PSF nothing is
changed (`axes`): with made-up images it was no gain any more at 0.6, and a loss at 0.75. In tissue the PSF is wider than that of beads on a slide, so some blur stays.
"""

from __future__ import annotations

import numpy as np
from scipy import ndimage

FWHM = 2 * np.sqrt(2 * np.log(2))  # of a Gaussian with sigma 1
MAX_VOXELS = 150e6  # four copies of the stack are in memory
MOST = 40  # rounds
MOST_GUESSED = 15  # with an inferred PSF. In made-up tissue seen through a focused beam (wider sideways out of focus, which the Gaussian is not) more rounds
# brought nothing (likeness to the truth 0.76 after 12, 0.77 after 20 and 40), but dark lines beside the processes: 0.1, 0.5 and 2.5 % of the voxels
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


def _blurred(a: np.ndarray, sigma, wait) -> np.ndarray:
    """In parts, with wait() before each. Mirrored at the edges: then the filter is its own transpose, as the method needs it."""
    out = np.empty_like(a)
    for k in range(len(a)):
        wait()
        ndimage.gaussian_filter(a[k], sigma[1:], output=out[k], mode="reflect")
    if sigma[0] > 0:
        for y in range(0, a.shape[1], 32):
            wait()
            out[:, y:y + 32] = ndimage.gaussian_filter1d(out[:, y:y + 32], sigma[0], axis=0, mode="reflect")
    return out


def sharpen(images: np.ndarray, size_um, fwhm_um, rounds: int = 0, step=lambda done, of: None, at_most: int = MOST) -> tuple[np.ndarray, int]:
    """images [depth, line, pixel]; size_um of a voxel and fwhm_um of the PSF, both z, y, x. rounds 0: as many as the noise allows, and no more than at_most.
    Gives the images, with the same sum and background, and the number of rounds. step() is called often, and may wait."""
    use = axes(size_um, fwhm_um)
    if not any(use):
        raise ValueError("The voxels are too large for the PSF: there is nothing to sharpen.")
    if images.size > MAX_VOXELS:
        raise ValueError("The stack is too large to be sharpened. Choose a region.")
    sigma = [w / FWHM / d if u else 0.0 for w, d, u in zip(fwhm_um, size_um, use)]
    most, done = rounds or at_most, 0

    def wait():
        step(done, most)
    low = float(np.percentile(images[:, ::3, ::3], 0.1))  # the method needs light, not the offset of the detector
    seen = np.maximum(images - low, 0).astype(np.float32)
    noise = noise_of(images)
    small = max(1e-6, 1e-4 * float(seen.mean()))
    light = _blurred(seen, sigma, wait) + small  # a calm start: the noise is not taken over
    while done < most:
        again = _blurred(light, sigma, wait)
        if not rounds and float(np.mean([np.square(a - b).mean() for a, b in zip(seen, again)])) <= noise:
            break
        np.divide(seen, again + small, out=again)
        light *= _blurred(again, sigma, wait)
        done += 1
    return (light + low, done) if done else (images, 0)  # 0: the PSF is lost in the noise
