"""The views of a place from above, along the dendrite and across it: a made-up dendrite that runs obliquely, with a spine beside it and one above it."""

import numpy as np
import pytest
from pyris.engine.quests import files
from pyris.engine.twophoton import render, sideviews
from pyris.engine.twophoton.render import Z_DRAWN

SIZE = 2.0, 0.5, 0.25
ANGLE = np.deg2rad(35)
MIDDLE = np.array([24.0, 20.0, 20.0])  # µm: of the dendrite
SPINE, ABOVE = (24.0, 2.5, 3.0), (14.0, 0.0, -5.0)  # z in µm; to the side and along, from the middle


def place(z, side, along) -> np.ndarray:
    return np.array([z, MIDDLE[1] + np.sin(ANGLE) * along + np.cos(ANGLE) * side, MIDDLE[2] + np.cos(ANGLE) * along - np.sin(ANGLE) * side])


@pytest.fixture(scope="module")
def images() -> np.ndarray:
    z, y, x = np.meshgrid(*((np.arange(n) + 0.5) * d for n, d in zip((25, 80, 160), SIZE)), indexing="ij")
    side = np.cos(ANGLE) * (y - MIDDLE[1]) - np.sin(ANGLE) * (x - MIDDLE[2])
    light = 300 * np.exp(-0.5 * ((side / 0.5) ** 2 + ((z - MIDDLE[0]) / 3) ** 2))
    for at in (SPINE, ABOVE):
        away = np.array([z, y, x]) - place(*at)[:, None, None, None]
        light += 250 * np.exp(-0.5 * ((away[0] / 3) ** 2 + (away[1] ** 2 + away[2] ** 2) / 0.45 ** 2))
    return (light + 40 + x + np.random.default_rng(0).normal(0, 4, light.shape)).astype(np.float32)  # what lies between is brighter to the right


def test_the_dendrite_does_not_take_away_its_own_light(images):
    low = sideviews.background(images, SIZE[1:])
    x = (np.arange(160) + 0.5) * SIZE[2]
    assert low.shape == images.shape and np.abs(low[12][:, 20:-20] - (40 + x[20:-20])).max() < 12  # also below the dendrite, which has 300


def test_the_views_run_along_the_dendrite_and_show_the_same_place(images):
    sides = sideviews.Sides({"averaged": images}, SIZE)
    turn = sides.turn(place(*SPINE))
    assert np.rad2deg(turn.angle) == pytest.approx(35, abs=4) and np.abs(turn.line + 2.5).max() < 0.8  # the dendrite is 2.5 µm above the spine
    v = sides.three(turn, "averaged")
    assert v.above.shape == (81, 141) and v.along.shape == (round(50 * Z_DRAWN / sideviews.GRID), 141) and v.across.shape == v.above.shape[:1] + v.along.shape[:1]
    along, side = turn.there(*place(*SPINE)[1:])
    deep = sideviews.deep(SPINE[0])
    assert (along, side) == (70, 40)
    for picture, (i, j) in ((v.above, (side, along)), (v.along, (deep, along)), (v.across, (side, deep))):
        assert picture[round(i), round(j)] > 180
    # the spine above the dendrite: hidden from above, but not from the side
    along, side = turn.there(*place(*ABOVE)[1:])
    deep = sideviews.deep(ABOVE[0])
    assert v.along[round(deep), round(along)] > 2 * v.along[round(deep), round(along) + 15]
    assert turn.back(along, side) == pytest.approx(tuple(place(*ABOVE)[1:]))
    # a dendrite is as thick in z as it is wide, about
    wide, thick = (v.above[:, 110] > 150).sum(), (v.along[:, 110] > 150).sum()
    assert abs(wide - thick) <= 5
    assert np.nanmedian(sides.three(turn, "averaged", False).above) > 40 > np.abs(np.nanmedian(v.above))
    assert sides.turn(place(*SPINE)) is turn


def test_beyond_the_images_there_is_nothing(images):
    sides = sideviews.Sides({"averaged": images[:, :30], "deconvolved": images[:, :30]}, SIZE)
    v = sides.three(sides.turn((24, 1.0, 1.0)), "deconvolved")
    assert np.isnan(v.above[0, 0]) and np.isfinite(v.above[40, 70]) and v.across.shape[0] == 81


def test_a_question_has_them_and_older_ones_do_not(images, tmp_path):
    q = files.Question("spines", "rig-a", "S1", np.zeros((5, 128, 128), np.int16), um=(0.135, 0.135), name="S1__000", sides=np.stack([images.astype(np.int16)] * 2),
                       sides_um=SIZE, sides_from=(20.0, 11.0, 11.0), sides_made="PSF")
    q = files.read(files.write(tmp_path, q))
    assert q.sides_um == SIZE and q.sides_from == (20, 11, 11) and set(q.look_from_the_side().images) == {"averaged", "deconvolved"} and q.look_from_the_side() is q.views
    assert files.read(files.write(tmp_path, files.Question("spines", "rig-a", "S2", np.zeros((5, 128, 128), np.int16), name="S2__000"))).look_from_the_side() is None


@pytest.mark.parametrize("short", (True, False))
def test_what_is_around_a_place_in_3d(images, short):
    sides, at = sideviews.Sides({"averaged": images}, SIZE), place(*SPINE)
    scene, corner = sides.scene(at, "averaged", True, short, (0.0, 600.0))
    assert scene.z_drawn == (Z_DRAWN if short else 1.0) and scene.deep_um <= 26 and scene.extent_um[1:].max() < 19.1
    x, y, z = render.place_of(scene, *(at - corner))
    near = np.linalg.norm(scene.points - (x, y, z), axis=1) < 3
    assert scene.values[near].max() > 80  # the spine: 250 of 600
    far = np.hypot(scene.points[:, 0] - x, scene.points[:, 1] - y) * scene.cube_um > 9.3
    assert not far.any() or scene.values[far].max() <= 2
