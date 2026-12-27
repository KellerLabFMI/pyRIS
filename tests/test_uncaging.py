"""Aimed stimulation with two photons: the board of the second pair of galvos, a Pockels cell or AOM, and a power for each event."""

import copy
import csv
import os
import sys
import threading
import time
import types

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyris import drivers  # noqa: E402
from pyris.drivers.ni_aim import AimOutput, level_volts  # noqa: E402
from pyris.engine.opto import OptoPlan, OptoTarget, StimEvent  # noqa: E402
from pyris.engine.twophoton.head import mark_plan, nominal_calibration  # noqa: E402
from pyris.engine.twophoton.opto import LEAD_S, make_pulses, write_stim  # noqa: E402
from pyris.engine.twophoton.scan import GALVOS, make_plan  # noqa: E402
from pyris.engine.twophoton.settings import TWOPHOTON  # noqa: E402

RATE = 24000.0
MODULATOR = {"power_control": "analog", "analog_line": "ao2", "zero_v": 0.1, "full_v": 1.3, "mw_at_full": 40.0, "max_power_mw": 30.0}


@pytest.fixture
def cfg():
    c = copy.deepcopy(TWOPHOTON)
    c["hardware"]["opto_scan_head"] = True
    c["galvo"].update(device="Dev3", galvo_x="ao0", galvo_y="ao1", clock_in="/Dev3/PFI0")
    c["scanner"].update(device="Dev2", shutter_line="port0/line16", line_clock_in="/Dev2/PFI1", shutter_open_ms=0, opto_line="port0/line1",
                        opto_counters=["ctr0", "ctr1"], resonant_start_ms=0)
    c["laser"].update(MODULATOR)
    return c


def plan(**more):
    targets = [OptoTarget("A", "point", 200, 100), OptoTarget("B", "circle", 400, 200, radius=20, fill="spiral", spacing_px=15, aspect=0.5)]
    event = {"pulse_ms": 6.0, "freq_hz": 2.0, "n_pulses": 3, **more}
    return OptoPlan(targets=targets, events=[StimEvent(0.5, ["A"], power_mw=10, **event), StimEvent(3, ["B"], power_mw=25, **{**event, "pulse_ms": 40.0})])


def pulses_of(cfg, p=None):
    out, errors, _ = make_pulses(p or plan(), cfg, RATE, 10, nominal_calibration(cfg))
    assert not errors, errors
    return out


class Board:
    """nidaqmx with analog outputs: the last volts of each, and the samples of a clocked task."""

    def __init__(self, monkeypatch):
        self.volts, self.digital, self.played, self.clocks, self.exported = {}, {}, {}, {}, []
        self.fail, self.out, self.reserved, self.lock = "", 1, 0, threading.Lock()
        board = self

        class Any:
            def __getattr__(self, k):
                return Any()

            def __call__(self, *a, **k):
                return Any()

        class Task:
            def __init__(self):
                self.names, self.limits, self.line, self.clocked, self.closed = [], [], None, False, False
                self.do_channels = types.SimpleNamespace(add_do_chan=lambda n: setattr(self, "line", n))
                self.ao_channels = types.SimpleNamespace(add_ao_voltage_chan=self._ao)
                self.co_channels, self.triggers = Any(), Any()
                self.export_signals = types.SimpleNamespace(export_signal=lambda s, to: board.exported.append(to))
                self.timing = types.SimpleNamespace(cfg_samp_clk_timing=self._clock, cfg_implicit_timing=lambda **k: None, samp_clk_rate=0)
                task = self

                class Stream:
                    space_avail = 10 ** 9

                    @property
                    def total_samp_per_chan_generated(self):
                        return board.out() if callable(board.out) else board.out
                self.out_stream = Stream()
                self.is_task_done = lambda: task._done()

            def _done(self):
                if board.fail and self.clocked and self.names:
                    raise RuntimeError(board.fail)
                return False

            def _ao(self, name, min_val, max_val):
                if board.reserved:
                    board.reserved -= 1
                    raise RuntimeError("the resource is reserved")
                self.names.append(name)
                self.limits.append((min_val, max_val))

            def _clock(self, rate, **k):
                self.clocked, self.timing.samp_clk_rate = True, rate
                board.clocks[(self.names or [self.line])[0]] = {"rate": rate, **k}

            def __enter__(self):
                return self

            def __exit__(self, *a): ...

            def write(self, data, auto_start=False):
                data = np.atleast_2d(np.asarray(data, float))
                if not self.clocked:
                    if self.line:
                        board.digital[self.line] = bool(data[0, 0])
                        return
                    data = data.reshape(len(self.names), -1)
                for n, row, (lo, hi) in zip(self.names, data, self.limits):
                    assert lo <= row.min() and row.max() <= hi
                    if self.clocked:
                        board.played.setdefault(n, []).append(row)
                    else:
                        board.volts[n] = float(row[-1])

            def start(self): ...

            def close(self): ...
        ni = types.ModuleType("nidaqmx")
        ni.Task, ni.system = Task, types.ModuleType("nidaqmx.system")
        ni.system.Device = lambda name: types.SimpleNamespace(product_type="PCIe-6343")
        ni.constants = types.ModuleType("nidaqmx.constants")
        for n in ("AcquisitionType", "RegenerationMode", "Signal"):
            setattr(ni.constants, n, Any())
        for name, m in (("nidaqmx", ni), ("nidaqmx.system", ni.system), ("nidaqmx.constants", ni.constants)):
            monkeypatch.setitem(sys.modules, name, m)

    def all_of(self, name):
        return np.concatenate(self.played[name])


def until(true, seconds=5):
    end = time.monotonic() + seconds
    while not true() and time.monotonic() < end:
        time.sleep(0.01)
    assert true()


def test_volts_of_the_modulator(cfg):
    d = cfg["laser"]
    assert level_volts(d, [0, 40, 20]) == pytest.approx([0.1, 1.3, 0.7])  # half the light of a squared sine is half way
    assert level_volts({**d, "curve": "line"}, 10) == pytest.approx(0.4)
    for wrong in (41, -1, float("nan")):
        with pytest.raises(ValueError, match="0 to 40"):
            level_volts(d, wrong)
    with pytest.raises(ValueError, match="limit_v"):
        level_volts({**d, "full_v": 3}, 1)


def test_each_event_has_its_power(cfg, tmp_path):
    p = pulses_of(cfg)
    assert p.power_mw == 25 and set(p.mw[p.event == 0]) == {10} and set(p.mw[p.event == 1]) == {25}
    scan = make_plan(cfg)
    n = write_stim(tmp_path / "s.csv", p, scan, 0, 600)
    rows = list(csv.DictReader(open(tmp_path / "s.csv", encoding="utf-8")))
    assert n == len(rows) == len(p.on) and {r["power_mw"] for r in rows} == {"10", "25"}
    assert float(rows[0]["mean_power_mw"]) == pytest.approx(10 * p.share, rel=1e-3)
    cfg["hardware"]["opto_scan_head"] = False  # the whole field, also with a modulator
    whole = OptoPlan(events=[StimEvent(3, [], power_mw=5, n_pulses=1), StimEvent(1, [], power_mw=20, n_pulses=1)])
    assert make_pulses(whole, cfg, RATE)[0].mw.tolist() == [20, 5]
    cfg["laser"]["mw_at_full"] = 15.0  # more than it can give
    assert "outside 0 to 15" in make_pulses(whole, cfg, RATE)[1][0]
    cfg["laser"]["power_control"] = "usb"
    assert "one power" in make_pulses(whole, cfg, RATE)[1][0]


def test_level_of_the_modulator(cfg):
    p = pulses_of(cfg)
    lines = np.arange(p.lines + 100)
    gate = p.gate(0, len(lines))
    alone, gated = p.level(lines, True), p.level(lines, False)
    assert np.array_equal(alone > 0, gate)
    lead = round(LEAD_S * RATE)
    assert np.all(gated[gate] == alone[gate]) and gated[p.on[0] - lead] == 10 and gated[p.on[0] - lead - 1] == 0
    assert gated[p.off[0]] == 0 and not gated[p.lines:].any()  # dark between the pulses of a train, too


def test_modulator_alone_makes_whole_lines(cfg):
    cfg["laser"]["gate"] = "modulator"
    p, errors, warnings = make_pulses(plan(), cfg, RATE, 10, nominal_calibration(cfg))
    assert not errors and p.turn_us is None and "whole lines" in warnings[0]
    assert mark_plan([[0, 0]], cfg, RATE, 400)[0].turn_us is None


def scanner(cfg, name="ni_resonant"):
    s = drivers.load("scanner", name)(cfg)
    s.open()
    return s


@pytest.mark.parametrize("gate", ["ttl", "modulator"])
def test_board_aims_and_sets_the_power(cfg, monkeypatch, gate):
    cfg["laser"]["gate"] = gate
    board, p = Board(monkeypatch), pulses_of(cfg)
    s = scanner(cfg)
    s.start(make_plan(cfg), p)
    assert (s.output is None) == (gate == "modulator")
    until(lambda: s.aim.sent == p.lines + 2)
    x, y, m = (board.all_of(f"Dev3/{k}") for k in ("ao0", "ao1", "ao2"))
    clock = board.clocks["Dev3/ao0"]
    assert clock["source"] == "/Dev3/PFI0" and clock["samps_per_chan"] == len(x) == p.lines + 2
    for k in (0, len(p.on) // 2, len(p.on) - 1):  # at its place from the settling time before the light until the light is off
        a, b = p.on[k] - round(cfg["galvo"]["settle_us"] * 1e-6 * RATE), p.off[k]
        assert np.all(x[a:b] == p.spots[k][3]) and np.all(y[a:b] == p.spots[k][4])
        assert np.all(m[p.on[k]:p.off[k]] == level_volts(cfg["laser"], p.mw[k]))
    assert (x[0], y[0]) == (8, 8) == (x[-1], y[-1]) and m[0] == m[-1] == 0.1
    s.stop()
    assert board.volts["Dev3/ao0"] == board.volts["Dev3/ao1"] == 8 and board.volts["Dev3/ao2"] == 0.1 and not s.problem


def test_two_imaging_galvos_give_their_pixel_clock(cfg, monkeypatch):
    cfg["scan"]["mirrors"] = GALVOS
    cfg["scanner"].update(galvo_x="ao0", pixel_clock_out="/Dev2/PFI5")
    board, scan = Board(monkeypatch), make_plan(cfg)
    p = make_pulses(plan(), cfg, scan.line_rate_hz, 100, nominal_calibration(cfg))[0]
    s = scanner(cfg, "ni_galvos")
    s.start(scan, p)
    per_line = scan.roi[2] + scan.turn_px
    until(lambda: s.aim.sent == p.lines + 2, 20)
    assert board.exported == ["/Dev2/PFI5"] and board.clocks["Dev3/ao0"]["samps_per_chan"] == (p.lines + 2) * per_line
    m = board.all_of("Dev3/ao2")[::per_line]
    assert np.all(m[p.on[0]:p.off[0]] == level_volts(cfg["laser"], 10))
    s.stop()


@pytest.mark.parametrize("what", ["board", "clock"])
def test_what_stops_the_board_ends_the_light(cfg, monkeypatch, what):
    board = Board(monkeypatch)
    s = scanner(cfg)
    s.start(make_plan(cfg), pulses_of(cfg))
    board.volts.clear()
    if what == "board":
        board.fail = "underflow"
    until(lambda: s.problem)  # the clock: this board counts no further than 1
    assert ("underflow" if what == "board" else "clock of the scanner has stopped") in s.problem
    until(lambda: board.volts.get("Dev3/ao2") == 0.1 and board.volts.get("Dev3/ao0") == 8)
    s.stop()


def test_what_is_not_entered_is_refused(cfg, monkeypatch):
    Board(monkeypatch)
    p, scan = pulses_of(cfg), make_plan(cfg)
    s = scanner(cfg)
    cfg["galvo"]["clock_in"] = cfg["laser"]["zero_v"] = None
    with pytest.raises(RuntimeError, match="galvo.clock_in, laser.zero_v"):
        s.start(scan, p)
    cfg["galvo"].update(clock_in="/Dev2/PFI0", device="dev2")
    cfg["laser"]["zero_v"] = 0.1
    with pytest.raises(RuntimeError, match="board of their own"):
        s.start(scan, p)
    assert s.task is None and not AimOutput.needed(cfg, None)


def test_laser_behind_a_modulator(cfg, monkeypatch):
    board = Board(monkeypatch)
    laser = drivers.load("laser", "modulated")(cfg)
    laser.open()
    assert board.volts == {"Dev3/ao2": 0.1}
    laser.set_power(30)
    with pytest.raises(ValueError, match="max_power_mw"):
        laser.set_power(31)
    laser.set_emission(True)
    board.volts.clear()
    board.reserved = 3  # the scan is just ending
    laser.close()
    assert board.volts == {"Dev3/ao2": 0.1} and not laser.emission
    cfg["laser"]["mw_at_full"] = None
    with pytest.raises(RuntimeError, match="laser.mw_at_full"):
        drivers.load("laser", "modulated")(cfg).open()


def test_present_setups_have_none_of_it():
    from PySide6.QtWidgets import QApplication

    from pyris import rigs
    from pyris.engine import newrig
    from pyris.engine.config import load_config
    from pyris.gui.twophoton.settings import sections
    app = QApplication.instance() or QApplication([])  # noqa: F841

    def shown(c):
        found = {s[0]: s for s in sections(c)}
        return "Opto scan head" in found, any(f.path == ("laser", "power_control") for f in found["Laser"][3])

    for rig in ("rig2-2p", "rig4-2p"):
        c = load_config(rigs.RIG_FOLDER / rig / "rig.yaml")
        assert not c["hardware"]["opto_scan_head"] and c["laser"]["power_control"] == "usb" and not c["galvo"]["device"]
        assert shown(c) == (False, False)
        c["hardware"]["opto_scan_head"] = True  # its tick box in the Settings brings the rest
        assert shown(c) == (True, True)
    assert shown(newrig.empty("twophoton")) == (True, True)
