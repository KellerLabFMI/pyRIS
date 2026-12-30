"""The warning about lost frames in the two-photon window."""

import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtWidgets  # noqa: E402

from labstyle import apply_style  # noqa: E402
from pyris.engine.twophoton.engine import TwoPhotonEngine  # noqa: E402
from pyris.gui.twophoton.window import TwoPhotonWindow  # noqa: E402
from test_twophoton_engine import make  # noqa: E402


@pytest.fixture
def window(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    w = TwoPhotonWindow(TwoPhotonEngine(make(tmp_path, lose_frames=[10, 11])))
    w.show()
    yield w
    w.close()
    app.processEvents()


def record(w):
    e = w.engine

    def until(done):
        end = time.time() + 20
        while not done():
            assert time.time() < end, e.log
            QtWidgets.QApplication.processEvents()
            time.sleep(0.005)
    until(lambda: e.state == "idle")
    e.session = {"subject_id": "M1"}
    until(w.rec_btn.isEnabled)
    w.rec_btn.click()
    until(lambda: e.state == "recording")
    during = bool(w._lost_box and w._lost_box.isVisible())
    until(lambda: e.state == "idle" and w._rec_t0 is None)
    return during


def test_warning_holds_up_nothing(window):
    assert record(window) is False
    box = window._lost_box
    assert box.isVisible() and not box.isModal() and box.text() == "S1-T1: 2 frames were lost"
    assert record(window) is True  # the next recording starts with the window still open
    assert box.text().splitlines() == ["S1-T1: 2 frames were lost", "S1-T2: 2 frames were lost"]
    box.close()
    record(window)
    assert box.text() == "S1-T3: 2 frames were lost"


def test_no_warning_without_lost_frames(window):
    window._warn_lost = lambda lost: pytest.fail("a warning")
    window.engine.last_result = {"files": ["S1-T1"], "problems": [], "lost": 0, "lost_in": {}, "frames": 1, "frames_planned": 1}
    window._recording_ended()
    assert window._lost_box is None
