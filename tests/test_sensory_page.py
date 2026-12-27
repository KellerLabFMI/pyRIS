"""The page Sensory stimuli: the VR controller and sound, apart from what acts directly on the brain (gui/sensory_page.py)."""

import pytest
from test_all_pages import opened  # noqa: F401

from pyris.engine.stim.modules import MODULES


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


def test_only_sound_is_sensory():
    assert [k for k, m in MODULES.items() if m.sensory] == ["sound"]
    assert MODULES["sound"].page == "Sensory stimuli" and MODULES["opto"].page == "Stimulation"


def test_each_module_is_on_one_page(opened, monkeypatch, tmp_path):  # noqa: F811
    from pyris.engine.stim import control
    monkeypatch.setattr(control, "save_overrides", lambda *a: None)  # the setup of the repository stays as it is
    w = opened("rig1-wf-2c-aux")
    brain, sensory = w.stim, w.sensory.sound
    shown(w, "Stim")
    assert "sound" not in brain.keys and not any(t.startswith("Sound") for t in menu(brain))
    assert w.vr is w.sensory.vr and not sensory.made  # nothing is made before it is looked at
    shown(w)
    assert w.vr.isVisible() and not sensory.isVisible()
    w.sensory.show_view(1)
    assert sensory.isVisible() and not w.vr.isVisible()
    assert sensory.keys == ["sound"] and sensory.shown == "sound" and sensory.off_btns["sound"].isHidden()
    assert menu(sensory) == ["Make my own\u2026"]
    sensory.new_module()
    light = sensory.shown
    assert not sensory._list_refused and light != "sound"
    assert sensory.keys == ["sound", light] and not sensory.off_btns[light].isHidden() and light not in brain._listed()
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
    assert {"TMS", "Sound"} <= rows(w.stim)
    shown(w)
    w.sensory.show_view(1)
    assert {"TMS", "Sound"} <= rows(w.sensory.sound)


@pytest.mark.parametrize("name, page_locked, views", [
    ("rig1-wf-2c", True, (True, True)), ("rig1-wf-2c-aux", False, (False, False)), ("rig8-fiber", False, (True, False))])
def test_it_is_open_where_one_of_its_views_is(opened, name, page_locked, views):  # noqa: F811
    w = opened(name)
    assert ("VR" in w.page_list.locked) == page_locked
    assert tuple(bool(w.sensory.locked[i]) for i in range(2)) == views == tuple(not w.sensory.tabs.isTabEnabled(i) for i in range(2))
    if not page_locked:
        shown(w)
        assert w.sensory.stack.currentWidget() is (w.sensory.sound if views[0] else w.sensory.vr)


def test_on_a_single_computer_the_recorder_gives_the_sound(opened):  # noqa: F811
    w = opened("rig1-wf-optostim")
    recorder = w.auxrec.guest
    assert recorder is not None and w.sensory.sound.stim is recorder.engine.stim and not any(w.sensory.locked.values())
    assert "sound" not in w.stim._listed() and "sound" not in recorder.stim._listed()


def test_a_refused_recording_names_the_page():
    from types import SimpleNamespace

    from pyris.engine.stim.own import OwnModule
    from pyris.engine.stim.control import ImagingStim
    m = OwnModule("own_1", {"name": "Masking light", "sensory": True})
    stim = SimpleNamespace(chosen=lambda: ["own_1"], own_page=lambda k: False, modules={"own_1": m}, problems=lambda k: [], armed=set())
    with pytest.raises(RuntimeError, match="Masking light is chosen on the page Sensory stimuli, but not armed"):
        ImagingStim.for_recording(stim, 10.0)
