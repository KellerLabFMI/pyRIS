"""Cells of a two-photon time series: its images, the way from a network to cells, the process, the window in the data viewer, and training. The recordings are
made up, and the network of the tests (tests/data/cells_small.onnx) was trained with such drawings only: it says nothing about real images."""

import json
import os
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from scipy import ndimage

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyris.engine.playback import Player, Region, open_movie
from pyris.engine.twophoton import cellactivity, cellimages, celljob, cells
from pyris.engine.twophoton.binfile import BinWriter, write_ini
from pyris.engine.twophoton.settings import TWOPHOTON

NETWORK = Path(__file__).parent / "data" / "cells_small.onnx"
UM = (0.8, 0.5)  # y, x


def drawn(shape=(120, 200), um=UM, across=12.0, seed=2, most=14):
    """Numbers of round cells that do not touch each other."""
    rng = np.random.default_rng(seed)
    y, x = (np.arange(n) * d for n, d in zip(shape, um))
    labels, places = np.zeros(shape, np.int32), []
    for _ in range(2000):
        cy, cx = rng.uniform(across, y[-1] - across), rng.uniform(across, x[-1] - across)
        if len(places) < most and all(np.hypot(cy - a, cx - b) > 1.35 * across for a, b in places):
            places.append((cy, cx))
            labels[np.hypot(y[:, None] - cy, x[None] - cx) < across / 2 * rng.uniform(0.9, 1.1)] = len(places)
    return labels


def recording(folder, frames=1200, shake=6, seed=2, name="S1-T1", um=True, way=None):
    """(file, labels, which cells are dim at rest, way). Each frame is moved by whole pixels; a third of the cells is silent, a third dim until it is active."""
    labels = drawn(seed=seed)
    rng = np.random.default_rng(seed)
    n = labels.max()
    kind = np.arange(n + 1) % 3  # 0: bright and active, 1: silent, 2: dim
    rest = np.where(kind == 2, 3.3, 7.0)
    rest[0] = 3.0
    active = np.zeros((frames, n + 1))
    for k in range(1, n + 1):
        if kind[k] != 1:
            active[:, k] = np.convolve(rng.random(frames) < 0.01, np.exp(-np.arange(80) / 20))[:frames] * 9
    way = np.round(shake * np.stack([np.sin(np.arange(frames) / 90), np.cos(np.arange(frames) / 61)], 1) if way is None else way).astype(int)
    folder.mkdir(exist_ok=True)
    w = BinWriter(folder / f"{name}_ch525.bin", labels.shape)
    for t in range(frames):
        light = ndimage.gaussian_filter((rest + active[t])[labels], 0.6)
        w.write(np.roll(rng.poisson(light) * 20 + rng.normal(size=labels.shape) * 8, way[t], (0, 1)).astype(np.int16))
    w.close()
    write_ini(folder / f"{name}_ch525.ini", {"piezo.nbrlayers": 1, "pyris.framerate_per_layer_hz": 40.0, "pyris.scan.acquisition": "time",
                                             **({"pyris.scan.um_per_px": [UM[1], UM[0]]} if um else {})})
    return folder / f"{name}_ch525.bin", labels, kind == 2, way


def score(found, truth):
    """(cells found, cells that are none)"""
    both = np.zeros((found.max() + 1, truth.max() + 1))
    np.add.at(both, (found.ravel(), truth.ravel()), 1)
    share = both / (both.sum(1, keepdims=True) + both.sum(0, keepdims=True) - both)
    right = int((share[1:, 1:] > 0.5).sum())
    return right, found.max() - right


def seen_in(images, labels, way):
    """The true cells where they are in the images."""
    return np.roll(labels, tuple(np.round(np.median(images.shifts + way, 0)).astype(int)), (0, 1))[images.top:]


@pytest.fixture(scope="module")
def series(tmp_path_factory):
    return recording(tmp_path_factory.mktemp("series"))


# ---------------------------------------------------------------------- the images
def test_the_images_are_corrected_for_movement(series):
    path, labels, dim, way = series
    before = path.read_bytes()
    seen = []
    found = cellimages.read(open_movie(path), lambda done, of: seen.append(done / of))
    off = found.shifts + way
    off -= np.median(off, 0)
    assert np.percentile(np.abs(off), 95) <= 1.5, np.percentile(np.abs(off), 95)  # pieces of a second, and the animal moves within them
    assert 4 < found.moved < 10 and found.unclear == 0 and seen == sorted(seen) and max(seen) <= 1
    truth = seen_in(found, labels, way)
    inside = (slice(10, -10), slice(10, -10))
    activity, mean = found.activity[inside], found.mean[inside]
    assert activity[dim[truth[inside]]].mean() > 0.3 > 0.15 > activity[truth[inside] == 0].mean()
    assert mean[(truth[inside] > 0) & ~dim[truth[inside]]].mean() > 1.5 * mean[truth[inside] == 0].mean()
    assert (found.highest >= found.mean - 1e-3).mean() > 0.99
    assert path.read_bytes() == before


def test_the_way_back_of_the_y_galvo_is_no_image(tmp_path):
    for name, says in (("S1-T1", {}), ("S1-T2", {"pyris.flyback_lines": 14}), ("S1-T3", {"pyris.flyback_lines": 0})):
        with_band = np.full((120, 80), 100, np.int16)
        with_band[:says.get("pyris.flyback_lines", 3)] = 900
        w = BinWriter(tmp_path / f"{name}_ch525.bin", with_band.shape)
        for _ in range(30):
            w.write(with_band)
        w.close()
        write_ini(tmp_path / f"{name}_ch525.ini", says)
    old, new, none = (cellimages.read(open_movie(tmp_path / f"S1-T{k}_ch525.bin"), keep=True) for k in (1, 2, 3))
    assert (old.top, new.top, none.top) == (3, 0, 0) and old.mean.shape == (117, 80) == old.pieces.shape[1:] and new.mean.shape == (106, 80)
    assert old.mean.max() == old.highest.max() == new.mean.max() == 100 and none.mean.shape == (120, 80)


def test_a_short_or_empty_recording(tmp_path):
    path, *_ = recording(tmp_path / "short", frames=6)
    found = cellimages.read(open_movie(path))
    assert found.activity is None and found.frames == 6 and np.isfinite(found.mean).all()
    w = BinWriter(tmp_path / "S1-T2_ch525.bin", (64, 80))
    for _ in range(100):
        w.write(np.random.default_rng(_).normal(100, 20, (64, 80)).astype(np.int16))
    w.close()
    found = cellimages.read(open_movie(tmp_path / "S1-T2_ch525.bin"))  # noise only: nothing is moved
    assert found.unclear > 0.5 and not found.shifts.any() and found.activity.mean() < 0.15


def test_every_frame_is_used_unless_the_recording_is_very_large():
    def pieces(n, fps=None, layers=1, height=400, width=750):
        blank = np.arange(n) == 5
        return cellimages.pieces_of(SimpleNamespace(n=n, height=height, width=width, fps=fps, layers=layers, blank=blank))
    some = pieces(18000)  # five minutes of Iris, whose files do not say how fast it was
    assert len(some) == 300 and np.array_equal(np.concatenate(some), np.delete(np.arange(18000), 5))
    assert len(pieces(5000, layers=4)) == 5000 // 15 and len(pieces(5000, 30.0)) == 5000 // 16  # a second, or a little less for more pieces
    assert len(pieces(900, 30.0)) == 90 and len(pieces(60, 30.0)) == 20 and len(pieces(7, 30.0)) == 6  # one is blank
    many = pieces(400_000, 60.0)  # two hours
    assert len(many) == 1000 and len(many[-1]) == 25 and many[-1][-1] == 399_999 and np.ptp(many[-1]) == 59


def test_the_edge_shows_no_activity_that_is_not_there():
    """A brain without any activity, which bleaches while the animal moves it: what is at the edge is not in every image."""
    rng = np.random.default_rng(1)
    brain = 60 + 200 * ndimage.gaussian_filter(rng.standard_normal((100, 120)), 3)
    by = np.round(ndimage.gaussian_filter1d(rng.standard_normal((300, 2)), 2, axis=0) * 7).astype(int)
    by = (by - np.round(np.median(by, 0)).astype(int)).clip(-7, 7)
    assert (np.abs(by).max(0) >= 5).all()
    pieces = np.stack([brain[10 + y:90 + y, 10 + x:110 + x] * (1 - 0.3 * k / 300) for k, (y, x) in enumerate(by)])
    pieces = (pieces + rng.normal(0, 2, pieces.shape)).astype(np.float32)
    highest = pieces.max()
    cellimages._put_in_line(pieces, by)
    assert np.isfinite(pieces).all() and pieces.max() <= highest
    assert np.percentile(np.abs(pieces[:50].mean(0) - brain[10:90, 10:110] * 0.975), 99) < 2  # each place shows what is there
    activity = cellimages.together(pieces)
    edges = [round(float(e.mean()), 2) for k in range(7) for e in (activity[k], activity[-1 - k], activity[:, k], activity[:, -1 - k])]
    assert max(edges) < 0.2 and activity[8:-8, 8:-8].mean() < 0.05, edges  # 0.8, if the mean was put there


def test_dim_cells_stand_out_as_much_as_bright_ones_in_the_sum():
    y, x = np.mgrid[:240, :400]
    row, column = y // 80, x // 80
    cell = np.hypot(y % 80 - 40, x % 80 - 40) < 14
    light, rng = np.linspace(1, 0.15, 400), np.random.default_rng(0)  # little light arrives on the right
    mean = (light * (100 + 40 * cell * (row == 0)) + rng.normal(0, 2, x.shape)).astype(np.float32)  # each row of cells is seen in one of the images only
    highest = (light * (120 + 60 * cell * (row == 1)) + rng.normal(0, 2, x.shape)).astype(np.float32)
    activity = np.clip(0.1 + 0.5 * cell * (row == 2) + rng.normal(0, 0.03, x.shape), 0, 1).astype(np.float32)

    def beside(which, **more):
        """How much brighter each cell is than what is around it, [row, column]"""
        image = cells.picture(mean, activity, which, across=(28.0, 28.0), **more)
        return np.array([[image[(row == r) & (column == c) & cell].mean() - image[(row == r) & (column == c) & ~cell].mean() for c in range(5)] for r in range(3)])
    plain, by = beside("mean"), beside("sum", highest=highest)
    assert plain[0, 0] > 3 * plain[0, 4] and np.abs(plain[1:]).max() < 0.05
    assert by.min() > 0.2 and (by.max(1) < 2 * by.min(1)).all(), by
    for some in ((mean, None, highest), (0 * mean, None, 0 * mean), (0 * mean, 0 * mean, 0 * mean)):  # too short for the activity; nothing to see
        assert np.isfinite(cells.picture(*some[:2], "sum", some[2], (28.0, 28.0))).all()


# ---------------------------------------------------------------------- how the animal moves
def test_the_movement_within_a_second_is_followed(tmp_path, monkeypatch):
    monkeypatch.setattr(cellimages, "PIECES", 20)  # of a second each, as in a long recording
    t = np.arange(800) / 40.0
    path, labels, _, way = recording(tmp_path, frames=len(t), way=np.stack([3 * np.sin(2 * np.pi * 1.1 * t), 4 * np.cos(2 * np.pi * 0.9 * t) + t / 5], 1))
    movie, seen = open_movie(path), []
    images = cellimages.read(movie)
    found = cellimages.follow(movie, images.mean, images.shifts, images.top, step=lambda done, of: seen.append(done / of))

    def beside(shifts):
        off = np.round(shifts) + way
        return np.hypot(*(off - np.median(off, 0)).T)
    assert found.shape == way.shape and found.dtype.kind == "i" and seen == sorted(seen) and max(seen) < 1
    assert np.percentile(beside(found), 95) < 1.5 and np.percentile(beside(images.shifts), 50) > 2  # a pixel each way because of the whole numbers
    # only some of the frames are wanted: those are exact, and hardly more of the file is read
    read, rows = [], movie.rows
    movie.rows = lambda frames, y0, y1: read.extend(frames) or rows(frames, y0, y1)
    monkeypatch.setattr(cellimages, "TRIED", 10)
    found = cellimages.follow(movie, images.mean, images.shifts, images.top, every=20)
    assert len(found) == len(way) and np.percentile(beside(found)[::20], 90) < 1.5 and len(read) < 550
    movie.rows = rows
    # frames without an image, and those that show nothing: the animal is where it was before and after them
    dark = open_movie(path)
    dark.blank = np.isin(np.arange(movie.n) // 10, (0, 30, 79))
    found = cellimages.follow(dark, images.mean, images.shifts, images.top)
    assert np.isfinite(found).all() and np.percentile(beside(found)[~dark.blank], 95) <= 1.5
    empty = np.random.default_rng(1).normal(100, 20, images.mean.shape).astype(np.float32)
    assert (cellimages.follow(movie, empty, images.shifts, images.top) == np.round(images.shifts)).all()


def test_a_dim_recording_is_followed_with_more_frames_at_once(monkeypatch):
    movie, rng = SimpleNamespace(n=5000, fps=60.0), np.random.default_rng(0)

    def long(noise, clear=lambda frames: True):
        """How many frames are looked at together, if a single one says the place of the animal, which moves on evenly, with this noise."""
        def places(movie, starts, frames, *more):
            at = np.stack([starts / 90, starts / 50], 1) + rng.normal(0, noise / np.sqrt(frames), (len(starts), 2))
            return np.where(clear(frames), at, np.nan), None
        monkeypatch.setattr(cellimages, "_places", places)
        return cellimages._long(movie, None, None, 0, lambda: None)
    assert [long(noise) for noise in (0.05, 0.2, 0.33, 0.45, 3.0)] == [1, 1, 2, 4, 8]  # at most 1/8 s
    assert long(0.05, clear=lambda frames: frames >= 4) == 4 and long(0.05, clear=lambda frames: False) == 8
    movie.fps = 5.0
    assert long(3.0) == 1


def test_the_trace_of_a_cell_follows_the_movement(series):
    path, labels, dim, way = series
    cell = int(np.flatnonzero(~dim[1:])[0]) + 1
    corners = cells.outline(labels == cell)
    stays, follows = Region.polygon("R1", corners), Region.polygon("C1", corners)
    follows.moved = -way
    assert follows.key != stays.key == Region.polygon("R2", corners).key and follows.beside(3) == tuple(way[3]) and stays.beside(3) == (0, 0)
    y0, y1, inside = stays.mask(*labels.shape, 0)
    here = np.zeros(labels.shape, bool)
    here[y0:y1] = inside
    p, frames = Player(), np.stack(list(open_movie(path).rows(range(len(way)), 0, labels.shape[0])))
    try:
        p.open(str(path))
        end = time.time() + 60
        while p.recording is None:
            assert time.time() < end
            time.sleep(0.01)
        p.set_regions([follows, stays])
        while not all((t := p.trace(0, r)) is not None and t.complete for r in (follows, stays)):
            assert time.time() < end, p.take_errors()
            time.sleep(0.01)
        moved, still = (p.trace(0, r).values for r in (follows, stays))
    finally:
        p.shutdown()
    assert np.allclose(moved, [f[np.roll(here, tuple(by), (0, 1))].mean() for f, by in zip(frames, way)])
    assert np.allclose(still, [f[here].mean() for f in frames])


# ---------------------------------------------------------------------- cells out of directions
def given(labels, noise=0.0, seed=0):
    """What a perfect network would give, with noise."""
    raw = np.concatenate([cells.FACTOR * cells.directions(labels), np.where(labels > 0, 6.0, -6.0)[None]])
    return (raw + np.random.default_rng(seed).normal(0, noise, raw.shape)).astype(np.float32)


@pytest.mark.parametrize("noise", (0.0, 1.0))
def test_directions_lead_back_to_the_cells(noise):
    labels = drawn((200, 300), (0.4, 0.4), seed=5)
    labels[labels == 2] = 0
    y, x = np.nonzero(labels == 1)
    labels[(labels == 1) & (np.arange(300)[None] > x.mean())] = 2  # two that touch each other
    found = cells.cells_in(given(labels, noise), labels.shape, (0.4, 0.4))
    assert score(found.labels, labels) == (labels.max(), 0) and (found.certain > 0.9).all()
    assert np.array_equal(np.unique(found.labels), np.arange(found.count + 1))


def test_what_is_left_out():
    labels = drawn((200, 300), (0.4, 0.4), seed=5)
    raw = given(labels)
    one = labels == 3
    raw[:2, one] = raw[:2, one][:, np.random.default_rng(0).permutation(one.sum())]  # directions that fit no shape
    found = cells.cells_in(raw, labels.shape, (0.4, 0.4))
    assert not (found.labels[one] > 0).sum() > 0.5 * one.sum() and found.left_out
    small = cells.cells_in(given(labels), labels.shape, (0.4, 0.4), cells.Settings(diameter=60))
    assert small.count == 0 and small.left_out["too small"] == labels.max()
    nothing = cells.cells_in(np.full((3, 50, 60), -5.0, np.float32), (50, 60), (1, 1))
    assert nothing.count == 0 and nothing.left_out == {} and not nothing.labels.any()


@pytest.mark.parametrize("noise", (0.0, 1.0))
def test_cells_that_the_edge_of_the_image_cuts(noise):
    """Their middle may lie outside: a network says so, because it has learned from pieces of images."""
    yy, xx = np.mgrid[:300, :300]
    beyond = (-5, -2, 1, 4, 8)  # pixels from the edge to the middle; less than a third to three quarters of a cell can be seen
    middles = [(43, 43), *((100 + 40 * k, 40 + b) for k, b in enumerate(beyond)), *((40 + b, 100 + 40 * k) for k, b in enumerate(beyond)), (150, 150)]
    whole = sum(k * (np.hypot(yy - y, xx - x) < 15) for k, (y, x) in enumerate(middles, 1)).astype(np.int32)
    raw, seen = given(whole, noise)[:, 40:, 40:], whole[40:, 40:]
    assert score(cells.cells_in(raw, seen.shape, (0.4, 0.4)).labels, seen) == (len(middles), 0)
    mean, activity = raw, np.where(np.isin(seen, (2, 7, 12)), -5, raw)  # two that are cut in the middle, and a whole one, are seen in one image only
    both = cells.cells_in(np.stack([mean, activity]), seen.shape, (0.4, 0.4), names=("mean", "activity"))
    assert score(both.labels, np.where(np.isin(seen, (2, 7)), 0, seen)) == (len(middles) - 2, 0) and both.left_out["found by too few searches"] == 2
    any_ = cells.cells_in(np.stack([mean, activity]), seen.shape, (0.4, 0.4), cells.Settings(found_by="one"), ("mean", "activity"))
    assert score(any_.labels, seen) == (len(middles), 0)
    one = seen == 5
    raw[:2, one] = raw[:2, one][:, np.random.default_rng(0).permutation(one.sum())]  # directions that fit no shape
    assert not (cells.cells_in(raw, seen.shape, (0.4, 0.4)).labels[one] > 0).sum() > 0.5 * one.sum()


def test_a_person_sees_dim_cells_beside_bright_ones():
    """A field that gets darker to the right, with cells that are half as bright again as what is around them, and one that is far brighter than all others."""
    yy, xx = np.mgrid[:120, :400].astype(float)
    light = np.interp(xx, (0, 400), (1000, 60))
    at = [(60, x) for x in range(40, 400, 60)]
    inside = [np.hypot((yy - y) * 2, xx - x) < 12 for y, x in at]  # lines are twice as far from each other as pixels
    image = light * (1 + 0.5 * np.any(inside, 0) + 8 * inside[0]) + np.random.default_rng(0).normal(0, 8, xx.shape) + 300

    def seen(a):
        a = (a - np.percentile(a, 1)) / np.ptp(np.percentile(a, (1, 99.8)))
        beside = [(np.hypot((yy - y) * 2, xx - x) < 24) & ~cell for (y, x), cell in zip(at, inside)]
        return [a[cell].mean() - a[ring].mean() for cell, ring in zip(inside, beside)]
    one = image.copy()
    one[20, 200] += 2000
    for wide in cells.FOR_THE_EYE.values():
        shown, changed = (cells.for_the_eye(a, np.full(image.shape, 300.0), (12, 24), wide) for a in (image, one))
        assert shown.shape == image.shape and shown.min() == 0 and shown.max() == 1
        plain, even = seen(image), seen(shown)
        assert plain[-1] < 0.3 * plain[1] and np.ptp(even[1:]) < 0.15 * even[1] and min(even[1:]) > 1.5 * max(plain[1:]), wide
        assert np.argwhere(np.abs(changed - shown) > 0.05).tolist() == [[20, 200]]  # one pixel stays one pixel: nothing is smoothed
        assert np.isfinite(cells.for_the_eye(np.zeros((30, 30)), np.zeros((30, 30)), (12, 24), wide)).all()


def test_a_cell_is_one_piece_without_holes():
    labels = np.zeros((40, 40), np.int32)
    labels[5:20, 5:20] = 3
    labels[10:13, 10:13] = 0  # a dark nucleus
    labels[30, 30] = 3
    out, small = cells.tidied(labels, 4)
    assert out.max() == 1 and (out > 0).sum() == 225 and small == 0


def test_outlines_have_the_pixels_of_the_cell():
    labels = drawn((200, 300), (0.4, 0.4), seed=5)
    labels[60:70, 0:9] = labels.max() + 1  # at the edge of the image
    for k in range(1, labels.max() + 1):
        cell = labels == k
        corners = cells.outline(cell)
        y0, y1, m = Region.polygon("C1", corners).mask(*labels.shape)
        mask = np.zeros_like(cell)
        mask[y0:y1] = m
        assert (mask & cell).sum() / (mask | cell).sum() > 0.93 and len(corners) < 40
    assert cells.outline(np.ones((1, 1), bool)) and cells.outline(np.zeros((3, 3), bool)) == []


# ---------------------------------------------------------------------- the network
def test_a_network_finds_cells_in_pixels_that_are_not_square(series):
    pytest.importorskip("onnxruntime")
    path, labels, _, way = series
    images = cellimages.read(open_movie(path))
    truth = seen_in(images, labels, way)
    right = {}
    for picture in cells.PICTURES:
        found = cells.find(images.mean, images.activity, UM, cells.Network(NETWORK, 1), cells.Settings(picture=picture), highest=images.highest)
        right[picture], wrong = score(found.labels, truth)
        assert wrong <= 1 or picture not in ("both", "mean")
    assert right["both"] >= 0.75 * labels.max() and right["both"] >= right["activity"], right
    assert min(right["all"], right["each"]) >= right["both"] - 1, right


def test_only_a_network_that_has_learned_from_it_sees_all_three_images_in_one():
    def seen(says, wants="", activity=1, highest=1):
        return cells.searches(SimpleNamespace(picture=says), cells.Settings(picture=wants), activity, highest)
    assert seen("all") == ("mean", "activity", "sum") and seen("") == ("mean", "activity") and seen("", "all") == seen("all") and seen("all", "mean") == ("mean",)
    assert seen("all", activity=None) == ("mean", "sum") and seen("", activity=None) == ("mean",) and seen("all", highest=None) == ("mean", "activity")


def test_cells_of_two_images_are_joined():
    labels = drawn((200, 300), (0.4, 0.4), seed=5)
    n = labels.max()
    one, two = np.where(labels > n // 2, 0, labels), np.roll(np.where(labels == 1, 0, labels), 3, 1)  # most of the first are in the second too
    raw = np.stack([given(np.unique(a, return_inverse=True)[1].reshape(a.shape).astype(np.int32)) for a in (one, two)])
    found = cells.cells_in(raw, labels.shape, (0.4, 0.4), cells.Settings(found_by="one"))
    assert score(found.labels, labels) == (n, 0) and len(found.certain) == n and np.array_equal(np.unique(found.labels), np.arange(n + 1))
    first = cells.cells_in(raw, labels.shape, (0.4, 0.4))
    assert score(first.labels, labels) == (n // 2, 0) and first.left_out["found by too few searches"] == n - n // 2


def test_the_size_of_the_cells_is_found_out(series):
    pytest.importorskip("onnxruntime")
    path, labels, *_ = series
    images, net, right = cellimages.read(open_movie(path)), cells.Network(NETWORK, 1), []
    for s in (cells.Settings(picture="mean"), cells.Settings(diameter=0, guess=18.0, picture="mean")):
        found = cells.find(images.mean, None, UM, net, s)
        right.append(found.count)
    assert abs(right[0] - right[1]) <= 2
    assert cells.across(labels, UM) == pytest.approx(12, abs=1) and cells.across(labels * (labels < 5), UM) == 0
    s = cells.Settings(diameter=0, guess=18.0)
    assert cells.sized(labels, UM, s).diameter == pytest.approx(12, abs=1) and cells.sized(0 * labels, UM, s).diameter == 18
    assert cells.sized(labels, UM, cells.Settings(diameter=0, guess=12.5)).diameter == 12.5  # near enough


def test_most_searches_decide_what_a_cell_is():
    labels = drawn((200, 300), (0.4, 0.4), seed=5)
    n = labels.max()
    halves = np.where((labels == 1) & (np.arange(300)[None] > np.nonzero(labels == 1)[1].mean()), n + 1, labels)  # two that one search takes for one
    alone = np.where(labels == 2, 0, halves)
    free = tuple(np.argwhere(ndimage.minimum_filter(labels == 0, 21, mode="constant"))[0])
    alone[free[0] - 8:free[0] + 9, free[1] - 8:free[1] + 9] = n + 2  # a cell that only this one sees, and one that it does not
    found = [cells.Found(a := cells.tidied(k)[0], np.ones(a.max())) for k in (labels, halves, np.roll(halves, 1, 0), alone)]
    out = cells.agreed(found)
    many = out.by.sum(1)
    assert out.count == n + 2 == out.labels.max() and score(out.labels, halves) == (n + 1, 1)
    assert np.allclose(out.certain, many / 4) and many[out.labels[free] - 1] == 1 and sorted(many.tolist())[1] == 3
    nothing = cells.agreed([cells.Found(np.zeros((9, 9), np.int32))] * 2)
    assert nothing.count == 0 and not nothing.labels.any()


# ---------------------------------------------------------------------- the search over time
def test_active_cells_are_found_without_a_network(series):
    path, labels, _, way = series
    images = cellimages.read(open_movie(path), keep=True)
    truth = seen_in(images, labels, way)
    assert images.pieces.shape == (120, *truth.shape) and np.allclose(images.pieces.max(0), images.highest)  # one of each second
    numbers = np.arange(1, labels.max() + 1)
    active = np.where(np.isin(truth, numbers[numbers % 3 != 1]), truth, 0)  # the others are silent
    before = images.pieces.copy()
    found = cellactivity.find(images.pieces, UM, 12.0, likely=0.2)
    right, wrong = score(found.labels, active)
    assert right >= 0.8 * len(np.unique(active)[1:]) and wrong <= 1 and found.count == found.labels.max() and np.array_equal(before, images.pieces)
    steady = cellactivity.steady(images.pieces, truth, UM, 12.0)
    assert (steady[numbers % 3 != 1] > 0.99).all() and steady[numbers % 3 == 1].mean() < 0.9, steady
    assert len(cellactivity.steady(images.pieces, 0 * truth, UM, 12.0)) == 0


def test_noise_has_no_active_cells():
    pieces = np.random.default_rng(0).normal(100, 10, (120, 90, 130)).astype(np.float32)
    found = cellactivity.find(pieces, (1.0, 1.0), 15.0, likely=0.0)
    assert found.count == 0 and found.labels.shape == (90, 130)


def test_another_network_is_refused():
    pytest.importorskip("onnxruntime")
    with pytest.raises(ValueError, match="not a network of Cellpose"):
        cells.Network(NETWORK.with_name("deepd3_small.onnx"))


# ---------------------------------------------------------------------- the process
def until(job, done, seconds=90):
    end = time.time() + seconds
    while time.time() < end:
        job.poll()
        if done():
            return
        time.sleep(0.02)
    raise AssertionError(f"{job.state} {job.step} {job.part} {job.error}")


def test_the_process_ends_while_something_is_recorded(series):
    pytest.importorskip("onnxruntime")
    path, labels, *_ = series
    before = {p.name: p.stat().st_mtime_ns for p in path.parent.iterdir()}
    records = [True]
    job = celljob.CellJob(lambda: records[0])
    plan = celljob.Plan(str(path), "", str(NETWORK), UM, settings=cells.Settings(found_by="one", picture="all"))
    try:
        job.start(plan)
        assert job.state == "waits" and job._process is None
        records[0] = False
        until(job, lambda: job.about is not None)
        process, records[0] = job._process, True  # a recording begins while the network is asked
        begins = time.perf_counter()
        job.poll()
        assert job.state == "waits" and time.perf_counter() - begins < 0.1  # the thread of the window does not wait for the end of it
        process.join(timeout=5)
        assert not process.is_alive()
        job._process = SimpleNamespace(kill=lambda: None, join=lambda timeout: pytest.fail("The window waits."))  # for a process that a file server may hold
        job.start(plan)
        assert job.state == "waits" and job._process is None
        images = (job.folder / "images.npz").stat().st_mtime_ns
        records[0] = False
        until(job, lambda: job.state == "idle")
        assert job.error == "" and len(job.result["outlines"]) >= 0.6 * labels.max()
        assert (job.folder / "images.npz").stat().st_mtime_ns == images  # what was finished is not done again
        done = [(job.folder / k).stat().st_mtime_ns for k in ("network.npz", "time.npz")]
        many = len(job.result["outlines"])
        assert job.result["searches"] == 4  # the network in three images, and what is active over time
        job.start(celljob.Plan(str(path), "", str(NETWORK), UM, settings=cells.Settings(found_by="two", picture="all")))
        until(job, lambda: job.state == "idle")
        both = len(job.result["outlines"])
        assert [(job.folder / k).stat().st_mtime_ns for k in ("network.npz", "time.npz")] == done and 3 <= both <= many and min(job.result["certain"]) >= 0.5
        job.start(celljob.Plan(str(path), "", "", UM))  # no network: only what is active
        until(job, lambda: job.state == "idle")
        assert job.error == "" and job.result["searches"] == 1 and 3 <= len(job.result["outlines"]) <= many
        images = (job.folder / "images.npz").stat().st_mtime_ns
        job.start(celljob.Plan(str(path), "", str(NETWORK), UM, settings=cells.Settings(diameter=0, guess=17.0)))  # the size is not known
        until(job, lambda: job.state == "idle")
        assert job.error == "" and job.result["diameter"] == pytest.approx(12, abs=1.5) and len(job.result["outlines"]) >= 0.6 * labels.max()
        assert (job.folder / "images.npz").stat().st_mtime_ns == images
        job.start(celljob.Plan(str(path), "", "", UM, settings=cells.Settings(diameter=6)))  # so small that more has to be known of the pixels
        until(job, lambda: job.state == "idle")
        assert job.error == "" and (job.folder / "images.npz").stat().st_mtime_ns > images
        job.start(celljob.Plan(str(path), "", str(NETWORK.with_name("nothing.onnx")), UM))
        until(job, lambda: job.state == "idle")
        assert job.error and job.result is None
        folder = job.folder
    finally:
        job.close()
    assert not folder.exists() and {p.name: p.stat().st_mtime_ns for p in path.parent.iterdir()} == before


def test_the_cells_are_known_before_their_movement(series):
    path, labels, _, way = series
    job = celljob.CellJob()
    plan = celljob.Plan(str(path), "", "", UM, follow=True)  # without a network
    try:
        job.start(plan)
        until(job, lambda: job.result is not None)
        assert job.movement() is None or job.state == "idle"
        until(job, lambda: job.state == "idle")
        moved, found = job.movement(), job.result
        off = moved + way
        assert job.error == "" and moved.shape == way.shape and np.percentile(np.abs(off - np.median(off, 0)), 95) <= 1
        job.start(replace(plan, follow=False))  # nothing is left to do
        assert job.state == "idle" and job.movement() is None and job.result is found
        job.start(plan)
        assert job.state == "idle" and (job.movement() == moved).all() and job.result is found
        job.start(replace(plan, settings=replace(plan.settings, likely=0.9)))  # other cells, but the same movement
        assert job.state == "working" and job.result is None
        until(job, lambda: job.state == "idle")
        assert (job.movement() == moved).all() and job.result is not found
        job.start(replace(job.plan, every=50))  # among those that are known
        assert job.state == "idle" and (job.movement() == moved).all()
        job.start(replace(plan, layer=1, follow=False))
        assert job.result is None
        job.stop()
        assert job.movement() is None
    finally:
        job.close()


def test_quests_and_tools_find_what_the_data_viewer_finds(series):
    pytest.importorskip("onnxruntime")
    path, labels, _, way = series
    movie = open_movie(path)
    plan = celljob.plan_for(movie, str(NETWORK), TWOPHOTON["cells"])
    assert plan.settings == cells.Settings() and plan.um_per_px == UM

    class Iris:  # a file that does not say how large a pixel is
        path, records, aspect, info = movie.path, None, 1.6, {}
    in_pixels = celljob.plan_for(Iris, str(NETWORK), TWOPHOTON["cells"], 2)
    assert in_pixels.settings == cells.Settings(diameter=0.0, guess=cells.GUESS_PX) and in_pixels.um_per_px == (1 / 1.6, 1.0) and in_pixels.layer == 2
    assert celljob.plan_for(Iris, str(NETWORK), TWOPHOTON["cells"], um=UM).settings == cells.Settings()
    seen = []
    images, found, certain, by = celljob.at_once(plan, lambda name, done, of: seen.append(name))
    assert list(dict.fromkeys(seen)) == [k for k in celljob.STEPS if k != "follow"] and found.max() == len(certain)
    assert set(images) == {"mean", "activity", "highest", "shifts", "hints", "across", "picture"} and np.allclose(images["across"] * UM, 12)
    assert by.shape == (len(certain), 3) and by.any(1).all() and by.all(1).any() and np.allclose(by.mean(1), certain)  # mean, activity, over time
    assert {images[k].shape for k in ("mean", "activity", "highest")} == {labels.shape} == {found.shape} and not found[:3].any()
    truth = np.roll(labels, tuple(np.round(np.median(images["shifts"] + way, 0)).astype(int)), (0, 1))  # the places are those of the recording
    middles = [np.array(ndimage.center_of_mass(a > 0, a, np.arange(1, a.max() + 1))) for a in (found, truth)]
    off = middles[0][:, None] - middles[1][None]
    near = np.hypot(*(off * UM).T).argmin(0)
    assert np.abs(np.median(off[np.arange(len(off)), near], 0)).max() < 1, "moved against the recording"
    along, across, likely = images["hints"]  # what the network says about each pixel, at the same places
    assert images["hints"].shape == (3, *labels.shape) and not images["hints"][:, :3].any() and likely.min() >= 0
    assert likely[found > 0].mean() > 0.6 > 0.25 > likely[found == 0].mean()
    to = middles[0][np.maximum(found - 1, 0)] - np.moveaxis(np.indices(found.shape), 0, -1)
    assert ((along * to[..., 0] * UM[0] + across * to[..., 1] * UM[1])[found > 0] > 0).mean() > 0.8, "they do not point to the middle"
    job = celljob.CellJob()
    try:
        job.start(plan)
        until(job, lambda: job.result is not None)
        assert np.array_equal(np.load(job.folder / "labels.npy"), found) and job.result["certain"] == certain.tolist()
        assert images["picture"].shape == labels.shape and np.array_equal(job.picture(), images["picture"])
    finally:
        job.close()


def test_a_cell_that_is_hardly_active_counts_if_another_search_finds_it_too(tmp_path):
    labels = drawn((200, 300), (0.4, 0.4), seed=5)
    n = labels.max()
    np.savez(tmp_path / "images.npz", mean=np.zeros(labels.shape), highest=np.zeros(labels.shape), top=0)
    np.savez(tmp_path / "network.npz", raw=given(np.where(labels == n, 0, labels)), names=["mean"])  # the last one is not in the image
    np.savez(tmp_path / "time.npz", labels=labels, certain=np.where(np.arange(1, n + 1) == 1, 0.1, 0.3))
    many = {}
    for found_by in cells.FOUND_BY:
        plan = celljob.Plan("", "", "network", (0.4, 0.4), settings=cells.Settings(found_by=found_by))
        many[found_by] = len(celljob._find(plan, tmp_path, lambda *a: None)["outlines"])
    assert many == {"one": n - 1, "first": n - 1, "two": n - 2}  # two: neither the one that only time shows nor the one that hardly is there over time


def test_what_only_one_search_finds_counts_in_the_mean_and_elsewhere_if_it_is_large():
    each = np.zeros((4, 40, 150), np.int32)
    each[0, 5:13, 5:13] = 1  # only in the mean
    each[1:3, 5:15, 30:40] = [[[1]], [[0]]]  # only in the activity: as large as a cell of 12 pixels
    each[1, 5:13, 55:63] = 2  # or smaller
    each[2, 5:15, 80:90], each[2, 5:13, 130:138] = 1, 3  # the same in the image of all three
    each[2:, 25:33, 105:113] = [[[2]], [[1]]]  # small, in this one and over time
    found = [cells.Found(k, np.ones(k.max()), search=name) for k, name in zip(each, (*cells.SERIES["all"], ""))]
    at = {k: set(np.unique(np.nonzero(cells.together(found, (1, 1), cells.Settings(found_by=k)).labels)[1] // 25).tolist()) for k in cells.FOUND_BY}
    assert at == {"one": {0, 1, 2, 3, 4, 5}, "first": {0, 1, 3, 4}, "two": {4}}
    assert cells.together(found, (1, 1), cells.Settings()).left_out == {"found by too few searches": 2}
    assert cells.together(found[1:2], (1, 1), cells.Settings()).count == 2  # there is only one search


def test_what_is_dark_in_every_image_is_left_out():
    """A vessel, or a cell without the indicator: its trace would be that of what is around it."""
    labels = np.zeros((60, 160), np.int32)
    for k in range(5):
        labels[24:36, 10 + 30 * k:22 + 30 * k] = k + 1
    labels[24:36, 142:154] = 6  # right beside the last one
    light = np.array([[0, 0, 0], [30, 0, 0], [-30, 0, 20], [-30, -30, -1], [-30, -20, -10], [-30, 20, 0]])  # of each cell in each image
    noise = np.random.default_rng(1).normal(0, 0.2, (3, *labels.shape))
    images = [100 + np.r_[0, light[:, k]][labels] + noise[k] for k in range(3)]
    images[0][24:36, 10:22] += 1  # hardly brighter
    assert cells.dark(labels, images, (12, 12)).tolist() == [False, False, False, True, True, False]
    assert cells.dark(labels, images[:1], (12, 12)).tolist() == [False, False, True, True, True, True]
    found = [cells.Found(labels, np.ones(6), search=name) for name in cells.SERIES["all"]]
    left = cells.together(found, (1, 1), cells.Settings(), images)
    assert left.count == len(left.by) == 4 and left.left_out == {"darker than what is around it": 2} and set(np.unique(labels[left.labels > 0])) == {1, 2, 3, 6}
    assert cells.together(found, (1, 1), cells.Settings(found_by="one"), images).count == cells.together(found, (1, 1), cells.Settings()).count == 6
    assert cells.dark(np.zeros((9, 9), np.int32), [np.zeros((9, 9))], (12, 12)).shape == (0,) and not cells.dark(np.ones((5, 5), np.int32), [np.zeros((5, 5))], (12, 12)).any()


# ---------------------------------------------------------------------- the window
def test_the_window_in_the_data_viewer(series, tmp_path):
    pytest.importorskip("onnxruntime")
    from PySide6 import QtWidgets

    from pyris.engine.twophoton.engine import TwoPhotonEngine
    from pyris.gui.playback_page import PlaybackPage
    from test_twophoton_engine import make
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    path, labels, *_ = series
    plain, *_ = recording(tmp_path / "iris", frames=60, name="S1-T5", um=False)
    e = TwoPhotonEngine(make(tmp_path))
    e.cfg["cells"]["network"] = ""

    def pump(done, seconds=90):
        end = time.time() + seconds
        while not done():
            assert time.time() < end, (w.job.state, w.job.error, w.status.text()) if w else "nothing opened"
            app.processEvents()
            time.sleep(0.01)
    w, page = None, PlaybackPage(e)
    try:
        page.resize(1200, 800)
        page.show()
        page.open(str(path))
        pump(lambda: page._rec is not None)
        assert page.cells_btn.isVisible()
        page._add_region(Region("R1", "rect", 50, 50, width=10, height=10))
        page.cells_btn.click()
        w = page.cells_window
        assert w.diameter.value() == 12 and w.diameter.suffix() == " µm"
        w.network.setText(str(NETWORK.with_name("nothing.onnx")))
        w.find_btn.click()
        assert w.job.state == "idle" and "not found" in w.status.text()
        w.network.setText("")  # without one, the cells that are active
        w.find_btn.click()
        pump(lambda: w.job.state == "idle" and len(page.regions) > 1)
        active = len(page.regions) - 1
        assert w.job.result["searches"] == 1
        w.network.setText(str(NETWORK))
        assert e.cfg["cells"]["network"] == str(NETWORK)
        w.find_btn.click()
        assert w.working.isVisible() and w.working.text().endswith("%") and not w.find_btn.isEnabled()
        pump(lambda: w.job.state == "idle" and w._told is w.job.result is not None)
        n = len(w.job.result["outlines"])
        assert n > active
        w.found_by.setCurrentIndex(w.found_by.findData("two"))
        w.over_time.setChecked(False)
        assert e.cfg["cells"]["found_by"] == "two" and not e.cfg["cells"]["over_time"]
        w.found_by.setCurrentIndex(w.found_by.findData("first"))
        w.over_time.setChecked(True)
        assert n >= 0.6 * labels.max() and [r.name for r in page.regions] == ["R1", *(f"C{k}" for k in range(1, n + 1))]
        assert f"{n} cells" in w.status.text() and page._next_name() == "R2" and "movement of the animal" in w.words.text()
        w.likely.setValue(0.9)
        w.find_btn.click()
        pump(lambda: w.job.state == "idle" and w._told is w.job.result is not None)
        assert [r.name for r in page.regions if r.name[0] == "R"] == ["R1"] and len({r.name for r in page.regions}) == len(page.regions)
        some = [page.regions.pop()]  # with the same settings nothing is calculated again, but what was deleted is back
        w.find_btn.click()
        assert w.job.state == "idle" and page.regions[-1].corners == some[0].corners
        free, e.player.busy = e.player.busy, lambda: True  # a recording has started
        w.likely.setValue(0.8)
        w.find_btn.click()
        app.processEvents()
        assert w.job.state == "waits" and w.job._process is None and "being recorded" in w.status.text()
        w.working.stop_btn.click()
        assert w.job.state == "idle" and not w.working.isVisible()
        e.player.busy = free
        w.likely.setValue(0.5)
        assert not w.auto.isChecked()
        w.auto.setChecked(True)
        w.close()
        # by itself, with the window closed
        page.open(str(plain))
        pump(lambda: page._rec is not None)
        assert w.diameter.suffix() == " pixels" and w.diameter.text() == "Automatic" and w._rec is page._rec
        assert [r.name for r in page.regions] == ["R1"] and w.job.state == "working" and page.cells_btn.text().startswith("Auto ROIs: ")
        page.open(str(path))  # what was being looked for is given up
        assert w.job.state == "idle" and w._rec is None
        pump(lambda: len(page.regions) > 1 and w.job.state == "idle")
        assert len(page.regions) == n + 1 and not w.isVisible() and not w.timer.isActive() and "(experimental)" in page.cells_btn.text()
        assert w.job.plan.movie == str(path)
        # of many ROIs only the selected one has an item and curves of its own
        many = [Region.polygon(f"C{k + 1}", [(5 + k % 19 * 10, 5 + k // 19 * 10), (12 + k % 19 * 10, 5 + k // 19 * 10), (5 + k % 19 * 10, 12 + k // 19 * 10)])
                for k in range(190)]
        start = time.perf_counter()
        page._cells_found(many)
        assert time.perf_counter() - start < 10 and len(page.regions) == 191 and len(page.panels[0].overlays) < 20  # 0.2 s; an item for each took a minute
        assert page._with_traces() == list(range(21)) and {k[1] for k in page.curves} == set(range(21))
        page._select(100)
        assert page._with_traces() == [0, 100] and {k[1] for k in page.curves} == {0, 100}
        pump(lambda: "2 of 191 ROIs" in page.trace_status.text())
        page._clicked(50)
        page._clicked_twice(50)
        assert page._with_traces() == [50]
        pump(lambda: "Only C50 is plotted, of 191 ROIs" in page.trace_status.text())
        page._clicked(50)
        page._clicked_twice(50)
        assert page.chosen is None and {k[1] for k in page.curves} == set(range(21))
        page._cells_found(many[:n])
        page._select(None)
        w.auto.setChecked(False)
        page.open(str(plain))
        pump(lambda: page._rec is not None)
        assert w.job.state == "idle" and not e.cfg["cells"]["auto"] and len(page.regions) == n + 1  # they stay, as drawn ones do
        folder = w.job.folder
    finally:
        page.close()
        e.shutdown()
    assert not folder.exists()


def test_the_rois_of_cells_go_with_the_animal_and_the_images_stay_as_recorded(series, tmp_path):
    pytest.importorskip("onnxruntime")
    from PySide6 import QtWidgets

    from pyris.engine.twophoton.engine import TwoPhotonEngine
    from pyris.gui.playback_page import PlaybackPage
    from test_twophoton_engine import make
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    path, labels, _, way = series
    e = TwoPhotonEngine(make(tmp_path))
    e.cfg["cells"]["network"] = str(NETWORK)

    def pump(done, seconds=90):
        end = time.time() + seconds
        while not done():
            assert time.time() < end, (w.job.state, w.job.error, w.status.text()) if w else "nothing opened"
            app.processEvents()
            time.sleep(0.01)
    w, page = None, PlaybackPage(e)
    try:
        page.resize(1200, 800)
        page.show()
        page.open(str(path))
        pump(lambda: page._rec is not None)
        page._add_region(Region("R1", "rect", 50, 50, width=10, height=10))
        assert page.cells_window is None  # only the recording is shown until somebody asks for the cells
        page.cells_btn.click()
        w, at_first = page.cells_window, []

        def cells_shown(regions):
            page._drawn_state = None
            page._draw_traces()
            at_first.append((w.follows_later, len(page.regions) == len(regions) + 1, [r.name for r in e.player.regions], page.trace_status.text() if page.trace_status.busy() else ""))
        w.found.connect(cells_shown)
        assert w.job.state == "idle" and len(page.regions) == 1
        w.find_btn.click()
        pump(lambda: at_first and w.job.state == "idle" and not w.follows_later)
        (later, shown, with_traces, words), = at_first
        assert later and shown and with_traces == ["R1"] and "how the animal has moved" in words  # the traces of the cells wait
        assert w.job.plan.every == page._step > 1
        page.keep.setCurrentIndex(0)  # every frame: how the animal moves in each of them has to be known first
        assert w.follows_later and w.job.state == "working" and [r.name for r in e.player.regions] == ["R1"]
        pump(lambda: w.job.state == "idle" and not w.follows_later)
        drawn_, found = page.regions[0], page.regions[1:]
        assert w.job.error == "" and drawn_.moved is None and len({id(r.moved) for r in found}) == 1 and len(e.player.regions) == len(page.regions)
        off = found[0].moved + way
        assert np.percentile(np.abs(off - np.median(off, 0)), 95) <= 1 and "ROIs follow it" in w.words.text()
        pump(lambda: all((t := e.player.trace(0, r)) is not None and t.complete for r in page.regions))
        here = found[0].mask(*labels.shape, 0)
        page.picture_btn.click()  # the frames again
        for k in (0, 400, 900):
            page._go(k)
            pump(lambda: page.panels[0].followed == k)
            image = page._frames[0]
            assert (image == open_movie(path).frame(k)).all()  # as recorded
            down, across = found[0].beside(k)
            assert e.player.trace(0, found[0]).values[k] == pytest.approx(image[here[0] + down:here[1] + down][np.roll(here[2], across, 1)].mean())
            if len(page.regions) <= 40:  # each has an item of its own
                item, label, first = [i for i, _ in page.panels[0]._following[:2]] + [page.panels[0].overlays[0]]
                assert (item.transform().dy(), item.transform().dx()) == (down, across) == tuple(label.off) and first.transform().isIdentity()
            page.hands._clicked(page.panels[0], found[0].x + across, found[0].y + down)
            app.processEvents()
            pump(lambda: page.chosen == 1)
        page._region_moved(1, 0, 0, [(x + 2, y) for x, y in found[0].corners])  # it goes on with the animal when it was dragged
        pump(lambda: page.regions[1].corners != found[0].corners)
        assert page.regions[1].moved is found[0].moved and page.regions[1].x == pytest.approx(found[0].x + 2)
        w.follow.setChecked(False)
        assert not e.cfg["cells"]["follow"] and all(r.moved is None for r in page.regions) and page.regions[1].x == pytest.approx(found[0].x + 2)
        assert w.job.state == "idle" and "stay at one place" in w.words.text()
        w.follow.setChecked(True)  # known already
        assert w.job.state == "idle" and np.array_equal(page.regions[1].moved, found[0].moved) and page.regions[0].moved is None
        assert page.regions[1].x == pytest.approx(found[0].x + 2)
        page.keep.setCurrentIndex(2)  # fewer frames: known, too
        assert w.job.state == "idle" and not w.follows_later and len(e.player.regions) == len(page.regions)
    finally:
        page.close()
        e.shutdown()


def test_one_image_shows_all_cells_and_a_double_click_plots_one_alone(series, tmp_path):
    from PySide6 import QtCore, QtTest, QtWidgets

    from pyris.engine.twophoton.engine import TwoPhotonEngine
    from pyris.gui.playback_page import PlaybackPage
    from test_twophoton_engine import make
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    (tmp_path / "two").mkdir()
    for f in series[0].parent.glob("S1-T1*"):  # two channels
        for channel in ("ch525", "ch610"):
            (tmp_path / "two" / f.name.replace("ch525", channel)).write_bytes(f.read_bytes())
    e = TwoPhotonEngine(make(tmp_path))
    e.cfg["cells"]["network"] = ""  # the activity is enough here

    def pump(done, seconds=90):
        end = time.time() + seconds
        while not done():
            assert time.time() < end, (page.trace_status.text(), page.hint.text(), page.chosen, page.alone)
            app.processEvents()
            time.sleep(0.01)

    def mouse(way, x, y, k=0):
        """With real clicks at this place of the image."""
        app.processEvents()
        view = page.panels[k].glw
        at = view.mapFromScene(page.panels[k].vb.mapViewToScene(QtCore.QPointF(x, y)))
        for part in way:
            part(view.viewport(), QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, at)
            app.processEvents()
        QtTest.QTest.qWait(app.doubleClickInterval() + 50)  # so that the next one is no double click
    once = (QtTest.QTest.mouseClick,)
    twice = (*once, QtTest.QTest.mouseDClick, QtTest.QTest.mouseRelease)  # as the hand does it
    page = PlaybackPage(e)
    try:
        page.resize(1400, 900)
        page.show()
        page.open(str(tmp_path / "two" / "S1-T1_ch525.bin"))
        pump(lambda: page._rec is not None and len(page._frames) == 2)
        assert not page.picture_btn.isVisible() and not page.outlines_btn.isEnabled()
        page.cells_btn.click()
        w = page.cells_window
        w.channel.setCurrentIndex(1)
        w.find_btn.click()
        w.channel.setCurrentIndex(0)
        pump(lambda: w.job.state == "idle" and not w.follows_later and w.job.result is not None)
        # the image comes with the cells, in the channel that was searched
        first, second = page.panels
        channel, image, words = page.picture
        assert channel == 1 and page.picture_btn.isVisible() and page.picture_btn.isChecked() and "maximum" in words
        assert image.dtype == np.uint8 and image.shape == series[1].shape and image.min() == 0 and image.max() == 255
        assert second._frame is image and second.kind == "bytes" and second.followed is None and first._frame is page._frames[0] and first.kind == "int16"
        pump(lambda: second.info.text() == words)
        assert all(item.transform().isIdentity() for item, _ in second._following if not hasattr(item, "beside"))
        n = len(page.regions)
        assert n > 2 and len(second.overlays) == 2 * n
        # with and without outlines
        page.outlines_btn.click()
        assert not first.overlays and not second.overlays and len(page.regions) == n and "hidden" in page.hint.text()
        assert page.outlines_btn.text() == "Show outlines" and page.picture_btn.text() == "Hide ROI image"
        mouse(once, page.regions[1].x, page.regions[1].y, 1)
        assert page.chosen is None
        page.outlines_btn.click()
        assert len(second.overlays) == 2 * n
        # a click selects, a double click plots it alone, another one brings all back
        a, b = page.regions[:2]
        plotted = lambda: {k[1] for k in page.curves}  # noqa: E731
        mouse(once, a.x, a.y, 1)
        assert page.chosen == 0 and not page.alone and plotted() == set(range(n)) and "double click" in page.hint.text()
        mouse(twice, b.x, b.y, 1)
        assert page.chosen == 1 and page.alone and plotted() == {1}
        pump(lambda: f"Only {b.name} is plotted" in page.trace_status.text())
        mouse(once, a.x, a.y, 1)
        assert page.chosen == 0 and plotted() == {0}
        mouse(twice, b.x, b.y, 1)
        assert plotted() == {1}
        corners = page.regions[1].corners
        mouse(twice, b.x, b.y, 1)
        assert plotted() == set(range(n)) and page.chosen is None and page.regions[1].corners == corners
        mouse(twice, a.x, a.y, 1)
        assert plotted() == {0}
        page.outlines_btn.click()
        QtTest.QTest.keyClick(second.glw, QtCore.Qt.Key.Key_Delete)  # not what nobody sees
        assert not page.delete_btn.isEnabled() and len(page.regions) == n and plotted() == {0}
        page.outlines_btn.click()
        mouse(once, 1, 1, 1)
        assert page.chosen is None and plotted() == set(range(n))
        # nor does a double click on an edge add a corner to it
        (x0, y0), (x1, y1) = max(zip(b.corners, (*b.corners[1:], b.corners[0])), key=lambda ends: np.hypot(*np.subtract(*ends)))
        page._select(1)
        app.processEvents()
        item = second.overlays[2]
        segment = item.segments[0]
        for double, more in (True, 0), (False, 1):
            before = len(item.handles)
            item.segmentClicked(segment, SimpleNamespace(double=lambda double=double: double, pos=lambda: segment.mapFromParent((x0 + x1) / 2, (y0 + y1) / 2)))
            assert len(item.handles) == before + more
        app.processEvents()
        # it is deleted, also on the frames of the recording, where it goes with the animal
        page._go(page._snap(900), by_hand=True)
        assert not page.picture_btn.isChecked()
        pump(lambda: second.followed == page._index and second.kind == "int16")
        down, across = a.beside(page._index)
        mouse(once, a.x + across, a.y + down, 1)
        assert page.chosen == 0
        QtTest.QTest.keyClick(second.glw, QtCore.Qt.Key.Key_Delete)
        assert len(page.regions) == n - 1 and a.name not in [r.name for r in page.regions]
        page._toggle_play()
        page._pause()
        page.picture_btn.click()
        assert second._frame is image
        page._toggle_play()  # whoever plays wants to see frames
        assert not page.picture_btn.isChecked() and second._frame is page._frames[1]
        page._cells_found(page.regions)  # and goes on seeing them
        assert not page.picture_btn.isChecked() and page.picture_btn.isVisible()
        page._pause()
        page.picture_btn.click()
        page.show_images.setCurrentIndex(1)
        assert not page.picture_btn.isChecked()
        page.picture_btn.click()
        page.average.setValue(5)
        assert not page.picture_btn.isChecked()
        pump(lambda: "mean of frames" in page._frame_text.get(1, ""))
        page.open(str(series[0]))  # another recording
        pump(lambda: page._rec is not None and len(page._rec.movies) == 1 and page._frames)
        assert not page.picture_btn.isVisible() and page.picture is None and not page.picture_btn.isChecked()
    finally:
        page.close()
        e.shutdown()


def test_the_window_is_not_loaded_while_something_is_recorded(series, tmp_path):
    """That takes a moment, in which the thread of the program's window would not look after the devices."""
    pytest.importorskip("onnxruntime")
    from PySide6 import QtWidgets

    from pyris.engine.twophoton.engine import TwoPhotonEngine
    from pyris.gui.playback_page import CELLS, PlaybackPage
    from test_twophoton_engine import make
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    e, records = TwoPhotonEngine(make(tmp_path)), [True]
    e.cfg["cells"].update(network=str(NETWORK), auto=True)
    e.player.gentle = lambda: records[0]
    page = PlaybackPage(e)

    def pump(done, seconds=30):
        end = time.time() + seconds
        while not done():
            assert time.time() < end, page.cells_btn.text()
            app.processEvents()
            time.sleep(0.01)
    try:
        page.resize(1200, 800)
        page.show()
        page.open(str(series[0]))
        pump(lambda: page._rec is not None and not page.cells_btn.isEnabled())
        assert page.cells_window is None and page.cells_btn.text() == "Auto ROIs: waits" and "nothing is recorded" in page.cells_btn.toolTip()
        page._find_cells(None)  # something else was opened
        assert not page._cells_later
        page._find_cells(page._rec)
        assert page._cells_later
        records[0] = False  # it goes on by itself
        pump(lambda: page.cells_window is not None)
        assert page.cells_btn.isEnabled() and "network" in page.cells_btn.toolTip() and page.cells_window.job.state == "working" and not page._cells_later
        page.cells_window.job.stop()
        page.cells_window._say()
        assert page.cells_btn.text() == CELLS
    finally:
        page.close()
        e.shutdown()


def test_networks_are_compared_by_what_is_found_again(series, tmp_path):
    pytest.importorskip("onnxruntime")
    sys.path.insert(0, str(Path(__file__).parents[1] / "tools" / "cellpose"))
    try:
        import compare
    finally:
        sys.path.pop(0)
    path, labels, *_ = series
    other, *_ = recording(tmp_path / "other", frames=60, name="S1-T8", seed=9)
    compare.images(tmp_path / "out", [path, other])
    with np.load(tmp_path / "out" / f"{path.stem}_layer0.npz") as f:  # the same place in another recording, which is moved a little
        same = {k: np.roll(f[k], (5, -9), (0, 1)) if f[k].ndim == 2 else f[k] for k in f if k != "shifts"}
    np.savez(tmp_path / "out" / "S1-T3_layer0.npz", **same)
    row, = compare.networks(tmp_path / "out", [NETWORK], [24.0], ["both"], ["round"], 0.5, "")
    assert row["again"] > 0.7 and row["cells_per_layer"] > 5
    assert row["chance"] < 0.2
    assert compare.again(labels, np.roll(labels, (5, -9), (0, 1)), (-5, 9)) == 1 and compare.again(labels, 0 * labels, (0, 0)) == 0


def test_lines_are_closer_together_if_the_galvo_moved_less(tmp_path):
    path = tmp_path / "S1-T1_ch525.bin"
    w = BinWriter(path, (40, 75))
    w.write(np.zeros((40, 75), np.int16))
    w.close()
    for volts, times in ("3.5", 1), ("3.0", 3.5 / 3), ("0", 1), ("?", 1):
        path.with_suffix(".ini").write_text(f'CRS.FrameGalvoAmp = "{volts}"\n')
        assert open_movie(path).aspect == pytest.approx(40 / 75 * times)
    path.with_suffix(".ini").write_text('CRS.FrameGalvoAmp = "3.0"\npyris.full_width = "750"\npyris.full_height = "400"\n')
    assert open_movie(path).aspect == pytest.approx(400 / 750)  # said by the file


def test_where_the_stage_was_says_what_is_the_same_place(series):
    sys.path.insert(0, str(Path(__file__).parents[1] / "tools" / "cellpose"))
    try:
        import compare
    finally:
        sys.path.pop(0)

    class Movie:
        info = {"stage.x.get": "120.5", "stage.y.get": "-3", "stage.finez.get": "20", "stage.coarsez.get": "100", "stage.name": "MCM", "pyris.stage_x_um": "nothing"}
    assert compare.stage_of(Movie) == {"x": 120.5, "y": -3.0, "z": 120.0}
    path, *_ = series
    mean = cellimages.read(open_movie(path)).mean
    here, noise = {"mean": mean, "layer": 0}, np.random.default_rng(1).normal(0, 0.5 * mean.std(), mean.shape)
    other = {"mean": mean[::-1, ::-1], "layer": 0}
    data = {"a": {**here, "stage": {"x": 0.0, "z": 5.0}}, "b": {**here, "mean": mean + noise, "stage": {"x": 400.0, "z": 9.0}}, "c": {**here, "stage": {}},
            "d": {**other, "stage": {"x": 0.0, "z": 30.0}}, "e": {**other, "layer": 1, "stage": {"x": 0.0, "z": 30.0}}}
    assert [(a, b) for a, b, *_ in compare.pairs(data)] == [("a", "b"), ("a", "c"), ("b", "c")]  # alike, also after the animal was put back
    dim = {k: {"mean": np.random.default_rng(k).normal(0, 1, mean.shape) + 0.4 * (mean - mean.mean()) / mean.std(), "layer": 0, "stage": {"x": x}} for k, x in ((1, 0.0), (2, 5.0), (3, 50.0))}
    assert [(a, b) for a, b, *_ in compare.pairs(dim)] == [(1, 2)]  # hardly alike, but the stage was there


@pytest.mark.parametrize("tool", sorted(p.name for p in (Path(__file__).parents[1] / "tools" / "cellpose").glob("*.py")))
def test_the_tools_start(tool):
    """Those that train are not run here: at least their words and choices are right."""
    out = subprocess.run([sys.executable, str(Path(__file__).parents[1] / "tools" / "cellpose" / tool), "--help"], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0 and "usage" in out.stdout, out.stderr


def test_cells_that_only_one_network_finds_are_shown_without_saying_which(tmp_path):
    folder = Path(__file__).parents[1] / "tools" / "cellpose"
    sys.path.insert(0, str(folder))
    try:
        import blind
    finally:
        sys.path.pop(0)
    questions(tmp_path / "labels" / "rig", many=2)
    old, new, names = {}, {}, ("rig/q0", "rig/q1")
    for k, name in enumerate(names):
        labels = drawn(seed=20 + k)
        old[name], new[name] = np.where(labels == 3, 0, labels), np.where(labels == 5, 0, labels)
    (tmp_path / "new").mkdir()
    np.savez(tmp_path / "new" / blind.FOUND, **{f"old {k}": v for k, v in old.items()}, **{f"new {k}": v for k, v in new.items()})
    total = blind.sheets(tmp_path / "labels", tmp_path / "new", tmp_path / "sheets", 12)
    assert [v["alone"] for v in total.values()] == [2, 2]
    key = json.loads((tmp_path / "sheets" / "key.json").read_text())
    assert sorted((v["network"], v["image"], v["number"]) for v in key.values()) == [("new", n, 3) for n in names] + [("old", n, 5) for n in names]
    assert (tmp_path / "sheets" / "sheet1.png").read_bytes().startswith(b"\x89PNG") and not (tmp_path / "sheets" / "sheet2.png").exists()
    e = blind.read(tmp_path / "labels")[0][0]
    panels = blind.shown(e, new["rig/q0"], 3)
    assert panels.shape == (blind.PANEL, 4 * blind.PANEL, 3)
    middle, side = panels[blind.PANEL // 2 - 5:blind.PANEL // 2 + 5, blind.PANEL // 2 - 5:blind.PANEL // 2 + 5], panels[:10, :10]
    assert middle.mean() > side.mean() + 50 and (panels[:, 3 * blind.PANEL:] == blind.COLOURS[0]).all(-1).sum() > 50


def test_first_labels_are_looked_through(tmp_path):
    folder = Path(__file__).parents[1] / "tools" / "cellpose"
    sys.path.insert(0, str(folder))
    try:
        import review
    finally:
        sys.path.pop(0)
    labels, one = drawn(seed=20), tmp_path / "labels" / "rig"
    questions(one, many=1, setup="rig")
    (one / "q0.someone.npz").unlink()
    with np.load(one / "q0.npz") as q:
        np.savez(one / "q0.npz", marks=labels, **{k: q[k] for k in q.files})
    n = int(labels.max())
    said = np.where(np.arange(1, n + 1) <= n - 3, 1, -2)  # the last three are doubtful
    np.savez(one / "q0.program.npz", marks=np.where(labels <= n - 3, labels, 0), left_out=labels > n - 3, said=said, whole=True, by="program")
    assert review.sheets(tmp_path / "labels", tmp_path / "sheets", 10, "doubtful") == {"rig": {"all": 3, "shown": 3}}
    key = json.loads((tmp_path / "sheets" / "key.json").read_text())
    assert sorted(v["mark"] for v in key.values()) == [n - 2, n - 1, n] and (tmp_path / "sheets" / "sheet1.png").is_file()
    (tmp_path / "sheets" / "answers.txt").write_text("1 y\n2 n\n\n3 ?\n")
    assert review.take(tmp_path / "labels", tmp_path / "sheets", "me") == {"y": 1, "n": 1, "?": 1}
    yes, no, open_ = (key[k]["mark"] for k in "123")
    e, = review.read(tmp_path / "labels")[0]
    assert set(np.unique(e.marks)) == {0, *range(1, n - 2), yes} and set(np.unique(labels[e.left_out])) == {open_} and not e.left_out[labels == no].any()
    assert sorted(p.name for p in one.iterdir()) == ["q0.npz", "q0.program.npz"]


# ---------------------------------------------------------------------- training with labels
@pytest.fixture
def training():
    """Needs Cellpose 3, which pyRIS itself does not: this is tested where networks are trained."""
    for name in ("torch", "cellpose", "onnx", "onnxruntime"):
        pytest.importorskip(name)
    sys.path.insert(0, str(Path(__file__).parents[1] / "tools" / "cellpose"))
    import training
    yield training
    sys.path.pop(0)


def questions(folder, many=6, whole=True, setup=""):
    folder.mkdir(parents=True, exist_ok=True)
    for k in range(many):
        labels = drawn(seed=20 + k)
        rng = np.random.default_rng(k)
        mean, activity = (ndimage.gaussian_filter((labels > 0) * a + 0.3, 0.7) + rng.normal(0, 0.05, labels.shape) for a in (0.7, 0.4))
        np.savez(folder / f"q{k}.npz", image=np.stack([mean, mean, activity]).astype(np.float32), kinds=["mean", "max", "activity"], um=UM, recording=f"r{k}", setup=setup)
        np.savez(folder / f"q{k}.someone.npz", marks=labels, whole=whole, left_out=np.zeros(labels.shape, bool))


def test_labels_are_read_and_compared(training, tmp_path):
    questions(tmp_path)
    labels = drawn(seed=20)
    other = np.where(labels == 1, 0, labels)
    np.savez(tmp_path / "q0.another.npz", marks=other, whole=True, left_out=np.zeros(labels.shape, bool))
    np.savez(tmp_path / "q9.npz", image=np.zeros((1, 8, 8), np.float32), kinds=["mean"], um=UM, recording="r9")  # nobody has answered it
    os.utime(tmp_path / "q0.someone.npz", (1, 1))
    examples, agree = training.read(tmp_path)
    assert len(examples) == 6 and len(agree) == 1 and 0.9 < agree[0] < 1 and 1 not in examples[0].marks
    assert all(10.5 < e.diameter < 13.5 for e in examples)
    n = labels.max()
    e = examples[1]
    e.mean[e.marks == 1] = e.mean[e.marks == 0].mean()  # one that only the activity shows
    pair = training._prepared(e, 30.0, "each")
    assert np.array_equal(np.unique(e.marks[training._hidden(e, "mean")]), [1]) and not training._hidden(e, "activity").any()
    assert len(pair) == 2 and (pair[0][1][0] == training.UNKNOWN).any() and not (pair[1][1][0] == training.UNKNOWN).any()
    left_out = labels == 2
    assert training.compared(np.where(labels == 1, 0, labels), labels, left_out) == {
        "right": n - 2, "missed": 1, "wrong": 0, "f1": pytest.approx(2 * (n - 2) / (2 * (n - 2) + 1)), "overlap": 1}
    assert training.compared(np.where(labels == 2, 0, labels), labels, left_out)["f1"] == 1
    names = [f"r{k}" for k in range(40)]
    apart = training.kept_apart(names)
    assert 2 <= len(apart) <= 16 and apart == training.kept_apart(names[::-1]) and apart & set(names[:30]) <= training.kept_apart(names[:30]) | {"r0"}
    with pytest.raises(ValueError, match="at least two"):
        training.kept_apart(["r1", "r1"])
    for k, e in enumerate(examples):
        e.setup = "rig4" if k < 2 else "rig2"
    assert len(training.apart_of(examples) & {"r0", "r1"}) == 1 and training.apart_of(examples) - {"r0", "r1"}
    assert len(training.apart_of([examples[0], examples[2]])) == 1  # one place of each setup


def test_outlines_are_learned_as_people_put_them_right_or_as_they_were(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(Path(__file__).parents[1] / "tools" / "cellpose")
    import training

    from pyris.engine.quests import files
    from pyris.engine.quests.play import MARK, YES, Play
    labels = drawn(seed=20)
    n, image = labels.max(), ndimage.gaussian_filter((labels > 0) * 1.0, 0.7).astype(np.float32)
    places = [(0, *at) for at in ndimage.center_of_mass(labels > 0, labels, range(1, n))]  # the last one was not proposed
    q = files.Question("cells", "rig", "r0", np.stack([image] * 3), ("mean", "max", "activity"), UM, UM[1] / UM[0], marks=np.where(labels < n, labels, 0).astype(np.uint16),
                       places=np.array(places, np.float32), name="r0-0001")
    play = Play(q)
    play.shift(2, 1), play.say(YES), play.resize(2)
    while play.stage == MARK:
        play.say(YES)
    play.click(0, *ndimage.center_of_mass(labels == n)), play.say(YES)
    files.write_answer(tmp_path, q, a := play.answer("someone"))
    (theirs,), (before,) = training.read(tmp_path)[0], training.read(tmp_path, corrected=False)[0]
    assert np.array_equal(theirs.marks, a.marks) and a.how.astype(bool).tolist() == [True, True, *[False] * (n - 3), True]
    assert np.array_equal(before.marks == 1, labels == 1) and np.array_equal(before.marks == 2, labels == 2) and np.array_equal(before.marks == n, a.marks == n)
    r = training.compared(before.marks, theirs.marks, theirs.left_out)
    assert r["f1"] == 1 and 0.8 < r["overlap"] < 0.99


def test_what_searches_agree_on_becomes_a_label(series, tmp_path):
    pytest.importorskip("onnxruntime")
    sys.path.insert(0, str(Path(__file__).parents[1] / "tools" / "cellpose"))
    try:
        import firstlabels
    finally:
        sys.path.pop(0)
    path, labels, *_ = series
    firstlabels.search(tmp_path / "found", [path], [(NETWORK, 12.0 / UM[1])], 12.0 / UM[1], 0.5)
    with np.load(tmp_path / "found" / f"{path.stem}_layer0.npz") as f:
        assert list(f["searches"]) == ["by_cells_small_mean", "by_cells_small_activity", "by_cells_small_max", "by_time"] and len(f["by"]) == f["labels"].max() == len(f["steady"])
        d = {k: f[k] for k in f.files}
    n = int(firstlabels.judged(d, firstlabels.votes(d["by"], d["searches"]))[0].sum())
    firstlabels.write(tmp_path / "found", tmp_path / "labels", "rig0-2p")
    question, answer = sorted((tmp_path / "labels" / "rig0-2p").iterdir(), key=lambda p: len(p.name))
    assert (question.name, answer.name) == (f"{path.stem}__000.npz", f"{path.stem}__000.program.npz")
    with np.load(question) as q, np.load(answer) as a:
        assert q["image"].shape == (3, 117, 200) and list(q["kinds"]) == ["max", "mean", "activity"] and str(q["place"]) == path.stem
        assert a["marks"].max() == n >= 8 and (a["said"] == 1).sum() == n and len(a["said"]) == len(q["places"]) == len(q["sure"]) == q["marks"].max()
        assert a["whole"] and not (a["left_out"] & (a["marks"] > 0)).any() and (q["sure"][:n] >= 0.5).all()
    firstlabels.write(tmp_path / "found", tmp_path / "animals", "rig0-2p", {path.stem: "mouse 7", "of another folder": "mouse 8"})
    with np.load(tmp_path / "animals" / "rig0-2p" / question.name) as q:
        assert str(q["place"]) == "mouse 7" and str(q["recording"]) == path.stem
    # one network in the two images of what is active is one vote; what is small and only there is a bouton
    searches = ["by_a_mean", "by_a_activity", "by_a_max", "by_b_c_mean", "by_time"]
    by = np.array([[1, 1, 0, 0, 0], [0, 1, 1, 0, 0], [0, 1, 1, 0, 0], [0, 1, 0, 0, 1], [1, 0, 0, 1, 0], [0, 0, 0, 0, 1], *[[1, 1, 1, 1, 1]] * 5], bool)
    assert firstlabels.votes(by, searches).sum(1).tolist() == [2, 1, 1, 2, 2, 1, *[4] * 5]
    marks = np.zeros((20, 200), np.int32)
    for k in range(len(by)):
        marks[2:12, 15 * k:15 * k + (3 if k == 2 else 10)] = k + 1
    one = {"by": by, "searches": searches, "labels": marks}
    cell, nothing = firstlabels.judged(one, firstlabels.votes(by, searches))
    assert cell.tolist() == [k >= 6 or k == 4 for k in range(11)] and nothing.tolist() == [k == 2 for k in range(11)]  # 4: both networks in the mean
    alone = {**one, "by": by[:, [0, 1, 2, 4]], "searches": ["by_a_mean", "by_a_activity", "by_a_max", "by_time"]}  # with a single network two votes do
    assert firstlabels.judged(alone, firstlabels.votes(alone["by"], alone["searches"]))[0].tolist() == [k >= 6 or k in (0, 3) for k in range(11)]
    # in another recording of the same place, the mean shows the second one too
    other = {"by": by[:1] & [[1, 0, 0, 0, 0]], "searches": searches, "labels": np.where(marks == 2, 1, 0)}
    assert firstlabels.same_cells(marks, np.roll(other["labels"], 5, 1), (0, -5)) == [(2, 1)]
    image = ndimage.gaussian_filter(np.random.default_rng(0).normal(size=(120, 200)), 2)
    both = {k: {**v, "mean": image, "layer": 0, "stage": {"x": 1.0}, "labels": np.pad(v["labels"], ((0, 100), (0, 0)))} for k, v in (("a", one), ("b", other))}
    more = firstlabels.elsewhere(both)
    assert more["a"].sum(1).tolist() == [2, 2, 1, 2, 2, 1, *[4] * 5] and more["b"].sum(1).tolist() == [2]


def test_no_setup_and_no_place_is_learned_from_alone(training):
    whose = [("rig2", "a")] * 81 + [("rig2", "b")] * 9 + [("rig2", "c")] * 10 + [("rig4", "a")] * 4
    shares = training._shares(whose)
    assert np.isclose(shares.sum(), 1) and np.isclose(shares[100:].sum(), 2 / 12) and np.isclose(shares[:81].sum() / shares[81:90].sum(), 3)


def test_people_know_better_than_the_program(training, tmp_path):
    questions(tmp_path, 2)
    labels = drawn(seed=20)
    for k in range(2):
        np.savez(tmp_path / f"q{k}.program.npz", marks=np.where(labels == 1, 1, 0), whole=True, left_out=labels > 1)  # newer than what a person said
    (tmp_path / "q1.someone.npz").unlink()
    (first, second), agree = training.read(tmp_path)
    assert first.marks.max() == labels.max() and second.marks.max() == 1 and agree == []


def test_a_network_is_trained_further(training, tmp_path):
    (tmp_path / "labels").mkdir()
    questions(tmp_path / "labels")
    said = []
    result = training.train(tmp_path / "labels", NETWORK, tmp_path / "new", lambda *a: said.append(a), epochs=3)
    assert (tmp_path / "new" / "network.onnx").is_file() and (tmp_path / "new" / "network.pth").is_file() and len(said) == 4
    assert result["images"] == 3 * (6 - result["images_apart"]) and 0 <= result["new"]["f1"] <= 1 and result["old"]["f1"] > 0.7, result  # three images of each
    assert result["new"]["setups"][""]["right"] == result["new"]["right"]
    with np.load(tmp_path / "new" / training.FOUND) as found:
        assert len(found.files) == 2 * result["images_apart"]
    cells.Network(tmp_path / "new" / "network.onnx")
    assert training.train(tmp_path / "labels", NETWORK, tmp_path / "none", lambda *a: a[0] < 1, epochs=3) is None and not (tmp_path / "none").exists()
    with pytest.raises(ValueError, match="no labels of r9.* some of r0, r1"):
        training.train(tmp_path / "labels", NETWORK, tmp_path / "none", apart={"r9"})


def test_the_newest_network_of_quests_is_used_by_itself(series, tmp_path, own_quests):
    pytest.importorskip("onnxruntime")
    from PySide6 import QtWidgets

    from pyris.engine.quests import networks
    from pyris.engine.twophoton.engine import TwoPhotonEngine
    from pyris.gui.playback_page import PlaybackPage
    from test_twophoton_engine import make
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    path, labels, *_ = series
    e = TwoPhotonEngine(make(tmp_path))
    assert e.cfg["cells"]["network"] == "" and not e.cfg["cells"]["auto"]  # raw data first: nothing is looked for until somebody asks
    e.cfg["cells"]["auto"] = True
    networks.put(own_quests / "shared", "cells", NETWORK, {})
    page = PlaybackPage(e)

    def pump(done, seconds=90):
        end = time.time() + seconds
        while not done():
            assert time.time() < end, page.cells_window and page.cells_window.status.text()
            app.processEvents()
            time.sleep(0.01)
    try:
        page.show()
        pump(lambda: not page.newest_cells.looks and page.newest_cells.file)
        assert page.newest_cells.file.parent == own_quests / "copies" / "cells"
        page.open(str(path))
        pump(lambda: page._rec is not None and page.cells_window is not None and page.cells_window._told is not None)
        w = page.cells_window
        assert not w.isVisible() and w.job.plan.network == str(page.newest_cells.file) and w.network.text() == "" and "newest" in w.network.placeholderText()
        assert len(page.regions) >= 0.6 * labels.max()
    finally:
        page.close()
        e.shutdown()


def test_each_place_is_once_new_to_the_network(training, tmp_path):
    questions(tmp_path / "labels" / "rig", many=3, setup="rig")
    result = training.in_turn(tmp_path / "labels", NETWORK, tmp_path / "new", 2, epochs=1)
    apart = [set(turn["recordings_apart"]) for turn in result["turns"]]
    assert sorted(len(a) for a in apart) == [1, 2] and set.union(*apart) == {"rig/r0", "rig/r1", "rig/r2"} and result["recordings_apart"] == []
    assert result["images"] == 9 and result["images_apart"] == 3 and result["old"]["f1"] > 0.7 and (tmp_path / "new" / "network.pth").is_file()
    assert result["old"]["right"] == sum(turn["old"]["right"] for turn in result["turns"])
    with np.load(tmp_path / "new" / training.FOUND) as found:
        assert sorted(found.files) == sorted(f"{which} rig/q{k}" for which in ("old", "new") for k in range(3))
    assert [p.name for p in tmp_path.iterdir() if p.name[0] == "."] == []
