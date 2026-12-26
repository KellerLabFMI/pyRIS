"""The test of spine marks with the same place on two days (tools/deepd3/again.py)."""

import json
import sys
from pathlib import Path

import numpy as np
import pytest
from scipy import ndimage

sys.path.insert(0, str(Path(__file__).parent.parent / "tools" / "deepd3"))
import again
from test_twophoton_stack3d import tissue

from pyris.engine.twophoton import zstack

SIZE = np.array([2.0, 0.54, 0.27])


@pytest.fixture(scope="module")
def days():
    """Two recordings of one piece of tissue: the second is moved, turned by 2°, tilted and bent. Images, and the place in the tissue (µm) of each voxel."""
    cells = np.maximum(tissue(depths=20, shape=(300, 560), seed=11), tissue(depths=20, shape=(300, 560), seed=12))

    def day(tilt, by, wave, turn, seed):
        k, i, j = np.meshgrid(np.arange(14) + 3, np.arange(240) + 30, np.arange(460) + 50, indexing="ij")
        y, x = (i - 150) * SIZE[1], (j - 280) * SIZE[2]
        at = np.stack([k * SIZE[0] + tilt * y + by[0], i * SIZE[1] + by[1] + wave * np.sin(x / 13) + turn * x, j * SIZE[2] + by[2] + wave * np.cos(y / 14) - turn * y])
        light = ndimage.map_coordinates(cells, at / SIZE[:, None, None, None], order=1, mode="nearest")
        return (np.random.default_rng(seed).poisson((np.clip(light, 0, None) * 0.3 + 0.05) * 200) / 200).astype(np.float32), at, light
    return day(0, (0, 0, 0), 0, 0, 1), day(0.03, (2.5, 5.0, -4.0), 0.7, np.radians(2), 2)


def test_two_days_are_laid_onto_each_other(days):
    (a, at_a, true), (b, at_b, true_b) = days
    said = []
    way = again.onto(again.structures(a, SIZE), again.structures(b, SIZE), say=said.append)
    assert 1 < abs(float(said[0].split("µm, ")[1].split("°")[0])) < 3
    bright = np.argwhere(ndimage.gaussian_filter(a, (0, 1, 2))[2:12, 30:210, 60:400] > np.percentile(a, 97)) + (2, 30, 60)
    p = bright[np.random.default_rng(0).permutation(len(bright))[:200]]
    q = way(np.stack([p[:, 0], (p[:, 1] + 0.5) * SIZE[1] / again.FINE - 0.5, (p[:, 2] + 0.5) * SIZE[2] / again.FINE - 0.5], 1))
    voxel = np.stack([q[:, 0], (q[:, 1] + 0.5) * again.FINE / SIZE[1] - 0.5, (q[:, 2] + 0.5) * again.FINE / SIZE[2] - 0.5])
    off = np.stack([ndimage.map_coordinates(c, voxel, order=1, mode="nearest") for c in at_b]) - at_a[:, p[:, 0], p[:, 1], p[:, 2]]
    assert (np.hypot(off[1], off[2]) < 0.5).mean() > 0.9
    assert (np.abs(off[0]) < 1).mean() > 0.9
    # in little light, both days added are nearer to what is there than one alone, although the second is brighter and lies elsewhere
    one, other = (zstack.Stack((np.random.default_rng(3).poisson(v * 5) * much + 0.2).astype(np.float32), np.arange(14) * 2.0, tuple(SIZE)) for v, much in ((true, 1), (true_b, 1.5)))
    both = again.added({"a": one, "b": other}, {("a", "b"): way}, "a").images
    inner = slice(3, 11), slice(20, 220), slice(40, 420)
    alone, together = (np.corrcoef(v[inner].ravel(), true[inner].ravel())[0, 1] for v in (one.images, both))
    assert 1 - together < 0.7 * (1 - alone), (alone, together)


def test_the_share_of_real_marks_comes_out():
    """70 % of the marks are something that both days have, each found on 90 % of the days; the others are noise."""
    rng, rows = np.random.default_rng(3), []
    for _ in range(4):
        real = rng.uniform((0, 10, 10), (30, 390, 370), (600, 3))
        one, other = (np.concatenate([real[rng.random(600) < 0.9], rng.uniform((0, 10, 10), (30, 390, 370), (231, 3))]) for _ in range(2))
        one, other = (np.column_stack([v + rng.normal(0, 0.3, v.shape) * (0.5, 1, 1), np.full(len(v), 0.8)]) for v in (one, other))
        rows.append(again.back(one, one[:, :3], other, (30, 400, 380), rng))
    number, _, chance, share, low, high = again.said(rows, 0.5, rng)
    assert 600 < number < 800 and chance < 5
    assert share == pytest.approx(63, abs=5) and low < 63 < high  # 0.7 of them are real, and 0.9 of these are found on the other day too
    assert again.said(rows, 0.9, rng) is None


def test_labels_come_from_the_other_days():
    """Four places: marked on all days; on two, and here only a dot; on two, and here nothing; only here. Spines come and go: of the last two nobody can tell."""
    y, x = np.mgrid[:400, :400]
    at = {"all": (100, 100), "dot": (100, 300), "gone": (300, 100), "here": (300, 300)}

    def spot(where, high):
        return high * np.exp(-0.5 * ((y - where[0]) ** 2 + (x - where[1]) ** 2) / 9)

    def day(images, marks):
        spine = np.zeros((5, 400, 400), np.uint8)
        for k, high in marks.items():
            spine[2] = np.maximum(spine[2], spot(at[k], 255 * high).astype(np.uint8))
        light = np.random.default_rng(len(images)).normal(0, 1, (5, 400, 400)).astype(np.float32)
        light[2] += sum(spot(at[k], 15.0) for k in images)
        return again.Day(np.array([(2, *((np.array(at[k]) + 0.5) * again.PX / again.FINE - 0.5), high) for k, high in marks.items()]), spine, light)
    days = {"me": day(["all", "dot", "here"], {"all": 0.4, "here": 0.9}), "b": day(["all", "dot"], {"all": 0.8, "dot": 0.7, "gone": 0.7}), "c": day(["all"], {"dot": 0.4, "gone": 0.6})}
    ways = {(one, other): (lambda places: np.asarray(places, float)) for one in days for other in days if one != other}
    rows = again.labels(days, ways, "me")
    got = {k: rows[np.hypot(*(rows[:, 1:3] - v).T) < 5] for k, v in at.items()}
    assert {k: v[:, 3].tolist() for k, v in got.items()} == {"all": [1], "dot": [1], "gone": [2], "here": [2]}
    assert np.hypot(*(got["dot"][0, 1:3] - at["dot"])) < 2 and got["dot"][0, 4] < 0.1 and got["all"][0, 5] == pytest.approx(0.8, abs=0.02)


def test_what_other_days_say_is_written_like_the_answers_of_a_person(tmp_path):
    """Only what is there on several days: that something is none, only a person can say."""
    rows = np.array([(1, 40, 50, 1, 0.8, 0.9), (2, 60, 70, 1, 0.0, 0.7), (3, 80, 90, 2, 0.4, 0.4)])
    images = np.random.default_rng(0).normal(500, 30, (5, 100, 120)).astype(np.float32)
    again.as_judged(tmp_path / "judged", {"one": (images, rows), "two": (1e5 * images, rows[:1])})
    places = json.loads((tmp_path / "judged" / "candidates.json").read_text(encoding="utf-8"))["places"]
    answers = json.loads((tmp_path / "judged" / "answers.json").read_text(encoding="utf-8"))
    assert [(p["recording"], p["voxel"], answers[p["id"]], p["test"]) for p in places] == [("one", [1, 40, 50], "yes", False), ("one", [2, 60, 70], "yes", False),
                                                                                          ("two", [1, 40, 50], "yes", False)]
    for name, wanted in (("one", images), ("two", 1e5 * images)):  # small files where that is exact enough
        assert np.load(tmp_path / "judged" / f"{name}.npy") == pytest.approx(wanted, rel=1e-3)


def test_a_corner_that_is_alike_by_chance_is_not_taken_for_the_same_place():
    """Two days in little light: only a comparison of many depths shows how they lie. And two pieces of tissue that are not the same are refused."""
    rng = np.random.default_rng(4)

    def day(places, by=(0, 0, 0), light=1.0):
        """Threads through 24 depths, with much noise."""
        v = np.zeros((24, 200, 200), np.float32)
        at = np.round(places + by).astype(int)
        good = ((at >= 0) & (at < v.shape)).all(1)
        v[tuple(at[good].T)] = 1
        v = ndimage.gaussian_filter(v, (0.7, 2, 2))
        v = light * v / v.std() + rng.normal(0, 1, v.shape) + ndimage.gaussian_filter(rng.normal(0, 1, v.shape), (0, 3, 3)) * 8
        return (v / v.std((1, 2), keepdims=True)).astype(np.float32)

    def tissue():
        return rng.uniform((-4, -30, -30), (28, 230, 230), (2500, 3))
    one, other = tissue(), tissue()
    moved = np.array([3, 6, -8])
    much, clear, angle, way = again.whole(day(one, light=0.6), day(one, moved, light=0.6))
    assert np.abs(way - moved).max() <= 2 and abs(angle) < 2 and clear > again.CLEAR, (much, clear, angle, way)
    assert again.whole(day(one, light=0.6), day(other, light=0.6))[1] < again.CLEAR
    with pytest.raises(SystemExit, match="same place"):
        again.onto(day(one, light=0.6), day(other, light=0.6), say=lambda text: None)
