"""Opto on the auxiliary computer as trials by chance: what is drawn, what the lines give, and what is written down."""

import numpy as np
import pytest

from pyris.engine.auxrec.pulse_out import PulseOut
from pyris.engine.stim.control import Play
from pyris.engine.stim.modules import MODULES
from pyris.engine.stim.opto import MISMATCH_S, SHARES, shared_out
from test_stim import aux, fed, rows, still, until, words  # noqa: F401

M, RATE = MODULES["opto"], 1e5
AO, DIO = {"trigger": "Dev1/ao3"}, {"trigger": "Dev1/port0/line8"}


def settings(**values):
    return {**M.defaults(), "when": "trials", "seed": 7, **values}


def test_trains_are_as_before():
    s = M.defaults()
    assert s["when"] == "trains" and not M.draws(s) and not M.forms(s) and not M.note(s) and M.words(s).startswith("when trains, start_delay_s 1.0, pulse_ms 5.0")
    assert list(M.edges(s, RATE)) == ["trigger"] and len(M.edges(s, RATE)["trigger"][0]) == 20 and "trials" not in M.words(s)
    assert M.needs(s, {}) == {"when", "start_delay_s", "pulse_ms", "pulses_per_burst", "intra_hz", "inter_hz", "train_on_s", "train_off_s", "trains"}
    assert not M.problems({"pulse_ms": 5}, {}, RATE)  # settings that were stored before there were trials


def test_whole_shares():
    assert shared_out(10, {"a": 1, "b": 1, "c": 1}) == {"a": 4, "b": 3, "c": 3} and shared_out(5, {"a": 0, "b": 2}) == {"a": 0, "b": 5}


def test_what_is_drawn():
    s = settings(trials=120, laser_percent=75, durations_s="0.5, 1", rates_hz="0 10 20", powers="20, 100", interval_s=4, interval_range_s=2)
    assert not M.problems(s, AO, RATE) and not M.refused(s, AO)
    plan = M.plan(s)
    laser, control = [t for t in plan if t.laser], [t for t in plan if not t.laser]
    assert (len(laser), len(control)) == (90, 30) and {t.power for t in control} == {100}
    for its in (laser, control):  # each value equally often
        for name, n in (("seconds", 2), ("hz", 3)):
            _, k = np.unique([getattr(t, name) for t in its], return_counts=True)
            assert len(k) == n and np.ptp(k) == 0
    assert sum(t.power == 20 for t in laser) == 45
    waits = [b.start_s - a.start_s - a.seconds for a, b in zip(plan, plan[1:])]
    assert plan[0].start_s == 1 and min(waits) >= 2 and max(waits) <= 6 and max(waits) - min(waits) > 3
    assert 10 < sum(a.laser != b.laser for a, b in zip(plan, plan[1:])) < 90  # mixed


def test_the_order_is_that_of_its_number():
    assert M.plan(settings()) == M.plan(settings()) != M.plan(settings(seed=8))
    new = settings(seed=0)
    assert M.draws(new) and M.plan({**new, "drawn_with": 7}) == M.plan(settings()) != M.plan({**new, "drawn_with": 9})
    assert "drawn_with 7" in M.words({**new, "drawn_with": 7}) and "durations_s 0.5 1," in M.words(settings(durations_s="0.5, 1"))


def test_the_lines_of_a_trial():
    s = settings(trials=40, laser_percent=50, durations_s="1", rates_hz="20", powers="50 100", share_alone=1, share_with=1, share_before=1, share_mismatch=1, lead_s=0.5)
    lines = {**AO, "mismatch": "Dev1/port0/line1", "control": "Dev1/port0/line2"}
    assert not M.problems(s, lines, RATE) and not M.refused(s, lines)
    e, plan = M.edges(s, RATE), M.plan(s)
    assert len(e["trigger"][0]) == len(e["control"][0]) == 15 * 20 or {len(e["trigger"][0]), len(e["control"][0])} <= {280, 300, 320}
    assert len(e["mismatch"][0]) == 30 and set(e["mismatch"][1] - e["mismatch"][0]) == {round(MISMATCH_S * RATE)}
    starts = set(e["mismatch"][0].tolist())
    for t in plan:
        on = round(t.start_s * RATE)
        assert (on in starts) == (t.kind in ("with", "mismatch")) and (on + 50000 in starts) == (t.kind == "before")
        assert (on in set(e["trigger"][0].tolist())) == t.laser and (on in set(e["control"][0].tolist())) == (not t.laser and t.kind != "mismatch")
    for on, off in e.values():
        assert (on[1:] >= off[:-1]).all()
    # the board gives each trial its volts
    form = M.forms(s)["trigger"]
    assert sum(n for n, *_ in form) == len(e["trigger"][0]) and {v for *_, v in form} == {2.5, 5.0}
    first = next(t for t in plan if t.laser)
    at = round(first.start_s * RATE)
    v = PulseOut.volts(Play("opto", "trigger", "Dev1/ao3", *e["trigger"], form), 2000, at - 100)
    assert not v[:100].any() and (v[100:600] == 5 * first.power / 100).all() and not v[600:].any()


def test_steady_light_and_only_mismatches_with_light():
    s = settings(trials=4, laser_percent=100, durations_s="2", rates_hz="0", share_alone=0, share_with=1)
    assert "pulse_ms" not in M.needs(s, {})
    e = M.edges(s, RATE)
    assert set(e) == {"trigger", "mismatch"} and (e["trigger"][1] - e["trigger"][0] == 200000).all() and (e["trigger"][0] == e["mismatch"][0]).all()


@pytest.mark.parametrize("change, word", [
    ({"durations_s": ""}, "duration"), ({"durations_s": "x"}, "not a number"), ({"powers": "120"}, "power"), ({"powers": "0"}, "power"), ({"rates_hz": "-1"}, "rate"),
    ({"interval_range_s": 10}, "range"), ({"share_alone": 0}, "share"), ({"laser_percent": 0}, "No trial"), ({"full_v": 11}, "10 V"),
    ({"rates_hz": "20 300"}, "too long"), ({"trials": 10000, "durations_s": "10"}, "pulses are possible"), ({"when": "never"}, "no light never")])
def test_what_cannot_be_given_is_refused(change, word):
    out = M.problems(settings(**change), DIO, RATE)
    assert out and word in " ".join(out)


def test_what_needs_other_lines_is_not_armed():
    assert "analog output" in M.refused(settings(powers="50 100"), DIO)[0] and not M.refused(settings(powers="50 100"), AO)
    assert "analog output" in M.refused(settings(full_v=3), DIO)[0] and not M.refused(settings(), DIO)
    assert "VR controller" in M.refused(settings(share_with=1), DIO)[0]
    assert "powers" not in M.needs(settings(), DIO) and "powers" in M.needs(settings(powers="50"), DIO) and "lead_s" not in M.needs(settings(), DIO)


def test_the_note_counts():
    assert M.note(settings()).startswith("50 trials with the laser, 50 with the control light (none without a line for it). The last one") and "drawn again" not in M.note(settings())
    text = M.note(settings(trials=40, share_with=1, share_before=1, share_mismatch=1, seed=0))
    assert "15 trials with the laser" not in text or "10 without light. 30 have a mismatch" in text
    assert "10 without light. 30 have a mismatch" in text and "drawn again after each recording" in text


# ------------------------------------------------------------------ on the auxiliary computer
def test_each_recording_has_trials_of_its_own(still, tmp_path):  # noqa: F811
    s = still.stim
    s.change("opto", when="trials", trials=20, durations_s="0.1", interval_s=1, interval_range_s=0.5)
    assert "drawn_with" not in s.cfg["stim"]["opto"]
    s.arm("opto")
    drawn = []
    for _ in range(2):
        shown = s.edges("opto")["trigger"][0]
        s.feed(np.ones(500, bool), 1000.0)
        run = s.run
        s.board.played = lambda: 10 ** 7
        assert np.array_equal(run.plays[0].on, shown) and f"drawn_with {s.settings('opto')['drawn_with']}" in run.settings["opto"]
        drawn.append(shown.tolist())
        s.feed(np.zeros(1200, bool), 1000.0)
    assert drawn[0] != drawn[1] and s.armed == {"opto"}


def test_trials_of_a_recording(aux, tmp_path):  # noqa: F811
    e = aux(first_s=2.0, high_s=2.0)
    s = e.stim
    s.use("opto", True)
    s.set_lines("opto", "aux", trigger="Dev2/ao3", control="Dev2/port0/line8", mismatch="Dev2/port0/line9")
    s.change("opto", when="trials", trials=4, start_delay_s=0.1, interval_s=0.2, interval_range_s=0.05, durations_s="0.1", powers="40", share_alone=0, share_with=1)
    s.arm("opto")
    until(lambda: e.recordings and list((tmp_path / "data").rglob("*_estim.csv")))
    got = [r for r in rows(next((tmp_path / "data").rglob("*_estim.csv"))) if r["module"] == "opto"]
    n = {k: sum(r["signal"] == k for r in got) for k in M.signals}
    assert n == {"trigger": 4, "control": 4, "mismatch": 4} and {r["volts"] for r in got if r["signal"] == "trigger"} == {"2"}
    assert {r["shape"] for r in got if r["signal"] == "control"} == {"ttl"}
    ach = next((tmp_path / "data").rglob("*.ach")).read_text(encoding="utf-8")
    assert "when trials" in ach and "drawn_with" in ach
    assert set(SHARES) <= set(s.settings("opto"))


def test_the_page_shows_what_counts(still):  # noqa: F811
    from PySide6 import QtWidgets

    from pyris.gui.stim_page import StimPage
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    still.stim._disarm("opto")
    p = StimPage(still)
    p.make()
    try:
        p.select("opto")
        v = p.views["opto"]
        assert v.boxes["trains"].isVisibleTo(v) and not v.boxes["trials"].isVisibleTo(v)
        v.boxes["when"].setCurrentIndex(1)
        v.boxes["when"].activated.emit(1)
        app.processEvents()
        assert not v.boxes["trains"].isVisibleTo(v) and v.boxes["trials"].isVisibleTo(v) and "50 with the control light" in v.note.text()
        assert v.boxes["seed"].text() == "New each time" and set(v.edits) == {"trigger", "control", "mismatch"}
    finally:
        p.deleteLater()
