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
from pyris.engine.behaviour.training import set_name
from pyris.engine.config import load_config

HERE = {"behaviour-camera": "aux"}


@pytest.fixture
def own_folder(tmp_path, monkeypatch):
    """The camera saves here, and its last settings are kept here, not beside the real ones."""
    settings, setup = host.own_settings, tmp_path / "behaviour-camera"
    setup.mkdir()

    def own(rig, simulate, profile=""):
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
        cfg.update({"_simulate": True, "_path": str(tmp_path / "rig4-2p-aux" / "rig.yaml"), "min_free_disk_gb": 0, "ephys": {}, "behaviour": {},
                    "save_folder": str(tmp_path / "recorder"),  # not "aux": Windows refuses this name
                    "test_stack_id_folder": str(tmp_path / "ids"), **changes})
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
        w.close()
        w.deleteLater()
    app.processEvents()


def test_the_page_says_where_the_camera_is(monkeypatch):
    monkeypatch.setattr(streams, "this_computer", lambda: "bench")
    for rig, here in (("rig1-wf-2c", "imaging"), ("rig2-2p", "imaging"), ("rig8-fiber", "imaging"), ("rig1-wf-2c-aux", "aux")):
        assert f"No setup for the behaviour camera belongs to {rig} yet. Choose it in Settings, Computers." in reasons(rig, here)["Behaviour"]
    assert "camera in NI MAX of behaviour-camera, on the auxiliary computer. You are on the imaging computer BENCH." in \
        reasons("rig2-2p", "imaging", behaviour=HERE)["Behaviour"]
    assert "camera in NI MAX of rig4-2p-aux, on the auxiliary computer. You are on the imaging computer BENCH." in reasons("rig4-2p", "imaging")["Behaviour"]
    assert reasons("rig4-2p-aux", "aux")["Behaviour"] == "" == reasons("rig1-wf-2c-aux", "aux", behaviour=HERE)["Behaviour"]


def test_the_camera_of_rig_4_is_a_part_of_its_auxiliary_computer(private_settings):
    own = private_settings / "pyris" / "rigs" / "rig4-2p-aux" / "rig.yaml"
    own.parent.mkdir(parents=True)
    own.write_text("rig: {computers: [pc-one]}\n", encoding="utf-8")
    known = rigs.rigs()
    camera = known["rig4-2p-aux behaviour"]
    assert camera.is_part and camera.setup == "rig4-2p-aux" and camera.computers == ("pc-one",) and not known["rig4-2p-aux"].units
    assert "rig4-2p-aux" in streams.choices("behaviour")
    for setup in ("rig4-2p", "rig4-2p-aux"):
        assert streams.places(load_config(known[setup].path), "behaviour") == {"rig4-2p-aux behaviour": "aux"}
    assert set_name(load_config(camera.path)) == "rig4-2p-aux_eye" and set_name(load_config(known["behaviour-camera"].path)) == "behaviour-camera_eye"
    assert "see rigs/rig4-2p-aux/behaviour/TODO.md" in host.why_not(camera, False)  # not with its devices before that list is done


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
    w = recorder()
    assert "Behaviour" in w.page_list.locked and not w.guests
    box = w.settings.findChild(ComputersPart).boxes["behaviour", "behaviour-camera"]
    box.setCurrentIndex(box.findData("aux"))
    box.activated.emit(box.currentIndex())
    assert load_config(w.cfg["_path"])["behaviour"] == HERE


@pytest.mark.parametrize("setup, method", [("behaviour-camera", "network"), ("rig4-2p-aux", "pupil")])
def test_on_the_computer_of_the_auxiliary_recorder_it_records_along(recorder, own_folder, tmp_path, setup, method):
    pytest.importorskip("av", reason="uv sync --extra behaviour")
    w = recorder(behaviour={setup: "aux"})
    guest, = w.guests
    assert guest.cfg["tracking"]["method"] == method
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
    pytest.importorskip("av", reason="uv sync --extra behaviour")
    w = start(behaviour={"behaviour-camera": "imaging"})
    guest, = w.guests
    w.until(lambda: guest.engine.listening and guest.engine.now["fps"] > 0)
    w.duration.setValue(1.5)
    w._record(asked=True)
    w.until(lambda: w.engine.state == "idle" and guest.engine.recordings)
    done, = guest.engine.recordings
    assert done["base"] == "S1-T1" and done["problems"] == [] and w.problem_text() == ""  # the stack ID of the images
    assert done["seconds"] > 1.4  # simulated, the signal is there while the program records, from before its first image on
    assert json.loads((own_folder / "S1-T1_eye.json").read_text(encoding="utf-8"))["stack_id"] == 1


def test_images_that_wait_are_seen():
    from types import SimpleNamespace as Program

    from pyris.engine.ephys.host import Host
    for said in ({"cam_progress": [{}, {"queue": 2, "peak": 9}]}, {"progress": {"queue": 9}}):
        assert Host(Program(cfg={}, state="recording", **said), "imaging").behind() and not Host(Program(cfg={}, state="idle", **said), "imaging").behind()
    for said in ({"cam_progress": [{}, {"queue": 2, "peak": 6}]}, {"progress": {}}, {}):
        assert not Host(Program(cfg={}, state="recording", **said), "imaging").behind()


def test_view_and_tracking_give_way_to_the_images_of_the_program_around_it(start, own_folder, monkeypatch):  # noqa: F811
    pytest.importorskip("av", reason="uv sync --extra behaviour")
    from pyris.engine.ephys.host import Host
    w = start(behaviour={"behaviour-camera": "imaging"})
    guest, = w.guests
    w.until(lambda: guest.engine.listening and guest.engine.now["fps"] > 0)
    monkeypatch.setattr(Host, "MAX_WAITING", -1)  # as if images waited all the time
    w.duration.setValue(4)
    w._record(asked=True)
    w.until(lambda: guest.engine.room.level == 3)
    assert w.engine.state == "recording" and guest.engine.tracking_state()[0] == "warning"
    w.until(lambda: w.engine.state == "idle" and guest.engine.recordings and guest.engine.room.level == 0)
    done, = guest.engine.recordings
    assert done["problems"] == [] and done["images"] == pytest.approx(30 * done["seconds"], abs=2)  # of its own images none is lost
    assert "The images of the imaging wait for the disk. Live view and tracking paused from now on." in [text for *_, text in guest.engine.log]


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
