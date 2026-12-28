"""The live images without the movement of the animal (engine/registration.py), and the button "Register" of the windows."""

import os
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from scipy import ndimage

from pyris.engine import registration
from pyris.engine.registration import FIRST, LOST, OnlineRegistration, Reference, shifted

RNG = np.random.default_rng(3)
WORLD = ndimage.gaussian_filter(RNG.gamma(0.05, 1, (400, 500)), 3)
WORLD /= WORLD.mean()


def seen(at, photons=1.0, shape=(300, 380), world=WORLD, kind=np.int16):
    """The image when the animal has moved by `at` (lines, pixels)."""
    y, x = 50 - at[0], 60 - at[1]
    a = np.random.default_rng(abs(hash((at, photons))) % 2 ** 32).poisson(world[y:y + shape[0], x:x + shape[1]] * photons)
    return (a * 100).astype(kind)


def test_shifted_moves_and_repeats_the_edge_only_where_nothing_was_imaged():
    a = np.arange(48, dtype=np.int16).reshape(6, 8)
    for by in ((2, 3), (-2, 3), (2, -3), (-2, -3), (0, 1), (-1, 0)):
        out = shifted(a, by)
        ys, xs = np.mgrid[:6, :8]
        np.testing.assert_array_equal(out, a[np.clip(ys - by[0], 0, 5), np.clip(xs - by[1], 0, 7)])
    assert shifted(a, (0, 0)) is a and (a == np.arange(48).reshape(6, 8)).all()
    out = shifted(a, (1, 0), top=2)  # the flyback stays
    np.testing.assert_array_equal(out, a[[0, 1, 2, 2, 3, 4]])


def test_the_movement_is_found_also_with_few_photons_and_in_large_images():
    path = [(0, 0)] + [tuple(int(v) for v in RNG.integers(-9, 10, 2)) for _ in range(30)]
    for photons, near in ((3.0, 1.0), (0.5, 1.5)):
        r = Reference()
        off = [np.hypot(*(np.array(r.find({0: seen(at, photons)})) + at)) for at in path]
        assert np.percentile(off, 90) < near, photons
    big = ndimage.zoom(WORLD, 4, order=1)
    r = Reference()
    off = [np.hypot(*(np.array(r.find({0: big[200 - y:200 - y + 1200, 240 - x:240 - x + 1520].copy()})) + (y, x))) for y, x in path[:8]]
    assert max(off) < 2


def test_nothing_to_see_moves_nothing():
    r = Reference()
    noise = [RNG.normal(0, 30, (300, 380)).astype(np.int16) for _ in range(LOST)]
    assert all(r.find({0: a}) == (0.0, 0.0) for a in noise)
    assert not r.lost and r.unclear == LOST - 1
    r.find({0: noise[0][::-1]})
    assert r.lost
    assert Reference().find({0: np.zeros((300, 380), np.int16)}) == (0.0, 0.0)


def test_the_clearest_channel_decides_for_all():
    r = Reference()
    dark = lambda: RNG.normal(0, 30, (300, 380)).astype(np.int16)  # a PMT that is off
    r.find({0: dark(), 1: seen((0, 0))})
    by = r.find({0: dark(), 1: seen((6, -4))})
    assert np.hypot(by[0] + 6, by[1] - 4) < 1


def ready(o, group=0):
    end = time.time() + 20
    while (got := o.take(group)) is None:
        assert time.time() < end and not o.error, o.error
        time.sleep(0.002)
    return got


def test_registered_images_lie_on_each_other_and_the_frames_stay_as_they_were():
    o = OnlineRegistration()
    out = []
    for n in range(12):
        frame = seen((n % 5, -n % 7), 5.0)
        frame.flags.writeable = False
        o.offer(0, "run 1", {0: frame}, n)
        out.append(ready(o))
    assert [r.number for r in out] == list(range(12)) and all(r.clear for r in out)
    assert np.corrcoef(out[0].images[0][20:-20, 20:-20].ravel(), out[4].images[0][20:-20, 20:-20].ravel())[0, 1] > \
        1.5 * np.corrcoef(seen((0, 0), 5.0)[20:-20, 20:-20].ravel(), seen((4, 3), 5.0)[20:-20, 20:-20].ravel())[0, 1]
    o.offer(0, "run 2", {0: seen((9, 9), 5.0)}, 0)
    assert ready(o).by == (0, 0)  # a new reference


DIM = ndimage.gaussian_filter(RNG.gamma(0.05, 1, (400, 500)), 4) + 0.02  # weak contrast, as in a dim recording: a single image alone says its place to a pixel or two
DIM /= DIM.mean()


def dim(path, photons, seed=5):
    rng = np.random.default_rng(seed)
    return [(rng.poisson(DIM[50 - y:350 - y, 60 - x:440 - x] * photons) * 50).astype(np.int16) for y, x in path]


def shown(path, photons):
    """By how much the images are moved on screen, and the slow part, less what was right."""
    g, out = registration._Group(), []
    for n, a in enumerate(dim(path, photons)):
        got = OnlineRegistration._register(g, 1, {0: a}, n, 1, 0)
        out.append((*got.by, *got.drift))
    return np.array(out)


@pytest.mark.parametrize("photons", (0.3, 1.0))
def test_dim_images_of_an_animal_that_is_still_stay_where_they_are(photons):
    """Moved by the best place of each alone, or by the median of three, half of them would jump."""
    by = shown([(0, 0)] * 100, photons)[20:]
    assert (np.abs(np.diff(by, axis=0)).max(axis=1) > 0).mean() <= 0.03
    assert np.abs(by - np.median(by, axis=0)).max() <= 1  # nor do the ROIs jump, which follow the slow part


def test_dim_images_follow_a_fast_movement_at_once():
    path = np.zeros((130, 2), int)
    for at, to in ((70, (5, -3)), (85, (-4, 6)), (100, (0, -7)), (115, (3, 3))):
        path[at:at + 5] = to
    off = shown([tuple(p) for p in path], 1.0)[65:, :2] + path[65:]
    assert (np.abs(off - np.median(off, axis=0)).max(axis=1) == 0).mean() >= 0.95


def test_the_same_image_once_more_says_nothing_new(monkeypatch):
    calls = []
    real = Reference.find
    monkeypatch.setattr(Reference, "find", lambda self, images: calls.append(1) or real(self, images))
    g, a = registration._Group(), seen((0, 0))
    for n in (0, 0, 1, 1, 1, 2):
        OnlineRegistration._register(g, 1, {0: a}, n, 1, 0)
    assert len(calls) == 3


def test_the_average_is_of_the_last_frames_after_they_were_moved():
    o = OnlineRegistration()
    frames = {n: seen((n % 3, 0), 5.0) for n in range(0, 40, 4)}  # not every frame comes to the screen
    for n, frame in frames.items():
        o.offer(0, 1, {0: frame}, n, average=12)
        got = ready(o)
        if n == 0:
            np.testing.assert_array_equal(got.images[0], frame)
    want = np.mean([shifted(frames[n], (-(n % 3), 0)) for n in (28, 32, 36)], axis=0)
    assert np.abs(got.images[0][10:-10] - want[10:-10]).max() <= 1 and got.images[0].dtype == np.int16


def test_only_the_newest_image_waits(monkeypatch):
    o, calls = OnlineRegistration(), []
    real = o._register

    def slow(g, *what):
        calls.append(what[2])
        time.sleep(0.2)
        return real(g, *what)
    monkeypatch.setattr(o, "_register", slow)
    began = time.perf_counter()
    for n in range(50):
        o.offer(0, 1, {0: seen((0, 0))}, n)
    assert time.perf_counter() - began < 2  # nothing waits for the calculation
    end = time.time() + 20
    while not calls or calls[-1] != 49:
        assert time.time() < end
        time.sleep(0.01)
    assert len(calls) < 25


def test_lost_images_get_a_new_reference():
    o = OnlineRegistration()
    for n in range(FIRST + 1):
        o.offer(0, 1, {0: seen((0, 0), 5.0)}, n)
        ready(o)
    other = WORLD[::-1, ::-1]
    for n in range(100, 100 + LOST + 3):
        o.offer(0, 1, {0: seen((n % 4, 0), 5.0, world=other)}, n)
        got = ready(o)
        if n == 100 + LOST - 1:
            assert not got.clear
    assert got.clear and max(map(abs, got.by)) <= 4


def test_images_are_shown_as_they_come_until_it_is_loaded(monkeypatch):
    go = threading.Event()
    monkeypatch.setattr(Reference, "find", lambda *a: go.wait(20))
    o = OnlineRegistration()
    began = time.time()
    assert not o.ready() and not o.ready() and time.time() - began < 5
    go.set()
    o._loading.join(20)
    assert o.ready() and not o.error
    monkeypatch.setattr(Reference, "find", lambda *a: 1 / 0)
    o = OnlineRegistration()
    o.ready()
    o._loading.join(20)
    assert "ZeroDivisionError" in o.error


def test_an_error_is_told_and_the_thread_ends(monkeypatch):
    o = OnlineRegistration()
    monkeypatch.setattr(registration, "shifted", lambda *a: 1 / 0)
    o.offer(0, 1, {0: seen((0, 0))}, 0)
    end = time.time() + 10
    while not o.error:
        assert time.time() < end
        time.sleep(0.005)
    o.offer(0, 1, {0: seen((0, 0))}, 1)
    assert o._thread is None and "ZeroDivisionError" in o.error


# ------------------------------------------------------------------ the windows, with an animal that moves
@pytest.fixture
def app():
    from PySide6 import QtWidgets
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def true_movement(drawn, rate, most, still):
    return np.array([registration.simulated_movement((i["frame"] - still) / rate, most)[::-1] for _, i in drawn])


def registered(app, w, panel, rate, most, still):
    """Drawn images after the first 30 registered ones: at least 25, and until the animal has moved, however few images this computer draws in a second."""
    got = []
    while len(got) < 55 or np.ptp(true_movement(got[30:], rate, most, still), axis=0).min() <= 4:
        got += [x for x in collect(app, w, panel, 5) if "moved" in x[1]]
    return got[30:]


def off(drawn, rate, most, still) -> float:
    """How far, in 9 of 10 images, the movement that is said is from the one that the simulated animal made."""
    true = true_movement(drawn, rate, most, still)
    said = np.array([i["moved"] for _, i in drawn])
    apart = said - true
    return float(np.percentile(np.abs(apart - np.median(apart, axis=0)).max(axis=1), 90))


def collect(app, w, panel, n, seconds=40):
    """n drawn images with the ones that came, in turns."""
    drawn, real, end = [], panel.show_frame, time.time() + seconds

    def show(frame, roi, binning, info=None, skip=0):
        real(frame, roi, binning, info, skip)
        if info:
            drawn.append((frame, info))
    panel.show_frame = show
    try:
        while len(drawn) < n:
            assert time.time() < end, (len(drawn), w.engine.state, w.engine.log[-3:])
            app.processEvents()
            time.sleep(0.002)
    finally:
        del panel.show_frame
    return drawn


def until(app, done, seconds=40):
    end = time.time() + seconds
    while not done():
        assert time.time() < end
        app.processEvents()
        time.sleep(0.003)


def close(app, w, e):
    from PySide6 import QtCore
    w.timer.stop()
    w.hide()
    e.shutdown()
    w.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    app.processEvents()


def two_photon(tmp_path, app, **simulation):
    from labstyle import apply_plot_style, apply_style
    from test_twophoton_engine import make

    from pyris.engine.twophoton.engine import TwoPhotonEngine
    from pyris.gui.twophoton.window import TwoPhotonWindow
    apply_style(app)
    apply_plot_style()
    cfg = make(tmp_path, moves_px=8, noise=5, **simulation)
    cfg["acquisition"].update(roi=None, duration_s=1.5)
    cfg["scan"]["resonance_hz"] = 4000  # 20 images per second, for slow computers
    e = TwoPhotonEngine(cfg)
    w = TwoPhotonWindow(e)
    w.show()
    until(app, lambda: e.state == "idle")
    e.session = {"subject_id": "M1", "state": "awake"}
    w.laser.shutter.click()
    w.laser.power._box.setValue(15)
    w.laser.pmts[0][0].click()  # the other one stays off
    e.go({"z_fine": 150.0})
    until(app, lambda: e.links["detector"].state["on"] == [True, False] and e.links["power"].state.get("percent") == 15
          and abs(e.position()["z_fine"] - 150) < 0.1)
    return e, w


def test_two_photon_window_registers_what_it_draws_and_nothing_else(tmp_path, app):
    e, w = two_photon(tmp_path, app)
    try:
        p = w.panels[0]
        assert not w.register_btn.isChecked()  # off at first
        w.live_btn.click()
        raw = collect(app, w, p, 25)
        assert all("moved" not in i for _, i in raw)
        w.register_btn.click()
        got = registered(app, w, p, e.plan()[0].rate_hz, 8, 0)
        assert all(i["moved"] for _, i in got) and "moved" in p.info.text()
        assert max(max(map(abs, i["moved"])) for _, i in got) >= 3
        assert off(got, e.plan()[0].rate_hz, 8, 0) <= 1
        assert p.live[0].shape == p.registered[14:].shape and not np.array_equal(p.live[0], p.registered[14:])  # snapshots have it as it came
        # the image is not moved while a reference lies over it: one has to see how it follows the stage
        w.find.over.blockSignals(True)
        w.find.over.setChecked(True)
        assert not w._registers(e.job["scan"])
        w.find.over.setChecked(False)
        w.find.over.blockSignals(False)
        w.draw_btn.click()  # nor while a region of the field is drawn on it
        assert "moved" not in collect(app, w, p, 5)[-1][1] and not e.registering
        w.draw_btn.click()
        until(app, lambda: e.state == "live" and p.registered is not None)
        # another place of the stage: a new reference
        key = w._stood
        e.go({"x": 40.0})
        until(app, lambda: abs(e.position()["x"] - 40) < 0.1 and w._stood != key)
        w.register_btn.click()
        assert p.registered is None and "moved" not in collect(app, w, p, 3)[-1][1] and e.drift == (0, 0)
    finally:
        close(app, w, e)


def test_two_photon_files_are_the_same_with_and_without_registration(tmp_path, app):
    e, w = two_photon(tmp_path, app)
    try:
        files = []
        for on in (False, True):
            w.register_btn.setChecked(on)
            until(app, w.register_btn.images.ready)
            w.rec_btn.click()
            until(app, lambda: e.state == "recording")
            until(app, lambda: e.state == "idle")
            assert not e.last_result["problems"], e.last_result
            files.append(sorted((tmp_path / "data").rglob("*.bin")))
        assert w.panels[0].registered is not None
        new = [f for f in files[1] if f not in files[0]]
        assert len(new) == len(files[0]) == 2
        for a, b in zip(files[0], new):
            assert a.read_bytes() == b.read_bytes()
    finally:
        close(app, w, e)


def test_rois_read_their_traces_where_the_cells_are(tmp_path):
    from test_twophoton_engine import make

    from pyris.engine.playback import Region
    from pyris.engine.twophoton.engine import TwoPhotonEngine
    e = TwoPhotonEngine(make(tmp_path))
    try:
        e.wait_ready()
        e.set_regions([Region("R1", "rect", 260, 140, width=10, height=10)])
        e.DRIFT_EVERY_S = 0
        e.set_registered(True, (-3, 5))  # the images are moved up by 3 and to the right by 5: the cell is 3 below and 5 to the left
        assert (e.regions_now()[0].x, e.regions_now()[0].y) == (255, 143) and e.regions[0].x == 260
        scan = e.start_live()
        here = e._in_frame(scan)[0]
        assert (here.x, here.y) == (255 - 200, 143 - 100)
        key, end = e.traces.key, time.time() + 20
        while len(e.traces.t) < 20:
            assert time.time() < end
            e.poll()
            time.sleep(0.01)
        e.set_registered(True, (-4, 5))
        n = len(e.traces.t)
        while len(e.traces.t) < n + 20:
            assert time.time() < end
            e.poll()
            time.sleep(0.01)
        assert e.traces.key == key and np.isfinite(e.traces.get()[1]).all()  # it goes on without a gap
        e.cfg["acquisition"]["average"] = 100
        assert e._display()["average"] == max(1, round(scan.rate_hz / 20))  # the rest after the images were moved
        e.set_registered(False)
        assert e._display()["average"] == 100 and e.regions_now() is e.regions
    finally:
        e.shutdown()


def test_widefield_window(tmp_path, app):
    from labstyle import apply_plot_style, apply_style
    from test_saved_channels import _cfg

    from pyris.engine.engine import Engine
    from pyris.gui.main_window import MainWindow
    apply_style(app)
    apply_plot_style()
    cfg = _cfg(tmp_path, "single")
    cfg["acquisition"].update(roi=[700, 700, 512, 512], enforce="fps", fps=20)
    cfg["simulation"]["moves_px"] = 10
    e = Engine(cfg)
    w = MainWindow(e)
    w.show()
    try:
        until(app, lambda: e.state == "idle")
        p = w.panels[0]
        w.live_btn.click()
        raw = collect(app, w, p, 25)
        w.register_btn.click()
        got = registered(app, w, p, e.plan().fps, 10, 1)
        assert all(i["moved"] for _, i in got)
        assert off(got, e.plan().fps, 10, 1) <= 2  # the simulated camera goes by the clock, not by the number of the frame
        assert not np.array_equal(w._last_frames[0], p._frame)  # snapshots and the other pages have it as it came
        if w.opto:  # the laser goes to a place on the sensor, so the user has to see what is there now
            w._placing = "spot"
            assert not w._registers(w.ref) and "moved" not in collect(app, w, p, 4)[-1][1]
            w._placing = None
        w.register_btn.click()
        assert "moved" not in collect(app, w, p, 3)[-1][1] and not w._offered
    finally:
        close(app, w, e)
