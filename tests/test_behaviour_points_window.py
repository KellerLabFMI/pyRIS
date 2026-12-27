"""The window in which body parts are clicked in still images, with simulated devices."""

import time

import numpy as np
import pytest
from test_behaviour_window import make  # noqa: F401 (a fixture)

from pyris.engine.behaviour import training
from pyris.engine.behaviour.labels import COMMON

CORNER, FUR = (230.0, 226.0), (150.0, 100.0)  # places in the simulated image that do not move


@pytest.fixture
def opened(make):  # noqa: F811
    def opened(**simulation):
        w = make(tracking={"model": ""}, **{"first_s": 60, **simulation})
        w.until(lambda: w.engine.latest() is not None and w._size)
        assert w.points_window is None
        w.add_btn.click()
        w.until(lambda: w.points_window.still is not None)
        return w, w.points_window
    return opened


def names(menu) -> list[str]:
    return [a.text() for a in menu.actions() if a.text()]


def choose(menu, text):
    next(a for a in menu.actions() if a.text() == text).trigger()


def hollow(p, part) -> bool:
    from PySide6 import QtCore
    return p._marks[part].brush.style() == QtCore.Qt.BrushStyle.NoBrush


def test_a_click_a_name_and_it_is_followed(opened):
    w, p = opened()
    assert p.isVisible() and p.which.text() == "Image 1 of 1" and "not saved yet" in p.file.text() and not p.send_btn.isEnabled()
    image = p.still.image
    p.image.clicked.emit(CORNER[0] + 0.5, CORNER[1] + 0.5)
    assert names(p.menu) == [n.replace("_", " ") for n in COMMON]  # a list to choose from, and a field for another name
    choose(p.menu, "eye")
    w.until(lambda: w.engine.tracker.get("parts") == ["eye"] and len(w.points.data) == 1)
    assert abs(w.points.data[0]["x"] - 0.5 - CORNER[0]) < 1 and w.follow.isChecked() and p.still.image is image  # the still image stays
    p.image.clicked.emit(FUR[0] + 0.5, FUR[1] + 0.5)
    p.own_name.setText("my patch")
    p.own_name.returnPressed.emit()
    w.until(lambda: w.engine.tracker["parts"] == ["eye", "my_patch"] and w.parts_table.rowCount() == 2)
    assert list(p.parts.boxes) == ["eye", "my_patch"] and "saved" in p.file.text() and set(p._marks) == {"eye", "my_patch"} and not hollow(p, "eye")
    assert w.engine.labels.read()[p.still.file] == {"eye": CORNER, "my_patch": FUR} and w.sure_field.isVisibleTo(w)
    p.parts.boxes["eye"].setChecked(False)
    w.until(lambda: w.engine.tracker["parts"] == ["my_patch"])
    assert w.engine.labels.parts() == ["eye", "my_patch"]


def test_marks_are_moved_and_taken_away(opened, monkeypatch):
    from PySide6 import QtWidgets
    w, p = opened()
    p.place("eye", *CORNER)
    p.place("tail base", *FUR)
    w.until(lambda: set(p._marks) == {"eye", "tail_base"})
    mark = p._marks["eye"]
    mark.setPos(300.5, 200.5)
    mark.sigPositionChangeFinished.emit(mark)
    assert w.engine.labels.read()[p.still.file]["eye"] == (300, 200)
    w.until(lambda: p._marks["eye"] is not mark)
    p.image.clicked.emit(302.0, 201.0)  # near the mark: what can be done with it
    assert names(p.menu) == ["Eye cannot be seen in this image", "Rename eye…"]
    monkeypatch.setattr(QtWidgets.QInputDialog, "getText", lambda *a, **k: ("tail base", True))
    p.rename("eye")
    assert "already" in p.note.text() and w.engine.labels.parts() == ["eye", "tail_base"]
    monkeypatch.setattr(QtWidgets.QInputDialog, "getText", lambda *a, **k: ("left ear", True))
    p.rename("eye")
    assert w.engine.labels.read()[p.still.file] == {"left_ear": (300, 200), "tail_base": FUR} and p.note.text() == ""
    p.not_here("left_ear")
    assert w.engine.labels.parts() == ["tail_base"] and set(p._marks) == {"tail_base"}
    answer = ["Cancel"]
    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", lambda box: 0)
    monkeypatch.setattr(QtWidgets.QMessageBox, "clickedButton", lambda box: next(b for b in box.buttons() if b.text() == answer[0]))
    p.remove_image()
    assert len(p.stills) == 1
    answer[0] = "Delete"
    p.delete_part("tail_base")
    assert w.engine.labels.read() == {p.still.file: {}} and p.known() == []
    p.remove_image()  # nothing is lost now: it does not ask
    assert p.still is None and not list(w.engine.labels.folder.glob("*.png")) and p.which.text() == "No image"
    w.until(lambda: w.engine.tracking_status == "off")


def test_the_size_of_the_marks_can_be_set(opened):
    w, p = opened()
    p.place("eye", *CORNER)
    w.until(lambda: len(w.points.data) == 1 and set(p._marks) == {"eye"})
    assert w.marker.value() == 11 and w.points.boundingRect() is not None

    def seen(item) -> float:
        """Pixels of the screen."""
        return item.sceneBoundingRect().width()
    before = seen(p._marks["eye"]), w.points.pixelPadding()
    w.marker.setValue(40)
    w.until(lambda: seen(p._marks["eye"]) > 2 * before[0])
    count = w._count
    w.until(lambda: w._count != count and len(w.points.data) == 1)  # the next image has it too
    assert w.points.opts["size"] == 40 == w.cfg["display"]["marker_px"] and w.points.pixelPadding() > 2 * before[1]
    p.image.clicked.emit(CORNER[0] + 0.5 + 15 * p.image.vb.viewPixelSize()[0], CORNER[1] + 0.5)  # on the large mark
    assert names(p.menu)[0] == "Eye cannot be seen in this image"


def test_images_of_a_recording_with_proposals(opened, tmp_path):
    w, p = opened()
    w.engine.set_saving(images="all")
    w.engine.record_by_hand(True)
    w.until(lambda: w.engine.state == "recording" and w.engine.now["images"] > 30)
    p.take_from(w.engine.folder() / f"{w.engine._current.base}_eye.avi")
    assert "not complete yet" in p.note.text() and len(p.stills) == 1  # an open file would not get its name
    w.engine.record_by_hand(False)
    w.until(lambda: w.engine.recordings)
    name = w.engine.recordings[0]["base"]
    p.place("eye", *CORNER)
    p.place("ear", *FUR)
    p.from_btn.menu().aboutToShow.emit()
    assert names(p.from_btn.menu())[0].startswith(f"{name}, ")
    p.number.setValue(4)
    p.from_btn.menu().actions()[0].trigger()
    w.until(lambda: len(p.stills) == 5 and p.at == 1)
    assert w.cfg["training"]["images"] == 4 and all(s.file.startswith(f"{name}_eye_") and not s.saved for s in p.stills[1:])
    w.until(lambda: set(p.still.proposed) == {"eye", "ear"} and set(p._marks) == {"eye", "ear"})
    assert np.abs(np.subtract(p.still.proposed["eye"], CORNER)).max() < 2 and hollow(p, "eye") and "proposals" in p.hint.text()
    p.image.clicked.emit(p.still.proposed["ear"][0] + 0.5, p.still.proposed["ear"][1] + 0.5)
    assert names(p.menu) == ["Ear is here", "Ear cannot be seen in this image"]
    choose(p.menu, "Ear cannot be seen in this image")
    p.next_btn.click()
    first = p.stills[1]
    assert p.at == 2 and first.saved and set(first.points) == {"eye"} and set(w.engine.labels.read()[first.file]) == {"eye"}
    w.until(lambda: len(p.still.proposed) == 2)
    p.on_btn.click()  # without saving
    p.back_btn.click()
    assert p.at == 2 and not p.still.saved
    for _ in range(3):
        w.until(lambda: len(p.still.proposed) == 2 or p.still.saved)
        p.next_btn.click()
    assert p.at == 4 and "last image" in p.note.text() and "saved in 5" in p.note.text()
    p.take_from(tmp_path / "nothing.avi")
    w.until(lambda: "nothing.avi" in p.note.text() and not p._choose.busy and p.note._dot.isVisible())
    p.close()
    w.add_btn.click()  # again: with what is there, and one more still image
    w.until(lambda: len(p.stills) == 6 and p.at == 5)
    assert sum(s.saved for s in p.stills) == 5 and p.stills[0].points == {"eye": CORNER, "ear": FUR}


def test_to_the_computer_that_trains_and_back(opened, tmp_path, monkeypatch):
    import pupil_points
    monkeypatch.setattr(training.Training, "LOOK_S", 0.05)
    w, p = opened()
    nas = tmp_path / "nas"
    nas.mkdir()
    assert not w.training.isVisibleTo(w)
    p.folder.setText(str(nas))
    p.folder.editingFinished.emit()
    w.until(lambda: p.training.status.text() == "Nothing was sent yet" and "at least 4 images" in p.send_btn.toolTip())
    for k in range(4):
        if k:
            p.take_still()
        p.place("nose", *CORNER)
        p.place("tail", *FUR)
    w.until(lambda: p.send_btn.isEnabled())
    p.send_btn.click()
    w.until(lambda: "4 images are waiting" in p.training.status.text() and w.training.isVisibleTo(w))
    there = training.Shared(nas, training.sets(nas)[0])
    there.give(there.request(), pupil_points.FILE.read_bytes(), {"off_px": 1.24})
    there.say(there.request(), "done")
    w.until(lambda: p.training.status.text() == "New network: 2 body parts, 4 images, off by 1.2 px (median)" and p.training.use_btn.isVisibleTo(p))
    w.engine.record_by_hand(True)
    w.until(lambda: w.engine.state == "recording")
    w.training.use_btn.click()
    w.until(lambda: "after this recording" in w.training.status.text())
    assert w.cfg["tracking"]["model"] == ""
    w.engine.record_by_hand(False)
    w.until(lambda: w.engine.tracker.get("name") and "nose" in w.engine.tracker["parts"])
    w.until(lambda: not w.training.use_btn.isVisibleTo(w))
    assert w.model.currentText().endswith(".onnx") and w.engine.tracker["clicked"] == ["tail"] and w.method.currentData() == "network"
    w.until(lambda: not p.parts.boxes["nose"].isEnabled() and p.parts.boxes["tail"].isEnabled())  # the network follows it
    p.take_still()
    w.until(lambda: w.engine.still[0] == p.still.file and "nose" in p.still.proposed
            and np.allclose(p.still.proposed["nose"], w.engine.still[1]["nose"][:2]))  # what the network finds is proposed, to make it better


def test_without_a_camera_image(make, tmp_path):  # noqa: F811
    w = make(tracking={"model": ""}, first_s=60)
    w.until(lambda: w.engine.listening)
    w._stop()
    w.until(lambda: not w.engine.listening)
    w.add_btn.click()
    p = w.points_window
    assert p.still is None and "gives no image" in p.note.text() and not p.next_btn.isEnabled()
    p.image.clicked.emit(10.0, 10.0)
    assert p.menu is None


def test_only_the_newest_question_is_answered():
    from pyris.gui.behaviour.points import Beside
    got, b = [], Beside("test")
    b.ask(lambda halt: halt.wait(5), lambda v: got.append("old"))
    b.ask(lambda halt: 7, got.append)
    end = time.monotonic() + 5
    while b.busy and time.monotonic() < end:
        assert b.poll() is None
        time.sleep(0.005)
    assert got == [7]
    b.ask(lambda halt: 1 / 0, got.append)
    while b.busy and time.monotonic() < end:
        error = b.poll()
        time.sleep(0.005)
    assert isinstance(error, ZeroDivisionError) and got == [7]
