"""The units that the spike sorting finds: their numbers, in the window and in the file of a recording, and what a click on one of their spikes shows."""

import csv

import numpy as np
import pytest
from PySide6 import QtCore, QtTest
from test_electrodes import make, until  # noqa: F401
from test_ephys import spikes
from test_ephys_window import make as window  # noqa: F401

from pyris.engine.ephys import detectors
from pyris.engine.ephys.settings import ELECTRODES
from pyris.engine.ephys.sorting import KEPT, Sorter
from pyris.engine.ephys.units import INTERVALS_MS, Units, shape_of

RATE = 30000.0
GROUP = "CH4, CH11, CH17, CH24"  # each near another of the simulated cells
CELLS = {"name": "Cells", "kind": "spikes", "channel": GROUP, "on": True, "learn_s": 0.5, "learn_spikes": 150}  # from 60, only two units are found now and then


def test_rate_and_intervals():
    u = Units(RATE, since=29999)  # known from 1 s on
    for ms in (900, 1100, 1101.5, 1141.5, 1200, 16000):
        u.add(1, round(ms * 30))
    u.add(2, 15 * 30000)
    u.add(0, 15 * 30000 + 1)  # fits no unit
    one, two = u.numbers(21 * 30000)  # 20 s later
    assert (one.unit, one.spikes, one.rate_hz, one.now_hz) == (1, 5, pytest.approx(0.25, rel=1e-4), 0.1)  # the one before does not count
    assert one.short_percent == 25 and len(one.intervals) == INTERVALS_MS
    assert {k: n for k, n in enumerate(one.intervals.tolist()) if n} == {1: 1, 40: 1, 58: 1}  # the one of 14.8 s is beyond the end
    assert (two.spikes, two.short_percent, two.now_hz) == (1, None, 0.1)
    early = Units(RATE)
    early.add(1, 15000)
    assert early.numbers(30000)[0].now_hz == pytest.approx(1)  # of the one second that there was


def test_shape_of_a_waveform():
    t = np.arange(42) / 30
    y = -100 * np.exp(-((t - 0.4) / 0.1) ** 2) + 40 * np.exp(-((t - 0.8) / 0.15) ** 2)
    s = shape_of(np.stack([0.3 * y, y], axis=1), RATE)
    assert s.channel == 1 and s.peak == pytest.approx(-100, abs=1) and s.width_ms == pytest.approx(0.4, abs=0.04)
    assert shape_of(np.stack([np.minimum(y, 0) - 1 + 0.01 * t], axis=1), RATE).width_ms is None  # still rising at its end


def test_the_waveform_of_each_spike_is_kept():
    y, at, _ = spikes(round(6 * RATE), 200)
    d = detectors.make({"kind": "spikes", "learn_spikes": 60}, RATE)
    s = d.sorter
    for i in range(0, len(y), 100):
        d.feed(y[i:i + 100], i)
        until(lambda: s.model is not None or not s._fitting)
    v = s.view()
    assert len(v["points"]) >= 180 and (np.diff(v["points"][:, 3]) > 0).all() and set(v["points"][:, 2]) <= {0, 1, 2}
    mine = v["points"][v["points"][:, 2] == 1]
    waves = np.stack([s.wave(k) for k in mine[:, 3].astype(int)])
    assert np.abs(waves.mean(axis=0) - v["means"][1]).max() < 1e-3 and np.abs(waves.std(axis=0) - v["spreads"][1]).max() < 1e-3
    assert 5 < np.median(v["spreads"][1]) < 15  # noise of 10, filtered
    assert s.wave(int(mine[0, 3]) + 1) is None
    s.begin()  # Stop and Listen: the samples are counted from 0 again
    again = s.view()
    assert (again["points"][:, 3] < 0).all() and again["since"] == -1 and again["begun"] == 1 and again["means"].keys() == v["means"].keys()
    assert np.array_equal(s.wave(int(again["points"][5, 3])), s.wave(int(v["points"][5, 3] - v["points"][0, 3] + again["points"][0, 3])))
    s.learn()
    assert s.view()["since"] is None and len(s.view()["points"]) == 0 and s.wave(int(again["points"][0, 3])) is None


def test_only_the_newest_spikes_are_kept():
    s, rng = Sorter(30, 1), np.random.default_rng(1)
    for k in range(KEPT + 100):
        s.add(-100 + rng.normal(0, 5, 20), k)
        until(lambda: s.model is not None or not s._fitting)
    assert s.wave(99) is None and s.wave(100) is not None and s.wave(KEPT + 99) is not None and len(s.view()["points"]) == KEPT


@pytest.mark.parametrize("again", [False, True])
def test_the_numbers_of_a_recording_are_in_a_file(make, tmp_path, again):  # noqa: F811
    e = make(started_by="here", event_detectors=[CELLS], closed_loop={"on": False, "rules": []}, recorder={"pre_s": 0.0, "post_s": 0.0})
    e.listen()
    until(lambda: len(e.numbers_of_units("Cells")) >= 3)
    e.record()
    until(lambda: e.now.get("total_s", 0) > 2)
    if again:  # unit 1 may be another cell now: what is counted begins anew
        e.learn("Cells")
        until(lambda: not e.numbers_of_units("Cells"))
        until(lambda: len(e.numbers_of_units("Cells")) >= 3 and min(n.spikes for n in e.numbers_of_units("Cells")) > 3)
    e.end_recording()
    until(lambda: e.recordings)
    assert (e.recordings[0]["status"], e.recordings[0]["problems"]) == ("Saved", [])
    folder = tmp_path / "records" / "0"
    with open(folder / "S1-T1_LFP_units.csv", encoding="utf-8", newline="") as f:
        units = list(csv.DictReader(f))
    with open(folder / "S1-T1_LFP_events.csv", encoding="utf-8", newline="") as f:
        events = [r for r in csv.DictReader(f) if r["kind"] == "spike"]
    assert len(units) >= 3 and {u["electrodes"] for u in units} == {GROUP} and {u["peak_unit"] for u in units} == {"uV"}
    for u in units:
        mine = [r for r in events if r["unit"] == u["unit"] and int(r["sample"]) >= 0]  # one just before the file is among the events: it was found after the start
        if again:
            assert 0 < int(u["spikes"]) < len(mine) or int(u["unit"]) > 3
            continue
        assert int(u["spikes"]) == len(mine)
        assert float(u["peak"]) == pytest.approx(np.mean([float(r["value"]) for r in mine]), rel=1e-3)
        assert 0.5 < len(mine) / float(u["rate_hz"]) / e.recordings[0]["seconds"] < 1.5
        # The clear units have 0.3 to 0.5 ms. The weakest cell is far from these electrodes: of only a few spikes it had up to 1.3 ms, in 11 of 3100 simulated recordings
        assert u["trough_to_peak_ms"] == "" or 0.2 <= float(u["trough_to_peak_ms"]) <= (0.6 if float(u["peak"]) < -40 else 1.4)


def test_without_units_there_is_no_file(make, tmp_path):  # noqa: F811
    e = make(started_by="here", closed_loop={"on": False, "rules": []}, recorder={"pre_s": 0.0, "post_s": 0.0},
             event_detectors=[{**CELLS, "learn_spikes": 5000}])
    e.listen()
    e.record()
    until(lambda: e.now.get("total_s", 0) > 1)
    e.end_recording()
    until(lambda: e.recordings)
    assert e.recordings[0]["problems"] == [] and not list((tmp_path / "records").rglob("*_units.csv"))


def test_the_numbers_begin_again_with_listen_and_the_units_stay(make):  # noqa: F811
    e = make(started_by="here", event_detectors=[CELLS], closed_loop={"on": False, "rules": []})
    e.listen()
    until(lambda: len(e.numbers_of_units("Cells")) >= 3)
    mean = next(v for v in e.now["detectors"])["sorting"]["means"][1]
    e.stop()
    e.listen()
    assert sum(n.spikes for n in e.numbers_of_units("Cells")) < 20
    until(lambda: e.now.get("detectors") and (p := e.now["detectors"][0]["sorting"]["points"])[p[:, 2] == 1][-1, 3] > 0)  # one of unit 1 after Listen
    s = e.now["detectors"][0]["sorting"]
    assert s["since"] == -1 and np.abs(s["means"][1] - mean).max() < 30
    at = int(s["points"][s["points"][:, 2] == 1][-1, 3])
    e.look_at_spike("Cells", at)
    until(lambda: e.spike is not None)
    assert e.spike[:2] == ("Cells", at) and np.corrcoef(e.spike[2], s["means"][1])[0, 1] > 0.8
    until(lambda: e.around_spike("CH4", at, 0.1, (300.0, 6000.0))[2])
    t, y, _ = e.around_spike("CH4", at, 0.1, (300.0, 6000.0))
    assert len(t) == 6000 and t[3000] == pytest.approx(0, abs=1e-9)
    n = 4  # electrodes of the group: the waveform begins 0.4 ms before the spike, and is the same signal
    wave = e.spike[2].reshape(-1, n)[:, 0]
    assert np.abs(y[3000 - 12:3000 - 12 + len(wave)] - wave).max() < 12
    assert e.around_spike("CH4", -5, 0.1, (300.0, 6000.0)) is None  # of the time before Listen


# ------------------------------------------------------------------ the window
def test_a_click_on_a_dot_shows_that_spike_and_its_unit(window):  # noqa: F811
    w = window(ELECTRODES, started_by="here", event_detectors=[CELLS], closed_loop={**ELECTRODES["closed_loop"], "on": False, "rules": []})
    a, v = w.answers, w.answers.units
    w.resize(1500, 950)
    a.tabs.setCurrentIndex(1)
    assert v.isVisibleTo(a) and not a.plots.isVisibleTo(a)
    w.until(lambda: [v.table.item(k, 0).text() for k in range(v.table.rowCount())][:3] == ["1", "2", "3"], 30)  # a unit is in the table with its first spike after the learning
    assert v.band.path().isEmpty()
    assert not v.trace.isVisibleTo(v) and not v.intervals.isVisibleTo(v)
    assert len(v.means) >= 3

    def click(x, y):
        box = v.space.getPlotItem().vb
        QtTest.QTest.mouseClick(v.space.viewport(), QtCore.Qt.MouseButton.LeftButton, pos=v.space.mapFromScene(box.mapViewToScene(QtCore.QPointF(x, y))))
    points = v.view["sorting"]["points"]
    x, y, unit, at = points[points[:, 2] == 1][-1]
    w.until(lambda: abs(v.space.getPlotItem().vb.viewRange()[0][0]) > 1)  # drawn
    click(x, y)
    assert v.chosen is not None and v.chosen[1] == 1
    w.until(lambda: v._wave is not None and v._trace is not None and v._trace[3])
    w.until(lambda: not v._soon.isActive())
    assert v.wave.isVisible() and len(v._wave) == 42 and v.trace.isVisibleTo(v) and v.intervals.isVisibleTo(v)
    t, whole = v._trace[1], v._trace[3]
    assert whole and t[0] == pytest.approx(-0.5, abs=1e-3) and t[-1] == pytest.approx(0.5, abs=1e-3)
    channel = v.trace.getPlotItem().getAxis("bottom").labelText
    assert channel.startswith(GROUP.split(", ")[int(np.argmin(v._mean(1).min(axis=0)))]) and "from this spike" in channel
    assert v.table.selectedItems()[0].text() == "1"
    box, spread = v.band.path().boundingRect(), v.view["sorting"]["spreads"][1].reshape(-1, 4)
    assert box.top() == pytest.approx((v._mean(1) - spread).min()) and box.bottom() == pytest.approx((v._mean(1) + spread).max())
    low, top = v.waves.getPlotItem().vb.viewRange()[1]
    assert low < box.top() and box.bottom() < top
    assert len(v.ring.data) == 1
    box = v.trace.getPlotItem().vb
    for again in (v.reset.reset, lambda: v.table.cellClicked.emit(1, 0)):  # the button, or the newest spike of another unit
        box.setXRange(-0.1, 0.1, padding=0)
        box.sigRangeChangedManually.emit(box.mouseEnabled())  # as by the mouse wheel
        assert v.reset.changed
        again()
        w.until(lambda: box.viewRange()[0] == pytest.approx([-0.5, 0.5]))
        assert not v.reset.changed
    assert v.chosen[1] == 2 and v.chosen[0] == max(k for *_, u, k in v.view["sorting"]["points"] if u == 2)
    (left, right), (low, top) = v.space.getPlotItem().vb.viewRange()
    dots = np.column_stack(v.dots.getData()) - (left, low)
    empty = max(((x, y) for x in np.linspace(0.02, 0.98, 25) for y in np.linspace(0.02, 0.98, 25)),  # where no dot is near
                key=lambda at: np.hypot(*(dots / (right - left, top - low) - at).T).min())
    click(left + empty[0] * (right - left), low + empty[1] * (top - low))
    assert v.chosen is None and not v.trace.isVisibleTo(v) and not v.table.selectedItems() and not len(v.ring.data)
    assert v.band.path().isEmpty()
    v.choose_unit(1)
    w.engine.stop()  # what is shown stays, and can be looked at
    v.choose_unit(2)
    w.until(lambda: v._trace is not None and v._trace[3])
    a.learn_btn.click()
    assert v.table.rowCount() == 0 and v.chosen is None and not v.means


def test_a_spike_from_too_long_ago_shows_the_newest_one_of_its_unit(window, monkeypatch):  # noqa: F811
    w = window(ELECTRODES, started_by="here", event_detectors=[CELLS], closed_loop={**ELECTRODES["closed_loop"], "on": False, "rules": []})
    v = w.answers.units
    w.answers.tabs.setCurrentIndex(1)
    w.until(lambda: v.table.rowCount() >= 3, 30)
    points = v.view["sorting"]["points"]
    first, last = (int(k) for k in points[points[:, 2] == 1][[0, -1], 3])
    around = w.engine.around_spike
    monkeypatch.setattr(w.engine, "around_spike", lambda channel, at, *a: None if at == first else around(channel, at, *a))
    v.choose((first, 1))
    words = v.trace.getPlotItem().getAxis("bottom").labelText
    assert v._trace[0] >= last and "newest spike" in words and "not kept" in words
    w.until(lambda: v._wave is not None)
    assert len(v._wave)
    monkeypatch.setattr(w.engine, "around_spike", lambda *a: None)
    v.choose((first, 1))
    assert "not kept" in v.trace.getPlotItem().getAxis("bottom").labelText
