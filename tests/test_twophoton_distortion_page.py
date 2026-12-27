"""The page Image distortion, the button Undistort and the corrected images of the Data viewer, with the simulated miniscope."""

import os
import time

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_detach_everywhere import left_out  # noqa: E402
from test_twophoton_engine import light, make  # noqa: E402
from test_twophoton_mems import new_setup  # noqa: E402

from pyris.engine.playback import Region  # noqa: E402
from pyris.engine.twophoton.engine import TwoPhotonEngine  # noqa: E402


def app_and_until():
    from PySide6 import QtWidgets
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def until(done, seconds=60, what=lambda: ""):
        end = time.monotonic() + seconds
        while not done():
            assert time.monotonic() < end, what()
            app.processEvents()
            time.sleep(0.005)
    return app, until


def middle(region):
    x, y = np.asarray(region.corners).mean(axis=0) if region.shape == "polygon" else (region.x, region.y)
    return float(x), float(y)


def test_from_the_grid_to_the_data_viewer(tmp_path):
    _, until = app_and_until()
    from pyris.gui.twophoton.window import TwoPhotonWindow
    e = TwoPhotonEngine(new_setup(tmp_path))
    w = TwoPhotonWindow(e)
    try:
        w.resize(1600, 1000)
        w.show()
        until(lambda: e.state == "idle")
        light(e)
        until(lambda: not w.straight_btn.isEnabled())  # nothing was measured yet
        w.show_page("Image distortion")
        until(lambda: w.distortion_place.page is not None)
        p = w.distortion_place.page
        until(lambda: p.live.isEnabled())
        w.detach.find()
        assert not left_out(w)  # each panel can go into a window of its own
        p.live.click()
        until(lambda: e.state == "live" and e.latest_frame(0) is not None and p.take.isEnabled())
        p.take.click()
        until(lambda: e.distortion.number == 1 and not e.distortion.busy and e.state == "idle")
        assert e.distortion.now is not None, e.distortion.why
        until(lambda: p.keep.isEnabled() and "crossings" in p.result.text())
        n = len(e.distortion.points)
        p._choose(n // 2)
        p._remove()
        assert len(e.distortion.points) == n - 1 and e.distortion.error == ""
        until(lambda: p.keep.isEnabled())
        p.keep.click()
        until(lambda: e.distortion.usable and w.straight_btn.isEnabled())

        w.show_page("Acquire")
        assert w.straight_btn.isChecked()
        w._live()
        until(lambda: e.state == "live" and w.panels[0].correction is not None)
        w.straight_btn.click()
        until(lambda: w.panels[0].correction is None and not e.distortion.on)
        w.straight_btn.click()
        until(lambda: w.panels[0].correction is not None and e.distortion.on)
        e.stop()
        until(lambda: e.state == "idle")
        e.start_recording()
        until(lambda: e.state == "idle")

        w.show_page("Playback")
        v = w.playback
        until(lambda: v._rec is not None and v._frames, what=lambda: v.status.text())
        assert v.straight_btn.isVisibleTo(v) and v._straight is not None
        movie, c, roi = v._rec.movies[0], v._straight, v._rec.movies[0].sensor_region()
        raw = Region("edge", "rect", 12, 12, width=8, height=8)
        v._add_region(raw)
        assert e.player.regions[-1].shape == "rect" and (e.player.regions[-1].x, e.player.regions[-1].y) == (12, 12)  # traces come from the pixels of the file
        shown = v._shown_regions()[-1]
        assert middle(shown) == pytest.approx((c.to_corrected([[12 + roi[0], 12 + roi[1]]]) - roi[:2])[0], abs=0.3)
        assert np.hypot(middle(shown)[0] - 12, middle(shown)[1] - 12) > 0.5
        x, y = middle(shown)
        v._region_drawn("rect", x - 4, y - 4, x + 4, y + 4)  # drawn over it on the corrected image: the same place in the file
        assert middle(v.regions[-1]) == pytest.approx((12, 12), abs=0.3)
        v._region_moved(len(v.regions) - 1, x + 5, y, [(a + 5, b) for a, b in v._shown_regions()[-1].corners])
        until(lambda: middle(v.regions[-1])[0] > 14)
        assert middle(v._shown_regions()[-1]) == pytest.approx((x + 5, y), abs=0.3)
        v.straight_btn.click()
        assert v._straight is None and middle(v._shown_regions()[0]) == (12, 12)
        v.straight_btn.click()
        assert v._straight is c
        v._show_flyback(True)  # those lines are no part of the field
        assert v._straight is None
        v._show_flyback(False)
        assert v._straight is c and movie.frame(0).shape[1] == movie.width
        assert not w.problems.isVisible()
    finally:
        w._may_close = True
        w.close()


def test_other_setups_have_nothing_of_it(tmp_path):
    _, until = app_and_until()
    from pyris.gui.twophoton.window import TwoPhotonWindow
    e = TwoPhotonEngine(make(tmp_path))
    w = TwoPhotonWindow(e)
    try:
        w.show()
        until(lambda: e.state == "idle")
        assert "Image distortion" not in w.PAGES and not w.straight_btn.isVisibleTo(w) and not e.distortion.there
    finally:
        w._may_close = True
        w.close()


def test_the_curve_of_the_lens_is_typed_as_pairs():
    app_and_until()
    from pyris.gui.settings_page import _Field
    f = _Field("lens.curve", "Curve", "points")
    f.show([[0, 240], [5, 105.5]])
    assert f.widget.text() == "0 240; 5 105.5" and f.value() == [[0, 240], [5, 105.5]]
    f.widget.setText("0 240; 5")
    with pytest.raises(ValueError, match="pairs"):
        f.value()
