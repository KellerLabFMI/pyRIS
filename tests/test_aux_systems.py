"""The pages of an auxiliary computer that have a viewer and something beside it: Stimulation, Behaviour cameras, Data viewer; and the choice of the devices of the
setup (gui/stim_system.py, gui/behaviour/window.py, gui/all_pages.py, gui/setup_devices.py)."""

import copy
import time

import pytest
from test_all_pages import opened  # noqa: F401
from test_sensory_page import no_recording_in_between  # noqa: F401  used by itself

from pyris.engine.stim.modules import MODULES


@pytest.fixture(autouse=True)
def nothing_saved(monkeypatch):
    """The setups of the repository stay as they are."""
    from pyris.engine.stim import control
    from pyris.gui import setup_devices
    monkeypatch.setattr(control, "save_overrides", lambda *a: None)
    saved = []
    monkeypatch.setattr(setup_devices, "save_overrides", lambda cfg, new: saved.append(new))
    return saved


def until(done, seconds=20):
    from PySide6 import QtWidgets
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "took too long"
        QtWidgets.QApplication.processEvents()
        time.sleep(0.005)


def settings(key, **more):
    return {**copy.deepcopy(MODULES[key].defaults()), **more}


def test_one_train_starts_at_once_and_is_not_repeated():
    s = settings("opto", train_delay_s=5.0, trains=8, train_on_s=2.0, inter_hz=10.0)
    one = MODULES["opto"].one_train(s)
    on, off = MODULES["opto"].edges(one, 1000.0)["trigger"]
    assert on[0] == 0 and off[-1] <= 2000 and len(on) == 20
    assert s["trains"] == 8 and s["train_delay_s"] == 5.0  # the settings themselves stay
    with pytest.raises(ValueError):  # a shock is never given beside a recording
        MODULES["ect"].one_train(settings("ect"))


def test_every_module_says_in_a_few_words_what_it_gives():
    for key in ("opto", "tms", "ect", "tdcs", "ttis", "dbs", "transcranial", "photoconversion"):
        words = MODULES[key].short(settings(key))
        assert words and len(words) < 60, key


def test_the_pulses_are_switched_on_and_a_train_is_given_by_hand(opened):  # noqa: F811
    w = opened("rig4-2p-aux")
    w.show_page("Stim")
    page, s = w.stim_page, w.engine.stim
    until(lambda: page.train_btn.isEnabled())
    assert page.view == "Viewer" and page.shown == "opto" and page.on_btn.text() == "Pulses off" and "opto" not in s.armed
    s.set_device("opto", light="637 nm", mw=4.0)
    page.train_btn.click()
    assert s.times_given("opto") == 1 and not page.train_btn.isEnabled() and page.given.text() == "1" and page.light.text() == "637 nm, 4 mW"
    with pytest.raises(RuntimeError):  # not while this train runs
        s.arm("opto")
    s.hand_until = 0.0  # it is over
    page.on_btn.click()
    assert "opto" in s.armed and s.uses("opto") and page.on_btn.text() == "Pulses on" and not page.train_btn.isEnabled()
    assert "switch them off" in page.train_btn.toolTip()
    page.on_btn.click()
    assert "opto" not in s.armed and not s.uses("opto")
    s.use("opto", True)  # as after a new start: it was on in the last session
    page.refresh()
    assert page.leave_btn.isVisible()
    page.leave_btn.click()
    assert not s.uses("opto") and not page.leave_btn.isVisible()


def test_a_train_given_by_hand_ends_when_a_recording_begins(opened):  # noqa: F811
    s = opened("rig4-2p-aux").engine.stim
    until(lambda: not s.not_by_hand("opto"))
    s.by_hand("opto")
    assert s.hand_until > time.monotonic()
    s._end_hand()
    assert s.hand_until == 0.0


def test_the_devices_of_the_setup_are_ticked_on_the_page_devices(opened):  # noqa: F811
    w = opened("rig4-2p-aux")
    w.show_page("Devices")
    page = w.added_pages["Devices"].page
    choice, s = page.choices["stimulation"], w.engine.stim
    until(lambda: choice.boxes["tms"].isEnabled())
    assert choice.boxes["opto"].isChecked() and "sound" not in choice.boxes and not w.page_list.item("Stim").isHidden()
    choice.boxes["tms"].click()
    assert "tms" in s.added() and not s.uses("tms") and choice.shown == "tms"  # it is switched on in the viewer
    page.refresh()
    assert page.entries["stimulation"].state._label.text() == "Line not set"
    choice.boxes["tms"].click()
    choice.boxes["opto"].click()
    assert not s.added() and w.page_list.item("Stim").isHidden()
    choice.boxes["opto"].click()
    assert not w.page_list.item("Stim").isHidden()
    choice.light.setText("637 nm")
    choice.light.editingFinished.emit()
    assert s.device("opto")["light"] == "637 nm" and w.cfg["stim"]["devices"]["opto"]["light"] == "637 nm"


def test_the_cameras_of_the_setup_are_ticked_on_the_page_devices(opened, nothing_saved):  # noqa: F811
    w = opened("rig4-2p-aux")
    w.show_page("Devices")
    page = w.added_pages["Devices"].page
    page.open_entry("cameras")
    cameras = page.choices["cameras"]
    assert cameras.isVisible() and cameras.boxes["eye"].isChecked() and not cameras.boxes["face"].isEnabled()
    cameras.boxes["eye"].click()
    assert list(nothing_saved[-1]["behaviour"].values()) == [None] and not cameras.boxes["eye"].isChecked()


def test_the_camera_page_has_a_viewer_and_settings_and_its_wiring_is_under_devices(opened):  # noqa: F811
    w = opened("rig4-2p-aux")
    w.show_page("Behaviour")
    until(lambda: w.view_switch.isVisible())
    guest = w.behaviour.guest
    assert guest.cfg["save_folder"] == w.cfg["save_folder"]  # none was chosen for the camera: beside the files of the recorder
    assert guest.split and guest.record_page.isVisible() and not guest.settings.isVisible()
    w.behaviour.system_shown.show_view("Settings")
    assert not guest.record_page.isVisible() or w.behaviour.system_shown.view == "Settings"
    guest._enter_input()
    assert w.PAGES[w.pages.currentIndex()] == "Devices" and w.added_pages["Devices"].page.choices["cameras"].isVisible()


def test_the_backup_is_beside_the_data_viewer(opened):  # noqa: F811
    w = opened("rig4-2p-aux")
    assert "Recordings" not in w.PAGES
    page = w.added_pages["Playback"]
    assert not page.later.made  # nothing is built before it is looked at
    w.show_backup()
    until(lambda: w.backup.isVisible() and "Backup" in w.view_switch.buttons)
    assert page.view == "Backup" and w.PAGES[w.pages.currentIndex()] == "Playback"
    w.view_switch.buttons["Viewer"].click()
    until(lambda: page.later.made and page.page.playback.isVisible())
    assert not w.backup.isVisible()


def test_training_quests_and_optics_are_not_shown_at_rig_4(opened):  # noqa: F811
    w = opened("rig4-2p-aux")
    assert all(w.page_list.item(p).isHidden() for p in ("Training", "Quests"))
    shown = [p for p in w.page_list.order() if not w.page_list.item(p).isHidden()]
    assert shown == ["Record", "VR", "Stim", "Behaviour", "Playback", "Channels", "Devices", "Settings"]
