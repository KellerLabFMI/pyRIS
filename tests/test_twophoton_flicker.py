"""Monitor flicker of the two-photon setups: its times, how the scanner's board plays them, and its panel."""

import copy
import os
import sys
import time
import types

import numpy as np
import pytest
import yaml

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_twophoton_engine import details, light, make  # noqa: E402

from pyris import rigs  # noqa: E402
from pyris.engine.config import load_config  # noqa: E402
from pyris.engine.opto import StimEvent  # noqa: E402
from pyris.engine.twophoton import flicker  # noqa: E402
from pyris.engine.twophoton.engine import TwoPhotonEngine  # noqa: E402
from pyris.engine.twophoton.settings import TWOPHOTON  # noqa: E402

IRIS = [9, 18, 23, 20]  # of rig 2


@pytest.fixture
def cfg():
    return copy.deepcopy(TWOPHOTON)


def dark(times):
    return np.flatnonzero(~flicker.pattern(times)).tolist()


def test_calculated_times_cover_the_pixels(cfg):
    times = flicker.calculated(cfg)
    first, image, half = 2512 / 200, 750 * 4 / 200, 1e6 / 24000
    off = set(dark(times))
    for begin in (first, first + half):  # each µs in which pixels are recorded
        assert set(range(int(begin), int(np.ceil(begin + image)))) <= off
    assert flicker.times_of(cfg) == times and flicker.lit_share(times, cfg) > 0.5
    # nearly the same as those that the lab found by hand with Iris
    assert np.abs(np.cumsum(times) - np.cumsum(IRIS)).max() <= 3
    cfg["flicker"]["timing_us"] = IRIS
    assert flicker.times_of(cfg) == IRIS
    cfg["digitizer"]["samples_per_pixel"] = 11  # the image takes the whole line
    with pytest.raises(ValueError, match="by hand"):
        flicker.calculated(cfg)


def test_pattern_and_what_is_refused(cfg):
    lit = flicker.pattern(IRIS)
    assert len(lit) == 71 and lit[-1] and dark(IRIS) == [*range(9, 27), *range(50, 70)]
    assert not flicker.problem(IRIS, cfg) and not flicker.problem([80, 0, 0, 0], cfg)
    assert "at most 80" in flicker.problem([81, 0, 0, 0], cfg)  # the counter would miss the next pulse
    for times in ([1, 2, 3], [-1, 5, 5, 5], [1.5, 5, 5, 5]):
        assert "four times" in flicker.problem(times, cfg)


@pytest.mark.parametrize("rig", ["rig2-2p", "rig4-2p"])
def test_rig_files(rig):
    c = load_config(rigs.RIG_FOLDER / rig / "rig.yaml")
    assert not flicker.problem(flicker.times_of(c), c)
    assert c["flicker"]["line"] not in ("", c["scanner"]["shutter_line"], c["scanner"]["opto_line"])


class Stream:
    """The buffer of a task: full after 5 s of lines."""

    def __init__(self, task):
        self.task = task

    @property
    def space_avail(self):
        return 10 ** 9 if sum(d.shape[-1] for d in self.task.written) < 240000 else 0


class Board:
    """nidaqmx that keeps every task, and counts `pulses` per second on any terminal."""

    def __init__(self, monkeypatch, pulses=12000.0):
        self.tasks, self.levels, self.log, self.fail, self.now = [], {}, [], False, 0.0
        self.pulses = pulses
        board = self

        class Task:
            def __init__(self):
                self.lines, self.asked, self.data, self.running, self.open = [], {}, None, False, True
                self.count = types.SimpleNamespace()
                self.do_channels = types.SimpleNamespace(add_do_chan=self.lines.append, all=types.SimpleNamespace())
                self.outputs, self.written = [], []
                self.ao_channels = types.SimpleNamespace(add_ao_voltage_chan=lambda name, **k: self.outputs.append(name))
                self.co_channels = types.SimpleNamespace(add_co_pulse_chan_freq=lambda name, **k: self.asked.update(counter=name, **k),
                                                         add_co_pulse_chan_time=lambda name, **k: types.SimpleNamespace())
                self.ci_channels = types.SimpleNamespace(add_ci_count_edges_chan=lambda name: self.count)
                self.timing = types.SimpleNamespace(cfg_samp_clk_timing=lambda rate, **k: self.asked.update(rate=rate, **k),
                                                    cfg_implicit_timing=lambda **k: self.asked.update(k))
                self.start_trigger = types.SimpleNamespace(cfg_dig_edge_start_trig=lambda s: self.asked.update(trigger=s))
                self.triggers = types.SimpleNamespace(start_trigger=self.start_trigger)
                self.out_stream = Stream(self)
                board.tasks.append(self)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                self.close()

            def write(self, data, auto_start=False):
                self.data = data
                if not auto_start:
                    self.written.append(np.asarray(data))
                elif len(self.lines + self.outputs) == 1:
                    board.levels[(self.lines + self.outputs)[0]] = data
                    board.log.append(((self.lines + self.outputs)[0], data))

            def read(self):
                return board.pulses * board.now

            def is_task_done(self):
                if board.fail:
                    raise RuntimeError("no more samples")
                return False

            def start(self):
                self.running = True

            def close(self):
                self.open = False
                board.log.append(("closed", self))
        ni = types.ModuleType("nidaqmx")
        ni.Task = Task
        ni.system = types.ModuleType("nidaqmx.system")
        ni.system.Device = lambda name: types.SimpleNamespace(product_type="PXIe-6341")
        ni.constants = types.ModuleType("nidaqmx.constants")
        ni.constants.AcquisitionType = types.SimpleNamespace(FINITE="finite", CONTINUOUS="continuous")
        ni.constants.RegenerationMode = types.SimpleNamespace(ALLOW_REGENERATION="again", DONT_ALLOW_REGENERATION="once")
        for name, m in (("nidaqmx", ni), ("nidaqmx.system", ni.system), ("nidaqmx.constants", ni.constants)):
            monkeypatch.setitem(sys.modules, name, m)
        from pyris.drivers.scanner import ni_resonant

        def sleep(seconds):
            self.now += seconds
        monkeypatch.setattr(ni_resonant, "time", types.SimpleNamespace(sleep=sleep, perf_counter=lambda: self.now, monotonic=time.monotonic))

    def flickering(self):
        return [t for t in self.tasks if t.open and t.running]


def scanner(cfg, **more):
    from pyris.drivers.scanner.ni_resonant import NiResonant
    cfg["scanner"].update(shutter_line="port0/line16", line_clock_in="/Dev2/PFI0")
    cfg["flicker"].update({"line": "port0/line10", "inverted_line": "port0/line11", "clock_in": "/Dev2/PFI2", "counter": "ctr2", **more})
    s = NiResonant(cfg)
    s.open()
    return s


def test_board_plays_the_pattern_with_every_period(cfg, monkeypatch):
    board = Board(monkeypatch)
    s = scanner(cfg)
    assert not any("line1" in k and k != "Dev2/port0/line16" for k in board.levels)  # not touched before it is used
    s.set_flicker("flicker", IRIS)
    assert s.swinging_v == 4.5  # its pulses are the clock
    ticks, lines = sorted(board.flickering(), key=lambda t: bool(t.lines))
    assert ticks.asked == {"counter": "Dev2/ctr2", "freq": 1e6, "duty_cycle": 0.5, "sample_mode": "finite", "samps_per_chan": 71,
                           "trigger": "/Dev2/PFI2"} and ticks.start_trigger.retriggerable
    assert lines.lines == ["Dev2/port0/line10", "Dev2/port0/line11"] and lines.asked["source"] == "/Dev2/Ctr2InternalOutput"
    assert lines.asked["samps_per_chan"] == 71 and lines.do_channels.all.do_use_only_on_brd_mem and lines.data.dtype == bool
    assert np.array_equal(lines.data[0], flicker.pattern(IRIS)) and np.array_equal(lines.data[1], ~lines.data[0])
    s.stop()
    assert len(board.flickering()) == 2 and not s.flicker_problem  # it goes on between the scans
    s.set_flicker("dark")
    assert not board.flickering() and board.levels["Dev2/port0/line10"] is False and board.levels["Dev2/port0/line11"] is True
    s.set_flicker("flicker", IRIS)
    board.fail = True
    assert "no more samples" in s.flicker_problem and not s.problem  # no reason to end a scan
    s.close()
    assert not board.flickering() and board.levels["Dev2/port0/line10"] is True and board.levels["Dev2/port0/line11"] is False


def test_board_refuses_what_would_not_flicker(cfg, monkeypatch):
    board = Board(monkeypatch, pulses=0.0)
    s = scanner(cfg)
    for pulses in (0.0, 24000.0):  # nothing connected; the pulses of the lines
        board.pulses = pulses
        with pytest.raises(RuntimeError, match=f"gives {pulses:.0f} pulses per second instead of 12000"):
            s.set_flicker("flicker", IRIS)
        assert board.levels["Dev2/port0/line10"] is True and not board.flickering()
    with pytest.raises(ValueError, match="add up"):
        s.set_flicker("flicker", [50, 50, 50, 50])
    s.close()
    s = scanner(cfg, clock_in="", counter="")
    with pytest.raises(RuntimeError, match="flicker.clock_in, flicker.counter"):
        s.set_flicker("flicker", IRIS)
    s = scanner(cfg, inverted_line="")
    board.pulses = 12000.0
    s.set_flicker("flicker", IRIS)
    assert np.array_equal(board.tasks[-1].data, flicker.pattern(IRIS))
    s.cfg["scanner"]["opto_line"] = "port0/line1"
    from pyris.engine.twophoton.scan import make_plan
    pulses = types.SimpleNamespace(galvo_v=None, turn_us=(28.6, 24.6))
    with pytest.raises(RuntimeError, match="analog output"):
        s.start(make_plan(cfg), pulses)
    s.cfg["scanner"].update(opto_line="ao0", opto_counters=["ctr0", "ctr1"])
    with pytest.raises(RuntimeError, match="itself uses"):
        s.start(make_plan(cfg), pulses)
    s.cfg["scanner"].update(opto_line="ao1", opto_counters=["ctr0", "ctr2"])
    with pytest.raises(RuntimeError, match="ctr2 is entered for"):
        s.start(make_plan(cfg), pulses)


@pytest.mark.parametrize("turn, layers", [(True, 1), (False, 3)])
def test_opto_pulses_on_an_analog_output_beside_the_flicker(cfg, monkeypatch, turn, layers):
    from pyris.drivers.scanner import ni_resonant
    from pyris.engine.opto import OptoPlan
    from pyris.engine.twophoton.opto import make_pulses
    from pyris.engine.twophoton.scan import make_plan, waveforms
    board = Board(monkeypatch)
    cfg["scanner"].update(opto_line="ao1", opto_counters=["ctr0", "ctr1"])
    cfg["acquisition"].update(opto_turn_round=turn, layers=layers)
    s = scanner(cfg)
    s.set_flicker("flicker", IRIS)
    monkeypatch.setattr(ni_resonant.ScanPulseOutput, "AHEAD_S", 0.5)
    pulses = make_pulses(OptoPlan(events=[StimEvent(0.3, [], pulse_ms=15, freq_hz=20, n_pulses=20, power_mw=20)]), cfg, 24000.0)[0]
    plan = make_plan(cfg)
    s.start(plan, pulses)
    assert len([t for t in board.flickering() if t.lines]) == 1 and s.task is None  # the flicker goes on
    scan = next(t for t in board.flickering() if len(t.outputs) > 1)
    assert scan.outputs == [f"Dev2/{k}" for k in ("ao0", "ao2", *(["ao3"] if layers > 1 else []), "ao1")]
    assert scan.asked["source"] == ("/Dev2/Ctr1InternalOutput" if turn else "/Dev2/PFI0") and scan.asked["sample_mode"] == "continuous"
    end = time.time() + 5
    while sum(d.shape[1] for d in scan.written) < 60000 * (1 + turn) and time.time() < end:
        time.sleep(0.01)
    out = np.hstack(scan.written)
    k = out.shape[1] // (1 + turn)
    wave = waveforms(plan, cfg["scanner"], cfg["piezo"])
    lines = (np.arange(k) + turn) % len(wave["galvo_y"])  # in the turn-round the galvo already goes to the next line
    light = 5.0 * pulses.gate(0, k)
    assert k >= 60000 > pulses.lines and np.allclose(out[0, ::1 + turn], wave["galvo_y"][lines]) and np.allclose(out[1], 4.5)
    assert np.array_equal(out[-1, ::1 + turn], light) and light.any() and (not turn or not out[-1, 1::2].any())
    if layers > 1:
        assert np.allclose(out[2], wave["piezo"][lines])
    board.log.clear()
    s.stop()
    assert board.log.index(("Dev2/port0/line16", False)) < board.log.index(("closed", scan)) < board.log.index(("Dev2/ao1", 0.0))
    assert len(board.flickering()) == 2
    s.start(plan, pulses)
    board.fail = True
    end = time.time() + 5
    while not s.problem and time.time() < end:
        time.sleep(0.01)
    assert "galvo with them" in s.problem
    s.close()
    assert board.levels["Dev2/ao1"] == 0.0 and not board.flickering()


@pytest.fixture
def engine(tmp_path):
    e = TwoPhotonEngine(make(tmp_path))
    e.wait_ready()
    yield e
    e.shutdown()


def test_recording_says_how_the_monitor_was(engine, tmp_path):
    e = engine
    light(e)
    e.set_flicker("flicker")
    e.set_flicker_times([10, 18, 23, 20])
    kept = yaml.safe_load((tmp_path / "rig2-2p" / "settings.yaml").read_text(encoding="utf-8"))["flicker"]
    assert kept["timing_us"] == [10, 18, 23, 20] and kept["line"] == "port0/line10"
    e.opto_plan.events = [StimEvent(0.1, [], pulse_ms=2, freq_hz=50, n_pulses=2, power_mw=5)]
    assert e.plan()[1].errors == []  # together, unless the opto laser is on a digital line
    e.cfg["scanner"]["opto_line"] = "port0/line1"
    assert any("monitor flickers" in x for x in e.plan()[1].errors)
    e.cfg["scanner"]["opto_line"] = "ao1"
    e.start_recording()
    with pytest.raises(RuntimeError, match="during a recording"):
        e.set_flicker_times(IRIS)
    e.set_flicker("dark")
    assert e.wait_idle(30)["problems"] == []
    m = details(e)
    assert m["at_start"]["monitor_flicker"] == {"mode": "flicker", "lit_dark_lit_dark_us": [10, 18, 23, 20]}
    assert "Monitor dark" in [c["text"] for c in m["changes"]]
    with pytest.raises(ValueError, match="add up"):
        e.set_flicker_times([100, 100, 100, 100])


def test_refusal_of_the_board_is_shown(engine):
    e = engine
    e.set_flicker("flicker")
    e.commands.put(("flicker", ("flicker", [100, 100, 100, 100])))
    end = time.time() + 5
    while e.flicker["mode"] == "flicker" and time.time() < end:
        e.poll()
        time.sleep(0.01)
    assert e.flicker["mode"] == "off" and any("add up" in text and level == "ERROR" for _, level, text in e.log)
    e.start_live()
    end = time.time() + 5
    while not e.progress.get("frames") and time.time() < end:
        e.poll()
        time.sleep(0.01)
    assert e.progress["frames"]  # the acquisition process still works


def test_panel(engine):
    from PySide6 import QtWidgets
    from pyris.gui.twophoton.flicker_panel import FlickerPanel
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    problems = []
    p = FlickerPanel(engine, problems.append)
    assert [w.value() for w in p.times] == IRIS
    p.update_state()
    p.buttons["flicker"].click()
    assert engine.flicker["mode"] == "flicker" and "Lit 70 %" in p.state.text()  # of 125 µs: the tests run at 8 kHz
    p.buttons["dark"].click()
    assert engine.flicker["mode"] == "dark" and not p.buttons["flicker"].isChecked()
    p.buttons["dark"].click()
    assert engine.flicker["mode"] == "off" and p.state.text() == "Lit all the time"
    p.times[0].setValue(100)
    assert "add up" in problems[-1] and p.times[0].value() == 9
    p.calculate.click()
    assert engine.cfg["flicker"]["timing_us"] == flicker.calculated(engine.cfg) == [w.value() for w in p.times]
    p.deleteLater()
    app.processEvents()
