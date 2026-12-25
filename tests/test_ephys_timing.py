"""Trains and protocols begin at their time, right after the start trigger or later, and what the bar Timing of the Stimulation page says about it."""

import math
import sys
import types

import numpy as np
import pytest
from test_electrical_recording import RULE
from test_electrodes import make as make_electrodes  # noqa: F401
from test_ephys import make, until  # noqa: F401
from test_ephys_window import make as make_window  # noqa: F401
from test_quick_loop import core  # noqa: F401

from pyris.drivers import simulated_clock
from pyris.drivers.electrodes import simulated as electrodes
from pyris.drivers.patch import simulated as patch
from pyris.engine import resources
from pyris.engine.ephys import timing
from pyris.engine.ephys.detectors import DEFAULTS
from pyris.engine.ephys.electrical import program, site_defaults, with_steps
from pyris.engine.ephys.protocol import command_hz, protocol_volts, pulses
from pyris.engine.ephys.settings import COMMAND, EPHYS
from pyris.engine.stim.precision import BoardLimits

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
    clock = Time()
    for module in (electrodes, patch, simulated_clock):
        monkeypatch.setattr(module, "time", clock)
    return clock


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


@pytest.mark.parametrize("delay_ms, most", [(0.0, 9), (7.5, 1)])  # samples: seen with the block in which the event came
def test_current_begins_right_after_an_event_or_at_its_delay(core, still, delay_ms, most):  # noqa: F811
    c = core(SIMULATED, event_detectors=[{**DEFAULTS["crossing"], "name": "Theta", "kind": "crossing", "on": True, "channel": "CH1", "timeout_ms": 120.0}],
             closed_loop={"on": True, "rules": [{**RULE, "detector": "Theta", "output": "DBS A1-20", "delay_ms": delay_ms}]})
    site = {**site_defaults("dbs"), "electrode": "A1-20", "current_ua": 50.0, "inter_hz": 200.0, "train_on_s": 0.02, "start": "event"}
    c.load(with_steps([program("dbs", site, c.device.rate, c.cfg["stimulator"])]))
    c.listen(armed=True)
    run(c, 1.5)
    events = [round(value) for kind, _, _, value, what in said(c, "event") if (kind, what) == ("rule", "started")]
    begun = [g.on for block in said(c, "given") for g in block][::4]
    late = np.array(begun) - np.array(events) - 30 * delay_ms
    assert len(late) >= 8 and late.min() >= 0 and late.max() <= most, late
    assert c._now()["answers"] == {"count": len(late), "late_ms": pytest.approx(np.median(late) / 30), "slowest_ms": pytest.approx(late.max() / 30)}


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


SHORT = {**SIMULATED, "simulation": {"first_s": RISE_S, "high_s": 0.8, "period_s": 10.0}}


def held_up(c, clock, at_s: float, ms: float) -> None:
    """Something else keeps the computer busy from shortly before this time until so long after it."""
    run(c, at_s - 0.01 - c.taken / c.rate)
    clock.t += at_s - c.device.now() / c.rate + ms / 1000
    run(c, 1.0)


def problems_of_the_recording(c) -> list[str]:
    until(lambda: said(c, "ended"))
    (_, about), = said(c, "ended")
    return about["problems"]


@pytest.mark.parametrize("ms, late_ms, words", [
    (8, 10.0, []), (91, 10.0, ["DBS A1-1: the current began late 1 of 2 times, by up to 91.0 ms (true times in _estim.csv)"]), (91, 100.0, [])])
def test_current_that_begins_late_is_told(core, still, ms, late_ms, words):  # noqa: F811
    c = core({**SHORT, "recorder": {**SHORT["recorder"], "late_ms": late_ms}})
    sites(c, 0.0)
    c.listen(armed=True)
    held_up(c, still, RISE_S + 0.5, ms)  # when the second of two trains is due
    begun = [g.on for block in said(c, "given") for g in block]
    assert len(begun) == 20 and begun[10] / 30 - 1000 * (RISE_S + 0.5) == pytest.approx(ms, abs=0.3)
    assert problems_of_the_recording(c) == words


@pytest.mark.parametrize("ms, words", [(8, []), (91, ["the protocol began late, by 91.0 ms"])])
def test_a_protocol_that_begins_late_is_told(core, still, ms, words):  # noqa: F811
    c = core({**SHORT, "protocol": {"sweeps": 1, "first": 400.0, "before_ms": 1.0, "on_ms": 2.0, "after_ms": 1.0}}, EPHYS)
    c.listen()
    hz = command_hz(c.cfg, c.rate)
    c.protocol(protocol_volts(c.cfg, hz), "steps", 0.25, [], hz)
    held_up(c, still, RISE_S + 0.25, ms)
    assert problems_of_the_recording(c) == words
    assert [text for text, _ in said(c, "log") if "late" in text] == [f"T{w[1:]}." for w in words]  # and at once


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
def need(p, words):
    found, = [n for n in getattr(p, "needs", p) if words in n.words]
    return found


def test_steps_of_the_command_can_be_chosen(make):  # noqa: F811
    e = make()
    s = e.stim
    p = s.precision("patch")
    assert p.step_us == 50 and p.choices == (10.0, 50.0) and not p.tip and "do not need a faster recording" in p.limit
    assert not [n for n in p.needs if "values per second" in n.words]  # nothing to ask for: the inputs give the clock
    p = s.precision("patch", 10.0)
    assert need(p, "100,000 values per second").met is True and f"each of {len(e.cfg['channels'])} inputs" in p.tip[0]
    assert "35 kHz" in need(p, "To see each step").words and need(p, "To see each step").met is None
    with pytest.raises(ValueError, match="20 µs cannot be chosen"):
        s.set_step("patch", 20.0)
    limits, e.limits = e.limits, (BoardLimits("NI USB-6001", analog_hz=5000.0, inside=False), None)
    with pytest.raises(RuntimeError, match="NI USB-6001 gives up to 5,000"):
        s.set_step("patch", 10.0)
    assert need(s.precision("patch", 10.0), "in a slot").met is None  # a cable only makes the delay longer
    assert e.cfg["command"]["step_us"] is None
    e.limits = limits
    s.set_step("patch", 10.0)
    assert e.cfg["command"]["step_us"] == 10 == s.precision("patch").step_us
    e.listen()
    e.limits = (BoardLimits("NI USB-6001", analog_hz=5000.0), None)  # another board than when it was chosen
    with pytest.raises(RuntimeError, match="gives up to 5,000"):
        e.start_protocol()
    e.limits = limits
    e.cfg["protocol"].update(start="recording")
    e.start_protocol()
    until(lambda: e.now.get("armed"))
    with pytest.raises(RuntimeError, match="Stop the protocol first"):
        s.set_step("patch", 50.0)
    e.stop_protocol()
    until(lambda: not e.now.get("armed"))
    s.set_step("patch", 50.0)
    assert e.cfg["command"]["step_us"] is None  # one sample, whatever the rate is


def test_the_delays_are_said_as_they_were_measured(make):  # noqa: F811
    e = make()
    p = e.stim.precision("patch")
    assert p.after_event is None and "measured with each start" in p.after_start
    e._now = e.now = {"starts": {"count": 3, "late_ms": 0.434, "slowest_ms": 0.5}, "loop": {"delay_ms": 0.42, "reached_ms": 0.91}}
    p = e.stim.precision("patch")
    assert "0.43 ms (measured, median of the last 3; the slowest: 0.50 ms)" in p.after_start and p.after_event.startswith("0.42 ms") and "0.91 ms" in p.after_event
    e.now["starts"] = {"count": 1, "late_ms": 0.0, "slowest_ms": 0.0}
    assert "less than 0.05 ms (measured" in e.stim.precision("patch").after_start  # one sample
    e.cfg["closed_loop"]["latency_ms"] = 5.0
    assert "it is 5 ms" in need(e.stim.precision("patch"), "acceptable delay").found


def test_a_detector_that_waits_is_named(make):  # noqa: F811
    e = make()
    first = e.cfg["closed_loop"]["rules"][0]
    e.cfg["event_detectors"] = [{**DEFAULTS["crossing"], "name": "Quick", "kind": "crossing"}, {**DEFAULTS["crossing"], "name": "Slow", "kind": "crossing", "stay_ms": 20.0},
                                {**DEFAULTS["band"], "name": "Theta", "kind": "band", "stay_ms": 0.0}, {**DEFAULTS["crossing"], "name": "Not used", "kind": "crossing"}]
    e.cfg["closed_loop"]["rules"] = [{**first, "on": n != "Not used", "detector": n, "output": COMMAND if n == "Quick" else "Opto"}
                                     for n in ("Quick", "Slow", "Theta", "Not used")]
    needs = timing.of_loop(e)
    assert need(needs, ": Quick").met is True and need(needs, ": Slow").met is None and "20 ms of signal" in need(needs, ": Slow").found
    assert "filter follows" in need(needs, ": Theta").found and not [n for n in needs if "Not used" in n.words]
    assert [n.words for n in e.stim.precision("patch").needs if "detector" in n.words] == ["A detector that answers at once: Quick"]


def test_what_the_electrodes_can_do_is_said(make_electrodes):  # noqa: F811
    e = make_electrodes()
    p = e.stim.precision("dbs")
    assert p.step_us == pytest.approx(33.333, abs=0.001) and p.choices == () and p.after_event == "" and "highest rate" in p.limit and "10 µs" in p.limit
    assert need(p, "Thunderbolt").met is None and need(p, "start trigger at an input").met is True and not p.refused()
    e.cfg["trigger"]["channel"], e.cfg["lines"]["start_in"] = "", "Dev2/port0/line3"
    assert need(e.stim.precision("dbs"), "start trigger at an input").met is None and "every 5 ms" in need(e.stim.precision("dbs"), "start trigger").found
    e.rate = 20000.0
    assert "33.3 µs, with 30,000 samples" in e.stim.precision("transcranial").limit
    with pytest.raises(ValueError, match="cannot be chosen"):
        e.stim.set_step("dbs", 10.0)
    assert p.after_start.startswith("the time that is set, and the time that the program needs")
    # a site that starts at events, by a detector that needs its time
    band = {**DEFAULTS["band"], "name": "Theta", "kind": "band", "channel": "CH1", "on": True}
    e.stim.change("dbs", sites=[{"electrode": "A1-7", "current_ua": 50.0, "start": "event"}])
    e.cfg.update(event_detectors=[band], started_by="trigger")
    e.cfg["closed_loop"]["rules"] = [{"name": "R", "on": True, "detector": "Theta", "spike_unit": 0, "output": "DBS A1-7"}]
    p = e.stim.precision("dbs")
    assert p.after_start == "" and p.after_event.startswith("the delay of its rule, and the time that the program needs") and "filter follows" in need(p, ": Theta").found
    assert not [n for n in p.needs if "start trigger at an input" in n.words]  # it does not matter for them
    e.now = {"answers": {"count": 3, "late_ms": 0.45, "slowest_ms": 0.9}}
    assert e.stim.precision("dbs").after_event == "the delay of its rule, and 0.45 ms (measured, median of the last 3; the slowest: 0.90 ms)"
    assert e.stim.precision("transcranial").after_event == ""
    e.now = {"loop": {"board_ms": 12.5}}
    assert "12.5 ms at once" in need(timing.of_loop(e), "before Listen").found
    e.stim.electrical = False
    assert "Open Ephys measured 10 to 20 ms" in need(timing.of_loop(e), "USB 3").found


def test_the_power_plan(monkeypatch):
    if sys.platform == "win32":
        assert resources.full_speed() in (True, False)
    else:
        assert resources.full_speed() is None
    e = types.SimpleNamespace(cfg={"closed_loop": {"latency_ms": 1.0}})
    for plan, words in ((True, "it is on"), (False, "settings of Windows"), (None, "")):
        monkeypatch.setattr(timing, "full_speed", lambda p=plan: p)
        n = need(timing._starts(e), "High performance")
        assert n.met is (plan or None) and words in n.found


def test_the_bar_in_the_window(make_window, monkeypatch):  # noqa: F811
    from PySide6 import QtWidgets

    from pyris.gui.stim_timing import Needs
    w = make_window(started_by="here")
    asked, answers = [], []
    monkeypatch.setattr(Needs, "exec", lambda self: (asked.append((self.windowTitle(), [x.text() for x in self.rows.findChildren(QtWidgets.QLabel) if x.text()])),
                                                     answers.pop(0))[1])
    page = w.stim
    w.nav.setCurrentRow(w.PAGES.index("Stim"))
    w.until(lambda: page.made and page.timing.isVisible())
    bar = page.timing
    assert [bar.step.itemText(i) for i in range(bar.step.count())] == ["10 µs", "50 µs"] and bar.step.currentText() == "50 µs"
    assert "Delay after an event: not measured yet" in bar.delay.text()
    for answer, us in ((0, 50.0), (1, 10.0)):
        answers.append(answer)
        bar.step.setCurrentIndex(0)
        bar.step.activated.emit(0)
        assert bar.step.currentData() == us and w.cfg["command"]["step_us"] == (10.0 if answer else None)
    assert asked[0][0] == "Patch clamp: steps of 10 µs" and any("100,000 values per second" in x for x in asked[0][1])
    w.engine.cfg["protocol"].update(start="recording", sweeps=1)
    w.engine.start_protocol()
    w.until(w.rec_btn.isEnabled)
    w.rec_btn.click()
    w.until(lambda: "(measured" in bar.delay.text())  # by itself
    w.rec_btn.click()
    w.until(lambda: not w.engine.now.get("protocol"))
    # the closed loop says what it needs before it gets quicker
    asked.clear()
    answers += [0, 1]
    w.rules.asked.setValue(0.5)
    assert w.cfg["closed_loop"]["latency_ms"] == 1.0 == w.rules.asked.value()
    w.rules.asked.setValue(0.5)
    assert w.cfg["closed_loop"]["latency_ms"] == 0.5 == w.rules.asked.value() and len(asked) == 2 and "within 0.5 ms" in asked[0][0]
    w.rules.asked.setValue(2.0)
    w.rules.asked.setValue(1.5)
    assert len(asked) == 2 and w.cfg["closed_loop"]["latency_ms"] == 1.5
