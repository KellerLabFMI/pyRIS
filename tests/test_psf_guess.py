"""psf_guess.py: the PSF from the z series itself. The tissue is made up of thin processes and cell bodies, blurred by a known PSF, with the noise of light."""

import os
from types import SimpleNamespace

import numpy as np
import pytest
from scipy import ndimage, signal

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyris.engine.twophoton import psf_guess, reconstruct, sharpen, zlayout

PSF = 3.7, 0.95  # µm, z and sideways, as in the lab's z series of November 2026
FINE = np.array((0.5, 0.2, 0.2))


def beam(long, wide):
    """What two photons excite in a focused beam, on the fine grid: the square of its light. It gets wider out of focus."""
    z, y, x = np.meshgrid(*(np.arange(-round(r / d), round(r / d) + 1) * d for r, d in zip((3 * long, 4 * wide + 3, 4 * wide + 3), FINE)), indexing="ij", sparse=True)
    waist2 = wide ** 2 / np.log(2) * (1 + (z / (long / 1.287)) ** 2)
    light = np.exp(-4 * (y ** 2 + x ** 2) / waist2) / waist2 ** 2
    return (light / light.sum()).astype(np.float32)


def tissue(step_um, processes=50, cells=2, thick=(0.3, 1.2), psf=PSF, photons=80, seed=1, extent=(36, 80, 80)):
    """[depth, line, pixel] and the size of a voxel. photons: of a bright process in 2 µm of depth, so finer steps are not given more light."""
    rng = np.random.default_rng(seed)
    shape = tuple((np.array(extent) / FINE).astype(int))
    light = np.zeros(shape, np.float32)
    for _ in range(processes):
        n, start, turn = 700, rng.uniform((0, 0, 0), extent), rng.uniform(0, 2 * np.pi) + np.cumsum(rng.normal(0, 0.012, 700))
        middle = start + np.stack([rng.normal(0, 0.25) * np.arange(n) * 0.1, np.cumsum(np.sin(turn)) * 0.1, np.cumsum(np.cos(turn)) * 0.1], 1)
        ball = rng.normal(size=(n, 8, 3))
        ball *= rng.random((n, 8, 1)) ** (1 / 3) * rng.uniform(*thick) / 2 / np.linalg.norm(ball, axis=2, keepdims=True)
        at = ((middle[:, None] + ball) / FINE).round().astype(int).reshape(-1, 3)
        np.add.at(light, tuple(at[((at >= 0) & (at < shape)).all(1)].T), rng.uniform(0.3, 1))
    light = np.maximum(signal.fftconvolve(light, beam(*psf), mode="same"), 0)
    light /= max(float(np.percentile(light.max(0), 97)), 1e-6)
    z, y, x = np.meshgrid(*(np.arange(n) * d for n, d in zip(shape, FINE)), indexing="ij", sparse=True)
    for a, b, c in rng.uniform((0, 0, 0), extent, (cells, 3)):
        light += 1.2 / (1 + np.exp((np.sqrt((z - a) ** 2 + (y - b) ** 2 + (x - c) ** 2) - 6) / 0.7))
    size = step_um, 0.54, 0.27  # pixels as Iris records them
    at = np.meshgrid(*((np.arange(int(e / s)) + 0.5) * s / d for e, s, d in zip(extent, size, FINE)), indexing="ij")
    many = photons * step_um / 2
    return rng.poisson(many * (0.2 + ndimage.map_coordinates(light, at, order=1, mode="nearest"))).astype(np.float32) * 50 / step_um, size


@pytest.mark.parametrize("step_um", (2.0, 1.0, 0.5))
def test_the_psf_is_found_in_thin_processes(step_um):
    images, size = tissue(step_um)
    before = images.copy()
    got = psf_guess.guess(images, size)
    assert got and got.fits >= psf_guess.LEAST and got.fwhm_um[1] == got.fwhm_um[2]
    assert got.fwhm_um[0] == pytest.approx(PSF[0], rel=0.1) and 0.95 * PSF[1] < got.fwhm_um[1] < 1.2 * PSF[1], got  # too small is the harmful side
    assert np.array_equal(images, before)


def test_another_microscope_gives_another_psf():
    images, size = tissue(1.0, psf=(2.4, 0.6))
    got = psf_guess.guess(images, size)
    assert got.fwhm_um[0] == pytest.approx(2.4, rel=0.12) and 0.57 < got.fwhm_um[1] < 0.8, got


def test_a_long_psf_in_dense_tissue():
    """As in real z series: the processes lie over each other, and many are thicker than the PSF."""
    images, size = tissue(2.0, processes=250, cells=5, thick=(0.3, 2.0), psf=(6.5, 1.0), extent=(50, 80, 80))
    got = psf_guess.guess(images, size)
    assert got.fwhm_um[0] == pytest.approx(6.5, rel=0.15) and 0.9 < got.fwhm_um[1] < 1.3, got


def test_images_with_smaller_pixels_than_recorded():
    """Between the recorded pixels there is no noise of its own: it seems to be less than it is."""
    images, size = tissue(2.0, processes=120)
    fine = np.stack([ndimage.zoom(a, (4, 2), order=1) for a in images])
    got = psf_guess.guess(fine, (2.0, 0.135, 0.135))
    assert got.fwhm_um[0] == pytest.approx(PSF[0], rel=0.12) and 0.9 < got.fwhm_um[1] < 1.35, got


@pytest.mark.parametrize("processes, cells", ((0, 12), (0, 0)))
def test_cell_bodies_and_noise_give_none(processes, cells):
    got = psf_guess.guess(*tissue(2.0, processes, cells))
    assert not got and "too few thin" in got.why and got.fwhm_um == (0, 0, 0)


def test_too_few_depths_and_empty_images_give_none():
    assert "too few depths" in psf_guess.guess(np.zeros((3, 50, 50), np.float32), (2.0, 0.5, 0.5)).why
    assert not psf_guess.guess(np.zeros((9, 50, 50), np.float32), (2.0, 0.5, 0.5))
    assert not psf_guess.guess(np.ones((9, 4, 4), np.float32), (2.0, 0.5, 0.5))


def viewed(folder, images, size):
    np.savez(folder / "images.npz", images=images, size_um=size)
    plan = reconstruct.Plan("a.bin", "", zlayout.Layout(1, tuple(np.arange(len(images)) * size[0]), um_per_px=(size[2], size[1])), guess_psf=True, scene=False)
    parts = []
    reconstruct._view(plan, folder, lambda done, of: parts.append(done / of))
    assert parts == sorted(parts) and parts[-1] <= 1
    with np.load(folder / "sharp.npz") as f:
        return f["images"], int(f["rounds"]), tuple(f["psf_um"]), str(f["why"])


def test_the_depths_are_deconvolved_with_it(tmp_path):
    images, size = tissue(1.0)
    sharp, rounds, psf_um, why = viewed(tmp_path, images, size)
    assert rounds > 0 and not why and psf_um[0] == pytest.approx(PSF[0], rel=0.1)
    clean = tissue(1.0, psf=(0.8, 0.3), photons=1e4)[0]  # the same tissue under a far better microscope
    known, _ = sharpen.sharpen(images, size, (PSF[0], PSF[1], PSF[1]))
    guessed, right, plain = (np.corrcoef(a[2:-2].ravel(), clean[2:-2].ravel())[0, 1] for a in (sharp, known, images))
    assert guessed > plain + 0.02 and guessed > right - 0.01, (guessed, right, plain)  # as good as with the PSF that was put in


def test_without_one_the_images_stay_as_they_are(tmp_path):
    images, size = tissue(2.0, 0, 3)
    same, rounds, psf_um, why = viewed(tmp_path, images, size)
    assert np.array_equal(same, images) and rounds == 0 and psf_um == (0, 0, 0) and "too few thin" in why


def test_what_the_data_viewer_says_of_each_channel():
    from pyris.gui.deconvolve import Deconvolve
    said = []
    movies = [SimpleNamespace(suffix="ch525"), SimpleNamespace(suffix="ch610")]
    job = SimpleNamespace(task=SimpleNamespace(rec=SimpleNamespace(movies=movies)), psf_um={0: (3.0, 1.0, 1.0), 1: (0.0, 0.0, 0.0)}, rounds={0: 7, 1: 0}, why={0: "", 1: "it is dark"})
    Deconvolve._tell_inferred(SimpleNamespace(job=job, _size=lambda: (2.0, 0.5, 0.25), _say=lambda *a: said.append(a)))
    (kind, text), = said
    assert kind == "warning" and text.startswith("Deconvolved with a PSF inferred from this z series (ch525: 1.00 µm sideways, 3.0 µm in z)")
    assert "ch610: No PSF could be inferred, because it is dark" in text and "ch525: Not in z: 2 µm" in text and text.endswith("Measuring the PSF with beads is recommended.")


def test_an_inferred_psf_is_used_for_fewer_rounds():
    images, size = tissue(2.0)
    assert sharpen.sharpen(images, size, (PSF[0], PSF[1], PSF[1]), at_most=2)[1] == 2 and 2 < sharpen.MOST_GUESSED < sharpen.MOST


def test_what_is_out_of_focus_leaves_no_double_lines():
    """A thin line 6 µm above a depth looks wide and dim there. With a PSF that is as wide at every depth its middle was taken off, and two lines stayed."""
    z, x = np.meshgrid((np.arange(41) - 20) * 2.0, (np.arange(221) - 110) * 0.27, indexing="ij")
    wider = 1 + (z / (6.5 / 1.287)) ** 2  # of a line along y: the light of all its points
    images = np.repeat((1000 * np.exp(-4 * np.log(2) * x ** 2 / 0.8 ** 2 / wider) / wider ** 1.5)[:, None], 40, 1).astype(np.float32) + 100
    sharp, _ = sharpen.sharpen(images, (2.0, 0.54, 0.27), (6.5, 0.8, 0.8), 20)
    away = sharp[23, 20] - 100
    assert away[110] >= 0.95 * away[90:131].max() and sharp[20, 20, 110] > 1.5 * images[20, 20, 110] and away.sum() < 0.7 * (images[23, 20] - 100).sum()
