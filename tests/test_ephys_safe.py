"""Nothing beside the raw data may cost raw data: each part of the ePhys engine fails once while it records."""

import copy
import json
import os
import signal
import threading
import time
from collections import deque

import numpy as np
import pytest
from test_electrodes import make, until  # noqa: F401

from pyris import rigs
from pyris.drivers.counted import WRAP, CountedBoard
from pyris.drivers.electrodes.simulated import SimulatedElectrodes
from pyris.drivers.lines.simulated import SimulatedLines
from pyris.engine.config import load_config
from pyris.engine.ephys import core, detectors, oefile
from pyris.engine.ephys.engine import EphysEngine
from pyris.engine.ephys.settings import ELECTRODES, EPHYS

FULL = OSError(28, "No space left on device")


@pytest.fixture
def taken(monkeypatch):
    """All samples that the simulated board gives."""
    read, blocks = SimulatedElectrodes.read, []

    def keep(self):
        blocks.append(read(self))
        return blocks[-1]
    monkeypatch.setattr(SimulatedElectrodes, "read", keep)
    return blocks


def same(tmp_path, taken, base="S1-T1", ending="LFP"):
    """The file has exactly the samples of the board, none left out and none twice."""
    r, given = oefile.read(tmp_path / "raw" / f"{base}_{ending}"), np.concatenate(taken)
    first = round(r["times"][0] * r["rate"])
    assert np.array_equal(r["data"], given[first:first + len(r["data"]), :r["data"].shape[1]]) and len(r["data"]) == len(r["times"])
    assert np.array_equal(np.rint(r["times"] * r["rate"]), first + np.arange(len(r["times"])))
    return len(r["data"])


def words(e):
    return [t for *_, t in e.log]


# ------------------------------------------------------------------ disk
@pytest.mark.parametrize("part", [0, 1000])
def test_a_full_disk_costs_nothing_once_there_is_space_again(make, tmp_path, taken, monkeypatch, part):  # noqa: F811
    put, full = oefile.GrowingFile._put, threading.Event()

    def may_fail(self, at, data):
        if not full.is_set():
            return put(self, at, data)
        put(self, at, data[:part])  # some of it was still written
        self._drop()
        raise FULL
    monkeypatch.setattr(oefile.GrowingFile, "_put", may_fail)
    e = make()
    e.listen()
    until(lambda: e.now.get("seconds", 0) > 0.5)
    full.set()
    until(lambda: any("The raw data cannot be written now: [Errno 28]" in t for t in words(e)))
    until(lambda: e.now.get("waiting_mb", 0) > 0.5)
    full.clear()
    until(lambda: e.recordings)
    e.stop()
    assert any("being written again, nothing was lost" in t for t in words(e))
    assert e.recordings[0]["problems"] == [] and e.recordings[0]["base"] == "S1-T1" and same(tmp_path, taken) == 112500


def test_a_folder_for_details_that_is_gone_costs_no_raw_data(make, tmp_path, taken):  # noqa: F811
    e = make()
    e.listen()
    (tmp_path / "records").rmdir()
    (tmp_path / "records").write_text("not a folder any more")
    until(lambda: e.recordings)
    e.stop()
    problems = " ".join(e.recordings[0]["problems"])
    assert same(tmp_path, taken) == 112500 and "events.csv could not be written" in problems and "beside the raw data" in problems
    assert (tmp_path / "raw" / "S1-T1_LFP_events.csv").read_text().startswith("sample,time_s")
    assert json.loads((tmp_path / "raw" / "S1-T1_LFP_ephys.json").read_text())["stack_id"] == 1


def test_closing_waits_for_a_slow_disk(make, tmp_path, taken, monkeypatch):  # noqa: F811
    put, slow = oefile.GrowingFile._put, threading.Event()

    def slowly(self, at, data):
        if slow.is_set():
            time.sleep(0.02)
        put(self, at, data)
    monkeypatch.setattr(oefile.GrowingFile, "_put", slowly)
    monkeypatch.setattr(core, "SLOW_S", 0.2)
    e = make()
    e.listen()
    slow.set()
    until(lambda: any("The disk is slower than the data" in t for t in words(e)))
    until(lambda: e.now.get("seconds", 0) > 0.7)
    monkeypatch.setattr(EphysEngine, "STUCK_S", 1.0)  # it takes longer than that altogether
    assert e.shutdown().failed == []
    assert e.recordings[0]["base"] == "S1-T1" and same(tmp_path, taken) > 30000


def test_a_server_that_needs_its_time_for_each_call_keeps_up(make, tmp_path, taken, monkeypatch):  # noqa: F811
    put, sizes = oefile.GrowingFile._put, []

    def far_away(self, at, data):
        time.sleep(0.03)
        sizes.append(len(data))
        put(self, at, data)
    monkeypatch.setattr(oefile.GrowingFile, "_put", far_away)
    e = make(recorder={"pre_s": 1.0})
    e.listen()
    until(lambda: e.recordings)
    seconds = same(tmp_path, taken) / 30000
    assert e.recordings[0]["problems"] == [] and seconds > 4
    # All its calls take less time than the recording. Each block alone would take 12 times as long. How much waits at a moment depends on the computer.
    assert 0.03 * len(sizes) < seconds and max(sizes) <= 2 * core.PART_BYTES, (len(sizes), seconds, max(sizes))


def test_several_sources_with_one_stack_id_in_the_same_folders(make, tmp_path):  # noqa: F811
    cell = copy.deepcopy(EPHYS)
    cell["simulation"].update(speed=1.0)
    both = [make(cfg=c, test_stack_id_folder=str(tmp_path / f"ids{k}")) for k, c in enumerate((load_config(rigs.rigs()["rig2-wf-1c eeg"].path), cell, None))]
    for e in both:
        e.listen()
    until(lambda: all(e.recordings for e in both))
    assert [e.recordings[0]["problems"] for e in both] == [[]] * 3 and {e.recordings[0]["base"] for e in both} == {"S1-T1"}
    raw, details = ({p.name for p in (tmp_path / f).glob("*")} for f in ("raw", "records/0"))
    assert raw == {f"S1-T1_{k}" for k in ("EEG.dat", "EEG.npy", "EEG.oebin", "DIs.npy", "DIt.npy", "patch.dat", "patch.npy", "patch.oebin",
                                          "LFP.dat", "LFP.npy", "LFP.oebin", "LFP_DIs.npy", "LFP_DIt.npy")}
    assert details == {f"S1-T1_{end}_{k}" for end in ("EEG", "patch", "LFP") for k in ("events.csv", "ephys.json")}


# ------------------------------------------------------------------ what looks at the signals
def test_an_error_in_a_detector_or_a_line_does_not_end_the_recording(make, tmp_path, taken, monkeypatch):  # noqa: F811
    bad = threading.Event()

    def fails(*_):
        if bad.is_set():
            raise ValueError("no such thing")
    feed, sync = detectors.Crossing.feed, SimulatedLines.sync
    monkeypatch.setattr(detectors.Crossing, "feed", lambda self, *a: fails() or feed(self, *a))
    monkeypatch.setattr(SimulatedLines, "sync", lambda self, *a: fails() or sync(self, *a))
    cfg = load_config(rigs.rigs()["rig2-wf-1c eeg"].path)
    cfg["event_detectors"] = [{"name": "Big", "kind": "crossing", "channel": "CH1", "on": True, "direction": "rising", "threshold": 100.0,
                               "unit": "signal", "stay_ms": 0.0, "timeout_ms": 1.0}]
    e = make(cfg=cfg)
    e.listen()
    until(lambda: e.now.get("seconds", 0) > 0.5)
    bad.set()
    until(lambda: e.recordings)
    problems = e.recordings[0]["problems"]
    assert e.listening and any(p.startswith("Big finds nothing any more") for p in problems) and any("the sync pulse cannot be given any more" in p for p in problems)
    assert same(tmp_path, taken, ending="EEG") > 112000


def test_a_start_trigger_that_cannot_be_read_any_more_does_not_end_the_recording(make, tmp_path, taken, monkeypatch):  # noqa: F811
    e = make(cfg=load_config(rigs.rigs()["rig2-wf-1c eeg"].path))
    e.listen()
    until(lambda: e.now.get("seconds", 0) > 0.5)

    def gone(self):
        raise RuntimeError("the board was removed")
    monkeypatch.setattr(SimulatedLines, "start_in", gone)
    until(lambda: any("The start trigger cannot be read any more: the board was removed. The recording goes on until Stop" in t for t in words(e)))
    until(lambda: e.now.get("seconds", 0) > 4)  # longer than the trigger was high
    e.stop()
    until(lambda: e.recordings)
    assert e.recordings[0]["base"] == "S1-T1" and same(tmp_path, taken, ending="EEG") > 4 * 30000


def test_a_headstage_without_a_signal_is_told(make, monkeypatch):  # noqa: F811
    read, out = SimulatedElectrodes.read, threading.Event()

    def cable(self):
        x = read(self)
        if out.is_set():
            x[:, self._amp] = 32767
        return x
    monkeypatch.setattr(SimulatedElectrodes, "read", cable)
    e = make()
    e.listen()
    until(lambda: e.now.get("seconds", 0) > 0.3)
    out.set()
    until(lambda: any("Headstage A1 gives no signal" in t for t in words(e)))
    out.clear()
    until(lambda: any("Headstage A1 gives a signal again, after " in t for t in words(e)))
    until(lambda: e.recordings)
    assert any("headstage A1 gives no signal" in p for p in e.recordings[0]["problems"]) and e.listening


# ------------------------------------------------------------------ the board, the process
def test_listening_goes_on_after_the_board_has_stopped_by_itself(make, tmp_path, monkeypatch):  # noqa: F811
    read, once = SimulatedElectrodes.read, deque(["the cable was moved"])

    def fails(self):
        if self.pos > 60000 and once:
            raise RuntimeError(once.pop())
        return read(self)
    monkeypatch.setattr(SimulatedElectrodes, "read", fails)
    monkeypatch.setattr(EphysEngine, "WAITS_S", (0.1, 0.1))
    e = make()
    e.listen()
    until(lambda: len(e.recordings) == 2)
    assert "ended before the start trigger went low: the cable was moved" in e.recordings[0]["problems"][0]
    assert e.listening and e.recordings[1]["base"] == "S1-T2" and e.recordings[1]["problems"] == []
    assert any("Listening again" in t for t in words(e))


def test_stop_ends_the_tries_to_listen_again(make, monkeypatch):  # noqa: F811
    monkeypatch.setattr(EphysEngine, "WAITS_S", (0.4,))
    e = make()
    e.listen()
    monkeypatch.setattr(SimulatedElectrodes, "read", lambda self: 1 / 0)
    until(lambda: not e.listening)
    monkeypatch.undo()
    e.stop()
    time.sleep(0.8)
    assert not e.listening and not any("Listening again" in t for t in words(e))


@pytest.mark.skipif(os.name == "nt", reason="there is no SIGKILL")
def test_the_files_are_completed_when_the_process_dies(make, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(EphysEngine, "WAITS_S", (0.1, 0.1))
    e = make(process=True)
    e.listen()
    until(lambda: e.now.get("seconds", 0) > 1.3 and e.current_name() == "S1-T1")
    os.kill(e._core.pid, signal.SIGKILL)
    until(lambda: e.recordings)
    assert e.recordings[0]["base"] == "S1-T1" and "the program that reads the board ended in the middle" in e.recordings[0]["problems"][0]
    r = oefile.read(tmp_path / "raw" / "S1-T1_LFP")
    assert 0 <= len(r["data"]) - len(r["times"]) <= 1200 and len(r["times"]) > 1.7 * 30000
    assert json.loads((tmp_path / "records/0/S1-T1_LFP_ephys.json").read_text())["samples"] == len(r["data"])
    until(lambda: e.listening)


def test_files_from_before_a_power_cut_can_be_read(make, tmp_path):  # noqa: F811
    (tmp_path / "raw").mkdir()
    channels = [{"name": "a", "units": "uV", "per_bit": 0.195}] * 2
    w = oefile.StreamWriter(tmp_path / "raw" / "ephys_20261224_100000_1", "LFP", 1000, channels, 0, "x", "x", 8)
    for _ in range(15):
        w.write(np.ones((100, 2), np.int16), np.zeros(100, np.uint16))
    base = tmp_path / "raw" / "ephys_20261224_100000_1_LFP"
    for f in tmp_path.joinpath("raw").iterdir():
        os.utime(f, (time.time() - 600,) * 2)
    assert len(oefile.read(base)["times"]) == 1000
    e = make()
    e.listen()
    assert any("ephys_20261224_100000_1_LFP.dat was not completed" in t for t in words(e))
    r = oefile.read(base)
    assert len(r["times"]) == len(r["data"]) == 1500


# ------------------------------------------------------------------ numbers of the samples
def test_the_board_counts_from_0_again_after_40_hours():
    b = CountedBoard(copy.deepcopy(ELECTRODES))
    b.begin(first=0)
    b._next = WRAP - 100  # as if it had counted so far
    x = np.arange(150, dtype=np.int16)[:, None]
    assert np.array_equal(b.in_order((np.arange(150) + WRAP - 100) % WRAP, x), x) and b.lost == 0
    b._next = WRAP - 100
    at = np.delete(np.arange(150) + WRAP - 100, slice(95, 105)) % WRAP  # ten are lost just there
    got = b.in_order(at, np.delete(x, slice(95, 105), axis=0))
    assert len(got) == 150 and b.lost == 10 and (got[95:105] == 94).all() and got[105] == 105
    with pytest.raises(RuntimeError, match="not in order"):
        b.in_order(np.arange(150), x)  # back


# ------------------------------------------------------------------ commands that come too late
def test_a_command_that_nobody_waits_for_any_more_is_not_done(make):  # noqa: F811
    e = make(started_by="here", simulation={"first_s": 1000.0})
    e.listen()
    until(lambda: e.now.get("pos", 0) > 5000)
    held, step = threading.Event(), core.Core.step
    try:
        core.Core.step = lambda self: (held.wait(), step(self))[1]  # a call to the board that does not come back
        time.sleep(0.2)
        with pytest.raises(RuntimeError, match="does not answer"):
            e._ask("record", True, within=0.3)
        until(lambda: any("stands still for" in t and "in <lambda>" not in t for t in words(e)), core.STILL_S + 5)
    finally:
        held.set()
        core.Core.step = step
    until(lambda: any("goes on" in t for t in words(e)))
    time.sleep(0.5)
    assert e.state == "live" and not e.recordings
    e._ask("record", True)  # one in time is done
    until(lambda: e.state == "recording")


def test_listening_that_began_too_late_is_ended_again(make, monkeypatch):  # noqa: F811
    e, start = make(), SimulatedElectrodes.start
    monkeypatch.setattr(EphysEngine, "LISTEN_S", 0.3)
    monkeypatch.setattr(SimulatedElectrodes, "start", lambda self: (time.sleep(1), start(self))[1])
    with pytest.raises(RuntimeError, match="does not answer"):
        e.listen()
    until(lambda: any("needed too long for a command (listen)" in t for t in words(e)))
    monkeypatch.setattr(SimulatedElectrodes, "start", start)
    monkeypatch.setattr(EphysEngine, "LISTEN_S", 60.0)
    e.listen()
    until(lambda: e.now.get("pos", 0) > 5000)


def test_what_the_window_shows_as_not_armed_gives_nothing(make, monkeypatch):  # noqa: F811
    e = make(started_by="here")
    e.listen()
    listen = EphysEngine._listen

    def cannot(self):
        raise RuntimeError("the cable is out")
    monkeypatch.setattr(EphysEngine, "_listen", cannot)  # the electrodes are ready for the current, but then the board does not start again
    e.stim.use("dbs", True)
    e.stim.change("dbs", sites=[{"electrode": "A1-7", "current_ua": 100.0, "train_on_s": 5.0}])
    with pytest.raises(RuntimeError, match="the cable is out"):
        e.stim.arm("dbs")
    monkeypatch.setattr(EphysEngine, "_listen", listen)
    assert not e.stim.armed
    e.stim.use("dbs", False)
    e.listen()
    e.record()
    until(lambda: e.now.get("seconds", 0) > 0.5)
    e.end_recording()
    until(lambda: e.recordings)
    assert not e.given and e.stim.given() == []
