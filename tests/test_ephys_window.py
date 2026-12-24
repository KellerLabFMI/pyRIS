"""The window of a setup for electrophysiology, with the simulated cell."""

import copy
import time

import pytest

from pyris.engine.ephys.engine import EphysEngine
from pyris.engine.ephys.settings import EPHYS


@pytest.fixture
def make(tmp_path, monkeypatch):
    from PySide6 import QtWidgets

    from pyris.gui.ephys.window import EphysWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setattr(EphysEngine, "PROCESS", False)
    windows = []

    def of(**changes):
        cfg = copy.deepcopy(EPHYS)
        cfg.update(save_folder=str(tmp_path / "raw"), records_folder=str(tmp_path / "records"), test_stack_id_folder=str(tmp_path / "ids"),
                   min_free_disk_gb=0, _path=str(tmp_path / "rig.yaml"), **changes)
        cfg["simulation"].update(first_s=1.0, high_s=2.0, period_s=30.0)
        w = EphysWindow(EphysEngine(cfg))
        windows.append(w)
        w.show()

        def until(done, seconds=15):
            end = time.monotonic() + seconds
            while not done():
                assert time.monotonic() < end, "took too long"
                app.processEvents()
                time.sleep(0.003)
        w.until = until
        w.until(lambda: w.engine.listening)
        return w
    yield of
    for w in windows:
        w._may_close = True
        w.close()
        w.deleteLater()
    app.processEvents()


def choose(fields, key, value):
    box = fields.inputs[key]
    box.setCurrentIndex(box.findData(value))
    box.activated.emit(box.currentIndex())


def test_it_listens_by_itself_and_follows_the_start_trigger(make):
    w = make()
    assert w.PAGES[0] == "ePhys" and w.rec_btn.isHidden()
    w.until(lambda: w.state_shown() == ("idle", "Listening, not saving"))
    w.until(lambda: w.state_shown() == ("active", "Recording") and w.rec_name.text() == "S1-T1")
    assert not w.cell.gains.isEnabled()
    w.until(lambda: w.table.rowCount() == 1)
    assert w.table.text(0, "name") == "S1-T1" and w.table.text(0, "status") == "Saved" and w.problem_text() == ""
    w._stop()
    w.until(lambda: w.state_shown() == ("idle", "Not listening"))


def test_seal_test_and_mode(make):
    w = make(started_by="here")
    w.cell.seal_btn.click()
    w.until(lambda: "MΩ" in w.cell.values["resistance"].text())
    assert w.cell.seal_btn.text() == "Seal test on" and w.cell.values["series"].text() == "–"
    choose(w.cell.mode, "mode", "voltage")
    assert "End the seal test" in w.problem_text() and w.cfg["command"]["mode"] == "current"
    assert w.cell.mode.inputs["mode"].currentData() == "current"  # the window shows what is in use
    w.cell.seal_btn.click()
    w.until(lambda: not w.engine.now.get("sealing"))
    choose(w.cell.mode, "mode", "voltage")
    assert w.cfg["command"]["mode"] == "voltage" and w.cell.value.inputs["first"].suffix() == " mV"
    w.cell.holding["voltage"].inputs["holding_mv"].setValue(-70)
    w.until(lambda: abs(w.engine.latest(0.01)[1][-1:, 0].sum() + 70) < 1)
    w.cell.seal_btn.click()
    w.until(lambda: "MΩ" in w.cell.values["series"].text())
    assert float(w.cell.values["series"].text().split()[0]) == pytest.approx(20, rel=0.2)
    assert float(w.cell.values["resistance"].text().split()[0]) == pytest.approx(140, rel=0.2)


def test_record_a_protocol_from_here(make):
    w = make(started_by="here")
    assert not w.rec_btn.isHidden() and w.rec_btn.text() == "Record"
    w.cell.value.inputs["increment"].setValue(20)
    w.cell.shape.inputs["sweeps"].setValue(2)
    choose(w.cell.when, "start", "recording")
    w.cell.when.inputs["start_after_s"].setValue(0.2)
    w.answers.tabs.setCurrentIndex(1)
    w.cell.run_btn.click()
    w.until(lambda: w.cell.run_words.text() == "Waits for the next recording")
    w.until(lambda: w.engine.latest(2)[0][:1].sum() < -1.2)  # the time before the start is there, too
    w.rec_btn.click()
    w.until(lambda: w.rec_btn.text() == "End recording")
    w.until(lambda: w.answers.words.text() == "Sweep 2 of 2")
    w.rec_btn.click()
    w.until(lambda: w.table.rowCount() == 1)
    assert w.table.text(0, "status") == "Saved" and w.rec_btn.text() == "Record" and w.problem_text() == ""


def test_a_value_beyond_the_limit_is_refused_and_told(make):
    w = make(started_by="here")
    w.cell.value.inputs["first"].setValue(1500)
    w.cell.run_btn.click()
    assert "the limit is 1000 pA" in w.problem_text() and not w.engine.now.get("protocol")


def test_detectors_and_rules_can_be_edited(make):
    w = make(started_by="here")
    d, r = w.detectors, w.rules
    d.add_btn.click()
    assert d.table.rowCount() == 3 and d.at == 2
    choose(d.fields, "kind", "phase")
    w.until(lambda: "phase_deg" in d.fields.inputs)
    assert w.cfg["event_detectors"][2]["kind"] == "phase" and "direction" not in w.cfg["event_detectors"][2]
    name = d.fields.inputs["name"]
    name.setText("Theta")
    name.editingFinished.emit()
    w.until(lambda: d.table.item(2, 0).text() == "Theta")
    r.add_btn.click()
    choose(r.fields, "detector", "Theta")
    w.until(lambda: r.fields.inputs["detector"].currentData() == "Theta")
    assert w.cfg["closed_loop"]["rules"][1]["detector"] == "Theta"
    d.table.selectRow(2)
    d.remove_btn.click()
    assert "there is no detector 'Theta'" in w.problem_text() and d.table.rowCount() == 3  # a rule needs it
    d.fields.inputs["name"].setText("Slow theta")
    d.fields.inputs["name"].editingFinished.emit()
    w.until(lambda: w.cfg["closed_loop"]["rules"][1]["detector"] == "Slow theta")  # the rule goes along
    r.fill(1)
    r.fields.inputs["on"].click()
    assert "both use the output Opto" in w.problem_text() and not w.cfg["closed_loop"]["rules"][1]["on"]
    r.on_btn.click()
    w.until(lambda: r.on_btn.text() == "Closed loop on")


def test_the_gain_is_kept_for_the_next_start(make, tmp_path):
    import yaml
    w = make(started_by="here")
    w.cell.gains.inputs["Vm"].setValue(10)
    kept = yaml.safe_load((tmp_path / "settings.yaml").read_text(encoding="utf-8"))["channels"]
    assert kept[0]["name"] == "Vm" and kept[0]["gain"] == 10 and w.cfg["channels"][0]["gain"] == 10


def test_channels_page(make, tmp_path):
    w = make(started_by="here")
    page = w.pages.widget(1)
    page.table.item(0, 3).setText("abc")
    page.apply()
    assert "abc is not a number" in page.msg.text()
    page.table.item(0, 3).setText("")
    page._add()
    page.table.item(8, 0).setText("Rotation")
    page.table.item(8, 1).setText("ai7")
    page.apply()
    assert "Restart the program" in page.msg.text()
    pending = w.cfg["_pending"]["channels"]
    assert pending[0]["per_volt"] is None and pending[8] == {"name": "Rotation", "input": "ai7", "units": "V", "per_volt": 1.0, "gain": 1.0}


def test_spikes_are_shown(make):
    w = make(started_by="here")
    w.engine.apply({"event_detectors": [{"name": "Cells", "kind": "spikes", "channel": "Vm", "on": True, "threshold": 5.0, "learn_s": 0.5,
                                         "learn_spikes": 30}], "closed_loop": {"on": False, "rules": []},
                    "command": {**w.cfg["command"], "holding_pa": 400.0}})
    w.answers.tabs.setCurrentIndex(2)
    w.until(lambda: "unit" in w.answers.words.text() and "learning" not in w.answers.words.text())
    assert w.answers.sorter.currentText() == "Cells"
    w.until(lambda: w.answers.left.getPlotItem().listDataItems())
    w.answers.learn_btn.click()
    w.until(lambda: "learning" in w.answers.words.text())
