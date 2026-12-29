"""Channels of different cameras put over each other: the moves, finding them by the blood vessels, the file, the traces, and the window."""

import time

import numpy as np
import pytest

from pyris.engine import coregister as c
from pyris.engine.playback import Player, Recording, Region
from pyris.engine.widfile import WidWriter

SIZE = 360


def until(what, seconds=60):
    from PySide6 import QtWidgets
    end = time.monotonic() + seconds
    while not (got := what()):
        assert time.monotonic() < end
        if QtWidgets.QApplication.instance():
            QtWidgets.QApplication.processEvents()
        time.sleep(0.01)
    return got


def brain(placed=c.SAME, haze=0.0, seed=0, bright=False, noise=8.0) -> np.ndarray:
    """A brain with vessels, as a camera sees it for which a place of the first image lies at placed."""
    rng, vessels = np.random.default_rng(seed), []
    for _ in range(16):
        p, d = rng.uniform(60, 300, 2), rng.uniform(0, 2 * np.pi)
        for _ in range(70):
            d += rng.normal(0, 0.25)
            p = p + 3 * np.array([np.cos(d), np.sin(d)])
            vessels.append(complex(*p))
    y, x = np.mgrid[:SIZE, :SIZE]
    z = c.moved(x + 0.5 + 1j * (y + 0.5), c.back(placed))  # this place on the first image
    from scipy.spatial import cKDTree
    near = cKDTree(np.stack([np.real(vessels), np.imag(vessels)], 1)).query(np.stack([z.real, z.imag], -1), distance_upper_bound=40)[0]
    lines = np.exp(-np.minimum(near, 40) ** 2 / 2 / (2.2 ** 2 + haze ** 2)) * 2.2 / np.hypot(2.2, haze)
    light = 1500 / (1 + np.exp((abs(z - 180 - 180j) - 165) / 5)) * (1 + 0.4 * np.sin(z.real / (50 + 10 * seed)))
    image = 100 + light * (1 + (0.3 if bright else -0.3) * lines)
    return (image + np.random.default_rng(seed + 1).normal(0, noise, image.shape)).clip(0, 65535)


def move(degrees=0.0, by=1.0, x=0.0, y=0.0, mirrored=False) -> np.ndarray:
    """Around the middle of the image."""
    a, m = by * np.exp(1j * np.radians(degrees)), complex(SIZE / 2, SIZE / 2)
    b = m + complex(x, y) - a * (-m.conjugate() if mirrored else m)
    return np.array([a.real, a.imag, b.real, b.imag, float(mirrored)])


PLACES = np.array([100 + 100j, 260 + 100j, 100 + 260j, 260 + 260j])


def off(found, true) -> float:
    return float(np.abs(c.moved(PLACES, found) - c.moved(PLACES, true)).max())


def test_moves():
    moves = [move(20, 1.1, 5, -9), move(-70, 0.8, 3, 4, True)]
    for p in moves:
        assert np.allclose(c.moved(c.moved(PLACES, p), c.back(p)), PLACES)
        for q in moves:
            assert np.allclose(c.moved(PLACES, c.after(p, q)), c.moved(c.moved(PLACES, p), q))
    on = c.on_images(move(0, 1, 40, 0), ((100, 0, 400, 400), 200), (None, 512))  # binned by 2, from pixel 100 of the sensor
    assert complex(c.moved(10 + 20j, on)) == pytest.approx(160 + 40j)


@pytest.mark.parametrize("quarters", range(4))
@pytest.mark.parametrize("mirrored", (False, True))
def test_ways_to_look_at_it(mirrored, quarters):
    image = np.zeros((40, 60))
    image[10, 50] = 1
    seen, to = c._seen(image, mirrored, quarters)
    (y, x), = np.argwhere(seen)
    assert complex(c.moved(x + 0.5 + 1j * (y + 0.5), to)) == pytest.approx(50.5 + 10.5j)


@pytest.mark.parametrize("true, more", [(move(4, 1.03, 12, -7), {}), (move(-3, 0.98, 6, 9, True), {"haze": 3}), (move(178, 1, 5, 5), {"bright": True}), (move(92, 1, 0, 4, True), {})])
def test_it_is_found(true, more):
    found = c.find(brain(), brain(true, **more))
    assert found.good and off(found.placed, true) < 2


def test_the_last_step_is_finer():
    true = move(-3, 0.98, 6, 9, True)
    first, other = brain(), brain(true)
    beside = c.after(true, move(0.3, 1.004, 2, -1.5))
    assert off(beside, true) > 2 and off(c.finer(first, other, beside), true) < 0.5
    assert np.array_equal(c.finer(first, brain(seed=5), beside), beside)  # another brain: nothing fits, so it stays
    with pytest.raises(c.Stopped):
        c.finer(first, other, beside, stop=lambda: True)


def test_another_brain_is_not_found():
    assert not c.find(brain(), brain(seed=5)).good
    with pytest.raises(ValueError):
        c.find(brain(), np.random.default_rng(0).normal(100, 5, (SIZE, SIZE)) * 0 + 7)
    with pytest.raises(c.Stopped):
        c.find(brain(), brain(), stop=lambda: True)


def test_from_near_it_comes_to_the_place():
    true = move(-3, 0.98, 6, 9, True)
    roughly = c.after(true, move(1.5, 1.01, 8, -6))
    found = c.improve(brain(), brain(true, haze=6), roughly)
    assert found.clear and off(roughly, true) > 8 and off(found.placed, true) < 2
    assert off(c.improve(brain(), brain(seed=5), roughly).placed, roughly) < 0.2 * SIZE  # it stays near


def test_it_claims_no_better_place_if_there_is_none():
    """A few vessels always agree somewhere: with another brain, or with hardly any vessel, that is no reason to move the image."""
    true, first = move(-3, 0.98, 6, 9, True), brain()
    assert not c.improve(first, brain(seed=5), true).clear
    found = c.improve(first, brain(true), true)  # it lies right already
    assert found.clear and off(found.placed, true) < 2
    noisy = c.improve(first, brain(true, haze=14, noise=80), true)
    assert not noisy.clear or off(noisy.placed, true) < 6


def test_file(tmp_path):
    file = c.file_of(tmp_path, "S1")
    assert c.read(file) == ("", {})
    a, b = move(4, 1.03, 12, -7), move(-3, 0.98, 6, 9, True)
    c.write(file, "ch525", {"ch610": a, "ch680": b}, "by hand")
    first, channels = c.read(file)
    assert first == "ch525" and np.allclose(channels["ch610"], a, atol=1e-5)
    other = c.seen_from("ch610", first, channels)  # the first file is missing: the second one is the first now
    assert set(other) == {"ch525", "ch680"} and np.allclose(c.moved(c.moved(PLACES, a), other["ch680"]), c.moved(PLACES, b), atol=0.01)
    assert c.seen_from("ch700", first, channels) == {}
    file.write_text('{"first": "ch525", "channels": {"ch610": {"placed": [0, 0, 1, 1, 0]}}}')
    with pytest.raises(ValueError):
        c.read(file)
    c.write(file, "ch525", {})
    assert not file.exists()


@pytest.mark.parametrize("region", [Region("a", "circle", 100, 120, radius=20), Region("b", "rect", 100, 120, width=30, height=12), Region.polygon("c", [(90, 90), (130, 95), (100, 140)])])
def test_regions(region):
    placed = move(30, 1.2, 8, 3, True)
    there = region.on(placed)
    size = region.mask(SIZE, SIZE, 0)[2].sum()
    assert there.mask(SIZE, SIZE, 0)[2].sum() == pytest.approx(1.44 * size, rel=0.05) and there.name == region.name
    assert region.on(None) is region
    back = there.on(c.back(placed))
    assert (back.x, back.y) == pytest.approx((region.x, region.y), abs=0.01)


TRUE = move(-3, 1.0, 6, 9, True)


@pytest.fixture
def recorded(tmp_path, monkeypatch):
    monkeypatch.setattr(c, "LAST", tmp_path / "data" / "last.json")
    for name, image in (("ch525", brain()), ("ch610", brain(TRUE))):
        w = WidWriter(tmp_path / f"S1-T1_{name}.wid")
        for k in range(4):
            w.write((image * (1 + 0.01 * k)).astype(np.uint16))
        w.close()
    return tmp_path


def entry(folder) -> dict:
    return {"base": "S1-T1", "folder": str(folder), "channels": {n: str(folder / f"S1-T1_{n}.wid") for n in ("ch525", "ch610")}}


def test_traces_are_of_the_same_place(recorded):
    before = {p: p.read_bytes() for p in recorded.glob("*.wid")}
    player, region = Player(), Region("R1", "circle", 120, 200, radius=9)
    try:
        player.open(entry(recorded))
        until(lambda: player.recording is not None and not player.opening)
        player.set_regions([region])

        def mean(k):
            t = until(lambda: (t := player.trace(k, region)) is not None and t.done[0] and t)
            return t.values[0]
        first, apart = mean(0), mean(1)
        player.align({"ch610": TRUE})
        y0, y1, mask = region.on(TRUE).mask(SIZE, SIZE)
        assert mean(1) == pytest.approx(player.recording.movies[1].frame(0)[y0:y1][mask].mean()) and mean(0) == first
        assert abs(mean(1) - first) < 0.02 * first < abs(apart - first)
    finally:
        player.shutdown()
    c.write(c.file_of(recorded, "S1-T1"), "ch525", {"ch610": TRUE})
    assert Recording(entry(recorded)).movies[1].placed == pytest.approx(TRUE, abs=1e-5)
    c.file_of(recorded, "S1-T1").write_text("{")
    broken = Recording(entry(recorded))
    assert broken.movies[1].placed is None and any("cannot be read" in p for p in broken.problems)
    assert all(p.read_bytes() == data for p, data in before.items())


# ---------------------------------------------------------------------- the window
@pytest.fixture
def opened(recorded, tmp_path):
    from PySide6 import QtWidgets

    from pyris.engine.viewer import Viewer
    from pyris.gui.theme import wear
    from pyris.gui.viewer_window import ViewerWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    wear(app, "")
    w = ViewerWindow("Anna", Viewer("Anna", tmp_path / "viewer"))
    w.show()
    page = w.playback
    page.open(entry(recorded))
    until(lambda: page._rec is not None and page.align_btn.isVisible() and page.align_btn.isEnabled())
    yield page
    if page.align_window is not None:
        page.align_window.close()
    w.close()


def drag(window, start, now, ended=True):
    from PySide6 import QtCore
    window._drag(QtCore.QPointF(start.real, start.imag), QtCore.QPointF(now.real, now.imag), ended)


def test_aligned_by_itself_checked_and_used(opened, recorded):
    page = opened
    page._region_drawn("circle", 120, 200, 129, 200)
    page.align_btn.click()
    w = page.align_window
    until(lambda: w._images and w._work is None)
    assert "Found" in w.status._label.text() and off(w.placed[1], TRUE) < 2
    assert page._rec.movies[1].placed is None  # nothing is in use before somebody has looked at it
    w.use_btn.click()
    first, channels = c.read(c.file_of(recorded, "S1-T1"))
    assert first == "ch525" and off(channels["ch610"], TRUE) < 2 and "automatic" in c.file_of(recorded, "S1-T1").read_text()
    region = page.regions[0]
    # the second channel is shown as the first one lies: its outlines are at the same place, and there is the same place of the brain
    a, b = page.panels[0], page.panels[1]
    assert a.overlays[0].pos() == b.overlays[0].pos() and b.flipped.text() == "View aligned" and b.flipped.isVisible() and not a.flipped.isVisible()
    until(lambda: b._frame is not None)
    from PySide6 import QtCore
    z = complex(c.moved(120 + 200j, page._rec.movies[1].placed))
    there = b.img.mapToParent(QtCore.QPointF(z.real / b._step, z.imag / b._step))
    assert (there.x(), there.y()) == pytest.approx((120, 200), abs=0.01)
    # flipped together, as they lie on each other. The program knows it the next time
    assert not a.flip_btns[0].isChecked() and b.flip_btns[0].isChecked()  # the second camera saw it in a mirror, and is not shown so
    b.flip_btns[0].click()
    assert a.flip == b.flip == (True, False) and a.flip_btns[0].isChecked() and not b.flip_btns[0].isChecked()
    assert page.engine.cfg["display"]["flips"] == {"/ch525": [True, False]}
    b.flip_btns[0].click()
    page._select(None)
    page.hands._clicked(b, region.x, region.y)
    until(lambda: page.chosen is not None)
    w.remove_btn.click()
    assert not c.file_of(recorded, "S1-T1").exists() and page._rec.movies[1].placed is None
    b.flip_btns[1].click()  # each by itself again, and still out of the mirror
    assert b.flip == (True, True) and a.flip == (False, False) and not b.flipped.isVisible()
    assert "ch610" in c.last_of("")[1]  # a good place to begin with the next recording


def test_all_cameras_open_the_same_way_round(opened, recorded):
    """Nobody has aligned them, and nothing is known of the setup: pyRIS looks at the vessels while the images are shown already."""
    page = opened
    a, b = page.panels[:2]
    until(lambda: b.flip == (True, False))
    assert a.flip == (False, False) and [x.isChecked() for x in (*a.flip_btns, *b.flip_btns)] == [False, False, True, False]
    assert page._rec.movies[1].placed is None and not c.file_of(recorded, "S1-T1").exists()  # the ROIs wait for somebody who has looked at it
    a.flip_btns[1].click()  # the first one flips all
    assert a.flip == (False, True) and b.flip == (True, True)
    b.flip_btns[0].click()  # another one only itself
    assert a.flip == (False, True) and b.flip == (False, True)
    assert page.engine.cfg["display"]["flips"] == {"/ch525": [False, True], "/ch610 on ch525": [False, False]}


def test_the_search_gives_way(opened, monkeypatch):
    from pyris.engine import orientation
    page = opened
    movies = page._rec.movies
    search = orientation.Search(movies, lambda: True)
    until(lambda: search.done)
    assert search.stopped and search.found == {}


@pytest.mark.parametrize("mirrored, degrees, way", [(False, 3, (False, False)), (True, -4, (True, False)), (True, 178, (False, True)), (False, -179, (True, True)), (False, 91, None)])
def test_way_round(mirrored, degrees, way):
    from pyris.engine import orientation
    placed = move(degrees, 1.02, 3, 4, mirrored)
    assert orientation.of(placed) == way
    if way:  # flipped by that much, it moves to the right and down as the first one does
        right, down = (complex(c.moved(z, placed)) - complex(c.moved(0, placed)) for z in (1, 1j))
        assert right.real * (-1 if way[0] else 1) > 0.9 and down.imag * (-1 if way[1] else 1) > 0.9


def test_by_hand(opened, monkeypatch):
    from PySide6 import QtCore, QtWidgets
    page = opened
    monkeypatch.setattr(c, "find", lambda *a: c.Found(c.SAME, 0.1, 0.0, False))
    page.align_btn.click()
    w = page.align_window
    until(lambda: w._images and w._work is None)
    assert "not sure" in w.status._label.text() and (w.placed[1] == c.SAME).all()
    # one crossing of vessels is put in place, then another one is pulled to its place with Shift
    w.tools["Mirror"].click()
    here, there = (np.complex128(c.moved(p, c.back(w.placed[1]))) for p in c.moved(np.array([120 + 130j, 240 + 220j]), TRUE))
    drag(w, here, (here + 120 + 130j) / 2, ended=False)
    drag(w, here, 120 + 130j)
    there = there + 120 + 130j - here
    monkeypatch.setattr(QtWidgets.QApplication, "keyboardModifiers", staticmethod(lambda: QtCore.Qt.KeyboardModifier.ShiftModifier))
    drag(w, there, 240 + 220j)
    assert off(w.placed[1], TRUE) < 1e-6
    at = w.placed[1]
    for name in ("Turn left", "Larger", "Larger", "Smaller"):
        w.tools[name].click()
    w._arrow(1j)
    assert off(w.placed[1], at) > 0.5
    for _ in range(3):  # turned, enlarged and shrunk, moved: many small steps of a kind are one
        w.back_btn.click()
    assert off(w.placed[1], at) < 1e-9
    w._put(c.after(at, move(1, 1, 5, 4)), "by hand")
    w.improve_btn.click()
    until(lambda: w._work is None)
    assert off(w.placed[1], TRUE) < 2
    # each channel has its own contrast, for the images and for the vessels
    a, b = w.luts
    a.auto.setChecked(False)  # as when a limit is dragged
    a._set_levels(3000, 9000)
    assert tuple(w.items[0].levels) == (3000, 9000) and tuple(w.items[1].levels) == tuple(b.levels()) != (3000, 9000)
    before = w.items[1].image
    w.vessels.click()
    assert w.items[1].image is not before and tuple(w.items[0].levels) == (3000, 9000)
    w._next_view()
    assert w.items[0].isVisible() and not w.items[1].isVisible()


def test_it_gives_way_to_a_recording(opened, monkeypatch):
    page = opened
    page.align_btn.click()
    w = page.align_window
    until(lambda: w._images and w._work is None)
    monkeypatch.setattr(w.player, "busy", lambda: True)
    w._find()
    assert w._work is None and "something is recorded" in w.status._label.text()
