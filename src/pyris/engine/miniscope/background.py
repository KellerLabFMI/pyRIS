"""The background of one-photon images: light from out of focus, uneven, and much brighter than the neurons. For the screen and for traces; files are not changed.

What is much wider than a neuron is taken for background: a blur with twice the width of a neuron, which is subtracted. It does not separate neurons that lie on
each other: that takes a method such as CNMF-E, after the recording."""

from __future__ import annotations

import numpy as np
from scipy import ndimage

BIN = 4


def background(frame: np.ndarray, neuron_px: float) -> np.ndarray:
    """float32, of the same shape. Computed on groups of 4 x 4 pixels, which such a wide blur does not notice."""
    n = BIN if min(frame.shape) >= 16 * BIN and neuron_px >= 6 else 1
    h, w = frame.shape
    H, W = -(-h // n) * n, -(-w // n) * n
    a = np.pad(frame, ((0, H - h), (0, W - w)), mode="edge") if (H, W) != (h, w) else frame
    small = a.reshape(H // n, n, W // n, n).mean(axis=(1, 3), dtype=np.float32) if n > 1 else a.astype(np.float32)
    small = ndimage.gaussian_filter(small, 2 * neuron_px / n, mode="nearest", truncate=3)
    if n == 1:
        return small[:h, :w]
    return _larger(_larger(small, n, H).T, n, W).T[:h, :w]


def _larger(a: np.ndarray, n: int, size: int) -> np.ndarray:
    """Straight lines between the middles of the groups, along the first axis."""
    at = np.clip((np.arange(size, dtype=np.float32) + 0.5) / n - 0.5, 0, len(a) - 1)
    low = np.minimum(at.astype(int), len(a) - 2)
    part = (at - low)[:, None]
    return a[low] * (1 - part) + a[low + 1] * part


def without(frame: np.ndarray, neuron_px: float) -> np.ndarray:
    """What is brighter than the background, in counts, as uint16; 0 where it is darker."""
    return np.maximum(np.rint(frame - background(frame, neuron_px)), 0).astype(np.uint16)
