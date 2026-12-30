"""Triggers from the traces of the auxiliary recorder (engine/triggers/) for the modules of the Stimulation page. Simulated devices."""

import csv
import threading
import time

import numpy as np
import pytest
from test_stim import Still, aux, still, until  # noqa: F401  fixtures

from pyris.engine.auxrec.settings import AUXREC
from pyris.engine.triggers import script
from pyris.engine.triggers.finders import make
from pyris.engine.triggers.link import Giver, Others, Taker, address
from pyris.engine.triggers.live import Hub
from pyris.engine.triggers.settings import RECORDING, SCRIPT, TRACE, TRIGGER, complete, needs, problems, words
from pyris.engine.triggers.watch import Watch

NAMES = ["shutter", "Running", "Lick"]
CFG = {"channels": [{"name": n} for n in NAMES], "events": AUXREC["events"]}
RATE = 1000.0


def trace(n, *highs, volts=5.0):
    """Column "Lick" is at these volts between the samples of highs."""
    v = np.zeros((n, 3))
    for a, b in highs:
        v[a:b, 2] = volts
    return v


def watched(t, v, start=0, block=50, **more):
    """The triggers that count, and the Watch."""
    out = []
    w = Watch(complete({"starts": TRACE, "channel": "Lick", "stays_ms": 0, "gap_s": 0.1, **t}), CFG, NAMES, RATE, threading.RLock(), lambda i, s: out.append((i, round(s, 3))), **more)
    for first in range(0, len(v), block):
        w.feed(v[first:first + block], first, start if start is not None and first >= start else None)
    return out, w


# ------------------------------------------------------------------ a trace
@pytest.mark.parametrize("block", [1, 7, 50, 5000])
def test_a_trace_gives_a_trigger_when_it_passes_a_level_and_stays(block):
    v = trace(5000, (1000, 1200), (2000, 2003), (3000, 3500))
    t = complete({"starts": TRACE, "channel": "Lick", "level_v": 2.0, "stays_ms": 5})

    def at(**change):
        f = make({**t, **change}, CFG, NAMES, RATE)
        return [i + k for i in range(0, len(v), block) for k in f.feed(v[i:i + block]).tolist()]
    above = at()
    assert len(above) == 2 and 1000 <= above[0] <= 1005 and 3000 <= above[1] <= 3005  # 3 ms are too short
    assert [round(i, -2) for i in at(goes="below")] == [1200, 3500]
    assert at(goes="between", level_v=4.0, to_v=6.0) == above and at(goes="between", level_v=1.0, to_v=4.0) == []


def test_not_before_not_too_often_and_not_too_soon():
    v = trace(9000, *((k, k + 50) for k in range(500, 9000, 500)))
    out, w = watched({"after_s": 1.0, "gap_s": 1.2, "most": 3}, v, start=1000)
    assert out == [(2000, 1.0), (3500, 2.5), (5000, 4.0)] and w.left_out == 4 and w.times == 3
    assert watched({}, v, start=None)[0] == []  # no recording
    refused = []
    w = Watch(complete({"starts": TRACE, "channel": "Lick", "stays_ms": 0, "gap_s": 0}), CFG, NAMES, RATE, threading.RLock(), lambda i, s: refused.append(i) or False)
    w.feed(v, 0, 0)
    assert len(refused) == 17 == w.left_out and w.times == 0  # nothing could be given: it does not count


def test_at_fixed_times():
    t = {"starts": RECORDING, "after_s": 0.5, "gap_s": 1 / 3, "most": 4}
    for block in (1, 50, 9000):
        assert [i for i, _ in watched(t, trace(9000), start=1000, block=block)[0]] == ([1500, 1833, 2167, 2500] if block < 9000 else [])
    out, _ = watched({**t, "most": 0}, trace(3000), start=0)
    assert len(out) == 8 and out[-1][0] == 2833


def test_what_is_missing_is_said():
    def why(**t):
        return " ".join(problems(complete(t), CFG))
    assert why() == "" and "Choose the trace" in why(starts=TRACE) and "no trace Lock" in why(starts=TRACE, channel="Lock")
    assert why(starts=TRACE, channel="Lick") == "" and "between which two levels" in why(starts=TRACE, channel="Lick", goes="between", level_v=5, to_v=5)
    assert "outside" in why(starts=TRACE, channel="Lick", level_v=float("nan")) and "Write the script" in why(starts=SCRIPT)
    assert "running signal is not known" in why(starts="running").replace("The input with the running signal", "running signal")
    assert needs(complete({})) == set() and "to_v" not in needs(complete({"starts": TRACE})) and "to_v" in needs(complete({"starts": TRACE, "goes": "between"}))
    assert words(complete({"starts": TRACE, "channel": "Lick"})) == "when Lick goes above 2 V for 5 ms, not before 0 s, at least 1 s between two"


# ------------------------------------------------------------------ a script
def test_names_and_descriptions_of_all_data():
    names = script.names_in_script(["Running", "Lick 1", "Lick-1", "2P", "class", "rate"])
    assert names == {"Running": "Running", "Lick_1": "Lick 1", "Lick_1_2": "Lick-1", "trace_2P": "2P", "class_2": "class", "rate_2": "rate"}
    data = script.data_of([{"name": "Lick 1", "description": "Left spout", "key": "[off, on]", "values": "[0 5]"}, {"name": "x"}])
    assert (data[0].name, data[0].trace, data[0].unit) == ("Lick_1", "Lick 1", "V") and data[0].what == "Left spout [off, on] at [0 5] V"
    assert {"time_s", "new", "rate", "recording", "given", "memory"} == {d.name for d in data if not d.trace}


@pytest.mark.parametrize("text, word", [
    ("", "Write the script"), ("def trigger(Lick:", "Line 1"), ("x = 1", "needs a function trigger"), ("def trigger(lick):\n  return True", "Did you mean Lick?"),
    ("def trigger(new):\n  return Lick[-new:].max() > 2", "Line 2: put Lick into the brackets"),
    ("def trigger(*all):\n  return True", "without *"), ("def trigger(Lick, more=3):\n  return True", "")])
def test_a_script_is_looked_at_before_it_runs(text, word):
    look = script.look_at(text, tuple(NAMES))
    assert word in " ".join(look.problems) and bool(look.problems) == bool(word)


def tried(text, v):
    """With the columns that it needs."""
    return script.tried(text, NAMES, RATE, v[:, script.needed(text, NAMES)], 50)


def test_the_example_can_be_used():
    assert script.look_at(script.TEMPLATE.format(trace="Lick"), tuple(NAMES)).problems == ()
    assert tried(script.TEMPLATE.format(trace="Lick"), trace(14000, (5000, 5100), (12000, 12100))) == [12049]


def test_a_script_has_all_data_and_a_memory():
    text = """SECONDS = 0.1
def trigger(Lick, time_s, new, rate, recording, given, memory):
    assert len(Lick) == len(time_s) <= 100 and rate == 1000 and new == 50 and recording
    memory["sum"] = memory.get("sum", 0) + Lick[-new:].sum() / 5
    return memory["sum"] >= 100 * (given + 1)
"""
    assert tried(text, trace(4000, (1000, 1060), (2000, 2100), (3000, 3100))) == [2049, 3049]


@pytest.mark.parametrize("text, word", [
    ("def trigger(Lick):\n    return Lick[-1] / 0 > nothing", "line 2: NameError"), ("def trigger(Lick):\n    return 'yes'", "True or False"),
    ("import nothing_like_this\ndef trigger(Lick):\n    return True", "line 1: ModuleNotFoundError"), ("SECONDS = 1e9\ndef trigger(Lick):\n    return True", "SECONDS")])
def test_errors_of_a_script_are_told_with_their_line(text, word):
    with pytest.raises(script.ScriptError, match=word):
        tried(text, trace(100))


def test_a_slow_script_gets_all_samples_at_once():
    """It has more new samples than it asked for: none is missing."""
    found, v = [], trace(3000, (500, 520))[:, 2:]
    s = script.Script("SECONDS = 0.1\ndef trigger(Lick, time_s, new):\n    return len(Lick) == len(time_s) == new == 3000 and Lick[-new:].max() > 2", NAMES, RATE, found.append, found.append)
    until(lambda: s.ready, 60)
    s.feed(v, 0, 0, 0)
    until(lambda: found)
    s.end()
    assert found == [2999]


def test_a_script_that_does_not_answer_is_ended(monkeypatch):
    monkeypatch.setattr(script, "LATE_S", 0.5)
    failed, began = [], time.monotonic()
    s = script.Script("def trigger(Lick):\n    while True: pass", NAMES, RATE, lambda i: None, failed.append)
    until(lambda: s.ready, 60)
    s.feed(trace(50)[:, 2:], 0, 0, 0)
    assert time.monotonic() - began < 60
    until(lambda: failed)
    assert "gave no answer" in failed[0] and not s.ready


# ------------------------------------------------------------------ modules of the Stimulation page
TMS = "Dev2/port0/line1"


def waiting(still, **t):  # noqa: F811
    """TMS waits for a trace, opto (an analog output) for the start of the recording. The samples begin with 0.1 s of no recording."""
    s = still.stim
    s.set_lines("tms", "aux", trigger=TMS)
    s.add("tms")
    s.change("tms", start_delay_s=0.0, trains=1, train_on_s=0.1, inter_hz=10.0, pulses_per_burst=1)
    s.set_trigger("tms", **{"starts": TRACE, "channel": "Lick", "stays_ms": 0, "gap_s": 0.5, **t})
    return s


def play(e, high, licks=(), block=5):
    names = [c["name"] for c in e.cfg["channels"]]
    v = np.zeros((len(high), len(names)))
    v[:, names.index("shutter")] = 5.0 * np.asarray(high)
    for i in licks:
        v[i:i + 20, names.index("Lick")] = 5.0
    for i in range(0, len(v), block):
        e.stim.feed(v[i:i + block, names.index("shutter")] > 2, RATE, v[i:i + block])


def with_lick(e):
    if "Lick" not in [c["name"] for c in e.cfg["channels"]]:
        e.cfg["channels"].append({"name": "Lick", "input": "ai30", "description": "Lick detector"})


def test_one_module_waits_for_a_trace_while_another_follows_the_start(still, tmp_path):  # noqa: F811
    with_lick(still)
    s = waiting(still)
    assert s.added() == ["opto", "tms"] and s.uses("tms") and s.edges("tms") == {} and s.shapes("tms")[0]["trigger"][0].tolist() == [0]
    s.arm("tms")
    assert s.armed == {"opto", "tms"} and s.looks and [p.module for p in s.board.plays] == ["opto"] and set(s.board.on_call) == {"tms"}
    play(still, np.zeros(300), licks=[100])
    assert s.board.fired == []  # no recording
    play(still, np.ones(3000), licks=[1000, 1200, 2000])
    run = s.run
    assert s.board.fired == ["tms", "tms"] and [round(x, 3) for _, x in run.fired["tms"]] == [1.0, 2.0]
    assert s.state("tms") == ("active", "Waits for its trigger: came 2 times, 1 left out") and "Runs" in s.state("opto")[1]
    ticks = [t / s.rate() for t, _ in run.fired["tms"]]
    assert all(0 <= t - at <= 0.006 for t, at in zip(ticks, (1.0, 2.0)))
    play(still, np.zeros(2500))
    s.file_saved(run.rises[0], tmp_path / "S1", RATE)
    got = [r for r in csv.DictReader((tmp_path / "S1_estim.csv").open(encoding="utf-8")) if r["module"] == "tms"]
    assert [round(float(r["event_s"]), 3) for r in got] == [1.0, 2.0] and "when Lick goes above 2 V" in run.settings["tms"]
    assert "came too soon" in str(still.said) and s.armed == {"opto", "tms"}


@pytest.fixture
def imaging(monkeypatch):
    """An engine with one ROI, offered as a window does it, and its Series."""
    from test_live_values import Fake, Given

    from pyris.engine.triggers.live import hub
    monkeypatch.setattr("pyris.engine.triggers.sources.of", Given)
    e = Fake(names=["ROI 1"], rows=[])
    hub.offer(e)
    hub._looked = 0.0
    hub.look()
    yield e, hub.own()[-1]
    hub.withdraw(e)


def test_the_mean_of_a_roi_starts_a_module(still, imaging):  # noqa: F811
    s = waiting(still)
    s.set_trigger("tms", channel="Imaging: ROI 1", level_v=100.0)
    assert s.trigger("tms")["unit"] == "counts" and not s.problems("tms")
    s.arm("tms")
    play(still, np.ones(1000))
    imaging[1].add([[50]])
    play(still, np.ones(100))
    assert not s.board.fired
    imaging[1].add([[150]], [time.perf_counter() - 0.02])
    play(still, np.ones(100))
    assert s.board.fired == ["tms"] and s.run.fired["tms"][0][1] == pytest.approx(1.1, abs=0.006)
    assert "Imaging: its values are" in s.precision("tms").after_event and "Imaging: ROI 1 goes above 100 counts" in s.run.settings["tms"]


def test_a_script_has_the_roi_beside_the_traces(still, imaging):  # noqa: F811
    from pyris.engine.triggers.script import data_of
    with_lick(still)
    s = waiting(still)
    data = {d.trace: d for d in data_of(s.traces())}
    assert data["Imaging: ROI 1"].name == "Imaging_ROI_1" and data["Imaging: ROI 1"].group == "Imaging" and data["Lick"].group == ""
    s.set_trigger("tms", starts=SCRIPT, script="def trigger(Imaging_ROI_1, Lick, new):\n    return Imaging_ROI_1[-1] > 100 and Lick[-new:].max() > 1\n")
    s.arm("tms")
    until(lambda: play(still, np.zeros(5)) or s.state("tms")[0] == "ok")
    imaging[1].add([[150]])
    play(still, np.ones(1000))
    time.sleep(0.3)
    assert not s.board.fired
    play(still, np.ones(1000), licks=[500])
    until(lambda: s.board.fired == ["tms"])
    s.abort()  # ends the process of the script


def test_two_parts_of_one_clock_cannot_both_follow_the_start_and_wait(still):  # noqa: F811
    with_lick(still)
    s = waiting(still)
    s.set_lines("dbs", "aux", trigger="Dev2/port0/line2")
    s.add("dbs")
    s.arm("tms")
    with pytest.raises(ValueError, match="have one clock"):
        s.arm("dbs")
    s.set_trigger("dbs", starts=TRACE, channel="Lick", goes="below", stays_ms=0)
    s.arm("dbs")  # both wait: the board plays the one whose trigger comes first
    play(still, np.ones(2000), licks=[1000])
    assert s.board.fired[0] == "tms"


def test_new_settings_disarm_and_a_long_train_is_refused(still):  # noqa: F811
    with_lick(still)
    s = waiting(still)
    s.arm("tms")
    s.set_trigger("tms", level_v=1.0)
    assert "tms" not in s.armed and s.trigger("tms")["level_v"] == 1.0
    with pytest.raises(ValueError, match="no setting colour"):
        s.set_trigger("tms", colour="red")
    s.change("tms", train_on_s=100.0)
    assert "60 s at most" in " ".join(s.problems("tms"))
    s.set_trigger("tms", starts=RECORDING)
    assert "60 s at most" not in " ".join(s.problems("tms"))


def test_modules_are_added_and_taken_off(still):  # noqa: F811
    s = still.stim
    assert s.added() == ["opto"] and "tms" in s.keys()
    s.add("tms")  # its line is on this computer
    assert s.added() == ["opto", "tms"] and s.uses("tms")
    s.take_off("opto")
    assert s.added() == ["tms"] and not s.armed and s.lines("opto")  # its line stays
    key = s.create("LED")
    assert s.added() == ["tms", key]
    s.remove(key)
    assert s.added() == ["tms"]
    play(still, np.ones(100))
    with pytest.raises(RuntimeError, match="Not while a recording"):
        s.add("opto")


def test_a_script_starts_a_module_in_a_real_recording(aux, tmp_path):  # noqa: F811
    e = aux(first_s=8.0, high_s=3.0)
    s = e.stim
    s.set_lines("tms", "aux", trigger=TMS)
    s.add("tms")
    s.change("tms", start_delay_s=0.0, trains=1, train_on_s=0.1, inter_hz=10.0, pulses_per_burst=1)
    text = "def trigger(time_s):\n    return time_s[-1] > 1\n"
    s.set_trigger("tms", starts=SCRIPT, script=text)
    s.arm("tms")
    until(lambda: s.state("tms")[0] == "ok", 60)
    until(lambda: list((tmp_path / "data").rglob("*_estim.csv")), 60)
    file = next((tmp_path / "data").rglob("*_estim.csv"))
    got = [r for r in csv.DictReader(file.open(encoding="utf-8")) if r["module"] == "tms"]
    assert len(got) == 1 and 1.0 <= float(got[0]["event_s"]) <= 1.06
    assert next((tmp_path / "data").rglob("*_trigger_tms.py")).read_text(encoding="utf-8") == text
    assert "by a script" in next((tmp_path / "data").rglob("*.ach")).read_text(encoding="utf-8")
    assert "Measured" in s.precision("tms").after_event


def test_a_script_that_fails_ends_alone(aux, tmp_path):  # noqa: F811
    e = aux(first_s=5.0, high_s=2.0)
    s = e.stim
    s.set_lines("tms", "aux", trigger=TMS)
    s.add("tms")
    s.set_trigger("tms", starts=SCRIPT, script="def trigger(time_s):\n    return 1 / 0\n")
    s.arm("tms")
    until(lambda: not s.armed, 60)
    assert "line 2: ZeroDivisionError" in str(e.log) and "no longer armed" in str(e.log)
    until(lambda: e.recordings, 60)
    assert e.recordings[0]["status"] == "Saved"


# ------------------------------------------------------------------ the recorder of another computer
def linked():
    begun, got = [], []
    giver = Giver(0)
    taker = Taker("127.0.0.1", giver.port, lambda: begun.append(1), lambda *block: got.append(block), hub=Hub())
    return giver, taker, begun, got


def test_traces_of_another_computer():
    giver, taker, begun, got = linked()
    try:
        giver.begin([{"name": "Lick", "description": "Left"}, {"name": "Running"}], RATE)
        until(lambda: begun)  # connected is told first, the names of the traces come after it
        assert taker.connected and [c["name"] for c in taker.channels] == ["Lick", "Running"] and taker.channels[0]["description"] == "Left" and giver.asked
        v = np.random.default_rng(1).normal(size=(500, 2))
        for i in range(0, 500, 5):
            giver.give(v[i:i + 5], i, 100 if i >= 100 else None)
        until(lambda: len(got) == 100)
        assert np.allclose(np.concatenate([b for b, _, _ in got]), v, atol=1e-6) and [first for _, first, _ in got] == list(range(0, 500, 5))
        assert got[0][2] is None and got[-1][2] == 100 and len(taker.latest(0.2)[1]) == 200
        until(lambda: taker.network_s > 0)
        assert taker.network_s < 0.05 and taker.since(500) < 5
        giver.begin([{"name": "Lick"}], RATE)
        until(lambda: len(begun) == 2)
        assert len(taker.channels) == 1
    finally:
        taker.close()
        giver.close()


def test_the_recorder_never_waits_for_the_network(monkeypatch):
    """A computer that takes nothing off the line is let go."""
    import socket
    giver = Giver(0)
    lazy = socket.create_connection(("127.0.0.1", giver.port))
    try:
        until(lambda: giver.asked)
        giver.begin([{"name": f"c{k}"} for k in range(16)], RATE)
        block, longest = np.zeros((50, 16)), 0.0
        for i in range(0, 5_000_000, 50):
            began = time.perf_counter()
            giver.give(block, i, None)
            longest = max(longest, time.perf_counter() - began)
            if not giver.asked:
                break
        assert not giver.asked and longest < 0.5
    finally:
        lazy.close()
        giver.close()


def test_address():
    assert address("pc", 5) == ("pc", 5) and address(" pc:77 ", 5) == ("pc", 77)


def test_a_module_waits_for_a_trace_of_another_computer(aux):  # noqa: F811
    """Two recorders with the same start trigger: the second one has the line, the first one the trace."""
    a, b = aux(first_s=6.0, high_s=12.0), aux(first_s=6.0, high_s=12.0)  # long: the second one starts its process later, and the trace rises every few seconds
    a.giver = Giver(0)
    a.giver.begin(a.cfg["channels"], a.rate)
    b.others = Others(f"127.0.0.1:{a.giver.port}", 1, b._link_begins, b._link_block, b._msg, Hub())
    until(lambda: b.link is not None and b.link.connected and a.giver.asked)
    s = b.stim
    assert [c["name"] for c in s.traces("link")] == [c["name"] for c in a.cfg["channels"]]
    s.set_lines("tms", "aux", trigger=TMS)
    s.add("tms")
    s.change("tms", start_delay_s=0.0, trains=1, train_on_s=0.1, inter_hz=10.0, pulses_per_burst=1)
    s.set_trigger("tms", starts=TRACE, source="link", channel="Perturbation", level_v=0.5, stays_ms=0, gap_s=0.1)
    s.arm("tms")
    until(lambda: b.recordings, 60)
    fired = s.delays_ms["tms"]
    assert fired and s.board.fired == ["tms"] * len(fired) and 0 < min(fired) < 200


def test_defaults_are_complete():
    assert set(TRIGGER) == set(complete(None)) and complete({"level_v": 1})["level_v"] == 1
