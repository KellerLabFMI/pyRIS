"""The button beside a stack ID copies the number alone."""

import pytest
from test_acquire_layout import window  # noqa: F401
from test_auxrec_window import window as aux_window  # noqa: F401
from test_twophoton_lost_frames import record
from test_twophoton_lost_frames import window as twophoton_window  # noqa: F401

from pyris.engine.files import stack_id_of


@pytest.fixture
def clipboard():
    from PySide6 import QtWidgets
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    app.clipboard().setText("before")
    return app.clipboard()


def button(table, row, column):
    from pyris.gui.theme import CopyIds
    cell = table.cellWidget(row, column)
    return None if cell is None else cell.findChild(CopyIds)


def test_the_number_in_a_name():
    assert stack_id_of("S1-T350012") == 350012 and stack_id_of("(not started)") is None and stack_id_of("") is None
    assert stack_id_of("behaviour_20261225_043100") is stack_id_of("behaviour_20261225_043100_2") is None  # started by hand: a date and a time


def test_name_with_button(clipboard):
    from pyris.gui.theme import RecordingName
    name = RecordingName()
    name.show()
    assert not name.copy.isVisible()
    name.set("S1-T350000 to S1-T350002", [350000, 350001, 350002])
    assert name.copy.isVisible()
    name.copy.click()
    assert clipboard.text() == "350000, 350001, 350002"
    name.clear()
    assert not name.copy.isVisible() and name.text() == ""
    name.deleteLater()


def test_widefield_recording_in_several_files(window, clipboard, monkeypatch):  # noqa: F811
    from pyris.gui.main_window import PAGES
    w = window
    w.mouse.id.setText("M-1")
    w.cfg["storage"]["max_file_min"] = 1.5 / 60
    w.duration.setValue(3.0)
    assert not w.rec_name.copy.isVisible()
    w._record()
    for _ in range(200):
        w.pump(0.05)
        if w.rec_name.ids():
            break
    first = w.rec_name.ids()[0]
    w.rec_name.copy.click()  # while it records
    assert w.engine.state == "recording" and clipboard.text() == str(first)
    for _ in range(400):
        w.pump(0.05)
        if w.engine.state == "idle":
            break
    w.pump()
    files = w.engine.last_result["files"]
    assert len(files) > 1 and w.rec_name.ids() == [stack_id_of(f) for f in files]
    w.rec_name.copy.click()
    assert clipboard.text() == ", ".join(str(stack_id_of(f)) for f in files)

    w.nav.setCurrentRow(PAGES.index("Recordings"))
    w.pump()
    for row, file in enumerate(reversed(files)):  # newest first
        button(w.session.table, row, 0).click()
        assert clipboard.text() == str(stack_id_of(file))
    w.session.add_failed("test")  # no stack ID, nothing to copy
    assert button(w.session.table, 0, 0) is None and w.session.table.text(0, "status") == "Failed"

    w.nav.setCurrentRow(PAGES.index("Playback"))
    for _ in range(100):
        w.pump(0.05)
        if w.playback.name.ids():
            break
    page, shown = w.playback, w.playback.name.text()
    assert shown == files[-1]
    other = next(r for r in range(len(files)) if page.table.item(r, 0).text() != shown)
    button(page.table, other, 0).click()
    assert clipboard.text() == str(stack_id_of(page.table.item(other, 0).text()))
    w.pump()
    assert page.name.text() == shown  # copying opens nothing
    page.grab()  # on a selected row it has the colour of the text there
    for r in range(len(files)):
        assert button(page.table, r, 0)._role == ("on_accent" if page.table.item(r, 0).text() == shown else "text")
    page.name.copy.click()
    assert clipboard.text() == str(stack_id_of(shown))

    w._live()
    assert w.rec_name.text() == "" and not w.rec_name.copy.isVisible()
    w.engine.stop()
    w.pump(1)


def test_auxiliary_recorder(aux_window, clipboard):  # noqa: F811
    w = aux_window
    w.until(lambda: w.table.rowCount() == 1)
    button(w.table, 0, 0).click()
    assert clipboard.text() == "1"


def test_twophoton_recording(twophoton_window, clipboard):  # noqa: F811
    w, seen = twophoton_window, []
    running = w._show_recording
    w._show_recording = lambda: (running(), seen.append((w.rec_name.text(), w.rec_name.ids(), w.counter.text())))
    record(w)
    assert seen and all(name == "S1-T1" and ids == [1] and text.endswith("frames saved") for name, ids, text in seen)
    w.rec_name.copy.click()
    assert clipboard.text() == "1" and w.rec_name.text() == "S1-T1"
    w._lost_box.close()
