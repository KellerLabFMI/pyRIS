"""The window of the auxiliary recorder, with simulated devices."""

import copy
import time

import pytest

from pyris.engine.auxrec.engine import AuxRecEngine
from pyris.engine.auxrec.settings import AUXREC
from pyris.gui.auxrec.window import PAGES


@pytest.fixture
def window(tmp_path, request):
    from PySide6 import QtWidgets

    from pyris.gui.auxrec.window import AuxRecWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cfg = copy.deepcopy(AUXREC)
    cfg.update(save_folder=str(tmp_path / "data"), test_stack_id_folder=str(tmp_path / "ids"), min_free_disk_gb=0,
               _path=str(tmp_path / "rig.yaml"))
    cfg["simulation"].update(first_s=getattr(request, "param", 1.5), high_s=6.0, period_s=12.0, speed=4.0)
    w = AuxRecWindow(AuxRecEngine(cfg))
    w.show()

    def until(done, seconds=15):
        end = time.monotonic() + seconds
        while not done():
            assert time.monotonic() < end, "took too long"
            app.processEvents()
            time.sleep(0.003)
    w.until = until
    yield w
    w._may_close = True
    w.close()
    w.deleteLater()
    app.processEvents()


no_recording = pytest.mark.parametrize("window", [1e5], indirect=True, ids=["no recording"])  # none begins while a test types and clicks


def test_it_listens_by_itself_and_says_whether_it_saves(window):
    w = window
    w.until(lambda: w.state_shown() == ("idle", "Listening, not saving"))
    assert not w.listen_btn.isEnabled() and w.stop_btn.isEnabled()
    w.until(lambda: w.state_shown() == ("active", "Recording") and w.rec_name.text() == "S1-T1" and w.rec_name.ids() == [1])
    before = w.engine.saved_s
    w.until(lambda: w.engine.saved_s > before)
    w.until(lambda: w.table.rowCount() == 1)
    assert w.table.text(0, "name") == "S1-T1" and w.table.text(0, "duration") == "00:08.0" and w.table.text(0, "status") == "Saved"
    assert w.problem_text() == ""


def test_stop_asks_first_and_a_problem_stays_on_screen(window, monkeypatch):
    from PySide6 import QtWidgets
    w = window
    w.until(lambda: w.engine.state == "recording")
    answer = ["Go on recording"]
    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", lambda box: 0)
    monkeypatch.setattr(QtWidgets.QMessageBox, "clickedButton",
                        lambda box: next(b for b in box.buttons() if b.text() == answer[0]))
    w._stop()
    assert w.engine.state == "recording"
    answer[0] = "End recording"
    w._stop()
    w.until(lambda: w.engine.recordings and w.state_shown()[1] == "Not listening")
    w.until(lambda: "before the signal went low" in w.problem_text())


@no_recording
def test_channels_are_kept_for_the_next_start(window, tmp_path):
    from pyris.engine.config import load_config
    (tmp_path / "rig.yaml").write_text("rig: {engine: auxrec}\n")
    w = window
    w.until(lambda: w.engine.listening)
    page = w.pages.widget(PAGES.index("Channels"))
    page._add()
    page.apply()
    assert "no name" in page.msg.text()
    page.table.cellWidget(2, 2).setEditText("Lick")
    page.table.item(2, 3).setText("ai5")
    page.trigger.setCurrentText("Lick")
    page.apply()
    assert "settings.yaml" in page.msg.text()
    w.pre_s.setValue(2.5)
    w.engine.save_settings()  # as when the window is closed: must not bring the old trigger back
    cfg = load_config(tmp_path / "rig.yaml")
    assert [c["name"] for c in cfg["channels"]] == ["shutter", "Running", "Lick"] and cfg["trigger"]["channel"] == "Lick"
    assert cfg["recorder"] == {"pre_s": 2.5, "post_s": 1.0}
    assert len(w.cfg["channels"]) == len(w.lines) == 3 and w.engine.listening  # at once, without a restart


def test_the_trigger_channel_is_called_start_trigger_in_and_keeps_its_name_in_the_file(window):
    w = window
    w.until(lambda: w.trigger_state.text().endswith((": high", ": low")))
    assert w.trigger_state.text().startswith("pyRIS start trigger in: ")
    assert w.cfg["trigger"]["channel"] == "shutter"  # the lab's analysis looks for it


def test_drawing_the_signals_leaves_time_for_the_rest(window):
    w = window
    w.until(lambda: w.engine.state != "idle" and w.lines[0][1].xData is not None)
    assert all(line.opts["pen"].widthF() == 1 for _, line in w.lines)  # wider lines take about 30 times as long with noise
    w.timer.stop()
    w.graphs.took, w._next_signals = 0.5, 0.0  # a slow computer
    began = time.perf_counter()
    w._draw(True)
    assert w._next_signals - began >= 1.5
    before = w.lines[0][1].yData
    w._draw(True)
    assert w.lines[0][1].yData is before and w.trigger_state.text().endswith((": high", ": low"))  # the state is always shown


def test_signals_go_on_in_a_window_of_their_own(window):
    w = window
    w.until(lambda: w.engine.state != "idle" and w.lines[0][1].xData is not None)
    signals = w.graphs
    while not hasattr(signals, "part_key"):
        signals = signals.parentWidget()

    def drawn():
        before = w.lines[0][1].yData
        w.until(lambda: w.lines[0][1].yData is not before)
    for part in (w.record_page, signals):
        w.detach.take_out(part)
        w.show_page("Devices")  # another page is open in the main window
        assert part.isVisible() and part.window() is not w
        drawn()
        w.detach.put_back(part)
        assert not part.isVisible() and part.window() is w
    w.detach.take_out(w.record_page)
    called = []
    w.detach.to_front = called.append
    w.show_page("Record")
    assert called == [w.record_page]


def table(page):
    """Shorthand for what the user does in a row."""
    t = page.table
    return (lambda r, col, on: t.cellWidget(r, col).tick.setChecked(on)), (lambda r: t.cellWidget(r, 2)), (lambda r, c: t.item(r, c).text())


def test_show_and_save_are_chosen_for_each_channel(window):
    w, page = window, window.pages.widget(PAGES.index("Channels"))
    tick, _, _ = table(page)
    assert not page.table.cellWidget(0, 1).tick.isEnabled()  # the trigger is always saved
    tick(0, 0, False)
    tick(1, 1, False)
    page.apply()
    assert w.cfg["channels"][0]["show"] is False and w.cfg["channels"][1]["save"] is False
    assert w.shown == [1] and len(w.lines) == 1
    w.until(lambda: w.engine.recordings and not w.engine.recordings[-1]["problems"])
    raw = (w.engine.folder() / f"{w.engine.recordings[-1]['base']}.lvd").read_bytes()
    import struct
    assert struct.unpack(">4d", raw[:32])[1] == 1
    w.until(lambda: w.lines[0][1].yData is not None and max(w.lines[0][1].yData) > 6)  # the sawtooth, not the trigger
    tick(1, 0, False)
    page.apply()
    assert not w.lines and not w.none_shown.isHidden()


def test_only_show_can_be_changed_during_a_recording(window):
    w, page = window, window.pages.widget(PAGES.index("Channels"))
    tick, _, _ = table(page)
    w.until(lambda: w.engine.state == "recording")
    tick(1, 0, False)
    page.apply()
    assert w.engine.state == "recording" and w.shown == [0]
    tick(1, 1, False)
    page.apply()
    assert "Not during a recording" in page.msg.text() and w.cfg["channels"][1]["save"] is True
    w.until(lambda: w.engine.recordings)
    assert not w.engine.recordings[0]["problems"]


@no_recording
def test_a_name_is_chosen_from_the_known_signals_or_typed(window):
    from PySide6 import QtTest
    w, page = window, window.pages.widget(PAGES.index("Channels"))
    _, name, text = table(page)
    page._add()
    box = name(2)
    k = box.findText("Reward")
    assert k >= 0 and box.findText("My sensor") < 0
    box.setCurrentIndex(k)
    box.activated.emit(k)
    assert text(2, 6) and text(2, 5)  # what the lab knows about it
    page.table.item(2, 3).setText("ai5")
    page._add()
    edit = name(3).lineEdit()
    QtTest.QTest.keyClicks(edit, "Laser")  # the beginning of a known name stays as it was typed
    QtTest.QTest.keyClick(edit, "\r")
    edit.editingFinished.emit()
    assert name(3).currentText() == "Laser"
    page.table.item(3, 3).setText("ai6")
    page.table.item(3, 6).setText("a new one")
    page.apply()
    assert [c["name"] for c in w.cfg["channels"]] == ["shutter", "Running", "Reward", "Laser"], page.msg.text()
    page.table.selectRow(3)
    page._remove()
    page.apply()
    assert len(w.cfg["channels"]) == 3
    page._add()
    assert name(3).findText("Laser") >= 0  # stays in the list, with what was said about it
    assert w.cfg["own_signals"] == [{"name": "Laser", "values": "", "key": "", "description": "a new one"}]


@no_recording
def test_the_trigger_follows_a_new_name_and_has_to_be_chosen_when_it_is_removed(window):
    page = window.pages.widget(PAGES.index("Channels"))
    _, name, _ = table(page)
    name(0).setEditText("start")
    assert page.trigger.currentText() == "start"
    name(1).setEditText("start")
    assert page.trigger.currentIndex() == 0
    page.load()
    page.table.selectRow(0)
    page._remove()
    page.apply()
    assert "Choose the channel" in page.msg.text()


@no_recording
def test_channels_and_names_are_in_the_open_profile(window, tmp_path):
    from pyris.engine import profiles
    (tmp_path / "rig.yaml").write_text("rig: {engine: auxrec}\n")
    w, page = window, window.pages.widget(PAGES.index("Channels"))
    tick, name, _ = table(page)
    assert w._store_profile("Ada")
    page._add()
    name(2).setEditText("My sensor")
    page.table.item(2, 3).setText("ai7")
    tick(1, 0, False)
    tick(2, 1, False)
    page.apply()
    assert "Ada" in page.msg.text() and not w._profile_changed()
    got = profiles.load("Ada", tmp_path / "rig.yaml")
    assert got["channels"] == w.cfg["channels"] and got["trigger"] == w.cfg["trigger"]
    assert [(c["name"], c["show"], c["save"]) for c in got["channels"]] == [
        ("shutter", True, True), ("Running", False, True), ("My sensor", True, False)]
    assert [s["name"] for s in got["own_signals"]] == ["My sensor"]
    assert not (tmp_path / "settings.yaml").exists()


def test_what_is_shown_and_saved_is_no_difference_of_the_devices(tmp_path):
    from pyris.engine import profiles
    from pyris.engine.config import load_config
    path = tmp_path / "rig.yaml"
    path.write_text("rig: {engine: auxrec}\n")
    cfg = load_config(path)
    cfg["channels"][1].update(show=False, save=False)
    profiles.save("Ada", cfg, None)
    assert profiles.device_differences("Ada", path) == []
    cfg["channels"][1]["input"] = "ai9"
    profiles.save("Ada", cfg, None)
    assert profiles.device_differences("Ada", path) == [("channels 1 input", "ai1", "ai9")]


def test_the_line_under_the_save_folder_says_if_it_cannot_be_used(window, tmp_path):
    w = window
    w.until(lambda: "GB free" in w.folder_free.text())
    (tmp_path / "file").write_text("x")
    w.folder_edit.setText(str(tmp_path / "file" / "in it"))
    w._folder_changed()
    w.until(lambda: "cannot be" in w.folder_free.text())
    w.folder_edit.setText("")
    w._folder_changed()
    w.until(lambda: w.folder_free.text() == "Enter a save folder.")


@no_recording
def test_the_pencil_is_seen_only_in_the_cell_under_the_mouse(window):
    from PySide6 import QtCore, QtGui, QtWidgets
    window.show_page("Channels")
    table, typed = window.channels.table, window.channels.typed

    def pencils(row, column):
        """Is one drawn in this cell?"""
        seen = []
        typed.pencil = type("Pencil", (), {"paint": lambda self, painter, at: seen.append(at)})()
        picture = QtGui.QPixmap(400, 40)
        option = QtWidgets.QStyleOptionViewItem()
        option.initFrom(table)
        option.widget, option.rect = table, QtCore.QRect(0, 0, 300, 30)
        painter = QtGui.QPainter(picture)
        typed.paint(painter, option, table.model().index(row, column))
        painter.end()
        assert all(at.right() > 290 for at in seen)  # at the right end
        return len(seen)

    def point(row, column):
        part, at = table.viewport(), QtCore.QPointF(table.visualRect(table.model().index(row, column)).center())
        none = QtCore.Qt.MouseButton.NoButton
        QtWidgets.QApplication.sendEvent(part, QtGui.QMouseEvent(QtCore.QEvent.Type.MouseMove, at, part.mapToGlobal(at), none, none, QtCore.Qt.KeyboardModifier.NoModifier))
    assert not pencils(0, 3)
    point(0, 3)
    assert pencils(0, 3) and not pencils(1, 3) and not pencils(0, 6)
    point(1, 3)
    assert pencils(1, 3) and not pencils(0, 3)
    QtWidgets.QApplication.sendEvent(table.viewport(), QtCore.QEvent(QtCore.QEvent.Type.Leave))
    assert not pencils(1, 3)


def test_a_field_is_opened_with_the_pencil_beside_it(window):
    from PySide6 import QtCore, QtTest, QtWidgets
    w, page = window, window.pages.widget(PAGES.index("Channels"))
    w.until(lambda: w.engine.listening)
    w.show_page("Channels")
    table = page.table

    def press(r, c, on_pencil=True):
        option, index = QtWidgets.QStyleOptionViewItem(), table.model().index(r, c)
        option.rect, option.fontMetrics = table.visualRect(index), table.fontMetrics()
        at = page.typed.pencil_at(option, index)
        QtTest.QTest.mouseClick(table.viewport(), QtCore.Qt.MouseButton.LeftButton,
                                pos=at.center() if on_pencil else at.topLeft() - QtCore.QPoint(8, 0))
        w.until(lambda: True)
        QtWidgets.QApplication.processEvents()
        return table.viewport().findChild(QtWidgets.QLineEdit, "qt_spinbox_lineedit") or next(
            (e for e in table.viewport().findChildren(QtWidgets.QLineEdit) if not isinstance(e.parent(), QtWidgets.QComboBox)), None)
    assert press(1, 6, on_pencil=False) is None  # the text alone only chooses the row
    for c, words in ((3, " AI12"), (6, "at the wheel")):
        field = press(1, c)
        assert field is not None
        field.selectAll()
        QtTest.QTest.keyClicks(field, words)
        QtTest.QTest.keyClick(field, QtCore.Qt.Key.Key_Return)
        QtWidgets.QApplication.processEvents()
        QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    page.apply()
    c = w.cfg["channels"][1]
    assert (c["name"], c["input"], c["description"]) == ("Running", "ai12", "at the wheel"), page.msg.text()
    assert w.engine.device.cfg["channels"][1]["input"] == "ai12" and w.engine.listening


@no_recording
def test_an_input_that_the_board_does_not_have_is_refused(window):
    w, page = window, window.pages.widget(PAGES.index("Channels"))
    w.until(lambda: w.engine.listening)
    before = [dict(c) for c in w.cfg["channels"]]
    for words, why in (("ai99", "ai0 to ai31"), ("5", "for example ai5"), ("Dev1/ai5", "for example ai5"), ("", "no input")):
        page.table.item(1, 3).setText(words)
        assert why in page.msg.text()  # as soon as it is typed
        page.apply()
        assert "input" in page.msg.text() and w.cfg["channels"] == before and w.engine.listening
    page.table.item(1, 3).setText("ai31")
    assert not page.msg.text()


@no_recording
def test_the_row_that_is_being_changed_is_the_one_to_remove(window):
    from PySide6 import QtCore, QtGui, QtWidgets
    page = window.pages.widget(PAGES.index("Channels"))
    page.table.selectRow(0)
    QtWidgets.QApplication.sendEvent(page.table.cellWidget(1, 1).tick, QtGui.QFocusEvent(QtCore.QEvent.Type.FocusIn))
    page._remove()
    assert page.table.rowCount() == 1 and page._text(0, 2) == "shutter"


@no_recording
def test_the_highest_rate_follows_the_channels_in_the_table(window, tmp_path):
    from pyris.engine.sampling import InputLimits
    w, page = window, window.pages.widget(PAGES.index("Channels"))
    w.until(lambda: w.engine.listening)
    w.engine.device.limits = InputLimits("NI board", 2e6, 1e6)
    w.show_page("Channels")
    n = page.table.rowCount()

    def words():
        w.until(lambda: True)
        return page.fastest._label.text()
    assert f"with {n} channels: {int(1e6 / n):,} Hz for each" in words()
    page._add()  # before Apply, and whether it is saved or shown does not matter
    page.table.cellWidget(n, 0).tick.setChecked(False)
    page.table.cellWidget(n, 1).tick.setChecked(False)
    assert f"with {n + 1} channels: {int(1e6 / (n + 1)):,} Hz" in words()
    page.table.selectRow(n)
    page._remove()
    assert f"with {n} channels" in words()
    # a board that cannot do what is set
    w.engine.device.limits = InputLimits("NI board", 2e4, w.engine.rate * (n + 0.5))
    page.table.cellWidget(0, 0).tick.setFocus()
    page._add({"name": "one more", "input": "ai30"})
    assert "too fast" in words()
    before = [c["name"] for c in w.engine.cfg["channels"]]
    page.apply()
    assert "too fast" in page.msg.text() and before == [c["name"] for c in w.engine.cfg["channels"]] and w.engine.listening


@no_recording
def test_the_highest_rate_is_beside_the_sampling_rate(window, tmp_path):
    from pyris.engine.sampling import InputLimits
    w = window
    w.until(lambda: w.engine.listening)
    w.engine.device.limits = InputLimits("NI board", 2e6, 1e6)
    w.show_page("Settings")
    w.settings.nav.setCurrentRow([s[0] for s in w.settings.sections].index("Board"))
    n = len(w.engine.cfg["channels"])
    label = w.rate_tip.field.box.layout().itemAt(0).widget()
    assert f"up to {int(1e6 / n):,} Hz with {n} channels" in label.toolTip() + label.text()
    w.rate_tip.rate.setValue(1e6 / n + 1000)
    w.settings.apply()
    assert "too fast" in w.settings.msg.text() and "_pending" not in w.engine.cfg
    w.rate_tip.rate.setValue(1000 + w.rate_tip.rate.value() // 100)
    w.settings.apply()
    assert "Restart" in w.settings.msg.text()


@no_recording
def test_what_is_saved_is_also_shown(window):
    w = window
    w.until(lambda: w.engine.listening)
    page = w.channels
    show, save = (page.table.cellWidget(1, c).tick for c in (0, 1))
    save.click()
    show.click()
    assert not save.isChecked() and not show.isChecked()
    page.apply()
    assert w.shown == [0]
    show, save = (page.table.cellWidget(1, c).tick for c in (0, 1))
    save.click()
    assert show.isChecked()
    page.apply()
    assert w.shown == [0, 1] and w.cfg["channels"][1]["save"]
    show, save = (page.table.cellWidget(1, c).tick for c in (0, 1))
    show.click()  # saved and not seen is possible too
    assert save.isChecked() and not show.isChecked()


@no_recording
def test_the_device_stands_beside_the_input(window):
    from PySide6 import QtCore
    page = window.channels
    head = page.table.horizontalHeader()
    assert [page.table.horizontalHeaderItem(head.logicalIndex(v)).text() for v in range(3, 7)] == ["Input", "Device", "Module", "Values"]
    assert "simulated" in page.table.item(0, 7).text() and not page.table.item(0, 7).flags() & QtCore.Qt.ItemFlag.ItemIsEditable
    window.show_page("Channels")
    assert [page.parts.tabs.tabText(k) for k in range(2)] == ["Inputs", "Outputs"]


@no_recording
def test_inputs_are_tested_beside_the_table_of_the_channels(window):
    w = window
    w.show_page("Channels")
    page, tests = w.channels, w.channels.inputs
    w.until(lambda: tests.status.text().startswith("Listening"))
    assert [tests.table.item(r, 1).text() for r in range(tests.table.rowCount())] == ["ai0", "ai1"]
    w.until(lambda: all(tests.table.item(r, c).text() != "–" for r in range(2) for c in (2, 3, 4)))
    assert float(tests.table.item(0, 3).text()) <= float(tests.table.item(0, 4).text())
    page.table.setCurrentCell(1, 3)  # the row that is changed is the one that is seen
    assert tests.table.currentRow() == 1 and "Running" in tests.plot.getAxis("left").labelText
    w.until(lambda: tests.curve.xData is not None and len(tests.curve.xData) > 10)
    page._add({"name": "Lick", "input": "ai5"})
    page.apply()
    w.until(lambda: tests.table.rowCount() == 3 and tests.table.item(2, 2).text() != "–")
    assert tests.table.currentRow() == 1  # still the same input
    w.stop_btn.click()
    w.until(lambda: "Press Listen" in tests.status.text())
    assert tests.table.item(0, 2).text() == "–"
