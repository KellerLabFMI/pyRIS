"""What the images on screen are calculated with gives the same numbers as the plain way, which is slower."""

import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyris.gui.image_panel import ImagePanel, limits_of
from pyris.gui.opto_tab import projection

RNG = np.random.default_rng(3)
IMAGES = [RNG.integers(0, 65536, (200, 300)).astype(np.uint16), (RNG.gamma(2, 200, (190, 310)) - 300).astype(np.int16),
          np.full((20, 30), 7, np.uint16), RNG.normal(1, 0.1, (50, 60)).astype(np.float32)]


@pytest.mark.parametrize("image", IMAGES, ids=["uint16", "int16", "flat", "dff"])
def test_limits_are_the_percentiles(image):
    assert np.allclose(limits_of(image, (0.5, 50, 99.8, 100)), np.percentile(image, (0.5, 50, 99.8, 100)), rtol=1e-6)


@pytest.mark.parametrize("image", IMAGES, ids=["uint16", "int16", "flat", "dff"])
def test_histogram_counts_every_pixel_in_its_bin(image):
    from PySide6 import QtWidgets
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])  # noqa: F841
    p = ImagePanel("", image.shape[::-1])
    p.show_frame(image, (0, 0, *image.shape[::-1]), 1)
    first, width, n = p.hist._bins
    shown = p.img.image.astype(float)
    if image.dtype.kind == "f":
        shown = p.img.image  # in single precision, as the panel does it
    at = np.floor((shown - first) / width).ravel()
    want = np.bincount(at[(at >= 0) & (at < n)].astype(int), minlength=n)
    assert np.allclose(p.hist._new, want / want.max())
    p.deleteLater()


@pytest.mark.parametrize("dtype", [np.uint16, np.int16])
def test_projections(dtype):
    frames = [RNG.integers(-500 if dtype == np.int16 else 0, 32000, (70, 50)).astype(dtype) for _ in range(9)]
    highest, mean = projection(frames, "max"), projection(frames, "mean")
    assert np.array_equal(highest, np.max(frames, axis=0)) and np.array_equal(mean, np.rint(np.mean(frames, axis=0)))
    assert highest.dtype == mean.dtype == dtype and frames[0].max() <= highest.max()
