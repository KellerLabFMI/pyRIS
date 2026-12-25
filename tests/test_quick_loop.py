"""The closed loop within 1 ms: small blocks, everything else less often, no sample lost by a program that is late, and a live view that gives way."""

import copy
import gc
import time
import types
import weakref

import numpy as np
import pytest
from test_electrodes import make, until  # noqa: F401
from test_ephys import FakeTask, ni, rule, settings  # noqa: F401
from test_ephys_window import make as make_window  # noqa: F401
from test_openephys_board import make as openephys  # noqa: F401
from test_xdaq import make as xdaq  # noqa: F401

from pyris.drivers.counted import CLOCK_S, CountedBoard
from pyris.engine.ephys import detectors
from pyris.engine.ephys.core import Core, _do
from pyris.engine.ephys.device import CATCH_UP_S
from pyris.engine.ephys.drawing import BAR, FULL, LESS, Drawing
from pyris.engine.ephys.loop import Loop
from pyris.engine.ephys.settings import COMMAND, ELECTRODES, EPHYS, TOO_QUICK, at_once, block_of, check, latency_ms

LIGHT = {"name": "Light", "on": True, "detector": "Sync", "spike_unit": 0, "output": "Laser", "delay_ms": 0.0, "width_ms": 1.0, "pulses": 1,
         "frequency_hz": 20.0, "amplitude": 0.0, "probability": 1.0, "wait_s": 0.0, "most": 0, "gate": "", "gate_above": 0.0, "recording_only": False}


def quick(ms=1.0, on=True) -> dict:
    """Settings with an answer to the sync pulse, which rises again and again."""
    return {"event_detectors": [{"name": "Sync", "kind": "crossing", "on": True, "channel": "ADC1", "threshold": 2.5}],
            "pulse_outputs": [{"name": "Laser", "counter": "ctr0", "terminal": "PFI12"}],
            "lines": {"sync": "Dev2/port0/line0", "device": "Dev2"}, "sync": {"shortest_s": 0.05, "longest_s": 0.1},
            "closed_loop": {"on": on, "latency_ms": ms, "rules": [dict(LIGHT)]}}


# ------------------------------------------------------------------ the setting
@pytest.mark.parametrize("defaults", [EPHYS, ELECTRODES])
def test_a_delay_that_is_not_possible_is_refused(defaults):
    cfg = copy.deepcopy(defaults)
    assert latency_ms(cfg) == 1.0
    cfg["closed_loop"]["latency_ms"] = 0.5
    check(cfg)
    cfg["closed_loop"]["latency_ms"] = 0.49
    with pytest.raises(ValueError, match="0.49 ms is not possible. pyRIS does not support less than 0.5 ms"):
        check(cfg)


def test_what_is_read_at_once_follows_the_acceptable_delay():
    cfg = copy.deepcopy(ELECTRODES)
    assert block_of(cfg, 30000) == 150 == at_once(cfg, 30000)  # 5 ms, without a rule
    cfg["closed_loop"]["rules"] = [dict(LIGHT)]
    for ms, samples in ((1.0, 8), (0.5, 4), (4.0, 30), (1000.0, 150)):
        cfg["closed_loop"]["latency_ms"] = ms
        assert block_of(cfg, 30000, quick=True) == samples == at_once(cfg, 30000) and block_of(cfg, 30000) == 150
    cfg["closed_loop"]["rules"][0]["on"] = False
    assert at_once(cfg, 30000) == 150  # of 1000 ms
    cfg["closed_loop"]["latency_ms"] = 1.0
    assert at_once(cfg, 30000) == 8  # it may be switched on while the board sends


# ------------------------------------------------------------------ the core
def test_the_loop_is_quick_only_while_it_is_on(make):  # noqa: F811
    e = make(started_by="here", **quick(on=False))
    e.listen()
    until(lambda: e.now.get("pos", 0) > 3000)
    assert e.now["loop"]["reached_ms"] is None  # nobody asks
    e.set_loop(True)
    until(lambda: e.now["loop"]["done"] > 5 and None not in (e.now["loop"]["reached_ms"], e.now["loop"]["start_ms"]))
    now = e.now["loop"]
    assert now["measured"] >= 1 and now["start_ms"] is not None and now["reached_ms"] > now["start_ms"] and 0 < now["delay_ms"] < 20
    e.set_loop(False)
    until(lambda: e.now["loop"]["reached_ms"] is None)


def test_only_a_process_of_its_own_clears_up_before_it_listens(make):  # noqa: F811
    """In a thread of the program with the windows it would delete objects of Qt. Their timers go on, and the next one crashes the program."""
    class Left:
        pass

    left = Left()
    left.me = left  # only Python's search for unused objects finds it, and that is off (conftest.py)
    there = weakref.ref(left)
    del left
    e = make()
    e.listen()
    until(lambda: e.now.get("pos", 0) > 3000)
    assert there() is not None
    _do(types.SimpleNamespace(listen=lambda: None), "listen", (), float("inf"))  # the first thread of its process
    gc.unfreeze()
    assert there() is None


class Ramp:
    """In place of the electrodes: every sample is its own number. late(): so many samples wait already when the program comes to read."""

    def __init__(self, device, late):
        self.device, self.late, self.n, self.sizes = device, late, 0, []
        device.read, device.now = self.read, lambda: self.n + self.waiting
        self.waiting = 0

    def read(self):
        self.waiting = self.late()
        n = self.device.due(self.waiting)
        self.waiting = max(0, self.waiting - n)
        self.sizes.append(n)
        x = np.zeros((n, len(self.device.inputs) + 1), np.int16)
        x[:, :-1] = ((self.n + np.arange(n)) % 30000)[:, None]
        self.n += n
        return x


@pytest.fixture
def core(tmp_path):
    cores = []

    def of(changes, defaults=ELECTRODES, **more):
        cfg = copy.deepcopy(defaults)
        for k, v in {**changes, **more}.items():
            cfg[k] = {**cfg[k], **v} if isinstance(v, dict) else v
        cfg["hardware"]["lines"] = "simulated"
        cfg.update(_simulate=True, _folder=str(tmp_path / "raw"), _records=str(tmp_path / "records"))
        said = []
        c = Core(cfg, lambda kind, content=None: said.append((kind, content)))
        c.said = said
        cores.append(c)
        c.open()
        return c
    yield of
    for c in cores:
        c.close()


def test_no_sample_is_lost_or_there_twice_whatever_is_read_at_once(core):
    rng = np.random.default_rng(3)
    c = core(quick())
    ramp = Ramp(c.device, lambda: 0 if rng.random() < 0.95 else int(rng.integers(0, 3000)))
    c.listen()
    saved, feed = [], c._cut.feed
    c._cut.feed = lambda block, level=None: (saved.append(block.copy()), feed(block, level))[1]
    seen, look = [], c._look
    c._look = lambda group, block, start: (seen.append((start, block[:, 0].copy())), look(group, block, start))[1]
    for _ in range(3000):
        c.step()
    c.catch_up()
    whole = np.concatenate(saved)[:, 0]
    assert len(whole) == ramp.n == c.pos == c.taken and (whole == np.arange(ramp.n) % 30000).all()
    assert min(ramp.sizes) == 8 and max(ramp.sizes) == round(CATCH_UP_S * 30000)
    assert all(start == at for (start, _), at in zip(seen, np.cumsum([0, *ramp.sizes[:-1]])))  # the detectors see every block, at once
    assert len(saved) < len(seen) / 5  # the rest is done for many blocks together


class Fed:
    """In place of a detector: which samples it was given."""
    def __init__(self):
        self.got, self.begun, self.found = [], [], []

    def feed(self, x, start):
        self.got.append((start, len(x)))
        return []


def test_detectors_without_a_rule_take_turns_and_miss_no_sample(core):
    """The units of eight tetrodes, for example: with all of them in every round the answers would come late."""
    spikes = [{"name": f"T{k}", "kind": "spikes", "on": True, "channel": "CH1, CH2, CH3, CH4"} for k in range(8)]
    c = core({**quick(), "event_detectors": [*spikes[:3], *quick()["event_detectors"], *spikes[3:]]}, started_by="here", recorder={"pre_s": 0.0, "post_s": 0.0})
    ramp = Ramp(c.device, lambda: 0)
    c.listen()
    assert [d[0] for d in c._quick[0]] == ["Sync"] and len(c._others) == 8
    others = [Fed() for _ in range(8)]
    for (group, _), fed in zip(c._others, others):
        group[0][0] = (*group[0][0][:3], fed)
    done = [0]
    for _ in range(1000):
        c.step()
        done.append(sum(len(f.got) for f in others))
    assert max(np.diff(done)) == 1 and ramp.n - min(at for _, at in c._others) <= 8 * 8 and len(c._unseen) <= 8
    ends, end = [], c._end  # what is found up to the end of a file belongs to it
    c._end = lambda part, problems: (ends.append({c.taken, *(at for _, at in c._others)}), end(part, problems))[1]
    c.record(True)
    for _ in range(300):
        c.step()
    c.record(False)
    for _ in range(300):
        c.step()
    assert len(ends) == 1 and len(ends[0]) == 1
    c.settings({"event_detectors": c.cfg["event_detectors"]})  # those that stay go on where the samples end
    for f in others:
        assert sum(n for _, n in f.got) == ramp.n and [start for start, _ in f.got] == np.cumsum([0, *(n for _, n in f.got[:-1])]).tolist()


def test_after_stop_and_listen_detectors_find_events_at_once_and_units_stay(core):
    c = core({**quick(), "event_detectors": [*quick()["event_detectors"], {"name": "S", "kind": "spikes", "on": True, "channel": "CH1"}]})
    found = []
    for steps in (12000, 5000):  # the first time 3.2 s, the second 1.3 s
        Ramp(c.device, lambda: 0)
        c.listen()
        for _ in range(steps):
            c.step()
        found.append((c.counts["Sync"], c._detectors[1][2]))
        c.stop()
    (first, spikes), (again, others) = found
    assert first >= 3 and again >= 1  # the ramp goes over 2.5 V once per second
    assert others is not spikes and others.sorter is spikes.sorter


def test_the_pictures_get_every_sample_also_around_the_end_of_the_memory(core):
    c = core(quick())
    c.ring = np.zeros((1000, 40), np.int16), np.zeros(1, np.int64)
    Ramp(c.device, lambda: 0)
    c.listen()
    for _ in range(700):
        c.step()
    data, count = c.ring
    assert count[0] == c.pos > 5000
    assert data[np.arange(c.pos - 1000, c.pos) % 1000, 0].tolist() == (np.arange(c.pos - 1000, c.pos) % 30000).tolist()


def test_the_age_of_the_oldest_sample_is_what_is_reached(core):
    c = core(quick())
    ramp = Ramp(c.device, lambda: 22)
    c.listen()
    for _ in range(200):
        c.step()
    assert set(ramp.sizes) == {22}  # all that waits
    now = c._now()["loop"]
    assert now["reached_ms"] == pytest.approx(22 / 30) and now["measured"] == 1 and now["start_ms"] is None
    c._start_s.extend([0.002] * 5)  # an output that takes 2 ms to start
    c._reached_at = 0
    now = c._now()["loop"]
    assert now["start_ms"] == pytest.approx(2) and now["reached_ms"] == pytest.approx(22 / 30 + 2) and now["measured"] == 2


def test_a_first_rule_while_the_board_sends_much_at_once_is_told(core):
    c = core({**quick(), "closed_loop": {"on": False, "rules": []}})
    c.device.sends = 150
    c.listen()
    c.settings({"closed_loop": quick()["closed_loop"]})
    assert "The board sends 5.0 ms at once" in c.said[-1][1][0] and "listen again" in c.said[-1][1][0]
    c.step()
    assert c._now()["loop"]["board_ms"] == pytest.approx(142 / 30)
    n = len(c.said)
    c.device.sends = 8
    c.settings({"closed_loop": quick()["closed_loop"]})
    assert len(c.said) == n and c._now()["loop"]["board_ms"] == 0


def test_answers_that_come_too_late_are_counted():
    r = {**LIGHT, "output": "x"}
    at = iter((1010, 2030, 3031, 4300))
    loop = Loop([r], 30000, lambda name, event: next(at), latency_ms=1.0)
    for sample in (1000, 2000, 3000, 4000):
        loop.event("Sync", sample, 0, {}, False)
    assert loop.done == 4 and loop.late == 2


def test_a_rule_for_every_spike_does_not_wait_for_its_end():
    rate, rng = 30000, np.random.default_rng(1)
    x = rng.normal(0, 5, (5 * rate, 1))
    wave = -np.exp(-0.5 * ((np.arange(30) - 10) / 3) ** 2) * 70
    peaks = np.arange(3 * rate, len(x) - 200, 1500)
    for p in peaks:
        x[p - 10:p + 20, 0] += wave
    for size in (8, 150, 5000):
        d = detectors.make({"name": "S", "kind": "spikes", "channel": "a"}, rate)
        begun, late, found = [], [], []
        for i in range(0, len(x), size):
            found += d.feed(x[i:i + size], i)
            begun += d.begun
            late += [i + len(x[i:i + size]) - at for at in d.begun]
        assert len(begun) == len(peaks) == len(found) and (np.abs(np.array(begun) - peaks) < 15).all()
        assert max(late) <= size  # known with the very block
    assert detectors.waits_ms({"kind": "spikes"}) == 0 and detectors.waits_ms({"kind": "spikes"}, unit=2) == 1.5
    assert detectors.waits_ms({"kind": "band"}) == 10 and detectors.waits_ms({"kind": "crossing", "stay_ms": 3}) == 3


# ------------------------------------------------------------------ the outputs are ready beforehand
def test_the_outputs_of_an_ni_board_have_only_to_be_started(ni):  # noqa: F811
    b = ni(settings())
    b.open()
    b.start()
    b.arm("Opto", 0.0, 0.01, 1, 20.0)
    pulses = FakeTask.made[-1]
    b.fire("Opto")
    pulses.done = False
    b.ready()
    assert pulses.calls[-1] == ("start",)  # still running
    pulses.done = True
    b.ready()
    b.ready()
    assert pulses.calls[-2:] == [("start",), ("stop",)]
    b.fire("Opto")
    assert pulses.calls[-2:] == [("stop",), ("start",)]
    wave, made = np.linspace(0, 1, 50), len(FakeTask.made)
    b.prepare(wave, b.rate)
    task = FakeTask.made[-1]
    assert len(FakeTask.made) == made + 1 and task.calls[-1] == ("control", "TASK_COMMIT") and ("start",) not in task.calls
    assert b.play(wave, b.rate) == 1234 and task.calls[-1] == ("start",) and len(FakeTask.made) == made + 1
    b.play(wave, b.rate)  # not prepared again yet: as before
    assert len(FakeTask.made) == made + 2 and task.closed
    b.prepare(wave, b.rate)
    b.play(np.zeros(20), b.rate)  # something else
    assert FakeTask.made[-2].closed and len(FakeTask.made[-1].calls) and next(
        c for c in FakeTask.made[-1].calls if c[0] == "clock")[2]["samps_per_chan"] == 20
    b.prepare(wave, b.rate)
    b.hold(0.1)
    assert FakeTask.made[-2].closed and FakeTask.made[-1].calls[-1] == ("write", 0.1, True)
    b.close()
    assert all(t.closed for t in FakeTask.made)


def test_the_command_is_prepared_whenever_no_waveform_runs(core):
    r = {**rule(), "output": COMMAND, "amplitude": 50.0, "detector": EPHYS["event_detectors"][0]["name"], "recording_only": False}
    c = core({}, EPHYS, closed_loop={"on": True, "rules": [r]})
    ready = []
    c.device.prepare = lambda volts, hz: ready.append((c.pos, volts))
    c.listen()
    for _ in range(20):
        c.step()
    assert len(ready) == 1 and ready[0][1] is c._volts[r["name"]]
    at = c.give(r["name"])
    while c.pos < at + len(ready[0][1]) + 200:
        c.step()
    assert len(ready) == 2 and ready[1][0] >= at + len(ready[0][1])  # not before the end of the first one
    c.hold()
    for _ in range(20):
        c.step()
    assert len(ready) == 3
    c.device.prepare = lambda volts, hz: 1 / 0
    c.hold()
    for _ in range(20):
        c.step()
    assert [w[1][0] for w in c.said if w[0] == "log"] == ["The next output could not be prepared: ZeroDivisionError division by zero"]


# ------------------------------------------------------------------ boards that send in blocks
def test_the_open_ephys_board_sends_less_at_once_when_a_rule_is_on(openephys):  # noqa: F811
    from pyris.drivers import oni
    from pyris.drivers.electrodes.openephys import USB_BLOCK
    b = openephys(["A1-1"])
    b.open()
    for rules, ms, size in (([], 1.0, USB_BLOCK), ([dict(LIGHT)], 0.5, 1024), ([dict(LIGHT)], 2.0, 2048), ([dict(LIGHT)], 1000.0, 19456)):
        b.cfg["closed_loop"].update(latency_ms=ms, rules=rules)
        b.start()
        told = [v for k, v in b.imitation.options if k == oni.BLOCK_READ][-1]
        assert told == size, (ms, at_once(b.cfg, b.rate) * (16 + b._size()))
        b.stop()


def test_the_xdaq_sends_little_at_once_and_an_error_loses_nothing(xdaq):  # noqa: F811
    b = xdaq(["1-1"])
    b.cfg["closed_loop"].update(latency_ms=1.0, rules=[dict(LIGHT)])
    b.open()
    b.start()
    b.block = 8
    x = np.concatenate([b.read() for _ in range(5)])
    assert len(x) >= 40 and len(x) % 8 == 0
    b.stop()
    b.start()
    b.block = 20
    blocks, ones = [], b._next_ones

    def then_an_error():
        if len(blocks) == 2:
            raise RuntimeError("cable out")
        blocks.append(ones())
        return blocks[-1]
    b._next_ones = then_an_error
    assert len(b.read()) == 16  # first what has come
    with pytest.raises(RuntimeError, match="cable out"):
        b.read()
    b.stop()


def test_the_clock_of_a_board_that_sends_many_samples_at_once(monkeypatch):
    b = CountedBoard.__new__(CountedBoard)
    b.rate, b.lost, clock = 30000.0, 0, [100.0]
    monkeypatch.setattr("pyris.drivers.counted.time", types.SimpleNamespace(perf_counter=lambda: clock[0]))
    b.begin(first=0)
    n, wrong, nothing = 0, 2e-4, np.zeros((90, 1), np.int16)  # the clock of the board goes a little slower than that of the computer
    for k in range(1, 20001):  # a minute. 90 samples in 3 ms; every tenth time they are there at once, else they come up to 2 ms later
        clock[0] = 100.0 + k * 0.003 * (1 + wrong) + (0.0 if k % 10 == 0 else 0.002 * (k % 7) / 7)
        b.in_order(np.arange(n, n + 90), nothing)
        n += 90
        if k in (1000, 20000):
            clock[0] = 100.0 + k * 0.003 * (1 + wrong) + 0.0015
            assert b.now() == pytest.approx(n + 45, abs=2 + 2 * CLOCK_S * wrong * 30000)  # and not n, though nothing has come since


# ------------------------------------------------------------------ the live view gives way
def drawing(ms=1.0, on=True):
    said = []
    return Drawing({"closed_loop": {"latency_ms": ms, "on": on}}, lambda words, level: said.append((words, level))), said


def told(number, reached, start=None):
    return {"measured": number, "reached_ms": reached, "start_ms": start}


def test_the_live_view_goes_down_only_when_it_has_to():
    d, said = drawing()
    assert d.look(True, told(1, 0.9)) == FULL
    assert [d.look(True, told(n, 0.9)) for n in range(2, 9)] == [FULL] * 7 and not said
    assert d.look(True, told(9, 1.4)) == FULL and d.look(True, told(10, 0.9)) == FULL  # once is no reason
    assert [d.look(True, told(n, 1.4)) for n in (11, 11, 11, 12, 13, 14)] == [FULL, FULL, FULL, LESS, LESS, BAR]
    assert "twice per second" in said[0][0] and "only a progress bar" in said[1][0] and d.missed is None
    d.look(True, told(15, 1.4)), d.look(True, told(16, 1.4)), d.look(True, told(17, 1.6))
    assert d.level == BAR and d.missed == 1.4 and said[2] == (
        "The closed loop does not reach 1 ms, it answers within 1.4 ms: this computer is not quick enough, also without the live view.", "ERROR")
    assert len(said) == 3
    assert d.look(False, told(18, 1.4)) == FULL and d.missed is None  # after the recording everything is drawn
    assert d.look(True, told(19, 0.9)) == BAR  # known from the last one
    d.cfg["closed_loop"]["latency_ms"] = 2.0
    assert d.look(True, told(20, 0.9)) == FULL
    d.cfg["closed_loop"]["on"] = False
    assert d.look(True, told(21, 9.0)) == FULL


def test_an_output_that_starts_slowly_is_not_the_fault_of_the_live_view():
    d, said = drawing()
    for n in range(1, 9):
        d.look(True, told(n, 2.9, 2.2))
    assert d.level == FULL and len(said) == 1 and "starting the output alone take the board 2.2 ms" in said[0][0]


def test_below_1_ms_a_recording_begins_with_less():
    d, _ = drawing(0.5)
    assert d.look(True, told(1, 0.4)) == LESS


# ------------------------------------------------------------------ the windows
def test_images_that_are_not_drawn_need_not_be_copied():
    """Every window tells its own program, whichever of the ePhys programs needs the computer."""
    from pyris.gui.live_view import LiveView
    asked = []

    class Program:
        live_limit = None

        def limit_live(self, hz):
            self.live_limit = hz
            asked.append(hz)

    loop = types.SimpleNamespace(drawing=types.SimpleNamespace(level=FULL))
    others = [types.SimpleNamespace(engine=e) for e in (loop, object())]
    view = LiveView(types.SimpleNamespace(engine=Program(), host=types.SimpleNamespace(windows=others)))
    for loop.drawing.level in (FULL, FULL, LESS, LESS, BAR, FULL):
        view.limit_images()
    assert asked == [2, 0, None]


def test_the_window_asks_refuses_and_gives_way(make_window, monkeypatch):
    from pyris.engine.ephys import drawing as steps
    from pyris.gui.settings_page import SettingsPage
    from pyris.gui.stim_timing import Needs
    monkeypatch.setattr(steps, "TWICE", 10 ** 9)  # a busy computer does not reach 1 ms and would take the next step by itself
    changes = {k: {**ELECTRODES[k], **v} if isinstance(v, dict) else v for k, v in quick(on=False).items()}
    w = make_window(ELECTRODES, started_by="here", hardware={"electrodes": "simulated", "lines": "simulated"},
                    recorder={**ELECTRODES["recorder"], "pre_s": 0.5, "post_s": 0.25, "longest_s": 60}, **changes)
    rules = w.rules
    rules.asked.setValue(0.3)
    assert rules.asked.value() == 1.0 == latency_ms(w.cfg) and rules.ask_note.isVisibleTo(rules) and rules._refused == TOO_QUICK.format(0.3)
    monkeypatch.setattr(Needs, "agreed", lambda self: True)
    rules.asked.setValue(0.75)
    assert latency_ms(w.cfg) == 0.75 and not rules.ask_note.isVisibleTo(rules)
    settings = next(p for p in (w.pages.widget(k) for k in range(w.pages.count())) if isinstance(p, SettingsPage))
    settings.nav.setCurrentRow([s[0] for s in settings.sections].index("Closed loop"))
    field = settings._current()[3][0]
    field.widget.setValue(0.4)
    settings.apply()
    assert "0.4 ms is not possible" in settings.msg._label.text() and latency_ms(w.cfg) == 0.75
    field.widget.setValue(1.0)
    settings.apply()
    assert latency_ms(w.cfg) == latency_ms(w.engine.cfg) == 1.0 == rules.asked.value()
    w.engine.set_loop(True)
    w.until(lambda: rules.values["reached_ms"].text().endswith(" ms"))
    w.rec_btn.click()
    w.until(lambda: w.engine.state == "recording")
    cover, drawing = w.live_view.cover, w.engine.drawing
    monkeypatch.setattr(steps, "TWICE", 10 ** 9)  # the steps are chosen here, not by how quick this computer is just now
    assert cover.isHidden()
    drawing.found, drawing._on = (1.0, BAR), False
    w.until(lambda: not cover.isHidden())
    drawn = []
    w.signals.draw = lambda: drawn.append(time.monotonic())
    assert "within 1 ms" in cover.words.text() and cover.bar.isVisibleTo(cover) and cover.rect().contains(
        cover.mapFromGlobal(w.signals.mapToGlobal(w.signals.rect().center()))) and w.signals.isVisible()
    w.until(lambda: cover.bar.value() > 30)
    assert not drawn
    drawing.found, drawing._on = (1.0, LESS), False
    w.until(lambda: cover.isHidden() and len(drawn) >= 4)
    assert np.median(np.diff(drawn)) > 0.4
    w.rec_btn.click()
    w.until(lambda: w.engine.state != "recording")
    n = len(drawn)
    w.until(lambda: len(drawn) > n + 5)
    assert np.median(np.diff(drawn[n + 1:])) < 0.3
