"""Main and listener: the imaging starts a recording, a board for electrophysiology on the same computer, or one on the other computer; and a board that records alone."""

import csv
import json
import threading
import time

import numpy as np
import pytest
from test_electrical_recording import armed
from test_electrodes import make, until  # noqa: F401
from test_ephys_page import start  # noqa: F401

from pyris.engine import stackid
from pyris.engine.ephys import oefile
from pyris.engine.ephys.waiting import Waiting

RATE = 30000


def about(tmp_path, base, ending="LFP"):
    return json.loads(next((tmp_path / "records").rglob(f"{base}_{ending}_ephys.json")).read_text(encoding="utf-8"))


# ------------------------------------------------------------------ the engine
def test_a_recording_of_its_own_ends_where_the_start_trigger_rises(make, tmp_path, monkeypatch):  # noqa: F811
    e = make(simulation={"first_s": 2.0, "high_s": 1.0}, recorder={"pre_s": 0.2, "post_s": 0.1})
    monkeypatch.setattr(stackid, "take_next", lambda *_: 7)
    with pytest.raises(RuntimeError, match="Press Listen first"):
        e.record()
    e.listen()
    until(lambda: e.now.get("pos", 0) > 0.6 * RATE)
    e.record()
    until(lambda: e.state == "recording")
    assert e.alone and e.current_name() == "S1-T7"
    with pytest.raises(RuntimeError, match="is running"):
        e.record()
    until(lambda: e.current_name() == "S1-T1")  # now the one of the start trigger
    assert not e.alone
    until(lambda: len(e.recordings) == 2)
    assert {r["base"] for r in e.recordings} == {"S1-T7", "S1-T1"} and all(r["problems"] == [] for r in e.recordings)
    own, theirs = about(tmp_path, "S1-T7"), about(tmp_path, "S1-T1")
    assert theirs["first_sample"] + theirs["start_trigger_at_sample"] == 2 * RATE and theirs["samples"] == round(1.3 * RATE)
    assert own["first_sample"] + own["start_trigger_low_at_sample"] in (2 * RATE - 1, 2 * RATE)  # nothing between them is missing
    until(lambda: e.state == "live")
    e.record()  # and again, until it is ended here
    until(lambda: e.now.get("seconds", 0) > 0.3)
    e.end_recording()
    until(lambda: len(e.recordings) == 3)


@pytest.mark.parametrize("process", [False, True])
def test_a_recording_that_begins_before_the_start_trigger_belongs_to_it(make, tmp_path, process):  # noqa: F811
    e = armed(make(process, simulation={"first_s": 2.0, "high_s": 2.0}), transcranial=())
    e.listen()
    until(lambda: e.now.get("pos", 0) > 0.6 * RATE)
    e._ask("record", True, True)
    until(lambda: e.state == "recording")
    assert not e.alone and not any(running for _, _, running in e.stim.given())  # the stimulation waits for the start trigger
    until(lambda: e.recordings)
    told = e.now["starts"]
    e.stop()
    e.settle()
    assert [r["base"] for r in e.recordings] == ["S1-T1"] and e.recordings[0]["problems"] == []
    a, r = about(tmp_path, "S1-T1"), oefile.read(tmp_path / "raw" / "S1-T1_LFP")
    high = a["start_trigger_at_sample"]
    assert a["first_sample"] + high == 2 * RATE and a["samples"] - high == round(2.25 * RATE) and high > 0.6 * RATE
    trigger = json.loads((tmp_path / "raw" / "S1-T1_LFP.oebin").read_text(encoding="utf-8"))["start_trigger"]
    assert trigger == {"high_at_sample": high, "low_at_sample": high + 2 * RATE}
    with open(next((tmp_path / "records").rglob("S1-T1_LFP_estim.csv")), encoding="utf-8", newline="") as f:
        on = np.array([int(row["on_sample"]) for row in csv.DictReader(f)])
    late = on[[0, 65]] - [6000, 30000]  # its two trains count from the start trigger. How late the program began them depends on the computer, and is told
    assert len(on) == 130 and late.min() >= 0 and told["slowest_ms"] == pytest.approx(late.max() / 30)
    assert (r["data"][high + on, 6] * r["channels"][0]["bit_volts"] < -2500).all()


def test_the_start_trigger_that_does_not_come_is_told(make, tmp_path):  # noqa: F811
    e = make(simulation={"first_s": 1000.0})
    e.listen()
    until(lambda: e.now.get("pos", 0) > 0.6 * RATE)
    e._ask("record", True, True)
    until(lambda: e.now.get("seconds", 0) > 0.3)
    e._ask("record", False)
    until(lambda: e.recordings)
    assert "the start trigger did not come" in e.recordings[0]["problems"][0] and e.recordings[0]["seconds"] > 0.5


def test_it_waits_only_once_it_knows_the_last_recording():
    """Whoever starts a recording on the other computer before that would get no images: the page must not say yet that the imaging waits."""
    answers = threading.Event()
    w = Waiting(lambda: answers.wait(10) and {"stack_ids": [5], "recording": "S1-T5"})
    try:
        time.sleep(0.05)
        assert not w.ready
        answers.set()
        until(lambda: w.ready)
        assert w.take() is None
    finally:
        w.end()


def test_waiting_for_a_new_stack_id():
    told = [{"stack_ids": [5], "recording": "S1-T5"}]

    def read():
        if isinstance(told[0], Exception):
            raise told[0]
        return told[0]
    w = Waiting(read)
    try:
        until(lambda: w.ready)
        assert w.take() is None and w.error == ""  # what is there at first is an old one
        told[0] = RuntimeError("The folder cannot be reached")
        until(lambda: w.error == "The folder cannot be reached")
        told[0] = {"stack_ids": [6], "recording": "S1-T6"}
        until(lambda: w.error == "")
        until(lambda: w._number)
        assert w.take() == 6 and w.take() is None
        told[0] = {"stack_ids": [6, 7], "recording": "S1-T6"}  # its next file, or the imaging has written it anew
        time.sleep(0.3)
        assert w.take() is None
    finally:
        w.end()


# ------------------------------------------------------------------ the windows
def choose(w, name):
    box = w.starter
    i = box.findData(name)
    box.setCurrentIndex(i)
    box.activated.emit(i)


def listened(w):
    """Long enough for the time before the start."""
    w.until(lambda: all(g.engine.now.get("pos", 0) > 1.1 * RATE for g in w.guests))


def quick(w, seconds):
    (w.duration if hasattr(w, "duration") else w.acq.duration).setValue(seconds)
    w.engine.session["subject_id"] = "M1"


@pytest.mark.parametrize("kind", ["widefield", "twophoton"])
def test_the_eeg_starts_and_the_imaging_follows(start, tmp_path, kind):  # noqa: F811
    w = start(kind, {"rig2-wf-1c eeg": "imaging"})
    guest, = w.guests
    assert w.starter.isVisible() and w.starter.currentText() == "Main: Imaging, Listener: EEG" and guest.who.currentText() == w.starter.currentText()
    choose(w, "rig2-wf-1c eeg")
    assert w.cfg["started_by"] == "rig2-wf-1c eeg" and guest.who.currentText() == "Main: EEG, Listener: Imaging" and w.rec_btn.text() == "Record"
    quick(w, 1.5)
    w.until(w.rec_btn.isEnabled)
    listened(w)
    clicked = time.perf_counter()
    w.rec_btn.click()
    w.until(lambda: guest.engine.state == "recording")
    w.until(lambda: w.engine.state == "recording" and not w.starter.isEnabled() and not guest.who.isEnabled())
    w.until(lambda: w.engine.state == "idle")
    took = time.perf_counter() - clicked
    w.until(lambda: guest.engine.state == "live" and guest.engine.recordings)
    assert w.problem_text() == "" and [r["base"] for r in guest.engine.recordings] == ["S1-T1"] and guest.engine.recordings[0]["problems"] == []
    a = about(tmp_path, "S1-T1", "EEG")
    before, high = a["start_trigger_at_sample"], a["start_trigger_low_at_sample"] - a["start_trigger_at_sample"]
    assert before >= 0.5 * RATE and 1.4 < high / RATE < took + 0.5  # it ends with the imaging, however long a slow computer needs for that
    assert [p for p in (tmp_path / "raw").iterdir() if p.suffix in (".wid", ".bin")]


@pytest.mark.parametrize("kind", ["widefield", "twophoton"])
def test_only_the_eeg_while_live_goes_on(start, tmp_path, monkeypatch, kind):  # noqa: F811
    from pyris.gui.ephys import starter
    w = start(kind, {"rig2-wf-1c eeg": "imaging"})
    guest, = w.guests
    choose(w, "rig2-wf-1c eeg")
    for box in w.save_boxes.values():
        box.setChecked(False)
    w.until(lambda: w.rec_btn.isEnabled() and w.rec_btn.text() == "Record EEG only")
    listened(w)
    w.rec_btn.click()
    w.until(lambda: guest.engine.alone and w.rec_btn.text() == "End EEG recording" and guest.rec_btn.text() == "End recording")
    assert w.engine.state == "idle"
    w._live()
    w.until(lambda: w.engine.state == "live" and any(p.isVisible() for p in w.panels))
    w.stop_btn.click()  # only Live
    w.until(lambda: w.engine.state == "idle")
    assert guest.engine.alone
    asked = []
    monkeypatch.setattr(starter, "ask_to_end", lambda *a: asked.append(a[1]) or len(asked) > 1)
    w.stop_btn.click()
    assert asked == ["EEG is recording."] and guest.engine.alone
    w.stop_btn.click()
    w.until(lambda: guest.engine.recordings and guest.engine.state == "live")
    assert w.problem_text() == "" and guest.engine.recordings[0]["base"] == "S1-T1" and guest.engine.recordings[0]["problems"] == []
    assert not [p for p in (tmp_path / "raw").iterdir() if "EEG" not in p.name and "_DI" not in p.name]  # nothing of the imaging
    w.until(lambda: w.rec_btn.text() == "Record EEG only")
    w.save_boxes[next(iter(w.save_boxes))].setChecked(True)
    assert w.rec_btn.text() == "Record"


@pytest.mark.parametrize("kind", ["widefield", "twophoton"])
def test_the_eeg_on_the_other_computer_starts(start, tmp_path, kind):  # noqa: F811
    w = start(kind, {"rig2-wf-1c eeg": "aux"})
    file = w.engine._follower_file(w.cfg)
    stackid.write_current(file, "S1-T40", "rig2-wf-1c eeg", [40])
    choose(w, "rig2-wf-1c eeg")
    assert w.starter.currentText() == "Main: EEG on the auxiliary computer, Listener: Imaging" and w.rec_btn.text() == "Listen"
    quick(w, 1.5)
    w._live()
    w.until(lambda: w.engine.state == "live" and w.rec_btn.isEnabled())
    w.rec_btn.click()
    w.until(lambda: w.state_shown() == ("active", "Listener: waits until EEG starts") and not w.rec_btn.isEnabled())
    (tmp_path / "records").mkdir(exist_ok=True)
    (tmp_path / "records" / "S1-T41_EEG_events.csv").write_text("", encoding="utf-8")  # the other program may write into the same folder
    stackid.write_current(file, "S1-T41", "rig2-wf-1c eeg", [41])
    w.until(lambda: w.engine.state == "recording")
    stackid.write_current(file, "S1-T42", "rig2-wf-1c eeg", [42])
    w.until(lambda: "has started S1-T42, but the imaging was busy" in w.problem_text())
    w.until(lambda: w.engine.state == "idle" and w.state_shown() == ("active", "Listener: waits until EEG starts"))
    raw = {p.name.split("_")[0] for p in (tmp_path / "raw").iterdir()}
    assert raw == {"S1-T41"}
    w.stop_btn.click()
    w.until(lambda: not w.starter.busy and w.rec_btn.isEnabled() and w.starter.isEnabled())


@pytest.mark.parametrize("kind", ["widefield", "twophoton"])
def test_record_waits_for_a_board_that_is_connecting(start, monkeypatch, kind):  # noqa: F811
    w = start(kind, {"rig2-wf-1c eeg": "imaging"})
    guest, = w.guests
    quick(w, 1.0)
    w.until(w.rec_btn.isEnabled)
    assert guest.engine.listening  # and not before
    monkeypatch.setattr(guest.engine, "starting", True)
    w.until(lambda: not w.rec_btn.isEnabled())
    assert w.rec_btn.toolTip().startswith("EEG is connecting")
    monkeypatch.setattr(w.starter, "PATIENCE_S", 0.0)  # it takes too long: then without it
    w.until(w.rec_btn.isEnabled)
    assert w.rec_btn.toolTip() == w.RECORD_TIP


def test_a_board_that_is_not_open_cannot_start(start, monkeypatch):  # noqa: F811
    from pyris.engine.ephys import host
    monkeypatch.setattr(host, "why_not", lambda *_: "It is not checked with its devices yet.")
    w = start(ephys={"rig2-wf-1c eeg": "imaging"})
    choose(w, "rig2-wf-1c eeg")
    quick(w, 1.0)
    w.until(w.rec_btn.isEnabled)
    w.rec_btn.click()
    assert w.engine.state == "idle" and "rig2-wf-1c eeg is not open on this computer" in w.problem_text()
    w.cfg["started_by"] = "a setup that is gone"
    assert w.starter.name == ""


def test_the_choice_on_the_auxiliary_computer(start, tmp_path):  # noqa: F811
    w = start("auxrec", {"rig2-wf-1c eeg": "aux"})
    guest, = w.guests
    assert w.starter is None and guest.who.currentText() == "Main: Imaging, Listener: EEG" and guest.rec_btn.text() == "Record alone"
    guest.who.setCurrentIndex(1)
    guest.who.activated.emit(1)
    assert guest.cfg["started_by"] == "here"
    w.until(lambda: guest.engine.listening and guest.rec_btn.isEnabled() and guest.rec_btn.text() == "Record")
    w.until(lambda: not guest.trigger_state.isHidden() and guest.trigger_state.text() == "pyRIS start trigger in: low")  # of images that follow
    guest.rec_btn.click()
    w.until(lambda: guest.engine.now.get("seconds", 0) > 0.3 and guest.rec_btn.text() == "End recording")
    guest.rec_btn.click()
    w.until(lambda: guest.engine.recordings and guest.engine.state == "live")
    assert list((tmp_path / "records").rglob("*_EEG_ephys.json"))  # in the folder of the ephys setup: the auxiliary recorder has none for details
    guest.who.setCurrentIndex(0)
    guest.who.activated.emit(0)
    w.until(lambda: guest.engine.listening and guest.rec_btn.text() == "Record alone" and not guest.trigger_state.isHidden())
