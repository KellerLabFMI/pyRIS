"""The window of the behaviour camera, with simulated devices."""

import copy
import re
import time

import numpy as np
import pupil_points
import pytest

from pyris.engine.behaviour.engine import BehaviourEngine
from pyris.engine.behaviour.settings import BEHAVIOUR, NETWORKS

for library in ("av", "onnxruntime"):
    pytest.importorskip(library, reason="uv sync --extra behaviour-camera")


@pytest.fixture
def make(tmp_path):
    from PySide6 import QtWidgets

    from pyris.gui.behaviour.window import BehaviourWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    made = []

    def make(tracking=None, lab=(), **simulation):
        cfg = copy.deepcopy(BEHAVIOUR)
        cfg.update(save_folder=str(tmp_path / "data"), test_stack_id_folder=str(tmp_path / "ids"), min_free_disk_gb=0, _path=str(tmp_path / "rig.yaml"))
        cfg["training"]["labels_folder"] = str(tmp_path / "labels")
        cfg["simulation"].update({"first_s": 1.0, "high_s": 1.5, "period_s": 60.0, **simulation})
        cfg["tracking"].update(tracking or {"model": "example"})
        cfg["_lab_formats"] = list(lab)
        w = BehaviourWindow(BehaviourEngine(cfg))
        made.append(w)
        w.show()

        def until(done, seconds=20):
            end = time.monotonic() + seconds
            while not done():
                assert time.monotonic() < end, "took too long"
                app.processEvents()
                time.sleep(0.003)
        w.until = until
        return w
    yield make
    for w in made:
        w._may_close = True
        assert w.close() and not any(p.is_alive() for p in (w.engine._camera_process, w.engine._tracking_process) if p is not None)
        w.deleteLater()
    app.processEvents()


def record_by_hand(w):
    """One that begins when the test is ready for it. The simulated start signal does not wait for a slow computer."""
    before = len(w.engine.recordings)
    w.until(lambda: w.engine.state != "recording" and not w.engine.now["images"])  # those of the recording before are not counted
    w.engine.record_by_hand(True)
    w.until(lambda: w.engine.state == "recording" and w.engine.now["images"] > 5)
    w.engine.record_by_hand(False)
    w.until(lambda: len(w.engine.recordings) == w.table.rowCount() == before + 1)


def drawn(line) -> int:
    """Points of a trace: none before its first drawing."""
    return 0 if line.xData is None else len(line.xData)


def test_a_file_format_of_the_lab_is_locked(make):
    w = make(lab=("save.format", "save.quality"))
    w.until(lambda: w.state_shown() == ("idle", "Listening, not saving") and w.what.isEnabled())
    assert not w.format.isEnabled() and "lab-config" in w.format.help


def test_it_listens_by_itself_records_with_the_signal_and_shows_the_points(make):
    w = make()
    w.until(lambda: w.state_shown() == ("idle", "Listening, not saving"))
    w.until(lambda: w.state_shown() == ("active", "Recording") and w.rec_name.text() == "S1-T1" and w.rec_name.ids() == [1])
    locked = w.hand_btn, w.format, w.what, w.method, w.model_field, w.numbers["binning"], w.regions["save"][1], w.folder_edit
    w.until(lambda: not any(x.isEnabled() for x in locked), 1)
    assert w.follow.isEnabled() and w.numbers["max_rate_hz"].isEnabled()  # these never touch the recording
    w.until(lambda: len(w.points.data) == 1 and w.parts_table.item(0, 1).text() != "–")
    spot = w.points.data[0]
    lamp = 0.5 * 744 + 0.05 * 480, 0.42 * 480
    assert abs(spot["x"] - 0.5 - lamp[0]) < 1 and abs(spot["y"] - 0.5 - lamp[1]) < 1 and w.parts_table.boxes[0].text() == "brightest spot"
    w.until(lambda: w.table.rowCount() == 1)
    assert w.table.text(0, "name") == "S1-T1" and w.table.text(0, "status") == "Saved" and w.problem_text() == ""
    w.until(lambda: "GB per hour" in w.f_size.text())
    w.until(lambda: len(w.plots) == 2 and drawn(w.plots[0][2][0]) > 10)
    assert "images per second" in w.tracking_state.text() and "372 x 240" in w.sees.text()


def test_a_body_part_can_be_hidden(make):
    w = make(first_s=60)
    w.until(lambda: len(w.points.data) == 1)
    w.parts_table.boxes[0].setChecked(False)
    w.until(lambda: len(w.points.data) == 0)
    assert not w.plots[0][2][0].isVisible() and w.engine.tracking_status == "ready"
    w.parts_table.boxes[0].setChecked(True)
    w.until(lambda: len(w.points.data) == 1)


def test_contrast_and_colour_of_the_image_as_in_the_other_windows(make, tmp_path):
    w = make(first_s=60)
    w.until(lambda: 0 < w.image.levels()[0] < w.image.levels()[1] < 255)  # Auto contrast, of an image with 8 bits
    assert w.image.auto.isChecked() and w.image.color == "grey"
    next(a for a in w.image.color_btn.menu().actions() if a.text() == "Magma").trigger()
    assert w.image.color == "magma" and w.cfg["display"]["channel_colors"] == {"behaviour camera": "magma"}
    w.image.full_btn.click()
    assert w.image.levels() == (0, 255) and not w.image.auto.isChecked()


def test_by_hand(make):
    w = make(first_s=60)
    w.until(lambda: w.state_shown()[1] == "Listening, not saving")
    w.hand_btn.click()
    w.until(lambda: w.state_shown() == ("active", "Recording by hand") and w.hand_btn.text() == "End recording by hand" and w.hand_btn.isEnabled())
    w.hand_btn.click()
    w.until(lambda: w.table.rowCount() == 1)
    assert w.table.text(0, "name").startswith("behaviour_") and w.hand_btn.text() == "Record by hand"


def test_settings_say_what_happens_to_a_long_recording(make):
    w = make(first_s=60)
    w.until(lambda: w.engine.now["fps"] > 0)
    w.settings.show_field(("storage", "limit_file"))
    box, minutes = w.settings.fields["Storage"]
    words = box.status.text()
    assert words.startswith("The limit is 5 min. A longer recording by hand goes on in a new file, without a gap. With the start signal") and "stack ID" not in words
    assert re.search(r"a file of 5 min has 0\.\d+ GB\.$", words)
    box.widget.setChecked(False)
    assert box.status.text().startswith("No limit: a recording by hand is one file") and not minutes.widget.isEnabled()
    w.settings.apply()
    assert w.cfg["storage"] == {"limit_file": False, "max_file_min": 5.0} and "Applied" in w.settings.msg.text()


def test_stop_asks_first(make, monkeypatch):
    from PySide6 import QtWidgets
    w = make(high_s=30.0)
    w.until(lambda: w.engine.state == "recording")
    answer = ["Go on recording"]
    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", lambda box: 0)
    monkeypatch.setattr(QtWidgets.QMessageBox, "clickedButton", lambda box: next(b for b in box.buttons() if b.text() == answer[0]))
    w._stop()
    assert w.engine.state == "recording"
    answer[0] = "End recording"
    w._stop()
    w.until(lambda: w.engine.recordings and w.state_shown()[1] == "Not listening")
    w.until(lambda: "before the signal went low" in w.problem_text())


def test_the_method_and_its_regions(make):
    w = make(first_s=60)
    w.until(lambda: w.engine.tracking_status == "ready" and w._size)
    assert w.model_field.isVisibleTo(w) and not w.pupil_row.isVisibleTo(w) and not w.pad_field.isVisibleTo(w)
    w.method.setCurrentIndex(w.method.findData("pupil"))
    w.method.activated.emit(w.method.currentIndex())
    w.until(lambda: [b.text() for b in w.parts_table.boxes] == ["pupil"] and len(w.plots) == 3 and w.pupil.isVisible() and w.pupil.rect().width() and w.plots[0][0] == 0)
    truth = 0.12 * 480, 0.27 * 480  # of the diameter
    assert truth[0] < w.pupil.rect().width() < truth[1] and not w.model_field.isVisibleTo(w) and w.pad_field.isVisibleTo(w)
    w.regions["pad"][1].click()
    assert w._drawing == "pad" and w.regions["pad"][1].text() == "Cancel"
    w.image.roi_drawn.emit("rect", 300.0, 420.0, 90.0, 300.0)
    w.until(lambda: [b.text() for b in w.parts_table.boxes] == ["pupil", "whisker pad"])
    assert w.cfg["tracking"]["pupil"]["pad"] == [90, 300, 210, 120] and w.boxes["pad"][0].isVisible() and "210 x 120" in w.regions["pad"][0].text()
    w._region_drawn("rect", 0, 0, 5, 5)  # nothing was asked for
    w.regions["look"][1].click()
    w.image.roi_drawn.emit("rect", 10.0, 10.0, 20.0, 20.0)  # too small
    assert "at least 64 pixels" in w.state_label.text() and w.cfg["tracking"]["region"] is None
    w.regions["pad"][2].click()
    w.until(lambda: [b.text() for b in w.parts_table.boxes] == ["pupil"])


def test_the_pupil_from_the_points_of_a_network(make):
    w = make({"model": str(pupil_points.FILE)}, first_s=60)
    names = lambda: [b.text() for b in w.parts_table.boxes]  # noqa: E731
    w.until(lambda: names() == ["pupil", "right 1", "bottom 2", "left 3", "top 4", "nose"] and w.pupil.isVisible() and w.pupil.rect().width())  # it has no size before the first image
    # its outline shows the points on the edge: they are drawn only if one wants to see them
    assert w.parts_table.shown() == [True, False, False, False, False, True] and [what for what, *_ in w.plots] == [0, "x", "y"]
    assert w.edge_value.text() == "Ellipse through 4 points" and not w.looks.isVisibleTo(w)
    diameter = w.engine._shown.others[0]  # of the image that is drawn: latest() would fetch a newer one, in which the pupil has another size
    assert 0.08 * 480 < diameter < 0.27 * 480 and abs(w.pupil.rect().width() - diameter) < 8
    w.until(lambda: drawn(w.plots[0][2][0]) > 5 and np.nanmax(w.plots[0][2][0].yData) < 0.27 * 480)
    w.parts_table.boxes[2].setChecked(True)
    assert w.cfg["display"]["parts"] == {"bottom_2": True} and w.plots[1][2][2].isVisible() and not w.plots[1][2][1].isVisible()
    for name in ("bottom_2", "top_4"):  # two are left: that is no pupil
        w.edge_menu.boxes[name].click()
    w.until(lambda: names() == ["right 1", "bottom 2", "left 3", "top 4", "nose"] and not w.pupil.isVisible())
    assert w.edge_value.text() == "Not measured" and len(w.plots) == 2 and all(w.parts_table.shown())
    assert [n for n, box in w.edge_menu.boxes.items() if box.isChecked()] == ["right_1", "left_3"] == w.cfg["tracking"]["pupil_points"]
    w.edge_menu.boxes["top_4"].click()
    w.until(lambda: w.pupil.isVisible() and w.edge_value.text() == "Ellipse through 3 points")
    assert w.parts_table.shown() == [True, False, True, False, False, True] and w.problem_text() == ""


def test_a_dark_pupil_without_a_network(make):
    def choose(looks):
        w.looks.setCurrentIndex(w.looks.findData(looks))
        w.looks.activated.emit(w.looks.currentIndex())

    def at_the_pupil():  # that of the simulated eye is bright, and never far from here
        return w.pupil.isVisible() and np.hypot(w.pupil.x() - 0.5 * 744, w.pupil.y() - 0.47 * 480) < 40
    w = make({"method": "pupil"}, first_s=60)
    w.until(at_the_pupil)
    assert w.looks.isVisibleTo(w) and not w.edge_field.isVisibleTo(w)
    choose("dark")
    w.until(lambda: not at_the_pupil())  # what it finds now is a dark spot in the fur
    assert w.cfg["tracking"]["pupil"]["looks"] == "dark"
    choose("bright")
    w.until(at_the_pupil)


def test_a_network_that_comes_with_pyris_is_chosen_by_name(make, tmp_path):
    def choose(network):
        w.model.setCurrentIndex(w.model.findData(network))
        w.model.activated.emit(w.model.currentIndex())
    w = make({"model": ""}, first_s=60)
    w.until(lambda: w.engine.listening)
    assert [w.model.itemData(i) for i in range(w.model.count())] == ["", *NETWORKS] and w.model.currentText() == "None"
    choose("models/behaviour/pupil.onnx")
    w.until(lambda: w.engine.tracker.get("name") == "pupil.onnx" and w.edge_value.text() == "Ellipse through 12 points")
    assert w.cfg["tracking"]["model"] == "models/behaviour/pupil.onnx" and w.model.toolTip() == NETWORKS["models/behaviour/pupil.onnx"]
    own = tmp_path / "own.onnx"
    own.write_bytes(pupil_points.FILE.read_bytes())
    w._use_network(str(own))
    w.until(lambda: w.engine.tracker.get("name") == "own.onnx")
    assert w.model.currentText() == "own.onnx" and str(own) in w.model.toolTip()
    choose("")
    w.until(lambda: w.tracking_state.text() == "Click body parts with +, or choose a network")
    choose(str(own))  # it stays in the list
    w.until(lambda: w.engine.tracking_status == "ready")


def test_a_network_that_cannot_be_used_is_said_and_the_recording_goes_on(make, tmp_path):
    w = make(first_s=60)
    w.until(lambda: w.engine.tracking_status == "ready")
    w._use_network(str(tmp_path / "none.onnx"))
    w.until(lambda: "There is no file" in w.tracking_state.text() and "There is no file" in w.problem_text())
    record_by_hand(w)
    assert w.table.text(0, "status") == "Saved"


def test_the_format_counts_from_the_next_recording_on(make, tmp_path):
    w = make(first_s=60)
    w.until(lambda: w.engine.listening)
    assert w.what.currentData() == w.cfg["save"]["images"] == "all"  # as it comes: the whole video, and the values beside it
    assert w.format.currentText().startswith("Motion JPEG") and w.format_field.isVisibleTo(w) and not (w.every_field.isVisibleTo(w) or w.few_note.isVisibleTo(w))
    choose(w.format, "eye")
    assert w.cfg["save"]["format"] == "eye"
    record_by_hand(w)
    file, = (tmp_path / "data").glob("*.eye")
    assert file.stat().st_size == w.engine.recordings[0]["images"] * (72 + 744 * 480) and not file.stem.endswith("_few")


def choose(combo, data):
    """As the user does it."""
    combo.setCurrentIndex(combo.findData(data))
    combo.activated.emit(combo.currentIndex())


def test_not_every_image_is_saved_and_the_window_says_so(make, tmp_path):
    w = make(first_s=60)
    w.until(lambda: w.engine.listening and w.engine.tracking_status == "ready")
    choose(w.what, "some")
    assert w.cfg["save"]["images"] == "some" and w.every_field.isVisibleTo(w) and not w.format_field.isVisibleTo(w)
    assert w.few_note.isVisibleTo(w) and "Of the others only the values are saved" in w.few_note.text()
    choose(w.what, "none")
    assert "No images are saved" in w.few_note.text() and not (w.every_field.isVisibleTo(w) or w.format_field.isVisibleTo(w))
    w.engine.record_by_hand(True)
    w.until(lambda: "as values" in w.counter.text() or "without values in time" in w.counter.text())
    w.engine.record_by_hand(False)
    w.until(lambda: w.engine.recordings)
    assert not list((tmp_path / "data").glob("*.avi")) and list((tmp_path / "data").glob("*_eye_points.csv"))
    w.follow.click()
    w.until(lambda: "Nothing is followed now, so all images are saved" in w.few_note.text() and w.format_field.isVisibleTo(w))
    record_by_hand(w)
    assert len(list((tmp_path / "data").glob("*.avi"))) == 1


def test_the_marks_of_many_body_parts_differ():
    from pyris.gui.behaviour.marks import mark_of
    assert len({mark_of(k) for k in range(25)}) == 25
    assert np.all([len(mark_of(k)) == 2 for k in range(64)])


def test_an_animal_in_an_arena(make):
    w = make({"method": "arena"}, first_s=60.0)  # no recording meanwhile: it would refuse other settings
    assert w.arena_row.isVisibleTo(w) and not w.pupil_row.isVisibleTo(w) and not w.model_field.isVisibleTo(w) and not w.pad_field.isVisibleTo(w)
    w.until(lambda: w.engine.ready)
    if not w.engine.listening:
        w.engine.listen()
    w.until(lambda: len(w._parts) == 2 and w.plots and len(w.engine._points) > 10)
    assert [title for _, title in w._rows] == ["Speed (cm/s)", "To the right (px)", "Down (px)"]
    speed = w.plots[0]
    w.until(lambda: drawn(speed[2][0]) > 5)
    assert "for a centimetre" in w.sees.text()
    w.numbers["arena.width_cm"].setValue(60)
    assert w.cfg["tracking"]["arena"]["width_cm"] == 60 and w.cfg["tracking"]["arena"]["length_cm"] == 8
    w.numbers["arena.width_cm"].setValue(5)  # narrower than the animal is long
    assert w.cfg["tracking"]["arena"]["width_cm"] == 60 and w.numbers["arena.width_cm"].value() == 60
