"""Cells of a two-photon time series: its images, the way from a network to cells, the process, the window in the data viewer, and training. The recordings are
made up, and the network of the tests (tests/data/cells_small.onnx) was trained with such drawings only: it says nothing about real images."""

import os
import sys
import time
from pathlib import Path

import numpy as np
import pytest
from scipy import ndimage

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyris.engine.playback import Region, open_movie
from pyris.engine.twophoton import cellimages, celljob, cells
from pyris.engine.twophoton.binfile import BinWriter, write_ini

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


def recording(folder, frames=1200, shake=6, seed=2, name="S1-T1", um=True):
    """(file, labels, which cells are dim at rest). Each frame is moved by whole pixels; a third of the cells is silent, a third dim until it is active."""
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
    way = np.round(shake * np.stack([np.sin(np.arange(frames) / 90), np.cos(np.arange(frames) / 61)], 1)).astype(int)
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
    dy, dx = np.round(np.median(found.shifts + way, 0)).astype(int)
    truth = np.roll(labels, (dy, dx), (0, 1))
    inside = (slice(10, -10), slice(10, -10))
    activity, mean = found.activity[inside], found.mean[inside]
    assert activity[dim[truth[inside]]].mean() > 0.3 > 0.15 > activity[truth[inside] == 0].mean()
    assert mean[(truth[inside] > 0) & ~dim[truth[inside]]].mean() > 1.5 * mean[truth[inside] == 0].mean()
    assert (found.highest >= found.mean - 1e-3).mean() > 0.99
    assert path.read_bytes() == before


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
    truth = np.roll(labels, tuple(np.round(np.median(images.shifts + way, 0)).astype(int)), (0, 1))
    right = {}
    for picture in cells.PICTURES:
        found = cells.find(images.mean, images.activity, UM, cells.Network(NETWORK, 1), cells.Settings(picture=picture))
        right[picture], wrong = score(found.labels, truth)
        assert wrong <= 1 or picture in ("activity", "each")
    assert right["both"] >= 0.75 * labels.max() and right["both"] >= right["activity"], right


def test_cells_of_two_images_are_joined():
    labels = drawn((200, 300), (0.4, 0.4), seed=5)
    n = labels.max()
    one, two = np.where(labels > n // 2, 0, labels), np.roll(np.where(labels == 1, 0, labels), 3, 1)  # most of the first are in the second too
    raw = np.stack([given(np.unique(a, return_inverse=True)[1].reshape(a.shape).astype(np.int32)) for a in (one, two)])
    found = cells.cells_in(raw, labels.shape, (0.4, 0.4))
    assert score(found.labels, labels) == (n, 0) and len(found.certain) == n and np.array_equal(np.unique(found.labels), np.arange(n + 1))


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
    plan = celljob.Plan(str(path), "", str(NETWORK), UM)
    try:
        job.start(plan)
        assert job.state == "waits" and job._process is None
        records[0] = False
        until(job, lambda: job.about is not None)
        process, records[0] = job._process, True  # a recording begins while the network is asked
        job.poll()
        assert job.state == "waits" and not process.is_alive() and job._process is None
        images = (job.folder / "images.npz").stat().st_mtime_ns
        records[0] = False
        until(job, lambda: job.state == "idle")
        assert job.error == "" and len(job.result["outlines"]) >= 0.6 * labels.max()
        assert (job.folder / "images.npz").stat().st_mtime_ns == images  # what was finished is not done again
        network = (job.folder / "network.npy").stat().st_mtime_ns
        many = len(job.result["outlines"])
        job.start(celljob.Plan(str(path), "", str(NETWORK), UM, settings=cells.Settings(likely=0.95)))
        until(job, lambda: job.state == "idle")
        assert (job.folder / "network.npy").stat().st_mtime_ns == network and len(job.result["outlines"]) <= many
        job.start(celljob.Plan(str(path), "", str(NETWORK.with_name("nothing.onnx")), UM))
        until(job, lambda: job.state == "idle")
        assert job.error and job.result is None
        folder = job.folder
    finally:
        job.close()
    assert not folder.exists() and {p.name: p.stat().st_mtime_ns for p in path.parent.iterdir()} == before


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
        w.find_btn.click()
        assert w.job.state == "idle" and "Choose a network" in w.status.text()
        w.network.setText(str(NETWORK))
        assert e.cfg["cells"]["network"] == str(NETWORK)
        w.find_btn.click()
        assert w.stop_btn.isEnabled() and not w.find_btn.isEnabled()
        pump(lambda: w.job.state == "idle" and len(page.regions) > 1)
        n = len(w.job.result["outlines"])
        assert n >= 0.6 * labels.max() and [r.name for r in page.regions] == ["R1", *(f"C{k}" for k in range(1, n + 1))]
        assert f"{n} cells" in w.status.text() and page._next_name() == "R2" and "movement of the animal" in w.words.text()
        w.likely.setValue(0.9)
        w.find_btn.click()
        pump(lambda: w.job.state == "idle" and w._told is w.job.result is not None)
        assert [r.name for r in page.regions if r.name[0] == "R"] == ["R1"] and len({r.name for r in page.regions}) == len(page.regions)
        free, e.player.busy = e.player.busy, lambda: True  # a recording has started
        w.find_btn.click()
        app.processEvents()
        assert w.job.state == "waits" and w.job._process is None and "being recorded" in w.status.text()
        w.stop_btn.click()
        e.player.busy = free
        w.likely.setValue(0.5)
        w.close()
        # by itself, with the window closed
        page.open(str(plain))
        pump(lambda: page._rec is not None)
        assert w.diameter.suffix() == " pixels" and w.diameter.value() == 20 and w._rec is page._rec
        assert [r.name for r in page.regions] == ["R1"] and w.job.state == "working" and page.cells_btn.text().startswith("Auto ROIs: ")
        page.open(str(path))  # what was being looked for is given up
        assert w.job.state == "idle" and w._rec is None
        pump(lambda: len(page.regions) > 1)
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
    assert compare.again(labels, np.roll(labels, (5, -9), (0, 1)), (-5, 9)) == 1 and compare.again(labels, 0 * labels, (0, 0)) == 0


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


def questions(folder, many=6, whole=True):
    for k in range(many):
        labels = drawn(seed=20 + k)
        rng = np.random.default_rng(k)
        mean, activity = (ndimage.gaussian_filter((labels > 0) * a + 0.3, 0.7) + rng.normal(0, 0.05, labels.shape) for a in (0.7, 0.4))
        np.savez(folder / f"q{k}.npz", image=np.stack([mean, mean, activity]).astype(np.float32), kinds=["mean", "max", "activity"], um=UM, recording=f"r{k}")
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
    pair = training._prepared_all(e, 30.0, "each")
    assert np.array_equal(np.unique(e.marks[training._hidden(e, "mean")]), [1]) and not training._hidden(e, "activity").any()
    assert len(pair) == 2 and (pair[0][1][0] == training.UNKNOWN).any() and not (pair[1][1][0] == training.UNKNOWN).any()
    left_out = labels == 2
    assert training.compared(np.where(labels == 1, 0, labels), labels, left_out) == {
        "right": n - 2, "missed": 1, "wrong": 0, "f1": pytest.approx(2 * (n - 2) / (2 * (n - 2) + 1))}
    assert training.compared(np.where(labels == 2, 0, labels), labels, left_out)["f1"] == 1
    names = [f"r{k}" for k in range(40)]
    apart = training.kept_apart(names)
    assert 2 <= len(apart) <= 16 and apart == training.kept_apart(names[::-1]) and apart & set(names[:30]) <= training.kept_apart(names[:30]) | {"r0"}
    with pytest.raises(ValueError, match="at least two"):
        training.kept_apart(["r1", "r1"])


def test_a_network_is_trained_further(training, tmp_path):
    (tmp_path / "labels").mkdir()
    questions(tmp_path / "labels")
    said = []
    result = training.train(tmp_path / "labels", NETWORK, tmp_path / "new", lambda *a: said.append(a), epochs=3)
    assert (tmp_path / "new" / "network.onnx").is_file() and (tmp_path / "new" / "network.pth").is_file() and len(said) == 4
    assert result["images"] + result["images_apart"] == 6 and 0 <= result["new"]["f1"] <= 1 and result["old"]["f1"] > 0.7, result
    cells.Network(tmp_path / "new" / "network.onnx")
    assert training.train(tmp_path / "labels", NETWORK, tmp_path / "none", lambda *a: a[0] < 1, epochs=3) is None and not (tmp_path / "none").exists()
