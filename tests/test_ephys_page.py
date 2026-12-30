"""Electrophysiology as a page of the imaging programs and of the auxiliary recorder: which boards are here, one recording of both, save folders."""

import copy
import json
import time

import numpy as np
import pytest

from pyris.engine.auxrec.settings import AUXREC
from pyris.engine.config import DEFAULTS, load_config
from pyris.engine.ephys import host
from pyris.engine.ephys.engine import EphysEngine
from pyris.engine.twophoton.settings import TWOPHOTON

KINDS = {"widefield": DEFAULTS, "twophoton": TWOPHOTON, "auxrec": AUXREC}


def test_the_ephys_setups_and_where_their_boards_are():
    known = host.setups()
    assert {"rig2-wf-1c eeg", "rig4-ephys", "xdaq-lfp"} <= set(known)
    assert host.places({"ephys": {"rig2-wf-1c eeg": "aux", "xdaq-lfp": None}}) == {"rig2-wf-1c eeg": "aux"} and host.places({}) == {}
    with pytest.raises(ValueError, match="somewhere"):
        host.places({"ephys": {"rig2-wf-1c eeg": "somewhere"}})
    assert not host.why_not(known["rig2-wf-1c eeg"], simulate=True)
    assert host.why_not(known["rig2-wf-1c eeg"], simulate=False)  # its devices are not there: never simulated ones instead
    assert "planned, its devices are not installed yet" in host.why_not(known["rig4-ephys"], simulate=False) and not host.why_not(known["rig4-ephys"], simulate=True)
    assert host.source_of(load_config(known["rig2-wf-1c eeg"].path)) == "eeg" and host.source_of(load_config(known["rig4-ephys"].path)) == "patch"


def test_the_setups_name_only_ephys_setups_that_exist():
    from pyris import rigs
    for name, rig in rigs.rigs().items():
        if rig.engine in KINDS:
            assert set(host.places(load_config(rig.path))) <= set(host.setups()), name


@pytest.fixture
def start(tmp_path, monkeypatch, copied_ephys_setups):
    """start(kind, ephys) opens the window of the program as main.py does."""
    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    monkeypatch.setattr(EphysEngine, "PROCESS", False)
    opened = []

    def go(kind="widefield", ephys=None, **changes):
        from pyris.engine.auxrec.engine import AuxRecEngine
        from pyris.engine.engine import Engine
        from pyris.engine.twophoton.engine import TwoPhotonEngine
        from pyris.gui.auxrec.window import AuxRecWindow
        from pyris.gui.main_window import MainWindow
        from pyris.gui.twophoton.window import TwoPhotonWindow
        engine, window = {"widefield": (Engine, MainWindow), "twophoton": (TwoPhotonEngine, TwoPhotonWindow), "auxrec": (AuxRecEngine, AuxRecWindow)}[kind]
        cfg = copy.deepcopy(KINDS[kind])
        path = tmp_path / "rig.yaml"
        path.write_text(f"rig: {{engine: {kind}}}\n", encoding="utf-8")
        cfg.update(save_folder=str(tmp_path / "raw"), test_stack_id_folder=str(tmp_path / "ids"),
                   min_free_disk_gb=0, _path=str(path), _simulate=True, ephys=ephys or {}, **changes)
        if "records_folder" in cfg:  # the auxiliary recorder has none
            cfg.update(records_folder=str(tmp_path / "records"))
        if "optics_file" in cfg:
            cfg.update(optics_file=str(tmp_path / "optics.yaml"))
        if kind == "widefield":
            cfg["calibration"]["file"] = str(tmp_path / "cal.yaml")
        w = window(engine(cfg))
        opened.append(w)
        w.show()

        def until(done, seconds=30):
            end = time.monotonic() + seconds
            while not done():
                assert time.monotonic() < end, f"took too long, {w.engine.state}: {[m[1:] for m in list(getattr(w.engine, 'log', ()))[-8:]]}, " \
                                               f"cameras: {getattr(w.engine, 'cam_progress', None)}"
                app.processEvents()
                time.sleep(0.003)
        w.until = until
        w.until(lambda: w.engine.state != "starting" and all(g.engine.listening for g in w.guests))
        return w
    yield go
    for w in opened:
        w._may_close = True
        w.close()
        w.deleteLater()
    app.processEvents()


def page(w, name):
    w.show_page(name)


def says(dot) -> str:
    return dot._label.text()


def test_one_recording_of_images_and_electrodes(start, tmp_path):
    w = start(ephys={"rig2-wf-1c eeg": "imaging", "rig4-ephys": "aux"}, save_folders={"eeg": str(tmp_path / "eeg")})
    guest, = w.guests
    assert w.ephys.names == ["rig2-wf-1c eeg"] and guest.window() is w
    w.until(lambda: says(guest.host_state) == "EEG: listening, not saving")
    w.until(lambda: guest.engine.now.get("pos", 0) > 1.1 * 30000)  # long enough for the time before the start
    w.duration.setValue(1.5)
    w._record(asked=True)
    w.until(lambda: guest.engine.state == "recording" and says(guest.host_state) == "EEG: recording")
    w.until(lambda: w.engine.state == "idle" and guest.engine.state == "live" and guest.engine.recordings)
    base = guest.engine.recordings[-1]["base"]
    assert base == "S1-T1" and w.problem_text() == ""
    assert {p.name for p in (tmp_path / "eeg").iterdir()} >= {"S1-T1_EEG.dat", "S1-T1_EEG.npy", "S1-T1_EEG.oebin"}  # a save folder of its own
    assert {p.name for p in (tmp_path / "raw").iterdir()} == {"S1-T1_ch525.wid", "S1-T1_ch525.wii", "S1-T1_ch610.wid", "S1-T1_ch610.wii"}
    times = np.load(tmp_path / "eeg" / "S1-T1_EEG.npy")
    assert len(times) * 2 * 40 == (tmp_path / "eeg" / "S1-T1_EEG.dat").stat().st_size and np.allclose(np.diff(times), 1 / 30000)
    # Playback finds the EEG in its own folder, with the images
    w.show_page("Playback")
    w.until(lambda: w.playback._rec is not None and w.playback.files.paths and w.playback.ephys.data)
    assert len(w.playback.files.paths) == 11 and w.playback.table.text(0, "channels") == "ch525, ch610, EEG"
    # its longer recording holds the whole one of the images
    details = json.loads(next((tmp_path / "records").rglob("S1-T1_EEG_ephys.json")).read_text(encoding="utf-8"))
    assert details["stack_id"] == 1 and len(times) / 30000 >= 1.4


def test_a_recording_that_the_board_misses_is_told(start):
    w = start(ephys={"rig2-wf-1c eeg": "imaging"})
    guest, = w.guests
    guest.ALONE_S = 0.3
    guest._stop()
    w.until(lambda: says(guest.host_state) == "EEG: not listening")
    w.duration.setValue(2.0)
    w._record(asked=True)
    w.until(lambda: "EEG is not recorded: it is not listening" in w.problem_text())
    assert says(guest.host_state) == "EEG: not recorded"
    w.until(lambda: w.engine.state == "idle")
    w.until(lambda: says(guest.host_state) == "EEG: not listening")


def test_boards_on_the_other_computer_and_a_new_choice(start, monkeypatch):
    w = start("twophoton", ephys={"rig4-ephys": "aux"})
    assert not w.guests
    assert "Expects NI board" in w.page_list.locked["Ephys"] and "auxiliary computer" in w.page_list.locked["Ephys"]
    w.ephys.show_boards()  # as on a computer with another board
    boards = w.ephys.boards
    assert "On the Aux computer: control it there" in boards.states["rig4-ephys"].text() and boards.back_btn.isHidden()
    asked = []
    monkeypatch.setattr(w.ephys, "start_again", lambda: asked.append(1))
    box = boards.boxes["rig4-ephys"]
    box.setCurrentIndex(box.findData("imaging"))
    box.activated.emit(box.currentIndex())
    boards.apply_btn.click()
    assert asked == [1] and w.cfg["ephys"] == {"rig4-ephys": "imaging"} and "started again" in boards.states["rig4-ephys"].text()
    assert load_config(w.cfg["_path"])["ephys"] == {"rig4-ephys": "imaging"}  # and so at the next start
    box.setCurrentIndex(box.findData(None))
    box.activated.emit(box.currentIndex())
    boards.apply_btn.click()
    assert host.places(load_config(w.cfg["_path"])) == {} and asked == [1]


def test_a_setup_that_cannot_be_opened_is_said_and_not_simulated(start, monkeypatch):
    monkeypatch.setattr(host, "why_not", lambda rig, simulate: "Its board is not there.")
    w = start("auxrec", ephys={"rig4-ephys": "aux"})
    page(w, "Ephys")
    w.until(lambda: w.ephys.boards is not None)
    assert not w.guests and w.ephys.boards.states["rig4-ephys"].text() == "Its board is not there."
    assert says(w.guest_states.itemAt(0).widget()) == "rig4-ephys: not open"


def test_the_stimulation_of_the_board_is_on_the_page_of_the_program(start):
    w = start("auxrec", ephys={"rig4-ephys": "aux"})
    guest, = w.guests
    assert "Stim" not in guest.PAGES and "patch" in w.stim.stim.keys()
    page(w, "Stim")
    assert w.stim.stim.uses("patch") == guest.engine.stim.uses("patch")
    before = guest.engine.stim.uses("patch")
    w.stim.stim.use("patch", not before)
    w.until(lambda: guest.engine.stim.uses("patch") != before)
    assert guest.cfg is guest.engine.cfg and guest.tip.window() is w


def test_an_empty_save_folder_is_that_of_the_program(start, tmp_path):
    w = start("auxrec", ephys={"rig4-ephys": "aux"})
    guest, = w.guests
    assert guest.folder_edit.text() == str(tmp_path / "raw") and guest.engine.folder() == tmp_path / "raw"
    guest.folder_edit.setText(str(tmp_path / "cells"))
    guest._folder_changed()
    assert guest.engine.folder() == tmp_path / "cells" and w.cfg["save_folder"] == str(tmp_path / "raw")
    w.cfg["save_folders"] = {"patch": str(tmp_path / "patch")}
    guest.folder_edit.setText("")
    guest._folder_changed()
    assert guest.engine.folder() == tmp_path / "patch"  # what the program has for this kind of source


def test_the_space_for_the_ephys_is_looked_for_as_well(start):
    w = start(ephys={"rig2-wf-1c eeg": "imaging"})
    guest, = w.guests
    needed = guest.engine.needs(10)
    assert sum(n for _, n in needed) == 30000 * 10 * (40 * 2 + 8)
    w.duration.setValue(10)
    w._update_timing()
    assert all(n in w.engine.other_needs() for n in needed)


def test_another_save_folder_counts_from_the_next_recording_on(start, tmp_path):
    """The board is read all the time, so the folder cannot wait for the next Listen."""
    w = start(ephys={"rig2-wf-1c eeg": "imaging"})
    guest, = w.guests
    page(w, "Ephys")
    assert guest.folder_edit.isVisible() and guest.folder_free.isVisible()  # whatever is set above
    guest.engine.apply({"recorder": {**guest.cfg["recorder"], "pre_s": 0.0}})
    w.duration.setValue(1.5)
    w._record(asked=True)
    w.until(lambda: guest.engine.state == "recording")
    guest.folder_edit.setText(str(tmp_path / "eeg"))  # the running one stays where it is
    guest._folder_changed()
    w.until(lambda: w.engine.state == "idle" and len(guest.engine.recordings) == 1)
    assert (tmp_path / "raw" / "S1-T1_EEG.dat").exists() and not guest.engine.recordings[0]["problems"]
    w._record(asked=True)
    w.until(lambda: w.engine.state == "idle" and len(guest.engine.recordings) == 2)
    assert (tmp_path / "eeg" / "S1-T2_EEG.dat").exists() and (tmp_path / "raw" / "S1-T2_ch525.wid").exists()
    guest.folder_edit.setText("")  # that of the images again, also when it is changed
    guest._folder_changed()
    assert guest.folder_edit.text() == str(tmp_path / "raw")
    w.folder.setText(str(tmp_path / "other"))
    w._folders_changed()
    w.until(lambda: guest.folder_edit.text() == str(tmp_path / "other") and guest.engine._saves_to == tmp_path / "other")
    # one that cannot be used: the recording is refused, and the board goes on with the folder before
    (tmp_path / "file").write_text("")
    guest.folder_edit.setText(str(tmp_path / "file" / "below"))
    guest._folder_changed()
    w._record(asked=True)
    assert w.engine.state == "idle" and "cannot be" in w.problem_text() and guest.engine._saves_to == tmp_path / "other"
