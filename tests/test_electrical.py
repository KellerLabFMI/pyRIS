"""Current through electrodes: what a site becomes in whole samples, the imitated stimulator against Intan's logic, and the way through a recording."""

import numpy as np
import pytest

from pyris.drivers import stim_sequencer as s
from pyris.engine.ephys.electrical import Failed, Runner, program, volts, with_steps
from pyris.engine.ephys.settings import ELECTRODES

RATE = 30000.0


def make(key="dbs", stimulator=None, **values):
    return program(key, {"electrode": "1-7", "current_ua": 100.0, "phase_us": 100.0, "start_delay_s": 0.0, **values}, RATE, {**ELECTRODES["stimulator"], **(stimulator or {})})


def intan(r, triggers):
    """stim_sequencer.v of Intan's stimulation controller, step by step for one electrode: (stim_on, stim_pol) of each sample.
    triggers: whether the trigger is high at each sample."""
    waiting, edge, counter, pulses = True, True, 0, 0
    on = pol = False
    shape, negative = r[1] >> 8 & 3, bool(r[1] >> 10 & 1)
    enable, on_edge, polarity = bool(r[0] >> 7 & 1), bool(r[0] >> 5 & 1), bool(r[0] >> 6 & 1)
    out = []
    for high in triggers:
        trigger = bool(high) ^ polarity
        if edge and waiting and on_edge and not trigger:  # state 102
            edge = False
        if waiting:
            counter, pulses = 0, r[1] & 0xFF
            if enable and trigger and (not on_edge or not edge):
                waiting = False
            else:
                on = pol = False
        if not waiting:
            if r[4] == counter:  # 110
                on, pol = True, not negative
            if r[5] == counter:  # 114
                on, pol = (False, pol) if shape == 1 else (True, negative)
            if r[6] == counter:  # 118
                if shape == 1:
                    on, pol = True, negative
                elif shape == 2:
                    on, pol = True, not negative
            if r[7] == counter:  # 122
                on, pol = False, not negative
        if r[8] == counter and pulses:  # 126, also while it waits
            counter, pulses = r[4], pulses - 1
        elif r[13] == counter and not pulses:
            counter, waiting, edge = 0, True, on_edge
        else:
            counter = counter + 1 & 0xFFFF
        out.append((1 if pol else -1) if on else 0)
    return np.array(out)


@pytest.mark.parametrize("values", [
    {"inter_hz": 130.0, "train_on_s": 1.0}, {"inter_hz": 130.0, "train_on_s": 1.0, "gap_us": 200.0, "first": "positive"},
    {"inter_hz": 5.0, "pulses_per_burst": 4, "intra_hz": 100.0, "train_on_s": 1.0}, {"inter_hz": 1000.0, "train_on_s": 1.0, "phase_us": 1e6 / RATE, "stimulator": {"recovery_ms": 0.5}}])
@pytest.mark.parametrize("reverse", [False, True])
def test_the_imitated_stimulator_does_what_the_logic_of_intan_does(values, reverse):
    p = make(**values)
    r = s.registers(p, 3, reverse)
    on_until = (p.runs - 1) * p.length + p.length // 2
    n = min(p.runs * p.length + 500, 70000)
    high = np.zeros(n + 50, bool)
    high[50:50 + on_until] = True
    reference = intan(r, high)
    q, got, at = s.Sequencer(r), [], 0
    while at < len(high):  # in blocks, within which the trigger does not change
        step = min([150, len(high) - at, *(x - at for x in (50, 50 + on_until) if x > at)])
        got.append(q.run(step, high[at] << 27))
        at += step
    got = np.concatenate(got)
    assert np.array_equal(got, reference)
    assert reference.sum() == 0 or n == 70000  # no charge is left
    first = 1 if (values.get("first") == "positive") != reverse else -1
    assert reference[50] == first and not reference[:50].any()
    on = np.flatnonzero((reference != 0) & (np.concatenate([[0], reference[:-1]]) == 0))
    if n < 70000:
        assert on.tolist() == [50 + p.edge(i) for i in range(p.edges)]


@pytest.mark.parametrize("values, expected", [  # pulses of a run, samples between them, runs of a train
    ({"inter_hz": 130.0, "train_on_s": 1.0}, (130, 231, 1)),  # 231 samples: 129.87 Hz
    ({"inter_hz": 130.0, "train_on_s": 1800.0}, (256, 231, 913)),
    ({"inter_hz": 5.0, "pulses_per_burst": 4, "intra_hz": 100.0, "train_on_s": 2.0}, (4, 300, 1)),  # the program starts each burst
    ({"inter_hz": 8.0, "pulses_per_burst": 4, "intra_hz": 100.0, "train_on_s": 2.0}, (4, 300, 16)),  # no time for that between them
    ({"inter_hz": 0.2, "train_on_s": 20.0}, (1, 0, 1)),  # the program starts each pulse
    ({"inter_hz": 1.0, "pulses_per_burst": 3, "intra_hz": 50.0, "train_on_s": 5.0}, (3, 600, 1))])
def test_what_is_set_becomes_runs_of_the_stimulator(values, expected):
    p = make(**values)
    assert (p.pulses, p.period, p.runs) == expected
    asked = values["train_on_s"] * values["inter_hz"] * values.get("pulses_per_burst", 1)
    assert 0.998 * asked <= p.count <= asked
    onsets = p.onsets()
    assert len(onsets) == p.count and onsets[-1] + p.width <= values["train_on_s"] * RATE
    rate = values["inter_hz"]
    first = onsets[::values.get("pulses_per_burst", 1)]
    assert np.allclose(np.diff(first) * rate / RATE, 1, atol=0.002)


@pytest.mark.parametrize("values, words", [
    ({"phase_us": 60.0}, "only 33.3 or 66.7"), ({"electrode": ""}, "Choose the electrode"), ({"electrode": "ADC1"}, "not an electrode"),
    ({"back": "1-7"}, "same electrode"), ({"current_ua": 0}, "Enter the current"), ({"first": "up"}, "first phase"),
    ({"train_off_s": 0.05, "trains": 3}, "at least 10"), ({"pulses_per_burst": 300, "intra_hz": 200.0, "inter_hz": 0.1, "train_on_s": 10.0}, "at most 256"),
    ({"stimulator": {"limit_ua": 50}}, "The current is 100 µA, the limit is 50 µA"),
    ({"stimulator": {"limit_nc": 5}}, "The charge of a phase is 10 nC, the limit is 5 nC"),
    ({"inter_hz": 2000.0, "train_on_s": 10.0}, "no time for the charge that is left")])
def test_what_cannot_be_given_is_refused_with_the_reason(values, words):
    with pytest.raises(ValueError, match=words):
        make(**{"train_on_s": 1.0, **values})


def test_sites_that_are_used_together():
    big, small = make(current_ua=333.0), make(electrode="1-9", back="1-10", current_ua=40.0)
    a, b = with_steps([big, small])
    assert (a.step_ua, a.current_ua, b.current_ua) == (2, 332, 40)  # never more than set
    with pytest.raises(ValueError, match="only steps of 2 µA, because another electrode of the same headstage gives much more"):
        with_steps([big, make(electrode="1-9", current_ua=1.0)])
    assert with_steps([big, make(electrode="2-9", current_ua=1.0)])[1].step_ua == 0.01  # another headstage
    with pytest.raises(ValueError, match="1-7 is used twice"):
        with_steps([big, make(electrode="1-9", back="1-7")])
    with pytest.raises(ValueError, match="same chip"):
        with_steps([make(back="1-20")])
    with pytest.raises(ValueError, match="at most 2550 µA"):
        with_steps([make(current_ua=2600.0)])
    with pytest.raises(ValueError, match="At most 8"):
        with_steps([make(electrode=f"1-{k}") for k in range(1, 10)])


def test_the_voltage_that_an_electrode_needs():
    assert volts(make(), (5e4, 0.0), 1000.0) == pytest.approx(5.0)  # only a resistance: 100 µA through 50 kΩ
    nf = 1e9 / (2 * np.pi * 1000 * 5e4)
    assert volts(make(), (5e4, -90.0), 1000.0) == pytest.approx(10 / nf)  # only a capacitance: 10 nC in it
    assert volts(make(), (5e4, -45.0), 1000.0) == pytest.approx((5 + 10 / nf) / 2 ** 0.5)


class Board:
    """The imitated stimulator, in blocks of 5 ms, of which the program sees one while the next is made."""

    def __init__(self, programs, rise=1000):
        self.programs = programs
        self.sites = [s.Sequencer(s.registers(p, k)) for k, p in enumerate(programs)]
        self.triggers, self.at, self.switched, self.rows = 0, 0, [], []
        self.spoil = lambda first, on, weak: False  # changes what is seen; True: samples were lost
        self.runner = Runner(programs, rise, self.switch)

    def switch(self, k, on):
        self.triggers = self.triggers | 1 << k if on else self.triggers & ~(1 << k)
        self.switched.append((k, on))
        return self.at

    def stand_still(self, seconds):
        """The computer does, and the stimulator goes on. Afterwards the program sees all at once."""
        n = round(seconds * RATE)
        on = np.stack([q.run(n, self.triggers << 24) != 0 for q in self.sites], axis=1)
        self.at += n
        self.rows += self.runner.feed(on, np.zeros_like(on), self.at - n)
        if self.runner.due <= self.at:
            self.runner.begin(self.at)

    def play(self, seconds=20.0, n=150):
        while not self.runner.done and self.at < seconds * RATE:
            on = np.stack([q.run(n, self.triggers << 24) != 0 for q in self.sites], axis=1)
            weak = np.zeros_like(on)
            lost = self.spoil(self.at, on, weak)
            self.at += n
            self.rows += self.runner.feed(on, weak, self.at - n, lost)
            if self.runner.due <= self.at:
                self.runner.begin(self.at)
        return self.runner


def test_the_runner_plays_every_site_at_its_own_times():
    values = [{"inter_hz": 130.0, "train_on_s": 1.0, "train_off_s": 0.5, "trains": 3, "start_delay_s": 0.2},
              {"electrode": "1-2", "back": "1-3", "gap_us": 100.0, "inter_hz": 5.0, "pulses_per_burst": 4, "intra_hz": 100.0, "train_on_s": 2.0},
              {"electrode": "1-5", "inter_hz": 0.4, "train_on_s": 5.0}, {"electrode": "1-6", "inter_hz": 130.0, "train_on_s": 4.0}]
    b = Board([make(**v) for v in values])
    r = b.play()
    assert r.done and not r.problems() and not b.triggers
    assert r.state() == [(p.count, p.count, False) for p in b.programs]
    for k, p in enumerate(b.programs):
        rows = np.array([row[1:] for row in b.rows if row[0] == k])
        assert (rows[:, 1] - rows[:, 0] == p.width).all()
        late = rows[:, 0] - 1000 - p.onsets()
        assert 0 <= late.min() and late.max() <= 300  # two blocks
        assert len(set(late)) <= len(p.starts)  # exact to the sample within what the program starts
    assert b.play().feed(np.zeros((9, 4), bool), np.zeros((9, 4), bool), b.at) == [] and r.due == np.inf
    assert len(r.late) == sum(len(p.starts) for p in b.programs) and all(0 <= late <= 300 and not after_event for after_event, late in r.late)


def test_the_runner_notices_what_was_not_planned():
    def failing(spoil, words, **values):
        b = Board([make(**{"inter_hz": 50.0, "train_on_s": 1.0, **values})])
        b.spoil = spoil
        with pytest.raises(Failed, match=words):
            b.play()

    def on_at(first, last=None):
        def spoil(at, on, _):
            if at <= first < at + len(on):
                on[first - at:(last or first + 3) - at] = True
        return spoil

    def off(at, on, _):
        if at > 9000:
            on[:] = False

    def never(_, on, __):
        on[:] = False
    failing(on_at(300), "current without a trigger")
    failing(on_at(4000), "another time than planned")
    failing(off, "a pulse is missing")
    failing(never, "did not start")
    for train_on_s, words in ((1.0, "did not start"), (6.0, "more pulses than planned|without a trigger")):  # one run, with the edge of the trigger; two
        b = Board([make(inter_hz=50.0, train_on_s=train_on_s, train_off_s=3.0, trains=2)])
        b.runner.switch = lambda k, on: Board.switch(b, k, True)  # the trigger does not go off
        with pytest.raises(Failed, match=words):
            b.play()
        assert len(b.rows) == b.programs[0].count // 2


BURSTS = {"inter_hz": 5.0, "pulses_per_burst": 4, "intra_hz": 100.0, "train_on_s": 2.0}


@pytest.mark.parametrize("values", [BURSTS, {**BURSTS, "start": "event"}, {**BURSTS, "train_off_s": 0.2, "trains": 2}, {"inter_hz": 130.0, "train_on_s": 1.5}])
@pytest.mark.parametrize("at, stands_s", [(0.3, 1.1), (1.0, 0.35), (1.0, 30.0), (1.86, 0.8), (1.9, 0.6), (1.95, 30.0)])
def test_no_burst_too_many_if_the_computer_stands_still(values, at, stands_s):
    b = Board([make(**values)], rise=0)
    p, = b.programs
    assert p.runs == 1
    if p.at_events:
        b.runner.answer(p.name, 0)
    b.play(at)
    before = len(b.rows)
    b.stand_still(stands_s)
    assert len(b.rows) - before <= p.pulses  # only what had begun went on to its end
    b.play(b.at / RATE + 10)
    assert len(b.rows) == p.count and not b.runner.over and not b.triggers  # none is left out either
    first = np.array([row[1] for row in b.rows])[::p.pulses]
    assert (np.diff(first) >= np.diff(p.starts) - 150 - 150).all()  # and none comes in a hurry: 5 ms, and a block of this test


def test_a_burst_too_many_is_noticed_where_the_stimulator_goes_on_by_itself():
    """Bursts so quick that the program cannot start each one."""
    b = Board([make(**{**BURSTS, "inter_hz": 8.0})], rise=0)
    b.play(1.87)
    with pytest.raises(Failed, match="more pulses than planned"):
        b.stand_still(0.5)


def test_the_computer_stands_still_while_it_starts_something():
    b = Board([make(**BURSTS)], rise=0)

    def slowly(k, on):
        b.runner.switch = b.switch
        b.at += 30000  # the board counts on before the trigger is given
        return b.switch(k, on)
    b.runner.switch = slowly
    assert b.play().state() == [(40, 40, False)]


def test_with_the_edge_of_the_trigger_one_run_follows_and_no_second_one():
    p = make(start="event", inter_hz=200.0, train_on_s=0.02)
    assert p.runs == 1 and p.length == 3 * 150 + p.width + p.recovery + 2  # no longer than needed: the next event may come soon
    r, high = s.registers(p, 2), np.zeros(6 * p.length, bool)
    high[10:12] = high[2 * p.length:4 * p.length + 50] = high[4 * p.length + 51:] = True  # short; longer than two runs; off for one sample
    reference, q = intan(r, high), s.Sequencer(r)
    turns = np.concatenate([[0], np.flatnonzero(np.diff(high)) + 1, [len(high)]])
    got = np.concatenate([q.run(b - a, int(high[a]) << 26) for a, b in zip(turns, turns[1:])])
    assert np.array_equal(got, reference) and reference.sum() == 0
    on = np.flatnonzero((reference != 0) & (np.concatenate([[0], reference[:-1]]) == 0))
    assert on.tolist() == [at + p.edge(i) for at in (10, 2 * p.length, 4 * p.length + 51) for i in range(4)]


def test_lost_samples_and_a_voltage_that_does_not_suffice():
    b = Board([make(inter_hz=50.0, train_on_s=1.0)])

    def spoil(at, on, weak):
        if at == 6450:  # the board fills them with what was before
            on[:] = False
            return True
        if at in (12000, 12150):  # the headstage says so until it is asked again
            weak[:] = True
    b.spoil = spoil
    r = b.play()
    assert r.done and r.state()[0][0] == b.programs[0].count == len(b.rows)
    weak, lost = r.problems()
    assert "in 1 of 50 pulses the current was lower than set" in weak and "1 of 50 pulses are listed with their planned times" in lost


def test_sites_that_follow_events():
    b = Board([make(start="event", train_on_s=0.005, start_delay_s=9.0), make(electrode="1-2", start="event", inter_hz=100.0, train_on_s=0.1, train_off_s=0.2, trains=2),
               make(electrode="1-3", start="event", train_on_s=4.0), make(electrode="1-4", train_on_s=1.0, start_delay_s=0.2)])
    r = b.runner
    assert [(p.count, p.runs, p.at_events) for p in b.programs] == [(1, 1, True), (20, 1, True), (520, 4, True), (130, 1, False)]

    def event(electrode, at):
        r.answer(f"DBS {electrode}", at)
        r.begin(b.at)
    b.play(0.1)
    assert r.due == 1000 + 6000 and r.state()[0] == (0, 0, False)  # only the one that starts with the recording
    first = b.at
    event("1-7", first - 5)
    event("1-2", first + 700)
    with pytest.raises(RuntimeError, match="DBS 1-7 has not ended yet from the event before"):
        event("1-7", first)
    with pytest.raises(RuntimeError, match="DBS 1-4 is not armed"):  # not for events
        event("1-4", first)
    assert b.triggers == 0b0001 and r.due == first + 700
    b.play(0.1 + 2 * 0.005 + 0.001)
    event("1-7", b.at)  # a few ms later the next event can be answered
    b.play(1.0)
    event("1-3", b.at)
    b.play(1.0 + 4.5)
    event("1-2", b.at)
    b.play(1.0 + 4.6)
    assert [len([x for x in b.rows if x[0] == k]) for k in range(4)] == [2, 30, 520, 130] and [x[1] for x in b.rows if x[0] == 1][:2] == [first + 750, first + 1050]
    assert not r.done and r.state() == [(2, 2, False), (30, 40, False), (520, 520, False), (130, 130, False)]
    late = sorted(x for after_event, x in r.late if after_event)
    assert late[-1] == 50 and 5 in late and len(r.late) == 7 and [x for after_event, x in r.late if not after_event] == [50]
    r.stop("the recording ended")
    assert r.done and r.problems() == ["DBS 1-2: only 30 of 40 pulses, because the recording ended"] and r.due == np.inf
    with pytest.raises(RuntimeError, match="DBS 1-7 gives no current any more, because the recording ended"):
        event("1-7", b.at)


def test_what_waits_is_not_given_any_more_when_the_rules_change():
    b = Board([make(start="event", train_on_s=0.005), make(electrode="1-2", start="event", inter_hz=100.0, train_on_s=0.1, train_off_s=0.2, trains=3),
               make(electrode="1-3", start="event", train_on_s=4.0), make(electrode="1-4", train_on_s=0.1, start_delay_s=1.0)])
    r = b.runner
    b.play(0.1)
    r.answer("DBS 1-7", b.at + 3000)
    r.answer("DBS 1-2", b.at)
    r.answer("DBS 1-3", b.at)
    r.begin(b.at)
    b.play(0.15)
    r.forget()
    assert r.due == 1000 + 30000 and [planned for _, planned, _ in r.state()] == [0, 10, 520, 13]  # the trains that run go on to their end
    b.play(0.8)
    assert [r.state()[k] for k in (0, 1)] == [(0, 0, False), (10, 10, False)]
    r.answer("DBS 1-2", b.at)  # the next event is answered in full
    r.answer("DBS 1-7", b.at)
    r.begin(b.at)
    b.play(1.0)
    r.forget()  # between two of its trains
    b.play(5.0)
    assert r.state() == [(1, 1, False), (20, 20, False), (520, 520, False), (13, 13, False)] and r.due == np.inf
    r.stop("the recording ended")
    assert r.problems() == []


def test_a_train_of_bursts_goes_on_to_its_end_when_the_rules_change():
    b = Board([make(**BURSTS, start="event", train_off_s=1.0, trains=2)])
    r = b.runner
    b.play(0.1)
    r.answer("DBS 1-7", b.at)
    b.play(0.1 + 0.5)  # between two bursts
    assert r.state() == [(12, 80, True)]
    r.forget()
    b.play(6.0)
    assert r.state() == [(40, 40, False)] and r.due == np.inf
    r.answer("DBS 1-7", b.at)
    b.play(12.0)
    assert r.state() == [(120, 120, False)]


def test_a_trigger_is_off_for_a_moment_before_the_next_event():
    """The program is late: it sees the end of a run before the stimulator can have seen that the trigger is off."""
    b = Board([make(start="event", train_on_s=0.005)])
    r, behind = b.runner, 600
    b.runner.switch = lambda k, on: Board.switch(b, k, on) + behind
    b.play(0.01)
    for n in range(20):
        try:
            r.answer("DBS 1-7", b.at)
        except RuntimeError:
            pass
        r.begin(b.at)
        b.play(0.01 + 0.005 * (n + 1))
    ons = [at for at, on in zip(range(99), b.switched) if on[1]]
    assert len(b.rows) == len(ons) == 4  # every 5 blocks, not every second one


def test_the_runner_can_be_stopped():
    b = Board([make(inter_hz=50.0, train_on_s=9.0)])
    b.play(2.0)
    b.runner.stop("Stop was pressed")
    assert b.runner.done and b.runner.state()[0][2] is False and b.runner.state()[0][0] < 100
