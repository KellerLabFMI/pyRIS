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
    p, s = w.stim, w.engine.stim
    s.set_lines("tms", "aux", trigger="Dev1/port0/line8")
    p._add("tms")
    t = p.trigger
    assert t.window_of_script is None and t.script_row.isHidden()  # only for those who want it
    choose(t.starts, SCRIPT)
    d = t.window_of_script
    w.until(d.isVisible)
    names = [d.table.item(r, 0).text() for r in range(d.table.rowCount())]
    assert names[:4] == ["shutter", "Running", "Lick", "Perturbation"] and {"time_s", "new", "rate"} < set(names)
    assert d.table.item(2, 1).text() == "Lick detector" and d.status.text().startswith("Can be used")  # the template works as it is
    w.until(lambda: d.table.item(1, 3).text() not in ("", "\u2013"))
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
def test_traces_of_another_computer(w, monkeypatch):
    """The settings say whether they come; then they can be chosen."""
    import numpy as np

    from pyris.engine.triggers.link import Taker
    e = w.engine
    w.show_page("Settings")
    assert w.traces_tip.text() == "Only the traces of this computer are used."
    other = Giver(0)
    e.link = Taker("127.0.0.1", other.port, e._link_begins, e._link_block)
    try:
        w.until(lambda: other.asked)
        w.traces_tip.look()
        other.begin([{"name": "EMG", "input": "ai0", "description": "Neck muscle"}], 1000.0)
        w.until(lambda: e.link.connected)
        for k in range(5):
            other.give(np.zeros((100, 1), np.float32), 100 * k, None)
        w.until(lambda: len(e.link.latest(1)[0]) == 500)
        w.traces_tip.look()
        assert w.traces_tip.text().startswith("1 traces of the other computer come") or w.traces_tip.text().startswith("1 trace")
        w.show_page("Stim")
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
