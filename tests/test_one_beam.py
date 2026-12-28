"""The imaging laser that a board switches at exact places (engine/twophoton/beam.py): dark in the turns, stimulation with the same beam, gates of the PMTs, and
two lasers in turn. First what is calculated, then the drivers on a model of the NI board."""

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
from pyris.engine.opto import OptoPlan, OptoTarget, StimEvent  # noqa: E402
from pyris.engine.twophoton import beam, fret, gate  # noqa: E402
from pyris.engine.twophoton.devices import WORLD  # noqa: E402
from pyris.engine.twophoton.opto import make_pulses, write_stim  # noqa: E402
from pyris.engine.twophoton.scan import GALVOS, RESONANT, layer_names, make_plan, set_timing, waveforms  # noqa: E402
from pyris.engine.twophoton.settings import TWOPHOTON  # noqa: E402

LAG = 7  # pixels of 2 µs


@pytest.fixture
def cfg():
    """Two galvos, a modulator on their board, and the imaging beam for the stimulation."""
    c = copy.deepcopy(TWOPHOTON)
    c["scan"].update(mirrors=GALVOS, mirror_types=[RESONANT, GALVOS], pixels=60, lines=40, flyback_lines=6, min_lines=16, min_pixels=16, pixel_us=2.0, turn_us=40.0,
                     mirror_lag_us=2.0 * LAG)
    c["scanner"].update(device="Dev1", galvo_x="ao0", galvo_y="ao1", resonant_amplitude="ao4", piezo="ao2", shutter_line="port0/line7", shutter_open_ms=0)
    c["digitizer"].update(inputs=["ai0", "ai1"], polarity=1)
    c["power"].update(analog_line="Dev1/ao3", zero_v=0.1, full_v=1.3, limit_v=[0.0, 1.5], timed=True, mw_at_full={920: 100.0}, max_percent=80.0)
    c["laser"].update(beam="imaging", power_control="analog", max_power_mw=40.0, min_pulse_us=10)
    c["galvo"]["settle_us"] = 100
    set_timing(c)
    return c


def events(**more):
    targets = [OptoTarget("A", "point", 10, 8), OptoTarget("B", "point", 50, 35)]
    return OptoPlan(targets=targets, events=[StimEvent(0.05, ["A"], **{"pulse_ms": 0.6, "freq_hz": 50, "n_pulses": 3, "power_mw": 20, **more}),
                                             StimEvent(0.2, ["A", "B"], pulse_ms=3, freq_hz=50, n_pulses=1, power_mw=30)])


def pulses_of(cfg, plan=None, nm=920):
    return make_pulses(plan or events(), cfg, make_plan(cfg).line_rate_hz, 10, nm=nm)


def add_second(c, line="Dev1/ao4"):
    c["second_laser"].update(present=True, nm=1040, analog_line=line, zero_v=0.0, full_v=1.0, mw_at_full=50.0, max_power_mw=20.0)
    c["acquisition"]["lasers"] = 2


def mirrors(rows, limit=None):
    """Where the two galvos are: their voltage, LAG samples ago."""
    return np.pad(rows[:2], ((0, 0), (LAG, 0)), mode="edge")[:, :rows.shape[1]]


# ------------------------------------------------------------------ what is calculated
def test_the_beam_stands_at_its_target_while_it_is_lit(cfg):
    p, errors, warnings = pulses_of(cfg)
    assert not errors and "dark in the images" in warnings[0]
    plan = make_plan(cfg)
    wave = waveforms(plan, cfg["scanner"], cfg["piezo"])
    first, end = 0, int(p.visit.back[-1]) + 3200
    rows = beam.Waves(cfg, plan, wave, p).rows(first, end, (50.0,))
    at, light, v = mirrors(rows), rows[2], p.visit
    level = [float(beam.modulator_volts(cfg["power"], mw / 100)) for mw in (20, 30)]
    lit = np.zeros(end, bool)
    for k in range(len(v.on)):
        here = slice(v.on[k], v.off[k])
        assert np.allclose(at[:, here], np.array(p.spots[k][3:5])[:, None])  # the mirrors, not only their voltage
        assert np.allclose(light[here], level[p.event[k]])
        lit[here] = True
    away = np.zeros(end, bool)
    for a, b in zip(v.leave, v.back):
        away[a:b] = True
        assert b % v.per_line == 0
    assert np.all(light[away & ~lit] == 0.1)  # dark on the way
    plain = beam.Waves(cfg, plan, wave).rows(first, end, (50.0,))
    assert np.array_equal(rows[:, ~away], plain[:, ~away])  # and in between the image goes on as if nothing had been
    fastest = np.abs(np.diff(plain[:2])).max()
    assert np.abs(np.diff(rows[:2])).max() < 3 * fastest  # no jump
    assert (v.off - v.on)[:3].tolist() == [300] * 3 and len(v.leave) == 4  # 0.6 ms; both targets of the second event in one go
    mw = [float(np.interp(x, (0, 100), (0, 100))) for x in v.percent]
    assert mw == pytest.approx([20, 20, 20, 30, 30])


def test_any_stretch_of_samples_is_the_same(cfg):
    p, plan = pulses_of(cfg)[0], make_plan(cfg)
    w = beam.Waves(cfg, plan, waveforms(plan, cfg["scanner"], cfg["piezo"]), p)
    whole = w.rows(0, 40000, (30.0,))
    assert np.array_equal(whole, np.hstack([w.rows(a, a + 777 if a + 777 < 40000 else 40000, (30.0,)) for a in range(0, 40000, 777)]))
    later = beam.Waves(cfg, plan, waveforms(plan, cfg["scanner"], cfg["piezo"]), p.later(80)).rows(0, 40000, (30.0,))
    assert np.array_equal(later[:, 6400:], whole[:, :-6400])  # 80 lines, a round of the galvos


@pytest.mark.parametrize("change, words", [
    ({"scan": {"mirrors": RESONANT}}, "two galvos"), ({"hardware": {"power": "elliptec"}}, "Pockels cell or AOM"), ({"power": {"timed": False}}, "switched together"), ({"power": {"analog_line": "Dev2/ao0"}}, "board that moves them"),
    ({"galvo": {"settle_us": 10}}, "time to settle"), ({"laser": {"max_power_mw": 25.0}}, "outside 0 to 25"), ({"power": {"max_percent": 25.0}}, "at most 25"),
    ({"power": {"mw_at_full": {}}}, "not measured")])
def test_what_is_refused(cfg, change, words):
    rate = make_plan(cfg).line_rate_hz
    for section, values in change.items():
        cfg[section].update(values)
    got, errors, _ = make_pulses(events(), cfg, rate, 10, nm=920)
    assert got is None and words in " ".join(errors)


def test_a_stimulus_too_early_or_too_near_to_the_next_is_refused(cfg):
    one = [OptoTarget("A", "point", 10, 8)]
    for ev, words in (([StimEvent(0.0, ["A"], pulse_ms=1, power_mw=5)], "too early"),
                      ([StimEvent(0.1, ["A"], pulse_ms=1, power_mw=5), StimEvent(0.10105, ["A"], pulse_ms=1, power_mw=5)], "overlap"),
                      ([StimEvent(0.1, ["C"], pulse_ms=1, power_mw=5)], "does not exist"),
                      ([StimEvent(0.1, ["A"], pulse_ms=0.004, power_mw=5)], "shortest"),
                      ([StimEvent(0.1, ["A"], pulse_ms=1, power_mw=float("nan"))], "not a number")):
        got, errors, _ = pulses_of(cfg, OptoPlan(targets=one, events=ev))
        assert got is None and words in " ".join(errors), errors


def test_times_that_are_saved(cfg, tmp_path):
    p, scan = pulses_of(cfg)[0], make_plan(cfg)
    assert write_stim(tmp_path / "s.csv", p, scan, 0, 1000) == 5
    rows = list(csv.DictReader(open(tmp_path / "s.csv", encoding="utf-8")))
    first = {k: float(rows[0][k]) for k in ("on_s", "off_s", "dark_from_s", "dark_to_s", "power_mw", "x_px")}
    assert first["on_s"] == pytest.approx(0.05, abs=2e-6) and first["off_s"] == pytest.approx(0.0506, abs=2e-6)
    assert first["dark_from_s"] == pytest.approx(0.0499, abs=2e-6) and first["dark_to_s"] >= 0.0507 and (first["power_mw"], first["x_px"]) == (20, 10)
    assert rows[3]["dark_from_s"] == rows[4]["dark_from_s"] and [r["target"] for r in rows] == ["A", "A", "A", "A", "B"]


@pytest.mark.parametrize("two", [False, True])
def test_light_only_where_pixels_are_recorded(cfg, two):
    if two:
        add_second(cfg)
    plan = make_plan(cfg)
    on, per_line = beam.lit(plan, cfg), 80
    lag = np.roll(on, -LAG, axis=1).reshape(len(on), -1, per_line)  # as the mirrors are
    assert lag.shape[0] == 1 + two and on.shape[1] == len(waveforms(plan, cfg["scanner"], cfg["piezo"])["galvo_x"])
    frames = lag.reshape(len(on), -1, 40, per_line)
    for f in range(frames.shape[1]):
        shining = frames[f % 2 if two else 0, f]
        assert shining[6:, :60].all() and not shining[:5].any() and shining[6:].mean() < 0.9
        if two:
            assert not frames[1 - f % 2, f].any()  # the other one is dark
    cfg["power"]["dark_return"] = False
    assert beam.lit(plan, cfg).sum() == on.shape[1]


def test_two_lasers_count_as_layers(cfg):
    add_second(cfg)
    plan = make_plan(cfg)
    assert (plan.layers, plan.depths, plan.lasers) == (2, 1, 2) and "piezo" not in waveforms(plan, cfg["scanner"], cfg["piezo"])
    assert plan.rate_hz == pytest.approx(plan.frame_rate_hz / 2) and plan.to_dict()["lasers"] == 2
    cfg["acquisition"].update(layers=3, piezo_movement="steady")
    cfg["piezo"]["retrace_lines"] = 10
    with pytest.raises(ValueError, match="in steps"):
        make_plan(cfg)
    cfg["acquisition"]["piezo_movement"] = "steps"
    plan = make_plan(cfg)
    v = plan.piezo_v
    assert plan.layers == 6 and v[0] == v[1] < v[2] == v[3] < v[4] == v[5]
    piezo = waveforms(plan, cfg["scanner"], cfg["piezo"])["piezo"].reshape(6, 40, 80)
    assert np.allclose(piezo[0, 10:], v[0]) and np.allclose(piezo[1], v[0])  # the same depth for both
    assert layer_names(6, 2, (920, 1040))[2:4] == ["2 of 3, 920 nm", "2 of 3, 1040 nm"] and layer_names(2, 2, (920, None)) == ["920 nm", "laser 2"]
    assert layer_names(2) == ["1 of 2", "2 of 2"]
    cfg["power"]["timed"] = False
    cfg["laser"]["beam"] = "own"
    with pytest.raises(ValueError, match="Two lasers in turn need"):
        make_plan(cfg)


def test_gates_are_closed_around_the_light(cfg):
    cfg["detectors"][0].update(gate_line="port0/line3", gate_closed="high")
    cfg["detector"].update(gate_before_us=20, gate_after_us=50)
    p = pulses_of(cfg)[0]
    first, end = gate.spans(cfg, p, 80)
    shut = gate.closed(first, end, 0, int(end[-1]) + 10)
    for a, b in zip(p.visit.on, p.visit.off):
        assert shut[a - 10:b + 25].all() and not shut[a - 11]
    assert not shut[-10:].any()
    cfg["detector"]["gate_longest_ms"] = 0.5
    got, errors, _ = pulses_of(cfg)
    assert got is None and "0.5 ms are allowed" in errors[0]
    cfg["detectors"][0]["gate_closed"] = ""
    assert "at which level" in pulses_of(cfg)[1][0]


def test_gates_of_a_laser_of_its_own(cfg):
    cfg["laser"].update(beam="own", power_control="usb")
    cfg["detectors"][1].update(gate_line="port0/line3", gate_closed="low")
    cfg["acquisition"]["opto_turn_round"] = False
    plan, rate = OptoPlan(events=[StimEvent(0.1, [], pulse_ms=2, freq_hz=50, n_pulses=2, power_mw=5)]), make_plan(cfg).line_rate_hz
    p, errors, _ = make_pulses(plan, cfg, rate, 10)
    first, end = gate.spans(cfg, p, 80)
    assert not errors and np.array_equal(first, p.on * 80 - 5) and np.array_equal(end, p.off * 80 + 5)
    cfg["acquisition"]["opto_turn_round"] = True  # the images go on, so the PMTs have to see
    p, _, warnings = make_pulses(plan, cfg, rate, 10)
    assert not len(gate.spans(cfg, p, 80)[0]) and "stay open" in warnings[-1]


def test_modulator():
    d = {"zero_v": 0.2, "full_v": -0.8, "limit_v": [-1, 1], "curve": "sine"}
    assert beam.modulator_volts(d, [0, 0.5, 1]).tolist() == pytest.approx([0.2, -0.3, -0.8])
    assert beam.modulator_volts({**d, "curve": "line"}, 0.25) == pytest.approx(-0.05)
    for wrong in (-0.01, 1.01, float("nan")):
        with pytest.raises(ValueError):
            beam.modulator_volts(d, wrong)
    with pytest.raises(ValueError, match="limit_v"):
        beam.modulator_volts({**d, "limit_v": [-0.5, 1]}, 0)


def test_direct_excitation_is_taken_off():
    d, a, e = np.array([500.0, 800.0]), np.array([200.0, 100.0]), np.array([1000.0, 400.0])
    n = fret.Numbers((100.0, 20.0), 0.12, 0.03, 0.2)
    whole = a + 0.2 * e
    got = n.light(100 + d + 0.03 * whole, 20 + whole + 0.12 * d, 20 + e)
    assert np.allclose(got[0], d) and np.allclose(got[1], a)
    assert np.allclose(fret.ratio(100 + d + 0.03 * whole, 20 + whole + 0.12 * d, n, 20 + e), a / d)
    gains = [50.0, 60.0]
    known = {"donor": 0, "acceptor": 1, "zero": fret.as_measured([100.0, 20.0], gains, 920)}
    known.update({k: {**fret.as_measured(0.1, gains, 920), "donor": 0, "acceptor": 1} for k in ("leak", "back")})
    known["direct"] = {**known["leak"], "value": 0.2, "powers": [10.0, 5.0]}
    n, notes = fret.numbers(known, gains, 920, [10.0, 5.0])
    assert n.direct == 0.2 and not notes
    n, notes = fret.numbers(known, gains, 920, [10.0, 6.0])
    assert n.direct == 0 and "10 and 5 % laser power" in notes[0]
    assert fret.numbers(known, gains, 920)[0].direct == 0  # one laser: nothing to say
    meta = {"fret": fret.for_file(known, ["ch525", "ch610"], gains, 920, [10.0, 5.0])}
    assert fret.of_file(meta)[2].direct == 0.2 and fret.of_file({"fret": {k: v for k, v in meta["fret"].items() if k != "fret_direct"}})[2].direct == 0


# ------------------------------------------------------------------ the drivers, on a model of the board
class Board:
    """nidaqmx with outputs whose clock is moved by the test: `run(samples)`."""

    def __init__(self, monkeypatch):
        self.ranges, self.volts, self.levels, self.tasks, self.log, self.done, self.fail = {}, {}, {}, [], [], 0, ""
        self.lock = threading.Lock()
        board = self

        class Task:
            def __init__(self):
                self.names, self.limits, self.kind, self.clock, self.rows, self.open = [], [], "", None, [], True
                self.ao_channels = types.SimpleNamespace(add_ao_voltage_chan=lambda n, min_val=-10, max_val=10: self._add("ao", n, (min_val, max_val)))
                self.do_channels = types.SimpleNamespace(add_do_chan=lambda n, **k: self._add("do", n, None))
                self.co_channels = types.SimpleNamespace(add_co_pulse_chan_time=lambda *a, **k: self._add("co", a[0], None))
                self.timing = types.SimpleNamespace(cfg_samp_clk_timing=self._clock, samp_clk_rate=0, cfg_implicit_timing=lambda **k: None)
                self.triggers = types.SimpleNamespace(start_trigger=types.SimpleNamespace(cfg_dig_edge_start_trig=lambda s: None))
                self.out_stream, self.written, self.started = self, 0, False
                self.output_buf_size, self.regen_mode = 0, None

            def _add(self, kind, name, limits):
                self.kind = kind
                if kind == "ao":  # another range: a step of the voltage that the output holds
                    assert board.ranges.setdefault(name, limits) == limits, name
                self.names.append(name)
                self.limits.append(limits)

            def _clock(self, rate, **k):
                self.clock, self.timing.samp_clk_rate = {"rate": rate, **k}, rate

            total_samp_per_chan_generated = property(lambda self: min(board.done, self.written) if self.started else 0)
            space_avail = property(lambda self: self.output_buf_size - (self.written - self.total_samp_per_chan_generated))

            def write(self, data, auto_start=False):
                data = np.atleast_2d(np.asarray(data, float))
                if self.clock is None:
                    data = data.reshape(len(self.names), -1)
                    for n, row, lim in zip(self.names, data, self.limits):
                        (board.volts if self.kind == "ao" else board.levels)[n] = float(row[-1])
                        board.log.append((n, float(row[-1])))
                    return
                assert data.shape[0] == len(self.names), (data.shape, self.names)
                for row, lim in zip(data, self.limits):
                    assert lim is None or lim[0] <= row.min() and row.max() <= lim[1]
                self.rows.append(data)
                self.written += data.shape[1]

            def is_task_done(self):
                if board.fail:
                    raise RuntimeError(board.fail)
                return False

            def start(self):
                self.started = True
                board.tasks.append(self)

            def close(self):
                self.open = False
                board.log.append(("closed", tuple(self.names)))

            def __enter__(self):
                return self

            def __exit__(self, *a):
                self.open = False
        ni = types.ModuleType("nidaqmx")
        ni.Task, ni.system = Task, types.ModuleType("nidaqmx.system")
        ni.system.Device = lambda name: types.SimpleNamespace(product_type="PCIe-6363")
        ni.constants = types.ModuleType("nidaqmx.constants")
        ni.constants.AcquisitionType = types.SimpleNamespace(FINITE="finite", CONTINUOUS="continuous")
        ni.constants.RegenerationMode = types.SimpleNamespace(ALLOW_REGENERATION=1, DONT_ALLOW_REGENERATION=0)
        for name, m in (("nidaqmx", ni), ("nidaqmx.system", ni.system), ("nidaqmx.constants", ni.constants)):
            monkeypatch.setitem(sys.modules, name, m)

    def task(self, line):
        return next(t for t in reversed(self.tasks) if line in t.names)

    def played(self, line):
        t = self.task(line)
        return np.hstack(t.rows)[t.names.index(line)]


def until(true, seconds=30):
    end = time.monotonic() + seconds
    while not true() and time.monotonic() < end:
        time.sleep(0.005)
    assert true()


def opened(cfg, world):
    name = "ni_galvos" if cfg["scan"]["mirrors"] == GALVOS else "ni_resonant"
    s, p = drivers.load("scanner", name)(cfg, world), drivers.load("power", "pockels_cell")(cfg, world)
    s.open()
    p.open()
    return s, p


def test_galvo_board_plays_mirrors_light_and_gates(cfg, monkeypatch):
    cfg["detectors"][0].update(gate_line="port0/line3", gate_closed="high")
    cfg["detectors"][1].update(gate_line="port0/line4", gate_closed="low")
    board, world = Board(monkeypatch), np.zeros(len(WORLD))
    s, power = opened(cfg, world)
    assert board.volts["Dev1/ao3"] == 0.1 and (board.levels["Dev1/port0/line3"], board.levels["Dev1/port0/line4"]) == (0, 1)
    power.set_percent(40)
    assert board.volts["Dev1/ao3"] == 0.1 and power.arrived()  # only the scan has light
    p, plan = pulses_of(cfg)[0], make_plan(cfg)
    s.start(plan, p)
    task = board.task("Dev1/ao0")
    assert task.names == ["Dev1/ao0", "Dev1/ao1", "Dev1/ao3"] and task.regen_mode == 0 and task.written == 250000  # 0.5 s of 2 µs
    want = beam.Waves(cfg, plan, waveforms(plan, cfg["scanner"], cfg["piezo"]), p).rows(0, 250000, (40.0,))
    assert np.array_equal(np.hstack(task.rows)[:, :250000], want)
    shut = gate.closed(*gate.spans(cfg, p, 80), 0, 60000)
    assert np.array_equal(board.played("Dev1/port0/line3")[:60000], shut) and np.array_equal(board.played("Dev1/port0/line4")[:60000], ~shut)
    power.set_percent(60)  # during the scan
    assert not power.arrived()
    board.done = 60000
    until(lambda: task.written >= 300000)
    changed = int(np.flatnonzero(board.played("Dev1/ao3") == beam.modulator_volts(cfg["power"], 0.6))[0])
    assert changed >= 250000 and not power.arrived()  # not before the samples that were given already
    board.done = 260000
    until(lambda: power.arrived())
    board.done = 0
    s.stop()
    assert board.volts["Dev1/ao3"] == 0.1 and board.volts["Dev1/ao0"] == 0 and world[WORLD.index("power_live")] == 0
    assert (board.levels["Dev1/port0/line3"], board.levels["Dev1/port0/line4"]) == (0, 1) and not s.problem
    s.close()
    power.close()


@pytest.mark.parametrize("mirrors", [GALVOS, RESONANT])
def test_no_light_when_the_board_fails(cfg, monkeypatch, mirrors):
    if mirrors == RESONANT:
        resonant(cfg)
    board, world = Board(monkeypatch), np.zeros(len(WORLD))
    s, power = opened(cfg, world)
    line = cfg["power"]["analog_line"]
    power.set_percent(40)
    s.start(make_plan(cfg))
    s.set_shutter(True)
    board.volts.clear()
    board.fail = "underflow"
    until(lambda: "underflow" in s.problem)
    until(lambda: board.volts.get(line) == 0.1)
    if mirrors == GALVOS:
        until(lambda: board.levels["Dev1/port0/line7"] == 0)  # its mirrors stand still
    s.stop()
    assert board.volts[line] == 0.1 and board.levels["Dev1/port0/line7"] == 0
    s.close()


def resonant(cfg):
    cfg["scan"].update(mirrors=RESONANT, pixels=600, lines=512, flyback_lines=20)
    cfg["scanner"].update(line_clock_in="/Dev1/PFI1", resonant_start_ms=0)
    cfg["laser"].update(beam="own", power_control="usb")
    cfg["power"].update(analog_line="Dev2/ao0", clock_in="/Dev2/PFI0")


def test_resonant_mirror_with_a_second_board(cfg, monkeypatch):
    resonant(cfg)
    add_second(cfg, "Dev2/ao1")
    board, world = Board(monkeypatch), np.zeros(len(WORLD))
    s, power = opened(cfg, world)
    power.set_percent(40)
    power.set_second(30)
    with pytest.raises(ValueError, match="20 mW are allowed"):
        power.set_second(50)
    plan = make_plan(cfg)
    s.start(plan)
    task = board.task("Dev2/ao0")
    assert task.clock["source"] == "/Dev2/PFI0" and task.names == ["Dev2/ao0", "Dev2/ao1"]
    a, b = (board.played(f"Dev2/ao{k}")[:1024].reshape(2, 512) for k in (0, 1))
    on = [float(beam.modulator_volts(d, x)) for d, x in ((cfg["power"], 0.4), (cfg["second_laser"], 0.3))]
    assert np.all(a[0, 20:] == on[0]) and np.all(a[1, 1:] == 0.1) and np.all(b[1, 20:] == on[1]) and np.all(b[0] == 0)
    assert np.all(a[0, 1:18] == 0.1)  # dark in the flyback
    s.stop()
    assert (board.volts["Dev2/ao0"], board.volts["Dev2/ao1"]) == (0.1, 0)
    cfg["power"]["clock_in"] = ""
    with pytest.raises(RuntimeError, match="power.clock_in"):
        s.open()
    cfg["power"].update(clock_in="/Dev1/PFI0", analog_line="Dev1/ao3")
    with pytest.raises(RuntimeError, match="second board"):
        s.open()


def test_after_a_crash_the_light_is_switched_off_without_a_scanner(cfg, monkeypatch):
    board = Board(monkeypatch)
    p = drivers.load("power", "pockels_cell")(cfg)
    p.open()
    p.close()
    assert board.volts["Dev1/ao3"] == 0.1


def test_present_setups_have_none_of_it():
    from pyris import rigs
    from pyris.engine.config import load_config
    for rig in ("rig2-2p", "rig4-2p"):
        c = load_config(rigs.RIG_FOLDER / rig / "rig.yaml")
        assert not beam.timed(c) and not beam.same_beam(c) and beam.lasers(c) == 1 and not gate.gated(c)
        assert make_plan(c).lasers == 1
