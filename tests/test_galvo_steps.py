"""Largest step of the galvos: every way that is longer is divided, with the laser off, and nothing changes where the limit allows every way."""

import copy
import time

import numpy as np
import pytest
from test_fiber_engine import engine, scanned  # noqa: F401
from test_opto_waveforms import _cal
from test_rig_options import config, fake_ni, settle, start  # noqa: F401

from pyris.drivers.board.ni import NiBoard
from pyris.drivers.board.simulated import SimulatedBoard
from pyris.engine.config import load_config
from pyris.engine.fiber import protocol as p
from pyris.engine.fiber.stimulation import pulse_table
from pyris.engine.function_generator import limits, problem
from pyris.engine.galvo_steps import Steps, divide
from pyris.engine.opto import OptoPlan, OptoTarget, StimEvent, expand
from pyris.engine.timing import AcqParams, Roi, SensorModel, solve
from pyris.engine.waveforms import Generator, OutputLines, calibration_generator, pulse_generator

RATE = 1e5


def cfg_with(volts):
    cfg = copy.deepcopy(load_config("does-not-exist.yaml"))
    cfg["galvo"]["max_step_v"] = volts
    return cfg


def steps_of(cfg):
    return Steps.of(cfg["galvo"], cfg["laser"], RATE)


def schedule():
    return solve(AcqParams(mode="minimal_crosstalk", exposure_s=9e-3, roi=Roi(424, 470, 1200, 1108)), SensorModel())


def plan(*events, points=("A",)):
    return OptoPlan(targets=[OptoTarget("A", "point", 1024, 1024), OptoTarget("B", "point", 1424, 1024)],
                    events=[StimEvent(t, list(points), pulse_ms=10, freq_hz=20, n_pulses=2, power_mw=2) for t in events])


def check(do, ao, laser_bit, volts, settle=30, start=None):
    """No step above the limit, the laser dark during each way and until settle ticks after its last step."""
    moved = np.flatnonzero(np.abs(np.diff(ao[:2], axis=1)).max(axis=0) > 0) + 1
    assert np.abs(np.diff(ao[:2], axis=1)).max() <= volts + 1e-9
    assert start is None or np.abs(ao[:2, 0] - start).max() <= volts + 1e-9
    assert len(moved) and np.diff(moved).min() >= settle
    laser = ((do >> laser_bit) & 1).astype(bool)
    for m in moved:
        assert not laser[m:m + settle].any()
    return moved, laser


def test_ways():
    s = steps_of(cfg_with(3.0))
    assert s.settle == 30 and s.count((8, 8), (8, 8)) == 1 and s.count((8, 8), (5, 6)) == 1 and s.count((0, 0), (0.1 * 3 * 10, 0)) == 1
    way = s.path((8, 8), (0, 1))
    assert len(way) == 3 and way[-1] == (0.0, 1.0) and np.allclose(np.diff([(8, 8), *way], axis=0), [[-8 / 3, -7 / 3]] * 3)
    assert steps_of(cfg_with(20.0)) is None and steps_of(cfg_with(19.0)).most == 2
    for bad in (0, -1, float("nan")):
        with pytest.raises(ValueError, match="more than 0 V"):
            steps_of(cfg_with(bad))
        assert "more than 0 V" in expand(plan(0.5), _cal(), RATE, cfg_with(bad)["galvo"], cfg_with(bad)["laser"])[1][0]


@pytest.mark.parametrize("points", [("A",), ("A", "B")])
def test_a_plan_keeps_its_pulses_and_moves_in_steps(points):
    free, held = cfg_with(20.0), cfg_with(1.5)
    a, none = expand(plan(0.5, 1.0, points=points), _cal(), RATE, free["galvo"], free["laser"], duration_s=2)
    b, errors = expand(plan(0.5, 1.0, points=points), _cal(), RATE, held["galvo"], held["laser"], duration_s=2)
    assert not none and not errors, errors
    assert a.laser_on[0] == b.laser_on[0] and (len(points) == 2 or np.array_equal(a.laser_on, b.laser_on) and a.log == b.log)
    assert len(b.galvo_t) > len(a.galvo_t)
    lines = OutputLines.from_config(held)
    gen = Generator(schedule(), lines, 100, b, park_v=held["galvo"]["park_v"])
    gen.limit_steps(steps_of(held))
    check(*gen.chunk(0, gen.total_ticks), lines.laser, 1.5, start=(8, 8))
    cut = np.concatenate([gen.chunk(i, 997)[1] for i in range(0, 60000, 997)], axis=1)[:, :60000]
    assert np.array_equal(cut, gen.chunk(0, 60000)[1])


def test_a_plan_without_the_dark_time_is_refused():
    c = cfg_with(0.5)
    _, errors = expand(plan(0.5, 0.5 + 0.0605), _cal(), RATE, c["galvo"], c["laser"], duration_s=2)
    assert len(errors) == 1 and "need 16 steps of at most 0.5 V" in errors[0]
    _, errors = expand(plan(0.002), _cal(), RATE, c["galvo"], c["laser"], duration_s=2)
    assert "starts too early" in errors[0]
    free = cfg_with(20.0)
    assert not expand(plan(0.5, 0.5 + 0.0605), _cal(), RATE, free["galvo"], free["laser"], duration_s=2)[1]


def test_a_shutter_is_closed_before_the_mirrors_move():
    c = cfg_with(2.0)
    c["laser"].update(switched_by="shutter", shutter_open_ms=2.0, shutter_close_ms=4.0)
    table, errors = expand(plan(0.5), _cal(), RATE, c["galvo"], c["laser"], duration_s=2)
    assert not errors and steps_of(c).dark == 400
    assert table.galvo_t[table.galvo_t > table.laser_off[-1]].min() >= table.laser_off[-1] + 400


def test_the_same_as_before_without_a_limit():
    c = cfg_with(20.0)
    table, _ = expand(plan(0.5), _cal(), RATE, c["galvo"], c["laser"], duration_s=2)
    assert divide(table, (8, 8), None, RATE) is table and len(table.galvo_t) == 3
    gen = Generator(schedule(), OutputLines.from_config(c), 100, table, park_v=(8, 8))
    before = gen.chunk(0, gen.total_ticks), gen.total_ticks
    gen.limit_steps(None)
    assert gen.total_ticks == before[1] and all(np.array_equal(x, y) for x, y in zip(gen.chunk(0, gen.total_ticks), before[0]))


def test_calibration_and_single_pulse():
    c = cfg_with(1.0)
    lines, steps = OutputLines.from_config(c), steps_of(c)
    volts = np.array([(-3.0, -3.0), (0.0, -3.0), (3.0, -3.0), (3.0, 0.0)])
    s = schedule()
    gen, n = calibration_generator(s, lines, volts, (8.0, 8.0), 30, steps=steps)
    gen.limit_steps(steps)
    do, ao = gen.chunk(0, gen.total_ticks)
    check(do, ao, lines.laser, 1.0, start=(8, 8))
    for k in range(4):
        assert np.allclose(ao[:, gen.preroll + (k + 1) * s.cycle_ticks + s.cameras[0]["trigger"]], volts[k])
    gen = pulse_generator(c, lines, 0.05, (1.0, -2.0), 3.0)
    gen.limit_steps(steps)
    do, ao = gen.chunk(0, gen.total_ticks)  # it begins at the place: the board goes there before the run
    _, laser = check(do, ao, lines.laser, 1.0, start=(1, -2))
    assert laser.sum() == 5000 and tuple(ao[:, -1]) == (8.0, 8.0)


def test_a_table_that_nobody_has_divided_is_not_played():
    free, held = cfg_with(20.0), cfg_with(1.0)
    table, _ = expand(plan(0.5), _cal(), RATE, free["galvo"], free["laser"], duration_s=2)
    gen = Generator(schedule(), OutputLines.from_config(held), 100, table, park_v=(8, 8))
    with pytest.raises(RuntimeError, match="longer than the largest step"):
        gen.limit_steps(steps_of(held))


def test_by_hand_while_a_run_plays():
    c = cfg_with(1.0)
    lines = OutputLines.from_config(c)
    gen = Generator(schedule(), lines, 100, park_v=(8.0, 8.0))
    gen.limit_steps(steps_of(c))
    gen.by_hand, out = (8.0, 8.0, False), []
    n = 1000
    for i in range(0, gen.total_ticks, n):
        if i == 20 * n:
            gen.by_hand = (0.0, 1.0, True)
        if i == 50 * n:
            gen.by_hand = (4.5, 1.0, True)
        if i == 50 * n + n:
            gen.by_hand = (4.0, 1.0, True)  # small: with the light on, as before
        out.append(gen.chunk(i, n))
    do, ao = np.concatenate([d for d, _ in out]), np.concatenate([a for _, a in out], axis=1)
    laser = ((do >> lines.laser) & 1).astype(bool)
    assert np.abs(np.diff(ao, axis=1)).max() <= 1.0 + 1e-9 and tuple(ao[:, -1]) == (8.0, 8.0) and not laser[-1]
    assert laser[21 * n] and tuple(ao[:, 21 * n]) == (0.0, 1.0) and tuple(ao[:, 53 * n]) == (4.0, 1.0) and laser[53 * n]
    between = (ao[0] > 0) & (ao[0] < 8) & ~np.isin(ao[0], (4.0, 4.5))
    assert between.any() and not laser[between].any()
    again = gen.chunk(0, 30 * n)  # as the simulated board asks: what has been played does not change
    assert np.array_equal(again[1], ao[:, :30 * n]) and np.array_equal(again[0], do[:30 * n])


class Watched(SimulatedBoard):
    """Notes everything that its outputs were given."""

    def __init__(self, cfg):
        self.seen = []
        super().__init__(cfg)

    def _hw_static(self, word, galvo):
        self.seen.append((bool(word & self._laser_bit), *galvo))

    def _hw_play(self, gen):
        done, n, total = 0, 500, gen.total_ticks
        self.playing.set()
        while not self._stop.is_set() and (total is None or done < total):
            do, ao = gen.chunk(done, n if total is None else min(n, total - done))
            self.seen += [(bool(d & self._laser_bit), *a) for d, a in zip(do.tolist(), ao[:2].T.tolist())]
            done += len(do)
            self.ticks_done = done
            time.sleep(0.001)

    def worst(self):
        """Longest step, and the longest one that was made with the laser on before or after it."""
        s = np.array(self.seen, dtype=float)
        way = np.abs(np.diff(s[:, 1:], axis=0)).max(axis=1)
        lit = (s[1:, 0] > 0) | (s[:-1, 0] > 0)
        return way.max(), way[lit].max(initial=0)


def test_the_board_from_opening_to_closing():
    c = cfg_with(2.0)
    b = Watched(c)
    b.open()
    b.set_static(galvo=(-5.0, 1.0), laser=True)
    b.set_static(galvo=(5.0, 1.0))
    assert b.seen[-1] == (True, 5.0, 1.0)
    b.set_static(galvo=(4.0, 1.0))
    b.set_static(laser=False)
    b.run(pulse_generator(c, b.lines, 0.01, (-6.0, 0.0), 1.0))  # from where it was aimed by hand
    b._thread.join(20)
    assert b.error is None and b.at == b.park
    b.set_static(waves={"galvo:x": {"shape": "sine", "amplitude_v": 5.0, "hz": 20.0}})
    time.sleep(0.05)
    b.set_static(waves={"galvo:x": {"shape": "square", "amplitude_v": 1.0, "hz": 20.0}})  # its jumps are as long as the largest step
    time.sleep(0.05)
    b.set_static(waves={"galvo:x": None})
    gen = Generator(schedule(), b.lines, None, park_v=b.park)  # live view, stopped at a place far from the park position
    gen.by_hand = (-7.0, -7.0, True)
    b.run(gen)
    b.playing.wait(5)
    time.sleep(0.05)
    b.stop()
    assert b.error is None and b.seen[-1] == (False, *b.park)
    b.close()
    longest, lit = b.worst()
    assert 1.0 < longest <= 2.0 + 1e-9 and lit <= 1.0 + 1e-9


def test_a_run_that_follows_a_camera_begins_at_the_park_position():
    b = Watched(cfg_with(2.0))
    b.open()
    b.set_static(galvo=(-5.0, 1.0))
    b._play = lambda gen, on_done: None
    b.run(type("Follows", (), {"follows": 0})())
    assert b.at == b.park and b.worst()[0] <= 2.0 + 1e-9


def test_a_board_without_a_limit_moves_as_before():
    b = Watched(cfg_with(20.0))
    b.open()
    b.set_static(galvo=(-5.0, 1.0), laser=True)
    b.close()
    assert b.steps is None and b.seen == [(False, 8.0, 8.0), (True, -5.0, 1.0), (False, 8.0, 8.0)]


def test_waves_of_the_function_generator():
    def refused(step_v, shape, amplitude_v, hz):
        return problem({"shape": shape, "amplitude_v": amplitude_v, "hz": hz}, limits(cfg_with(step_v), "galvo:x", {}))
    assert not refused(0.01, "sine", 1.0, 10.0) and "largest step" in refused(0.01, "sine", 5.0, 100.0)
    assert not refused(2.0, "square", 1.0, 10.0) and "largest step" in refused(2.0, "square", 1.1, 10.0)


def test_ni_board_measures_where_the_mirrors_are(fake_ni, monkeypatch):  # noqa: F811
    b = NiBoard(cfg_with(3.0))
    given = []
    monkeypatch.setattr(b, "_hw_static", lambda word, galvo: given.append(tuple(galvo)))
    monkeypatch.setattr(b, "_hw_galvos", lambda: (0.0, 0.0))
    b.open()  # after the computer was off: 0 V
    assert given[0] == (0.0, 0.0) and len(given) == 5 and given[-1] == b.park
    b = NiBoard(cfg_with(3.0))
    b.open()  # its inputs cannot be read: as before, the place is not known
    assert b.at == b.park


def test_calibration_and_aiming_of_the_engine(tmp_path, start):  # noqa: F811
    cfg = config(tmp_path)
    cfg["galvo"]["max_step_v"] = 0.5
    cfg["acquisition"]["roi"], cfg["simulation"]["prerendered"] = None, False
    e = start(cfg)
    e.set_target_mode(True)
    e.run_calibration(n=4)
    end = time.time() + 60
    while e.state != "idle" and time.time() < end:
        e.poll()
        time.sleep(0.02)
    assert e.calibration is not None, e.messages[-3:]
    e.aim_pixel(1024, 1024)
    settle(e)
    assert np.allclose(e.board_static["galvo"], e.calibration.pixel_to_volts(1024, 1024))


def test_fiber_scan_and_protocol(engine):  # noqa: F811
    engine.cfg["galvo"]["max_step_v"] = 0.05
    scanned(engine)
    assert len(engine.fiber_volts()) == 4
    prot = p.Protocol("x", conditions=p.fill_combinations([(1, "f0"), (3, "f2")], [2]), pre_ms=300)
    sched = engine.plan(engine.params())
    made = p.make_schedule(prot, frame_ms=sched.cycle_s * 1000)
    table = pulse_table(made, engine.fiber_volts(), {n: (0, 0) for n in engine.fiber_volts()}, sched, engine.cfg)
    places = np.vstack([engine.cfg["galvo"]["park_v"], table.galvo_v])
    assert np.abs(np.diff(places, axis=0)).max() <= 0.05 + 1e-9 and np.diff(table.galvo_t).min() >= 30
