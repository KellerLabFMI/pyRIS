"""The subject ID of the Acquire page, the session details that can be hidden, and files of another mouse."""

import numpy as np
import pytest
from test_acquire_layout import window  # noqa: F401
from test_twophoton_engine import make

from pyris.engine.files import records_folder, subject_of
from pyris.engine.playback import Region
from pyris.engine.twophoton.engine import TwoPhotonEngine
from pyris.engine.twophoton.rois import mouse_doubt, save_rois


def test_when_the_mouse_of_a_file_is_doubtful():
    assert mouse_doubt("f", "M1", "M1") == ""
    assert "M1" in mouse_doubt("f", "M1", "M2") and "M2" in mouse_doubt("f", "M1", "M2")
    assert mouse_doubt("f", "M1", "") and mouse_doubt("f", "", "M1") and mouse_doubt("f", "", "")


def test_hidden_details_are_kept_but_not_saved(window):  # noqa: F811
    w, s = window, window.session
    w.cfg["session_info"].update(subject_id="OLD", experimenter="Zoe", project="p", notes="old note")
    w.cfg["_profile"] = "Tester"
    w.notes.setText("a note")
    s.load()
    assert not s.form.isVisibleTo(s) and w.note_field.isHidden() and w.note() == ""
    assert w.engine.session == {"subject_id": "", "experimenter": "Tester"}  # not the last mouse
    w.mouse.id.setText("M-1")
    w.cfg["display"]["session_details"] = True
    w._display_settings_changed()
    assert s.form.isVisibleTo(s) and not w.note_field.isHidden() and w.note() == "a note"
    assert w.engine.session["subject_id"] == "M-1" and w.engine.session["experimenter"] == "Zoe"
    assert w.engine.session["project"] == "p" and w.engine.session["notes"] == "old note"
    assert "_acq.json" in s.current.text()  # it is off: nobody may think that the details are saved
    w.cfg["storage"]["save_details"] = True
    s.refresh()
    assert "M-1" in s.current.text()
    w.cfg["display"]["session_details"] = False
    w._display_settings_changed()
    assert w.engine.session == {"subject_id": "M-1", "experimenter": "Tester"} and w.cfg["session_info"]["project"] == "p"
    w.cfg["_profile"] = ""  # else closing asks whether to keep the changes


def test_a_wrong_subject_id_is_told_and_not_used(window):  # noqa: F811
    m = window.mouse
    m.id.setText("M-1")
    m.id.setText("M 1/2")
    assert not m.error.isHidden() and window.engine.session["subject_id"] == ""
    m.id.setText("M-12")
    assert m.error.isHidden() and window.engine.session["subject_id"] == "M-12"


def test_record_without_a_mouse_asks(window, monkeypatch):  # noqa: F811
    from PySide6 import QtWidgets
    asked, started = [], []
    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", lambda box: asked.append(box.text()))
    monkeypatch.setattr(QtWidgets.QMessageBox, "clickedButton", lambda box: None)
    monkeypatch.setattr(window.engine, "start_recording", lambda *a, **k: started.append(a) or (_ for _ in ()).throw(RuntimeError("enough")))
    window.show_page("Optics")
    window._record()
    assert len(asked) == 1 and "subject ID" in asked[0] and not started and window.pages.currentIndex() == 0
    window.mouse.id.setText("M-1")
    window._record()
    assert len(asked) == 1 and len(started) == 1


@pytest.fixture
def bar(tmp_path, monkeypatch):
    from PySide6 import QtWidgets

    from pyris.gui.twophoton.window import TwoPhotonWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    asked, answer = [], [False]
    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", lambda box: asked.append(box.text()))
    monkeypatch.setattr(QtWidgets.QMessageBox, "clickedButton", lambda box: next(
        (b for b in box.buttons() if (box.buttonRole(b) == QtWidgets.QMessageBox.ButtonRole.AcceptRole) == answer[0]), None))
    e = TwoPhotonEngine(make(tmp_path))
    e.wait_ready()
    w = TwoPhotonWindow(e)
    yield w, asked, answer
    w._may_close = True
    w.close()
    app.processEvents()


def test_files_of_another_mouse(bar):
    w, asked, answer = bar
    e, full = w.engine, (w.engine.sensor.width, w.engine.sensor.height)
    about = records_folder(e.cfg)
    about.mkdir(parents=True, exist_ok=True)
    at = {"position": {"x": 1.0, "y": 2.0, "z_fine": 3.0}}
    for name, mouse in (("a", "M1"), ("b", "M1"), ("c", ""), ("d", "")):
        save_rois(about / f"{name}_rois.json", (0, 0, *full), full, None, {**at, "mouse": mouse})
    e.session["subject_id"] = "M1"
    w.locations.load(about / "a_rois.json")
    assert not asked and not w.locations.own and [x.name for x in e.finder._others] == ["b"] and w.locations.place().name == "a"
    w.locations.close_file.click()
    assert w.locations.own and w.locations.place() is None and e.finder.file is None and e.reference is None
    for mouse, name in (("M2", "a"), ("M1", "c"), ("", "a"), ("", "c")):  # another one, none in the file, none here, none at all
        e.session["subject_id"] = mouse
        asked.clear()
        answer[0] = False
        w.locations.load(about / f"{name}_rois.json")
        assert len(asked) == 1 and w.locations.own
        answer[0] = True
        w.locations.load(about / f"{name}_rois.json")
        assert not w.locations.own and w.locations.place().name == name
        w.locations.close_file.click()
    w.locations.load(about / "c_rois.json")
    assert e.finder._others == []  # c and d are of the same day, but nobody knows of which mouse


def test_recordings_in_the_list_of_a_file_can_be_compared(bar):
    """Each has a reference image of its own; the drawn ROIs and where the file was found stay."""
    from PySide6 import QtWidgets
    w, asked, _ = bar
    e, full = w.engine, (w.engine.sensor.width, w.engine.sensor.height)
    about = records_folder(e.cfg)
    about.mkdir(parents=True, exist_ok=True)
    image = np.random.default_rng(1).integers(0, 2000, full[::-1]).astype(np.uint16)
    for name, x in (("a", 0.0), ("b", 80.0)):
        save_rois(about / f"{name}_rois.json", (0, 0, *full), full, {"ch525": [image]},
                  {"position": {"x": x, "y": 0.0, "z_fine": 150.0}, "mouse": "M1"})
    e.session["subject_id"] = "M1"
    e.set_regions([Region("mine", "circle", 100, 100, radius=5)])
    w.locations.load(about / "a_rois.json")
    e.finder.here_it_is()
    anchor, names = e.finder.anchor, [p.name for p in w.locations._map().locations]
    assert not w.locations.own and anchor is not None and "b" in names
    w.locations.table.selectRow(names.index("b"))
    QtWidgets.QApplication.processEvents()
    assert e.finder.file["path"].name == "b_rois.json" and e.finder.anchor is anchor and [r.name for r in e.regions] == ["mine"]
    assert e.finder.away()["x"] == pytest.approx(80, abs=0.1) and w.locations.place().name == "b" and not asked


def test_the_subject_of_recordings_from_before_is_still_known():
    assert subject_of({"subject_id": "S-1"}) == subject_of({"mouse_id": "S-1"}) == "S-1"
    assert subject_of({}) == subject_of(None) == subject_of({"subject_id": ""}) == ""
