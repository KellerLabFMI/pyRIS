"""The view VR controller of the page Sensory stimuli, below Stimulation: one list for the screen of the mouse (dome, or two flat displays in a V), and what is opened then."""

import copy
import shutil
import time

import pytest

from pyris import rigs
from pyris.engine import config, helpers, streams
from pyris.engine.config import load_config
from pyris.engine.vr import host

DOME, FLAT = "rig4-2p-aux vr", "rig1-wf-1c-4x vr"


def settings(rig, **more):
    return {**load_config(rigs.rigs()[rig].path), **more}


def test_the_list_has_the_dome_and_the_flat_displays():
    words = host.screens()
    assert words[DOME] == host.DOME and words[FLAT] == f"{host.FLAT}, setups A to D"


def test_the_screen_and_the_controller_of_the_setup_come_first():
    aux, flat = settings("rig4-2p-aux", _simulate=True), settings("rig1-wf-1c-4x", _simulate=True)
    assert host.usual_screen(aux, "aux") == DOME and host.controller_of(aux, "aux", DOME) == "rig4-2p-aux vrcontrol"
    assert host.usual_screen(flat, "imaging") == FLAT and host.controller_of(flat, "imaging", FLAT) == "rig1-wf-1c-4x vrcontrol"
    assert host.controller_of(aux, "aux", FLAT) == "rig1-wf-1c-4x vrcontrol"  # tried with simulated devices
    aux["display"]["vr_screen"] = FLAT
    assert host.usual_screen(aux, "aux") == FLAT
    real = {**aux, "_simulate": False}
    assert host.usual_screen(real, "aux") == DOME  # what was tried is not opened with real devices
    assert host.controller_of(real, "aux", FLAT) == "rig4-2p-aux vrcontrol"


def test_real_devices_only_of_this_setup_and_only_if_checked():
    cfg = settings("rig4-2p-aux", _simulate=False)
    assert "does not belong to this setup" in host.refused(cfg, "aux", FLAT)
    assert host.refused(cfg, "aux", DOME)  # not ready
    assert host.refused({**cfg, "_simulate": True}, "aux", FLAT) == ""
    assert "No VR controller belongs" in host.refused(cfg, "aux", "")


def test_the_page_is_locked_where_the_devices_are_not():
    def why(rig, here):
        return streams.lock_reasons(settings(rig), here)["VR"]
    assert why("rig4-2p-aux", "aux") == "" and why("rig1-wf-1c-4x", "imaging") == ""
    assert "on Aux of 2p_optostim" in why("rig4-2p", "imaging")
    assert "on Aux" in why("rig8-wf-2c", "imaging")


def test_the_rig_files_name_only_setups_that_exist():
    for rig in rigs.rigs().values():
        assert {name for name, _ in rig.vr} <= set(streams.choices("vr")), rig.id


def test_the_page_is_directly_below_stimulation_everywhere():
    from pyris.gui.auxrec.window import AuxRecWindow
    from pyris.gui.fiber.window import FiberWindow
    from pyris.gui.main_window import MainWindow
    from pyris.gui.page_list import TITLES
    from pyris.gui.twophoton.window import TwoPhotonWindow
    for window in (MainWindow, FiberWindow, TwoPhotonWindow, AuxRecWindow):
        assert window.PAGES[window.PAGES.index("Stim") + 1] == "VR" and len(window.PAGES) == len(window.PAGE_ICONS)
        assert window.PAGE_ICONS[window.PAGES.index("VR")] == "virtual-reality"
    assert TITLES["VR"] == "Sensory stimuli"


@pytest.fixture
def app(tmp_path, monkeypatch):
    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style
    # copies of the setups, so that the last settings beside the real ones stay as they are
    folder = tmp_path / "rigs"
    shutil.copytree(config.REPO_ROOT / config.OWN_SETUPS / "rigs", folder, ignore=shutil.ignore_patterns("session.yaml", "profiles", "this_computer.yaml"))
    monkeypatch.setattr(rigs, "RIG_FOLDER", folder)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()

    def until(done, seconds=30):
        end = time.monotonic() + seconds
        while not done():
            assert time.monotonic() < end, "took too long"
            app.processEvents()
            time.sleep(0.003)
    app.until = until
    return app


def place(tmp_path, cfg):
    cfg.update(save_folder=str(tmp_path / "raw"), records_folder=str(tmp_path / "records"), test_stack_id_folder=str(tmp_path / "ids"),
               min_free_disk_gb=0, _simulate=True)
    return cfg


@pytest.fixture
def aux(app, tmp_path):
    from pyris.engine.auxrec.engine import AuxRecEngine
    from pyris.gui.auxrec.window import AuxRecWindow
    cfg = place(tmp_path, copy.deepcopy(settings("rig4-2p-aux")))
    cfg["simulation"]["first_s"] = 1000  # no recording in between
    w = AuxRecWindow(AuxRecEngine(cfg))
    w.show()
    app.until(lambda: w.engine.state != "starting")
    yield w
    w._may_close = True
    w.close()
    app.processEvents()


def test_dome_and_flat_displays_are_chosen_from_the_list(app, aux, monkeypatch):
    from PySide6 import QtWidgets
    asked = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "question", lambda *a: asked.append(a[1]) or QtWidgets.QMessageBox.StandardButton.No)
    from pyris.gui.vr.page import VRPage
    page = VRPage(aux, aux.cfg, "aux")  # the page of an imaging window; the auxiliary computer has one of its own (gui/vr/system.py)
    page.setParent(aux)  # as in an imaging window: the page and what it opens live as long as the window
    page.show()
    page.look()
    app.until(lambda: page.parts[0].name)
    dome = page.parts[0].windows[0]
    assert page.screen.currentData() == DOME and page.parts[0].name == DOME and dome in aux.guests
    assert not page.parts[1].name  # the controller is opened with its tab
    page.tabs.setCurrentIndex(1)
    assert page.parts[1].name == "rig4-2p-aux vrcontrol"
    page.tabs.setCurrentIndex(0)
    app.until(dome.rec_btn.isEnabled)

    dome.rec_btn.click()
    app.until(dome.stop_btn.isEnabled)
    page.screen.setCurrentIndex(page.screen.findData(FLAT))
    page._changed()
    assert asked == ["Virtual reality"] and page.screen.currentData() == DOME and page.parts[0].windows == [dome]  # the answer was no
    dome.stop_btn.click()
    app.until(lambda: dome.engine.state == "idle")

    page.screen.setCurrentIndex(page.screen.findData(FLAT))
    page._changed()
    assert len(page.parts[0].windows) == 4
    assert dome not in aux.guests and page.parts[0].name == FLAT and list(page.parts[0].whole.wins) == ["A", "B", "C", "D"]
    assert not page.parts[1].name  # the controller of the dome does not go with these
    app.until(lambda: all(w.engine.state == "idle" for w in page.parts[0].windows))


def test_the_auxiliary_computer_opens_screen_and_ball_together(app, aux):
    assert aux.vr.page is None  # nothing is opened at the start
    aux.show_page("VR")
    app.until(lambda: aux.vr.display is not None and aux.vr.ball is not None)
    v = aux.vr
    assert [p.name for p in v.page.parts] == [DOME, "rig4-2p-aux vrcontrol"] and FLAT not in v.page.known  # one window for each screen
    shown = [n for i, n in enumerate(v.settings_list.names) if not v.settings_list.nav.item(i).isHidden()]
    assert "Air puff" in shown and "Sound" not in shown  # rig 4 has no sound card
    app.until(lambda: v.display.rec_btn.isEnabled() and v.ball.rec_btn.isEnabled() and v.feedback_btn.isEnabled())
    v.feedback_btn.click()
    app.until(lambda: v.display.stop_btn.isEnabled() and v.stop_btn.isEnabled())
    v.stop_btn.click()
    app.until(lambda: v.display.engine.state == "idle" and v.ball.engine.state == "idle")


def test_nothing_is_opened_during_a_recording(app, aux, monkeypatch):
    monkeypatch.setattr(type(aux.engine), "state", property(lambda self: "recording"))
    aux.show_page("VR")
    app.until(lambda: aux.vr.page is not None and aux.vr.page.parts[0].waits)
    page = aux.vr.page
    app.until(lambda: not page.screen.isEnabled())
    assert not page.parts[0].name and "being recorded" in page.parts[0].words.text()
    monkeypatch.undo()
    app.until(lambda: page.parts[0].name == DOME and page.screen.isEnabled())


def test_a_running_stimulus_is_asked_for_before_the_program_closes(app, aux, monkeypatch):
    from PySide6 import QtWidgets
    answers = [QtWidgets.QMessageBox.StandardButton.No]
    monkeypatch.setattr(QtWidgets.QMessageBox, "question", lambda *a: answers[0])
    aux.show_page("VR")
    app.until(lambda: aux.vr.page is not None and aux.vr.page.parts[0].name)
    dome = aux.vr.page.parts[0].windows[0]
    app.until(dome.rec_btn.isEnabled)
    dome.rec_btn.click()
    app.until(dome.stop_btn.isEnabled)
    app.until(helpers.recording)  # nothing else may use all cores while the picture follows the animal
    assert not aux.may_close()
    answers[0] = QtWidgets.QMessageBox.StandardButton.Yes
    assert aux.may_close()


def test_the_four_setups_have_one_page_together(app, tmp_path, monkeypatch):
    from pyris.gui import units_window
    monkeypatch.setattr(units_window, "load_config", lambda path, load=units_window.load_config: place(tmp_path, load(path)))
    rig = rigs.rigs()["rig1-wf-1c-4x"]
    w = units_window.UnitsWindow(rig, True, "")
    w.show()
    app.until(lambda: all(x.engine.state != "starting" for x in w.wins.values()))
    try:
        for i, name in ((2, "B"), (3, "C")):
            w.tabs.setCurrentIndex(i)
            w.wins[name].show_page("VR")
            app.until(lambda: w.vr_page is not None and w.vr_page.parent() is w.wins[name].vr and w.vr_page.parts[0].name)
            whole = w.vr_page.parts[0].whole
            app.until(lambda: whole.tabs.currentIndex() == i)
        assert len(w.guests) == 4 and w.vr_page.parts[0].name == FLAT
        w.wins["C"].vr.let_go()  # it is opened again with another profile
        assert w.vr_page.parent() is None
        w.tabs.setCurrentIndex(2)
        app.until(lambda: w.vr_page.parent() is w.wins["B"].vr)
        app.until(lambda: all(g.engine.state == "idle" for g in w.guests))
    finally:
        for x in w.wins.values():
            x._may_close = True
        for x in w.guests:
            x._may_close = True
        w.close()
        app.processEvents()
