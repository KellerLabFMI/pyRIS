"""Fibre photometry with a point detector: pattern, traces from the recorded copies, engine and window with simulated devices."""

import copy
import csv
import sys
import types

import numpy as np
import pytest
from test_auxrec import ach, read_lvd, until
from test_recorded import found_of

from pyris import drivers
from pyris.engine.photometry.demultiplex import Demultiplexer, Pulses, corrected, from_file
from pyris.engine.photometry.engine import PhotometryEngine
from pyris.engine.photometry.pattern import Pattern
from pyris.engine.photometry.settings import PHOTOMETRY, check


def config(tmp_path, **simulation):
    cfg = copy.deepcopy(PHOTOMETRY)
    cfg.update(save_folder=str(tmp_path / "data"), test_stack_id_folder=str(tmp_path / "ids"), min_free_disk_gb=0, _path=str(tmp_path / "rig.yaml"))
    cfg["simulation"].update({"first_s": 6.0, "high_s": 3.0, "period_s": 8.0, "speed": 10.0, **simulation})
    return cfg


@pytest.fixture
def run(tmp_path, monkeypatch):
    """The board is read in a thread, so that a test can reach it. In a process of its own: test_recorder_alone.py."""
    monkeypatch.setattr(PhotometryEngine, "PROCESS", False)
    made = []

    def make(cfg=None):
        e = PhotometryEngine(cfg or config(tmp_path))
        made.append(e)
        e.wait_ready()
        e.listen()
        return e
    yield make
    for e in made:
        e.shutdown()


# ------------------------------------------------------------------ pattern and traces
@pytest.mark.parametrize("lights", [1, 2, 3])
def test_one_light_at_a_time_and_dark_between_and_at_the_end(lights):
    cfg = copy.deepcopy(PHOTOMETRY)
    cfg["lights"] = [{"name": str(k)} for k in range(lights)]
    p = Pattern.of(cfg)
    table = p.table()
    assert table.shape == (lights, lights * 150) and (table.sum(axis=1) == 100).all()  # 10 ms of 15 at 10 kHz
    assert table.sum(axis=0).max() == 1 and not table[:, -50:].any()


def recording(rounds=40, on=10, gap=5):
    """[detector, copy 0, copy 1], and the value of every pulse."""
    rng = np.random.default_rng(1)
    values = rng.uniform(0.5, 3, (rounds, 2))
    out = []
    for pair in values:
        for k, v in enumerate(pair):
            lit = np.zeros((on, 3))
            lit[:, 0], lit[:, 1 + k] = v + 0.1, 5.0
            lit[0, 0] = 0.3  # the detector is still on its way
            dark = np.full((gap, 3), 0.0)
            dark[:, 0] = 0.1
            dark[0, 0] = 0.9
            out += [lit, dark]
    return np.concatenate([np.tile([0.1, 0, 0], (gap, 1)), *out]), values


@pytest.mark.parametrize("block", [1, 7, 50, 10_000])
def test_every_pulse_gets_its_own_value_whatever_the_blocks(block):
    data, values = recording()
    d = Demultiplexer(0, [1, 2], 2.5, 2)
    p = Pulses.joined([d.feed(data[i:i + block]) for i in range(0, len(data), block)])
    assert len(p) == 80 and np.allclose(p.dark, 0.1)
    for k in (0, 1):
        assert np.allclose(p.volts[p.light == k], values[:, k])
        assert np.array_equal(p.at[p.light == k], 5 + 15 * k + 30 * np.arange(40) + 5)  # middle of samples 2 to 8
    data[7, 2] = 5.0  # two lights at once belong to nobody
    assert len(Demultiplexer(0, [1, 2], 2.5, 2).feed(data)) <= 80


def test_pulses_before_the_first_dark_value_and_unfinished_ones_are_left_out():
    data, values = recording(rounds=3)
    p = Demultiplexer(0, [1, 2], 2.5, 2).feed(data[8:-12])  # begins and ends within a pulse
    assert np.allclose(p.volts, values.ravel()[1:-1])
    d = Demultiplexer(0, [1, 2], 2.5, 2)
    d.KEPT = 100
    for _ in range(50):
        assert not len(d.feed(np.zeros((50, 3))))
    assert len(d._rest) <= 150  # dark for hours does not fill the memory
    assert np.allclose(d.feed(data).at[0], 2500 + 10)


def test_correction_takes_away_what_both_lights_have_in_common():
    t = np.arange(0, 20, 0.03)
    moved, active = 1 + 0.1 * np.sin(t), 1 + 0.3 * (np.abs(t - 10) < 0.5)
    out = corrected(t, 2 * moved * active, t + 0.015, 0.8 * (1 + 0.1 * np.sin(t + 0.015)))
    quiet = np.abs(t - 10) > 1
    assert np.std(out[quiet]) < 0.02 < np.std((2 * moved)[quiet] / 2)
    assert 0.25 < out[np.abs(t - 10) < 0.4].mean() - out[quiet].mean() < 0.35
    assert np.isnan(corrected(t[:2], t[:2], t[:2], t[:2])).all()
    flat = corrected(t, 2 * active, t, np.full(len(t), 0.8))  # a control that shows nothing changes nothing
    assert np.allclose(flat, 2 * active / (2 * active).mean())


# ------------------------------------------------------------------ settings
@pytest.mark.parametrize("change, words", [
    (lambda c: c["photometry"].update(on_ms=4), "Light on: at least 5 ms"),
    (lambda c: c["photometry"].update(gap_ms=1), "Dark gap"),
    (lambda c: c["photometry"].update(detector="none"), "not one of the channels"),
    (lambda c: c["photometry"].update(threshold_v=6), "threshold"),
    (lambda c: c["modulation"].update(high_v=10), "at most 5 V"),
    (lambda c: c["lights"][1].update(output="ao0"), "same output"),
    (lambda c: c["lights"][1].update(control=True), "Only one light"),
    (lambda c: c["lights"].clear(), "no light"),
    (lambda c: c["hardware"].update(modulation="ni"), "both real or both simulated")])
def test_settings_that_cannot_work_are_refused(change, words):
    cfg = copy.deepcopy(PHOTOMETRY)
    check(cfg)
    change(cfg)
    with pytest.raises(ValueError, match=words):
        check(cfg)


def test_an_output_that_is_not_entered_is_refused_for_real_lights_only():
    cfg = copy.deepcopy(PHOTOMETRY)
    for light in cfg["lights"]:
        light["output"] = ""
    check(cfg, simulated=True)
    with pytest.raises(ValueError, match="no output"):
        check(cfg)


# ------------------------------------------------------------------ engine
def test_it_says_that_a_laser_gives_its_light_late(run):
    from pyris.drivers.laser.simulated import SimulatedLaser
    e = run()
    name = e.cfg["lights"][0]["name"]
    laser = e.lights.lasers[name] = SimulatedLaser({"laser": {"max_power_mw": 10.0}})
    laser.open()
    e.cfg["photometry"]["power_mw"] = {name: 1.0}
    for seconds, late in ((0.0, False), (10.0, True)):  # 10 s: as a Coherent OBIS
        laser.START_S = seconds
        e.lights_on()
        assert laser.emission and any(text.startswith(f"{name}: ") and "late" in text for _, _, text in e.log) == late
        e.lights_off()
        assert not laser.emission


def test_a_recording_has_the_raw_signals_and_one_trace_for_each_light(run, tmp_path):
    e = run()
    assert not e.lights.is_on  # never by itself
    e.lights_on()
    until(lambda: e.recordings)
    assert not e.recordings[0]["problems"]
    folder = tmp_path / "data"
    head, data = read_lvd(folder / "S1-T1.lvd")
    assert head[1] == 4 and set(np.unique(data[:, 2])) == {0, 5}
    rows = list(csv.DictReader((folder / "S1-T1_photometry.csv").open()))
    board = e.lights.board
    start = 5.0  # first_s - pre_s
    for name, control in (("405 nm", True), ("561 nm", False)):
        t = np.array([float(r["time_s"]) for r in rows if r["light"] == name])
        v = np.array([float(r["volts"]) for r in rows if r["light"] == name])
        assert 160 <= len(t) <= 168 and np.allclose(np.diff(t), 0.030, atol=0.0011)  # 5 s in rounds of 30 ms
        assert np.sum(np.abs(v - board.emission(control, t + start)) > 0.01) <= 2  # a jump of the activity within a pulse
    a = ach(folder / "S1-T1.ach")
    assert a["pyris.photometry.light1"] == '"561 nm"' and a["pyris.photometry.light1.channel"] == '"Laser561"'
    assert a["pyris.photometry.on_ms"] == '"10.0"' and a["pyris.photometry.light0.power_mw"] == '"set by hand"'
    assert a["pyris.photometry.file"] == '"S1-T1_photometry.csv"' and a["auxrec.channel1"] == '"FiberPhotometry"'
    live = e.traces(3)
    assert all(80 < len(t) <= 100 and t[-1] > -0.2 for t, _ in live)
    lights, recorder = found_of("S1-T1", folder).sources  # the data viewer knows all of it
    assert [n for n, _ in lights.channels] == ["561 nm ΔF/F", "405 nm", "561 nm"] and lights.nm == {0: 561, 1: 405, 2: 561} and recorder.known
    assert lights.high_s == recorder.high_s and lights.span[1] == pytest.approx(recorder.span[1], abs=0.05)


def test_lights_go_off_with_the_listening_and_cannot_go_on_without(run):
    e = run()
    e.lights_on()
    assert e.lights.is_on and e.lights.board._table is not None
    e.stop()
    assert not e.lights.is_on and e.lights.board._table is None
    until(lambda: e.state == "idle")
    with pytest.raises(RuntimeError, match="Listen first"):
        e.lights_on()
    assert not e.lights.is_on


def test_lights_go_off_when_the_board_of_the_inputs_fails(run, monkeypatch):
    e = run()
    e.lights_on()

    def broken():
        raise RuntimeError("cable")
    monkeypatch.setattr(e.device, "read", broken)
    until(lambda: not e.lights.is_on and not e.listening)
    assert any("cable" in text for _, level, text in e.log if level == "ERROR")


def test_lights_stay_off_when_listening_begins_again_by_itself(run, monkeypatch):
    e, faults = run(), [1]
    e.WAITS_S, read = (0.0,) * 3, e.device.read
    e.lights_on()
    monkeypatch.setattr(e.device, "read", lambda: 1 / faults.pop() and 1 / 0 if faults else read())
    until(lambda: any("Listening again" in text for *_, text in e.log) and e.listening)
    until(lambda: any("Switch them on again" in text for _, level, text in e.log if level == "ERROR"))
    assert not e.lights.is_on
    e.lights_on()  # and that works
    until(lambda: e.recordings)
    assert not e.recordings[-1]["problems"]


def test_lights_go_off_if_their_pulses_cannot_be_looked_at(run, monkeypatch):
    """The recording goes on: it does not need the live traces."""
    e = run()
    e.lights_on()
    monkeypatch.setattr(e._demux, "feed", lambda block: 1 / 0)
    until(lambda: not e.lights.is_on)
    assert e.listening and any("no pulses of" in text for *_, text in e.log)


def test_a_copy_that_does_not_arrive_switches_the_lights_off_and_the_recorder_goes_on(run):
    e = run()
    wires = e.device._wires
    e.device._wires = lambda name, t: np.zeros(len(t)) if name == "Laser561" else wires(name, t)
    e.lights_on()
    until(lambda: not e.lights.is_on)
    assert e.listening and any("561 nm" in text and "Laser561" in text for _, level, text in e.log if level == "ERROR")


def test_a_recording_in_the_dark_or_with_a_change_says_so(run, tmp_path):
    e = run()
    until(lambda: e.state == "recording")
    e.lights_on()
    until(lambda: e.recordings)
    assert any("were off when it started" in p for p in e.recordings[0]["problems"])
    assert any("were switched during" in p for p in e.recordings[0]["problems"])
    assert (tmp_path / "data" / "S1-T1.lvd").exists()


def test_closing_switches_the_lights_off_first(tmp_path, monkeypatch):
    monkeypatch.setattr(PhotometryEngine, "PROCESS", False)
    e = PhotometryEngine(config(tmp_path))
    e.wait_ready()
    e.listen()
    e.lights_on()
    board = e.lights.board
    c = e.shutdown()
    assert c.items[0].name == "Lights" and c.items[0].text == "All off" and not c.failed and board._table is None


def test_power_of_the_lasers_is_refused_above_the_limit_and_they_go_off(tmp_path, run):
    cfg = config(tmp_path)
    cfg["lights"][0].update(device="obis-405", max_power_mw=20)
    cfg["lights"][1].update(device="obis-561", max_power_mw=500)
    e = run(cfg)
    assert e.lights.limit("405 nm") == 20 and e.lights.limit("561 nm") == 50  # the lower one of setup and device
    with pytest.raises(ValueError, match="Enter a power for 405 nm"):
        e.lights_on()
    cfg["photometry"]["power_mw"] = {"405 nm": 5, "561 nm": 51}
    with pytest.raises(ValueError, match="outside"):
        e.lights_on()
    lasers = e.lights.lasers.values()
    assert not e.lights.is_on and not any(laser.emission for laser in lasers)
    cfg["photometry"]["power_mw"]["561 nm"] = 10
    e.lights_on()
    assert [laser.power_mw for laser in lasers] == [5, 10] and all(laser.emission for laser in lasers)

    def stuck():
        raise RuntimeError("no answer")
    second = e.lights.lasers["561 nm"]
    second.off = stuck
    with pytest.raises(RuntimeError, match="may still be on.*561 nm: no answer"):
        e.lights_off()
    assert e.lights.is_on and not e.lights.lasers["405 nm"].emission and e.lights.board._table is None  # the others are off all the same
    del second.off
    e.lights_off()
    assert not e.lights.is_on


def test_without_the_lights_the_recorder_still_works(tmp_path, monkeypatch):
    monkeypatch.setattr(PhotometryEngine, "PROCESS", False)
    def gone(self):
        raise RuntimeError("no board")
    simulated = drivers.load("modulation", "simulated")
    monkeypatch.setattr(simulated, "open", gone)
    e = PhotometryEngine(config(tmp_path))
    try:
        e.wait_ready()
        assert e.device is not None and e.lights.error == "no board"
        e.listen()
        with pytest.raises(RuntimeError, match="no board"):
            e.lights_on()
        monkeypatch.undo()
        e.connect()
        until(lambda: e.lights.ready and not e.starting)
        e.lights_on()
        assert e.lights.is_on
    finally:
        e.shutdown()


# ------------------------------------------------------------------ driver
def test_ni_driver_repeats_the_pattern_and_leaves_zero_volts(monkeypatch):
    tasks = []

    class Task:
        def __init__(self):
            self.did, self.timing, self.out_stream = [], self, types.SimpleNamespace()
            self.ao_channels, self.done = self, False
            tasks.append(self)

        def __getattr__(self, name):
            return lambda *a, **k: self.did.append((name, a, k))

        def is_task_done(self):
            return self.done
    ni = types.ModuleType("nidaqmx")
    ni.Task = Task
    ni.system = types.ModuleType("nidaqmx.system")
    ni.system.Device = lambda name: types.SimpleNamespace(product_type="USB-6343")
    ni.constants = types.ModuleType("nidaqmx.constants")
    ni.constants.AcquisitionType = types.SimpleNamespace(CONTINUOUS="continuous")
    ni.constants.RegenerationMode = types.SimpleNamespace(ALLOW_REGENERATION="again")
    for name in ("nidaqmx", "nidaqmx.system", "nidaqmx.constants"):
        monkeypatch.setitem(sys.modules, name, ni if name == "nidaqmx" else getattr(ni, name.split(".")[1]))
    d = drivers.load("modulation", "ni")(copy.deepcopy(PHOTOMETRY))
    d.close()  # never opened: nothing is touched
    assert not tasks
    zero = lambda t: [x for x in t.did if x[0] == "write"][-1][1][0] == [0.0, 0.0] and t.did[-1][0] == "close"  # noqa: E731
    assert d.open() == "NI USB-6343 (Dev1)" and zero(tasks[-1])
    d.start(Pattern.of(d.cfg))
    play = tasks[-1]
    names = [x[0] for x in play.did]
    assert names == ["add_ao_voltage_chan", "cfg_samp_clk_timing", "write", "start"]
    assert play.did[0][1] == ("Dev1/ao0,Dev1/ao1",) and play.did[0][2] == {"min_val": 0.0, "max_val": 5.0}
    assert play.did[1][2] == {"sample_mode": "continuous", "samps_per_chan": 300} and play.out_stream.regen_mode == "again"
    assert play.did[2][1][0].shape == (2, 300) and play.did[2][1][0].max() == 5
    d.check()
    play.done = True
    with pytest.raises(RuntimeError, match="stopped"):
        d.check()
    d.stop()
    assert play.did[-1][0] == "close" and tasks[-1] is not play and zero(tasks[-1])


# ------------------------------------------------------------------ other channels while the program runs
def test_what_the_traces_need_is_always_in_the_file_and_is_found_there(run, tmp_path):
    e = run()
    e.lights_on()
    channels = [{"name": "Extra", "input": "ai7", "save": False}, *(dict(c, save=False) for c in e.cfg["channels"][::-1])]
    e.use_channels(channels, dict(e.cfg["trigger"]))
    assert e.listening and not e.lights.is_on and "Switch them on again" in e.log[-1][2] and e.log[-1][1] == "WARN"
    e.lights_on()
    until(lambda: e.recordings)
    assert not e.recordings[0]["problems"]
    head, _ = read_lvd(tmp_path / "data" / "S1-T1.lvd")
    assert head[1] == 4  # all but Extra
    lines = ach(tmp_path / "data" / "S1-T1.ach")
    assert "Extra" in str(lines)
    rows = list(csv.DictReader((tmp_path / "data" / "S1-T1_photometry.csv").open()))
    assert {r["light"] for r in rows} == {"405 nm", "561 nm"} and len(rows) > 200


def test_show_changes_with_the_lights_on_and_a_needed_channel_cannot_go(run):
    e = run()
    e.lights_on()
    e.use_channels([dict(c, show=False) for c in e.cfg["channels"]], dict(e.cfg["trigger"]))
    assert e.lights.is_on and e.listening
    with pytest.raises(ValueError, match="Laser561 is not one of the channels"):
        e.use_channels(e.cfg["channels"][:-1], dict(e.cfg["trigger"]))
    assert e.lights.is_on and len(e.cfg["channels"]) == 4


# ------------------------------------------------------------------ window
def test_window_shows_the_lights_and_their_traces(tmp_path):
    import time

    from PySide6 import QtWidgets

    from pyris.gui.photometry.window import PhotometryWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cfg = config(tmp_path, speed=4.0)
    cfg["lights"][1]["device"] = "obis-561"
    w = PhotometryWindow(PhotometryEngine(cfg))

    def wait(done):
        end = time.monotonic() + 20
        while not done():
            assert time.monotonic() < end, "took too long"
            app.processEvents()
            time.sleep(0.003)
    try:
        w.show()
        wait(lambda: w.on_btn.isEnabled())
        assert not w.off_btn.isEnabled() and w.light_state.text() == "All off" and list(w.powers) == ["561 nm"]
        w.on_btn.click()
        assert "Enter a power for 561 nm" in w.problem_text()
        w.powers["561 nm"].setValue(10)
        w.on_ms.setValue(12)
        assert "34 ms" in w.round_label.text()
        w.on_btn.click()
        wait(lambda: w.off_btn.isEnabled() and w.light_state.text() == "On, in turn")
        assert not w.on_ms.isEnabled() and not w.powers["561 nm"].isEnabled()
        wait(lambda: all(line.getData()[0] is not None and len(line.getData()[0]) > 50 for _, line, _, _ in w.traces))
        dff = w.traces[-1][1].getData()[1]
        assert len(w.traces) == 3 and 0.9 < np.median(dff) < 1.1
        w.off_btn.click()
        wait(lambda: w.light_state.text() == "All off" and w.on_ms.isEnabled())
        page = w.pages.widget(w.PAGES.index("Channels"))
        save = [page.table.cellWidget(r, 1).tick for r in range(page.table.rowCount())]
        assert len(save) == 4 and all(t.isChecked() and not t.isEnabled() for t in save)
        page.table.cellWidget(0, 0).tick.setChecked(False)
        page.apply()
        assert w.shown == [1, 2, 3] and len(w.lines) == 3
    finally:
        w._may_close = True
        w.close()
        w.deleteLater()
        app.processEvents()


def test_from_file_reads_what_the_recorder_writes(tmp_path):
    data, values = recording()
    path = tmp_path / "a.lvd"
    np.concatenate([[1000, 3, 20261224120000, 10], data.ravel()]).astype(">f8").tofile(path)
    for block in (13, 1_000_000):
        p = from_file(path, 0, [1, 2], 2.5, 2, block=block)
        assert np.allclose(p.volts, values.ravel())


# ------------------------------------------------------------------ a light behind a shutter
def test_a_shutter_needs_its_times_and_slows_the_lights_down():
    cfg = copy.deepcopy(PHOTOMETRY)
    cfg["lights"][1]["device"] = "cobolt-561"
    with pytest.raises(ValueError, match="561 nm is switched by a shutter: measure and enter"):
        check(cfg)
    cfg["lights"][1].update(shutter_open_ms=12, shutter_close_ms=20)
    with pytest.raises(ValueError, match="Light on: at least 17 ms"):
        check(cfg)
    cfg["photometry"]["on_ms"] = 20
    with pytest.raises(ValueError, match="Dark gap: at least 25 ms"):
        check(cfg)
    cfg["photometry"]["gap_ms"] = 25
    check(cfg)
    cfg["lights"][1]["device"] = ""  # the same shutter before a laser that is set by hand
    check(cfg)
    cfg["photometry"]["gap_ms"] = 24
    with pytest.raises(ValueError, match="Dark gap"):
        check(cfg)


def test_what_a_shutter_lets_through_is_not_taken_for_the_dark_value(run, tmp_path):
    cfg = config(tmp_path)
    cfg["lights"][1].update(shutter_open_ms=12, shutter_close_ms=20)
    cfg["photometry"].update(on_ms=25, gap_ms=30)
    e = run(cfg)
    e.lights_on()
    until(lambda: e.recordings)
    assert not e.recordings[0]["problems"]
    rows = list(csv.DictReader((tmp_path / "data" / "S1-T1_photometry.csv").open()))
    assert np.allclose([float(r["dark_volts"]) for r in rows], 0.05, atol=1e-6)
    for name, control in (("405 nm", True), ("561 nm", False)):
        t, v = (np.array([float(r[k]) for r in rows if r["light"] == name]) for k in ("time_s", "volts"))
        assert len(t) > 40 and np.sum(np.abs(v - e.lights.board.emission(control, t + 5.0)) > 0.02) <= 2
    data = read_lvd(tmp_path / "data" / "S1-T1.lvd")[1]  # and it does come later than its signal
    rise = np.flatnonzero(np.diff(data[:, 3]) > 1)[2] + 1
    assert data[rise + 5, 1] < 0.1 < 1 < data[rise + 15, 1] and data[rise + 25 + 10, 1] > 1
