"""Current through electrodes in a recording: arming, the start trigger, the list of the pulses, and all the ways in which it ends."""

import csv
import json
import os
import signal
import time

import numpy as np
import pytest
from test_electrodes import make, until  # noqa: F401

from pyris import drivers
from pyris.drivers.electrodes.simulated import SimulatedElectrodes
from pyris.engine.ephys import oefile
from pyris.engine.ephys.core import Core

DBS = {"electrode": "A1-7", "current_ua": 100.0, "phase_us": 100.0, "inter_hz": 130.0, "train_on_s": 0.5, "train_off_s": 0.3, "trains": 2,
       "start_delay_s": 0.2}
PAIR = {"electrode": "A1-20", "back": "A1-22", "current_ua": 40.0, "phase_us": 200.0, "gap_us": 100.0, "first": "positive", "inter_hz": 5.0,
        "pulses_per_burst": 3, "intra_hz": 100.0, "train_on_s": 1.0, "start_delay_s": 0.5}


def armed(e, dbs=(DBS,), transcranial=(PAIR,)):
    for key, sites in (("dbs", dbs), ("transcranial", transcranial)):
        if sites:
            e.stim.use(key, True)
            e.stim.change(key, sites=list(sites))
            e.stim.arm(key)
    return e


def listed(folder, name="S1-T1"):
    with open(folder / "records" / "0" / f"{name}_LFP_estim.csv", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


@pytest.mark.parametrize("process", [False, True])
def test_every_site_gets_its_pulses_and_the_others_go_on_recording(make, tmp_path, process):  # noqa: F811
    e = armed(make(process, simulation={"high_s": 2.0}))
    assert e.stim.state("dbs") == ("ok", "Armed") and not e.listening
    e.listen()
    until(lambda: e.state == "recording")
    assert e.stim.state("dbs") == ("active", "Runs with the recording")
    until(lambda: any(running for _, _, running in e.stim.given()))
    until(lambda: e.recordings)
    e.settle()
    assert e.recordings[0]["status"] == "Saved", e.recordings
    assert e.stim.given() == [(130, 130, False), (15, 15, False)] and e.stim.armed == {"dbs", "transcranial"}  # ready for the next one
    rows = listed(tmp_path)
    assert len(rows) == 145 and list(rows[0])[:4] == ["module", "signal", "line", "pulse"]
    dbs, pair = ([r for r in rows if r["module"] == m] for m in ("dbs", "transcranial"))
    assert (dbs[0]["line"], dbs[0]["current_ua"], dbs[0]["shape"]) == ("A1-7 against ground", "-100.0", "biphasic")
    assert (pair[0]["line"], pair[0]["current_ua"], pair[0]["signal"]) == ("A1-20 against A1-22", "40.0", "A1-20")
    on = np.array([int(r["on_sample"]) for r in dbs])
    assert set(np.diff(on[:65])) == set(np.diff(on[65:])) == {231} and abs(on[0] - 6000) <= 300 and abs(on[65] - 30000) <= 300
    on_pair = np.array([int(r["on_sample"]) for r in pair])
    assert (on_pair - on_pair[0]).tolist() == [6000 * b + 300 * k for b in range(5) for k in range(3)]
    assert {int(r["off_sample"]) - int(r["on_sample"]) for r in pair} == {15}
    r = oefile.read(tmp_path / "raw" / "S1-T1_LFP")
    first = round(0.5 * 30000)  # the start trigger in the file
    data = r["data"].astype(float) * r["channels"][0]["bit_volts"]
    assert (data[first + on, 6] < -2500).all() and (data[first + on + 3, 6] > 2500).all()  # negative first, then positive
    assert np.abs(data[first + on - 1, 6]).max() < 1000 and np.abs(data[first + on + 6, 6]).max() < 1000
    assert (data[first + on_pair, 19] > 700).all() and (data[first + on_pair, 21] < -700).all()  # the current comes back at the other one
    assert np.abs(data[:, 30]).max() < 1000
    about = json.loads((tmp_path / "records/0/S1-T1_LFP_ephys.json").read_text(encoding="utf-8"))
    assert [(s["module"], s["electrode"], s["back"], s["pulses_given"], s["pulses_planned"], s["period"]) for s in about["stimulation"]] == [
        ("dbs", "A1-7", "", 130, 130, 231), ("transcranial", "A1-20", "A1-22", 15, 15, 300)]
    assert about["settings"]["stim"]["dbs"]["sites"] == [DBS] and about["problems"] == []


def test_a_module_that_is_used_has_to_be_armed(make):  # noqa: F811
    e = make(started_by="here")
    s = e.stim
    assert s.keys() == ["dbs", "transcranial"] and s.state("dbs") == ("idle", "Not used")
    s.use("dbs", True)
    assert s.state("dbs") == ("warning", "Add an electrode or a pair.")
    s.change("dbs", sites=[{**DBS, "current_ua": 0}, {**DBS, "electrode": "A1-8", "phase_us": 60}])
    assert s.problems("dbs")[0] == "A1-7: Enter the current." and "A1-8: Length of a phase" in s.problems("dbs")[1]
    with pytest.raises(ValueError, match="DBS cannot be armed. A1-7: Enter"):
        s.arm("dbs")
    e.listen()
    with pytest.raises(RuntimeError, match="DBS is chosen on the Stimulation page, but not armed"):
        e.record()
    s.change("dbs", sites=[DBS])
    s.arm("dbs")
    assert e.listening  # it went on after a moment
    with pytest.raises(ValueError, match="Disarm it first"):
        e.apply({"stimulator": {**e.cfg["stimulator"], "limit_ua": 50}})
    s.use("transcranial", True)
    s.change("transcranial", sites=[{**PAIR, "electrode": "A1-6", "back": "A1-7"}])
    with pytest.raises(ValueError, match="The electrode A1-7 is used twice"):
        s.arm("transcranial")
    assert s.armed == {"dbs"}
    s.disarm("dbs")
    assert not s.armed and e.listening
    e.apply({"stimulator": {**e.cfg["stimulator"], "limit_ua": 50}})
    assert s.problems("dbs") == ["The current is 100 µA, the limit is 50 µA."]
    e.simulated = False
    e.cfg["stimulator"]["limit_nc"] = None
    assert "Enter the highest current" in s.problems("dbs")[0]
    e.simulated = True


def test_an_electrode_that_needs_too_much_voltage_is_refused(make):  # noqa: F811
    e = make(started_by="here")
    e.impedances = {"CH7": (2e5, -60.0), "CH20": (3e4, -60.0), "CH22": (3e4, -60.0)}
    s = e.stim
    s.use("dbs", True)
    s.change("dbs", sites=[DBS, PAIR])
    assert s.problems("dbs") == ["A1-7 needs about 20.9 V for 100 µA, the headstage has 7 V."]
    with pytest.raises(ValueError, match="A1-7 needs about 20.9 V"):
        s.arm("dbs")
    s.change("dbs", sites=[{**DBS, "current_ua": 30.0}, PAIR])
    assert s.problems("dbs") == []
    e.simulated = False
    e.cfg["stimulator"].update(limit_ua=100, limit_nc=20)
    del e.impedances["CH22"]
    assert s.problems("dbs") == ["Measure the impedances first: the one of A1-22 is not known."]  # also where the current goes back
    e.simulated = True


def test_stop_ends_what_is_armed(make):  # noqa: F811
    e = armed(make(started_by="here"), transcranial=())
    with pytest.raises(RuntimeError, match="Disarm it first"):
        e.start_impedances()
    e.listen()
    assert e.stim.armed
    e.stop()
    assert not e.stim.armed and e.stim.state("dbs") == ("warning", "Not armed")


def test_the_page_can_stop_the_current_and_the_recording_goes_on(make, tmp_path):  # noqa: F811
    e = armed(make(started_by="here"), [{**DBS, "train_on_s": 20.0, "trains": 1}], ())
    e.listen()
    e.record()
    until(lambda: e.stim.given() and e.stim.given()[0][0] > 20)
    with pytest.raises(RuntimeError, match="Not while a recording runs"):
        e.stim.change("dbs", sites=[])
    e.stim.abort()
    assert not e.stim.armed and e.state == "recording"
    until(lambda: not e.stim.given()[0][2])
    e.end_recording()
    until(lambda: e.recordings)
    problem = e.recordings[0]["problems"][-1]
    given = len(listed(tmp_path))
    assert problem == f"DBS A1-7: only {given} of 2596 pulses, because Stop was pressed" and 20 < given < 400


def test_the_current_ends_with_the_recording(make, tmp_path):  # noqa: F811
    e = armed(make(started_by="here"), [{**DBS, "train_on_s": 20.0, "trains": 1}], ())
    e.listen()
    for k in (1, 2):
        e.record()
        until(lambda: e.stim.given() and e.stim.given()[0][0] > 10 and e.stim.given()[0][2])
        e.end_recording()
        until(lambda: len(e.recordings) == k)
        assert "because the recording ended" in e.recordings[-1]["problems"][-1]
        assert e.stim.armed == {"dbs"}
    r = oefile.read(tmp_path / "raw" / "S1-T2_LFP")
    pulses = np.flatnonzero(r["data"][:, 6] * r["channels"][6]["bit_volts"] < -2500)
    rows, rise = listed(tmp_path, "S1-T2"), json.loads((tmp_path / "records/0/S1-T2_LFP_ephys.json").read_text(encoding="utf-8"))["start_trigger_at_sample"]
    pulses = pulses[pulses >= rise]  # what was before is the end of the first recording
    assert len(rows) <= len(pulses) / 3 <= len(rows) + 2  # those of the last block may be missing in the list
    assert len(r["data"]) - pulses[-1] > 0.2 * 30000  # nothing after the end, the file goes on for a quarter of a second


def test_a_stimulator_that_does_something_else_is_stopped(make, monkeypatch):  # noqa: F811
    halted, real = [], SimulatedElectrodes.halt

    def halt(self):
        halted.append(self.pos)
        real(self)
    monkeypatch.setattr(SimulatedElectrodes, "halt", halt)
    e = armed(make(started_by="here"), transcranial=())
    e.listen()
    monkeypatch.setattr(SimulatedElectrodes, "switch", lambda self, site, on: None)  # its triggers do nothing
    e.record()
    until(lambda: not e.stim.armed)
    assert halted and any("The stimulation was stopped: DBS A1-7: the stimulator did not start. Nothing is armed any more." in t for *_, t in e.log)
    assert e.state == "recording"
    e.end_recording()
    until(lambda: e.recordings)
    assert e.recordings[0]["problems"][-1] == "DBS A1-7: only 0 of 130 pulses, because DBS A1-7: the stimulator did not start"


def test_record_directly_after_listen(make, monkeypatch):  # noqa: F811
    """The wish to record is there before the first samples are. It is a whole recording all the same, with its stimulation."""
    e = armed(make(started_by="here"), transcranial=())
    step, samples = Core.step, []
    monkeypatch.setattr(Core, "step", lambda self: step(self) if samples else time.sleep(0.001))
    e.listen()
    e.record()
    samples.append("now")
    until(lambda: any(given for given, _, _ in e.stim.given()))
    e.end_recording()
    until(lambda: e.recordings)
    assert not any("already when listening started" in p or "no stimulation" in p for p in e.recordings[0]["problems"])


@pytest.mark.skipif(os.name == "nt", reason="there is no SIGKILL")
def test_the_board_is_opened_again_when_its_process_dies_while_armed(make):  # noqa: F811
    e = armed(make(process=True, started_by="here"), transcranial=())
    old = e._core.pid
    os.kill(old, signal.SIGKILL)
    until(lambda: e._core is not None and e._core.pid not in (None, old) and not e.starting)
    assert not e.stim.armed and not e.device_error
    assert any("opened again now, which ends any current" in t for *_, t in e.log)
    armed(e, transcranial=())
    assert e.stim.armed == {"dbs"}


def test_only_a_headstage_that_can_do_it_has_the_modules(make):  # noqa: F811
    assert not drivers.load("electrodes", "openephys").can_stimulate and drivers.load("electrodes", "xdaq").can_stimulate
    e = make(hardware={"electrodes": "openephys"})
    assert e.stim.keys() == [] and e.stim.not_armed() == []
