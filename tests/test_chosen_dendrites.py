"""Chosen dendrites of a z series: the way of each from clicks along it, what is around it, and the job that shows it alone. The images are made up."""

import numpy as np
import pytest
from scipy import ndimage

from pyris.engine.twophoton import dendrite, reconstruct, render, zstack

SIZE = (2.0, 0.5, 0.25)
SHAPE = (20, 100, 200)  # 40 x 50 x 50 µm


def drawn(*ways, light=400.0):
    """Lines of z, y, x in µm, blurred as the microscope does it, on a background that is brighter to the right."""
    a = np.zeros(SHAPE, np.float32)
    for way in ways:
        way = np.array(way, float)
        for p, q in zip(way, way[1:]):
            for t in np.linspace(0, 1, 800):
                a[tuple(np.minimum(((p + t * (q - p)) / SIZE).astype(int), np.array(SHAPE) - 1))] = 1
    a = ndimage.gaussian_filter(a, (1.2, 1.0, 2.0))
    rng = np.random.default_rng(3)
    return a / a.max() * light + 50 + np.linspace(0, 60, SHAPE[2]) + rng.normal(0, 8, SHAPE).astype(np.float32)


OWN = [(10, 25, 3), (14, 20, 25), (18, 28, 47)]
OTHER = [(32, 5, 20), (32, 45, 30)]  # crosses far below


@pytest.fixture(scope="module")
def images():
    return drawn(OWN, OTHER)


def test_the_way_follows_the_dendrite_and_not_the_one_that_crosses_below(images):
    finder = dendrite.Finder(images, SIZE)
    way = finder.way([finder.place(25, 4), finder.place(27.5, 46)])
    beside = np.abs(way[:, 1] - np.interp(way[:, 2], *np.array(OWN).T[[2, 1]]))
    deep = np.abs(way[:, 0] - np.interp(way[:, 2], *np.array(OWN).T[[2, 0]]))
    assert beside.max() < 1.2 and deep.max() < 4  # a step in z is 2 µm
    assert 40 < dendrite.length_um(way) < 50
    assert finder.way([finder.place(25, 4)]).shape == (1, 3) and finder.way([]).shape == (0, 3)
    with pytest.raises(ValueError):
        finder.place(25, 90)


def test_what_is_around_a_way():
    way = np.array([(20.0, 25, 10), (20, 25, 30)])
    box = dendrite.box_around([way], 3, SHAPE, SIZE)
    whole = dendrite.near([way], 3, SHAPE, SIZE)
    assert whole.sum() == pytest.approx(whole[box].sum()) and whole.max() == 1
    corner = [b.start * d for b, d in zip(box, SIZE)]
    assert np.allclose(dendrite.near([way - corner], 3, whole[box].shape, SIZE), whole[box])

    def at(z, y, x):
        return whole[int(z / 2), int(y * 2), int(x * 4)]
    assert at(20, 27, 20) == 1 and at(20, 29, 20) == 0 and at(20, 25, 35) == 0
    two = dendrite.near([way, way + (0, 15, 0)], 3, SHAPE, SIZE)
    assert np.array_equal(two[:, :60], whole[:, :60]) and two.sum() > 1.9 * whole.sum()
    assert at(25, 25, 20) == 1 and at(30, 25, 20) == 0  # a spine is smeared out in z: more room there


@pytest.mark.parametrize("psf_um, flat", (((0.0, 0.0, 0.0), False), ((5.0, 1.0, 1.0), True)))
def test_only_this_dendrite_is_shown(tmp_path, images, psf_um, flat):
    source, own = tmp_path / "all", tmp_path / "one"
    source.mkdir(), own.mkdir()
    z = np.arange(len(images)) * SIZE[0]
    np.savez(source / "images.npz", images=images, z_um=z, size_um=SIZE, left_out=0, shifts=np.zeros((len(z), 2)), corner_um=(0.0, 0.0, 0.0),
             edges=(-1000, 1000, -1000, 1000))
    plan = reconstruct.Plan("a.bin", "", zstack.Layout(10, tuple(z)), ways=(tuple(OWN),), around_um=3.0, source=str(source), psf_um=psf_um, flat=flat)
    reconstruct._cut_out(plan, own)
    said = reconstruct._view(plan, own, lambda done, of: None)
    assert said["why"] == "" and (said["rounds"] > 0) == bool(psf_um[0]) == (own / "sharp.npz").exists()
    scene = reconstruct.load_scene(own, False)
    with np.load(own / "images.npz") as f:
        corner = f["corner_um"]
        assert np.array_equal(f["z_um"], z[int(corner[0] / 2):][:len(f["z_um"])]) and f["images"].size < images.size

    def light(z_um, y_um, x_um):
        near = np.linalg.norm(scene.points - render.place_of(scene, *(np.array((z_um, y_um, x_um)) - corner)), axis=1) < 3
        return float(scene.values[near].max()) if near.any() else 0.0
    assert min(light(*place) for place in ((12, 22.5, 14), (14, 20.5, 25), (16, 24, 36))) > 120
    assert light(32, 25, 25) == 0  # the other one
    if flat:
        assert np.median(scene.values) < 40


def test_the_background_is_changed_without_sharpening_again(tmp_path, images):
    z = np.arange(len(images)) * SIZE[0]
    np.savez(tmp_path / "images.npz", images=images, z_um=z, size_um=SIZE, left_out=0, shifts=np.zeros((len(z), 2)), corner_um=(0.0, 0.0, 0.0),
             edges=(-1000, 1000, -1000, 1000))
    plan = reconstruct.Plan("a.bin", "", zstack.Layout(10, tuple(z)), guess_psf=True, flat=True)
    steps = []
    first = reconstruct._view(plan, tmp_path, lambda done, of: steps.append(done))
    flat, had = reconstruct.load_scene(tmp_path, False), len(steps)
    assert had and (first["why"] or first["psf_um"][0] > 2 * first["psf_um"][2])
    second = reconstruct._view(reconstruct.replace(plan, flat=False), tmp_path, lambda done, of: steps.append(done))
    assert second == first and len(steps) == had
    left, right = (np.median(s.values[s.points[:, 0] > 0]) for s in (flat, reconstruct.load_scene(tmp_path, False)))
    assert left < right


def test_a_click_takes_the_whole_dendrite_and_no_other(images):
    finder = dendrite.Finder(images, SIZE)
    points = finder.whole(21.5, 30)  # not where the other one crosses below
    way = finder.way(points)
    assert np.abs(way[:, 1] - np.interp(way[:, 2], *np.array(OWN).T[[2, 1]])).max() < 1.3
    assert way[:, 2].min() < 6 and way[:, 2].max() > 44 and len(points) >= 4
    assert np.allclose(points, [finder.place(*p) for p in points])  # they keep their depth
    other = finder.way(finder.whole(10, 21))
    assert np.abs(other[:, 2] - np.interp(other[:, 1], *np.array(OTHER).T[[1, 2]])).max() < 1.3 and np.ptp(other[:, 1]) > 33 and abs(np.median(other[:, 0]) - 32) < 3
    assert len(finder.whole(45, 5)) == 1  # nothing there


def test_a_line_drawn_beside_a_dendrite_goes_over_to_it(images):
    finder = dendrite.Finder(images, SIZE)
    way = finder.way(finder.along([(24, 8), (22.5, 15), (19, 24.5), (22, 32)]))
    beside = np.abs(way[:, 1] - np.interp(way[:, 2], *np.array(OWN).T[[2, 1]]))
    assert beside[4:-4].max() < 1.2 and way[0, 2] < 10 and way[-1, 2] > 30
