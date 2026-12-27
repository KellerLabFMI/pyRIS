"""Training with licks (engine/licks/): what the mouse gets for which lick, and that no valve opens or stays open when it should not. Simulated valves."""

import copy
import csv
import json
import sys
import threading
import time
import types

import numpy as np
import pytest
from test_auxrec import ach

from pyris import drivers
from pyris.drivers.valves.simulated import SimulatedValves
from pyris.engine.auxrec.engine import AuxRecEngine
from pyris.engine.auxrec.settings import AUXREC
from pyris.engine.licks.settings import KIND, LICK_TRAINING, OUTPUTS, VALVES, joined, problems
from pyris.engine.licks.task import Steady, Task

RATE = 1000
CHANNELS = ["code", "lick a", "lick b"]
LINES = {"water_a": "Dev1/ctr0", "water_b": "Dev1/ctr1", "puff": "Dev1/port0/line3", "cue": "Dev1/port0/line4"}


def settings(kinds=({},), ms=20.0, **more):
    cfg = {"lick_training": copy.deepcopy(LICK_TRAINING), "valves": copy.deepcopy(VALVES)}
    s = joined(cfg)
    s["licks"]["a"].update(channel="lick a", threshold_v=2.0)
    s["licks"]["b"].update(channel="lick b", counts="above", threshold_v=2.0)
    for o in OUTPUTS:
        s["outputs"][o].update(ms=ms, line="" if o == "cue" else LINES[o])
    s["kinds"] = [{**KIND, "name": f"kind {n}", "channel": "code", "from_v": n + 0.2, "to_v": n + 0.3, **k} for n, k in enumerate(kinds, 1)]
    for key, value in more.items():
        s[key] = {**s[key], **value} if isinstance(s[key], dict) else value
    return s


def volts(seconds, codes=(), a=(), b=()):
    """codes: (from s, to s, volts); a, b: times of licks, each 20 ms long."""
    v = np.zeros((round(seconds * RATE), 3))
    for on, off, level in codes:
        v[round(on * RATE):round(off * RATE), 0] = level
    for column, licks in ((1, a), (2, b)):
        for t in licks:
            v[round(t * RATE):round(t * RATE) + 20, column] = 5.0
    return v


def play(s, v, block=50, seed=0):
    assert problems(s, CHANNELS) == []
    task, out = Task(s, CHANNELS, RATE, rng=np.random.default_rng(seed)), []
    for i in range(0, len(v), block):
        out += task.feed(v[i:i + block])
    return task, out


def gives(events):
    return [(round(e.at / RATE, 2), e.which) for e in events if e.what == "give"]


def ends(events):
    return [(e.kind, e.which) for e in events if e.what == "end"]


# ------------------------------------------------------------------ the rules
GO_NO_GO = ({"a": "water_a", "none": "puff"}, {"a": "puff", "none": "water_a"})  # of the LabVIEW programs LickDetectRewardPuff


@pytest.mark.parametrize("block", [1, 7, 50, 3000])
def test_go_no_go_as_in_the_labview_program(block):
    """A code of 1.2 to 1.3 V, then of 2.2 to 2.3 V, each once with a lick and once without; decided at the end of 1 s."""
    v = volts(12, [(1, 1.5, 1.25), (4, 4.5, 1.25), (7, 7.5, 2.25), (10, 10.5, 2.25)], a=[1.6, 7.3])
    _, out = play(settings(GO_NO_GO, decides="end"), v, block)
    assert gives(out) == [(2.0, "water_a"), (5.0, "puff"), (8.0, "puff"), (11.0, "water_a")]
    assert ends(out) == [("kind 1", "lick A"), ("kind 1", "no lick"), ("kind 2", "lick A"), ("kind 2", "no lick")]


def test_the_first_lick_decides_at_once_and_only_the_first():
    s = settings(({"a": "water_a", "b": "puff", "none": "puff"},))
    _, out = play(s, volts(4, [(1, 1.5, 1.25)], a=[0.5, 1.3, 1.5], b=[1.4]))
    assert gives(out) == [(1.3, "water_a")]
    assert [e.why for e in out if e.what == "lick"] == ["outside", "", "not counted", "not counted"]


def test_licks_before_the_window_do_not_count():
    s = settings(({"a": "water_a"},), delay_s=0.5)
    _, out = play(s, volts(4, [(1, 1.2, 1.25)], a=[1.2, 1.7]))
    assert gives(out) == [(1.7, "water_a")]


def test_a_level_that_is_only_passed_starts_nothing():
    """From 0 to 2.25 V over 4 ms through the voltages of the first kind."""
    v = volts(3, [(1, 1.5, 2.25), (0.996, 1, 1.25)])
    _, out = play(settings(GO_NO_GO, decides="end"), v)
    assert ends(out) == [("kind 2", "no lick")]


def test_a_signal_that_is_there_at_the_start_or_during_a_trial_or_pause_starts_nothing():
    s = settings(({"a": "water_a", "none": "puff"},), pause_s=[1.0, 1.0])
    _, out = play(s, volts(8, [(0, 0.5, 1.25), (1, 1.2, 1.25), (1.5, 1.7, 1.25), (2.5, 2.7, 1.25), (4, 4.2, 1.25)]))
    assert gives(out) == [(2.0, "puff"), (5.0, "puff")]
    assert [e.why for e in out if e.what == "signal"] == ["during a trial", "too soon after a trial"]


def test_left_or_right_waits_for_the_lick():
    """As LickLeftRightTraining: a random side, water for a lick there however long it takes, then a pause."""
    s = settings(({"a": "water_a"}, {"b": "water_b"}), starts="time", pause_s=[2.0, 2.0], window_s=0.0)
    times = np.arange(0.5, 599, 0.5)
    _, out = play(s, volts(600, a=times, b=times + 0.2))
    got = [w for _, w in gives(out)]
    assert {"water_a", "water_b"} == set(got) and len(got) > 80
    assert min(np.diff([t for t, _ in gives(out)])) > 1.99


def test_a_lick_at_the_wrong_side_ends_the_trial():
    s = settings(({"a": "water_a", "b": "puff", "none": "puff"},), window_s=0.0)
    _, out = play(s, volts(5, [(1, 1.2, 1.25)], b=[3.0]))
    assert gives(out) == [(3.0, "puff")]


def test_shares_and_chances():
    s = settings(({"none": "water_a", "none_chance": 0.25, "share": 3}, {"none": "water_b", "share": 1}, {"none": "puff", "share": 0}), starts="time", pause_s=[0.5, 1.5],
                 decides="always")
    task, out = play(s, volts(4000), block=1000)
    kinds = [e.kind for e in out if e.what == "trial"]
    assert abs(kinds.count("kind 1") / len(kinds) - 0.75) < 0.04 and kinds.count("kind 3") == 0
    got = [w for _, w in gives(out)]
    assert abs(got.count("water_a") / kinds.count("kind 1") - 0.25) < 0.04 and got.count("water_b") == kinds.count("kind 2")
    pauses = np.diff([e.at for e in out if e.what == "trial"]) / RATE
    assert pauses.min() >= 0.49 and pauses.max() <= 1.51 and abs(pauses.mean() - 1.0) < 0.05
    assert task.trials == len(kinds)


def test_reward_zone_more_rewards_only_while_the_mouse_stays():
    """As LFM_reward: after 1 s in the zone, then 0.5 s and 0.7 s later."""
    s = settings(({"none": "water_a"},), decides="always", delay_s=1.0, more_after_s="0.5, 0.7", while_on=True, pause_s=[0.0, 0.0])
    _, out = play(s, volts(12, [(1, 5, 1.25), (6, 6.8, 1.25), (8, 9.6, 1.25)]))
    assert gives(out) == [(2.0, "water_a"), (2.5, "water_a"), (3.2, "water_a"), (9.0, "water_a"), (9.5, "water_a")]
    assert [w for _, w in ends(out)] == ["given", "signal over", "signal over"]


def test_free_rewards():
    s = settings(({"a": "water_a", "none": "puff"},), free_chance=1.0, delay_s=0.2)
    _, out = play(s, volts(4, [(1, 1.2, 1.25)]))
    assert gives(out) == [(1.2, "water_a")] and ends(out) == [("kind 1", "free")]


def test_no_puff_for_drinking():
    """As DR3LickRewardPuff: licks outside of trials are punished, but not those with which the mouse takes its water."""
    s = settings(({"a": "water_a"},), outside={"a": "puff"}, drink_s=2.0, outputs={"puff": {"line": LINES["puff"], "ms": 20.0, "gap_s": 1.0, "longest_ms": 1000.0}})
    _, out = play(s, volts(9, [(1, 1.2, 1.25)], a=[0.5, 1.5, 1.7, 2.5, 3.0, 3.6, 3.9, 6.0]))
    assert gives(out) == [(0.5, "puff"), (1.5, "water_a"), (3.6, "puff"), (6.0, "puff")]
    assert [e.why for e in out if e.what == "left out"] == ["outside, too soon after the last one"]


def test_free_licking_without_trials_until_the_highest_number():
    s = settings(starts="none", outside={"a": "water_a"}, most_water=3)
    task, out = play(s, volts(10, a=[1, 2, 3, 4, 5]))
    assert [t for t, _ in gives(out)] == [1, 2, 3] and task.done
    assert task.feed(volts(1, a=[0.5])) == []


def test_a_bouncing_contact_is_one_lick():
    v = volts(3)
    for t in (1000, 1005, 1012, 1030):
        v[t:t + 3, 1] = 5.0
    _, out = play(settings(starts="none", outside={"a": "water_a"}), v)
    assert len([e for e in out if e.what == "lick"]) == 1


@pytest.mark.parametrize("counts, sign", [("below", -1), ("change", -1), ("change", 1)])
def test_detectors_that_go_down_or_drift(counts, sign):
    s = settings(starts="none", outside={"a": "water_a"}, licks={"a": {"channel": "lick a", "counts": counts, "threshold_v": -2.0 if counts == "below" else 2.0}})
    v = volts(20, a=[5, 10, 15])
    v[:, 1] *= sign
    if counts == "change":
        v[:, 1] += np.linspace(0, 1.5, len(v)) + 1.0
    _, out = play(s, v)
    assert [t for t, _ in gives(out)] == [5, 10, 15]


@pytest.mark.parametrize("hold", [1, 3, 10])
@pytest.mark.parametrize("block", [1, 4, 100])
def test_steady_in_blocks_of_any_size(hold, block):
    raw = np.random.default_rng(1).random(2000) < np.repeat(np.random.default_rng(2).random(40), 50)
    want, now = [], True
    for i in range(len(raw)):
        last = np.concatenate([np.ones(hold, bool), raw[:i + 1]])[-hold:]
        if last.all() != now and (last.all() or not last.any()):
            now = bool(last.all())
            want.append((i, now))
    steady, got = Steady(hold), []
    for i in range(0, len(raw), block):
        on, off = steady.feed(raw[i:i + block])
        got += [(i + k, True) for k in on.tolist()] + [(i + k, False) for k in off.tolist()]
    assert sorted(got) == want


# ------------------------------------------------------------------ what is refused
@pytest.mark.parametrize("change, words", [
    (lambda s: s["outputs"]["water_a"].update(line=""), "Water A: its line is not entered."),
    (lambda s: s["outputs"]["water_a"].update(line="Dev1/port1/line0"), "is not a line such as"),
    (lambda s: s["outputs"]["water_a"].update(ms=0.0), "Water A: enter how long it is open."),
    (lambda s: s["outputs"]["water_a"].update(ms=1500.0), "more than the 1000 ms allowed"),
    (lambda s: s["outputs"]["puff"].update(line="dev1/ctr0"), "Water A and Air puff have the same line."),
    (lambda s: s["licks"]["a"].update(channel=""), "Spout A: choose the input"),
    (lambda s: s["licks"]["b"].update(channel="lick a"), "Both spouts have the same input."),
    (lambda s: s["kinds"][1].update(from_v=1.25), "kind 2 and kind 1 have the same voltages."),
    (lambda s: s["kinds"][1].update(name="kind 1"), "a name of its own"),
    (lambda s: s["kinds"][1].update(to_v=0.0), "between which voltages"),
    (lambda s: s.update(window_s=0.0), "no decision at its end"),
    (lambda s: (s.update(window_s=0.0, decides="first"), s["kinds"][0].update(a="", none="puff")), "it would never end"),
    (lambda s: s.update(decides="always", more_after_s="2, x"), "with commas between them"),
    (lambda s: s.update(starts="time", pause_s=[3.0, 1.0]), "shorter than the shortest"),
    (lambda s: [k.update(a="", none="") for k in s["kinds"]], "Nothing is given for anything."),
])
def test_what_cannot_be_started(change, words):
    s = settings(GO_NO_GO, decides="end")
    assert problems(s, CHANNELS) == []
    change(s)
    assert words in " ".join(problems(s, CHANNELS))


def test_nothing_is_preset():
    """Neither in the program nor for a setup: a wrong line blows at the eye of a mouse."""
    assert all(o["line"] == "" for o in VALVES.values())
    assert all(o["ms"] == 0 for o in LICK_TRAINING["outputs"].values())


# ------------------------------------------------------------------ with the recorder
@pytest.fixture
def make(tmp_path):
    engines = []

    def engine(**sections):
        cfg = copy.deepcopy(AUXREC)
        cfg.update(_simulate=True, _path=str(tmp_path / "rig.yaml"), save_folder=str(tmp_path / "data"), test_stack_id_folder=str(tmp_path / "ids"))
        (tmp_path / "data").mkdir(exist_ok=True)
        cfg["channels"] = [*cfg["channels"][:1], {"name": "Lick", "input": "ai1"}, {"name": "Code", "input": "ai2"}]
        cfg["analog_in"]["block_ms"] = 10.0
        cfg["simulation"].update(first_s=0.6, high_s=1.0, period_s=100.0)
        cfg["recorder"].update(pre_s=0.2, post_s=0.2)
        t = cfg["lick_training"]
        t.update(starts="none", outside={"a": "water_a", "a_chance": 1.0, "b": "", "b_chance": 1.0})
        t["licks"]["a"].update(channel="Lick", threshold_v=2.0)
        t["outputs"]["water_a"]["ms"] = 10.0
        cfg["valves"]["water_a"]["line"] = "Dev1/ctr0"
        for k, v in sections.items():
            cfg[k].update(v)
        e = AuxRecEngine(cfg)
        engines.append(e)
        e.wait_ready()
        return e
    yield engine
    for e in engines:
        e.shutdown()


def wait(until, seconds=10):
    end = time.monotonic() + seconds
    while not until():
        assert time.monotonic() < end, "it does not come"
        time.sleep(0.005)


def table(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def test_licks_open_the_valve_and_all_is_written(make, tmp_path):
    e = make()
    e.listen()
    e.training.start()
    run = e.training.run
    wait(lambda: e.recordings and run.water >= 3 and len(e.training.valves.given) == run.water)
    e.training.stop()
    assert not e.training.running
    assert len(e.training.valves.given) == run.water == run.licks["a"]
    assert set(e.training.valves.given) == {("Dev1/ctr0", 10.0)}
    e.shutdown()
    whole = table(run.path)
    assert [r["event"] for r in whole[:2]] == ["start", "settings"] and whole[-1]["event"] == "stop"
    assert json.loads(whole[1]["why"])["outputs"]["water_a"]["ms"] == 10.0
    assert sum(r["event"] == "give" for r in whole) == run.water
    base = e.recordings[0]["base"]
    part = table(tmp_path / "data" / f"{base}_training.csv")
    assert part and all(-0.2 <= float(r["time_s"]) <= 1.2 for r in part)
    assert "outside: lick a water a" in ach(tmp_path / "data" / f"{base}.ach")["pyris.training"].lower()


def test_the_times_in_the_file_are_those_of_the_recording(make, tmp_path):
    """The lick in the .lvd file is where the .csv file says."""
    from test_auxrec import read_lvd
    e = make()
    e.listen()
    e.training.start()
    wait(lambda: e.recordings)
    e.training.stop()
    base = e.recordings[0]["base"]
    _, data = read_lvd(tmp_path / "data" / f"{base}.lvd")
    rise = int(np.flatnonzero(data[:, 0] > 2)[0])
    licks = [rise + round(float(r["time_s"]) * 1000) for r in table(tmp_path / "data" / f"{base}_training.csv") if r["event"] == "lick"]
    assert licks and all(data[i, 1] > 2 and data[i - 2, 1] < 2 for i in licks if i >= 2)


def test_without_training_there_is_no_file(make, tmp_path):
    e = make()
    e.listen()
    wait(lambda: e.recordings)
    e.shutdown()
    assert not list((tmp_path / "data").glob("*training*")) and e.training.valves is None


def test_stop_closes_an_open_valve_at_once(make):
    e = make(valves={"water_a": {"line": "Dev1/ctr0", "longest_ms": 1000.0}})
    e.cfg["lick_training"]["outputs"]["water_a"]["ms"] = 900.0
    e.listen()
    e.training.start()
    valves = e.training.valves
    wait(lambda: valves.high("Dev1/ctr0"))
    e.training.stop()
    assert not valves.high("Dev1/ctr0")
    n = len(valves.given)
    time.sleep(0.3)
    assert len(valves.given) == n and not valves.give("Dev1/ctr0", 10.0)


def test_other_channels_end_the_training_with_whole_files(make):
    e = make(simulation={"first_s": 1e5})
    e.listen()
    e.training.start()
    run = e.training.run
    wait(lambda: run.water)
    e.use_channels([*e.cfg["channels"], {"name": "More", "input": "ai3"}], e.cfg["trigger"])
    assert e.listening and not e.training.running
    wait(lambda: any("The training is over (the recorder does not listen any more)" in t for _, _, t in e.log))
    e.training.start()
    wait(lambda: e.training.run.water)
    e.shutdown()
    assert table(run.path)[-1]["event"] == "stop" and not [t for _, level, t in e.log if level == "ERROR"]


@pytest.mark.parametrize("how", ["stop", "make_safe", "shutdown"])
def test_the_valves_close_with_the_recorder(make, how):
    e = make()
    e.cfg["lick_training"]["outputs"]["water_a"]["ms"] = 900.0
    e.listen()
    e.training.start()
    valves = e.training.valves
    wait(lambda: valves.high("Dev1/ctr0"))
    getattr(e, how)()
    wait(lambda: not e.training.running and not valves.high("Dev1/ctr0"), 0.6)


def test_a_fault_of_the_valves_ends_the_training_and_not_the_recording(make):
    e = make()
    e.listen()
    e.training.start()
    e.training.valves.failure = "the board does not answer"
    wait(lambda: not e.training.running)
    wait(lambda: e.recordings)
    assert e.recordings[0]["problems"] == [] and e.listening
    assert [t for _, level, t in e.log if level == "ERROR"] == ["The training was stopped: the board does not answer"]


def test_a_fault_in_the_rules_does_not_reach_the_recording(make):
    e = make()
    e.listen()
    e.training.start()
    e.training.run.task.feed = lambda block: 1 / 0
    wait(lambda: not e.training.running)
    wait(lambda: e.recordings)
    assert e.recordings[0]["problems"] == []


def test_the_reader_does_not_wait_for_a_valve(make):
    e = make()
    e.listen()
    e.training.start()
    inside, go_on = threading.Event(), threading.Event()
    e.training.valves._pulse = lambda line, ms: (inside.set(), go_on.wait(10))
    assert inside.wait(5)
    at = e.training._pos
    wait(lambda: e.training._pos > at + 300)
    go_on.set()


def test_a_disk_that_does_not_answer_loses_no_line(make, monkeypatch):
    e = make()
    e.listen()
    e.training.start()
    run, real = e.training.run, type(e.training.run.path).open
    broken = threading.Event()
    broken.set()

    def open_(self, mode="r", *a, **kw):
        if broken.is_set() and mode == "r+b":
            raise OSError("the network name is gone")
        return real(self, mode, *a, **kw)
    monkeypatch.setattr(type(run.path), "open", open_)
    wait(lambda: run.water >= 2 and any("tried again" in t for _, _, t in e.log))
    broken.clear()
    e.training.stop()
    e.shutdown()
    lines = table(run.path)
    assert [r["event"] for r in lines].count("start") == 1 and sum(r["event"] == "give" for r in lines) == run.water


def test_the_last_water_flows_when_the_highest_number_is_reached(make):
    e = make(lick_training={"most_water": 2})
    e.listen()
    e.training.start()
    wait(lambda: not e.training.running)
    wait(lambda: len(e.training.valves.given) == 2)
    wait(lambda: any("highest number of rewards" in t for _, _, t in e.log))  # the end of the recording may be told after it
    time.sleep(0.4)
    assert len(e.training.valves.given) == 2


def test_by_hand(make):
    e = make()
    t = e.training
    t.give("water_a", times=3, every_s=0.05)  # to see whether the valve works, the recorder does not have to listen
    with pytest.raises(RuntimeError, match="already"):
        t.give("water_a")
    wait(lambda: not t.by_hand)
    assert len(t.valves.given) == 3
    t.flush("water_a", 20.0)
    wait(lambda: t.valves.high("Dev1/ctr0"))
    e.listen()
    with pytest.raises(RuntimeError, match="being tested"):
        t.start()
    t.stop()
    assert not t.valves.high("Dev1/ctr0")
    with pytest.raises(ValueError, match="line is not entered"):
        t.give("puff")
    wait(lambda: not t.by_hand)
    t.start()
    t.give("water_a")
    assert [x.why for x in t.journal.events if x.what == "give"][-1] == "by hand"
    with pytest.raises(ValueError, match="not used"):
        t.give("puff")


def test_a_line_belongs_to_one_part_of_the_program(make):
    e = make(valves={"water_a": {"line": "Dev1/port0/line2", "longest_ms": 1000.0}})
    e.cfg["pulse_out"]["start_in"] = "/Dev1/PFI0"
    e.stim.set_lines("tms", "aux", trigger="Dev1/port0/line2")
    assert "is the line of TMS" in " ".join(e.training.problems())
    e.stim.set_lines("tms", "aux", trigger="Dev1/port0/line5")
    assert e.training.problems() == []
    e.listen()
    wait(lambda: e.stim.high is False)
    e.stim.use("tms", True)
    e.stim.arm("tms")
    assert "TMS is armed on port0 of the same board" in " ".join(e.training.problems())
    e.training.set_line("water_a", "Dev1/ctr0")
    assert e.training.problems() == []


def test_a_line_is_kept_for_the_setup_and_checked(make, tmp_path):
    import yaml
    e = make()
    e.training.set_line("puff", " Dev1/ctr1 ")
    with pytest.raises(ValueError, match="is the line of Water A"):
        e.training.set_line("puff", "/dev1/ctr0")
    kept = yaml.safe_load((tmp_path / "settings.yaml").read_text())["valves"]
    assert kept["puff"]["line"] == "Dev1/ctr1" and kept["water_a"]["line"] == "Dev1/ctr0"
    with pytest.raises(ValueError, match="is not a line such as"):
        e.training.set_line("puff", "Dev1/ao0")


def test_a_real_recorder_never_trains_with_simulated_valves(make):
    e = make()
    e.cfg["_simulate"] = False
    e.simulated = False
    assert "only simulated" in " ".join(e.training.problems())


def test_setups_name_no_line():
    from pyris import rigs
    from pyris.engine.config import load_config
    found = [name for name, rig in rigs.rigs().items() if rig.engine == "auxrec"]
    assert found
    for name in found:
        cfg = load_config(rigs.rigs()[name].path)
        assert all(not o["line"] for o in cfg.get("valves", {}).values()), name


# ------------------------------------------------------------------ the driver of the real board, with a stand-in for its package
class FakeTask:
    made: list = []

    def __init__(self):
        self.calls, self.lines, self.written = [], [], []
        self.done = True
        FakeTask.made.append(self)
        self.do_channels = types.SimpleNamespace(add_do_chan=lambda line, **_: self.lines.append(line))
        self.co_channels = types.SimpleNamespace(add_co_pulse_chan_time=lambda line, **_: self.lines.append(line), all=types.SimpleNamespace(co_pulse_high_time=0))
        self.timing = types.SimpleNamespace(cfg_samp_clk_timing=lambda rate, sample_mode, samps_per_chan: self.calls.append(("clock", rate, samps_per_chan)))

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def __getattr__(self, name):
        return lambda *a, **_: self.calls.append((name, *a))

    def write(self, values, auto_start):
        self.written.append((values, auto_start))

    def is_task_done(self):
        return self.done


@pytest.fixture
def ni(monkeypatch):
    FakeTask.made = []
    top, constants, system = types.ModuleType("nidaqmx"), types.ModuleType("nidaqmx.constants"), types.ModuleType("nidaqmx.system")
    top.Task = FakeTask
    for name in ("AcquisitionType", "Level", "LineGrouping", "TaskMode"):
        setattr(constants, name, types.SimpleNamespace(FINITE=1, LOW=0, CHAN_PER_LINE=1, TASK_COMMIT="commit", TASK_VERIFY="verify"))
    system.Device = lambda name: types.SimpleNamespace(product_type="PCIe-6323")
    for name, module in (("nidaqmx", top), ("nidaqmx.constants", constants), ("nidaqmx.system", system)):
        monkeypatch.setitem(sys.modules, name, module)
    from pyris.drivers.valves import ni as driver
    watched = []
    monkeypatch.setattr(driver.LastResort, "watch", lambda self, lines: watched.append(copy.deepcopy(lines)))
    cfg = copy.deepcopy(AUXREC)
    cfg["hardware"]["valves"] = "ni"
    valves, _, _ = drivers.connect(cfg, "valves")
    valves.watched = watched
    return valves


def test_the_board_times_the_opening(ni):
    ni.use(["Dev1/port0/line3", "Dev1/port0/line4", "Dev1/ctr0"])
    assert ni.watched == [(["Dev1/port0/line3", "Dev1/port0/line4"], ["Dev1/ctr0"])]
    port = next(t for t in FakeTask.made if len(t.lines) == 2)
    counter = [t for t in FakeTask.made if t.lines == ["Dev1/ctr0"]][-1]
    ni.give("Dev1/port0/line4", 20.0)
    samples, auto = port.written[-1]
    assert not auto and samples.shape == (2, 201) and samples[1, :200].all() and not samples[1, 200] and not samples[0].any()
    assert ("clock", 10000.0, 201) in port.calls and port.calls[-1] == ("start",)
    ni.give("Dev1/ctr0", 35.0)
    assert counter.co_channels.all.co_pulse_high_time == pytest.approx(0.035) and counter.calls[-1] == ("start",)


def test_the_real_board_all_lines_low_after_stop(ni):
    ni.use(["Dev1/port0/line3", "Dev1/ctr0"])
    before = len(FakeTask.made)
    ni.stop()
    low = FakeTask.made[before:]
    assert [(t.lines, t.written) for t in low] == [(["Dev1/port0/line3"], [(False, True)]), (["Dev1/ctr0"], [])]
    assert all(("close",) in t.calls for t in FakeTask.made)
    assert ni.give("Dev1/ctr0", 10.0) is False


def test_the_real_board_one_opening_of_port0_after_the_other_and_stop_does_not_wait(ni):
    ni.use(["Dev1/port0/line3", "Dev1/port0/line4"])
    port = next(t for t in FakeTask.made if len(t.lines) == 2)
    port.done = False
    got = []
    t = threading.Thread(target=lambda: got.append(ni.give("Dev1/port0/line4", 20.0)))
    t.start()
    time.sleep(0.05)
    assert t.is_alive()
    ni.stop()
    t.join(2)
    assert got == [False] and port.written == []


def test_simulated_valves_have_the_same_methods():
    assert drivers.load("valves", "simulated") is SimulatedValves
    assert set(drivers.drivers("valves")) == {"bpod", "harp", "labjack", "mcc", "microcontroller", "ni", "simulated"}
