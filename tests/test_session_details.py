"""The mouse ID of the Acquire page, the session details that can be hidden, and ROI files of another mouse."""

import json

import numpy as np
import pytest
from test_acquire_layout import window  # noqa: F401
from test_twophoton_engine import make

from pyris.engine.playback import Region
from pyris.engine.twophoton.engine import TwoPhotonEngine
from pyris.engine.twophoton.rois import load_rois, mouse_doubt, save_rois


def test_when_the_mouse_of_a_file_is_doubtful():
    assert mouse_doubt("f", "M1", "M1") == ""
    assert "M1" in mouse_doubt("f", "M1", "M2") and "M2" in mouse_doubt("f", "M1", "M2")
    assert mouse_doubt("f", "M1", "") and mouse_doubt("f", "", "M1") and mouse_doubt("f", "", "")


def test_hidden_details_are_kept_but_not_saved(window):  # noqa: F811
    w, s = window, window.session
    w.cfg["session_info"].update(mouse_id="OLD", experimenter="Zoe", project="p", notes="old note")
    w.cfg["_profile"] = "Tester"
    w.notes.setText("a note")
    s.load()
    assert not s.form.isVisibleTo(s) and w.note_field.isHidden() and w.note() == ""
    assert w.engine.session == {"mouse_id": "", "experimenter": "Tester"}  # not the last mouse
    w.mouse.id.setText("M-1")
    w.cfg["display"]["session_details"] = True
    w._display_settings_changed()
    assert s.form.isVisibleTo(s) and not w.note_field.isHidden() and w.note() == "a note"
    assert w.engine.session["mouse_id"] == "M-1" and w.engine.session["experimenter"] == "Zoe"
    assert w.engine.session["project"] == "p" and w.engine.session["notes"] == "old note"
    assert "_acq.json" in s.current.text()  # it is off: nobody may think that the details are saved
    w.cfg["storage"]["save_details"] = True
    s.refresh()
    assert "M-1" in s.current.text()
    w.cfg["display"]["session_details"] = False
    w._display_settings_changed()
    assert w.engine.session == {"mouse_id": "M-1", "experimenter": "Tester"} and w.cfg["session_info"]["project"] == "p"
    w.cfg["_profile"] = ""  # else closing asks whether to keep the changes


def test_a_wrong_mouse_id_is_told_and_not_used(window):  # noqa: F811
    m = window.mouse
    m.id.setText("M-1")
    m.id.setText("M 1/2")
    assert not m.error.isHidden() and window.engine.session["mouse_id"] == ""
    m.id.setText("M-12")
    assert m.error.isHidden() and window.engine.session["mouse_id"] == "M-12"


def test_record_without_a_mouse_asks(window, monkeypatch):  # noqa: F811
    from PySide6 import QtWidgets
    asked, started = [], []
    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", lambda box: asked.append(box.text()))
    monkeypatch.setattr(QtWidgets.QMessageBox, "clickedButton", lambda box: None)
    monkeypatch.setattr(window.engine, "start_recording", lambda *a: started.append(a) or (_ for _ in ()).throw(RuntimeError("enough")))
    window.nav.setCurrentRow(5)
    window._record()
    assert len(asked) == 1 and "mouse ID" in asked[0] and not started and window.nav.currentRow() == 0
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


def test_roi_files_of_another_mouse(bar, tmp_path):
    w, asked, answer = bar
    e, full = w.engine, (w.engine.sensor.width, w.engine.sensor.height)
    region, at = Region("1", "circle", 100, 100, radius=5), {"position": {"x": 1.0, "y": 2.0, "z_fine": 3.0}}
    for name, mouse in (("a", "M1"), ("b", "M1"), ("c", ""), ("d", "")):
        save_rois(tmp_path / f"{name}_rois.json", [region], (0, 0, *full), full, None, {**at, "mouse": mouse})
    e.session["mouse_id"] = "M1"
    w.rois.load(tmp_path / "a_rois.json")
    assert not asked and len(e.regions) == 1 and [x.name for x in e.finder._others] == ["b"]
    w.rois.set_regions([])
    for mouse, name in (("M2", "a"), ("M1", "c"), ("", "a"), ("", "c")):  # another one, none in the file, none here, none at all
        e.session["mouse_id"] = mouse
        asked.clear()
        answer[0] = False
        w.rois.load(tmp_path / f"{name}_rois.json")
        assert len(asked) == 1 and not e.regions
        answer[0] = True
        w.rois.load(tmp_path / f"{name}_rois.json")
        assert len(e.regions) == 1
        w.rois.set_regions([])
    assert e.finder._others == []  # c and d are of the same day, but nobody knows of which mouse


def test_saving_rois_without_a_mouse_asks(bar, tmp_path):
    w, asked, answer = bar
    e = w.engine
    e.cfg["save_folder"] = str(tmp_path / "out")
    w.rois.set_regions([Region("1", "circle", 100, 100, radius=5)])

    def saved():
        return sorted(tmp_path.rglob("2*_rois.json"))
    w.rois._save()
    assert len(asked) == 1 and not saved()
    answer[0] = True
    w.rois._save()
    [file] = saved()
    assert len(asked) == 2 and load_rois(file)["stage"]["mouse"] == ""
    file.unlink()
    e.session["mouse_id"] = "M1"
    w.rois._save()
    assert len(asked) == 2 and json.loads(saved()[0].read_text(encoding="utf-8"))["stage"]["mouse"] == "M1"


def test_playback_asks_too(bar, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from PySide6 import QtWidgets
    w, asked, answer = bar
    p, file, out = w.playback, tmp_path / "a_rois.json", tmp_path / "b_rois.json"
    save_rois(file, [Region("1", "circle", 50, 50, radius=5)], (0, 0, 100, 100), (100, 100), None, {"mouse": "M1"})
    movie = SimpleNamespace(sensor_region=lambda: (0, 0, 100, 100), full_field=lambda: (100, 100), width=100, height=100, suffix="ch525")
    monkeypatch.setattr(p, "_rec", SimpleNamespace(base="S1-T1", movies=[movie], layers=1, layer=0, records=tmp_path,
                                                   mouse="M2", meta={}))
    monkeypatch.setattr(p, "_regions_changed", lambda *a: None)
    monkeypatch.setattr(QtWidgets.QFileDialog, "getOpenFileName", lambda *a: (str(file), ""))
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *a: (str(out), ""))
    try:
        p._choose_rois()
        assert len(asked) == 1 and "M1" in asked[0] and "M2" in asked[0] and not p.regions
        answer[0] = True
        p._choose_rois()
        assert len(asked) == 2 and len(p.regions) == 1
        p._save_rois()
        assert len(asked) == 2 and load_rois(out)["stage"]["mouse"] == "M2"
        out.unlink()
        p._rec.mouse, answer[0] = "", False
        p._save_rois()
        assert len(asked) == 3 and not out.exists()
    finally:
        p._rec, p.regions = None, []


def test_recordings_in_the_list_of_a_file_can_be_compared(bar, tmp_path):
    """Each has a reference image of its own; the drawn ROIs and where the file was found stay."""
    w, asked, _ = bar
    e, full = w.engine, (w.engine.sensor.width, w.engine.sensor.height)
    image = np.random.default_rng(1).integers(0, 2000, full[::-1]).astype(np.uint16)
    for name, x in (("a", 0.0), ("b", 80.0)):
        save_rois(tmp_path / f"{name}_rois.json", [Region(name, "circle", 100, 100, radius=5)], (0, 0, *full), full, {"ch525": [image]},
                  {"position": {"x": x, "y": 0.0, "z_fine": 150.0}, "mouse": "M1"})
    e.session["mouse_id"] = "M1"
    w.rois.load(tmp_path / "a_rois.json")
    e.finder.here_it_is()
    anchor, names = e.finder.anchor, [p.name for p in w.locations._map().locations]
    assert not w.locations.own and anchor is not None and "b" in names
    w.locations.table.selectRow(names.index("b"))
    w.locations.update_state()
    w.locations.look.click()
    assert e.finder.file["path"].name == "b_rois.json" and e.finder.anchor is anchor and [r.name for r in e.regions] == ["a"]
    assert e.finder.away()["x"] == pytest.approx(80, abs=0.1) and w.locations.place().name == "b" and not asked
