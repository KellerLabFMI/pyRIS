"""Scan heads of other kinds than resonant and galvo: two galvos, and what is refused."""

import copy
import os
import sys
import types

import numpy as np
import pytest
import yaml

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_twophoton_engine import details, light, make  # noqa: E402

from pyris import drivers, rigs  # noqa: E402
from pyris.drivers import catalogue  # noqa: E402
from pyris.engine import newrig  # noqa: E402
from pyris.engine.config import load_config, shipped  # noqa: E402
from pyris.engine.opto import StimEvent  # noqa: E402
from pyris.engine.twophoton import flicker  # noqa: E402
from pyris.engine.twophoton.binfile import BinReader, read_ini  # noqa: E402
from pyris.engine.twophoton.engine import TwoPhotonEngine  # noqa: E402
from pyris.engine.twophoton.opto import OptoPlan, make_pulses, turn_round  # noqa: E402
from pyris.engine.twophoton.scan import GALVOS, MEMS, RESONANT, make_plan, set_timing, waveforms, zoomed_plan  # noqa: E402
from pyris.engine.twophoton.settings import TWOPHOTON  # noqa: E402


def galvos(cfg, pixels=60, lines=40, flyback=6, **scan):
    cfg["scan"].update({"mirrors": GALVOS, "mirror_types": [RESONANT, GALVOS], "pixels": pixels, "lines": lines, "flyback_lines": flyback,
                        "min_lines": 16, "min_pixels": 16, "pixel_us": 2.0, "turn_us": 40.0, "mirror_lag_us": 14.0, **scan})
    cfg["scanner"].update(galvo_x="ao0", galvo_y="ao1", piezo="ao2", shutter_line="port0/line7", device="Dev1", shutter_open_ms=0)
    cfg["digitizer"].update(inputs=["ai0", "ai1"], polarity=1)
    set_timing(cfg)
    return cfg


@pytest.fixture
def cfg():
    return galvos(copy.deepcopy(TWOPHOTON))


# ------------------------------------------------------------------ the plan
def test_timing_follows_from_the_pixel(cfg):
    plan = make_plan(cfg)
    assert plan.line_rate_hz == pytest.approx(1e6 / (2 * (60 + 20))) and plan.turn_px == 20
    assert plan.frame_rate_hz == pytest.approx(plan.line_rate_hz / 40)
    d = cfg["digitizer"]
    assert (d["samples_per_pixel"], d["sample_rate_mhz"], d["start_delay"]) == (2, 1.0, 14)
    cfg["scan"]["regions"] = True
    cfg["acquisition"]["roi"] = [10, 0, 30, 40]
    assert make_plan(cfg).line_rate_hz == pytest.approx(1e6 / (2 * (30 + 20)))  # a narrower region is faster
    start, length = turn_round(cfg, make_plan(cfg).line_rate_hz)
    assert (start, length) == (14 + 60 + 1, 38)  # after the last pixel of the narrow region


@pytest.mark.parametrize("change, words", [({"pixel_us": 1.5}, "whole number"), ({"pixel_us": 0}, "more than 0"), ({"turn_us": 2}, "turn round"),
                                           ({"mirror_lag_us": -1}, "ahead")])
def test_timing_that_is_not_possible(cfg, change, words):
    cfg["scan"].update(change)
    with pytest.raises(ValueError, match=words):
        make_plan(cfg)


@pytest.mark.parametrize("layers, lines, movement", [(1, 40, "steady"), (3, 40, "steady"), (3, 40, "steps"), (1, 41, "steady"), (3, 41, "steady"), (3, 41, "steps")])
def test_waveforms_of_two_galvos(cfg, layers, lines, movement):
    cfg["scan"].update(lines=lines)
    cfg["piezo"]["retrace_lines"] = 10
    cfg["acquisition"].update(layers=layers, piezo_movement=movement)
    plan = make_plan(cfg)
    wave = waveforms(plan, cfg["scanner"], cfg["piezo"])
    x, y = wave["galvo_x"], wave["galvo_y"]
    total = lines * layers
    assert len(x) == len(y) == 80 * total * (1 + total % 2)  # every second line goes back, also when it begins anew
    at = np.linspace(-1.75, 1.75, 60)
    for k, line in enumerate(x.reshape(-1, 80)):
        assert np.allclose(line[:60], at[::-1] if k % 2 else at)  # even speed while pixels are recorded
    speed = np.diff(np.append(x, x[0]))
    step = at[1] - at[0]
    assert np.abs(speed).max() <= step * 1.001 and np.abs(np.diff(np.append(speed, speed[0]))).max() < step / 5  # and never a jump
    rows = y.reshape(-1, lines, 80)
    assert np.allclose(rows[:, 6:, :60], np.linspace(-1.75, 1.75, lines)[6:][None, :, None])  # y stands still in a line
    assert np.abs(np.diff(np.append(y, y[0]))).max() < 0.05  # the way back is smooth, too
    assert ("piezo" in wave) == (layers > 1)
    if layers > 1:
        v = wave["piezo"].reshape(-1, layers, lines, 80)
        if movement == "steps":
            for k in range(layers):
                assert np.allclose(v[:, k, 11:], plan.piezo_v[k])
        else:
            assert np.allclose(np.diff(v.reshape(-1, total * 80)[:, 80:-11 * 80]), cfg["acquisition"]["piezo_amplitude_v"] / total / 80)
        assert np.abs(np.diff(np.append(wave["piezo"], wave["piezo"][0]))).max() < 0.02


def test_zoom_and_limit(cfg):
    full, small = (waveforms(p, cfg["scanner"], cfg["piezo"])["galvo_x"] for p in (make_plan(cfg), zoomed_plan(cfg, 4)))
    assert np.allclose(full, 4 * small)
    cfg["scanner"]["galvo_x_v"] = [-4.9, 4.9]  # the turn goes beyond the field
    with pytest.raises(ValueError, match="x galvo would leave"):
        waveforms(make_plan(cfg), cfg["scanner"], cfg["piezo"])


# ------------------------------------------------------------------ the setups of the lab
@pytest.mark.parametrize("name", ["rig2-2p/rig.yaml", "rig4-2p/rig.yaml", "rig4-2p/no-stage.yaml"])
def test_the_setups_of_the_lab_stay_resonant_and_galvo(name):
    c = load_config(rigs.RIG_FOLDER / name)
    before = copy.deepcopy(c)
    set_timing(c)
    assert c == before and c["scan"]["mirrors"] == RESONANT
    plan = make_plan(c)
    assert plan.line_rate_hz == 24000 and not {"mirrors", "pixel_us", "turn_px"} & set(plan.to_dict())
    assert set(waveforms(plan, c["scanner"], c["piezo"])) == {"galvo_y"} and len(waveforms(plan, c["scanner"], c["piezo"])["galvo_y"]) == 400
    c["scan"]["mirrors"] = GALVOS
    with pytest.raises(ValueError, match="does not have them"):
        make_plan(c)


def test_unknown_mirrors_are_refused(cfg):
    cfg["scan"]["mirrors"] = "three"
    with pytest.raises(ValueError, match="not one of"):
        make_plan(cfg)


def test_a_driver_refuses_other_mirrors(cfg):
    for kind, name in (("scanner", "ni_resonant"), ("digitizer", "iris_fpga")):
        cfg["hardware"][kind] = name
        with pytest.raises(RuntimeError, match="not for two galvos"):
            drivers.connect(cfg, kind)
    cfg["scan"]["mirrors"] = RESONANT
    for kind, name in (("scanner", "ni_galvos"), ("digitizer", "ni_analog")):
        cfg["hardware"][kind] = name
        with pytest.raises(RuntimeError, match="not for resonant x, galvo y"):
            drivers.connect(cfg, kind)


# ------------------------------------------------------------------ a new setup
def test_new_setup_with_two_galvos():
    c = newrig.empty("twophoton")
    newrig.choose(c, "scanner", "ni-galvos")
    newrig.choose(c, "digitizer", "ni5772-7965r")
    assert any("do not fit together" in t for t in catalogue.problems(c))
    newrig.choose(c, "digitizer", "ni-analog-pmts")
    assert not catalogue.problems(c)
    missing = " ".join(catalogue.missing(c))
    for words in ("Galvo x", "Galvo y", "Analog input of the detector", "More light gives", "Shutter of the imaging laser"):
        assert words in missing
    assert "resonant" not in missing.lower() and "FPGA" not in missing
    newrig.choose(c, "scanner", "ni-resonant")
    assert any("do not fit together" in t for t in catalogue.problems(c))


# ------------------------------------------------------------------ simulated: recording and files
def new_setup(tmp_path, turn_us=44.0, **scan):
    c = make(tmp_path)
    c["hardware"].update(scanner="ni-galvos", digitizer="ni-analog-pmts")
    galvos(c, pixels=128, lines=80, flyback=6, turn_us=turn_us, **scan)
    c["acquisition"].update(roi=None, duration_s=1.0)
    c["scan"]["mirrors"] = RESONANT  # the scanner in devices/ says what it is
    return c


def test_recording_with_two_galvos(tmp_path):
    e = TwoPhotonEngine(new_setup(tmp_path))
    try:
        e.wait_ready()
        assert e.cfg["scan"]["mirrors"] == GALVOS
        light(e)
        info = e.start_recording()
        r = e.wait_idle(40)
        assert r["problems"] == [] and r["frames"] == info["frames"] == round(1e6 / 300 / 80)
        m = details(e)
        b = BinReader(m["files"]["ch525"])
        assert b.shape == (80, 128) and b.total == r["frames"] and all(b.frame(i).max() > 100 for i in range(b.total))  # none is dark
        ini = read_ini(m["files"]["ch525"].replace(".bin", ".ini"))
        assert ini["pyris.scan.mirrors"] == GALVOS and float(ini["pyris.scan.pixel_us"]) == 2 and float(ini["pyris.scan.turn_us"]) == 44
        assert ini["CRS.noScanLines"] == "80" and float(ini["pyris.resonance_hz"]) == 0 and float(ini["CRS.amplitude"]) == 0
        assert float(ini["pyris.framerate_hz"]) == pytest.approx(1e6 / 300 / 80 / 1.1467, rel=0.2)
        assert m["scan"]["mirrors"] == GALVOS
        with pytest.raises(ValueError, match="resonant mirror"):
            e.set_flicker("flicker")
        e.set_flicker("dark")
        assert not flicker.is_timed("dark", e.cfg)
    finally:
        c = e.shutdown()
    assert any("galvos parked" in item.text for item in c.items)


def test_files_of_a_resonant_setup_say_nothing_new(tmp_path):
    e = TwoPhotonEngine(make(tmp_path))
    try:
        e.wait_ready()
        light(e)
        e.start_recording()
        assert e.wait_idle(30)["problems"] == []
        m = details(e)
        text = open(m["files"]["ch525"].replace(".bin", ".ini"), encoding="latin-1").read()
        assert "mirror" not in text and "pixel_us" not in text and 'CRS.amplitude="4.5"' in text and 'pyris.resonance_hz="8000"' in text
        assert "mirrors" not in m["scan"]
    finally:
        e.shutdown()


def test_slow_scan_is_no_missing_image(tmp_path):
    """A frame that takes longer than scanner.no_frames_s."""
    c = new_setup(tmp_path, pixel_us=40.0, turn_us=400.0)
    c["scanner"]["no_frames_s"] = 0.2
    c["acquisition"]["duration_s"] = 1.5
    e = TwoPhotonEngine(c)
    try:
        e.wait_ready()
        light(e)
        assert 1 / e.plan()[0].frame_rate_hz > 0.4
        e.start_recording()
        assert e.wait_idle(40)["problems"] == []
    finally:
        e.shutdown()


# ------------------------------------------------------------------ the drivers, on a model of the board and its mirrors
LAG_US = 14.0


class Board:
    """nidaqmx for one board: the outputs start with the inputs, the mirrors follow their voltage after LAG_US, and each input sees a
    picture that depends on where the mirrors are."""

    def __init__(self, monkeypatch):
        self.log, self.levels, self.ao, self.do, self.available, self.coerce = [], {}, None, [], 10 ** 9, 1.0
        self.volts, self.fail = {}, False
        board = self

        class Task:
            def __init__(self):
                self.names, self.kind, self.asked, self.at, self.data, self.open = [], "", {}, 0, None, True
                self.ao_channels = types.SimpleNamespace(add_ao_voltage_chan=lambda n, **k: self._add("ao", n))
                self.ai_channels = types.SimpleNamespace(add_ai_voltage_chan=lambda n, **k: self._add("ai", n))
                self.do_channels = types.SimpleNamespace(add_do_chan=lambda n, **k: self._add("do", n))
                self.timing = types.SimpleNamespace(cfg_samp_clk_timing=self._clock, samp_clk_rate=None)
                self.triggers = types.SimpleNamespace(start_trigger=types.SimpleNamespace(
                    cfg_dig_edge_start_trig=lambda s: self.asked.update(trigger=s)))
                self.in_stream = self
                self.out_stream = types.SimpleNamespace(space_avail=10 ** 9, total_samp_per_chan_generated=0)

            avail_samp_per_chan = property(lambda self: board.available)

            def _add(self, kind, name):
                self.kind = kind
                self.names.append(name)

            def _clock(self, rate, **k):
                self.asked.update(rate=rate, **k)
                self.timing.samp_clk_rate = rate * board.coerce

            def __enter__(self):
                return self

            def __exit__(self, *a):
                self.close()

            def write(self, data, auto_start=False):
                self.data = data
                if auto_start:
                    for n, v in zip(self.names, np.atleast_1d(data).tolist()):
                        (board.levels if self.kind == "do" else board.volts)[n] = v
                        board.log.append((self.kind, n, v))
                elif self.kind == "do":
                    board.do.append(np.asarray(data))

            def start(self):
                board.log.append(("start", self.kind))
                if self.kind == "ao":
                    board.ao = self
                if self.kind == "ai":  # its start trigger
                    assert board.ao.asked["trigger"] == "/Dev1/ai/StartTrigger"
                    board.ao.out_stream.total_samp_per_chan_generated = 1

            def is_task_done(self):
                if board.fail:
                    raise RuntimeError("underflow")
                return False

            def close(self):
                self.open = False
                board.log.append(("closed", self.kind))
        self.Task = Task
        ni = types.ModuleType("nidaqmx")
        ni.Task, ni.system = Task, types.ModuleType("nidaqmx.system")
        ni.system.Device = lambda name: types.SimpleNamespace(product_type="PXIe-6356")
        ni.constants = types.ModuleType("nidaqmx.constants")
        ni.constants.AcquisitionType = types.SimpleNamespace(FINITE="finite", CONTINUOUS="continuous")
        ni.constants.RegenerationMode = types.SimpleNamespace(ALLOW_REGENERATION=1, DONT_ALLOW_REGENERATION=0)
        ni.stream_readers = types.ModuleType("nidaqmx.stream_readers")
        ni.stream_readers.AnalogUnscaledReader = lambda task: types.SimpleNamespace(read_int16=lambda out, **k: board.read(task, out))
        for name, m in (("nidaqmx", ni), ("nidaqmx.system", ni.system), ("nidaqmx.constants", ni.constants),
                        ("nidaqmx.stream_readers", ni.stream_readers)):
            monkeypatch.setitem(sys.modules, name, m)

    def read(self, task, out):
        t = (np.arange(out.shape[1]) + task.at) / task.asked["rate"] - LAG_US * 1e-6
        task.at += out.shape[1]
        wave, rate = self.ao.data, self.ao.asked["rate"]
        k = np.floor(t * rate + 1e-6).astype(int)
        x, y = (np.where(k < 0, wave[i][0], wave[i][k % wave.shape[1]]) for i in (0, 1))
        for c in range(len(out)):
            out[c] = np.rint(1000 * x + 3000 * y) if c == 0 else np.rint(-2000 * x)


def opened(cfg):
    out = []
    for kind, name in (("scanner", "ni-galvos"), ("digitizer", "ni-analog-pmts")):
        cfg["hardware"][kind] = name
        out.append(drivers.connect(cfg, kind)[0])
    return out


@pytest.mark.parametrize("lines, layers", [(40, 1), (41, 1), (40, 3)])
def test_every_pixel_is_where_the_mirrors_were(cfg, monkeypatch, lines, layers):
    board = Board(monkeypatch)
    cfg["scan"]["lines"] = lines
    cfg["piezo"]["retrace_lines"] = 10
    cfg["acquisition"]["layers"] = layers
    scanner, digitizer = opened(cfg)
    plan = make_plan(cfg)
    scanner.start(plan)
    assert not scanner.moving() and board.levels["Dev1/port0/line7"] is False  # armed, and dark
    digitizer.start(plan)
    assert scanner.moving() and board.ao.names == ["Dev1/ao0", "Dev1/ao1"] + ["Dev1/ao2"] * (layers > 1)
    vx, vy = np.linspace(-1.75, 1.75, 60), np.linspace(-1.75, 1.75, lines)
    for n in range(5):
        i, image = digitizer.read(0.1)
        assert i == n and image.shape == (2, lines, 60) and image.dtype == np.int16
        # two samples of a pixel are the same voltage here; both directions, all frames, the same place
        assert np.abs(image[0, 6:] - (1000 * vx + 3000 * vy[6:, None])).max() <= 1 and np.abs(image[1, 6:] + 2000 * vx).max() <= 1
    digitizer.set_line_offset(2)  # one pixel later, in live view: the directions go apart
    image = digitizer.read(0.1)[1]
    apart = image[1, 6:][:, 30] - image[1, 7:][:, 30][0]
    assert np.abs(apart).max() > 100
    digitizer.set_line_offset(0)
    assert np.abs(digitizer.read(0.1)[1][1, 6:] + 2000 * vx).max() <= 1
    board.available = 0
    assert digitizer.read(0.01) is None  # nothing is taken from the board
    scanner.close()
    digitizer.close()


def test_the_beam_never_stands_still_on_the_sample(cfg, monkeypatch):
    board = Board(monkeypatch)
    scanner, digitizer = opened(cfg)
    scanner.start(make_plan(cfg))
    digitizer.start(make_plan(cfg))
    scanner.set_shutter(True)
    board.fail = True
    assert "underflow" in scanner.problem  # ends the scan
    board.log.clear()
    scanner.stop()
    assert [e for e in board.log if e[0] != "closed" or e[1] == "ao"][:2] == [("do", "Dev1/port0/line7", False), ("closed", "ao")]
    assert board.volts["Dev1/ao0"] == board.volts["Dev1/ao1"] == 0
    scanner.set_flicker("dark") if cfg["flicker"]["line"] else None
    with pytest.raises(RuntimeError, match="resonant mirror"):
        scanner.set_flicker("flicker", [1, 1, 1, 1])


def test_the_shutter_opens_only_when_the_mirrors_move(cfg, monkeypatch):
    from pyris.engine.twophoton import worker
    did = []

    class Scanner:
        problem = ""
        looks = 0
        clock_mhz = None

        def go(self):
            did.append("go")

        def __init__(self):
            self.cfg = cfg

        def start(self, plan, pulses=None):
            did.append("armed")
            self.pulses = pulses

        def moving(self):
            self.looks += 1
            return self.looks > 3 and not getattr(self, "stuck", False)

        def set_shutter(self, on):
            did.append(("shutter", on, self.looks))

    digitizer = types.SimpleNamespace(set_line_offset=lambda s: None, start=lambda plan: did.append("moves"), pulses=None)
    plan = make_plan(cfg)
    pulses = make_pulses(OptoPlan(events=[StimEvent(0.1, [], pulse_ms=5, freq_hz=10, n_pulses=2, power_mw=5)]), cfg, plan.line_rate_hz)[0]
    run = worker.Run({"plan": plan, "pulses": pulses}, Scanner(), digitizer, [], lambda *a: did.append(a))
    run.start()
    assert did == ["armed", "moves", "go", ("shutter", True, 4)]
    assert run.dark >= 1 and run.scanner.pulses.on[0] == pulses.on[0] + run.dark * 40  # counted from the first frame with light
    run.display.close()
    did.clear()
    run = worker.Run({"plan": plan}, Scanner(), digitizer, [], lambda *a: did.append(a))
    run.scanner.stuck = True
    monkeypatch.setattr(worker.time, "sleep", lambda s: None)
    with pytest.raises(RuntimeError, match="do not start to move"):
        run.start()
    assert not any(d[0] == "shutter" for d in did)
    run.display.close()


@pytest.mark.parametrize("turn", [True, False])
def test_pulses_of_the_opto_laser_in_the_turns(cfg, monkeypatch, turn):
    board = Board(monkeypatch)
    cfg["scanner"]["opto_line"] = "port0/line1"
    cfg["hardware"].update(opto=True, opto_from="imaging")
    cfg["acquisition"]["opto_turn_round"] = turn
    scanner, _ = opened(cfg)
    plan = make_plan(cfg)
    pulses, errors, _ = make_pulses(OptoPlan(events=[StimEvent(0.01, [], pulse_ms=2, freq_hz=100, n_pulses=3, power_mw=5)]), cfg, plan.line_rate_hz)
    assert not errors
    scanner.start(plan, pulses)
    starts = [e[1] for e in board.log if e[0] == "start"]
    assert starts == ["do", "ao"]  # its clock are the samples of the galvos
    gate = np.concatenate(board.do)
    assert len(gate) == (pulses.lines + 1) * 80 and not gate[-1]
    us = np.flatnonzero(gate) * 2.0  # of the board; the mirrors are LAG_US behind
    lit = np.unique(((us - LAG_US) % 160) // 2).astype(int)
    if turn:
        assert lit.min() >= 60 and lit.max() < 80 and len(lit) >= 18  # none while pixels are recorded
        assert np.array_equal(np.unique((us - LAG_US) // 160).astype(int), np.flatnonzero(pulses.gate(0, pulses.lines)))
    else:
        assert np.array_equal(gate.reshape(-1, 80).all(axis=1), pulses.gate(0, pulses.lines + 1)) and gate.sum() % 80 == 0
    scanner.close()
    assert board.levels["Dev1/port0/line1"] is False


def test_a_rate_that_the_board_only_comes_near_to(cfg, monkeypatch):
    board = Board(monkeypatch)
    scanner, _ = opened(cfg)
    board.coerce = 1.00001
    with pytest.raises(RuntimeError, match="another time for a pixel"):
        scanner.start(make_plan(cfg))
    scanner.close()


# ------------------------------------------------------------------ the window
def test_settings_show_what_the_setup_can_have(tmp_path):
    from PySide6 import QtWidgets

    from pyris.gui.twophoton.settings import sections
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def field(cfg, *path):
        return next((f for _, _, _, fields in sections(cfg) for f in fields if f.path == path), None)

    def can(f):
        w = f.widget
        return {w.itemData(i): w.model().item(i).isEnabled() for i in range(w.count())}
    lab = load_config(rigs.RIG_FOLDER / "rig2-2p" / "rig.yaml")
    assert can(field(lab, "scan", "mirrors")) == {RESONANT: True, GALVOS: False, MEMS: False}
    assert not can(field(lab, "hardware", "scanner"))["ni-galvos"] and not can(field(lab, "hardware", "digitizer"))["ni_analog"]
    assert can(field(lab, "hardware", "scanner"))["ni-resonant"] and field(lab, "scan", "resonance_hz") and not field(lab, "scan", "pixel_us")
    new = new_setup(tmp_path)
    assert can(field(new, "scan", "mirrors")) == {RESONANT: True, GALVOS: True, MEMS: False}
    assert can(field(new, "hardware", "scanner"))["ni-galvos"]
    new["scan"]["mirrors"] = GALVOS
    assert field(new, "scan", "turn_us") and field(new, "digitizer", "inputs") and not field(new, "scan", "resonance_hz")


def test_rig_files_name_what_they_have():
    for name in ("rig2-2p", "rig4-2p"):
        data = yaml.safe_load(shipped(rigs.RIG_FOLDER / name / "rig.yaml").read_text(encoding="utf-8"))
        assert data["scan"]["mirror_types"] == [RESONANT]
