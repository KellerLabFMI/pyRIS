"""The way back after a zoom in every image and graph, the lines of the flyback on the screen, and the size of the raw frames."""

import os
import time

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import apply_plot_style, apply_style
from pyris.engine.playback import Region
from pyris.engine.twophoton.binfile import BinReader, read_ini
from pyris.engine.twophoton.engine import TwoPhotonEngine
from pyris.gui.image_panel import ImagePanel
from pyris.gui.reset_view import ResetView
from pyris.gui.twophoton.window import TwoPhotonWindow
from test_acquire_layout import window as widefield_window  # noqa: F401  (a fixture)
from test_ephys_window import ELECTRODES, make as ephys_windows  # noqa: F401  (a fixture)
from test_fiber_window import window as fiber_window  # noqa: F401  (a fixture)
from test_twophoton_engine import light, make


def until(app, done, seconds=30):
    end = time.time() + seconds
    while not done():
        assert time.time() < end, "took too long"
        app.processEvents()
        time.sleep(0.003)


@pytest.fixture
def app():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    return app


@pytest.fixture
def two_photon(app, tmp_path):
    cfg = make(tmp_path, speed=20)
    cfg["scan"]["regions"], cfg["acquisition"]["roi"] = False, None  # the full field, as on the setups
    e = TwoPhotonEngine(cfg)
    e.wait_ready()
    w = TwoPhotonWindow(e)
    w.resize(1920, 1080)
    w.show()
    app.processEvents()
    yield w
    if e.state != "idle":  # after a failure: closing would ask what to do
        e.stop()
        until(app, lambda: e.state == "idle")
    w.close()
    app.processEvents()


def wheel(view, box, steps=5):
    """Turn the mouse wheel in the middle of a graph, as the user does it."""
    at = QtCore.QPointF(view.mapFromScene(box.sceneBoundingRect().center()))
    ev = QtGui.QWheelEvent(at, view.viewport().mapToGlobal(at), QtCore.QPoint(), QtCore.QPoint(0, 120 * steps), QtCore.Qt.MouseButton.NoButton,
                           QtCore.Qt.KeyboardModifier.NoModifier, QtCore.Qt.ScrollPhase.NoScrollPhase, False)
    QtWidgets.QApplication.sendEvent(view.viewport(), ev)
    QtWidgets.QApplication.processEvents()


def button_of(view, reset):
    return next(b for b, v, _box in reset._places if v is view)


def zoomable(window):
    """(view, box) of every image and graph that the mouse can zoom or move."""
    for view in window.findChildren(pg.GraphicsView):
        for box in [x for x in view.scene().items() if isinstance(x, pg.ViewBox)]:
            if any(box.state["mouseEnabled"]):
                yield view, box


def without_a_way_back(window):
    return [(view.parentWidget(), view) for view, box in zoomable(window)
            if box not in [b for _, _, b in getattr(getattr(view, "reset_view", None), "_places", [])]]


def open_all(w):
    """Some pages are made when they are opened for the first time."""
    for i in range(w.pages.count()):
        w.pages.setCurrentIndex(i)
        QtWidgets.QApplication.processEvents()
    w.pages.setCurrentIndex(0)


def test_every_graph_of_the_two_photon_window_has_the_way_back(two_photon):
    open_all(two_photon)
    assert len(list(zoomable(two_photon))) >= 6 and not without_a_way_back(two_photon)


def test_every_graph_of_the_widefield_window_has_the_way_back(widefield_window):  # noqa: F811
    open_all(widefield_window)
    assert len(list(zoomable(widefield_window))) >= 4 and not without_a_way_back(widefield_window)


def test_every_graph_of_the_fiber_window_has_the_way_back(fiber_window):  # noqa: F811
    open_all(fiber_window)
    assert len(list(zoomable(fiber_window))) >= 4 and not without_a_way_back(fiber_window)


@pytest.mark.parametrize("electrodes", [False, True])
def test_every_graph_of_the_ephys_window_has_the_way_back(ephys_windows, electrodes):  # noqa: F811
    w = ephys_windows(ELECTRODES, hardware={"electrodes": "simulated", "lines": "simulated"}) if electrodes else ephys_windows()
    open_all(w)
    assert len(list(zoomable(w))) >= 2 and not without_a_way_back(w)


def test_an_image_comes_back_after_zoom_and_the_button_goes(app):
    p = ImagePanel("", (400, 300))
    p.resize(700, 700)
    p.show()
    app.processEvents()
    p.show_frame(np.zeros((300, 400), np.uint16), (0, 0, 400, 300), 1)
    first, button = p.vb.viewRange(), button_of(p.glw, p.reset)
    assert not button.isVisible()
    wheel(p.glw, p.vb)
    assert button.isVisible() and np.ptp(p.vb.viewRange()[0]) < 0.8 * np.ptp(first[0])
    button.click()
    app.processEvents()
    assert np.allclose(p.vb.viewRange(), first, atol=12) and not button.isVisible()
    p.deleteLater()


def test_graphs_that_move_together_come_back_together(app):
    plots = [pg.PlotWidget() for _ in range(2)]
    plots[1].setXLink(plots[0])

    def home():
        for p in plots:
            p.setXRange(0, 10, padding=0)
    reset = ResetView(home)
    for p in plots:
        p.resize(400, 300)
        reset.add(p)
        p.show()
    home()
    app.processEvents()
    wheel(plots[1], plots[1].getPlotItem().vb)
    assert all(button_of(p, reset).isVisible() for p in plots) and plots[0].viewRange()[0] != [0, 10]
    button_of(plots[0], reset).click()
    assert all(np.allclose(p.viewRange()[0], (0, 10), atol=0.5) and not button_of(p, reset).isVisible() for p in plots)
    for p in plots:
        p.deleteLater()


def test_a_range_typed_in_the_menu_also_gets_the_way_back(app):
    plot = pg.PlotWidget()
    reset = ResetView(plot.enableAutoRange)
    reset.add(plot)
    plot.show()
    app.processEvents()
    menu = plot.getPlotItem().vb.menu
    menu.aboutToShow.emit()
    plot.setXRange(3, 4)
    menu.aboutToHide.emit()
    app.processEvents()
    assert reset.changed
    plot.deleteLater()


def test_live_view_with_the_flyback_and_the_size_of_the_raw_frames(app, two_photon):
    w = two_photon
    scan, p = w._scan, w.panels[0]
    skip, (width, height) = scan.flyback_lines, scan.full
    assert skip == 14 and p.flyback_btn.isVisible() and not any(x.flyback_btn.isChecked() for x in w.panels)
    w.live_btn.click()
    until(app, lambda: all(x.live is not None for x in w.panels))
    until(app, lambda: f"{width} x {height} px" in p.info.text())
    assert p._rect == QtCore.QRectF(0, skip, width, height - skip) and p.live[0].shape == (height - skip, width)
    roi = Region("R1", "rect", x=300, y=200, width=40, height=20)
    p.set_targets([roi])
    place = p.overlays[0].pos()
    p.flyback_btn.click()
    app.processEvents()
    for x in w.panels:  # all alike
        assert x.flyback_btn.isChecked() and x._rect == QtCore.QRectF(0, 0, width, height)
        low, high = x.vb.viewRange()[1]
        assert low <= 0 and high >= height
        assert x.live[0].shape == (height - skip, width)  # snapshots, references and the line offset get the image alone
        assert np.array_equal(x._frame[skip:], x.live[0])
    assert p.overlays[0].pos() == place
    until(app, lambda: f"{width} x {height} px" in p.info.text())
    wheel(p.glw, p.vb)
    zoomed = p.vb.viewRange()
    p.flyback_btn.click()
    assert np.allclose(p.vb.viewRange(), zoomed)  # a zoom stays
    assert p._rect == QtCore.QRectF(0, skip, width, height - skip) and not w.panels[1].flyback_btn.isChecked()
    p.reset.reset()
    assert abs(np.mean(p.vb.viewRange()[1]) - (skip + height) / 2) < 1  # the image alone fills the view
    w.stop_btn.click()
    until(app, lambda: w.engine.state == "idle")


def test_playback_shows_the_flyback_and_the_files_stay(app, two_photon):
    w = two_photon
    e = w.engine
    w.panels[0].flyback_btn.click()
    light(e)
    info = e.start_recording("")
    w._recording_started(info)
    until(app, lambda: e.state == "idle" and e.last_result, 60)
    w.show_page("Playback")
    page = w.playback
    until(app, lambda: page._rec is not None and page._frames, 60)
    rec, m, p = page._rec, page._rec.movies[0], page.panels[0]
    assert rec.base == info["base"]
    raw = BinReader(m.path)
    before = {f.name: f.read_bytes() for f in rec.folder.iterdir() if f.suffix in (".bin", ".ini")}
    assert f"{raw.shape[1]} x {raw.shape[0]} px" in page.status.text() and raw.shape == (400, 750)
    assert read_ini(m.path.with_suffix(".ini"))["pyris.flyback_lines"] == "14"
    assert p.flyback_btn.isVisible() and not p.flyback_btn.isChecked() and p._frame.shape == (386, 750)
    page._add_region(Region("R1", "rect", x=300, y=100, width=40, height=20))
    place = p.overlays[0].pos()
    p.flyback_btn.click()
    until(app, lambda: p._frame.shape == (400, 750))
    assert np.array_equal(p._frame, raw.frame(page._index)) and p._rect == QtCore.QRectF(0, -14, 750, 400)
    assert p.vb.viewRange()[1][0] <= -14 and p.overlays[0].pos() == place
    page.show_images.setCurrentIndex(1)  # ΔF/F also of these lines
    until(app, lambda: p._frame.dtype == np.float32, 60)
    assert p._frame.shape == (400, 750)
    p.flyback_btn.click()
    until(app, lambda: p._frame.shape == (386, 750))
    assert p._rect == QtCore.QRectF(0, 0, 750, 386) and p.vb.viewRange()[1][0] > -14
    time.sleep(0.1)
    assert before == {f.name: f.read_bytes() for f in rec.folder.iterdir() if f.suffix in (".bin", ".ini")}
