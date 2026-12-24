"""Trains and protocols begin at their time, right after the start trigger or later, and what the bar Timing of the Stimulation page says about it."""

import copy
import math

import numpy as np
import pytest
from test_quick_loop import core  # noqa: F401

from pyris.drivers.electrodes import simulated as electrodes
from pyris.drivers.patch import simulated as patch
from pyris.engine.ephys.electrical import program, site_defaults, with_steps
from pyris.engine.ephys.protocol import command_hz, protocol_volts, pulses
from pyris.engine.ephys.settings import ELECTRODES, EPHYS

RISE_S = 0.1


class Time:
    """A clock that only goes on while the program looks at it or sleeps: then nothing that it does takes any time."""

    def __init__(self):
        self.t = 0.0

    def perf_counter(self):
        self.t += 2e-6
        return self.t

    def sleep(self, s):
        self.t += s


@pytest.fixture
def still(monkeypatch):
    for module in (electrodes, patch):
        monkeypatch.setattr(module, "time", Time())


def run(c, seconds) -> dict:
    """{block: samples that were read with it}"""
    sizes, end = {}, c.taken + seconds * c.rate
    while c.taken < end:
        before = c.taken
        c.step()
        sizes[c.taken - before] = sizes.get(c.taken - before, 0) + c.taken - before
    return sizes


def said(c, kind) -> list:
    return [x for k, x in c.said if k == kind]


def sites(c, *starts):
    out = [{**site_defaults("dbs"), "electrode": f"A1-{k + 1}", "current_ua": 50.0, "inter_hz": 100.0, "train_on_s": 0.1, "train_off_s": 0.4, "trains": 2,
            "start_delay_s": s} for k, s in enumerate(starts)]
    c.load(with_steps([program("dbs", s, c.device.rate, c.cfg["stimulator"]) for s in out]))


SIMULATED = {"simulation": {"first_s": RISE_S, "high_s": 5.0, "period_s": 10.0}, "recorder": {"pre_s": 0.05, "post_s": 0.05}}


def test_trains_begin_right_after_the_start_trigger_and_on_time_later(core, still):  # noqa: F811
    c = core(SIMULATED)
    sites(c, 0.0, 0.25)
    c.listen(armed=True)
    assert set(run(c, RISE_S)) == {8}  # while the trigger is waited for
    run(c, 1.5)
    begun = [g for block in said(c, "given") for g in block]
    first = {(g.line, k): g.on - RISE_S * 30000 for g in reversed(begun) for k in [int(g.on > (0.4 if g.line[:4] == "A1-1" else 0.65) * 30000)]}
    late = [first["A1-1 against ground", 0], first["A1-1 against ground", 1] - 15000, first["A1-2 against ground", 0] - 7500,
            first["A1-2 against ground", 1] - 22500]
    assert 0 <= late[0] <= 9 and all(0 <= x <= 1 for x in late[1:]), late  # samples: seen with the block in which the trigger came
    assert c._now()["starts"] == {"count": 4, "late_ms": pytest.approx(0, abs=0.04), "slowest_ms": pytest.approx(late[0] / 30)}
    assert c._runner.done and not said(c, "unarmed")
    assert set(run(c, 1.0)) == {150}  # nothing is waited for


def test_blocks_are_short_only_before_something_begins(core, still):  # noqa: F811
    c = core(SIMULATED)
    c.listen()
    assert set(run(c, 1.0)) == {150}  # not armed
    c = core(SIMULATED)
    sites(c, 1.0)
    c.listen(armed=True)
    run(c, RISE_S + 0.01)
    assert set(run(c, 0.85)) == {150}
    assert set(run(c, 0.1)) <= {150, 8}
    assert set(run(c, 0.03)) == {8}
    assert c._due == math.inf or c._due > c.taken


@pytest.mark.parametrize("wait_s", [0.0, 0.25])
def test_a_protocol_begins_on_time(core, still, wait_s):  # noqa: F811
    c = core({**SIMULATED, "protocol": {"sweeps": 1, "first": 400.0, "before_ms": 1.0, "on_ms": 2.0, "after_ms": 1.0}, "command": {"step_us": 10.0}}, EPHYS)
    made = []
    c.listen()
    prepare, play = c.device.prepare, c.device.play
    c.device.prepare = lambda volts, hz: (made.append(("prepare", id(volts), hz)), prepare(volts, hz))
    c.device.play = lambda volts, hz, again=False: (made.append(("play", id(volts), hz)), play(volts, hz, again))[1]
    hz = command_hz(c.cfg, c.rate)
    volts = protocol_volts(c.cfg, hz)
    c.catch_up()
    c.protocol(volts, "steps", wait_s, [(a / 5, b / 5, v) for a, b, v in pulses(c.cfg["protocol"], hz)], hz)
    recorded, feed = [], c._cut.feed
    c._cut.feed = lambda block, level=None: (recorded.append(block.copy()), feed(block, level))[1]
    first = c.pos
    run(c, RISE_S + wait_s + 0.1)
    assert made == [("prepare", id(volts), 100000.0), ("play", id(volts), 100000.0)]  # it had only to be started
    on = first + int(np.argmax(np.concatenate(recorded)[:, 2] * c.per_bit[2] > 0.5))
    late = on - (RISE_S + wait_s + 0.001) * 20000
    assert 0 <= late <= (6 if wait_s == 0 else 1) and c._now()["starts"]["late_ms"] == pytest.approx(late / 20, abs=0.051)
    (given,), = said(c, "given")
    assert given.off - given.on == 40 and abs(given.on - on) <= 1


def test_the_start_trigger_for_the_others_rises_when_record_is_pressed(core, still):  # noqa: F811
    c = core({**SIMULATED, "started_by": "here", "lines": {"start_line": "Dev2/port0/line1", "device": "Dev2"}})
    c.listen()
    run(c, 0.2)
    c.catch_up()
    pressed = c.device.now()
    c.record(True)
    assert c.out.start_high
    run(c, 0.1)
    (_, about), = said(c, "started")
    assert 0 <= about["rise"] - pressed <= 1
    c.catch_up()
    c.record(False)
    pressed = c.device.now()
    assert not c.out.start_high
    run(c, 0.1)
    c.writer.close()
    (_, about), = said(c, "ended")
    assert abs(about["fall"] - pressed) <= 1 and about["problems"] == []


def test_a_start_trigger_that_cannot_be_given(core, still):  # noqa: F811
    c = core({**SIMULATED, "started_by": "here", "lines": {"start_line": "Dev2/port0/line1", "device": "Dev2"}})
    c.listen()
    run(c, 0.1)
    works = c.out.start_line

    def fails(high):
        raise RuntimeError("the board is gone")
    c.out.start_line = fails
    with pytest.raises(RuntimeError, match="start trigger cannot be given: the board is gone"):
        c.record(True)
    run(c, 0.1)
    assert not said(c, "started")
    c.out.start_line = works
    c.record(True)
    run(c, 0.1)
    c.out.start_line = fails
    c.record(False)  # it ends all the same
    run(c, 0.1)
    c.writer.close()
    (_, about), = said(c, "ended")
    assert about["problems"] == ["the start trigger stays high: the board is gone"]
    c.out.start_line = works


def test_a_board_that_does_not_count_on_holds_nothing_up(core, still):  # noqa: F811
    c = core(SIMULATED)
    sites(c, 0.0)
    c.listen(armed=True)
    run(c, 0.05)
    c.device.now = lambda: c.device.pos
    c._due = c.taken + 5
    c._start_on_time()  # comes back, and tries again with the next block
    assert c._runner is None
    run(c, 0.2)
    assert c._runner.late == [] and c._now()["starts"]["count"] == 1


# ------------------------------------------------------------------ the bar Timing
def test_defaults():
    assert copy.deepcopy(EPHYS)["command"]["step_us"] is None and "command" not in ELECTRODES
