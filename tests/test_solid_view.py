"""Dendrites and spines as solid shapes above a grey picture (engine/twophoton/solid.py). The labels are made up."""

import threading
import time

import numpy as np
import pytest

from pyris.engine.twophoton import render, solid
from pyris.gui.twophoton import stack_window

SIZE = (2.0, 0.25, 0.25)
SHAPE = (20, 160, 240)  # 40 x 40 x 60 µm
ABOVE, FRONT = render.turned(0, 0), render.turned(0, -90)
COLORS = {"dendrites": (0, 200, 0), "spines": (200, 0, 200)}


@pytest.fixture(scope="module")
def model():
    """A dendrite along x that is 2 µm wide and, as a microscope shows it, 10 µm long in z; a spine beside it, and a dendrite below."""
    dendrites, spines = np.zeros(SHAPE, np.int32), np.zeros(SHAPE, np.int32)
    dendrites[4:9, 76:84, 20:220] = 1  # its middle is 13 µm deep
    dendrites[15:18, 20:28, 20:220] = 2
    spines[5:8, 86:90, 118:122] = 7
    images = np.zeros(SHAPE, np.float32)
    images[6, 76:84, 20:220] = 100
    return solid.make(dendrites, spines, SIZE, solid.flat_picture(images, SIZE))


def shown(model, turn, colors=COLORS, px_um=0.25, middle=(0, 0), **other):
    return solid.draw(model, turn, colors, (320, 240), px_um, middle, **other)


def test_everything_is_as_thick_in_z_as_it_is_wide_and_lies_at_its_depth(model):
    along = model.balls[model.numbers == 1]
    inner = along[np.abs(along[:, 0]) < 20]
    assert np.allclose(inner[:, 2], 13 - 20, atol=0.1) and np.allclose(inner[:, 1], 0, atol=0.4) and np.median(inner[:, 3]) == pytest.approx(1, abs=0.2)
    assert set(np.unique(model.numbers)) == {-7, 1, 2}
    _, number = shown(model, FRONT, flat=False)
    lines = np.flatnonzero((number == 1).any(1))
    assert np.ptp(lines) * 0.25 == pytest.approx(2, abs=0.6)  # 10 µm in the images
    assert abs((lines.mean() - 120) * 0.25 + 7) < 0.5  # above the middle of the stack


def test_what_is_nearer_hides_the_rest_and_each_pixel_says_what_it_shows(model):
    picture, number = shown(model, ABOVE)
    assert picture.shape == (240, 320, 3) and picture.dtype == np.uint8
    at = np.argwhere(number == -7).mean(0)
    assert np.allclose((at - (120, 160)) * 0.25, ((88 - 80) / 4, 0), atol=0.4)
    assert picture[number == 1][:, 1].mean() > 2 * picture[number == 1][:, 0].mean()
    y, x = np.argwhere(number == -7)[len(np.argwhere(number == -7)) // 2]
    assert picture[y, x, 0] > picture[y, x, 1]
    _, only = shown(model, ABOVE, {"dendrites": COLORS["dendrites"]})
    assert not (only < 0).any() and (only == 1).any()
    chosen, _ = shown(model, ABOVE, chosen=7, chosen_color=(255, 255, 255))
    assert chosen[y, x].min() > picture[y, x].min() + 50


def test_the_flat_picture_lies_below_and_is_not_seen_from_there(model):
    picture, number = shown(model, ABOVE, {})
    assert not number.any() and picture[120, 160].min() > 150 and np.ptp(picture[120, 160]) == 0  # the brightest value of all depths, grey
    red = np.stack([np.arange(256) // 2, *np.zeros((2, 256), int)], 1)
    assert picture[120, 160, 0] > shown(model, ABOVE, {}, table=red)[0][120, 160, 0] > shown(model, ABOVE, {}, table=red)[0][120, 160, 1]
    assert not shown(model, ABOVE, {}, flat=False)[0].any()
    assert not shown(model, render.turned(0, 180), {})[0].any()
    assert (shown(model, ABOVE)[1] == 1).any()  # it hides nothing


def test_any_part_is_drawn_as_finely_as_it_is_seen(model):
    _, whole = shown(model, ABOVE)
    _, near = shown(model, ABOVE, px_um=0.05, middle=(0, 2))
    spine = np.argwhere(near == -7)
    assert np.allclose(spine.mean(0), (120, 160), atol=8) and len(spine) == pytest.approx(25 * (whole == -7).sum(), rel=0.35)


def test_the_headset_gets_the_shapes_in_the_box_of_the_images(model):
    for z_drawn in (1.0, 0.108):
        extent = model.extent_um * (z_drawn, 1, 1)
        like = render.Scene(0.1, extent, np.zeros((0, 3), np.float32), np.zeros(0, np.uint8), z_drawn=z_drawn)
        for part, own in zip(solid.scenes(model, like), (model.numbers > 0, model.numbers < 0), strict=True):
            assert part.cube_um == like.cube_um and np.array_equal(part.extent_um, extent) and (np.diff(part.values.astype(int)) >= 0).all()
            at, balls = part.points[part.values > 128] * 0.1, model.balls[own]
            reach = (np.abs(balls[:, :3] * (1, 1, z_drawn)) + balls[:, 3:]).max(0)
            assert np.abs(at).max(0) == pytest.approx(np.minimum(reach, extent[::-1] / 2), abs=0.25)  # what is thicker than the box ends at its side


def test_nothing_found_is_only_the_flat_picture():
    empty = np.zeros(SHAPE, np.int32)
    s = solid.make(empty, empty, SIZE, np.full((4, 4), 200, np.uint8))
    picture, number = solid.draw(s, ABOVE, COLORS, (50, 40), 1.0)
    assert not number.any() and picture[20, 25, 0] > 100


def test_from_near_a_spine_stays_a_spine_without_gaps(model, monkeypatch):
    """With fewer balls than there are the right number has to be known of each."""
    _, whole = shown(model, ABOVE, px_um=0.04, middle=(0, 2))
    monkeypatch.setattr(solid, "MOST", 150_000)
    _, fewer = shown(model, ABOVE, px_um=0.04, middle=(0, 2))
    assert (fewer == -7).sum() == pytest.approx((whole == -7).sum(), rel=0.2) and set(np.unique(fewer)) == set(np.unique(whole))
    columns = (fewer[180:] == 1).sum(0) if (fewer[180:] == 1).any() else (fewer == 1).sum(0)
    assert (columns > 0).all()  # the dendrite goes on through the whole picture


def test_a_picture_that_is_not_needed_any_more_is_left(model):
    asked = iter([False, False, True] + [True] * 9)
    assert shown(model, ABOVE, stop=lambda: next(asked)) is None
    drawn = threading.Event()

    def draws(scene, turn, stop=None):
        while stop is not None and not stop():
            drawn.set(), time.sleep(0.001)
        return None if stop is not None else "picture"
    painter = stack_window._Painter(loads=lambda: "scene", draws=draws)
    painter.load(), painter.draw(1, stop=painter.not_needed)
    assert drawn.wait(5) and painter.since is not None and painter.take() is None
    painter.draw(2)
    end = time.monotonic() + 5
    while (got := painter.take()) is None and time.monotonic() < end:
        time.sleep(0.001)
    painter.close()
    assert got[:2] == ("picture", 2)


def test_nothing_is_looked_for_at_the_edge_of_what_was_recorded(tmp_path):
    from pyris.engine.twophoton import reconstruct
    shifts = np.array([(0, 0), (4, -10)])  # lines, pixels
    np.savez(tmp_path / "images.npz", shifts=shifts, edges=(-0, 100, -0, 200), size_um=(2.0, 0.5, 0.25))
    inside = reconstruct._recorded(tmp_path, (2, 50, 200), (2.0, 1.0, 0.25))
    for k, (rows, columns) in enumerate((((2, 48), (8, 192)), ((4, 50), (0, 182)))):
        want = np.zeros((50, 200), bool)
        want[slice(*rows), slice(*columns)] = True
        assert (inside[k] == want).all()
    np.savez(tmp_path / "images.npz", shifts=shifts * 0, edges=(-30, 170, -40, 260), size_um=(2.0, 0.5, 0.25))  # a region in the middle
    assert reconstruct._recorded(tmp_path, (2, 50, 200), (2.0, 1.0, 0.25)).all()
