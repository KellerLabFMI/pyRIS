"""The page Sensory stimuli: the VR controller, sound and the air puff, apart from what acts directly on the brain (gui/sensory_page.py)."""

import pytest
from PySide6 import QtWidgets
from test_all_pages import opened  # noqa: F401

from pyris.engine.stim.modules import MODULES
from pyris.gui.sensory_page import NO_CARD, no_sound


@pytest.fixture(autouse=True)
def no_recording_in_between(monkeypatch):
    """The simulated Main would start one after some seconds, and no module can be made meanwhile."""
    from pyris.engine import config
    load = config.load_config

    def quiet(*a, **k):
        cfg = load(*a, **k)
        if "first_s" in cfg.get("simulation", {}):
            cfg["simulation"]["first_s"] = 1000
        return cfg
    monkeypatch.setattr(config, "load_config", quiet)


def menu(page):
    page._fill_menu()
    return [a.text() for a in page.add_menu.actions() if a.text()]


def shown(w, page="VR"):
    from PySide6 import QtWidgets
    w.show_page(page)
    QtWidgets.QApplication.processEvents()


def section(w, name):
    """A section of the settings of the page VR on an auxiliary computer."""
    from PySide6 import QtWidgets
    w.show_page("VR")
    w.sensory.show_view("Settings")
    w.sensory.settings_list.show_section(name)
    QtWidgets.QApplication.processEvents()


def test_only_sound_is_sensory():
    assert [k for k, m in MODULES.items() if m.sensory] == ["sound"]
    assert MODULES["sound"].page == "Sensory stimuli" and MODULES["opto"].page == "Stimulation"


def test_each_module_is_on_one_page(opened, monkeypatch, tmp_path):  # noqa: F811
    from PySide6 import QtWidgets

    from pyris.engine.stim import control
    monkeypatch.setattr(control, "save_overrides", lambda *a: None)  # the setup of the repository stays as it is
    w = opened("rig1-wf-2c-aux")
    brain, sensory = w.stim, w.sensory.sound
    shown(w, "Stim")
    w.stim_page.show_view("Settings")
    QtWidgets.QApplication.processEvents()
    assert "sound" not in brain.keys and not any(t.startswith("Sound") for t in menu(brain))
    assert w.vr is w.sensory.vr and not sensory.made  # nothing is made before it is looked at
    shown(w)
    assert w.sensory.viewer.isVisible() and not sensory.isVisible()
    section(w, "Sound")
    assert sensory.isVisible() and not w.sensory.viewer.isVisible()
    assert sensory.keys == ["sound"] and sensory.shown == "sound" and sensory.off_btns["sound"].isHidden()
    assert menu(sensory) == ["Make my own\u2026"]
    sensory.new_module()
    light = sensory.shown
    QtWidgets.QApplication.processEvents()  # a new button is shown by its layout
    assert not sensory._list_refused and light != "sound"
    QtWidgets.QApplication.processEvents()  # the list shows its new buttons once they have their places
    assert sensory.keys == ["sound", light] and sensory.off_btns[light].isVisible() and sensory.off_btns["sound"].isHidden() and light not in brain._listed()
    w.engine.stim.edit(light, "Masking light", "digital", 0.0, 5.0)  # another name does not move it to the other page
    assert w.engine.stim.modules[light].sensory
    sensory.off_btns[light].click()
    assert sensory.keys == ["sound"] and menu(sensory) == ["Masking light", "Make my own\u2026"] and "Masking light" not in menu(brain)
    brain.new_module()
    assert brain.shown in brain.keys and brain.shown not in sensory._listed()


def test_the_pulses_of_the_other_page_are_drawn_too(opened):  # noqa: F811
    w = opened("rig1-wf-2c-aux")
    s = w.engine.stim
    s.use("tms", True)
    s.change("sound", volts="0.3")
    s.use("sound", True)

    def rows(page):
        return {text.split()[0] for _, text in page.plot.getAxis("left")._tickLevels[0]}
    shown(w, "Stim")
    w.stim_page.show_view("Settings")
    assert {"TMS", "Sound"} <= rows(w.stim)
    section(w, "Sound")
    assert {"TMS", "Sound"} <= rows(w.sensory.sound)


@pytest.mark.parametrize("name, page_locked, views", [
    ("rig1-wf-2c", True, (True, True, True)), ("rig1-wf-2c-aux", False, (False, False, False)), ("rig8-fiber", True, (True, True, True)), ("rig4-2p-aux", False, (False, True, False))])
def test_it_is_open_where_one_of_its_views_is(opened, name, page_locked, views):  # noqa: F811
    w = opened(name)
    assert ("VR" in w.page_list.locked) == page_locked
    assert tuple(bool(w.sensory.locked[i]) for i in range(3)) == views
    if name.endswith("-aux"):
        s = w.sensory.settings_list
        hidden = [s.nav.item(s.names.index(n)).isHidden() for n in ("Sound", "Air puff")]
    else:
        hidden = [not w.sensory.tabs.isTabVisible(i) for i in (1, 2)]
    assert hidden == list(views[1:])
    assert w.page_list.item("VR").isHidden() == page_locked
    if not page_locked:
        shown(w)
        assert w.sensory.viewer.isVisible()


def test_sound_is_shown_where_there_is_a_card_or_a_module_of_the_user():
    from types import SimpleNamespace
    stim, own = (SimpleNamespace(modules={"sound": MODULES["sound"], **more}) for more in ({}, {"own_1": SimpleNamespace(sensory=True)}))

    def cfg(card, ready=True, simulate=False):
        return {"hardware": {"sound_out": card}, "rig": {"ready": ready}, "_simulate": simulate}
    assert no_sound(cfg("none"), stim) and no_sound(cfg("simulated"), stim) and no_sound({"hardware": {}}, stim)
    assert not no_sound(cfg("ni"), stim) and not no_sound(cfg("none"), own)
    assert not no_sound(cfg("simulated", simulate=True), stim) and not no_sound(cfg("simulated", ready=False), stim)  # only tried out


def test_the_air_puff_is_the_one_of_the_page_training(opened):  # noqa: F811
    w = opened("rig1-wf-2c-aux")
    v, page = w.engine.events, w.sensory
    w.show_page("Training")
    w.training.views.setCurrentIndex(1)
    there = w.training.events
    assert not page.event_views["puff"].made and not there.buttons
    section(w, "Air puff")
    here = page.event_views["puff"].page
    assert here.panel.isVisible() and here.shown == "puff" and here.nothing.isHidden() and not v.added()
    here.line.setText("Dev1/ctr0")
    here.line.editingFinished.emit()
    here.ms.setValue(25)
    v.set_trigger("puff", starts="recording", after_s=1.0, gap_s=2.0)
    here.update_state()
    assert here.arm_btn.isEnabled(), here.status.text()
    here.arm_btn.click()
    assert v.armed == {"puff"} and not here.ms.isEnabled()
    w.show_page("Training")
    w.training.update_state()
    there.update_state()
    assert list(there.buttons) == ["puff"] and there.shown == "puff" and there.ms.value() == 25 and there.disarm_btn.isVisible()
    assert w.training.lines["puff"].text() == "Dev1/ctr0"  # not an old one, which leaving the field would write back
    there.disarm_btn.click()
    there.ms.setValue(40)
    section(w, "Air puff")
    here.update_state()
    assert here.ms.value() == 40 and here.arm_btn.isVisible() and not v.armed
    there.off_btns["puff"].click()
    assert not v.added() and here.shown == "puff"  # off the list there, still here


def test_on_a_single_computer_the_recorder_gives_the_sound(opened):  # noqa: F811
    w = opened("rig1-wf-optostim")
    recorder = w.auxrec.guest
    assert recorder is not None and w.sensory.sound.stim is recorder.engine.stim and w.sensory.locked == {0: "", 1: NO_CARD, 2: ""}
    shown(w)
    w.sensory.show_view(2)
    assert w.sensory.puff.page.events is recorder.engine.events
    assert "sound" not in w.stim._listed() and "sound" not in recorder.stim._listed()


def test_a_refused_recording_names_the_page():
    from types import SimpleNamespace

    from pyris.engine.stim.control import ImagingStim
    from pyris.engine.stim.own import OwnModule
    m = OwnModule("own_1", {"name": "Masking light", "sensory": True})
    stim = SimpleNamespace(chosen=lambda: ["own_1"], own_page=lambda k: False, modules={"own_1": m}, problems=lambda k: [], armed=set())
    with pytest.raises(RuntimeError, match="Masking light is chosen on the page Sensory stimuli, but not armed"):
        ImagingStim.for_recording(stim, 10.0)
