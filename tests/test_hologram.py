"""Any z series as a hologram: the pictures, cuts, a clicked place, and the window with a made-up recording."""

import os
import time
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest
from scipy import ndimage

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyris.engine.twophoton import hologram, render
from pyris.engine.twophoton.hologram import Look
from test_twophoton_stack3d import neuron, recording

GREEN, RED = (0, 255, 0), (255, 0, 0)
ABOVE = render.turned(0, 0)


def balls(*places, shape=(20, 60, 80), size=(2.0, 1.0, 1.0), radius=5.0):
    """A scene with balls at places z, y, x in µm."""
    grid = np.meshgrid(*((np.arange(n) + 0.5) * d for n, d in zip(shape, size)), indexing="ij")
    volume = np.zeros(shape, np.float32)
    for place in places:
        volume[sum((g - p) ** 2 for g, p in zip(grid, place)) < radius ** 2] = 100
    return render.make_scene(volume, size)


def middle(image) -> np.ndarray:
    """(x, y) of what is seen."""
    y, x = np.nonzero(image.max(axis=2) > 40)
    return np.array([x.mean(), y.mean()])


@pytest.mark.parametrize("way", hologram.WAYS)
def test_a_ball_is_seen_where_it_is_from_every_side(way):
    scene = balls((10, 20, 60))
    look = Look(way, 0.3)
    centre = (hologram.side_of([scene]) - 1) / 2
    for turn, across, down in ((ABOVE, 20, -10), (render.turned(0, -90), 20, -10), (render.turned(180, 0), -20, -10)):
        x, y = (middle(hologram.draw([scene], turn, look, [GREEN])) - centre) * hologram.pixel_um([scene])
        assert abs(x - across) < 3 and abs(y - down) < 3, (x, y)
    z, y, x = hologram.place_at([scene], ABOVE, look, *middle(hologram.draw([scene], ABOVE, look, [GREEN])))
    assert abs(z - 10) < 6 and abs(y - 20) < 2 and abs(x - 60) < 2
    assert hologram.place_at([scene], ABOVE, look, 3, 3) is None


def test_the_front_hides_what_is_behind_only_if_it_is_solid():
    upper, lower = balls((8, 30, 40)), balls((32, 30, 40), radius=8)
    at = tuple(int(v) for v in middle(hologram.draw([upper], ABOVE, Look("solid", 0.3), [GREEN])))[::-1]
    assert hologram.draw([upper, lower], ABOVE, Look("solid", 0.3), [GREEN, RED])[at][0] == 0
    assert hologram.draw([upper, lower], render.turned(180, 0), Look("solid", 0.3), [GREEN, RED])[at][1] == 0
    for way in ("brightest", "through"):
        assert hologram.draw([upper, lower], ABOVE, Look(way, 0.3), [GREEN, RED])[at][:2].min() > 40
    assert hologram.draw([upper, lower], ABOVE, Look("solid", 0.3), [None, RED])[at][0] > 100  # one channel is switched off
    # the nearer one of two that are alike is brighter
    two = balls((8, 30, 20), (32, 30, 60))
    seen = hologram.draw([two], ABOVE, Look("brightest", 0.3), [GREEN])[..., 1]
    assert seen[:, :seen.shape[1] // 2].max() > 1.15 * seen[:, seen.shape[1] // 2:].max()


def test_without_the_spread_in_z_a_place_is_the_same_one():
    place, volume = (30.0, 20.0, 50.0), np.zeros((20, 60, 80), np.float32)
    volume[15, 20, 50] = 1000
    volume = ndimage.gaussian_filter(volume, (2, 1.5, 1.5))
    for z_drawn in (1.0, render.Z_DRAWN):
        scene = hologram.clearer(render.make_scene(volume, (2.0, 1.0, 1.0), z_drawn))
        for turn in (np.eye(3), render.turned(20, -70)):
            x, y = middle(hologram.draw([scene], turn, hologram.Look(low=0.5), [(255, 255, 255)]))
            found = hologram.place_at([scene], turn, hologram.Look(low=0.5), x, y)
            assert np.allclose(found, place, atol=(8, 3, 3)), (z_drawn, found)
        through = hologram.draw([scene], np.eye(3), hologram.Look("through"), [(255, 255, 255)]).max()
        assert through > 100  # from above as bright as before: what lies behind a point is really as thick


def test_cuts_take_away_the_front_and_other_depths():
    scene = balls((8, 30, 20), (32, 30, 60))
    left = middle(hologram.draw([balls((8, 30, 20))], ABOVE, Look("solid", 0.3), [GREEN]))[0]

    def seen(**how):
        x = np.nonzero(hologram.draw([scene], ABOVE, Look("solid", 0.3, **how), [GREEN]).max(axis=(0, 2)) > 40)[0]
        return bool((abs(x - left) < 3).any()), bool((x > hologram.side_of([scene]) / 2).any())
    assert seen() == (True, True)
    assert hologram.cut_from_front([scene], ABOVE, 0) is None
    cut = hologram.cut_from_front([scene], ABOVE, 0.5)
    assert np.allclose(cut, (0, 0, 1, 0)) and seen(cut=cut) == (False, True)
    assert seen(cut=hologram.cut_from_front([scene], render.turned(0, 180), 0.5)) == (True, False)
    assert seen(depths=(0.0, 0.5)) == (True, False) and seen(depths=(0.5, 1.0)) == (False, True)


def test_colours_by_depth_and_for_glasses():
    scene, ramp = balls((8, 30, 20), (32, 30, 60)), np.stack([np.arange(256), 255 - np.arange(256), np.zeros(256)], 1)
    image = hologram.draw([scene], ABOVE, Look("solid", 0.3), [RED], ramp).astype(int)
    half = image.shape[1] // 2
    assert image[:, :half, 1].max() > 2 * image[:, :half, 0].max() and image[:, half:, 0].max() > 2 * image[:, half:, 1].max()
    image = hologram.draw([scene], ABOVE, Look("solid", 0.3, glasses=True), [GREEN])
    assert np.array_equal(image[..., 1], image[..., 2]) and not np.array_equal(image[..., 0], image[..., 1])


def test_contrast_and_colours_of_each_channel():
    upper, lower = balls((8, 30, 20)), balls((32, 30, 60))
    blue = np.stack([np.zeros(256), np.zeros(256), np.sqrt(np.arange(256) / 255) * 255], 1)  # with a gamma
    for way in hologram.WAYS:
        plain, other = (hologram.draw([upper, lower], ABOVE, Look(way, 0.3), [GREEN, color]).astype(int) for color in ((0, 0, 255), blue))
        assert np.array_equal(plain[..., 1], other[..., 1]) and other[..., 2].sum() > 1.05 * plain[..., 2].sum()
        assert not other[0, 0].any()  # where nothing is, it stays black
        dim = hologram.draw([upper, lower], ABOVE, Look(way), [GREEN, RED], limits=[(0.3, 1.0), (0.3, 3.0)])
        assert 0 < dim[..., 0].max() < 0.85 * hologram.draw([upper, lower], ABOVE, Look(way, 0.3), [GREEN, RED])[..., 0].max()
    x, y = middle(hologram.draw([upper], ABOVE, Look(low=0.3), [GREEN]))
    assert hologram.place_at([upper], ABOVE, Look(), x, y, limits=[(0.3, 1.0)]) is not None
    assert hologram.place_at([upper], ABOVE, Look(), x, y, limits=[(1.1, 1.2)]) is None


def test_the_same_settings_suit_a_dim_channel():
    noise = np.random.default_rng(1).normal(100, 10, (20, 60, 80)).astype(np.float32)
    noise[8:12, 20:30, 20:30] += 200
    plain = render.make_scene(noise, (2.0, 1.0, 1.0))
    scene = hologram.clearer(plain)
    assert len(scene.points) < 0.4 * 2 * noise.size and scene.values.max() == 255 and (np.diff(scene.values.astype(int)) >= 0).all()
    inside = (np.abs(scene.points - [-15.5, -5.5, 0]) < [6, 6, 5]).all(1)
    assert np.median(scene.values[inside]) > 2.5 * np.median(scene.values[~inside])


def test_the_edges_enclose_the_stack():
    scene = render.make_scene(np.random.default_rng(2).random((20, 60, 80), np.float32), (2.0, 1.0, 1.0))  # it fills the stack
    for turn in (ABOVE, render.turned(30, -50)):
        lines = hologram.edges([scene], turn)
        ends = np.array([line[:4] for line in lines]).reshape(-1, 2)
        y, x = np.nonzero(hologram.draw([scene], turn, Look("brightest"), [GREEN]).max(axis=2))
        assert len(lines) == 12 and np.allclose([x.min(), x.max(), y.min(), y.max()],
                                                [ends[:, 0].min(), ends[:, 0].max(), ends[:, 1].min(), ends[:, 1].max()], atol=2.5)


# ---------------------------------------------------------------------- the window
@pytest.fixture
def viewer(tmp_path):
    from PySide6 import QtWidgets

    from pyris.engine.twophoton.engine import TwoPhotonEngine
    from pyris.gui.playback_page import PlaybackPage
    from test_twophoton_engine import make
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    e = TwoPhotonEngine(make(tmp_path))
    held = [False]
    e.player.gentle = lambda: held[0]
    page = PlaybackPage(e)

    def pump(done, seconds=90):
        end = time.time() + seconds
        while not done():
            w = page.hologram_window
            assert time.time() < end, (w.status.text(), w._error, w.painter.error) if w else "nothing opened"
            app.processEvents()
            time.sleep(0.01)

    def opened(path, checked=True):
        page.open(str(path))
        assert page.status.busy()
        pump(lambda: page._rec is not None and page._rec.base == path.name.split("_ch")[0] and (page._checked or not checked))
        assert page.hologram_btn.isVisible()
        page.hologram_btn.click()
        return page.hologram_window
    page.resize(1200, 800)
    page.show()
    try:
        yield SimpleNamespace(page=page, engine=e, held=held, pump=pump, open=opened)
    finally:
        page.close()
        e.shutdown()


def test_the_window_of_a_z_series_with_two_channels(tmp_path, viewer):
    from PySide6 import QtCore, QtTest
    path, _ = recording(tmp_path / "data")
    for file in list(path.parent.iterdir()):
        file.with_name(file.name.replace("ch525", "ch610")).write_bytes(file.read_bytes())
    before = {p: p.read_bytes() for p in path.parent.iterdir()}
    pump, page = viewer.pump, viewer.page
    w = viewer.open(path)
    pump(lambda: w.view._image is not None)
    pump(lambda: not w.jobs)
    assert len(w.channels) == 2 and len(w._kept) == 1 and not w.view.loading.isVisible() and len(w._scenes()) == 2 and w.status.text().startswith("Drag to turn")
    assert not w.um[0].isVisible() and not w.stack.isVisible() and len(w.view.edges) == 12

    def another(do):
        """The picture after this is not the one before."""
        old = w.view._data.copy()
        do()
        pump(lambda: not np.array_equal(old, w.view._data))
        pump(lambda: not w._stale)
    seen = w.view._data
    assert seen[..., 0].any() and seen[..., 1].any()
    another(w.channels[1].click)
    pump(lambda: not w.view._data[..., 0].any())
    for k in (1, 2):
        another(lambda k=k: w.way.setCurrentIndex(k))
    assert viewer.engine.cfg["hologram"]["way"] == "solid" and w.luts[0].levels() == pytest.approx((102, 229.5))
    # the strip of each channel: what is set by hand is kept for this way of showing, and the colour for all pages
    own, strip = viewer.engine.cfg["hologram"]["own"], w.luts[0]
    assert strip.isVisible() and not w.luts[1].isVisible() and not own  # the other channel is switched off
    strip.auto.setChecked(False)
    another(lambda: strip._set_levels(150.0, 200.0))
    another(lambda: strip.set_gamma(0.5))
    assert own == {"ch525, solid": [False, 150.0, 200.0, 0.5]}
    another(lambda: w.way.setCurrentIndex(0))
    assert strip.auto.isChecked() and strip.levels() == pytest.approx((63.75, 229.5)) and strip.curve.gamma == 1
    another(lambda: w.way.setCurrentIndex(2))
    assert not strip.auto.isChecked() and strip.levels() == (150, 200) and strip.curve.gamma == 0.5
    chosen = []
    page.color_chosen.connect(lambda *what: chosen.append(what))
    another(lambda: strip.color_chosen.emit(strip.channel, "blue"))
    pump(lambda: not w._stale and w.view._data[..., 2].any() and not w.view._data[..., 1].any())
    assert chosen == [("ch525", "blue")] and strip.color == "blue"
    another(lambda: strip.color_chosen.emit(strip.channel, "green"))
    strip.auto.click()
    strip.set_gamma(1)
    pump(lambda: not w._stale)
    assert not own
    another(w.by_depth.click)
    assert w.view.scale is not None and w.view.scale[2] == "16 µm deeper"
    w.view.cuts.emit(1)  # Shift and wheel
    assert w.front.value() == 2
    another(lambda: w.front._box.setValue(50))
    w.hold.click()
    pump(lambda: not w._stale)
    cut = w._look().cut
    another(lambda: w.view.look(render.turned(10, 0)))
    assert w._look().cut == cut  # it turns with the stack
    w.hold.click()
    assert w._look().cut != cut
    w.top.setValue(9)
    w.bottom.setValue(4)
    assert (w.top.value(), w.bottom.value()) == (4, 4) and w._look().depths == (3 / 16, 4 / 16)
    another(w.whole.click)
    assert w._look().cut is None and w._look().depths == (0, 1)
    turn = w.view.turn.copy()
    w.turning.click()
    pump(lambda: not np.allclose(turn, w.view.turn))
    w._look_from(ABOVE)
    pump(lambda: not w._stale and np.array_equal(w.view.turn, ABOVE))
    assert not w.turning.isChecked()

    assert not w.short_z.isChecked() and w.view.z_drawn == 1
    w.short_z.click()  # at once, nothing is calculated again
    pump(lambda: w.view.z_drawn == render.Z_DRAWN)
    assert not w.jobs and viewer.engine.cfg["hologram"]["short_z"] and w.view.scale[2] == "16 µm deeper"
    another(lambda: w._look_from(render.turned(0, -90)))
    w.grab()
    w._look_from(ABOVE)
    w.short_z.click()
    pump(lambda: w.view.z_drawn == 1)

    # a click on the dendrite: the data viewer goes to its depth
    scene = w._scenes()[0]
    x, y, depth = scene.points[-1]
    side, half = hologram.side_of([scene]), hologram.reach([scene])
    size = (hologram.FAR * 2 * half - half) / (hologram.FAR * 2 * half + depth)
    at = QtCore.QPointF(x * size + side / 2, y * size + side / 2) * w.view._scale() + w.view._corner()
    QtTest.QTest.mouseClick(w.view, QtCore.Qt.MouseButton.LeftButton, pos=at.toPoint())
    pump(lambda: "now in the data viewer" in w.status.text())
    shown = page._index // 6
    assert f"depth {shown + 1} of 16" in w.status.text() and abs(shown - (depth * scene.cube_um + 8 - 0.5)) <= 3

    viewer.held[0] = True  # something is recorded: nothing is drawn
    pump(lambda: w.status.text().startswith("Waits"))
    picture = w.view._data
    w.view.look(render.turned(70, 0))
    end = time.time() + 0.3
    pump(lambda: time.time() > end)
    assert w.view._data is picture
    viewer.held[0] = False
    pump(lambda: w.view._data is not picture)
    assert not w.jobs  # nothing is left of the calculation
    w.close()
    assert not w._kept and not w._scenes() and not w.timer.isActive()
    assert {p: p.read_bytes() for p in path.parent.iterdir()} == before


def test_a_file_that_does_not_say_its_pixels(tmp_path, viewer):
    path, _ = recording(tmp_path / "data", name="S1-T8", extra={
        "piezo.nbrlayers": 1, "FPGA.framesperzstep": 2, "FPGA.framesperlayer": 6, "FPGA.zstep": 1.0})  # as Iris writes it
    w = viewer.open(path)
    viewer.pump(lambda: "Enter it on the left" in w.status.text())
    assert w.um[0].isVisible() and not w.jobs
    w.scale_btn.click()
    assert w.scale_window.isVisible() and "does not say the size" in w.scale_window.known.text()
    w.scale_window.found.emit(0.1, 0.1)
    w.scale_window.close()
    assert [box.value() for box in w.um] == [0.1, 0.1]
    viewer.pump(lambda: w.working.isVisible())
    w.working.stop_btn.click()
    viewer.pump(lambda: w.status.text().startswith("Stopped"))
    viewer.page.hologram_btn.click()
    viewer.held[0] = True  # a recording begins during the calculation, which goes on by itself afterwards
    viewer.pump(lambda: w.jobs[0].state == "waits")
    viewer.held[0] = False
    viewer.pump(lambda: w.view._image is not None)
    assert viewer.engine.cfg["stack3d"]["um_per_px"] == [0.1, 0.1] and w._scenes()[0].extent_um[2] == pytest.approx(40)


def test_movement_in_x_and_y_is_shown_corrected_or_as_recorded(tmp_path, viewer):
    path, _ = recording(tmp_path / "data", shake=8)  # the animal moves by up to 0.8 µm
    w, pump = viewer.open(path), viewer.pump
    pump(lambda: w.view._image is not None and not w.jobs)
    corrected, turn = w._scenes(), render.turned(20, -30)
    assert w.movement.currentText() == "Corrected" and "z series checked" in w.checked.text()
    w.view.look(turn)
    w.movement.setCurrentIndex(1)
    assert w.view._image is not None and w._scenes() is corrected  # it stays on screen until the other one is there
    pump(lambda: w._scenes() is not corrected and not w.jobs)
    plain = w._scenes()
    pump(lambda: not w._stale and "as recorded" in w.checked.text())
    assert np.array_equal(w.view.turn, turn) and not viewer.engine.cfg["hologram"]["corrected"]
    plan = w._plan
    assert not (plan.frames_in_line or plan.depths_in_line or plan.even_shift)

    dendrite, heads, _ = neuron()
    light = ndimage.gaussian_filter(dendrite * 400.0 + heads * 330.0, (0.6, 1.5, 1.5))

    def like(scenes):
        """The drawn points against what the made-up tissue is at their places."""
        scene = scenes[0]
        at = (scene.points[:, ::-1] * scene.cube_um + scene.extent_um / 2) / (1.0, 0.1, 0.1)
        there = light[tuple(np.clip(at.astype(int), 0, np.array(light.shape) - 1).T)]
        return np.corrcoef(there, scene.values)[0, 1]
    assert like(corrected) > like(plain) + 0.1, (like(corrected), like(plain))
    w.movement.setCurrentIndex(0)
    assert w._scenes() is corrected and not w.jobs  # at once
    pump(lambda: "z series checked" in w.checked.text())

    w._kept.pop(plan)  # stopped on the way to the other one: what is on screen stays, and the choice says so
    w.movement.setCurrentIndex(1)
    pump(lambda: w.working.isVisible())
    w.working.stop_btn.click()
    assert w.movement.currentData() and w._scenes() is corrected and w._plan in w._kept


def test_deconvolved_or_not(tmp_path, viewer):
    path, _ = recording(tmp_path / "data")
    w, pump, deconvolve = viewer.open(path), viewer.pump, viewer.page.deconvolve
    pump(lambda: w.view._image is not None and not w.jobs)
    plain, cfg = w._scenes(), viewer.engine.cfg["hologram"]
    assert not w.sharp.isChecked() and "Not deconvolved." in w.checked.text()
    w.sharp.click()  # no PSF was measured, and this small stack shows too little to infer one: it is said
    assert w._plan.guess_psf
    pump(lambda: not w.jobs and "Not deconvolved, because it shows too few" in w.checked.text())

    deconvolve.psf = {"id": "beads", "fwhm_um": (0.3, 0.3, 2.0), "measured": "2026-12-01", "setup": "rig"}  # the one that was measured comes first
    w.sharp.click()
    assert w._scenes() is plain and not w.jobs and not cfg["deconvolved"]  # at once
    w.sharp.click()
    assert w._scenes() is plain and w.jobs  # it stays on screen until the other one is there
    steps = set()
    pump(lambda: steps.add(w.jobs[0].step if w.jobs else "") or w._scenes() is not plain and not w.jobs)
    sharp = w._scenes()
    assert "read" not in steps  # the images were read before
    assert cfg["deconvolved"] and w._plan.psf_um == (2.0, 0.3, 0.3) and not w._plan.guess_psf and w._plan.depths_in_line
    assert "Deconvolved with the measured PSF (0.30 µm sideways, 2.0 µm in z)." in w.checked.text()
    assert np.array_equal(sharp[0].extent_um, plain[0].extent_um) and not np.array_equal(sharp[0].points, plain[0].points)
    w.sharp.click()

    w._kept = {plan: kept for plan, kept in w._kept.items() if not plan.sharpened}  # stopped on the way: what is on screen stays, and the choice says so
    w.sharp.click()
    pump(lambda: w.working.isVisible())
    w.working.stop_btn.click()
    assert not w.sharp.isChecked() and w._scenes() is plain and not cfg["deconvolved"]
    folders = [job.folder for jobs in w._read.values() for job in jobs]
    assert folders and all(f.is_dir() for f in folders)
    w.close()
    pump(lambda: not any(f.exists() for f in folders), 15)  # Windows may need a moment

    w.sharp.setChecked(True)  # opened with it: the plain one is there first
    viewer.page.hologram_btn.click()
    pump(lambda: w._scenes() and not w.jobs)
    assert [plan.sharpened for plan in w._kept] == [False, True] and w._plan.sharpened
    worse, words = w._sharp_words(replace(w._plan, guess_psf=True), [{"psf_um": (7.9, 0.93, 0.93), "rounds": 15, "why": ""}])
    assert worse and "PSF inferred from the images (0.93 µm sideways, 7.9 µm in z)" in words and "beads" in words


def test_some_frames_of_each_depth_and_several_depths_at_once(tmp_path):
    from pyris.engine.playback import open_movie
    from pyris.engine.twophoton import zlayout, zstack
    movie = open_movie(recording(tmp_path, frames=12)[0])
    lay = zlayout.layout_of(movie)
    late = [(3, 6, 12, 4)]
    one, more = (zstack.read_stack(movie, lay, samples=6, elsewhere=late, threads=n) for n in (1, 4))
    assert np.array_equal(one.images, more.images) and one.images.shape == zstack.read_stack(movie, lay).images.shape
    read = []
    movie.rows = lambda which, *lines, rows=movie.rows: rows(read.extend(map(int, which)) or which, *lines)
    zstack.read_stack(movie, lay, samples=6, threads=2)
    assert len(read) == len(set(read)) == len(one.images) * 6


def test_it_is_quick_at_first_and_says_what_it_does(tmp_path, viewer, monkeypatch):
    from pyris.gui.twophoton import hologram_window
    monkeypatch.setattr(hologram_window, "FRAMES", 100)
    path, _ = recording(tmp_path / "data", frames=20)
    page, pump, parts = viewer.page, viewer.pump, []
    job = page.stack_check.look
    slow = SimpleNamespace(stack=0, found=None, error="", waits=False, part=0.5, rec=None)
    page.stack_check.look = lambda *what: slow  # the check of the data viewer takes long
    w = viewer.open(path, checked=False)
    pump(lambda: w.view.loading.isVisible())
    assert w.status.busy() and w.view.words.text() == w.status.text() and page.stack_status.busy()
    pump(lambda: w.view._image is not None)  # those as recorded need no check
    assert not w.view.loading.isVisible() and "Made from 7 of the 20 frames" in w.checked.text() and "as recorded" in w.checked.text()
    pump(lambda: w._awaits)
    assert w.working.isVisible() and "stays as it is" in w.status.text() and w.quick.isChecked()
    plain = w._scenes()
    page.stack_check.look = job
    slow.found = job(page._rec, page._layout, 0)
    while slow.found.found is None:
        time.sleep(0.01)
    slow.found = slow.found.found

    def until(done):
        def look():
            if w.jobs:
                parts.append(w._part())
            return done()
        pump(look)
    until(lambda: not w.jobs)
    assert w._scenes() is not plain and "z series checked" in w.checked.text() and "Made from 7 of" in w.checked.text()
    assert (np.diff(parts) >= 0).all() and parts[0] == 0.2
    pump(lambda: not w.status.busy() and not w.working.isVisible())

    quick = w._scenes()
    w.quick.click()  # all of the frames: the quick one stays meanwhile
    assert w._scenes() is quick and w.view._image is not None
    pump(lambda: not w.jobs)
    pump(lambda: "Made from 20 of the 20 frames" in w.checked.text())
    assert w._scenes() is not quick and w._plan.samples == 0
    w.quick.click()
    assert w._scenes() is quick and not w.jobs


def test_the_status_line_shows_the_loading_symbol_only_while_it_is_busy():
    from PySide6 import QtWidgets

    from pyris.gui import theme
    _app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    s = theme.Status()
    s.show()
    s.set("active", "Reading", busy=True)
    assert s.busy() and not s._dot.isVisible() and s._spinner._timer.isActive()
    s.grab()
    s.set("ok", "Done")
    assert not s.busy() and s._dot.isVisible() and not s._spinner._timer.isActive()
    s.close()
