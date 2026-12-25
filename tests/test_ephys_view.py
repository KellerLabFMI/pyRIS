"""What the live view of electrodes shows: only the chosen signals, filtered, held to look back. Nothing of it reaches a file."""

import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyris.engine.ephys.settings import ELECTRODES
from pyris.engine.ephys.view import Band, Held, Samples, usable
from pyris.engine.ephys import oefile
from test_electrodes import make  # noqa: F401  (a fixture)
from test_ephys import until
from test_ephys_window import make as make_window  # noqa: F401  (a fixture)
from test_reset_view import button_of, wheel

RATE = 5000.0


def loaded():
    until(Band.ready)


def samples(seconds=30, reference=""):
    """Four electrodes with 3 Hz, 40 Hz and a shift of the zero, one analog input with steps."""
    t = np.arange(round(seconds * RATE)) / RATE
    cfg = {**ELECTRODES, "channels": [*ELECTRODES["channels"][:4], ELECTRODES["channels"][32]], "reference": reference}
    x = np.stack([1000 + (k + 1) * 100 * np.sin(2 * np.pi * 3 * t) + 200 * np.sin(2 * np.pi * 40 * t) for k in range(4)] + [5000.0 * (t % 2 < 1)], axis=1)
    raw = np.round(x).astype(np.int16)
    return Samples(cfg, RATE, np.array([0.5] * 4 + [1e-3]),
                   lambda first, n, columns=None: raw[first:first + n, slice(None) if columns is None else columns].copy()), raw


def size(t, v, hz):
    """Of this frequency in the samples."""
    return 2 * np.abs(np.mean(v * np.exp(-2j * np.pi * hz * t)))


@pytest.mark.parametrize("band, slow, quick, zero", [((0, 0), 100, 200, 1000), ((10, 100), 9, 200, 0), ((0, 10), 100, 12, 1000), ((1, 0), 99, 200, 0)])
def test_electrodes_are_filtered_and_nothing_else(band, slow, quick, zero):
    loaded()
    s, raw = samples()
    t, v, end = s.picture(100000, 10000, 0, None, band)
    assert end == 100000 and v.shape == (10000, 5) and t[-1] == -1 / RATE
    assert size(t, v[:, 0], 3) == pytest.approx(slow / 2, abs=1.5) and size(t, v[:, 0], 40) == pytest.approx(quick / 2, abs=1.5)
    assert v[:, 0].mean() == pytest.approx(zero / 2, abs=1)
    assert np.array_equal(v[:, 4], (raw[90000:100000, 4] * 1e-3).astype(v.dtype))  # an analog input: a filter would make spikes of its steps
    assert np.array_equal(raw, samples()[1])


def test_a_filtered_picture_goes_on_where_the_last_one_ended():
    loaded()
    s, _ = samples()
    for reference in ("", "all"):
        s.cfg["reference"] = reference
        for end in range(60000, 90000, 731):
            t, v, last = s.picture(end, 15000, 300, [0, 2, 4], (5, 0))
        fresh = samples(reference=reference)[0].picture(end, 15000, 300, [0, 2, 4], (5, 0))
        assert last == fresh[2] and len(t) <= 302 and np.array_equal(t, fresh[0]) and np.allclose(v, fresh[1], atol=0.3)


def test_a_filter_that_makes_no_sense_is_none():
    assert usable((0, 0), 1000) == usable((-1, None), 1000) == usable((50, 10), 1000) == usable((600, 700), 1000) == (0, 0)
    assert usable((1, 700), 1000) == (1, 0) and usable((1, 100), 1000) == (1, 100)


def test_only_these_channels():
    s, raw = samples()
    for points in (0, 400):
        all_, some = s.picture(50000, 5000, points), s.picture(50000, 5000, points, [3, 1])
        assert np.array_equal(all_[1][:, [3, 1]], some[1]) and np.array_equal(all_[0], some[0])
    assert s.picture(50000, 5000, 0, [])[1].shape == (5000, 0)


def test_what_is_held_stays_and_can_be_looked_at_closely():
    s, raw = samples()
    h = Held(s, 100001, 80001)
    was = raw[20000:100001].copy()
    raw[:] = 0  # the memory is written over
    assert h.seconds == 80001 / RATE
    t, v = h.look(-2.0, -1.99, 0)
    assert len(t) == 50 and t[0] == pytest.approx(-2.0) and np.array_equal(v, was[70001:70051] * h.per_bit)
    for points in (1000, 300, 77, 10):  # also with stretches that do not begin where the memory did
        t, v = h.look(-99, 99, points)
        stretch = 2 * h.seconds / points
        assert -h.seconds <= t[0] < -h.seconds + 2 * stretch and -2 * stretch < t[-1] < 0 and len(t) <= points + 2
        assert v[:, 0].max() == pytest.approx(was[:, 0].max() * 0.5)
    assert all(len(x) == 0 for x in h.look(-3.0, -3.0, 100)) and h.look(5, 6, 100)[1].shape == (0, 5)


def test_a_signal_at_the_end_of_its_range_is_told(make):  # noqa: F811
    e = make(channels=[*ELECTRODES["channels"][:3], ELECTRODES["channels"][32]])
    e._ring[:100000] = 10
    e._ring[50000:50010, 1], e._ring[99000, 2], e._ring[:100000, 3] = 32767, -32767, 32767
    e._at[0] = 60000
    e.latest(5, points=300)
    assert e.at_the_limit() == ["CH2"]  # not ADC1: at an analog input that is a switch that is on
    e._at[0] = 100000
    e.latest(1, points=300)
    assert e.at_the_limit(1.0) == ["CH3"]


def test_there_is_nothing_to_hold_before_the_first_sample(make):  # noqa: F811
    e = make()
    assert e.hold() is None and e.at_the_limit() == []


# ------------------------------------------------------------------ in the window
def boxes(w):
    return {it.data(0, 0x0100): it for it in w.signals.choice._items()}


def test_the_chosen_signals_are_drawn_and_all_are_saved(make_window, tmp_path):  # noqa: F811
    from PySide6 import QtCore
    w = make_window(ELECTRODES, started_by="here")
    s = w.signals
    w.until(lambda: len(s.stacks["uV"].curves[0].getData()[0]))
    assert s.choice.text() == "40 of 40" and w.cfg["display"]["hidden"] == []
    for name in ("CH8", "CH25", *(f"ADC{k}" for k in range(2, 9))):
        boxes(w)[name].setCheckState(0, QtCore.Qt.CheckState.Unchecked)
    w.until(lambda: s.choice.text() == "31 of 40")
    assert w.cfg["display"]["hidden"] == ["CH8", "CH25", *(f"ADC{k}" for k in range(2, 9))]
    assert [len(x.rows) for x in s.stacks.values()] == [30, 1] and [r[2] for r in s.stacks["uV"].rows][6:8] == ["CH7", "CH9"]
    assert s.stacks["uV"].rows[7][0] == 8  # its colour is as it was
    boxes(w)["ADC1"].setCheckState(0, QtCore.Qt.CheckState.Unchecked)
    w.until(lambda: s.columns["V"] == [])
    assert not s.stacks["V"].plot.isVisible() and s.stacks["uV"].plot.getAxis("bottom").isVisible()  # the time is still there
    w.rec_btn.click()
    w.until(lambda: w.engine.now.get("total_s", 0) > 0.3)
    w.rec_btn.click()
    w.until(lambda: w.engine.recordings)
    assert len(oefile.read(next(tmp_path.rglob("S1-T*_LFP.dat")).with_suffix(""))["channels"]) == 40
    top = s.choice.tree.topLevelItem(0)
    top.setCheckState(0, QtCore.Qt.CheckState.Unchecked)
    w.until(lambda: "No signal is chosen" in s.words.text())
    assert not s.stacks["uV"].plot.isVisible()


def test_the_view_is_filtered_and_turned_over(make_window):  # noqa: F811
    w = make_window(ELECTRODES, started_by="here")
    s, panel = w.signals, w.source.band
    curve = s.stacks["uV"].curves[0]
    w.until(lambda: w.engine.now.get("pos", 0) > 3 * w.engine.rate and len(curve.getData()[0]))
    assert s.words.text() == ""
    panel.inputs["low"].setValue(300)
    assert w.cfg["display"]["band_hz"] == [300, 0]
    w.until(lambda: s.words.text() == "Electrodes from 300 Hz")
    panel.inputs["high"].setValue(6000)
    panel.inputs["negative_up"].click()
    w.until(lambda: s.words.text() == "Electrodes 300 Hz to 6000 Hz, negative upwards")
    t, v, _ = w.engine.latest(2.0, 0, [0], (300, 6000))
    whole = w.engine.latest(2.0, 0, [0])[1]
    assert np.std(v) < 0.5 * np.std(whole)  # without the slow oscillation
    assert w.cfg["display"]["negative_up"] and w.engine.cfg["electrodes"]["low_hz"] == ELECTRODES["electrodes"]["low_hz"]


@pytest.mark.parametrize("electrodes", [True, False])
def test_the_view_can_be_paused_and_looked_at_while_the_recording_goes_on(make_window, electrodes):  # noqa: F811
    w = make_window(ELECTRODES, started_by="here") if electrodes else make_window(started_by="here")
    s = w.signals
    curve = s.stacks["uV"].curves[0] if electrodes else s.lines[0][1].curve
    plot = s.stacks["uV"].plot if electrodes else s.lines[0][0]
    other = s.stacks["V"].plot if electrodes else s.lines[2][0]
    w.until(lambda: w.engine.now.get("pos", 0) > 1.2 * w.engine.rate)  # the time before the start is there
    w.rec_btn.click()
    s.boxes["seconds"].setValue(1.0) if electrodes else s.seconds.setValue(1.0)
    w.until(lambda: w.engine.now.get("total_s", 0) > 2)
    s.pause.button.click()
    axis = next(p for p in reversed(s.pause.plots) if p.getAxis("bottom").isVisible()).getAxis("bottom")
    assert axis.labelText.startswith("Paused at ") and s.pause.button.toolTip() == "Go on with the live view"
    at = w.engine.now["total_s"]
    w.until(lambda: s.pause._drawn)
    x, y = (np.array(a) for a in curve.getData())
    w.until(lambda: w.engine.now["total_s"] > at + 0.5)
    assert np.array_equal(curve.getData()[1], y, equal_nan=True) and plot.vb.viewRange()[0] == pytest.approx([-1, 0])
    button = button_of(s.graphs, s.pause.reset)
    assert not button.isVisible()
    wheel(s.graphs, other.vb)  # over another plot
    first, last = plot.vb.viewRange()[0]
    assert button.isVisible() and last - first < 0.8 and other.vb.viewRange()[0] == pytest.approx([first, last])
    w.until(lambda: len(curve.getData()[0]) and not np.array_equal(curve.getData()[0], x))
    plot.vb.setXRange(-2.0, -1.5, padding=0)  # back in time
    w.until(lambda: np.nanmin(curve.getData()[0]) < -1.9)
    button.click()
    assert plot.vb.viewRange()[0] == pytest.approx([-1, 0]) and not button.isVisible()
    s.pause.button.click()
    assert axis.labelText == "Time (s)" and s.pause.button.toolTip().startswith("Pause the view")
    now = np.array(curve.getData()[1])
    w.until(lambda: not np.array_equal(curve.getData()[1], now))
    assert s.pause.held is None and not any(plot.vb.state["mouseEnabled"])
    w.rec_btn.click()
    w.until(lambda: w.engine.recordings and w.engine.recordings[0]["status"] == "Saved")


def test_the_window_tells_what_is_at_the_end_of_its_range(make_window):  # noqa: F811
    w = make_window(ELECTRODES, started_by="here")
    w.until(lambda: w.engine.now.get("pos", 0) > 1000)
    assert w.limit_state.isHidden()
    w.engine.at_the_limit = lambda: [f"CH{k}" for k in range(1, 9)]
    w.until(lambda: not w.limit_state.isHidden())
    assert w.limit_state.text() == "At the end of the range: CH1, CH2, CH3, CH4, CH5, CH6 and 2 more"
    del w.engine.at_the_limit
    w.until(w.limit_state.isHidden)
