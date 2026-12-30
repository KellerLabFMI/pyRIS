"""ROIs on the images are for the screen only and are handled with mouse and keys; places to come back to are in Saved locations."""

import json
import time

import numpy as np
import pytest
from test_acquire_layout import window  # noqa: F401
from test_shared_panels import twophoton_window  # noqa: F401
from test_twophoton_engine import light
from test_twophoton_mouse import to, until

from pyris.engine.playback import Region
from pyris.gui.regions import at_point
from pyris.gui.twophoton import find_panel, locations_panel


def test_roi_under_the_mouse():
    regions = [Region("R1", "rect", 50, 50, width=60, height=60), Region("R2", "circle", 50, 50, radius=10, aspect=0.5),
               Region.polygon("R3", [(100, 100), (140, 100), (100, 140)])]
    assert at_point(regions, 50, 50) == 1 and at_point(regions, 50, 65) == 0  # the smaller one; it is only 5 high
    assert at_point(regions, 105, 105) == 2 and at_point(regions, 138, 138) is None


def handled(w, view, regions, name, delete_all):
    """A click selects, arrows move, Delete deletes. regions(): as they are now. name(): of the selected one."""
    from PySide6 import QtCore, QtWidgets
    from PySide6.QtTest import QTest
    app, Key = QtWidgets.QApplication.instance(), QtCore.Qt.Key

    def click(x, y):
        at = view.glw.mapFromScene(view.vb.mapViewToScene(QtCore.QPointF(x, y)))
        QTest.mouseClick(view.glw.viewport(), QtCore.Qt.MouseButton.LeftButton, pos=at)
        for _ in range(3):
            app.processEvents()
    for _ in range(20):
        app.processEvents()
    (a, b), at = regions(), {r.name: (r.x, r.y) for r in regions()}
    click(a.x, a.y)
    assert name() == a.name
    click(b.x, b.y)
    assert name() == b.name
    QTest.keyClick(view.glw, Key.Key_Right)
    QTest.keyClick(view.glw, Key.Key_Down, QtCore.Qt.KeyboardModifier.ShiftModifier)
    assert (regions()[1].x, regions()[1].y) == pytest.approx((at[b.name][0] + 1, at[b.name][1] + 10)) and name() == b.name
    view.set_flip(True, False)
    QTest.keyClick(view.glw, Key.Key_Right)  # to the right on the screen
    assert regions()[1].x == pytest.approx(at[b.name][0])
    view.set_flip(False, False)
    click(2, 2)
    assert not name()
    QTest.keyClick(view.glw, Key.Key_Delete)  # none is selected
    assert len(regions()) == 2
    click(a.x, a.y)
    QTest.keyClick(view.glw, Key.Key_Delete)
    assert [r.name for r in regions()] == [b.name] and not name()
    delete_all.click()
    assert regions() == []


def test_calibrate_is_shown_when_it_is_needed(twophoton_window):  # noqa: F811
    """In Find reference only while there is no calibration; always in the settings, Stage."""
    w, e = twophoton_window, twophoton_window.engine
    part = w.calibration
    e.wait_ready()
    e.cfg["stage"]["shared_line"] = True
    part.update_state()
    assert not part.button.isEnabled() and "physical controller" in part.button.toolTip()
    e.cfg["stage"]["shared_line"] = False
    e.cfg["acquisition"]["roi"] = None
    light(e)
    to(e, x=100.0, y=50.0, z_fine=150.0)
    w.locations.update_state()
    part.update_state()
    assert not w.find.calibrate.isHidden() and "Not yet" in part.status.text() and part.button.isEnabled()
    at = e.position()
    part.button.click()
    assert e.finder.busy and part.status.text() == e.finder.busy
    until(e, lambda: not e.finder.busy, 30)
    w.locations.update_state()
    part.update_state()
    assert not e.finder.error and w.find.calibrate.isHidden() and "a pixel is" in part.status.text() and part.button.isEnabled()
    assert all(abs(e.position()[a] - at[a]) < 1 for a in ("x", "y"))
    w._stop()
    e.wait_idle(10)
    to(e, rotation=at["rotation"] + 5)
    w.locations.update_state()
    part.update_state()
    assert not w.find.calibrate.isHidden() and "another rotation" in part.status.text()
    w.show_settings("Stage")
    assert w.system.stack.currentWidget().isAncestorOf(part)


def test_rois_on_acquire(twophoton_window):  # noqa: F811
    w = twophoton_window
    e = w.engine
    w.resize(1900, 1080)
    w.show()
    w.rois._drawn("rect", 200, 100, 260, 150)
    w.rois._drawn("circle", 500, 250, 530, 250)
    assert w.rois.chosen == "R2"  # the new one
    handled(w, w.panels[0], lambda: e.regions, lambda: w.rois.chosen, w.rois.delete_all)


def test_rois_on_playback(window, tmp_path):  # noqa: F811
    from types import SimpleNamespace

    from pyris.gui.image_panel import ImagePanel
    page = window.playback
    window.show()
    window.show_page("Playback")
    page.timer.stop()
    panel = ImagePanel("", (100, 100))
    page.hands.add(panel)
    page.panels.append(panel)
    page.images.addWidget(panel)
    movie = SimpleNamespace(width=100, height=100, stamp=0, suffix="ch525", n=1, blank=np.zeros(1, bool))
    page._rec = SimpleNamespace(movies=[movie], fps=1.0, n=1, layer=0, base="S1-T1")
    page._draw_traces = lambda: None
    try:
        page.regions[:] = [Region("R1", "circle", 30, 30, radius=8), Region("R2", "rect", 70, 60, width=20, height=20)]
        page._regions_changed(0)
        assert "pixels" in page.hint.text()
        handled(window, panel, lambda: page.regions, lambda: page.regions[page.chosen].name if page.chosen is not None else "", page.delete_all_btn)
    finally:
        page._rec = None
        page.panels.remove(panel)


def test_only_the_selected_polygon_has_corners_to_drag(window):  # noqa: F811
    """With those of 40 cells the window stood still for 2 s at every click."""
    import pyqtgraph as pg

    from pyris.gui.image_panel import ImagePanel
    panel, moved = ImagePanel("", (100, 100)), []
    some = [*(Region.polygon(f"R{k}", [(20 * k, 10), (20 * k + 10, 10), (20 * k + 5, 20)]) for k in (1, 2, 3)), Region("R4", "circle", 80, 80, radius=5)]

    def with_corners(selected):
        panel.set_targets(some, selected, editable=True, on_moved=lambda *a: moved.append(a))
        assert [i.toPlainText() for i in panel.overlays if isinstance(i, pg.TextItem)] == ["R1", "R2", "R3", "R4"]
        return [i for i in panel.overlays if isinstance(i, pg.PolyLineROI)]
    assert with_corners(None) == with_corners(3) == []
    item, = with_corners(1)
    item.translate(3, 0)
    assert moved[-1][0] == 1 and moved[-1][3] == [(43, 10), (53, 10), (48, 20)]


def test_locations_without_a_mouse_have_images_too(twophoton_window, monkeypatch):  # noqa: F811
    """And the list is as high as the chosen row until it is opened."""
    from PySide6 import QtCore, QtWidgets
    from PySide6.QtTest import QTest
    app, w = QtWidgets.QApplication.instance(), twophoton_window
    e, p = w.engine, w.locations

    def wait(done, seconds=25):
        end = time.monotonic() + seconds
        while not done():
            assert time.monotonic() < end, (e.log, w.problem_text())
            app.processEvents()
            time.sleep(0.005)
    w.show()
    wait(lambda: e.state == "idle")
    light(e)
    assert not p.list.caret.isEnabled() and "Nothing saved" in p.list.none.text()
    p.save.click()  # Live is off
    assert e.map.locations[0].kept == {} and "without an image" in w.find.title.text()
    e.go({"x": 40.0})
    wait(lambda: abs(e.position()["x"] - 40) < 0.1)
    w.live_btn.click()
    wait(lambda: e.state == "live" and all(x.live is not None for x in w.panels))
    p.update_state()
    p.save.click()
    wait(lambda: p._then is None)
    place = e.map.locations[1]
    data = json.loads(open(place.kept["file"], encoding="utf-8").read())
    assert data["rois"] == [] and p.place() is place and e.reference["place"] is place and set(e.reference["images"]) == {"ch525", "ch610"}
    saved = type(e.map).load(e.map.path).locations
    assert [x.kept for x in saved] == [{}, {"file": place.kept["file"], "turned": 0.0}]
    p.update_state()
    assert p.save.text() == "Replace reference"
    # the list
    t = p.table
    low = t.height()
    assert t.isRowHidden(0) and not t.isRowHidden(1)

    def click(row, double=False):
        at = t.visualItemRect(t.item(row, 1)).center()
        (QTest.mouseDClick if double else QTest.mouseClick)(t.viewport(), QtCore.Qt.MouseButton.LeftButton, pos=at)
    click(1)
    wait(p.list.caret.isChecked)
    assert not t.isRowHidden(0) and t.height() > low
    click(0)
    assert e.finder.file["place"] is e.map.locations[0] and e.reference["images"] == {}
    wait(lambda: not p.list.caret.isChecked())
    assert t.height() == low and t.isRowHidden(1)
    # found somewhere else: all locations of the setup move with it, if the user says so
    before = [dict(x.at) for x in e.map.locations]
    e.go({"x": 47.0})
    wait(lambda: abs(e.position()["x"] - 47) < 0.1)
    p.fill(select=1)
    asks, answers = [], [False, True]
    monkeypatch.setattr(find_panel, "go_on", lambda parent, title, words, yes: asks.append(words) or answers.pop(0))
    w.find.here.click()
    assert [x.at for x in e.map.locations] == before and "x +7.0 µm" in asks[0] and asks[0].startswith("Recommended: Cancel, and press Measure shift") and "are kept" in asks[0]
    assert [x.at for x in type(e.map).load(e.map.path).locations] == before
    w.find.here.click()
    assert len(asks) == 2
    assert [x.at["x"] - b["x"] for x, b in zip(e.map.locations, before)] == pytest.approx([7, 7], abs=0.05)
    said, yes = [], [False, True]
    monkeypatch.setattr(locations_panel, "go_on", lambda parent, title, words, button: said.append(words) or yes.pop(0))
    p.delete.click()
    assert len(e.map.locations) == 2 and "cannot be undone" in said[0]
    p.delete.click()
    assert p.place() is None and e.reference is None and "Choose one of 1" in p.list.none.text()


def test_order_of_the_laser_panel(twophoton_window):  # noqa: F811
    """The shutter, the power, one button for all PMTs, and their gains. The wavelength is in the settings."""
    from PySide6 import QtCore, QtWidgets
    w, p = twophoton_window, twophoton_window.laser
    w.show()
    QtWidgets.QApplication.processEvents()
    shutter = p.shutter if p.scan_shutter is None else p.scan_shutter
    heights = [x.mapTo(p, QtCore.QPoint(0, 0)).y() for x in (shutter, p.power, p.all_pmts, p.pmts[0][1], p.pmts[1][1])]
    assert heights == sorted(set(heights))
    assert not p.nm.isVisible() and not p.pmts[0][0].isVisible()
    w.show_settings("Recording")
    assert p.nm.isVisible()
    w.show_settings("Detectors")
    assert p.pmts[0][0].isVisible()
