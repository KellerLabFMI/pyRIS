"""The VR controller: the signals are those of VR_controller.vi, and they are 0 V whenever it does not run."""

import copy
import ctypes
import datetime
import json
import sys
import time
import types
from pathlib import Path

import numpy as np
import pytest

from pyris import drivers
from pyris.drivers.analog_out.simulated import SimulatedOutputs
from pyris.drivers.ball.simulated import SimulatedBall
from pyris.engine.auxrec.lvdfile import LvdWriter, write_ach
from pyris.engine.auxrec.settings import AUXREC
from pyris.engine.savefile import read_bytes
from pyris.engine.vrcontrol import status
from pyris.engine.vrcontrol.calibration import FORWARD, ROTATION, BallCalibration, Measurement, Turned, calibration, measure
from pyris.engine.vrcontrol.engine import VRControlEngine
from pyris.engine.vrcontrol.settings import VRCONTROL, check
from pyris.engine.vrcontrol.signals import Deglitch, FlowGain, Perturbations, advance, read_playback, signed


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
     "durations_s": [0.5, 2.0], "numbers": [1], "external_gate": False, "started_by": "timer"}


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


NAMES = {k: v for k, v in VRCONTROL["playback"]["channels"].items() if k != "light_playback"}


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
        cfg["ball"]["calibration_file"] = str(tmp_path / "ball.yaml")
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
    data = json.loads(read_bytes(file))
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


def test_the_settings_are_read_while_their_file_is_replaced(tmp_path, monkeypatch):
    """Windows then says for a moment that there is no such file. The recorder must not take that for a controller that is not running."""
    file, read_text, missing = tmp_path / "vr.json", Path.read_text, [2]
    status.write(file, True, {"VR_controller.PSon": True})

    def read(self, *args, **kwargs):
        if self == file and missing[0]:
            missing[0] -= 1
            raise FileNotFoundError(self)
        return read_text(self, *args, **kwargs)
    monkeypatch.setattr(Path, "read_text", read)
    assert status.read(file) == {"VR_controller.PSon": "True"}
    missing[0] = 1
    assert status.read(file, patient=False) == {}  # at once, for a window that asks often


# ------------------------------------------------------------------ calibration of the ball
def turned(forward, rotation, reports=1000, seconds=5.0):
    t = Turned()
    for i in range(reports):
        t.add(i * seconds / reports, forward / reports, rotation / reports)
    return t


def test_turns_give_cm_and_degrees_per_count():
    round_20 = np.pi * 20
    m = measure(FORWARD, turned(-10000, 300), 5, round_20, limit=127)
    assert m.value == pytest.approx(-5 * round_20 / 10000) and m.crosstalk == pytest.approx(0.03)
    assert m.fastest == pytest.approx(127 * 200 * abs(m.value), rel=0.03)  # 200 reports per second
    assert measure(ROTATION, turned(100, 9000), 5, round_20).value == pytest.approx(0.2)


@pytest.mark.parametrize("got, words", [((-100, 0), "only 100 counts"), ((-1000, 5000), "other direction"), ((-125000, 0), "too fast")])
def test_turns_that_cannot_be_used_are_refused(got, words):
    with pytest.raises(ValueError, match=words):
        measure(FORWARD, turned(*got), 5, 60, limit=127)


def test_measurements_have_to_agree():
    a, b = Measurement(-0.010, 0, 100), Measurement(-0.011, 0, 80)
    c = calibration([a, b], [], 20, {})
    assert c.cm_per_count == pytest.approx(-0.0105) and c.spread_percent == pytest.approx(4.76) and c.fastest_cm_s == 80
    with pytest.raises(ValueError, match="different directions"):
        calibration([a, Measurement(0.01, 0, 0)], [], 20, {})
    with pytest.raises(ValueError, match="forward first"):
        calibration([], [a], 20, {})


def test_the_recorded_voltage_gives_the_way_of_the_ball():
    """What an analysis does with cm per volt from the .ach file."""
    c, gain, position, volts = BallCalibration(-0.0314), 2.5, 0.0, [0.0]
    counts = [-14, -20, -13, 7] * 300
    for n in counts:
        volts.append(position := advance(position, n, gain))
    steps = np.diff(volts)
    steps -= 20 * np.round(steps / 20)  # it wraps at +-10 V
    assert np.ptp(volts) > 15 and steps.sum() * c.cm_per_v(gain) == pytest.approx(-0.0314 * sum(counts))


def test_calibration_with_the_engine(make, tmp_path):
    file = tmp_path / "ball.yaml"
    e = make(ball={"calibration_file": str(file)}, feedback={"speed_gain": 2.0})
    assert e.calibration is None and status.ach_lines(e.cfg, "", "", None)["VR_controller.pyris_running_cm_per_V"] == ""
    left = script(e, [(-100, 3)] * 50)  # sudden values are not halved here
    e.start_calibration()
    until(lambda: not left)
    time.sleep(0.03)
    assert e.state == "live" and not any(e.outputs.volts.values())
    with pytest.raises(RuntimeError, match="Stop first"):
        e.calibrate([], [], 20)
    e.stop()
    assert (e.turned.forward, e.turned.rotation, e.state) == (-5000, 150, "idle")
    e.calibrate([measure(FORWARD, e.turned, 5, 60, e.ball.LARGEST)], [], 20)
    assert e.calibration.cm_per_count == pytest.approx(-0.06) and not file.exists()  # a simulated ball has its own file
    lines = status.ach_lines(e.cfg, "", "", e.calibration)
    assert float(lines["VR_controller.pyris_running_cm_per_V"]) == pytest.approx(0.06 * 128)
    # the speed: 40 counts every 4 ms or a little more
    e.ball.read = lambda timeout_s: time.sleep(0.004) or [(-40, 0)]
    e.start()
    until(lambda: e.speed[0] > 200)
    assert e.runs and e.speed[0] <= 40 * 0.06 / 0.004 * 1.05
    e.stop()
    again = make(ball={"calibration_file": str(file)})
    assert again.calibration == e.calibration
    other = make(ball={"calibration_file": str(file), "forward_byte": 5})
    assert other.calibration is None and any("another sensor" in text for *_, text in other.log)
    (tmp_path / "ball_simulated.yaml").write_text("{")
    assert "cannot be read" in str(make(ball={"calibration_file": str(file)}).log)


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



def test_rotary_encoder_gives_the_way(monkeypatch):
    volts = [np.full(40, 1.0), np.full(8, 0.01), np.full(4, -2.0)]
    asked = {}

    class Task:
        def __init__(self):
            self.ai_channels = types.SimpleNamespace(add_ai_voltage_chan=lambda line, **k: asked.update(line=line, **k))
            self.timing = types.SimpleNamespace(cfg_samp_clk_timing=lambda rate, **k: None, samp_clk_rate=1000.0)
            self.in_stream = types.SimpleNamespace()

        def start(self): pass
        def stop(self): pass
        def close(self): asked["closed"] = True

    class Reader:
        def __init__(self, stream): pass
        def read_many_sample(self, data, n, timeout): data[:] = volts.pop(0)
    monkeypatch.setitem(sys.modules, "nidaqmx", types.SimpleNamespace(Task=Task))
    monkeypatch.setitem(sys.modules, "nidaqmx.constants", types.SimpleNamespace(
        AcquisitionType=types.SimpleNamespace(CONTINUOUS=1), TerminalConfiguration={"RSE": 2}))
    monkeypatch.setitem(sys.modules, "nidaqmx.stream_readers", types.SimpleNamespace(AnalogSingleChannelReader=Reader))
    from pyris.drivers.ball.rotary_encoder import RotaryEncoder
    cfg = copy.deepcopy(VRCONTROL)
    with pytest.raises(RuntimeError, match="not entered"):
        RotaryEncoder(cfg).open()
    cfg["ball"]["input"] = "Dev3/ai0"
    ball = RotaryEncoder(cfg)
    ball.open()
    ball.start()
    got = []
    for n in (43, 8, 4):
        ball.task.in_stream.avail_samp_per_chan = n
        got.append(ball.read(0.004))
    assert got == [[(-4.0, 0.0)] * 10, [], [(8.0, 0.0)]]  # 1 V for 40 ms is 40 counts; within the dead band: at rest
    ball.close()
    assert asked["line"] == "Dev3/ai0" and asked["closed"]


class Counter:
    """An NI board with one counter for encoders, as far as the driver uses it. degrees: what NI-DAQmx would give for the pulses that came."""

    def __init__(self, monkeypatch, can=("POSITION_ANGULAR_ENCODER",)):
        import nidaqmx
        import nidaqmx.system
        from nidaqmx.constants import UsageTypeCI
        self.pulses, self.asked, self.channel, self.running, self.closed = 0.0, {}, None, False, 0
        board = self

        class Task:
            def __init__(self):
                self.ci_channels = types.SimpleNamespace(add_ci_ang_encoder_chan=self._add)

            def _add(self, counter, **k):
                board.asked = {"counter": counter, **k}
                board.channel = types.SimpleNamespace(ci_encoder_a_input_term="/Dev1/PFI8", ci_encoder_b_input_term="/Dev1/PFI10")
                return board.channel

            def start(self): board.running = True
            def close(self): board.running, board.closed = False, board.closed + 1

            def read(self):
                assert board.running
                return 360.0 * board.pulses / board.asked["pulses_per_rev"]
        monkeypatch.setattr(nidaqmx, "Task", Task)
        monkeypatch.setattr(nidaqmx.system, "PhysicalChannel", lambda name: types.SimpleNamespace(ci_meas_types=[UsageTypeCI[c] for c in can]))


def quadrature(**encoder):
    from pyris.drivers.ball.quadrature_encoder import QuadratureEncoder
    cfg = copy.deepcopy(VRCONTROL)
    cfg["ball"]["encoder"].update(encoder)
    return QuadratureEncoder(cfg)


@pytest.mark.parametrize("decoding, per_pulse", [("X1", 1), ("X2", 2), ("X4", 4), ("two_pulses", 1)])
def test_encoder_at_a_counter_counts_every_edge(monkeypatch, decoding, per_pulse):
    board = Counter(monkeypatch)
    ball = quadrature(counter="Dev1/ctr0", decoding=decoding)
    assert "Dev1/ctr0" in ball.open() and "PFI8" in ball.label
    board.pulses = 500  # before start: forgotten
    ball.start()
    assert ball.read(0.004) == []
    board.pulses += 1024  # one turn of an encoder with 1024 pulses
    assert ball.read(0.02) == [(-1024.0 * per_pulse, 0.0)] and ball.read(0.004) == []
    board.pulses -= 3
    assert ball.read(0.02) == [(3.0 * per_pulse, 0.0)]
    ball.close()
    ball.close()
    assert board.closed == 1 and not board.running


def test_encoder_at_a_counter_that_starts_again(monkeypatch):
    board = Counter(monkeypatch)
    ball = quadrature(counter="Dev1/ctr0", decoding="X1", reversed=True)
    ball.open()
    board.pulses = 2 ** 32 - 5  # backwards over 0, where the board gives the counter without a sign
    assert ball.read(0.02) == [(-5.0, 0.0)]
    board.pulses = 2
    assert ball.read(0.02) == [(7.0, 0.0)]


def test_encoder_settings_reach_the_board(monkeypatch):
    board = Counter(monkeypatch)
    quadrature(counter="/Dev1/ctr0").open()
    assert not hasattr(board.channel, "ci_encoder_a_input_dig_fltr_enable") and board.asked["counter"] == "Dev1/ctr0"
    quadrature(counter="Dev1/ctr0", a_terminal="/Dev1/PFI1", b_terminal="/Dev1/PFI2", filter_us=2.5).open()
    c = board.channel
    assert (c.ci_encoder_a_input_term, c.ci_encoder_b_input_term) == ("/Dev1/PFI1", "/Dev1/PFI2")
    assert c.ci_encoder_a_input_dig_fltr_enable and c.ci_encoder_b_input_dig_fltr_min_pulse_width == pytest.approx(2.5e-6)


def test_encoder_needs_a_board_that_can_count_it(monkeypatch):
    board = Counter(monkeypatch, can=("COUNT_EDGES",))
    with pytest.raises(RuntimeError, match="not entered"):
        quadrature().open()
    with pytest.raises(RuntimeError, match="cannot count an encoder"):
        quadrature(counter="Dev2/ctr0").open()
    assert board.channel is None
    for key, value, words in (("decoding", "X3", "X3"), ("filter_us", -1, "filter")):
        cfg = copy.deepcopy(VRCONTROL)
        cfg["ball"]["encoder"][key] = value
        with pytest.raises(ValueError, match=words):
            check(cfg)


def test_calibration_belongs_to_the_decoding_of_the_encoder():
    from pyris.engine.vrcontrol.calibration import sensor_of
    cfg = copy.deepcopy(VRCONTROL)
    cfg["ball"]["encoder"]["counter"] = "Dev1/ctr0"
    before = sensor_of(cfg, "quadrature_encoder")
    cfg["ball"]["encoder"]["filter_us"] = 1.0
    assert sensor_of(cfg, "quadrature_encoder") == before
    cfg["ball"]["encoder"]["decoding"] = "X2"
    assert sensor_of(cfg, "quadrature_encoder") != before
    assert sensor_of(cfg, "visa_mouse").keys() == {"driver", "address", "forward_byte", "rotation_byte"}  # as in the files that are there


# ------------------------------------------------------------------ perturbations from outside, and gain of the visual flow
def test_a_signal_starts_a_perturbation():
    p, make = {**P, "started_by": "input"}, Perturbations(np.random.default_rng(1))
    assert not any(make(t, p) for t in np.arange(0, 100, 0.5)) and not make.waiting  # no timer
    assert make(100, p, start=True) == 1 and make(100.5, p, start=True) == 1 and not make(101.1, p)  # not longer by a second signal
    assert not make(102, p, gate=False, start=True) and not make(103, p)
    assert not Perturbations()(0, P, start=True)  # started by the timer alone
    both, make = {**P, "started_by": "both", "range_s": 0.0}, Perturbations(np.random.default_rng(1))
    make(0, both)
    assert make(5, both, start=True) and not make(6.1, both) and not make(15.9, both) and make(16.2, both)  # 10 s after the last one


def test_the_gain_changes_in_a_balanced_random_order():
    g, make = {"on": True, "factors": [0.5, 1.0, 2.0], "mean_interval_s": 10.0, "range_s": 5.0}, FlowGain(np.random.default_rng(1))
    seen, at = [make(0.0, g)], [0.0]
    for t in np.arange(0, 3000, 0.05):
        if make(t, g) != seen[-1]:
            seen.append(make.factor)
            at.append(t)
    waits = np.diff(at)
    assert waits.min() >= 4.95 and waits.max() <= 15.1 and len(seen) > 250
    assert all(sorted(seen[i:i + 3]) == [0.5, 1.0, 2.0] for i in range(0, len(seen) - 3, 3))
    make = FlowGain(np.random.default_rng(1))
    first = make(0.0, g)
    assert make(1000.0, g, hold=True) == first != make(1000.1, g)
    assert make(1001.0, {**g, "factors": [3.0]}) == 3.0  # a new list counts at once


def test_the_input_starts_a_perturbation_that_halves_the_flow(make):
    e = make(perturbation={"on": True, "started_by": "input", "duration_s": 60.0, "flow_left": 0.5}, outputs={"start": "Dev1/port0/line1"})
    e.outputs.high = True  # from the beginning: no edge
    left = script(e, [])
    e.start()
    until(lambda: e.mode == "feedback")
    time.sleep(0.05)
    assert not e.number
    e.outputs.high = False
    time.sleep(0.05)
    e.outputs.high = True
    until(lambda: e.number == 1)
    left.extend([(3, 3)] * 10)
    until(lambda: not left)
    time.sleep(0.05)
    v = e.outputs.volts
    assert v["running"] == pytest.approx(2 * v["visual_flow"]) and v["running"] and v["perturbation"] == 1 and v["gain"] == 1
    e.outputs.high = False
    time.sleep(0.05)
    e.outputs.high = True
    until(lambda: any(level == "WARN" and "did nothing: the one before" in text for _, level, text in e.log))
    assert e.perturbations == 1


def test_the_gain_moves_only_the_visual_flow_and_is_given_out(make):
    e = make(flow_gain={"on": True, "factors": [2.0]})
    left = script(e, [(3, 3)] * 10)
    e.start()
    until(lambda: not left)
    time.sleep(0.05)
    v = e.outputs.volts
    assert v["visual_flow"] == pytest.approx(2 * v["running"]) and v["rotation"] == pytest.approx(1.2 * v["running"])
    assert v["gain"] == e.flow_gain == 2
    e.cfg["flow_gain"]["on"] = False
    until(lambda: e.outputs.volts["gain"] == 1)
    lines = status.ach_lines(e.cfg, "feedback", "")
    assert lines["VR_controller.pyris_flow_gain_factors"] == " 2" and lines["VR_controller.pyris_PS_started_by"] == "timer"
    e.stop()
    assert e.outputs.volts["gain"] == 0


def test_the_light_of_a_recording_is_played_only_with_a_line(make, tmp_path):
    path, rows = recording(tmp_path)
    e = make()
    (volts, _), _ = e.load_playback(path)
    light = e.outputs.PLAYED.index("light_playback")
    assert len(volts) == 4 and not volts[light].any()
    e.cfg["outputs"]["light_playback"] = "Dev1/ao3"
    with pytest.raises(ValueError, match="no channel Opto"):
        e.load_playback(path)
    e.cfg["playback"]["channels"]["light_playback"] = "Running"
    (volts, _), _ = e.load_playback(path)
    assert volts[light].any() and np.array_equal(volts[light], volts[e.outputs.PLAYED.index("running_playback")])


@pytest.mark.parametrize("change, words", [
    ({"perturbation": {"on": True, "started_by": "input"}}, "no input line"), ({"perturbation": {"started_by": "x"}}, "not one of"),
    ({"perturbation": {"numbers": [0]}}, "cannot be 0"), ({"perturbation": {"flow_left": -1}}, "leaves of the visual flow"),
    ({"flow_gain": {"factors": []}}, "missing"), ({"flow_gain": {"factors": [11]}}, "between 0 and 10"),
    ({"flow_gain": {"mean_interval_s": 5.0, "range_s": 6.0}}, "range"), ({"outputs": {"gain": "Dev1/ao0", "running": "dev1/ao0"}}, "same output")])
def test_wrong_starts_and_gains_are_refused(change, words):
    cfg = copy.deepcopy(VRCONTROL)
    for section, values in change.items():
        cfg[section].update(values)
    with pytest.raises(ValueError, match=words):
        check(cfg)
    ok = copy.deepcopy(VRCONTROL)
    ok["perturbation"]["numbers"] = [-1, 1]
    check(ok)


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
    pumped(lambda: w.state_shown() == ("active", "Feedback, perturbations off, not saving"))
    assert w.pert_on.text() == "Perturbations off" and not w.pert_on.lit
    w.pert_on.click()
    pumped(lambda: w.state_shown() == ("active", "Feedback, perturbations on, not saving"))
    assert w.pert_on.text() == "Perturbations on" and w.pert_on.lit and e.cfg["perturbation"]["on"]
    w.pert_on.click()
    assert not w.rec_btn.isEnabled() and w.stop_btn.isEnabled()
    path, _ = recording(tmp_path, rate=4000.0)
    w.file.setText(str(path))
    w.live_btn.click()
    pumped(lambda: "waits for the trigger" in w.state_shown()[1])
    pumped(lambda: w.state_shown()[1] == "Feedback, perturbations off, not saving")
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


def test_the_panels_of_starts_and_gains(window):
    w, e, _ = window(outputs={"start": "Dev1/port0/line1"})
    assert w.started_by.isEnabled() and w.interval.isEnabled()
    w.started_by.setCurrentIndex(1)
    w.started_by.activated.emit(1)
    assert e.cfg["perturbation"]["started_by"] == "input" and not w.interval.isEnabled() and w.duration.isEnabled()
    w.gain_on.click()
    w.factors.setText("0.2, 0.4")
    w.factors.textEdited.emit("0.2, 0.4")
    w.gain_interval.setValue(10)
    assert e.cfg["flow_gain"] == {"on": True, "factors": [0.2, 0.4], "mean_interval_s": 10.0, "range_s": 10.0}
    w.numbers.textEdited.emit("0")
    assert e.cfg["perturbation"]["numbers"] == [1]
    w.numbers.textEdited.emit("-1, 1")
    assert e.cfg["perturbation"]["numbers"] == [-1.0, 1.0]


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


def test_the_ball_is_calibrated_in_the_window(window):
    from pyris.gui.vrcontrol.ball_dialog import BallDialog
    w, e, pumped = window()
    assert w.ball_btn.isEnabled() and w.threshold.suffix() == " counts"
    d = BallDialog(e, w)
    assert not d.keep.isEnabled()
    for counts in (-5000, -5100, 5000, -100):
        left = script(e, [(counts / 50, 0)] * 50)
        d.go.click()
        assert d.go.text() == "Turned" and not d.keep.isEnabled() and not d.turns.isEnabled()
        pumped(lambda: not left)
        time.sleep(0.02)
        d.go.click()
        assert e.state == "idle"
    assert "only 100 counts" in d.problem._label.text() and d.table.rowCount() == 3  # that one is not in the list
    assert "different directions" in d.result.text() and not d.keep.isEnabled()
    d.undo.click()
    assert d.keep.isEnabled() and "measured 2 times" in d.result.text() and not d.diameter.isEnabled()
    d.keep.click()
    assert e.calibration.measurements == 2
    w._tick()
    assert "calibrated on" in w.ball_words.text() and w.threshold.suffix() == " cm/s"
    w.threshold.setValue(3)
    assert e.cfg["feedback"]["running_threshold_cm_s"] == 3 and e.cfg["feedback"]["running_threshold"] == 1
    w.rec_btn.click()
    pumped(lambda: w.f["Forward"].text().endswith("cm/s"))
    assert not w.ball_btn.isEnabled()
    e.stop()
    d = BallDialog(e, w)
    d.go.click()
    d.reject()  # while it counts
    assert e.state == "idle"


def test_settings_page_shows_the_encoder_only_where_there_is_one():
    from pyris.gui.vrcontrol.settings import sections

    def counters(ball):
        cfg = copy.deepcopy(VRCONTROL)
        cfg["hardware"]["ball"] = ball
        return [f.path[-1] for _, _, _, fields in sections(cfg) for f in fields if f.path[:2] == ("ball", "encoder")]
    assert counters("rotary-encoder") == counters("simulated") == []
    assert counters("kuebler-2400") == ["counter", "a_terminal", "b_terminal", "decoding", "reversed", "filter_us"]
