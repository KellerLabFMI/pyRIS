"""psf_guess.py: the PSF from the z series itself. The tissue is made up of thin processes and cell bodies, blurred by a known PSF, with the noise of light."""

import os
from types import SimpleNamespace

import numpy as np
import pytest
from scipy import ndimage

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyris.engine.twophoton import psf_guess, reconstruct, sharpen, zlayout

PSF = 3.7, 0.95  # µm, z and sideways, as in the lab's z series of November 2026
FINE = np.array((0.5, 0.2, 0.2))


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
    light = ndimage.gaussian_filter(light, np.array((psf[0], psf[1], psf[1])) / sharpen.FWHM / FINE)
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


def confocal(depths, step_um=0.3, psf=(0.8, 0.28), seed=2):
    """Thin lines that go on above and below what was recorded, with pixels of 0.1 µm."""
    rng, size = np.random.default_rng(seed), np.array((step_um, 0.1, 0.1))
    beyond = int(1.5 / step_um)
    light = np.zeros((depths + 2 * beyond, 300, 300), np.float32)
    along = np.arange(-60, 60, 0.05)[:, None]
    for _ in range(45):
        turn = rng.uniform(0, np.pi)
        at = ((rng.random(3) * light.shape * size + along * (rng.normal(0, 0.05), np.sin(turn), np.cos(turn))) / size).round().astype(int)
        light[tuple(at[((at >= 0) & (at < light.shape)).all(1)].T)] += rng.uniform(0.5, 1.5)
    light = ndimage.gaussian_filter(light, np.array((psf[0], psf[1], psf[1])) / sharpen.FWHM / size)
    return rng.poisson(light / np.percentile(light, 99.7) * 400 + 60).astype(np.float32)[beyond:beyond + depths], tuple(size)


def test_a_shallow_stack_of_a_confocal_microscope():
    """4 µm deep: enough for a PSF of 0.8 µm, but not for one as long as the stack."""
    images, size = confocal(14)
    got = psf_guess.guess(images, size)
    assert got.fwhm_um[0] == pytest.approx(0.8, rel=0.15) and got.fwhm_um[1] == pytest.approx(0.28, rel=0.15), got
    images, size = confocal(9, psf=(2.4, 0.5))
    got = psf_guess.guess(images, size)
    assert not got and ("not deep enough" in got.why or "too few thin" in got.why), got


def test_a_large_stack_is_looked_at_in_parts(monkeypatch):
    images, size = tissue(1.0)
    whole, done = psf_guess.guess(images, size), []
    monkeypatch.setattr(psf_guess, "PART", images.size / 2.5)
    got = psf_guess.guess(images, size, lambda k, of: done.append(k / of))
    assert np.allclose(got.fwhm_um, whole.fwhm_um, rtol=0.1) and done == sorted(done) and done[-1] <= 1, (got, whole)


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
