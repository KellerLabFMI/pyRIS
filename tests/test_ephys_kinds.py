"""What is recorded on the page Electrophysiology: EEG, patch clamp, LFP or tetrodes, one of them or several at the same time."""

import copy
import json

import numpy as np
import pytest
from PySide6 import QtWidgets
from test_electrodes import make as make_engine, until  # noqa: F401
from test_ephys_page import start  # noqa: F401
from test_ephys_window import choose, make as make_window  # noqa: F401

from pyris.engine.config import SESSION_KEYS, load_config
from pyris.engine.ephys import detectors, host
from pyris.engine.ephys.settings import ELECTRODES


def test_what_each_setup_records_in_a_word():
    known = host.setups()
    assert {n: host.called(load_config(known[n].path)) for n in ("rig2-wf-1c eeg", "rig4-ephys", "xdaq-lfp")} == {
        "rig2-wf-1c eeg": "EEG", "rig4-ephys": "Patch clamp", "xdaq-lfp": "LFP"}
    cfg = copy.deepcopy(ELECTRODES)
    for ending, words in (("tetrode", "Tetrodes"), ("eeg", "EEG"), ("ECoG", "ECoG")):
        assert host.called({**cfg, "file_ending": ending}) == words
    assert "file_ending" in SESSION_KEYS


def test_the_same_board_records_tetrodes_from_the_next_recording_on(make_engine, tmp_path):
    e = make_engine(started_by="here", save_folders={"tetrode": str(tmp_path / "tetrodes")}, recorder={"pre_s": 0.1, "post_s": 0.1})
    e.listen()
    for ending, folder in (("LFP", "raw"), ("tetrode", "tetrodes")):
        e.apply({"file_ending": ending})  # while it listens
        until(lambda: e.latest(0.2, 100, [0])[2] > 0.3 * e.rate)  # what is kept from before the start is there
        e.record()
        until(lambda: e.state == "recording")
        with pytest.raises(ValueError, match="A recording is running"):
            e.apply({"file_ending": "EEG"})
        e.end_recording()
        until(lambda: len(e.recordings) == (1 if ending == "LFP" else 2) and e.state == "live")
        base = e.recordings[-1]["base"]
        assert e.recordings[-1]["problems"] == [] and {p.suffix for p in (tmp_path / folder).glob(f"{base}_{ending}.*")} == {".dat", ".npy", ".oebin"}
        about = json.loads(next((tmp_path / "records").rglob(f"{base}_{ending}_ephys.json")).read_text(encoding="utf-8"))
        assert about["stack_id"] == e.recordings[-1]["stack_id"] and about["samples"] > 0
    assert not list((tmp_path / "raw").glob("*tetrode*")) and e.listening


def test_a_button_for_each_board_and_where_the_others_are(start):  # noqa: F811
    w = start(ephys={"rig2-wf-1c eeg": "imaging", "rig4-ephys": "aux", "xdaq-lfp": "imaging"})
    page, (eeg, lfp) = w.ephys, w.guests
    assert [b.text() for b in page.rows[0].buttons.values()] == ["EEG", "Patch clamp", "LFP"]
    assert [b.isEnabled() for b in page.rows[0].buttons.values()] == [True, False, True]
    assert "On the Aux computer: control it there" in page.rows[0].buttons["rig4-ephys"].toolTip()
    w.show_page("Ephys")
    page.rows[0].buttons["xdaq-lfp"].click()
    assert page.stack.currentWidget() is lfp and lfp.isVisible() and not eeg.isVisible() and eeg.engine.listening
    choose(lfp.recorder, "file_ending", "EEG")
    assert "records that already" in lfp.problem_text() and lfp.cfg["file_ending"] == "LFP" == lfp.recorder.inputs["file_ending"].currentData()
    choose(lfp.recorder, "file_ending", "tetrode")
    assert lfp.cfg["file_ending"] == "tetrode" and lfp.engine.source == "tetrode" and not lfp.detectors.tetrodes_btn.isHidden()
    for row in page.rows:
        assert [b.text() for b in row.buttons.values()] == ["EEG", "Patch clamp", "Tetrodes"]
    assert any("Tetrodes" in w.starter.itemText(i) for i in range(w.starter.count())) and "Tetrodes" in lfp.who.itemText(0)
    w.until(lambda: lfp.host_state._label.text().startswith("Tetrodes: "))
    page.show_boards()
    assert "Tetrodes" in [x.text() for x in page.boards.findChildren(QtWidgets.QLabel)]


def test_images_eeg_patch_clamp_and_lfp_in_one_recording(start, tmp_path):  # noqa: F811
    w = start(ephys={"rig2-wf-1c eeg": "imaging", "rig4-ephys": "imaging", "xdaq-lfp": "imaging"})
    for g in w.guests:
        g._change({"recorder": {**g.cfg["recorder"], "pre_s": 0.2, "post_s": 0.2}})
    w.duration.setValue(1.5)
    w._record(asked=True)
    w.until(lambda: all(g.engine.state == "recording" for g in w.guests))
    assert not w.guests[0].recorder.inputs["file_ending"].isEnabled() or w.guests[0]._tick() is None
    w.until(lambda: w.engine.state == "idle" and all(g.engine.recordings for g in w.guests))
    assert [(g.engine.recordings[-1]["base"], g.engine.recordings[-1]["status"]) for g in w.guests] == [("S1-T1", "Saved")] * 3
    names = {p.name for p in (tmp_path / "raw").iterdir()}
    assert {"S1-T1_ch525.wid", "S1-T1_ch610.wid", "S1-T1_EEG.dat", "S1-T1_patch.dat", "S1-T1_LFP.dat"} <= names and w.problem_text() == ""
    for ending in ("EEG", "patch", "LFP"):
        t = np.load(tmp_path / "raw" / f"S1-T1_{ending}.npy")
        assert np.allclose(np.diff(t), 1 / round(1 / np.median(np.diff(t))), rtol=1e-6) and t[-1] - t[0] > 1.5


def test_the_four_electrodes_of_a_tetrode_are_chosen_in_the_window(make_window, monkeypatch):  # noqa: F811
    w = make_window(ELECTRODES, file_ending="tetrode", hardware={"electrodes": "simulated", "lines": "none"})
    d = w.detectors
    assert not d.tetrodes_btn.isHidden() and not d.rows()
    d.tetrodes_btn.click()
    rows = w.cfg["event_detectors"]
    n = len([c for c in w.cfg["channels"] if c["name"].startswith("CH")])
    assert len(rows) == n // 4 and rows[1]["channel"] == "CH5, CH6, CH7, CH8" and {r["kind"] for r in rows} == {"spikes"}
    assert d.table.item(1, 1).text() == "CH5 to CH8" and rows[1]["name"] == "Tetrode 2"
    d.tetrodes_btn.click()  # none twice
    assert len(w.cfg["event_detectors"]) == n // 4
    w.until(lambda: len(w.engine.now.get("detectors", ())) == n // 4)

    def change(key, value):
        choose(d.fields, key, value)
        w.until(lambda: d.fields.inputs["channel"].currentData() is not None)
    d.table.selectRow(0)
    box = d.fields.inputs["channel"]
    assert box.currentText() == "CH1 to CH4 (tetrode)"
    monkeypatch.setattr(QtWidgets.QInputDialog, "getText", lambda *a, **k: ("CH1,CH3 , CH5,CH7", True))
    change("channel", "others")
    w.until(lambda: d.table.item(0, 1).text() == "CH1, CH3, CH5, CH7")
    assert w.cfg["event_detectors"][0]["channel"] == "CH1, CH3, CH5, CH7" and d.fields.inputs["channel"].currentText() == "CH1, CH3, CH5, CH7"
    monkeypatch.setattr(QtWidgets.QInputDialog, "getText", lambda *a, **k: ("", False))
    change("channel", "others")
    assert w.cfg["event_detectors"][0]["channel"] == "CH1, CH3, CH5, CH7"
    change("kind", "band")
    w.until(lambda: "low_hz" in d.fields.inputs and "max_units" not in d.fields.inputs)
    assert w.cfg["event_detectors"][0]["channel"] == "CH1" and w.cfg["event_detectors"][0]["kind"] == "band"


def test_only_spikes_are_looked_for_on_several_channels_together():
    names = ["CH1", "CH2"]
    detectors.check_detector({"name": "A", "kind": "spikes", "channel": "CH1, CH2"}, names, 30000)
    with pytest.raises(ValueError, match="only for spikes"):
        detectors.check_detector({"name": "A", "kind": "crossing", "channel": "CH1, CH2"}, names, 30000)
