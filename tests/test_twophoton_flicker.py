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
    assert c["flicker"]["second_line"] == ("port0/line12" if rig == "rig2-2p" else "")
    assert c["flicker"]["line"] not in ("", c["scanner"]["shutter_line"], c["scanner"]["opto_line"])


class Board:
    """nidaqmx that keeps every task, and counts `pulses` per second on any terminal."""

    def __init__(self, monkeypatch, pulses=12000.0):
        self.tasks, self.levels, self.fail, self.now = [], {}, False, 0.0
        self.pulses = pulses
        board = self

        class Task:
            def __init__(self):
                self.lines, self.asked, self.data, self.running, self.open = [], {}, None, False, True
                self.count = types.SimpleNamespace()
                self.do_channels = types.SimpleNamespace(add_do_chan=self.lines.append, all=types.SimpleNamespace())
                self.ao_channels = types.SimpleNamespace(add_ao_voltage_chan=lambda *a, **k: None)
                self.co_channels = types.SimpleNamespace(add_co_pulse_chan_freq=lambda name, **k: self.asked.update(counter=name, **k))
                self.ci_channels = types.SimpleNamespace(add_ci_count_edges_chan=lambda name: self.count)
                self.timing = types.SimpleNamespace(cfg_samp_clk_timing=lambda rate, **k: self.asked.update(rate=rate, **k),
                                                    cfg_implicit_timing=lambda **k: self.asked.update(k))
                self.start_trigger = types.SimpleNamespace(cfg_dig_edge_start_trig=lambda s: self.asked.update(trigger=s))
                self.triggers = types.SimpleNamespace(start_trigger=self.start_trigger)
                self.out_stream = types.SimpleNamespace()
                board.tasks.append(self)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                self.close()

            def write(self, data, auto_start=False):
                self.data = data
                if self.lines and auto_start:
                    board.levels[self.lines[0]] = data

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
        ni = types.ModuleType("nidaqmx")
        ni.Task = Task
        ni.system = types.ModuleType("nidaqmx.system")
        ni.system.Device = lambda name: types.SimpleNamespace(product_type="PXIe-6341")
        ni.constants = types.ModuleType("nidaqmx.constants")
        ni.constants.AcquisitionType = types.SimpleNamespace(FINITE="finite", CONTINUOUS="continuous")
        ni.constants.RegenerationMode = types.SimpleNamespace(ALLOW_REGENERATION="again")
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


def test_second_line_goes_on_when_the_monitor_is_dark(cfg, monkeypatch):
    board = Board(monkeypatch)
    s = scanner(cfg, second_line="port0/line12")
    names, lit = ["Dev2/port0/line10", "Dev2/port0/line11", "Dev2/port0/line12"], flicker.pattern(IRIS)
    s.set_flicker("flicker", IRIS)
    played = next(t for t in board.flickering() if t.lines)
    assert played.lines == names and np.array_equal(played.data, [lit, ~lit, lit])
    s.set_flicker("dark", IRIS)
    played = next(t for t in board.flickering() if t.lines)
    assert played.lines == names and np.array_equal(played.data, [~lit & lit, lit | ~lit, lit])
    s.set_flicker("off")
    assert not board.flickering() and [board.levels[n] for n in names] == [True, False, True]
    s.close()
    s = scanner(cfg, inverted_line="", second_line="port0/line12")
    s.set_flicker("flicker", IRIS)
    assert np.array_equal(next(t for t in board.flickering() if t.lines).data, [lit, lit])
    s.close()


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
    with pytest.raises(RuntimeError, match="same timing"):
        s.start(make_plan(cfg), types.SimpleNamespace(galvo_v=None, turn_us=None))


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
    assert any("monitor flickers" in x for x in e.plan()[1].errors)
    e.opto_plan.events = []
    e.start_recording()
    with pytest.raises(RuntimeError, match="during a recording"):
        e.set_flicker_times(IRIS)
    e.set_flicker("dark")
    assert e.flicker["times"] == [10, 18, 23, 20]  # the second line goes on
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
