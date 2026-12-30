"""The view of the PMT images can be flipped. Places, moves of the stage and files stay those of the scan."""

import os
import time

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtWidgets

from labstyle import apply_plot_style, apply_style
from pyris.engine.playback import Region
from pyris.engine.twophoton.binfile import BinReader, read_ini
from pyris.engine.twophoton.engine import TwoPhotonEngine
from pyris.gui.image_panel import ImagePanel, RoiThumbnail
from pyris.gui.twophoton.window import TwoPhotonWindow
from test_twophoton_engine import e_folder, light, make
from test_twophoton_tour import until

FLIPS = [(False, False), (True, False), (False, True), (True, True)]


@pytest.fixture
def app():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    return app


@pytest.fixture
def window(app, tmp_path):
    e = TwoPhotonEngine(make(tmp_path, speed=20))
    e.wait_ready()
    w = TwoPhotonWindow(e)
    w.resize(1920, 1080)
    w.show()
    app.processEvents()
    yield w
    w.close()
    app.processEvents()


def apply_flip(w, left_right, top_bottom):
    """As the user does it."""
    w.show_settings("Scan")
    for f, on in zip(w.live_fields["Image view"].fields, (left_right, top_bottom)):
        f.widget.setChecked(on)


def bright(widget):
    """Centre of the brightest corner of a widget, as (right half, lower half)."""
    img = widget.grab().toImage()
    a = np.array([[img.pixelColor(x, y).lightness() for x in range(0, img.width(), 4)] for y in range(0, img.height(), 4)], float)
    y, x = np.nonzero(a > 0.8 * a.max())
    return x.mean() > a.shape[1] / 2, y.mean() > a.shape[0] / 2


@pytest.mark.parametrize("flip", FLIPS)
def test_image_click_and_names_in_a_flipped_view(app, flip):
    p = ImagePanel("", (400, 300), kind="int16")
    p.resize(700, 700)
    p.show()
    frame = np.zeros((300, 400), np.int16)
    frame[20:80, 20:100] = 30000  # at the upper left of the scan
    p.set_flip(*flip)
    p.show_frame(frame, (0, 0, 400, 300), 1)
    p.full_range()
    r = Region("R1", "circle", 200, 150, radius=20)
    p.set_targets([r])
    app.processEvents()
    assert bright(p.glw) == flip
    got = []
    p.clicked.connect(lambda x, y: got.append((x, y)))
    at = p.vb.mapViewToScene(QtCore.QPointF(60, 50))

    class Click:
        button = staticmethod(lambda: QtCore.Qt.MouseButton.LeftButton)
        scenePos = staticmethod(lambda: at)
        double = staticmethod(lambda: False)
    p._on_click(Click)
    assert np.allclose(got[0], (60, 50), atol=1)  # the pixel of the scan, wherever it is shown
    name = p.vb.mapViewToScene(p.overlays[1].pos())
    middle = p.vb.mapViewToScene(QtCore.QPointF(200, 150))
    assert name.x() > middle.x() and name.y() < middle.y()
    assert p.flipped.isVisible() == any(flip)
    p.close()


@pytest.mark.parametrize("flip", FLIPS)
def test_thumbnail_is_flipped_too(app, flip):
    t = RoiThumbnail((400, 400))
    frame = np.zeros((400, 400), np.int16)
    frame[20:120, 20:120] = 1000
    t.set_image(frame, (0, 1000), full=True)
    t.set_flip(*flip)
    assert bright(t) == flip


def test_flip_changes_the_view_and_no_file(window, app, monkeypatch):
    w, e = window, window.engine
    light(e)
    e.start_live()
    until(e, lambda: e.state == "live")
    for _ in range(40):
        w._tick()
        app.processEvents()
        QtCore.QThread.msleep(20)
    e.stop()
    until(e, lambda: e.state == "idle")
    before = [p.live[0].copy() for p in w.panels]
    apply_flip(w, True, False)
    assert all("not the saved files" in f.widget.text() for f in w.live_fields["Image view"].fields)
    assert w.psf  # made when it is asked for
    panels = [*w.panels, w.psf.image, *(w.opto.images if w.opto else ())]
    assert all(p.flip == (True, False) and p.vb.xInverted() and p.vb.yInverted() for p in panels)
    assert w.thumb.flip == w.playback.thumb.flip == (True, False)
    assert all(np.array_equal(a, p.live[0]) for a, p in zip(before, w.panels))
    kept = {}
    monkeypatch.setattr(e, "save_snapshot", lambda frames: kept.update(frames) or ["a.png"])
    w._snapshot()
    assert all(np.array_equal(a, kept[p.channel]) for a, p in zip(before, w.panels))
    means = []
    e.cfg["acquisition"]["duration_s"] = 0.5
    for flip in ((False, False), (True, True)):
        apply_flip(w, *flip)
        e.start_recording()
        e.wait_idle(30)
        file = max(e_folder(e).glob("*_ch525.bin"))
        read = BinReader(file)
        means.append(np.mean([read.frame(i) for i in range(30)], axis=0))
        ini = read_ini(file.with_suffix(".ini"))
        assert (ini["pyris.view_only_flip_x"], ini["pyris.view_only_flip_y"]) == tuple(str(int(f)) for f in flip)
    a, b = (m[14:][:64, :128].reshape(16, 4, 32, 4).mean(axis=(1, 3)) for m in means)  # less noise; 80 lines in all
    assert np.corrcoef(a.ravel(), b.ravel())[0, 1] > 0.8 > 0.5 > np.corrcoef(a.ravel(), b[::-1, ::-1].ravel())[0, 1]


@pytest.mark.parametrize("flip", FLIPS)
def test_arrows_and_map_of_the_stage_follow_the_view(window, app, monkeypatch, flip):
    w, e = window, window.engine
    apply_flip(w, *flip)
    went = {}
    monkeypatch.setattr(e, "step_stage", lambda axis, by: went.update({axis: np.sign(by)}))
    for axis in ("x", "y", "z_fine", "rotation"):
        w.stage._step(axis, 1)  # right, down, deeper, turned to the right
    x, y = (-1 if f else 1 for f in flip)
    assert went == {"x": x, "y": y, "z_fine": 1, "rotation": x * y}
    at = e.position()
    e.map.add({**at, "x": at["x"] + 300, "y": at["y"] + 200})
    w.locations.fill()
    m = w.locations.view
    m.grab()
    assert m.flip == flip
    assert (m._places[0].x() > m.width() / 2) == (not flip[0]) and (m._places[0].y() > m.height() / 2) == (not flip[1])


def test_kept_z_is_shown_below_z_with_its_buttons_beside(window, app):
    window.place.more.setChecked(True)
    app.processEvents()
    p, e = window.stage, window.engine
    p.update_state()
    assert p.kept.text() == "–" and p.depth.text() == "" and not p.back.isEnabled()
    p.keep.click()
    p.update_state()
    app.processEvents()
    assert p.kept.text() == p.values["z"].text() and p.depth.text() == "Here" and p.back.isEnabled()
    e.map.kept_z += 312.4
    p.update_state()
    assert p.depth.text() == "312 µm deeper" and p.depth.sizeHint().width() <= p.depth.width()  # not cut off

    def middle(w):
        return w.mapTo(p, w.rect().center())
    z, kept, keep, back = (middle(w) for w in (p.values["z"], p.kept, p.keep, p.back))
    assert abs(keep.y() - z.y()) < 20 and abs(back.y() - kept.y()) < 20 and z.y() < kept.y() and keep.x() == back.x()
    assert 0 < p.keep.mapTo(p, p.keep.rect().topLeft()).x() - p.values["z"].mapTo(p, p.values["z"].rect().topRight()).x() < 20


def test_set_origin_counts_all_axes_from_here(window):
    """The numbers on the screen are those of the controller less the origin; the controller itself is told nothing."""
    p, e = window.stage, window.engine
    e.go({"x": 40.0, "y": -25.0, "z_fine": 180.0})
    until = time.time() + 20
    while any(abs(e.position()[a] - v) > 0.2 for a, v in (("x", 40), ("y", -25), ("z_fine", 180))):
        assert time.time() < until
        time.sleep(0.02)
    at = dict(e.position())
    e.set_origin()
    p.update_state()
    assert {w.text() for w in p.values.values()} <= {"0.0 µm", "-0.0 µm", "0.0°"} and e.position() == pytest.approx(at, abs=0.2)
    e.map.origin["x"] -= 10
    p.update_state()
    assert p.values["x"].text() == "10.0 µm"


def test_relative_z_has_its_unit_and_its_button_close(window, app):
    window.place.more.setChecked(True)
    app.processEvents()
    p = window.stage
    p.update_state()
    assert p.relative.text() == "– µm"
    p.zero.click()
    p.update_state()
    app.processEvents()
    assert p.relative.text() == "0.0 µm"
    right = p.relative.mapTo(p, p.relative.rect().topRight()).x()
    assert 0 < p.zero.mapTo(p, p.zero.rect().topLeft()).x() - right < 20
