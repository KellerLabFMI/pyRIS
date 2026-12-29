"""Behaviour events (engine/events/): air puffs, water and events of the user that wait for a trigger. Simulated valves."""

import csv

import numpy as np
import pytest
from test_stim import Still, aux, equip, still, until  # noqa: F401  fixtures

from pyris.engine.config import load_config
from pyris.engine.events.settings import EVENT, words
from pyris.engine.triggers.settings import RECORDING, SCRIPT, TRACE

RATE = 1000.0
PUFF = "Dev1/ctr0"


def ready(e, key="puff", line=PUFF, ms=20.0, **t):
    """This event has a line and waits for the trace Perturbation."""
    v = e.events
    v.set_line(key, line)
    v.add(key)
    v.change(key, ms=ms)
    v.set_trigger(key, **{"starts": TRACE, "channel": "Perturbation", "stays_ms": 0, "gap_s": 0.1, **t})
    return v


def play(e, high, ups=(), block=5):
    """Perturbation is at 5 V for 20 ms from each of ups on."""
    names = [c["name"] for c in e.cfg["channels"]]
    v = np.zeros((len(high), len(names)))
    v[:, names.index("shutter")] = 5.0 * np.asarray(high)
    for i in ups:
        v[i:i + 20, names.index("Perturbation")] = 5.0
    for i in range(0, len(v), block):
        e.stim.feed(v[i:i + block, names.index("shutter")] > 2, RATE, v[i:i + block])
        e.events.feed(v[i:i + block], RATE, e.stim.recording_since)


def given(v, n):
    """Once n were given: (name, ms, s of the trigger)"""
    until(lambda: len(v.journal.given) >= n)
    return [(g.name, g.ms, None if g.trigger is None else round(g.trigger, 3)) for g in v.journal.given]


@pytest.fixture
def quiet(still):  # noqa: F811
    still.stim.disarm("opto")
    still.stim.listen()
    still.events.listen()
    play(still, np.zeros(10))
    yield still
    still.events.close()
    still.stim.close()


def test_a_puff_when_a_trace_goes_up_only_in_a_recording(quiet, tmp_path):
    v = ready(quiet)
    assert v.added() == ["puff"] and v.state("puff") == ("warning", "Not armed")
    v.arm("puff")
    play(quiet, np.zeros(1190), [100])
    play(quiet, np.ones(2000), [500, 550, 1500])
    assert given(v, 2) == [("Air puff", 20.0, 0.5), ("Air puff", 20.0, 1.5)] and v.valves.given == [(PUFF, 20.0)] * 2
    assert v.state("puff") == ("active", "Given 2 times, 1 left out")
    with pytest.raises(RuntimeError, match="Not while a recording"):
        v.change("puff", ms=30.0)
    rule = v.save_part(v.journal, tmp_path / "S1", 1100, 9000, 1200, RATE)
    assert rule == "Air puff: 20 ms when Perturbation goes above 2 V for 0 ms, not before 0 s, at least 0.1 s between two"
    got = list(csv.DictReader((tmp_path / "S1_events.csv").open(encoding="utf-8")))
    assert [(r["event"], r["line"], r["trigger_s"], r["started_by"]) for r in got] == [("Air puff", PUFF, "0.5000", "trigger"), ("Air puff", PUFF, "1.5000", "trigger")]
    assert all(float(r["time_s"]) >= float(r["trigger_s"]) for r in got)
    assert v.save_part(v.journal, tmp_path / "S2", 1200, 9000, 1700, RATE) and "0.0000" in (tmp_path / "S2_events.csv").read_text(encoding="utf-8")  # its own start trigger


def test_the_drop_between_two_files_does_not_end_the_recording(quiet):
    """Blocks that end while the start signal is low for 10 ms."""
    v = ready(quiet)
    v.arm("puff")
    told, feed = [], v.feed
    v.feed = lambda block, rate, since: (told.append(since), feed(block, rate, since))
    play(quiet, np.concatenate([np.ones(1000), np.zeros(10), np.ones(990)]), [500, 1002, 1500])
    assert set(told) == {10}, "one start for both files, and never none"
    assert given(v, 3) == [("Air puff", 20.0, 0.5), ("Air puff", 20.0, 1.002), ("Air puff", 20.0, 1.5)] and v.counts["puff"] == 3
    play(quiet, np.zeros(1500), [200, 1200])
    assert told[-1] is None and len(v.journal.given) == 3, "nothing after the end of the recording"
    play(quiet, np.ones(500), [100])
    assert told[-1] == 3510 and given(v, 4)[3] == ("Air puff", 20.0, 0.1), "a new recording"
    until(lambda: v.counts["puff"] == 1)


def test_water_at_fixed_times_and_a_puff_by_a_script(quiet, tmp_path):
    v = ready(quiet, "water_a", "Dev1/ctr1", 40.0, starts=RECORDING, after_s=0.5, gap_s=1.0, most=2)
    text = "def trigger(Perturbation, new):\n    return Perturbation[-new:].max() > 1\n"
    ready(quiet, starts=SCRIPT, script=text)
    v.arm("water_a")
    v.arm("puff")
    assert v.valves.lines == [PUFF, "Dev1/ctr1"]
    play(quiet, np.zeros(100))
    until(lambda: v.state("puff")[0] == "ok", 60)
    play(quiet, np.ones(4000), [2000])
    got = given(v, 3)
    assert sorted(x for x in got if x[0] == "Water A") == [("Water A", 40.0, 0.5), ("Water A", 40.0, 1.5)] and [x[0] for x in sorted(got)][0] == "Air puff"
    assert "at fixed times, first after 0.5 s, one every 1 s, 2 times" in v.save_part(v.journal, tmp_path / "S", 0, 4100, 100, RATE)
    assert (tmp_path / "S_trigger_puff.py").read_text(encoding="utf-8") == text


@pytest.mark.parametrize("change, word", [
    ({"line": ""}, "line is not set"), ({"ms": 0.0}, "how long it is open"), ({"ms": 5000.0}, "more than the 1000 ms allowed"), ({"channel": ""}, "Choose the trace"),
    ({"starts": RECORDING, "gap_s": 0.0}, "time between two"), ({"starts": "running"}, "cm for one volt")])
def test_what_is_missing_is_said(quiet, change, word):
    v = ready(quiet, **change)
    with pytest.raises(ValueError, match=word):
        v.arm("puff")
    assert not v.armed and v.state("puff")[0] == "warning"


def test_events_of_the_user_are_kept_for_the_setup(quiet, tmp_path):
    v = quiet.events
    key = v.create()
    assert v.added() == [key] and v.name(key) == "Event 1"
    v.edit(key, "Tail pinch", 300.0)
    v.set_line(key, "Dev1/ctr2")
    with pytest.raises(ValueError, match="already"):
        v.create("tail pinch")
    with pytest.raises(ValueError, match="is the line of Tail pinch"):
        v.set_line("puff", "Dev1/ctr2")
    with pytest.raises(ValueError, match="belongs to pyRIS"):
        v.remove("puff")
    ready(quiet, key, "Dev1/ctr2", 250.0)
    v.arm(key)
    play(quiet, np.zeros(1100))
    play(quiet, np.ones(1000), [500])
    assert given(v, 1) == [("Tail pinch", 250.0, 0.5)]
    assert load_settings(tmp_path)["own_events"][key] == {"name": "Tail pinch", "line": "Dev1/ctr2", "longest_ms": 300.0}
    play(quiet, np.zeros(1100))
    v.take_off(key)
    assert v.added() == [] and not v.armed and key in v.keys()
    v.remove(key)
    assert key not in v.keys() and v.create() == key and v.settings(key) == EVENT


def load_settings(tmp_path):
    import yaml
    return yaml.safe_load((tmp_path / "settings.yaml").read_text(encoding="utf-8"))


def test_a_line_belongs_to_one_part_of_the_program(quiet):
    s, v = quiet.stim, ready(quiet, line="Dev2/port0/line5")
    v.arm("puff")
    s.set_lines("tms", "aux", trigger="Dev2/port0/line1")
    s.add("tms")
    with pytest.raises(ValueError, match="on the clock of Air puff"):
        s.arm("tms")
    assert "used by Air puff" in " ".join(quiet.training._line_problems("puff"))
    v.disarm("puff")
    s.arm("tms")
    with pytest.raises(ValueError, match="TMS is armed on port0"):
        v.arm("puff")
    v.set_line("puff", "Dev2/port0/line1")
    with pytest.raises(ValueError, match="is the line of TMS"):
        v.arm("puff")
    v.set_line("puff", PUFF)
    v.arm("puff")


def test_by_hand_and_a_board_that_fails(quiet):
    v = ready(quiet)
    v.give("puff")
    until(lambda: v.valves.given == [(PUFF, 20.0)])
    v.arm("puff")
    play(quiet, np.zeros(1100))
    play(quiet, np.ones(500))
    v.give("puff")
    until(lambda: len(v.valves.given) == 2)
    v.valves.failure = "the board is gone"
    play(quiet, np.ones(500), [100])
    until(lambda: not v.armed)
    until(lambda: "the board is gone" in str(quiet.said))
    assert ("ERROR", "The behaviour events were stopped: the board is gone") in quiet.said


def test_stop_closes_all_and_other_channels_disarm(quiet):
    v = ready(quiet)
    v.arm("puff")
    v.stop()
    assert not v.armed and not v.looks and v.valves.give(PUFF, 5.0) is False
    v.arm("puff")
    quiet.cfg["channels"] = [c for c in quiet.cfg["channels"] if c["name"] != "Perturbation"]
    v.listen()
    assert not v.armed and "no trace Perturbation" in str(quiet.said)


def test_a_whole_recording(aux, tmp_path):  # noqa: F811
    e = aux(first_s=6.0, high_s=3.0)
    v = ready(e, level_v=0.5)
    v.arm("puff")
    until(lambda: e.recordings, 40)
    assert e.recordings[0]["status"] == "Saved"
    got = list(csv.DictReader(next((tmp_path / "data").rglob("*_events.csv")).open(encoding="utf-8")))
    assert len(got) == 1 and float(got[0]["trigger_s"]) == pytest.approx(0.5, abs=0.002) and 0 <= float(got[0]["time_s"]) - 0.5 < 0.1  # it halts 6.5 s after listening began
    assert "behaviour_events" in next((tmp_path / "data").rglob("*.ach")).read_text(encoding="utf-8")
    assert max(v.delays_ms["puff"]) < 100


def test_nothing_is_preset():
    cfg = load_config()
    assert "behaviour_events" not in cfg  # only an auxiliary recorder has them
    assert EVENT["ms"] == 0 and words({**EVENT, "ms": 5.0}).startswith("5 ms when ")
