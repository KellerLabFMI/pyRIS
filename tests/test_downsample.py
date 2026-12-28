"""How many points of the signals of the ephys page and of Playback are drawn."""

import numpy as np
import pytest
from test_ephys_window import make  # noqa: F401

from pyris.engine.ephys.settings import ELECTRODES, EPHYS
from pyris.gui.downsample import KEEP_PERCENT, KEY, Downsample


@pytest.fixture
def box():
    from PySide6 import QtWidgets
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    boxes = []

    def of(shown, changed=lambda: None):
        boxes.append(Downsample(shown, changed))
        return boxes[-1]
    yield of
    for b in boxes:
        b.deleteLater()
    app.processEvents()


def choose(d, percent):
    d.box.setCurrentIndex(d.box.findData(percent))
    d.box.activated.emit(d.box.currentIndex())


def test_the_strongest_is_the_usual_one(box):
    assert EPHYS["display"][KEY] == ELECTRODES["display"][KEY] == 1 == KEEP_PERCENT[-1]
    assert box({}).box.currentData() == 1 and box({KEY: 25}).box.currentData() == 25


def test_the_points_of_a_trace(box):
    shown, changed = {}, []
    d = box(shown, lambda: changed.append(1))
    assert d.points(150000, 1000) == 1500
    assert d.points(30000, 1000) == 500 == d.points(30, 1000)  # never fewer than one for two pixels: the line would look different
    choose(d, 100)
    assert shown == {KEY: 100} and changed == [1]
    assert d.points(150000, 1000) == 2000  # nor more than two for one: nobody could see them
    d.name(30000)
    assert d.box.itemText(0) == "100 % (30,000 Hz)" and d.box.itemText(6) == "1 % (300 Hz)"


@pytest.mark.parametrize("defaults", [EPHYS, ELECTRODES])
def test_the_live_traces_follow_it_and_keep_every_peak(make, defaults):  # noqa: F811
    w = make(defaults, started_by="here")
    asked, latest = [], w.engine.latest
    w.engine.latest = lambda seconds, points, *more: (asked.append(points), latest(seconds, points, *more))[1]
    w.until(lambda: len(asked) > 2 and w.engine.now.get("pos", 0) > 2 * w.engine.rate)
    few = asked[-1]
    choose(w.signals.keep, 100)
    n = len(asked)
    w.until(lambda: len(asked) > n + 2)
    assert few < asked[-1] <= 2 * max(400, w.signals.graphs.width()) and w.cfg["display"][KEY] == 100
    t, v, end = latest(1.0, points=few)
    span = len(t) // 2 * round((t[2] - t[0]) * w.engine.rate)
    w.engine._newest = lambda seconds: (end, span)  # the same samples: the board goes on, and the next ones can have other peaks
    _, whole, _ = latest(1.0)
    assert len(t) <= few + 2 and len(whole) == span and np.allclose(v.max(axis=0), whole.max(axis=0))
    assert np.allclose(v.min(axis=0), whole.min(axis=0))
