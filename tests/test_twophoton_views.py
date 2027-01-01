"""The two parts of the first page of the two-photon window: the viewer, and the settings in one list (issue #850)."""

import time
from pathlib import Path

import numpy as np
import pytest
import yaml
from PySide6 import QtWidgets
from test_twophoton_engine import light, make

from pyris.engine.twophoton.engine import TwoPhotonEngine


@pytest.fixture
def window(tmp_path):
    from labstyle import apply_style
    from pyris.gui.twophoton.window import TwoPhotonWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    e = TwoPhotonEngine(make(tmp_path, rig="rig4-2p"))
    e.wait_ready()
    w = TwoPhotonWindow(e)
    w.resize(1920, 1040)
    w.show()
    app.processEvents()

    def until(done, seconds=60):
        end = time.monotonic() + seconds
        while not done():
            assert time.monotonic() < end, e.log
            app.processEvents()
            time.sleep(0.005)
    w.until = until
    yield w
    w._may_close = True
    w.close()
    app.processEvents()


def test_one_list_of_settings_and_the_same_page_on_the_left(window):
    w = window
    assert w.viewer.isVisible() and not w.system.isVisible()
    assert w.system.names == ["Recording", "Scan", "Piezo layers", "Z series", "Averaging", "Filters", "Detectors", "Stage", "Monitor flicker", "PSF"]
    assert not w.psf_place.made
    for name in w.system.names:
        w.show_settings(name)
        assert w.system.isVisible() and not w.viewer.isVisible()
        assert w.system.section == name
    assert w.psf_place.made and "PSF" not in w.PAGES
    w.show_page("Devices")
    assert not w.view_switch.isVisible()
    w.show_page("PSF")  # as other windows ask for it
    assert w.view_switch.isVisible() and w.psf.isVisible()
    w.view_btns["Viewer"].click()
    assert w.viewer.isVisible()
    # what stands here is not under Program settings as well
    assert not {"Averaging", "Z series", "Image view"} & {s[0] for s in w.settings.sections}


def test_settings_apply_at_once_and_are_kept(window):
    w, e = window, window.engine
    w.show_settings("Averaging")
    lines = next(f for f in w.live_fields["Averaging"].fields if f.path == ("averaging", "lines"))
    assert w.acq.lines_cell.isHidden()
    lines.widget.click()
    assert e.cfg["averaging"]["lines"] and w.acq.lines_cell.isVisible()
    kept = [yaml.safe_load(p.read_text(encoding="utf-8")) for p in Path(e.cfg["_path"]).parent.glob("*.yaml") if p.name != "rig.yaml"]
    assert any((k or {}).get("averaging", {}).get("lines") for k in kept), kept


def test_auto_goes_to_the_brightest_pixel_and_its_limits_stay_when_it_is_off(window):
    p = window.panels[0]
    dark = np.random.default_rng(1).normal(100, 10, (400, 750)).astype(np.int16)
    one = dark.copy()
    one[200, 300] = 20000
    assert p.auto.isChecked() and p.auto.text() == "Auto"
    p.show_frame(one, (0, 0, 750, 400), 1)
    window.until(lambda: p.levels()[1] > 15000)  # a single bright pixel makes the rest dark
    window.until(lambda: p.white.text() == f"White {p._levels[1]:,.0f}")
    p.show_frame(dark, (0, 0, 750, 400), 1)

    def shown():
        p.show_frame(dark, (0, 0, 750, 400), 1)
        return p.levels()[1] < 200
    window.until(shown)
    p.auto.click()
    at = p.levels()
    p.show_frame(one, (0, 0, 750, 400), 1)
    QtWidgets.QApplication.processEvents()
    assert p.levels() == at and not p.auto.isChecked()
    p.full_btn.click()
    assert p.levels() == (0, 32767) and p.black.text() == "Black 0" and p.white.text() == "White 32,767"


def test_place_and_what_can_be_hidden(window):
    w, e = window, window.engine
    assert not w.stage.isVisible() and w.place.saved.count() == 0 and not w.place.go.isEnabled()
    w.place.more.click()
    assert w.stage.isVisible() and w.locations.isVisible() and e.cfg["display"]["places"]
    w.place.more.click()
    assert not w.stage.isVisible() and not e.cfg["display"]["places"]
    e.save_location("A")
    w.locations.fill(select=0)
    w.place.update_state()
    assert w.place.saved.currentText() == w.locations.map.locations[0].name
    assert [x.text() for x in w.place.values.values()] == [w.stage.values[a].text() for a in w.place.values]
    # Go to moves the stage, so it can be stopped whether the panel Stage is open or not
    w.stage.update_state()
    w.place.update_state()
    assert not w.stage.stop.isHidden() and w.place.stop.isVisible() and w.place.stop.isEnabled()
    stopped = []
    w.stage.stop.clicked.connect(lambda: stopped.append(1))
    w.place.stop.click()
    assert stopped
    w.place.more.click()
    assert w.stage.stop.isVisible() and not w.place.stop.isVisible()
    w.place.more.click()
    # the traces give their room to the images
    high = w.panels[0].height()
    w.rois.hide_btn.click()
    w.until(lambda: w.panels[0].height() > high)
    assert not w.strip.isVisible() and not e.cfg["display"]["traces"] and w.rois.hide_btn.text() == "Show traces"
    w.rois.hide_btn.click()
    assert w.strip.isVisible()


def test_a_region_is_drawn_on_the_viewer(window):
    w = window
    before = w.cfg["acquisition"]["roi"]
    w.show_settings("Scan")
    w.draw_btn.click()
    assert w.viewer.isVisible() and w.region_bar.isVisible()
    use, cancel = w.region_bar.findChildren(QtWidgets.QPushButton)
    cancel.click()
    assert not w.region_bar.isVisible() and w.cfg["acquisition"]["roi"] == before and not w.draw_btn.isChecked()
    w.draw_btn.click()
    use.click()
    assert not w.region_bar.isVisible() and w.cfg["acquisition"]["roi"]


def test_top_bar_says_how_far_and_whether_data_was_lost(window):
    w, e = window, window.engine
    e.session = {"subject_id": "M1", "state": "awake"}
    light(e)
    w.acq.duration.setValue(1)
    assert not w.lost.isVisible()
    seen = []
    w.rec_btn.click()
    w.until(lambda: seen.append(w.counter.text()) or e.last_result is not None and e.state == "idle")
    assert any(x.endswith("of 00:01") for x in seen), set(seen)
    assert w.lost.isVisible() and w.lost._said[1] == "No data lost"
    w._show_lost(3)
    assert w.lost._said[1] == "3 frames lost"
    w._live()  # nothing is saved, so nothing is said about it
    assert not w.lost.isVisible()
