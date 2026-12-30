"""What the user does with triggers, own scripts and behaviour events: the pages Stimulation and Training, with simulated devices."""

import pytest
from test_auxrec_window import no_recording, window  # noqa: F401

from pyris.engine.triggers.link import Giver
from pyris.engine.triggers.settings import RECORDING, SCRIPT, TRACE


@pytest.fixture
def w(window):  # noqa: F811
    """The window, with traces to choose from."""
    e = window.engine
    window.until(lambda: e.state == "live")
    e.use_channels([*e.cfg["channels"], {"name": "Lick", "input": "ai2", "description": "Lick detector"}, {"name": "Perturbation", "input": "ai3"}], e.cfg["trigger"])
    window._channels_changed(None)
    window.until(lambda: e.state == "live" and e.latest(0.1)[1].shape[1] == 4)
    return window


def choose(box, value):
    assert box.findData(value) >= 0, value
    box.setCurrentIndex(box.findData(value))
    box.activated.emit(box.currentIndex())


def pick(menu, words):
    next(a for a in menu.actions() if a.text() == words).trigger()


def shown(fields):
    return [k for k, f in fields.form.items() if not f.isHidden()]


def modules(p):
    p._fill_menu()
    return [a.text() for a in p.add_menu.actions() if a.text()]


@no_recording
def test_modules_are_added_one_by_one(w):
    w.show_page("Stim")
    w.stim_page.show_view("Settings")
    p, s = w.stim, w.engine.stim
    before = list(p.buttons)
    assert "TMS" in modules(p) and modules(p)[-1] == "Make my own…"
    pick(p.add_menu, "TMS")
    w.until(lambda: p.shown == "tms")
    assert list(p.buttons) == [*before, "tms"] and s.uses("tms") and not s.armed and "TMS" not in modules(p)
    p.off_btns["tms"].click()
    assert "tms" not in p.buttons and not s.uses("tms") and "TMS" in modules(p)
    pick(p.add_menu, "Make my own…")
    w.until(lambda: p.shown.startswith("own_"))
    assert p.generator.isVisible() and p.trigger.isVisible()


@no_recording
def test_any_trace_can_start_a_module(w):
    w.show_page("Stim")
    w.stim_page.show_view("Settings")
    p, s = w.stim, w.engine.stim
    s.set_lines("tms", "aux", trigger="Dev1/port0/line8")
    p._add("tms")
    t = p.trigger
    assert shown(t) == ["starts"] and t.plot.isHidden()  # with the recording, as before
    choose(t.starts, TRACE)
    assert shown(t) == ["starts", "channel", "goes", "level_v", "stays_ms", "after_s", "gap_s", "most"] and t.plot.isVisible()
    assert [t.channel.itemText(i) for i in range(1, t.channel.count())] == ["shutter", "Running", "Lick", "Perturbation"]
    choose(t.channel, "Lick")
    t.boxes["level_v"].setValue(2.5)
    choose(t.boxes["goes"], "between")
    assert "to_v" in shown(t)
    choose(t.boxes["goes"], "above")
    assert s.trigger("tms")["channel"] == "Lick" and s.trigger("tms")["level_v"] == 2.5 and s.waits("tms")
    w.until(lambda: len(t.plot.line.getData()[0] if t.plot.line.getData()[0] is not None else ()) > 10)
    s.arm("tms")
    p.refresh()
    assert not t.starts.isEnabled()
    w.until(lambda: "waits for its trigger" in p.states["tms"].text())
    s.disarm("tms")
    s.set_trigger("tms", starts=RECORDING)
    p.refresh()
    assert t.starts.isEnabled() and shown(t) == ["starts"]


@no_recording
def test_a_script_is_written_tried_and_used(w, tmp_path):
    w.show_page("Stim")
    w.stim_page.show_view("Settings")
    p, s = w.stim, w.engine.stim
    s.set_lines("tms", "aux", trigger="Dev1/port0/line8")
    p._add("tms")
    t = p.trigger
    assert t.window_of_script is None and t.script_row.isHidden()  # only for those who want it
    choose(t.starts, SCRIPT)
    d = t.window_of_script
    w.until(d.isVisible)
    names = [r.name for r in d.rows if r is not None]
    assert names[:4] == ["shutter", "Running", "Lick", "Perturbation"] and {"time_s", "new", "rate"} < set(names)
    lick = next(k for k, r in enumerate(d.rows) if r is not None and r.name == "Lick")
    assert d.table.item(lick, 1).text() == "Lick detector" and d.status.text().startswith("Can be used")  # the template works as it is
    w.until(lambda: d.table.item(lick, 3).text() not in ("", "\u2013"))
    d.edit.setPlainText("def trigger(Tongue):\n    return Tongue[-1] > 1\n")
    assert "Tongue" in d.status.text() and "Can be used" not in d.status.text()
    own = tmp_path / "mine.py"
    own.write_text("def trigger(shutter, given):\n    return shutter[-1] > 100 + ", encoding="utf-8")
    d.edit.dropped.emit(str(own))
    assert d.status.text().startswith("Line 2")
    d.edit.moveCursor(d.edit.textCursor().MoveOperation.End)
    d._insert("Running")
    assert d.status.text() == "Line 2: put Running into the brackets of trigger(...)."
    d.edit.setPlainText(d.edit.toPlainText().replace("given)", "given, Running)") + "[-1]\n")
    assert d.status.text() == "Can be used. It needs shutter, given, Running"
    d.last.setValue(1)
    w.until(lambda: d.try_btn.isEnabled())
    d.try_btn.click()
    w.until(lambda: not d._trying, 60)
    assert d.tried.text().startswith("It would not have come")
    d.use_btn.click()
    assert not d.isVisible() and "100 + Running[-1]" in s.trigger("tms")["script"] and s.trigger("tms")["starts"] == SCRIPT
    assert t.script_words.text().startswith("Uses ")


@pytest.mark.parametrize("window", [6.0], indirect=True, ids=["one recording"])
def test_a_puff_comes_with_its_trigger(w):
    w.show_page("Training")
    p, v = w.training, w.engine.events
    p.views.setCurrentIndex(1)
    view = p.events
    assert view.nothing.isVisible() and not view.panel.isVisible() and not v.added()
    view._fill_menu()
    assert [a.text() for a in view.add_menu.actions() if a.text()] == ["Air puff", "Water A", "Water B", "Make my own…"]
    pick(view.add_menu, "Air puff")
    assert view.shown == "puff" and view.panel.isVisible() and view.name_field.isHidden() and not view.arm_btn.isEnabled() and view.status.text()
    view.line.setText("Dev1/ctr0")
    view.line.editingFinished.emit()
    view.ms.setValue(25)
    choose(view.trigger.starts, TRACE)
    choose(view.trigger.channel, "Perturbation")
    view.trigger.boxes["gap_s"].setValue(0.5)
    assert view.arm_btn.isEnabled(), view.status.text()
    view.arm_btn.click()
    assert v.armed == {"puff"} and not view.ms.isEnabled() and view.disarm_btn.isVisible() and view.stop_btn.isHidden()
    w.until(lambda: v.counts.get("puff", 0) >= 1, 40)
    w.until(lambda: view.status.text().startswith("Given") and view.late.isVisible() and view.stop_btn.isVisible())
    view.stop_btn.click()
    n = v.counts["puff"]
    w.until(lambda: view.stop_btn.isHidden())
    assert v.counts["puff"] == n and w.engine.state == "recording"  # only the events are stopped


@no_recording
def test_an_event_of_the_user(w, monkeypatch):
    from PySide6 import QtWidgets
    w.show_page("Training")
    w.training.views.setCurrentIndex(1)
    view, v = w.training.events, w.engine.events
    view._fill_menu()
    pick(view.add_menu, "Make my own…")
    key = view.shown
    assert key.startswith("own_") and view.name_field.isVisible() and view.longest_field.isVisible()
    view.name.setText("Door")
    view.name.editingFinished.emit()
    view.line.setText("Dev1/port0/line9")
    view.line.editingFinished.emit()
    view.ms.setValue(50)
    assert view.title.text() == "Door" and v.wired(key)["line"] == "Dev1/port0/line9" and "Door" in view.buttons[key].text()
    view.give_btn.click()
    w.until(lambda: ("Dev1/port0/line9", 50.0) in v.valves.given)
    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", lambda box: 0)
    monkeypatch.setattr(QtWidgets.QMessageBox, "clickedButton", lambda box: next(b for b in box.buttons() if b.text() == "Delete"))
    view.remove_btn.click()
    assert key not in v.keys() and view.nothing.isVisible()


@no_recording
def test_everything_that_is_recorded_can_be_used(w, monkeypatch):
    """Imaging of this computer and electrophysiology of another one: in the list of traces, and in the table of the script, each with how late it is."""
    import time

    from test_live_values import Fake, Given

    from pyris.engine.triggers.live import Signal, hub
    from pyris.engine.triggers.sources import TITLES
    w.show_page("Stim")
    w.stim_page.show_view("Settings")
    p, s = w.stim, w.engine.stim
    monkeypatch.setattr("pyris.engine.triggers.sources.of", Given)
    monkeypatch.setattr("pyris.gui.triggers.script_window.absent", lambda cfg, kinds: [(TITLES[k], "Main") for k in ("imaging", "behaviour") if k not in kinds])
    imaging = Fake(names=["ROI 1", "ROI 2"], rows=[])
    hub.offer(imaging)
    far = hub.far("Electrophysiology", "ephys", "Main")
    far.describe([Signal("Electrophysiology: ECoG", "Left visual cortex", "\u00b5V")])
    empty = hub.far("VR", "vr", "")
    try:
        s.set_lines("tms", "aux", trigger="Dev1/port0/line8")
        p._add("tms")
        t = p.trigger
        choose(t.starts, TRACE)
        w.until(lambda: hub.of("Imaging: ROI 1") is not None or hub.look())
        p.refresh()
        assert [t.channel.itemText(i) for i in range(t.channel.count()) if t.channel.itemText(i)][-3:] == ["Imaging: ROI 1", "Imaging: ROI 2", "Electrophysiology: ECoG"]
        choose(t.channel, "Imaging: ROI 2")
        assert t.boxes["level_v"].suffix() == " counts" and t.boxes["level_v"].maximum() > 10000 and "source" not in shown(t)
        t.boxes["level_v"].setValue(500)
        assert s.trigger("tms")["level_v"] == 500 and not s.problems("tms")
        imaging.rows = [[400, 700]]
        w.until(lambda: hub.own()[-1].count)
        t.look(at_once=True)
        assert t.plot.line.getData()[1][-1] == 700
        choose(t.channel, "Electrophysiology: ECoG")
        far.there = False
        p.refresh()
        assert "Main does not answer" in t.why.text()
        far.there = True
        choose(t.starts, SCRIPT)
        d = t.window_of_script
        w.until(d.isVisible)
        names = [r.name for r in d.rows if r is not None]
        assert {"Lick", "Imaging_ROI_2", "Electrophysiology_ECoG", "time_s"} <= set(names)
        far.add([[12.5]], [time.perf_counter() - 0.03])
        d._show_values()
        words = [label.text() for label, _ in d.heads]
        assert words[0].startswith("Auxiliary recorder") and "Imaging, on this computer: about " in words[1] and words[2] == "Electrophysiology, on Main: about 30 ms later"
        row = next(k for k, r in enumerate(d.rows) if r is not None and r.name == "Electrophysiology_ECoG")
        assert (d.table.item(row, 2).text(), d.table.item(row, 3).text()) == ("\u00b5V", "12.50")
        lines = [label.text() for k, r in enumerate(d.rows) if r is None for label in d.table.cellWidget(k, 0).findChildren(type(d.heads[0][0]))]
        assert "VR, on this computer: no values yet" in lines and "Behaviour camera, on Main: not connected" in lines and not any(x.startswith("Imaging, on Main") for x in lines)
        assert [d.which.itemText(k) for k in range(d.which.count())] == ["All sources", "Auxiliary recorder, on this computer", "Imaging, on this computer", "Electrophysiology, on Main", "Given by pyRIS", "Not connected"]
        d.which.setCurrentIndex(3)
        d.which.activated.emit(3)
        assert [r.name for k, r in enumerate(d.rows) if r is not None and not d.table.isRowHidden(k)] == ["Electrophysiology_ECoG"]
        d.edit.setPlainText("def trigger(Imaging_ROI_2):\n    return Imaging_ROI_2[-1] > 600\n")
        assert d.status.text() == "Can be used. It needs Imaging_ROI_2"
        imaging.names = ["ROI 1"]  # while the window is open
        w.until(lambda: "Imaging_ROI_2" in d.status.text() and "Can be used" not in d.status.text())
        assert d.which.currentText() == "Electrophysiology, on Main" and d.table.isRowHidden(1)  # the choice stays when the table is made anew
        d.close()
    finally:
        hub.withdraw(imaging)
        hub.drop([far, empty])


@no_recording
def test_traces_of_another_computer(w, monkeypatch):
    """The settings say whether they come; then they can be chosen."""
    import numpy as np

    from pyris.engine.triggers.link import Others
    from pyris.engine.triggers.live import Hub
    e = w.engine
    w.show_page("Settings")
    assert w.traces_tip.text() == "Only what this program records is used."
    other = Giver(0, hub=Hub())
    e.others = Others(f"127.0.0.1:{other.port}", 1, e._link_begins, e._link_block, e._msg)
    try:
        w.until(lambda: other.asked)
        w.traces_tip.look()
        other.begin([{"name": "EMG", "input": "ai0", "description": "Neck muscle"}], 1000.0)
        w.until(lambda: e.link is not None)
        for k in range(5):
            other.give(np.zeros((100, 1), np.float32), 100 * k, None)
        w.until(lambda: len(e.link.latest(1)[0]) == 500)
        w.traces_tip.look()
        assert w.traces_tip.text().startswith("127.0.0.1: the network takes ")
        w.show_page("Stim")
        w.stim_page.show_view("Settings")
        e.stim.set_lines("tms", "aux", trigger="Dev1/port0/line8")
        w.stim._add("tms")
        t = w.stim.trigger
        choose(t.starts, TRACE)
        assert "source" in shown(t)
        choose(t.source, "link")
        assert [t.channel.itemText(i) for i in range(1, t.channel.count())] == ["EMG"]
        choose(t.channel, "EMG")
        assert e.stim.trigger("tms")["source"] == "link"
    finally:
        other.close()
