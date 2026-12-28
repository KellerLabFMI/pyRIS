"""Lasers with few pulses, as for three photons: the detectors read with each pulse (drivers/ni_laser_clock.py), on a model of the NI board and of the laser."""

import copy
import os
import sys
import time
import types

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_one_beam import cfg as one_beam, events, pulses_of  # noqa: E402, F401
from test_twophoton_mirrors import LAG_US, Board, galvos, opened  # noqa: E402

from pyris.drivers import ni_laser_clock  # noqa: E402
from pyris.drivers.ni_laser_clock import LaserClock  # noqa: E402
from pyris.engine import computer, newrig  # noqa: E402
from pyris.engine.opto import StimEvent  # noqa: E402
from pyris.engine.twophoton import worker  # noqa: E402
from pyris.engine.twophoton.binfile import read_ini  # noqa: E402
from pyris.engine.twophoton.opto import OptoPlan, make_pulses  # noqa: E402
from pyris.engine.twophoton.scan import GALVOS, LASER, MEMS, by_laser, clock_wrong, make_plan, pixel_time, set_timing  # noqa: E402
from pyris.engine.twophoton.settings import TWOPHOTON  # noqa: E402

SHUTTER, TICKS, LIGHT = "Dev1/port0/line7", "/Dev1/Ctr0InternalOutput", "/Dev1/PFI0"


class Laser:
    """Its sync output, in real time."""

    def __init__(self, mhz=1.0):
        self.mhz, self.before, self.since = mhz, 0, time.perf_counter()

    def pulses(self):
        return self.before + int((time.perf_counter() - self.since) * self.mhz * 1e6)

    def change(self, mhz):
        self.before, self.since, self.mhz = self.pulses(), time.perf_counter(), mhz


class PulsedBoard(Board):
    """Inputs and outputs take a sample at each tick of the first counter, and that one ticks once for each pulse."""

    def __init__(self, monkeypatch, laser, at_once=True):
        super().__init__(monkeypatch)
        self.laser, self.ticking = laser, None
        board = self

        class Task(self.Task):
            def __init__(self):
                super().__init__()
                self.counter, self.first, self.trigger = {}, 0, self.triggers.start_trigger
                self.ci_channels = types.SimpleNamespace(add_ci_count_edges_chan=lambda n: self._counts("ci", n))
                self.co_channels = types.SimpleNamespace(add_co_pulse_chan_time=lambda n, **k: self._counts("co", n, **k))
                self.timing.cfg_implicit_timing = lambda **k: self.asked.update(k)
                self.control = lambda mode: board.log.append((mode, self.kind))

            def _counts(self, kind, name, **k):
                self._add(kind, name)
                self.counter = types.SimpleNamespace(**k)
                return self.counter

            def read(self):
                assert self.kind == "ci" and self.counter.ci_count_edges_term == LIGHT
                return (board.laser.pulses() + 2 ** 32 - 1000) % 2 ** 32  # it begins anew while somebody looks

            def start(self):
                if self.kind == "co":
                    assert self.asked["trigger"] == LIGHT and self.trigger.retriggerable and self.counter.co_enable_initial_delay_on_retrigger
                    board.ticking, self.first = self, board.laser.pulses()
                if self.kind == "ai":
                    board.log.append(("start", "ai"))
                    return
                super().start()

            def close(self):
                if board.ticking is self:
                    board.ticking = None
                super().close()

            avail_samp_per_chan = property(lambda self: board.ticks() - self.at if self.asked["source"] == TICKS else 0)
        self.Task = sys.modules["nidaqmx"].Task = Task
        sys.modules["nidaqmx"].system.Device = lambda name: types.SimpleNamespace(product_type="PCIe-6374", ai_simultaneous_sampling_supported=at_once)
        sys.modules["nidaqmx.constants"].TaskMode = types.SimpleNamespace(TASK_COMMIT="committed")

    def ticks(self):
        return 0 if self.ticking is None else self.laser.pulses() - self.ticking.first

    def read(self, task, out):
        if self.ticking is not None:
            self.ao.out_stream.total_samp_per_chan_generated = self.ticks()
        n = np.arange(out.shape[1]) + task.at - round(LAG_US * self.laser.mhz)  # the output that the mirrors follow now
        task.at += out.shape[1]
        x, y = (np.where(n < 0, w[0], w[n % len(w)]) for w in self.ao.data[:2])
        for c in range(len(out)):
            out[c] = np.rint(1000 * x + 3000 * y) if c == 0 else np.rint(-2000 * x)


def pulsed(cfg, mhz=1.0, **digitizer):
    cfg["digitizer"].update({"clock": LASER, "clock_in": LIGHT, "clock_counters": ["ctr0", "ctr1"], **digitizer})
    cfg["imaging_laser"]["pulse_mhz"], cfg["power"]["max_pulse_nj"] = mhz, 100.0
    set_timing(cfg)
    return cfg


@pytest.fixture
def cfg():
    return pulsed(galvos(copy.deepcopy(TWOPHOTON)))


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(LaserClock, "COUNT_S", 0.05)
    monkeypatch.setattr(LaserClock, "OFF", 0.03)  # the model is as exact as the clock of this computer


def until(done, seconds=2.0):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end
        time.sleep(0.001)


# ------------------------------------------------------------------ the plan
def test_a_pixel_has_whole_pulses(cfg):
    assert pixel_time(cfg) == 2.0 and cfg["digitizer"]["samples_per_pixel"] == 2 and cfg["digitizer"]["start_delay"] == 14
    for wanted, mhz, got, n in ((2.0, 0.4, 2.5, 1), (0.1, 1.0, 1.0, 1), (2.4, 2.0, 2.5, 5), (3.0, 0.7, 2 / 0.7, 2)):
        cfg["acquisition"]["pixel_us"] = wanted
        pulsed(cfg, mhz)
        assert pixel_time(cfg) == pytest.approx(got) and cfg["digitizer"]["samples_per_pixel"] == n
        assert make_plan(cfg).pixel_us == pytest.approx(got)


@pytest.mark.parametrize("section, change, words", [
    ("imaging_laser", {"pulse_mhz": None}, "how many pulses"), ("power", {"max_pulse_nj": None}, "highest energy"), ("imaging_laser", {"pulse_mhz": 80.0}, "too many"),
    ("digitizer", {"clock_delay_us": 0.95}, "0.02 to 0.9"), ("digitizer", {"clock_delay_us": 0}, "0.02 to 0.9"), ("digitizer", {"clock": "sun"}, "sun"),
    ("scan", {"mirrors": MEMS, "mirror_types": [GALVOS, MEMS]}, "two galvos")])
def test_what_is_refused(cfg, section, change, words):
    assert clock_wrong(cfg) == ""
    cfg[section].update(change)
    with pytest.raises(ValueError, match=words):
        make_plan(cfg)


def test_two_lasers_in_turn_are_refused(cfg):
    cfg["second_laser"]["present"] = True
    assert clock_wrong(cfg) == ""  # the second one stays dark
    cfg["acquisition"]["lasers"] = 2
    assert "in turn" in clock_wrong(cfg)


# ------------------------------------------------------------------ the drivers
@pytest.mark.parametrize("pixel_us, lines", [(1.0, 40), (2.0, 40), (3.0, 41)])
def test_every_pulse_is_one_sample_at_its_place(cfg, monkeypatch, quick, pixel_us, lines):
    cfg["scan"]["lines"], cfg["acquisition"]["pixel_us"] = lines, pixel_us
    set_timing(cfg)
    board = PulsedBoard(monkeypatch, Laser())
    scanner, digitizer = opened(cfg)
    plan = make_plan(cfg)
    try:
        scanner.start(plan)
        digitizer.start(plan)
        assert board.ticks() == 0 and digitizer.waiting() == 0 and scanner.clock_mhz is None  # both are ready, nothing moves
        scanner.go()
        assert scanner.clock_mhz == pytest.approx(1.0, rel=0.03)
        assert [e for e in board.log if e[0] == "start"] == [("start", k) for k in ("ci", "ao", "ai", "co")]  # so the first tick finds both ready
        ticks, each = board.ticking, round(pixel_us)
        assert ticks.names == ["Dev1/ctr0"] and ticks.counter.initial_delay == pytest.approx(0.1e-6) and ticks.asked["samps_per_chan"] == 1
        assert ticks.counter.high_time + ticks.counter.low_time == pytest.approx(0.1e-6)
        assert board.ao.asked["source"] == TICKS and "trigger" not in board.ao.asked and board.ao.data.shape[1] % (each * (60 + plan.turn_px)) == 0
        assert np.array_equal(board.ao.data[:, ::each], board.ao.data[:, each - 1::each])  # the same for all pulses of a pixel
        vx, vy = np.linspace(-1.75, 1.75, 60), np.linspace(-1.75, 1.75, lines)
        for n in range(4):
            i, image = digitizer.read(1.0)
            assert i == n and image.shape == (2, lines, 60)
            assert np.abs(image[0, 6:] - (1000 * vx + 3000 * vy[6:, None])).max() <= 1 and np.abs(image[1, 6:] + 2000 * vx).max() <= 1
        assert scanner.moving() and scanner.problem == ""
        scanner.set_shutter(True)
        board.log.clear()
    finally:
        scanner.stop()
        digitizer.stop()
    order = [e for e in board.log if e[0] == "closed" and e[1] in ("ao", "co", "ci") or e[1] == SHUTTER]
    assert order[0] == ("do", SHUTTER, False) and order.index(("closed", "co")) > 0 and board.ticking is None  # the beam moves until the shutter is closed
    assert scanner.clock is None and scanner.clock_mhz is None


@pytest.mark.parametrize("mhz, words", [(0.0, "No pulses"), (0.5, r"gives 0\.[45]"), (1.2, r"gives 1\.[12]")])
def test_nothing_begins_without_the_right_pulses(cfg, monkeypatch, quick, mhz, words):
    board = PulsedBoard(monkeypatch, Laser(mhz))
    scanner, digitizer = opened(cfg)
    with pytest.raises(RuntimeError, match=words):
        scanner.start(make_plan(cfg))
    assert board.ao is None and board.levels[SHUTTER] is False
    scanner.stop()  # as the engine does it
    board.laser.change(1.0)
    scanner.start(make_plan(cfg))
    digitizer.start(make_plan(cfg))
    scanner.go()
    assert digitizer.read(1.0) is not None
    scanner.close()
    digitizer.close()


def test_the_shutter_closes_when_the_pulses_stop(cfg, monkeypatch, quick):
    board = PulsedBoard(monkeypatch, Laser())
    scanner, digitizer = opened(cfg)
    plan = make_plan(cfg)
    scanner.start(plan)
    digitizer.start(plan)
    scanner.go()
    digitizer.read(1.0)
    scanner.set_shutter(True)
    assert board.levels[SHUTTER] is True and scanner.moving()
    time.sleep(0.05)
    assert scanner.problem == "" and board.levels[SHUTTER] is True
    board.laser.change(0.0)
    begin = time.monotonic()
    until(lambda: board.levels[SHUTTER] is False)
    assert time.monotonic() - begin < 0.3  # on its own, nobody has asked the scanner. About 0.04 s on a quiet computer
    until(lambda: scanner.problem)
    assert "no more pulses" in scanner.problem and "shutter was closed" in scanner.problem
    with pytest.raises(RuntimeError, match="no more pulses"):
        scanner.set_shutter(True)
    assert board.levels[SHUTTER] is False and not scanner.moving()
    board.laser.change(1.0)  # they come again: this scan stays over
    time.sleep(0.05)
    assert scanner.problem and board.levels[SHUTTER] is False
    scanner.stop()
    digitizer.stop()
    assert board.volts["Dev1/ao0"] == 0 and scanner.problem == ""
    scanner.set_shutter(True)
    scanner.close()
    assert board.levels[SHUTTER] is False


def test_a_laser_that_changes_its_pulses(cfg, monkeypatch, quick):
    monkeypatch.setattr(LaserClock, "RATE_S", 0.1)
    monkeypatch.setattr(LaserClock, "OFF", 0.1)
    board = PulsedBoard(monkeypatch, Laser())
    scanner, digitizer = opened(cfg)
    scanner.start(make_plan(cfg))
    digitizer.start(make_plan(cfg))
    scanner.go()
    time.sleep(0.3)
    assert scanner.problem == ""
    board.laser.change(0.5)
    until(lambda: scanner.problem)
    assert "instead of 1 MHz" in scanner.problem
    until(lambda: board.levels[SHUTTER] is False)
    scanner.close()
    digitizer.close()


def test_a_stop_is_no_problem(cfg, monkeypatch, quick):
    PulsedBoard(monkeypatch, Laser())
    scanner, digitizer = opened(cfg)
    scanner.start(make_plan(cfg))
    digitizer.start(make_plan(cfg))
    scanner.go()
    clock = scanner.clock
    scanner.stop()
    digitizer.stop()
    assert clock.problem == "" and not clock._thread.is_alive() and clock.ticks is None and clock.count is None


@pytest.mark.parametrize("turn", [True, False])
def test_the_stimulation_laser_goes_dark_with_it(cfg, monkeypatch, quick, turn):
    board = PulsedBoard(monkeypatch, Laser())
    cfg["acquisition"]["opto_turn_round"] = turn
    cfg["scanner"]["opto_line"] = "port0/line1"
    cfg["hardware"].update(opto=True, opto_from="imaging")
    scanner, digitizer = opened(cfg)
    plan = make_plan(cfg)
    pulses, errors, _ = make_pulses(OptoPlan(events=[StimEvent(0.01, [], pulse_ms=2, freq_hz=100, n_pulses=3, power_mw=5)]), cfg, plan.line_rate_hz)
    assert not errors
    scanner.start(plan, pulses)
    gate = np.concatenate(board.do)
    assert len(gate) == (pulses.lines + 1) * 80 * 2 and not gate[-1]  # two pulses of the imaging laser in each pixel, 160 in a line
    if turn:
        lit = np.unique((np.flatnonzero(gate) - LAG_US) % 160)  # µs, as the mirrors are
        assert lit.min() >= 120 and lit.max() < 160 and len(lit) >= 36
    else:
        assert np.array_equal(gate.reshape(-1, 160).all(axis=1), pulses.gate(0, pulses.lines + 1))
    digitizer.start(plan)
    scanner.go()
    board.levels["Dev1/port0/line1"] = True  # in a pulse
    board.laser.change(0.0)
    until(lambda: board.levels["Dev1/port0/line1"] is False and board.levels[SHUTTER] is False)
    scanner.close()
    digitizer.close()


def test_with_a_modulator_that_is_dark_in_the_turns(one_beam, monkeypatch, quick):
    cfg = pulsed(one_beam)
    board = PulsedBoard(monkeypatch, Laser())
    scanner, digitizer = opened(cfg)
    plan = make_plan(cfg)
    p, errors, _ = pulses_of(cfg, events())
    assert not errors
    scanner.start(plan, p)
    first = board.ao.data  # what the feeder has written before the start
    assert first.shape[0] == 3 and np.array_equal(first[:, ::2], first[:, 1::2])
    digitizer.start(plan)
    scanner.go()
    scanner.set_shutter(True)
    board.volts["Dev1/ao3"] = 1.0
    board.laser.change(0.0)
    until(lambda: board.volts["Dev1/ao3"] == pytest.approx(0.1) and board.levels[SHUTTER] is False)  # the voltage with the least light
    assert "no more pulses" in scanner.problem  # not that the voltages stopped, which follows from it
    scanner.close()
    digitizer.close()


def test_the_board_has_to_fit(cfg, monkeypatch):
    PulsedBoard(monkeypatch, Laser(), at_once=False)
    with pytest.raises(RuntimeError, match="one input after the other"):
        opened(cfg)
    cfg["channels"], cfg["digitizer"]["inputs"] = cfg["channels"][:1], ["ai0"]
    assert opened(cfg)[1].connected
    for missing in ({"clock_in": ""}, {"clock_counters": ["ctr0", ""]}, {"clock_counters": ["ctr0"]}):
        with pytest.raises(RuntimeError, match="not entered in the rig file: digitizer.clock"):
            opened(pulsed(copy.deepcopy(cfg), **missing))


def test_repeated_samples_are_the_same_in_any_stretch():
    from pyris.drivers.scanner.ni_galvos import repeated
    rows = repeated(lambda a, b, p: np.stack([np.arange(a, b), -np.arange(a, b)]), 3)
    whole = rows(0, 60, ())
    assert np.array_equal(whole[0], np.repeat(np.arange(20), 3))
    assert np.array_equal(whole, np.hstack([rows(a, min(a + 7, 60), ()) for a in range(0, 60, 7)]))


# ------------------------------------------------------------------ what is told and written
def test_the_counted_pulses_are_in_the_files(cfg, tmp_path):
    plan, told = make_plan(cfg), []

    class Scanner:
        keeper, problem, clock_mhz = None, "", None

        def __init__(self):
            self.cfg = cfg

        def start(self, plan, pulses=None):
            pass

        def go(self):
            self.clock_mhz = 1.0004

        moving = staticmethod(lambda: True)
        set_shutter = staticmethod(lambda on: None)
        stop = staticmethod(lambda: None)
    digitizer = types.SimpleNamespace(set_line_offset=lambda s: None, start=lambda p: None, stop=lambda: None, waiting=lambda: 0)
    run = worker.Run({"plan": plan, "run": 1, "rounds": 2, "segment": {"number": 0, "rounds": 2}}, Scanner(), digitizer, [], lambda *a: told.append(a))
    ini = [{"path": str(tmp_path / "a.ini"), "values": {"time": "1"}, "time_now": False}]
    run.writer.add({"index": 0, "unit": 0, "frames": 2, "mean_of": (0, 2), "bin": [str(tmp_path / "a.bin")], "ini": ini, "channels": [0],
                    "lost_file": str(tmp_path / "lost.txt"), "records": str(tmp_path / "records.csv")})
    run.start()
    assert ("laser_clock", 1.0004) in told
    for _ in range(2):
        run.writer.put(np.ones((plan.channels, *plan.shape), np.int16))
    run.stop()
    assert float(read_ini(str(tmp_path / "a.ini"))["pyris.laser_clock_mhz"]) == 1.0004 and not run.writer.error


# ------------------------------------------------------------------ a new setup
def test_a_new_setup_asks_for_it_only_with_two_galvos():
    from pyris.drivers import catalogue
    c = newrig.empty("twophoton")
    newrig.choose(c, "scanner", "ni-galvos")
    newrig.choose(c, "digitizer", "ni-analog-pmts")
    c["scan"]["mirrors"] = GALVOS

    def asked():
        return " ".join(catalogue.missing(c))
    assert "Pulses of the laser" not in asked()
    c["digitizer"]["clock"] = LASER
    assert by_laser(c)
    for words in ("Pulses of the laser", "Free counter for the pulses", "Pulses of light at the sample", "Highest energy of a pulse"):
        assert words in asked()
    assert computer._rate(c) > 0  # what the computer needs is told before all is entered


def test_the_settings_of_the_lab_know_nothing_of_it():
    from PySide6 import QtWidgets

    from pyris import rigs
    from pyris.engine.config import load_config
    from pyris.gui.twophoton.settings import sections
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    for name in ("rig2-2p", "rig4-2p"):
        c = load_config(rigs.RIG_FOLDER / name / "rig.yaml")
        paths = {f.path for _, _, _, fields in sections(c) for f in fields}
        assert not {("digitizer", "clock"), ("imaging_laser", "pulse_mhz"), ("power", "max_pulse_nj"), ("power", "max_focus_nj")} & paths
        assert not by_laser(c) and clock_wrong(c) == "" and c["power"]["max_pulse_nj"] is None
    c = pulsed(galvos(newrig.empty("twophoton")))
    paths = {f.path for _, _, _, fields in sections(c) for f in fields}
    assert {("digitizer", "clock"), ("digitizer", "clock_in"), ("imaging_laser", "pulse_mhz"), ("power", "max_pulse_nj")} <= paths and ("digitizer", "input_rate_mhz") not in paths


def test_names_of_the_counters(cfg):
    assert ni_laser_clock.output(cfg) == TICKS and ni_laser_clock.missing(cfg) == []
