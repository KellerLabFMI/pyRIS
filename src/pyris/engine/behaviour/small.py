"""The small images that the network sees. tools/deeplabcut/ makes the images for the training with the same function, on the computer
with DeepLabCut: only numpy is imported here."""

from __future__ import annotations

import numpy as np


def part_of(region, width: int, height: int, binning: int) -> tuple[int, int, int, int]:
    """(x, y, columns, rows) of the camera image that the network sees: whole groups of pixels, inside the image."""
    x, y, w, h = region or (0, 0, width, height)
    x, y = min(max(0, int(x)), width - binning), min(max(0, int(y)), height - binning)
    return x, y, max(1, min(int(w), width - x) // binning) * binning, max(1, min(int(h), height - y) // binning) * binning


def small(image: np.ndarray, region=None, binning: int = 1) -> np.ndarray:
    """The region of the image, with binning x binning pixels made one: their mean, as uint8."""
    x, y, w, h = part_of(region, image.shape[1], image.shape[0], binning)
    part = image[y:y + h, x:x + w]
    if binning == 1:
        return part
    rows = sum(part[k::binning].astype(np.uint16) for k in range(binning))  # 16 x 16 x 255 still fits
    total = sum(rows[:, k::binning] for k in range(binning))
    return ((total + binning * binning // 2) // (binning * binning)).astype(np.uint8)


def in_the_image(points: np.ndarray, region, width: int, height: int, binning: int) -> np.ndarray:
    """Points [n x (x, y, likelihood)] in the small image, as places in the camera image. The middle of the first pixel is 0 in both."""
    x, y, _, _ = part_of(region, width, height, binning)
    out = np.array(points, float)
    out[:, :2] = out[:, :2] * binning + (binning - 1) / 2 + (x, y)
    return out


def in_the_small_image(points: np.ndarray, region, width: int, height: int, binning: int) -> np.ndarray:
    """The other way round: places in the camera image, as places in the small one. What is outside of the region is outside of it there too."""
    x, y, _, _ = part_of(region, width, height, binning)
    out = np.array(points, float)
    out[:, :2] = (out[:, :2] - (x, y) - (binning - 1) / 2) / binning
    return out
