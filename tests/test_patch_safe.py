"""Patch clamp when something fails: the command to the cell goes where it should be, and the recording goes on."""

import contextlib
import csv
import os
import signal
import time

import numpy as np
import pytest
from test_amplifier import make as with_amplifier  # noqa: F401
from test_ephys import make, until  # noqa: F401

from pyris.drivers.patch.simulated import SimulatedPatch
from pyris.engine.ephys import core, oefile
from pyris.engine.ephys.engine import EphysEngine
from pyris.engine.ephys.settings import EPHYS

PER_V = 400.0  # pA


def words(e):
    return [t for *_, t in e.log]


def holding(e, pa):
    e.apply({"command": {**e.cfg["command"], "holding_pa": float(pa)}})


def given(e, seconds=0.05):
    """What the board gives as the command now, in pA, from the samples."""
    until(lambda: e.now.get("pos", 0) > seconds * e.rate)
    k = [c["name"] for c in e.cfg["channels"]].index("Command")
    return e.latest(seconds)[1][:, k] * PER_V


def held(e, pa):
    """The command stays at this value: is it so within a second?"""
    until(lambda: len(x := given(e)) and np.abs(x - pa).max() < 5, 3)


@pytest.fixture
def boards(monkeypatch):
    """The simulated boards that were used, and what the command was set to."""
    all_, hold = [], SimulatedPatch.hold

    def keep(self, volts):
        if self not in all_:
            all_.append(self)
            self.set_to = []
        self.set_to.append(round(volts * PER_V, 6))
        hold(self, volts)
    monkeypatch.setattr(SimulatedPatch, "hold", keep)
    return all_


# ------------------------------------------------------------------ the command
def test_a_new_holding_value_counts_at_once_in_the_seal_test(make):  # noqa: F811
    e = make()
    e.listen()
    e.set_seal(True)
    until(lambda: e.now.get("sealing") and e.now.get("seal"))
    holding(e, 100)
    until(lambda: set(np.unique(np.rint(given(e, 0.4) / 10) * 10)) == {50.0, 100.0}, 3)  # its pulse is -50 pA
    e.apply({"seal": {**e.cfg["seal"], "pa": -30.0}})
    until(lambda: set(np.unique(np.rint(given(e, 0.4) / 10) * 10)) == {70.0, 100.0}, 3)
    with pytest.raises(ValueError, match="the limit is"):  # refused, and nothing has changed
        e.apply({"seal": {**e.cfg["seal"], "pa": 950.0}})
    assert e.cfg["seal"]["pa"] == -30 and e.now["sealing"]
    e.set_seal(False)
    held(e, 100)


def steps(e, **changes):
    e.apply({"protocol": {**e.cfg["protocol"], "first": 40.0, "increment": 0.0, "sweeps": 1, "before_ms": 100.0, "on_ms": 500.0, "after_ms": 100.0, **changes}})


def test_a_holding_value_that_is_changed_during_a_protocol_counts_after_it(make):  # noqa: F811
    e = make()
    steps(e)
    e.listen()
    e.start_protocol()
    until(lambda: e.now.get("protocol"))
    holding(e, 80)
    assert "The new holding value counts when the protocol is over." in words(e)
    until(lambda: not e.now["protocol"])
    held(e, 80)


def test_a_protocol_that_waits_for_the_recording_gets_the_new_holding_value(make):  # noqa: F811
    e = make()
    steps(e, start="recording", start_after_s=0.4)
    e.listen()
    e.start_protocol()
    until(lambda: e.now.get("armed"))
    steps(e, first=500.0)  # the next one: not that which waits
    holding(e, 80)
    until(lambda: e.now.get("protocol"))
    until(lambda: not e.now["protocol"])
    x = given(e, 0.75)
    assert 115 < x.max() < 125 and x.min() > 75
    assert e.last_protocol() is None or e.last_protocol()["settings"]["first"] == 40


def test_a_waveform_that_cannot_start_leaves_the_cell_at_its_holding_value(make, monkeypatch, boards):  # noqa: F811
    e = make()
    e.listen()
    holding(e, 100)
    e.set_seal(True)

    def fails(self, *_, **__):  # as the NI driver: the last waveform has ended, the output stays where it was
        self.held, self._wave = float(self._wave[0].min()), None
        raise RuntimeError("the output is in use")
    monkeypatch.setattr(SimulatedPatch, "play", fails)
    with pytest.raises(RuntimeError, match="the output is in use"):
        e.start_protocol()
    held(e, 100)
    until(lambda: not e.now["sealing"] and not e.now["protocol"])


@pytest.mark.parametrize("what", ["the seal test", "the protocol", "pulses of the closed loop"])
def test_a_waveform_that_the_board_gives_up_is_told_and_the_cell_held(make, monkeypatch, what):  # noqa: F811
    e = make()
    rule = {**e.cfg["closed_loop"]["rules"][0], "output": "Command", "width_ms": 500.0, "pulses": 1, "amplitude": 60.0}
    e.apply({"closed_loop": {**e.cfg["closed_loop"], "rules": [rule]}})
    e.listen()
    holding(e, 100)
    until(lambda: e.now.get("seconds", 0) > 0.2)
    {"the seal test": lambda: e.set_seal(True), "the protocol": e.start_protocol, "pulses of the closed loop": lambda: e.give(rule["name"])}[what]()

    def gives_up(self):
        if self._wave is None:
            return ""
        self.held, self._wave = 0.7, None
        return "its memory ran empty"
    monkeypatch.setattr(SimulatedPatch, "failed", gives_up)
    until(lambda: any("the board stopped the command: its memory ran empty" in t for t in words(e)))
    monkeypatch.undo()
    held(e, 100)
    until(lambda: e.recordings)
    assert e.recordings[0]["problems"] == [f"the {what} ended early, because the board stopped the command: its memory ran empty".replace("the the", "the")]


def test_pulses_of_a_rule_are_not_cut_by_its_next_ones(make, tmp_path):  # noqa: F811
    e = make()
    rule = {**e.cfg["closed_loop"]["rules"][0], "output": "Command", "width_ms": 10.0, "pulses": 10, "frequency_hz": 10.0, "amplitude": 60.0}
    e.apply({"closed_loop": {**e.cfg["closed_loop"], "rules": [rule]}})
    e.listen()
    until(lambda: e.now.get("seconds", 0) > 0.3)
    e.give(rule["name"])
    time.sleep(0.3)
    with pytest.raises(RuntimeError, match="the last pulses are still running"):
        e.give(rule["name"])
    time.sleep(0.7)
    e.give(rule["name"])
    time.sleep(0.25)
    steps(e, first=0.0)
    e.start_protocol()  # in place of the rule: what is still to come of its pulses does not come
    until(lambda: e.recordings)
    r = oefile.read(tmp_path / "raw" / "S1-T1_patch")
    high = r["data"][:, 2] * e.per_bit[2] * PER_V > 30
    with open(next(tmp_path.rglob("S1-T1_patch_estim.csv"))) as f:
        listed = list(csv.DictReader(f))
    assert len(listed) == np.count_nonzero(np.diff(high.astype(int)) == 1) and 12 <= len(listed) <= 14


def test_a_protocol_that_begins_with_the_recording_ends_with_it(make):  # noqa: F811
    e = make(started_by="here", simulation={**EPHYS["simulation"], "follows_s": 0.0})
    steps(e, start="recording", start_after_s=0.2, on_ms=3000.0)
    e.listen()
    holding(e, 20)
    e.start_protocol()
    e.record()
    until(lambda: e.now.get("protocol"))
    e.end_recording()
    until(lambda: not e.now["protocol"], 1)
    held(e, 20)
    assert "The protocol ended, because the recording ended." in words(e)
    steps(e, start="now", on_ms=1500.0)
    until(lambda: e.state != "recording")
    e.record()
    e.start_protocol()  # by hand: it does not depend on a recording
    until(lambda: e.now.get("protocol") and e.state == "recording")
    e.end_recording()
    until(lambda: e.state != "recording")
    assert e.now["protocol"]


# ------------------------------------------------------------------ the raw data
def test_an_error_at_the_command_does_not_end_the_recording(make, monkeypatch, tmp_path):  # noqa: F811
    e = make()
    e.listen()
    until(lambda: e.now.get("seconds", 0) > 0.3)
    e.set_seal(True)

    def fails(self, volts):
        raise RuntimeError("the output is in use")
    monkeypatch.setattr(SimulatedPatch, "hold", fails)
    monkeypatch.setattr(core.Core, "_feed_seal", lambda self, *_: 1 / 0)
    until(lambda: e.recordings)
    assert e.listening and e.recordings[0]["seconds"] > 3
    assert e.recordings[0]["problems"] == ["the command could not be set to its holding value, look at the amplifier: the output is in use"]


def test_the_samples_get_their_units_although_the_command_fails(with_amplifier, monkeypatch):  # noqa: F811
    e = with_amplifier()
    e.listen()
    e.set_seal(True)
    before = e.per_bit[1]

    def fails(self, *_):
        raise RuntimeError("the output is in use")
    monkeypatch.setattr(SimulatedPatch, "hold", fails)
    e.amplifier.device.turn(mode="voltage", gain=10.0)
    until(lambda: e.cfg["command"]["mode"] == "voltage")
    monkeypatch.undo()
    assert e.listening and e.per_bit[1] == pytest.approx(before / 10)
    assert any("could not be set to its holding value" in t for t in words(e)) and any("so the seal test ended" in t for t in words(e))


def test_listening_begins_again_with_the_cell_held(make, monkeypatch, boards):  # noqa: F811
    read, once = SimulatedPatch.read, ["the samples were not fetched in time"]

    def fails(self):
        if self.pos > 40000:
            with contextlib.suppress(IndexError):  # both boards read, each in its own thread: the first one takes it
                raise RuntimeError(once.pop())
        return read(self)
    e = make()
    e.listen()
    holding(e, 100)
    monkeypatch.setattr(SimulatedPatch, "read", fails)
    until(lambda: any("Listening again" in t for t in words(e)))
    held(e, 100)
    assert "ended before the start trigger went low: the samples were not fetched in time" in e.recordings[0]["problems"][0]
    first, second = boards
    assert set(first.set_to[first.set_to.index(100):]) == {100} and set(second.set_to) == {100}  # never 0 meanwhile
    e.stop()
    assert second.set_to[-1] == 0
    until(lambda: not e.listening)


def test_a_disk_that_stays_away_leaves_the_cell_held_and_says_so(make, monkeypatch, boards):  # noqa: F811
    e = make()
    e.listen()
    holding(e, 100)
    with monkeypatch.context() as m:
        m.setattr(core, "QUEUE_BYTES", -1)
        until(lambda: any("the disk does not keep up" in t for t in words(e)))
    assert not e.listening and boards[-1].set_to[-1] == 100
    assert any(t.endswith("The command to the cell stays at its holding value. Press Listen as soon as the disk works.") for t in words(e))
    e.listen()
    held(e, 100)
    assert 0 not in boards[-1].set_to[boards[-1].set_to.index(100):]


def test_after_errors_the_end_of_the_program_sets_the_command_to_0(make, monkeypatch, boards):  # noqa: F811
    e = make()
    e.listen()
    holding(e, 100)
    monkeypatch.setattr(EphysEngine, "WAITS_S", (0.05,))
    monkeypatch.setattr(SimulatedPatch, "read", lambda self: 1 / 0)
    until(lambda: any("The board does not come back" in t for t in words(e)))
    assert boards[-1].set_to[-1] == 100
    e.shutdown()
    assert boards[-1].set_to[-1] == 0


@pytest.mark.skipif(os.name == "nt", reason="there is no SIGKILL")
def test_listening_begins_again_after_the_process_has_died(make, monkeypatch):  # noqa: F811
    e = make(process=True)
    e.listen()
    holding(e, 100)
    until(lambda: e.now.get("seconds", 0) > 0.5)
    os.kill(e._core.pid, signal.SIGKILL)
    until(lambda: any("Listening again" in t for t in words(e)))
    held(e, 100)
    assert any("It is started again now" in t for t in words(e)) and e.recordings[0]["base"] == "S1-T1"
