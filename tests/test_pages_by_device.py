"""Which pages can be opened: by the setup that has the device, the computer that it is on, and whether it answers."""

import copy
import time

import pytest

from pyris import rigs
from pyris.engine import streams
from pyris.engine.config import DEFAULTS, load_config


def reasons(rig, here, **cfg):
    return streams.lock_reasons({**load_config(rigs.rigs()[rig].path), **cfg}, here)


def test_each_computer_of_a_setup_has_the_pages_of_its_own_devices(monkeypatch):
    monkeypatch.setattr(streams, "this_computer", lambda: "bench")
    imaging, aux = reasons("rig1-wf-2c", "imaging"), reasons("rig1-wf-2c-aux", "aux")
    assert imaging["Acquire"] == "" and aux["Record"] == ""
    assert imaging["Record"] == "It is on Aux of Widefield dual camera. You are on Main. Its device: NI board Dev1."
    assert aux["Acquire"] == "It is on Main of Widefield dual camera. You are on Aux. Its device: pco.edge 4.2 CL."
    assert imaging["Ephys"] == "No machine of Widefield dual camera has Electrophysiology. You are on Main."
    assert "Aux" in imaging["Stim"] and "Aux" in imaging["Training"] and not {"Stim", "Training"} & set(aux)
    assert "No machine" in reasons("rig4-2p-aux", "aux")["Ephys"] and "No machine" in reasons("rig4-2p", "imaging")["Ephys"]


def test_the_names_of_the_computers_decide_if_they_are_known(monkeypatch):
    known = rigs.rigs()
    named = {**known, "rig4-2p-aux": rigs.Rig(**{**known["rig4-2p-aux"].__dict__, "computers": ("one", "two")})}
    monkeypatch.setattr(streams.rigs, "rigs", lambda *_: named)
    monkeypatch.setattr(streams, "this_computer", lambda: "Two")
    assert reasons("rig4-2p", "imaging")["Record"] == ""  # although the rig file says aux
    monkeypatch.setattr(streams, "this_computer", lambda: "three")
    assert reasons("rig4-2p", "imaging")["Record"] == \
        "It is on Aux (ONE or TWO) of 2p_optostim. You are on Main. Its device: NI board Dev2."
    assert "ONE or TWO" in reasons("rig4-2p", "imaging", auxrec={"rig4-2p-aux": "imaging"})["Record"]
    assert reasons("rig4-2p", "imaging", auxrec={"rig4-2p-aux": "imaging"}, _simulate=True)["Record"] == ""  # to try it anywhere


def test_wrong_settings_lock_the_page_and_stop_nothing():
    assert "somewhere" in reasons("rig4-2p", "imaging", auxrec={"rig4-2p-aux": "somewhere"})["Record"]
    assert "There is no setup nobody" in reasons("rig4-2p", "imaging", auxrec={"nobody": "aux"})["Record"]
    assert "on Aux" in reasons("rig4-2p", "imaging", auxrec={"rig4-2p-aux": None})["Record"]


def test_every_driver_tells_its_title_without_being_loaded():
    from pyris import drivers
    for kind in drivers.KINDS:
        for name in drivers.drivers(kind):
            assert drivers.title(kind, name) == drivers.load(kind, name).title, (kind, name)


def test_the_rig_files_name_only_recorders_that_exist():
    for rig in rigs.rigs().values():
        assert {name for name, _ in rig.auxrec} <= set(streams.choices("auxrec")), rig.id


@pytest.fixture
def start(tmp_path):
    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style
    from pyris.engine.engine import Engine
    from pyris.gui.main_window import MainWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    opened = []

    def go(**changes):
        cfg = copy.deepcopy(DEFAULTS)
        path = tmp_path / "rig.yaml"
        path.write_text("rig: {engine: widefield}\n", encoding="utf-8")
        cfg.update(save_folder=str(tmp_path / "raw"), records_folder=str(tmp_path / "records"), test_stack_id_folder=str(tmp_path / "ids"),
                   optics_file=str(tmp_path / "optics.yaml"), min_free_disk_gb=0, _path=str(path), _simulate=True, **changes)
        cfg["calibration"]["file"] = str(tmp_path / "cal.yaml")
        w = MainWindow(Engine(cfg))
        opened.append(w)
        w.show()

        def until(done, seconds=30):
            end = time.monotonic() + seconds
            while not done():
                assert time.monotonic() < end, "took too long"
                app.processEvents()
                time.sleep(0.003)
        w.until = until
        w.until(lambda: w.engine.state != "starting")
        return w
    yield go
    for w in opened:
        w._may_close = True
        w.close()
        w.deleteLater()
    app.processEvents()


def test_a_locked_page_does_not_open_and_says_why(start):
    from PySide6 import QtCore, QtTest
    w = start(auxrec={"rig1-wf-2c-aux": "aux"})
    item = w.page_list.item("Record")
    assert item.isHidden()  # a page of another computer is not in the list
    item.setHidden(False)
    assert not w.guests and not item.flags() & QtCore.Qt.ItemFlag.ItemIsEnabled
    for names in (False, True):
        w.page_list.show_names(names)
        assert item.toolTip().startswith("Auxiliary recorder. Expects NI board Dev1 of rig1-wf-2c-aux, on the auxiliary computer")
        QtTest.QTest.mouseClick(w.nav.viewport(), QtCore.Qt.MouseButton.LeftButton, pos=w.nav.visualItemRect(item).center())
        assert w.pages.currentIndex() == 0
    w.show_page("Record")
    assert w.pages.currentIndex() == 0


def test_a_recorder_on_the_imaging_computer_is_a_page_and_records_along(start, tmp_path, monkeypatch):
    from pyris.engine.auxrec import host
    settings = host.own_settings
    monkeypatch.setattr(host, "own_settings", lambda *a: {**settings(*a), "save_folder": str(tmp_path / "aux_data"),
                                                             "_path": str(tmp_path / "rig1-wf-2c-aux" / "rig.yaml")})
    (tmp_path / "rig1-wf-2c-aux").mkdir()  # its last settings are kept there, not beside the real ones
    w = start(auxrec={"rig1-wf-2c-aux": "imaging"})
    guest, = w.guests
    assert "Record" not in w.page_list.locked and guest.window() is w and guest.PAGES[0] == "Record" and "Acquire" not in guest.PAGES
    w.show_page("Record")
    w.until(lambda: guest.engine.listening and guest.host_state._label.text() == "Aux: listening, not saving")
    guest.pre_s.setValue(0.2)
    guest.post_s.setValue(0.2)
    w.duration.setValue(1.5)
    w._record(asked=True)
    w.until(lambda: guest.engine.state == "recording")
    w.until(lambda: w.engine.state == "idle" and guest.engine.recordings)
    done, = guest.engine.recordings
    assert done["problems"] == [], done
    assert done["base"] == "S1-T1" and done["seconds"] > 1.4 and w.problem_text() == ""  # the stack ID of the images
    assert {p.name for p in (tmp_path / "aux_data").iterdir()} == {"S1-T1.lvd", "S1-T1.ach"}
    assert (tmp_path / "raw" / "S1-T1_ch525.wid").exists()


def test_electrophysiology_and_recorder_on_the_imaging_computer_record_together(start, tmp_path, monkeypatch, copied_ephys_setups):
    from pyris.engine.auxrec import host
    from pyris.gui.photometry.window import PhotometryWindow
    settings = host.own_settings
    monkeypatch.setattr(host, "own_settings", lambda *a: {**settings(*a), "save_folder": str(tmp_path / "aux_data"),
                                                             "_path": str(tmp_path / "photometry" / "rig.yaml")})
    (tmp_path / "photometry").mkdir()
    w = start(ephys={"rig2-wf-1c eeg": "imaging"}, auxrec={"rig1-wf-optostim": "imaging"})
    eeg, aux = w.guests
    assert w.ephys.guests == [eeg] and isinstance(aux, PhotometryWindow) and set(w.page_list.locked) == {"Behaviour"}
    assert w.sensory.locked[0] and w.sensory.sound.stim is aux.engine.stim  # sound comes from the board of the recorder; there is no virtual reality
    w.until(lambda: eeg.engine.listening and aux.engine.listening)
    aux.engine.lights_on()  # else the recorder rightly says after the recording that they were off
    w.until(lambda: aux.engine._lit)
    listening = time.monotonic()
    w.until(lambda: time.monotonic() > listening + 1.5)  # both record 1 s before the start as well
    w.duration.setValue(1.5)
    w._record(asked=True)
    w.until(lambda: w.engine.state == "idle" and eeg.engine.recordings and aux.engine.recordings)
    assert aux.engine.recordings[0]["base"] == "S1-T1" and w.problem_text() == ""


def test_the_photometry_of_a_setup_can_be_taken_out_in_the_window(monkeypatch):
    """rig1-wf-optostim has it as a part. A user who does not need it needs no file for that."""
    from PySide6 import QtWidgets

    from pyris.gui import computers
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    saved = []
    monkeypatch.setattr(computers, "save_overrides", lambda cfg, sections: saved.append(sections))
    cfg = load_config(rigs.rigs()["rig1-wf-optostim"].path, session=False)
    assert streams.places(cfg, "auxrec") == {"rig1-wf-optostim photometry": "imaging"}
    part = computers.ComputersPart(cfg, "imaging")
    box = part.boxes["auxrec", "rig1-wf-optostim"]
    box.setCurrentIndex(box.findData(None))
    box.activated.emit(box.currentIndex())
    assert saved == [{"auxrec": {"rig1-wf-optostim": None}}] and streams.places(cfg, "auxrec") == {}
    assert ("auxrec", "rig1-wf-optostim") in computers.ComputersPart(cfg, "imaging").boxes  # it can be put back
    part.deleteLater()
    app.processEvents()


def test_a_device_that_does_not_answer_locks_its_page_until_it_does(start, monkeypatch):
    from pyris.engine.engine import Engine
    why = ["no camera found"]
    monkeypatch.setattr(Engine, "not_found", property(lambda e: why[0]))
    w = start()
    w.until(lambda: "Acquire" in w.page_list.locked)
    told = w.page_list.locked["Acquire"]
    assert not w.page_list.item("Acquire").isHidden()  # its device belongs here
    assert "does not answer" in told and "no camera found" in told and "You are on the imaging computer" in told
    assert w.pages.currentWidget() is w.devices
    why[0] = ""
    w.until(lambda: "Acquire" not in w.page_list.locked)
    why[0] = "its cable is out"  # later: the images stay in sight
    w._lock_pages()
    assert "Acquire" not in w.page_list.locked and not w.page_list.item("Acquire").isHidden()


def test_a_page_can_be_opened_without_its_device_to_change_the_settings(start, monkeypatch):
    from pyris.engine.engine import Engine
    monkeypatch.setattr(Engine, "not_found", property(lambda e: "no camera found"))
    w = start()
    w.until(lambda: "Acquire" in w.page_list.locked)
    w._open_without("Acquire")
    w._lock_pages()
    assert "Acquire" not in w.page_list.locked and w.pages.currentIndex() == 0


def test_a_setup_is_described_by_what_it_stands_for():
    assert streams.title("ephys", "rig2-wf-1c") == "EEG of rig2-wf-1c" and streams.title("imaging", "rig2-wf-1c").startswith("Widefield")
    assert streams.title("vr", "rig4-2p-aux") == "VR controller of rig 4\nVirtual reality of rig 4"
    assert streams.title("auxrec", "rig4-2p-aux").startswith("Auxiliary computer")


def test_the_computer_of_a_recorder_is_chosen_in_the_settings(start):
    from pyris.gui.computers import ComputersPart
    w = start()
    part = w.settings.findChild(ComputersPart)
    box = part.boxes["auxrec", "rig4-2p-aux"]
    box.setCurrentIndex(box.findData("aux"))
    box.activated.emit(box.currentIndex())
    assert w.cfg["auxrec"] == {"rig4-2p-aux": "aux"} == load_config(w.cfg["_path"])["auxrec"] and "started again" in part.note.text()


def test_a_recorder_opens_with_the_electrophysiology_of_its_computer(tmp_path, copied_ephys_setups):
    from PySide6 import QtWidgets

    from pyris.engine.auxrec.engine import AuxRecEngine
    from pyris.gui.auxrec.window import AuxRecWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cfg = load_config(rigs.rigs()["rig4-2p-aux"].path)
    (tmp_path / "rig4-2p-aux").mkdir()  # the setup is called as its folder
    cfg["ephys"] = {"rig4-ephys": "aux"}
    cfg.update(_simulate=True, _path=str(tmp_path / "rig4-2p-aux" / "rig.yaml"), save_folder=str(tmp_path / "aux_data"), test_stack_id_folder=str(tmp_path / "ids"))
    w = AuxRecWindow(AuxRecEngine(cfg))
    try:
        assert set(w.page_list.locked) == {"Acquire", "Behaviour"} and w.ephys.names == ["rig4-ephys"]
        assert "It is on Main of 2p_optostim" in w.page_list.item("Acquire").toolTip()
        end = time.monotonic() + 30
        while not (w.engine.state == "recording" and w.guests[0].engine.state == "recording"):
            assert time.monotonic() < end, "took too long"
            app.processEvents()
        w.guests[0]._tick()  # asks how much of the recording is over
    finally:
        w._may_close = True
        w.close()
        w.deleteLater()
        app.processEvents()
