"""The window of a setup for electrophysiology, with the simulated cell and with simulated electrodes."""

import copy
import time

import numpy as np
import pytest
from PySide6 import QtCore, QtGui, QtTest, QtWidgets

from pyris.engine import helpers
from pyris.engine.ephys.detectors import DEFAULTS
from pyris.engine.ephys.engine import EphysEngine
from pyris.engine.ephys.settings import ELECTRODES, EPHYS


@pytest.fixture
def make(tmp_path, monkeypatch):
    from pyris.gui.ephys.window import EphysWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setattr(EphysEngine, "PROCESS", False)
    windows = []

    def of(defaults=EPHYS, **changes):
        cfg = copy.deepcopy(defaults)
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


def typed(box, text):
    """One click into a field, behind its text, and then the keys."""
    edit = box.lineEdit()
    QtTest.QTest.mouseClick(edit, QtCore.Qt.MouseButton.LeftButton, pos=QtCore.QPoint(edit.width() - 2, edit.height() // 2))
    QtTest.QTest.keyClicks(box, text)
    QtTest.QTest.keyClick(box, QtCore.Qt.Key.Key_Return)


def choose_text(box, text):
    box.setCurrentIndex(box.findText(text))
    box.activated.emit(box.currentIndex())


def test_a_closed_loop_keeps_the_cores_for_itself(make):
    """It answers without a recording too: the data viewer and the search for a reference image, in any program, then do not use all cores."""
    w = make()
    w.engine.set_loop(True)
    w.until(helpers.recording)
    w.engine.set_loop(False)
    w.until(lambda: not helpers.recording())


def test_an_amplifier_that_tells_its_settings(make):
    w = make(started_by="here", hardware={"patch": "simulated", "amplifier": "simulated", "manipulator": "none"})
    cell = w.source
    w.until(lambda: "Current clamp, Membrane Potential x1" in cell.told.text())
    assert not cell.gains.isEnabled() and cell.holding["current"].isVisibleTo(cell) and not cell.holding["voltage"].isVisibleTo(cell)
    choose(cell.mode, "mode", "voltage")  # with a simulated one the window takes the place of the hand
    w.until(lambda: "Voltage clamp, Membrane Current x1" in cell.told.text() and cell.holding["voltage"].isVisibleTo(cell))
    w.engine.amplifier.device.turn(gain=5.0)
    w.until(lambda: cell.gains.inputs["Im"].value() == 5.0)
    w.engine.amplifier.simulated = False
    w.until(lambda: not cell.mode.isEnabled())


def test_it_listens_by_itself_and_follows_the_start_trigger(make):
    w = make()
    assert w.PAGES[0] == "Ephys" and w.rec_btn.text() == "Record alone"
    w.until(lambda: w.state_shown() == ("idle", "Listening, not saving"))
    w.until(lambda: w.state_shown() == ("active", "Recording") and w.rec_name.text() == "S1-T1")
    assert not w.rec_btn.isEnabled()  # it ends with the start trigger
    w.until(lambda: not w.source.gains.isEnabled())
    w.until(lambda: w.table.rowCount() == 1)
    assert w.table.text(0, "name") == "S1-T1" and w.table.text(0, "status") == "Saved" and w.problem_text() == ""
    w._stop()
    w.until(lambda: w.state_shown() == ("idle", "Not listening"))


def test_seal_test_and_mode(make):
    w = make(started_by="here")
    w.source.seal_btn.click()
    w.until(lambda: "MΩ" in w.source.values["resistance"].text())
    assert w.source.seal_btn.text() == "Seal test on" and w.source.values["series"].text() == "–"
    choose(w.source.mode, "mode", "voltage")
    assert "End the seal test" in w.problem_text() and w.cfg["command"]["mode"] == "current"
    assert w.source.mode.inputs["mode"].currentData() == "current"  # the window shows what is in use
    w.source.seal_btn.click()
    w.until(lambda: not w.engine.now.get("sealing"))
    choose(w.source.mode, "mode", "voltage")
    assert w.cfg["command"]["mode"] == "voltage"
    w.show_page("Stim")
    w.until(lambda: w.stim_views["patch"].shape.inputs["first"].suffix() == " mV")
    w.nav.setCurrentRow(0)
    w.source.holding["voltage"].inputs["holding_mv"].setValue(-70)
    w.until(lambda: abs(w.engine.latest(0.01)[1][-1:, 0].sum() + 70) < 1)
    w.source.seal_btn.click()
    w.until(lambda: "MΩ" in w.source.values["series"].text())
    for name, right in (("series", 20), ("resistance", 140)):  # the first value can still hold the change of the voltage before it
        w.until(lambda: float(w.source.values[name].text().split()[0]) == pytest.approx(right, rel=0.2))


def test_record_a_protocol_from_here(make):
    w = make(started_by="here")
    assert not w.rec_btn.isHidden() and w.rec_btn.text() == "Record"
    view = w.stim_views["patch"]
    view.shape.inputs["increment"].setValue(20)
    view.shape.inputs["sweeps"].setValue(2)
    choose(view.when, "start", "recording")
    view.when.inputs["start_after_s"].setValue(0.2)
    w.answers.tabs.setCurrentIndex(1)
    w.source.run.button.click()
    w.until(lambda: w.source.run.words.text() == "Waits for the next recording")
    w.until(lambda: w.engine.latest(2)[0][:1].sum() < -1.2)  # the time before the start is there, too
    w.rec_btn.click()
    w.until(lambda: w.rec_btn.text() == "End recording")
    w.until(lambda: w.answers.words.text() == "Sweep 2 of 2")
    w.rec_btn.click()
    w.until(lambda: w.table.rowCount() == 1)
    assert w.table.text(0, "status") == "Saved" and w.rec_btn.text() == "Record" and w.problem_text() == ""


def test_a_value_beyond_the_limit_is_refused_and_told(make):
    w = make(started_by="here")
    w.stim_views["patch"].shape.inputs["first"].setValue(1500)
    assert "the limit is 1000 pA" in w.stim_views["patch"].words.text()
    w.source.run.button.click()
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
    w.source.gains.inputs["Vm"].setValue(10)
    kept = yaml.safe_load((tmp_path / "settings.yaml").read_text(encoding="utf-8"))["channels"]
    assert kept[0]["name"] == "Vm" and kept[0]["gain"] == 10 and w.cfg["channels"][0]["gain"] == 10


def test_channels_page(make, tmp_path):
    w = make(started_by="here")
    page = w.pages.widget(2)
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
    w.until(lambda: w.answers.units.table.rowCount())
    w.answers.learn_btn.click()
    w.until(lambda: "learning" in w.answers.words.text())


def test_what_comes_around_an_event(make):
    w = make(started_by="here")
    a, what = w.answers, w.answers.what
    a.tabs.setCurrentIndex(3)
    assert what.isVisibleTo(a) and not a.sorter.isVisibleTo(a)
    w.until(lambda: a.words.text() == "Waits for the event")
    assert [what.boxes[k].currentText() for k in ("event", "signal", "spikes")] == ["Perturbation starts", "Vm", "Action potential"]
    w.source.run.button.click()  # a protocol gives pulses, which are an event from now on
    w.until(lambda: what.boxes["event"].findText("Pulses: Patch clamp") >= 0)
    what.boxes["before_s"].setValue(0.05)
    what.boxes["after_s"].setValue(0.1)
    choose_text(what.boxes["event"], "Pulses: Patch clamp")
    choose_text(what.boxes["signal"], "Im")
    w.until(lambda: "time" in a.words.text())
    assert a.left.getPlotItem().getAxis("left").labelText == "Im (pA)" and w.cfg["display"]["around"]["event"] == "Pulses: Patch clamp"
    t, mean, _ = w.engine.around.mean()
    assert abs(mean[t > 0.01].mean() - mean[t < -0.01].mean()) > 10
    w.engine.stop()
    a.tabs.setCurrentIndex(0)
    assert what.isHidden()


# ------------------------------------------------------------------ electrodes
def test_electrodes_are_listened_to_and_recorded(make):
    w = make(ELECTRODES, hardware={**ELECTRODES["hardware"], "lines": "simulated"}, lines={**ELECTRODES["lines"], "sync": "Dev2/port0/line0"})
    assert [w.parts.tabText(k) for k in range(w.parts.count()) if w.parts.isTabVisible(k)] == ["Electrodes", "Impedances", "Events", "Closed loop", "Recordings"]
    w.until(lambda: w.source.found.text() == "A1: 32 electrodes" and w.source.sync.text() == "Sync pulse on Dev2/port0/line0")
    assert w.source.values["high_hz"].text() == "7,500 Hz"
    w.until(lambda: w.state_shown() == ("active", "Recording") and w.rec_name.text() == "S1-T1")
    w.until(lambda: not w.source.measure_btn.isEnabled() and w.trigger_state.text() == "pyRIS start trigger in: high")
    assert w.source.measure_words.text() == "At 1000 Hz, not while recording"
    w.until(lambda: w.answers.words.text().startswith("Of the last"))
    assert [len(s.rows) for s in w.signals.stacks.values()] == [32, 8]
    x, y = w.signals.stacks["uV"].curves[1].getData()  # CH2, CH7, CH12 and so on
    assert len(x) % 7 == 0 and np.median(y[:len(x) // 7]) == pytest.approx(-400, abs=200)
    w.until(lambda: w.table.rowCount() == 1)
    assert w.table.text(0, "status") == "Saved" and w.problem_text() == ""


def test_reference_and_impedances(make):
    w = make(ELECTRODES, started_by="here")
    choose(w.source.kind, "kind", "all")
    assert w.cfg["reference"] == "all" and w.source.some.isHidden()
    choose(w.source.kind, "kind", "some")
    names = w.source.some.inputs["names"]
    assert w.cfg["reference"] == "CH1, CH2, CH3" or w.cfg["reference"] == "CH1"
    names.setText("CH3, CH4")
    names.editingFinished.emit()
    assert w.cfg["reference"] == "CH3, CH4"
    names.setText("CH99")
    names.editingFinished.emit()
    assert "CH99 is not one of the electrodes" in w.problem_text() and w.cfg["reference"] == names.text() == "CH3, CH4"
    w.until(lambda: w.signals.words.text() == "Electrodes less the reference")
    w.until(lambda: w.source.measure_btn.isEnabled())
    w.source.measure_btn.click()
    w.until(lambda: w.source.table.item(7, 2).text() == "6.00 MΩ" and w.engine.listening)  # and it listens again
    assert [w.source.table.item(r, 0).text() for r in (0, 1, 2, 7)] == ["CH9", "CH10", "CH1", "CH6"]  # the simulated board has a shunt
    tab = w.part_names.index("Impedances")
    w.parts.setCurrentIndex(tab)
    assert w.source.table.isVisible() and not w.source.isVisible()
    w.engine.about = {**w.engine.about, "can_measure": False}  # a board that cannot measure them
    w.until(lambda: not w.parts.isTabVisible(tab))
    assert not w.source.table.isVisible() and "Connected: Simulated electrodes." in [text for *_, text in w.engine.log]


def test_table_of_the_impedances(make):
    """The names of electrodes with a shunt are red and at the top, those below the limit are green and come last."""
    w = make(ELECTRODES, started_by="here")
    p = w.source
    w.parts.setCurrentIndex(w.part_names.index("Impedances"))
    in_file = [c["name"] for c in w.cfg["channels"]]

    def green(column=0, sign=1) -> list[str]:
        """What is painted in green, not only what was asked for: a style sheet or a chosen row could hide it."""
        bar, out = p.table.verticalScrollBar(), []
        before = bar.value()
        for r in range(p.table.rowCount()):
            item = p.table.item(r, column)
            p.table.scrollToItem(item)
            picture = p.table.viewport().grab(p.table.visualItemRect(item)).toImage().convertToFormat(QtGui.QImage.Format.Format_RGB888)
            rgb = np.array(picture.constBits(), np.uint8).reshape(picture.height(), -1)[:, :3 * picture.width()].reshape(-1, 3).astype(int)
            ink = rgb[abs(rgb.mean(axis=1) - rgb[0].mean()) > 30]  # the letters: their edges can be coloured, the mean is not
            if len(ink) and sign * (ink[:, 1] - ink[:, 0]).mean() > 20:
                out.append(p.table.item(r, 0).text())
        bar.setValue(before)
        return out

    def red(column=0) -> list[str]:
        return green(column, sign=-1)

    def table() -> dict:
        """{electrode: its row}, in the order of the table."""
        return {p.table.item(r, 0).text(): [p.table.item(r, k).text() for k in (1, 2, 3, 4)] for r in range(p.table.rowCount())}

    def issue(name: str, column=0) -> str:
        return p.table.item(list(table()).index(name), column).toolTip()

    def measured(*kohm, shunts=()) -> None:
        w.engine.shunts, w.engine.impedances = list(shunts), {c["name"]: (1000.0 * k, -60.0) for c, k in zip(p.rows, kohm)}
        now = w.engine.impedances
        w.until(lambda: p._shown is now)
    electrodes = [f"CH{n}" for n in range(1, 33)]  # CH2 before CH10
    assert p.limit.text() == "None" and list(table()) == electrodes and issue("CH1") == "Not measured yet."
    measured(405, 258, 399.9, 400, 6000, 0.5)
    assert green() == [] and list(table()) == electrodes
    assert issue("CH1") == "No issue found. With an upper limit you see which impedances are too high." and issue("CH7") == "It could not be measured."
    assert issue("CH5") == "6.00 MΩ is as high as with nothing connected: look for a broken wire or a loose plug."
    typed(p.limit, "400")
    assert p.limit.text() == "400 kΩ" and green() == ["CH2", "CH3", "CH6"] and green(1) == green(2) == green(3) == []  # below it, and only the name
    # The others come first, also those that were not measured, and all the words of a row go with it.
    assert list(table()) == [name for name in electrodes if name not in green()] + green()
    assert table()["CH5"] == ["A1-5", "6.00 MΩ", "-60°", ""] and table()["CH6"] == ["A1-6", "0 kΩ", "-60°", ""] and table()["CH7"] == ["A1-7", "–", "–", ""]
    assert p.measure_words.text() == "At 1000 Hz, no shunts" and red() == []
    assert issue("CH1") == issue("CH1", 3) == "Too high: 405 kΩ, the upper limit is 400 kΩ." and issue("CH4").startswith("Too high: 400.0 kΩ")
    assert issue("CH5") == "Too high: 6.00 MΩ, the upper limit is 400 kΩ.\nThat is as high as with nothing connected: look for a broken wire or a loose plug."
    assert issue("CH2") == issue("CH2", 3) == ""  # a green one has no issue
    assert [c["name"] for c in w.cfg["channels"]] == in_file  # only in this table
    p.table.selectRow(1)
    assert green() == ["CH2", "CH3", "CH6"]
    p.limit.setValue(300)
    assert green() == ["CH2", "CH6"]
    p.table.scrollToBottom()
    measured(100, 500, 100)
    assert green() == ["CH1", "CH3"] and w.cfg["display"]["impedance_limit_kohm"] == 300
    assert list(table())[0] == "CH2" and p.table.rowAt(0) == 0  # and they are in sight
    # Shunts: red and above all others, never green, whatever the impedance is.
    many = [("CH20", name, 0.7) for name in ("CH21", "CH22", "CH23")] + [("CH20", "CH3", 0.56)]
    measured(100, 500, 100, *[200] * 29, shunts=[("CH11", "CH2", 0.987), ("CH10", "ground", 1.0), *many])
    assert red() == ["CH2", "CH3", "CH10", "CH11", "CH20", "CH21", "CH22", "CH23"] == list(table())[:8] and red(1) == red(4) == []
    assert green() == [name for name in electrodes if name not in red()] == list(table())[8:]
    assert table()["CH2"] == ["A1-2", "500 kΩ", "-60°", "CH11"] and [table()[f"CH{n}"][3] for n in (3, 10, 11, 20)] == ["CH20", "Ground", "CH2", "CH3, CH21 and 2 more"]
    why = "Look for moisture, solder or wires that touch."
    item = p.table.item(0, 0)  # the mouse rests on the first name
    at = p.table.visualItemRect(item).center()
    QtWidgets.QApplication.sendEvent(p.table.viewport(), QtGui.QHelpEvent(QtCore.QEvent.Type.ToolTip, at, p.table.viewport().mapToGlobal(at)))
    assert item.text() == "CH2" and QtWidgets.QToolTip.isVisible() and QtWidgets.QToolTip.text() == issue("CH2")
    assert issue("CH11") == issue("CH11", 4) == f"Shunted with CH2: 99 % of the voltage is at both, so their signals mix.\n{why}"
    assert issue("CH2") == f"Shunted with CH11: 99 % of the voltage is at both, so their signals mix.\n{why}\nToo high: 500 kΩ, the upper limit is 300 kΩ."
    assert issue("CH20") == f"Shunted with CH3, CH21, CH22, CH23: 56 to 70 % of the voltage is at both, so their signals mix.\n{why}"
    assert issue("CH10") == "Shunted with the ground or the reference: less than 100 Ω to it, so it records next to nothing." and issue("CH1") == ""
    assert p.measure_words.text() == "At 1000 Hz, 8 shunted"
    p.limit.setValue(0)
    assert green() == [] and list(table()) == red() + [name for name in electrodes if name not in red()]
    measured(*[100] * 32, shunts=[("CH1", name, 0.99) for name in electrodes[1:]])
    lines = issue("CH1").splitlines()
    assert len(lines) == 4 and max(map(len, lines)) <= 100 and lines[-1] == f"Check the contact of the ground first, then l{why[1:]}"
    measured(100, 500)
    assert red() == [] and list(table()) == electrodes and table()["CH2"][3] == "" and issue("CH2").startswith("No issue found.")
    again = make(ELECTRODES, started_by="here", display={**ELECTRODES["display"], "impedance_limit_kohm": 300})  # as the settings keep it
    assert again.source.limit.text() == "300 kΩ"


def test_without_an_output_there_are_no_rules(make):
    w = make(ELECTRODES, started_by="here")
    w.until(lambda: w.rules.state.text().startswith("No output yet. An electrode is one if"))
    assert not w.rules.add_btn.isEnabled()
    w.engine.stim.electrical = False  # as with the Open Ephys board
    w.until(lambda: w.rules.state.text() == "This setup has no output for pulses")
    w.detectors.add_btn.click()
    assert w.cfg["event_detectors"][0]["channel"] == "CH1"


def test_channels_page_of_electrodes(make):
    w = make(ELECTRODES, started_by="here")
    page = w.pages.widget(w.PAGES.index("Channels"))
    assert page.table.columnCount() == 4 and page.table.horizontalHeaderItem(3).text() == "Device" and page.boxes["trigger"].currentText() == "TTL1"
    page.table.item(0, 1).setText("ai0")
    page.apply()
    assert "'ai0' is no input" in page.msg.text()
    page.table.item(0, 1).setText("A1-1")
    page._remove()
    page.boxes["trigger"].setCurrentText("ADC2")
    page.apply()
    assert w.cfg["_pending"]["trigger"]["channel"] == "ADC2" and w.cfg["_pending"]["channels"][0] == {"name": "CH1", "input": "A1-1", "units": "uV"}


def test_the_stim_page_has_the_protocol_and_the_micromanipulator(make):
    w = make(started_by="here", hardware={"patch": "simulated", "manipulator": "simulated"})
    assert w.PAGES[:5] == ("Ephys", "Stim", "Channels", "Devices", "Settings")
    w.show_page("Stim")
    view = w.stim_views["patch"]
    w.until(lambda: view.run.button.isEnabled() and w.tip.state.text() == "Moved by the hand control")
    assert w.tip.isVisible() and len(view.plot.getPlotItem().listDataItems()) == 9
    view.run.button.click()
    w.until(lambda: view.run.words.text() == "Running" and w.stim.states["patch"].text() == "Runs")
    assert w.source.protocol.text() in view.words.text()
    view.run.button.click()
    w.until(lambda: w.stim.states["patch"].text() == "Used")
    w.stim.use_btns["patch"].click()  # not used any more
    w.until(lambda: not view.isEnabled())
    assert w.tip.isEnabled() and w.problem_text() == ""  # a pipette is placed before the experiment


def test_the_stim_page_has_dbs_and_transcranial_for_electrodes(make):
    w = make(ELECTRODES, started_by="here", hardware={"electrodes": "simulated", "lines": "simulated", "manipulator": "simulated"},
             recorder={"pre_s": 0.0, "post_s": 0.1, "longest_s": 0.0})
    w.show_page("Stim")
    s, view = w.engine.stim, w.stim_views["dbs"]
    assert list(w.stim.buttons) == ["dbs"] and w.tip.isVisible() and not view.isEnabled()
    w.stim._fill_menu()
    assert [(a.text(), a.isEnabled()) for a in w.stim.add_menu.actions() if a.text()] == [("Transcranial", True), ("Make my own\u2026", False)]
    w.stim.use_btns["dbs"].click()
    w.until(lambda: view.isEnabled() and view.arm.status.text() == "Add an electrode or a pair.")
    assert view.where.isHidden() and not view.remove_btn.isEnabled()
    view.add_btn.click()
    w.until(lambda: view.table.rowCount() == 1 and view.words.text() == "Enter the current.")
    view.numbers.inputs["current_ua"].setValue(100)
    w.until(lambda: "10 nC in each phase" in view.words.text() and len(view.shape.getPlotItem().listDataItems()) == 1)
    assert view.words.text().startswith("130 pulses, 129.9 Hz. 100 µA")
    view.add_btn.click()  # with the numbers of the one before
    w.until(lambda: view.table.rowCount() == 2 and view.at == 1)
    choose(view.where, "back", "A1-3")
    w.until(lambda: view.table.item(1, 1).text() == "A1-3")
    assert [view.table.item(1, c).text() for c in range(3)] == ["A1-2", "A1-3", "100 µA"] and len(view.shape.getPlotItem().listDataItems()) == 2
    view.numbers.inputs["pulses_per_burst"].setValue(3)
    view.numbers.inputs["inter_hz"].setValue(4)
    w.until(lambda: view.table.item(1, 3).text() == "3 at 50 Hz, 4 per s")
    assert "50 Hz in a burst, 4 bursts per second" in view.words.text() and view.numbers.inputs["intra_hz"].isEnabled()
    assert [r.name for r in view.rows] == ["DBS A1-1", "DBS A1-2"] and [len(r.on) for r in view.rows] == [130, 12]
    view.numbers.inputs["phase_us"].setValue(90)
    w.until(lambda: "only 66.7 or 100.0 µs" in view.words.text())
    view.arm.arm_btn.click()
    assert "DBS cannot be armed" in view.arm.status.text() and not s.armed
    view.numbers.inputs["phase_us"].setValue(100)
    w.until(lambda: view.arm.status.text().startswith("Not armed"))
    view.arm.arm_btn.click()
    w.until(lambda: w.stim.states["dbs"].text() == "Armed" and view.arm.status.text() == "Armed" and w.engine.listening)
    w.engine.record()
    w.until(lambda: view.table.item(0, 4).text() == "130 of 130" and view.table.item(1, 4).text() == "12 of 12")
    assert not view.form.isEnabled() and view.arm.stop_btn.isVisible()
    w.engine.end_recording()
    w.until(lambda: w.table.rowCount() == 1)
    w.until(lambda: view.form.isEnabled())
    view.remove_btn.click()
    w.until(lambda: view.table.rowCount() == 1)
    assert not s.armed and w.problem_text() == ""  # a new list has to be armed again


def test_a_long_recording_in_several_files(make):
    from pyris.gui.settings_page import SettingsPage
    w = make(ELECTRODES, started_by="here", storage={"limit_file": True, "max_file_min": 1 / 60})
    e, page = w.engine, w.findChild(SettingsPage)
    page.nav.setCurrentRow([page.nav.item(i).text() for i in range(page.nav.count())].index("Storage"))
    limit, longest = page.fields["Storage"]
    assert "A longer recording goes on in a new file with its own stack ID, without a gap." in limit.status.text()
    w.until(lambda: e.now.get("pos", 0) > 1.1 * e.rate)
    w.rec_btn.click()
    w.until(lambda: e.current_name() == "S1-T2" and "(file 2)" in w.counter.text())
    assert w.rec_btn.text() == "End recording"
    w.until(lambda: w.clock.text() == "00:00:02")  # of the whole recording
    limit.widget.setChecked(False)
    assert "No limit: a recording is one file" in limit.status.text() and "memory" in limit.status.text() and not longest.widget.isEnabled()
    page.apply()
    assert e.cfg["storage"]["limit_file"] is False and e.state == "recording"  # for the next one
    w.rec_btn.click()
    w.until(lambda: e.state == "live" and len(e.recordings) >= 3)
    w.until(lambda: w.table.rowCount() == len(e.recordings))


def test_an_electrode_that_starts_at_events_is_an_output_of_the_rules(make):
    crossing = {**DEFAULTS["crossing"], "name": "Sync", "kind": "crossing", "on": True, "channel": "ADC1", "threshold": 2.5}
    w = make(ELECTRODES, started_by="here", hardware={"electrodes": "simulated", "lines": "simulated", "manipulator": "none"}, event_detectors=[crossing],
             lines={**ELECTRODES["lines"], "sync": "Dev2/port0/line0"}, sync={"shortest_s": 0.05, "longest_s": 0.1})
    s, view, r = w.engine.stim, w.stim_views["dbs"], w.rules
    assert not r.add_btn.isEnabled() and "No output yet" in r.state.text()
    w.show_page("Stim")
    w.stim.use_btns["dbs"].click()
    view.add_btn.click()
    w.until(lambda: view.table.rowCount() == 1)
    view.numbers.inputs["current_ua"].setValue(100)
    view.numbers.inputs["train_on_s"].setValue(0.02)
    w.until(lambda: "after the start trigger" in view.words.text())
    choose(view.where, "start", "event")
    w.until(lambda: "No rule starts it yet" in view.words.text() and not view.numbers.inputs["start_delay_s"].isEnabled())
    assert "after the first one begins" in view.words.text()
    assert [row.name for row in view.rows] == ["DBS A1-1, event"]
    w.nav.setCurrentRow(0)
    w.until(r.add_btn.isEnabled)
    assert r.state.text() == ""
    r.add_btn.click()
    w.until(lambda: r.table.rowCount() == 1)
    assert r.table.item(0, 1).text() == "DBS A1-1" and not {"width_ms", "pulses", "frequency_hz", "recording_only"} & {*r.fields.inputs}
    assert any("set on the page Stimulation" in x.text() for x in r.fields.findChildren(QtWidgets.QLabel))
    r.fields.inputs["wait_s"].setValue(0)
    w.until(lambda: w.cfg["closed_loop"]["rules"][0]["wait_s"] == 0)
    w.show_page("Stim")
    w.until(lambda: "The rule Rule starts it. The rule is off now" in view.words.text())
    s.e.apply({"closed_loop": {**w.cfg["closed_loop"], "rules": [{**w.cfg["closed_loop"]["rules"][0], "on": True}]}})
    w.until(lambda: "The closed loop is off now" in view.words.text())
    r.on_btn.click()
    w.until(lambda: view.words.text().endswith("The rule Rule starts it."))
    choose(view.where, "electrode", "A1-3")  # the rule goes on with it
    w.until(lambda: r.table.item(0, 1).text() == "DBS A1-3")
    view.arm.arm_btn.click()
    w.until(lambda: view.arm.status.text() == "Armed" and w.engine.listening)
    w.engine.record()
    w.until(lambda: int((view.table.item(0, 4).text() or "0").split(" of ")[0]) >= 12)  # four events
    w.until(lambda: "the delay of its rule, and" in w.stim.timing.delay.text() and "(measured" in w.stim.timing.delay.text())
    w.engine.end_recording()
    w.until(lambda: w.table.rowCount() == 1)
    w.until(view.remove_btn.isEnabled)
    view.remove_btn.click()
    w.until(lambda: "The rule Rule of the closed loop starts DBS A1-3. Remove the rule first" in view.arm.status.text())
    assert view.table.rowCount() == 1


def test_the_fields_for_a_neuropixels_probe_are_only_there_with_one(make):
    from pyris.gui.ephys import window
    from pyris.gui.ephys.channels_page import ChannelsPage
    from pyris.gui.settings_page import SettingsPage
    names = [title for title, *_ in window.sections(ELECTRODES)]
    cfg = {**ELECTRODES, "hardware": {**ELECTRODES["hardware"], "electrodes": "neuropixels-pxi"}}
    assert [title for title, *_ in window.sections(cfg) if title not in names] == ["Neuropixels probe"] and "Neuropixels probe" not in names
    w = make(ELECTRODES)
    page = w.findChild(ChannelsPage)
    w.engine.cfg["_pending"] = {"hardware": cfg["hardware"]}  # chosen in Settings, and not restarted yet
    next(b for b in page.findChildren(QtWidgets.QPushButton) if b.text() == "Usual channels").click()
    assert page.table.rowCount() == 384 and page.table.item(383, 1).text() == "P1-384"
    page.load()
    assert page.table.rowCount() == len(ELECTRODES["channels"])
    settings = SettingsPage(w.engine, sections=window._probe_section(cfg))
    port, site = (next(f for f in settings.fields["Neuropixels probe"] if f.path[1] == key) for key in ("port", "red_site"))
    assert port.value() is None and site.value() == 0
    port.widget.setCurrentIndex(2)
    assert port.value() == 2


def test_a_board_that_cannot_stimulate_has_no_page_for_it_and_all_others_are_in_their_place(make):
    from pyris.gui.ephys.channels_page import ChannelsPage
    from pyris.gui.settings_page import SettingsPage
    w = make({**ELECTRODES, "hardware": {**ELECTRODES["hardware"], "electrodes": "openephys-board"}}, _simulate=True)
    assert w.stim is None and "Stim" in w.page_list.locked
    for page, cls in (("Channels", ChannelsPage), ("Settings", SettingsPage)):
        w.show_page(page)
        assert isinstance(w.pages.currentWidget(), cls)


def test_a_spikegadgets_unit_has_its_fields_and_tells_its_electrodes(make):
    from pyris.gui.ephys import window
    from pyris.gui.ephys.channels_page import ChannelsPage
    cfg = {**ELECTRODES, "hardware": {**ELECTRODES["hardware"], "electrodes": "spikegadgets-mcu"}}
    assert "SpikeGadgets" in [title for title, *_ in window.sections(cfg)] and "SpikeGadgets" not in [title for title, *_ in window.sections(ELECTRODES)]
    w = make(ELECTRODES)
    page = w.findChild(ChannelsPage)
    usual = next(b for b in page.findChildren(QtWidgets.QPushButton) if b.text() == "Usual channels")
    w.engine.cfg["_pending"] = {"hardware": cfg["hardware"]}  # another board is there still, whatever it tells
    w.engine.about = {**w.engine.about, "electrodes": {"H1": 128}}
    usual.click()
    assert page.table.rowCount() == 32
    w.engine.cfg.pop("_pending")
    usual.click()
    assert page.table.rowCount() == 128 and [page.table.item(127, c).text() for c in range(3)] == ["CH128", "H1-128", "uV"]


@pytest.mark.parametrize("device, section", [("intan-rhx", "intan"), ("blackrock-nsp", "blackrock"), ("onix-headstage-64", "onix")])
def test_boards_of_other_makers_have_their_fields(make, device, section):
    from pyris.gui.ephys import window
    cfg = {**ELECTRODES, "hardware": {**ELECTRODES["hardware"], "electrodes": device}}
    fields = [f.path for _, _, _, fields in window.sections(cfg) for f in fields if f.path[0] == section]
    assert fields == [(section, key) for key in ELECTRODES[section]] and not any(f.path[0] == section for *_, fs in window.sections(ELECTRODES) for f in fs)
    make(cfg, _simulate=True).show_page("Settings")


@pytest.mark.parametrize("device, section", [("openbci-cyton", "brainflow"), ("lsl-amplifier", "lsl"), ("brainvision-recorder", "brainvision")])
def test_an_amplifier_for_people(make, device, section):
    from pyris.engine import newrig
    from pyris.gui.ephys import window
    cfg = {**newrig.empty("electrodes"), "rig": {}}
    newrig.choose(cfg, "electrodes", device)
    paths = [f.path for *_, fields in window.sections(cfg) for f in fields]
    assert {(section, k) for k in ELECTRODES[section]} | {("person", k) for k in ELECTRODES["person"]} <= set(paths)
    assert not any(p[:2] in (("electrodes", "low_hz"), ("electrodes", "impedance_hz")) or p[0] in ("stimulator", "tetrode_drive") for p in paths)  # nothing of a headstage
    w = make(cfg, _simulate=True)
    w.show_page("Settings")
    w.show_page("Channels")
    assert not w.engine.about["can_measure"] and "scalp" in w.engine.about["headstages"][0]
