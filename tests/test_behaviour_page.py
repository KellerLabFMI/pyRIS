"""The behaviour camera as a page of the auxiliary recorder and of an imaging program, with simulated devices."""

import json
import subprocess
import sys
import time

import pytest
from test_pages_by_device import reasons, start  # noqa: F401  start: a fixture

from pyris import rigs
from pyris.engine import streams
from pyris.engine.auxrec import host
from pyris.engine.config import DEFAULTS, load_config

HERE = {"behaviour-camera": "aux"}


@pytest.fixture
def own_folder(tmp_path, monkeypatch):
    """The camera saves here, and its last settings are kept here, not beside the real ones."""
    settings = host.own_settings

    def own(rig, simulate, profile=""):
        setup = tmp_path / rig.id
        setup.mkdir(exist_ok=True)
        cfg = {**settings(rig, simulate, profile), "save_folder": str(tmp_path / "eye"), "min_free_disk_gb": 0, "_path": str(setup / "rig.yaml")}
        cfg["training"]["labels_folder"] = str(tmp_path / "labels")
        return cfg
    monkeypatch.setattr(host, "own_settings", own)
    return tmp_path / "eye"


@pytest.fixture
def recorder(tmp_path):
    """The program of the auxiliary recorder."""
    from PySide6 import QtWidgets

    from pyris.engine.auxrec.engine import AuxRecEngine
    from pyris.gui.auxrec.window import AuxRecWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    made = []

    def make(**changes):
        cfg = load_config(rigs.rigs()["rig4-2p-aux"].path)
        (tmp_path / "rig4-2p-aux").mkdir()  # the setup is called as its folder
        cfg.update(_simulate=True, _path=str(tmp_path / "rig4-2p-aux" / "rig.yaml"), min_free_disk_gb=0, ephys={},
                   save_folder=str(tmp_path / "recorder"),  # not "aux": Windows refuses this name
                   test_stack_id_folder=str(tmp_path / "ids"), **changes)
        w = AuxRecWindow(AuxRecEngine(cfg))
        made.append(w)
        w.show()

        def until(done, seconds=40):
            end = time.monotonic() + seconds
            while not done():
                assert time.monotonic() < end, f"took too long. {w.problem_text()}"
                app.processEvents()
                time.sleep(0.003)
        w.until = until
        return w
    yield make
    for w in made:
        w._may_close = True
        assert w.close() and not any(p.is_alive() for g in w.guests for p in (g.engine._camera_process, g.engine._tracking_process) if p is not None)
        w.deleteLater()
    app.processEvents()


def test_the_page_says_where_the_camera_is(monkeypatch):
    monkeypatch.setattr(streams, "this_computer", lambda: "bench")
    assert "No setup for the behaviour camera belongs to rig4-2p-aux yet. Choose it in Settings, Computers." in reasons("rig4-2p-aux", "aux", behaviour={})["Behaviour"]
    for rig, words in (("rig1-wf-2c", "It is on Aux of Widefield dual camera. You are on Main."), ("rig4-2p", "It is on Aux of 2p_optostim. You are on Main."),
                       ("rig8-fiber", "No machine of Fiberphotometry has")):
        assert words in reasons(rig, "imaging")["Behaviour"]
    assert "It is on Aux of 2p_optostim. You are on Main. Its device: Other camera in NI MAX." in \
        reasons("rig4-2p", "imaging", behaviour=HERE)["Behaviour"]
    assert reasons("rig4-2p-aux", "aux", behaviour=HERE)["Behaviour"] == ""


def test_every_window_with_pages_has_it_beside_the_recorder():
    from pyris.gui.auxrec.window import AuxRecWindow
    from pyris.gui.fiber.window import FiberWindow
    from pyris.gui.main_window import MainWindow
    from pyris.gui.photometry.window import PhotometryWindow
    from pyris.gui.twophoton.window import TwoPhotonWindow
    for window in (MainWindow, TwoPhotonWindow, FiberWindow, AuxRecWindow, PhotometryWindow):
        assert window.PAGES[window.PAGES.index("Record") + 1] == "Behaviour" and len(window.PAGES) == len(window.PAGE_ICONS)
        assert window.PAGE_ICONS[window.PAGES.index("Behaviour")] == "mouse"


def test_the_computer_with_the_camera_is_chosen_in_the_settings(recorder):
    from pyris.gui.computers import ComputersPart
    w = recorder(behaviour={})
    assert "Behaviour" in w.page_list.locked and not w.guests
    box = w.settings.findChild(ComputersPart).boxes["behaviour", "behaviour-camera"]
    box.setCurrentIndex(box.findData("aux"))
    box.activated.emit(box.currentIndex())
    assert load_config(w.cfg["_path"])["behaviour"] == HERE


def test_on_the_computer_of_the_auxiliary_recorder_it_records_along(recorder, own_folder, tmp_path):
    pytest.importorskip("av", reason="uv sync --extra behaviour-camera")
    w = recorder(behaviour=HERE)
    guest, = w.guests
    assert "Behaviour" not in w.page_list.locked and guest.window() is w and guest.host is w
    assert "File with the stack ID" not in " ".join(f.label for _, _, _, fields in guest.settings.sections for f in fields)
    w.until(lambda: guest.engine.listening and guest.host_state._label.text() == "Behaviour: listening, not saving")
    w.show_page("Behaviour")
    assert w.pages.currentWidget() is w.behaviour and guest.record_page.isVisible() and not guest.header.isVisible()
    w.until(lambda: guest.engine.state == "recording")
    assert w.engine.state == "recording"  # its simulated signal, and no other
    w.until(lambda: guest.engine.recordings and w.engine.recordings)
    done, = guest.engine.recordings
    assert done["base"] == w.engine.recordings[0]["base"] == "S1-T1" and done["problems"] == [] and w.problem_text() == ""
    assert {"S1-T1_eye.avi", "S1-T1_eye.json"} <= {p.name for p in own_folder.iterdir()}


def test_on_the_imaging_computer_it_records_along(start, own_folder, tmp_path):  # noqa: F811
    pytest.importorskip("av", reason="uv sync --extra behaviour-camera")
    w = start(behaviour={"behaviour-camera": "imaging"})
    guest, = w.guests
    w.until(lambda: guest.engine.listening and guest.engine.now["fps"] > 0)
    w.duration.setValue(1.5)
    w._record(asked=True)
    w.until(lambda: w.engine.state == "idle" and guest.engine.recordings, 90)
    done, = guest.engine.recordings
    assert done["base"] == "S1-T1" and done["problems"] == [] and w.problem_text() == ""  # the stack ID of the images
    assert done["seconds"] > 1.4  # simulated, the signal is there while the program records, from before its first image on
    assert json.loads((own_folder / "S1-T1_eye.json").read_text(encoding="utf-8"))["stack_id"] == 1


TWO = {**HERE, "rig1-wf-2c-aux": "aux"}  # both cameras on the computer of the recorder


def test_two_cameras_record_along_under_the_same_stack_id(recorder, own_folder):
    pytest.importorskip("av", reason="uv sync --extra behaviour-camera")
    w = recorder(behaviour=TWO)
    first, second = w.guests
    every = w.behaviour.together
    assert "two cameras had the same word" in w.problem_text() and [g.cfg["save"]["ending"] for g in w.guests] == ["eye", "eye2"]
    assert first.engine.others == (second.engine,) and second.engine.others == (first.engine,)
    w.until(lambda: every.host_state._label.text() == "Behaviour, 2 cameras: listening, not saving")
    w.show_page("Behaviour")
    assert [every.tabs.tabText(i) for i in range(3)] == ["All cameras", "Camera eye", "Camera eye2"]
    w.until(lambda: all(t.image.isVisible() and t._size for t in every.tiles))  # the images of both beside each other
    w.until(lambda: all(g.engine.recordings for g in w.guests) and w.engine.recordings)
    for g in w.guests:
        assert g.engine.recordings[0]["base"] == "S1-T1" and g.engine.recordings[0]["problems"] == []
    assert {"S1-T1_eye.avi", "S1-T1_eye.json", "S1-T1_eye2.avi", "S1-T1_eye2.json"} <= {p.name for p in own_folder.iterdir()}


def test_each_camera_has_its_tab_and_a_word_that_no_other_has(recorder, own_folder):
    pytest.importorskip("av", reason="uv sync --extra behaviour-camera")
    w = recorder(behaviour=TWO)
    first, second = w.guests
    every = w.behaviour.together
    w.show_page("Behaviour")
    w.until(lambda: all(g.engine.listening for g in w.guests))
    every.tabs.setCurrentIndex(2)
    assert second.record_page.isVisible() and not first.record_page.isVisible() and not every.tiles[0].isVisible()
    w.until(lambda: every.stop_btn.isEnabled() and all(g.stop_btn.isEnabled() for g in w.guests))  # between two recordings
    every.stop_btn.click()
    w.until(lambda: every.listen_btn.isEnabled() and not every.stop_btn.isEnabled())
    for word, now in (("EYE", "eye2"), ("no space", "eye2"), ("body", "body")):  # taken, not possible, free
        second.word_edit.setText(word)
        second.word_edit.editingFinished.emit()
        assert second.word_edit.text() == second.cfg["save"]["ending"] == now
    w.until(lambda: every.tabs.tabText(2) == "Camera body")


def test_a_camera_that_cannot_be_opened_does_not_keep_the_others_from_it(recorder, own_folder, monkeypatch):
    pytest.importorskip("av", reason="uv sync --extra behaviour-camera")
    why_not = host.why_not
    monkeypatch.setattr(host, "why_not", lambda rig, simulate: "not finished" if rig.id == "behaviour-camera" else why_not(rig, simulate))
    w = recorder(behaviour=TWO)
    guest, = w.guests
    assert guest.cfg["_path"].endswith("rig.yaml") and "rig1-wf-2c-aux behaviour" in guest.cfg["_path"] and w.behaviour.together is None
    w.until(lambda: guest.engine.listening and guest.host_state._label.text().startswith("Behaviour: "))
    assert "Behaviour" not in w.page_list.locked


def test_images_that_wait_are_seen():
    from types import SimpleNamespace as Program

    from pyris.engine.ephys.host import Host
    for said in ({"cam_progress": [{}, {"queue": 2, "peak": 9}]}, {"progress": {"queue": 9}}):
        assert Host(Program(cfg={}, state="recording", **said), "imaging").behind() and not Host(Program(cfg={}, state="idle", **said), "imaging").behind()
    for said in ({"cam_progress": [{}, {"queue": 2, "peak": 6}]}, {"progress": {}}, {}):
        assert not Host(Program(cfg={}, state="recording", **said), "imaging").behind()


@pytest.mark.parametrize("saved, words", [("all", "Live view and tracking paused"), ("some", "Live view paused")])
def test_view_and_tracking_give_way_to_the_images_of_the_program_around_it(start, own_folder, monkeypatch, saved, words):  # noqa: F811
    """some: the values are in place of the images, so the tracking goes on."""
    pytest.importorskip("av", reason="uv sync --extra behaviour-camera")
    from pyris.engine.ephys.host import Host
    w = start(behaviour={"behaviour-camera": "imaging"}, acquisition={**DEFAULTS["acquisition"], "binning": 4})
    guest, = w.guests
    w.until(lambda: guest.engine.listening and guest.engine.now["fps"] > 0 and guest.engine.tracking_status == "ready")
    guest.engine.set_saving(images=saved)
    w.duration.setValue(60)  # it is stopped below: a busy computer takes longer for the steps
    w._record(asked=True)
    w.until(lambda: guest.engine.state == "recording")
    monkeypatch.setattr(Host, "MAX_WAITING", -1)  # as if images waited all the time
    w.until(lambda: guest.engine.room.level == 3)
    assert w.engine.state == "recording" and (guest.engine.room.step.tracking_hz == 0) == (saved == "all")
    w.engine.stop()
    w.until(lambda: w.engine.state == "idle" and guest.engine.recordings and guest.engine.room.level == 0, 90)
    done, = guest.engine.recordings
    assert done["problems"] == [] and done["images"] == pytest.approx(30 * done["seconds"], abs=2)  # of its own images none is lost
    assert f"The images of the imaging wait for the disk. {words} from now on." in [text for *_, text in guest.engine.log]


def test_a_camera_that_does_not_answer_locks_the_page(start, own_folder, monkeypatch):  # noqa: F811
    from pyris.engine.behaviour.engine import BehaviourEngine
    why = ["no camera with this name"]
    monkeypatch.setattr(BehaviourEngine, "not_found", property(lambda e: why[0]))
    w = start(behaviour={"behaviour-camera": "imaging"})
    w.until(lambda: "Behaviour" in w.page_list.locked)
    assert "does not answer" in w.page_list.locked["Behaviour"] and why[0] in w.page_list.locked["Behaviour"]
    assert "Acquire" not in w.page_list.locked
    why[0] = ""
    w.until(lambda: "Behaviour" not in w.page_list.locked)


PROGRAM = """
import json, sys, time
from types import SimpleNamespace
from pyris.engine.behaviour.engine import BehaviourEngine
e = BehaviourEngine(json.loads(sys.argv[1]), SimpleNamespace(running=lambda: True, recording=lambda: True, behind=lambda: False, leader=lambda: {}))
e.wait_ready()
e.listen()
while (e.current() or {"images": 0})["images"] < 5:
    time.sleep(0.01)
print("recording", flush=True)
time.sleep(600)
"""


def test_with_simulated_devices_the_camera_ends_with_the_program_around_it(tmp_path):
    """Its start signal is that program: when it has crashed, nobody else would ever end it."""
    cfg = json.loads(json.dumps(load_config(rigs.rigs()["behaviour-camera"].path)))
    cfg.update(_simulate=True, save_folder=str(tmp_path / "eye"), min_free_disk_gb=0, _path=str(tmp_path / "rig.yaml"))
    cfg["save"]["format"], cfg["tracking"]["on"] = "eye", False
    program = subprocess.Popen([sys.executable, "-c", PROGRAM, json.dumps(cfg)], stdout=subprocess.PIPE, text=True)
    assert program.stdout.readline() == "recording\n"
    program.kill()
    program.wait()
    file, = (tmp_path / "eye").glob("*.eye")
    end, size = time.monotonic() + 30, 0
    while size < (size := file.stat().st_size):
        assert time.monotonic() < end, "the camera goes on"
        time.sleep(1)
