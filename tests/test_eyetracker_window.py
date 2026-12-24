"""The window of the eye tracker, with simulated devices."""

import copy
import time

import pytest

from pyris.engine.eyetracker.engine import EyeTrackerEngine
from pyris.engine.eyetracker.settings import EYETRACKER


@pytest.fixture
def window(tmp_path):
    from PySide6 import QtWidgets

    from pyris.gui.eyetracker.window import EyeTrackerWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cfg = copy.deepcopy(EYETRACKER)
    cfg.update(save_folder=str(tmp_path / "data"), test_stack_id_folder=str(tmp_path / "ids"), min_free_disk_gb=0,
               _path=str(tmp_path / "rig.yaml"))
    cfg["simulation"].update(first_s=1.5, high_s=2.0, period_s=5.0)
    w = EyeTrackerWindow(EyeTrackerEngine(cfg))
    w.show()

    def until(done, seconds=15):
        end = time.monotonic() + seconds
        while not done():
            assert time.monotonic() < end, "took too long"
            app.processEvents()
            time.sleep(0.003)
    w.until = until
    yield w
    w._may_close = True
    w.close()
    w.deleteLater()
    app.processEvents()


def test_it_listens_by_itself_and_shows_the_pupil(window):
    w = window
    w.until(lambda: w.state_shown() == ("idle", "Listening, not saving"))
    w.until(lambda: w.state_shown() == ("active", "Recording") and "S1-T1 " in w.counter.text())
    w.until(lambda: w.pupil.isVisible() and "Pupil" in w.now.text() and "images saved" in w.counter.text())
    assert not w.region_rows["pad"][1].isEnabled() and not w.what.isEnabled()
    w.until(lambda: w.table.rowCount() == 1)
    assert w.table.item(0, 1).text() == "S1-T1" and w.problem_text() == ""


def test_regions_are_drawn_on_the_image_and_removed(window):
    w = window
    w.until(lambda: w.region_rows["pad"][1].isEnabled())
    w._draw_region("pad")
    assert w.region_rows["pad"][1].text() == "Cancel"
    w.image.roi_drawn.emit("rect", 86.0, 234.0, 10.2, 170.0)  # from the lower right corner
    assert w.cfg["regions"]["pad"] == [10, 170, 76, 64] and w.boxes["pad"][0].isVisible()
    w.until(lambda: w.engine.latest() and w.engine.latest()[2].x > 0)
    w._draw_region("pupil")
    w.image.roi_drawn.emit("rect", 10.0, 10.0, 12.0, 12.0)
    assert w.cfg["regions"]["pupil"] is None and "at least" in w.state_label.text()
    w.region_rows["pad"][2].click()
    assert w.cfg["regions"]["pad"] is None and not w.boxes["pad"][0].isVisible()


def test_settings_of_the_tracker(window, tmp_path):
    w = window
    w.numbers["min_diameter"].setValue(200)  # above the largest one
    assert w.cfg["tracker"]["min_diameter"] == 12 and w.numbers["min_diameter"].value() == 12
    w.numbers["max_diameter"].setValue(90)
    assert w.what_note.isHidden()
    w.what.setCurrentIndex(1)
    assert w.cfg["save"]["images"] == "check" and not w.what_note.isHidden()
    w.engine.save_settings()
    from pyris.engine.config import load_config
    (tmp_path / "rig.yaml").write_text("rig: {engine: eyetracker}\n")
    cfg = load_config(tmp_path / "rig.yaml")
    assert cfg["tracker"]["max_diameter"] == 90 and cfg["save"]["images"] == "check"
