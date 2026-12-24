"""The VR controller: the signals are those of VR_controller.vi, and they are 0 V whenever it does not run."""

import copy
import ctypes
import datetime
import json
import sys
import time
import types

import numpy as np
import pytest

from pyris import drivers
from pyris.drivers.analog_out.simulated import SimulatedOutputs
from pyris.drivers.ball.simulated import SimulatedBall
from pyris.engine.auxrec.lvdfile import LvdWriter, write_ach
from pyris.engine.auxrec.settings import AUXREC
from pyris.engine.vrcontrol import status
from pyris.engine.vrcontrol.engine import VRControlEngine
from pyris.engine.vrcontrol.settings import VRCONTROL, check
from pyris.engine.vrcontrol.signals import Deglitch, Perturbations, advance, read_playback, signed


# ------------------------------------------------------------------ signals
def test_bytes_and_positions():
    assert [signed(b) for b in (0, 1, 127, 128, 255)] == [0, 1, 127, -128, -1]
    assert advance(0.0, -128, 2.0) == 1.0 and advance(0.0, 64, 2.0) == -0.5
    assert advance(9.5, -128, 2.0) == -9.5 and advance(-9.5, 128, 2.0) == 9.5  # wraps


def test_a_sudden_large_value_counts_half():
    d = Deglitch()
    #            small, large after 0, not 1.4 x larger, 1.4 x larger, falling
    assert [d(n) for n in (3, 0, 10, 14, 20, -5)] == [3, 0, 5, 14, 10, -5]


P = {"on": True, "mean_interval_s": 10.0, "range_s": 5.0, "duration_s": 1.0, "random_duration": False,
     "durations_s": [0.5, 2.0], "numbers": [1], "external_gate": False}


def runs(p, seconds, gate=lambda t: True, step=0.004, seed=1):
    """[(start, end, number)] of the perturbations."""
    make, out, t = Perturbations(np.random.default_rng(seed)), [], 0.0
    before = 0
    while t < seconds:
        n = make(t, p, gate(t))
        if n and not before:
            out.append([t, None, n])
        if before and not n:
            out[-1][1] = t
        before, t = n, t + step
    return [r for r in out if r[1] is not None]


def test_perturbations_last_their_time_and_come_within_the_range():
    got = runs(P, 3000)
    assert all(abs(b - a - 1.0) < 0.01 for a, b, _ in got)
    waits = np.array([b[0] - a[1] for a, b in zip(got, got[1:])])
    assert len(waits) > 200 and waits.min() >= 4.99 and waits.max() <= 15.02 and abs(waits.mean() - 10) < 0.6
    assert {n for *_, n in got} == {1}


def test_random_durations_and_numbers():
    got = runs({**P, "random_duration": True, "numbers": [1, 2.5]}, 2000)
    assert {round(b - a, 1) for a, b, _ in got} == {0.5, 2.0} and {n for *_, n in got} == {1, 2.5}


def test_a_closed_gate_leaves_perturbations_out():
    got = runs(P, 2000, gate=lambda t: t > 1000)
    assert got and all(a > 1000 for a, *_ in got)


def test_a_shorter_interval_counts_at_once():
    make = Perturbations(np.random.default_rng(1))
    slow, fast = {**P, "mean_interval_s": 1000.0, "range_s": 0.0}, {**P, "mean_interval_s": 1.0, "range_s": 0.0}
    make(0.0, slow)
    make(1.0, fast)
    assert not make(1.9, fast) and make(2.1, fast) == 1


# ------------------------------------------------------------------ playback file
def recording(folder, name="S1-T5", rise=300, n=1200, rate=1000.0):
    """As the auxiliary recorder writes it. Returns (path, data)."""
    cfg = copy.deepcopy(AUXREC)
    cfg["channels"] = [{"name": c, "input": f"ai{i}"} for i, c in enumerate(
        ("Running", "shutter", "Perturbation", "VisualFlow"))]
    t = np.arange(n)
    data = np.column_stack([np.sin(t / 50), 5.0 * ((t >= rise) & (t < n - 100)), t % 200 < 20, 12 * np.cos(t / 90)])
    w = LvdWriter(folder / f"{name}.lvd", rate, 4, datetime.datetime.now(), 10.0)
    w.write(data)
    w.close()
    write_ach(folder / f"{name}.ach", cfg, rate, 5, "pc", {})
    return folder / f"{name}.lvd", data


NAMES = VRCONTROL["playback"]["channels"]


def test_playback_starts_with_the_shutter_and_ends_with_zeros(tmp_path):
    path, data = recording(tmp_path)
    volts, rate = read_playback(path, NAMES)
    assert rate == 1000 and volts.shape == (3, 1200 - 299 + 1000)
    assert np.array_equal(volts[0, :901], data[299:, 2]) and np.array_equal(volts[2, :901], data[299:, 0])
    assert np.array_equal(volts[1, :901], np.clip(data[299:, 3], -10, 10)) and not volts[:, 901:].any()


def test_unusable_playback_files_are_refused(tmp_path):
    path, _ = recording(tmp_path)
    with pytest.raises(ValueError, match="no channel Flow"):
        read_playback(path, {**NAMES, "visual_flow": "Flow"})
    with pytest.raises(ValueError, match="never rises"):
        read_playback(path, NAMES, threshold_v=6)
    path.with_suffix(".ach").unlink()
    with pytest.raises(ValueError, match="cannot be read"):
        read_playback(path, NAMES)


def test_settings_that_cannot_be_used():
    check(copy.deepcopy(VRCONTROL))
    for section, key, value in (("perturbation", "range_s", 20), ("perturbation", "numbers", []), ("perturbation", "numbers", [11]),
                                ("perturbation", "duration_s", 0), ("feedback", "speed_gain", float("nan"))):
        cfg = copy.deepcopy(VRCONTROL)
        cfg[section][key] = value
        with pytest.raises(ValueError):
            check(cfg)
    cfg = copy.deepcopy(VRCONTROL)
    cfg["outputs"].update(running="Dev1/ao0", visual_flow="dev1/AO0")
    with pytest.raises(ValueError, match="same output"):
        check(cfg)


# ------------------------------------------------------------------ engine
class Written(SimulatedOutputs):
    def __init__(self, cfg):
        super().__init__(cfg)
        self.history = []

    def write(self, volts):
        super().write(volts)
        self.history.append(dict(self.volts))


@pytest.fixture
def make(tmp_path):
    made = []

    def engine(**changes):
        cfg = copy.deepcopy(VRCONTROL)
        cfg["vr_controller_file"] = str(tmp_path / "vr.json")
        for section, values in changes.items():
            cfg[section].update(values)
        e = VRControlEngine(cfg)
        e.wait_ready()
        e.outputs = Written(cfg)
        made.append(e)
        return e
    yield engine
    for e in made:
        e.shutdown()


def until(condition, seconds=10):
    t = time.monotonic()
    while not condition():
        assert time.monotonic() - t < seconds, "took too long"
        time.sleep(0.005)


def script(engine, reports):
    """The ball gives these reports, one at each reading, and then none."""
    left = list(reports)

    def read(timeout_s):
        if left:
            return [left.pop(0)]
        time.sleep(timeout_s)
        return []
    engine.ball.read, engine.ball.start = read, lambda: None
    return left


def test_feedback_gives_positions(make):
    e = make(feedback={"speed_gain": 2.0, "rotation_gain": 4.0})
    left = script(e, [(-2, 1)] * 64)
    e.start()
    until(lambda: not left)
    time.sleep(0.03)
    assert e.state == "live" and e.outputs.volts["running"] == e.outputs.volts["visual_flow"] == 1.0
    assert e.outputs.volts["rotation"] == -1.0 and e.outputs.volts["perturbation"] == 0
    e.stop()
    assert e.state == "idle" and not any(e.outputs.volts.values())


@pytest.mark.parametrize("number", [1, 2])
def test_only_perturbation_1_stops_the_visual_flow(make, number):
    e = make(perturbation={"on": True, "mean_interval_s": 0.1, "range_s": 0.0, "duration_s": 60.0, "numbers": [number]})
    script(e, [])
    e.start()
    until(lambda: e.number)
    left = script(e, [(-3, 0)] * 50)
    until(lambda: not left)
    time.sleep(0.03)
    v = e.outputs.volts
    assert v["perturbation"] == number and v["running"] > 1
    assert v["visual_flow"] == (0 if number == 1 else v["running"])
    e.cfg["perturbation"]["on"] = False
    until(lambda: e.outputs.volts["perturbation"] == 0)
    assert e.perturbations == 1


def test_playback_waits_for_the_trigger_and_goes_back_to_feedback(make, tmp_path):
    path, data = recording(tmp_path, rate=4000.0)
    e = make(simulation={"trigger_after_s": 0.3})
    e.start()
    e.start_playback(path)
    assert e.mode == "armed" and e.state == "live"
    until(lambda: e.outputs.volts.get("visual_flow") == pytest.approx(np.clip(data[299, 3], -10, 10)))
    until(lambda: e.mode == "playback")
    until(lambda: e.mode == "feedback")
    assert e.progress[0] == pytest.approx(1901 / 4000)
    e.start_playback(path)
    e.stop()  # before the trigger
    assert e.state == "idle" and not any(e.outputs.volts.values())


def test_a_lost_sensor_ends_with_a_message_and_0_volts(make):
    e = make()
    script(e, [(-9, 0)] * 5)
    e.start()
    until(lambda: e.outputs.volts.get("running"))

    def gone(timeout_s):
        raise OSError("sensor is gone")
    e.ball.read = gone
    until(lambda: e.state == "idle")
    assert not any(e.outputs.volts.values())
    assert any(level == "ERROR" and "sensor is gone" in text for _, level, text in e.log)


def test_the_recorder_gets_the_settings(make, tmp_path):
    e, file = make(), tmp_path / "vr_simulated.json"
    e.start()
    until(lambda: file.exists() and status.read(file)["VR_controller.Feedback"] == "True")
    lines = status.read(file)  # as in a file of rig 2 from 2023
    assert lines["VR_controller.speedamplification"] == "2.500000" and lines["VR_controller.PSvalues"] == " 1"
    e.cfg["perturbation"]["on"] = True
    until(lambda: status.read(file)["VR_controller.PSon"] == "True")
    data = json.loads(file.read_text())
    file.write_text(json.dumps({**data, "written": "2026-01-01T00:00:00+01:00"}))
    with pytest.raises(RuntimeError, match="ended without a stop"):
        status.read(file)
    e.shutdown()
    assert status.read(file) == {} and status.read(tmp_path / "none.json") == {}
    file.write_text("{")
    with pytest.raises(RuntimeError, match="cannot be read"):
        status.read(file)
    status.write(file, True, {"auxrec.scanrate": 1})
    with pytest.raises(RuntimeError, match="not a name of the VR controller"):
        status.read(file)
    assert status.file_for(file, False) == file  # a real recorder does not see the file of a simulated controller


def test_simulated_ball_gives_every_report_once():
    ball = SimulatedBall(copy.deepcopy(VRCONTROL))
    ball.open()
    got = []
    while time.perf_counter() - ball._t0 < 0.5:
        got += ball.read(0.004)
    assert got == [c for n in range(ball._n) if (c := ball.counts(n)) != (0, 0)]


# ------------------------------------------------------------------ the real drivers, with stand-ins for the makers' packages
def test_visa_mouse_reads_the_bytes_of_each_report(monkeypatch):
    reports = [bytes([0, 0, 5, 0, 251, 0]), bytes([0, 0, 200, 0, 3, 0])]

    class Lib:
        def viGetAttribute(self, context, attribute, target):
            assert attribute == 77
            ctypes.memmove(target, context, len(context))
            return 0

    class Sensor:
        visalib = types.SimpleNamespace(lib=Lib())

        def enable_event(self, *a): pass
        def discard_events(self, *a): pass
        def close(self): self.closed = True

        def wait_on_event(self, kind, timeout, capture_timeout):
            if not reports:
                return types.SimpleNamespace(timed_out=True)
            r = reports.pop(0)
            return types.SimpleNamespace(timed_out=False, event=types.SimpleNamespace(size=len(r), context=r))
    sensor = Sensor()
    constants = types.SimpleNamespace(EventType=types.SimpleNamespace(usb_interrupt=1),
                                      EventMechanism=types.SimpleNamespace(queue=1), VI_ATTR_USB_RECV_INTR_DATA=77)
    manager = types.SimpleNamespace(open_resource=lambda name: sensor, close=lambda: None, list_resources=lambda q: ("USB::1::RAW",))
    monkeypatch.setitem(sys.modules, "pyvisa", types.SimpleNamespace(ResourceManager=lambda: manager, constants=constants))
    from pyris.drivers.ball.visa_mouse import VisaMouse
    cfg = copy.deepcopy(VRCONTROL)
    with pytest.raises(RuntimeError, match="USB::1::RAW"):
        VisaMouse(cfg).open()
    cfg["ball"]["resource"] = "USB::1::RAW"
    ball = VisaMouse(cfg)
    ball.open()
    ball.start()
    assert ball.read(0.01) == [(5, -5), (-56, 3)] and ball.read(0.01) == []
    ball.close()
    assert sensor.closed

# ------------------------------------------------------------------ window
@pytest.fixture
def window(make, tmp_path):
    from PySide6 import QtWidgets

    from labstyle import apply_style
    from pyris.gui.vrcontrol.window import VRControlWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    made = []

    def show(**changes):
        e = make(**changes)
        e.cfg["_path"] = str(tmp_path / "rig.yaml")
        w = VRControlWindow(e)
        w.show()
        made.append(w)

        def pumped(condition):
            def look():
                app.processEvents()
                return condition()
            until(look)
        pumped(lambda: w.rec_btn.isEnabled())
        return w, e, pumped
    yield show
    for w in made:
        w._may_close = True
        w.close()


def test_window_says_what_runs_and_that_nothing_is_saved(window, tmp_path):
    w, e, pumped = window(simulation={"trigger_after_s": 0.3})
    assert w.state_shown() == ("idle", "Idle, outputs at 0 V") and not w.stop_btn.isEnabled()
    w.rec_btn.click()
    pumped(lambda: w.state_shown() == ("active", "Feedback, not saving"))
    assert not w.rec_btn.isEnabled() and w.stop_btn.isEnabled()
    path, _ = recording(tmp_path, rate=4000.0)
    w.file.setText(str(path))
    w.live_btn.click()
    pumped(lambda: "waits for the trigger" in w.state_shown()[1])
    pumped(lambda: w.state_shown()[1] == "Feedback, not saving")
    w.stop_btn.click()
    pumped(lambda: w.state_shown()[0] == "idle")
    assert not any(e.outputs.volts.values()) and not w.problem_text()


def test_stop_while_a_recording_is_read_means_that_it_is_not_played(window, tmp_path):
    w, e, pumped = window()
    path, _ = recording(tmp_path, rate=4000.0)
    w.file.setText(str(path))
    read, go = e.load_playback, []

    def slow():
        until(lambda: go)
        return read()
    e.load_playback = slow
    w.live_btn.click()
    loaded = w._loaded
    pumped(lambda: w.stop_btn.isEnabled())
    w.stop_btn.click()
    go.append(1)
    pumped(lambda: loaded)
    w._tick()
    assert e.state == "idle"


def test_window_shows_why_a_playback_is_not_possible(window):
    w, e, pumped = window()
    w.live_btn.click()
    pumped(lambda: "Choose the recording" in w.problem_text())
    assert e.state == "idle"


def test_panels_never_store_unusable_settings(window):
    w, e, _ = window()
    p = e.cfg["perturbation"]
    w.interval.setValue(4)
    assert (p["mean_interval_s"], p["range_s"]) == (4, 4)
    for text, stored in (("1, 3", [1, 3]), ("1, 30", [1, 3]), ("x", [1, 3]), ("", [1, 3]), ("2", [2])):
        w.numbers.setText(text)
        w.numbers.textEdited.emit(text)
        assert p["numbers"] == stored
    check(e.cfg)
    assert w.gated.isEnabled() is False  # no gate line


def test_every_setting_of_the_settings_page_can_be_applied(window):
    w, e, _ = window()
    page = w.settings
    for i in range(page.nav.count()):
        page.nav.setCurrentRow(i)
        page.apply()
        assert page.msg.text() == "Nothing changed.", page.nav.item(i).text()


def test_the_start_finds_sensor_and_board(make, monkeypatch):
    e = make()
    items = {i.name: i for i in e.startup().items}
    assert [i.state for i in items.values()] == ["done", "done"] and "0 V" in items["Board"].text
    e.shutdown()
    connect = drivers.connect

    def no_ball(cfg, kind):
        if kind == "ball":
            raise RuntimeError("no mouse")
        return connect(cfg, kind)
    monkeypatch.setattr(drivers, "connect", no_ball)
    e = VRControlEngine({**copy.deepcopy(VRCONTROL), "vr_controller_file": e.cfg["vr_controller_file"]})
    try:
        items = {i.name: i for i in e.startup().items}
        assert items["Sensor"].state == "failed" and "no mouse" in items["Sensor"].text and items["Board"].state == "done"
    finally:
        e.shutdown()


def test_the_startup_panel_opens_for_the_vr_controller(window):
    from pyris.gui.startup_panel import start_up
    w, _, pumped = window()
    panel = start_up([w])
    pumped(lambda: all(i.state == "done" for r in panel.lists for i in r.checklist.items) and panel.lists[0].checklist.items)


def test_closing_the_window_works_through_the_checklist(window):
    w, e, pumped = window()
    w.rec_btn.click()
    pumped(lambda: e.outputs.volts.get("running"))
    w._may_close = True
    w.close()
    assert w.ended and e.state == "idle" and not any(e.outputs.volts.values()) and not e._teller.is_alive()
    steps = {i.name: (i.state, i.text) for i in e.shutdown().items}
    assert not steps  # was done once


def test_the_checklist_says_when_the_outputs_are_not_at_0_volts(make):
    e = make()
    e.start()
    until(lambda: e.outputs.volts.get("running"))

    def gone():
        raise OSError("board is gone")
    e.outputs.end = gone
    items = {i.name: i for i in e.shutdown().items}
    assert items["Outputs"].state == "failed" and "board is gone" in items["Outputs"].text
    assert [items[n].state for n in ("Settings for the recorder", "Sensor", "Board")] == ["done", "done", "failed"]
