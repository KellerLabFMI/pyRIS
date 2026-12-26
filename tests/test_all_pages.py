"""Every program shows all modules of a setup, whatever it does itself: those of another machine locked, the others filled."""

import pytest

from pyris import rigs
from pyris.gui.page_list import MODULES, module_of


@pytest.fixture
def opened(tmp_path, monkeypatch):
    from PySide6 import QtWidgets

    from pyris.engine import viewer
    monkeypatch.setattr(viewer, "KEPT", tmp_path / "kept")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    made = []

    def open_it(name):
        from pyris.engine.config import load_config
        rig = rigs.rigs()[name]
        cfg = load_config(rig.path)
        cfg["_simulate"] = True
        cfg["save_folder"] = str(tmp_path)
        w = rigs.load_class(rig.engine, window=True)(rigs.load_class(rig.engine)(cfg))
        made.append(w)
        w.show()
        app.processEvents()
        return w
    yield open_it
    for w in made:
        w.timer.stop()  # it asks the engine for images
        w._may_close = True
        w.ended = True
        w.engine.shutdown()
        w.close()
        w.deleteLater()


@pytest.mark.parametrize("name", ["rig2-2p-aux", "rig1-wf-2c-aux", "behaviour-camera"])
def test_a_listener_has_all_modules(opened, name):
    from PySide6 import QtWidgets
    w = opened(name)
    shown = [module_of(p) for p in w.page_list.order()]
    assert {m for m in MODULES if m != "Backup"} <= set(shown)
    always = {"Playback", "Recordings", "Channels", "Devices", "Settings"}
    assert not always & set(w.page_list.locked) and "Acquire" in w.page_list.locked and "Log" not in shown
    above = [p in w.page_list.locked for p in w.page_list.order()[:-2]]
    assert above == sorted(above) and shown[-2:] == ["Channels", "Settings"]  # locked ones below the others
    for page in always:
        w.show_page(page)
        QtWidgets.QApplication.processEvents()
        assert w.PAGES[w.pages.currentIndex()] == page and w.pages.currentWidget().isVisible(), page
    if name != "behaviour-camera":  # that one belongs to no room yet
        assert "It is on Main of" in w.page_list.locked["Acquire"]


def test_the_lines_of_an_imaging_setup_and_the_test_of_its_outputs_are_on_channels(opened):
    w = opened("rig1-wf-2c")
    w.show_page("Channels")
    page = w.pages.currentWidget()
    assert page.table.rowCount() > 3 and page.tests is w.devices.tests and page.isAncestorOf(page.tests)
    assert "Training" in w.page_list.locked  # on Listener 1


def test_channels_and_settings_are_at_the_lower_border_and_quests_is_last(opened):
    from PySide6 import QtWidgets
    w = opened("rig1-wf-2c")
    QtWidgets.QApplication.processEvents()
    order = w.page_list.order()
    assert order[-2:] == ["Channels", "Settings"]
    free = [p for p in order[:-2] if p not in w.page_list.locked]
    assert free[-1] == "Quests" and "Optics" in free
    last, border = (w.nav.visualItemRect(w.page_list.item(p)) for p in (order[-3], "Channels"))
    end = w.nav.visualItemRect(w.page_list.item("Settings")).bottom()
    assert border.top() - last.bottom() > 20 and 0 <= w.nav.viewport().height() - end < 12


def test_quests_is_switched_off_for_a_setup_and_not_for_a_user(opened, tmp_path, monkeypatch):
    from pyris.engine import profiles, page_switch
    monkeypatch.setattr(page_switch, "_file", lambda cfg: tmp_path / "pages.yaml")
    w = opened("rig1-wf-2c")
    w.show_page("Settings")
    from pyris.gui.quests.place import QuestsSwitch
    box = w.settings.findChild(QuestsSwitch).box
    kept = profiles.comparable(profiles.snapshot(w.cfg))
    assert box.isChecked() and not w.page_list.item("Quests").isHidden()
    box.setChecked(False)
    assert w.page_list.item("Quests").isHidden() and profiles.comparable(profiles.snapshot(w.cfg)) == kept
    assert opened("rig1-wf-2c").page_list.item("Quests").isHidden()  # at the next start
    box.setChecked(True)
    assert not w.page_list.item("Quests").isHidden()


def test_the_eeg_of_the_rig_2_widefield_is_on_its_listener(opened):
    w = opened("rig2-wf-1c-aux")  # its inputs are not entered yet
    assert w.ephys.names == ["rig2-wf-1c eeg"] and not {"ePhys", "VR", "Record", "Stim"} & set(w.page_list.locked)
    w.show_page("ePhys")
    assert w.ephys.isVisible()
    assert "ePhys" in opened("rig2-wf-1c").page_list.locked


def test_a_part_can_be_on_another_computer_than_its_setup(tmp_path, monkeypatch):
    monkeypatch.setenv("LAB_CONFIG", str(tmp_path))
    for name, pc in (("rig2-wf-1c", "PC-ONE"), ("rig2-wf-1c-aux", "PC-TWO")):
        own = tmp_path / "pyris" / "rigs" / name / "rig.yaml"
        own.parent.mkdir(parents=True)
        own.write_text(f"rig: {{computers: [{pc}]}}\n", encoding="utf-8")
    known = rigs.rigs()
    assert known["rig2-wf-1c eeg"].computers == known["rig2-wf-1c-aux vrcontrol"].computers == ("pc-two",)


def test_a_planned_listener_opens_with_its_electrodes(opened):
    w = opened("rig8-wf-2c-aux")
    assert w.ephys.names == ["xdaq-lfp"] and not {"ePhys", "Stim", "Record"} & set(w.page_list.locked)


def test_the_led_switched_by_hand_names_the_file():
    from pyris.engine.config import load_config
    from pyris.engine.timing import channels_from_config

    def name(rig, led):
        cfg = load_config(rigs.rigs()[rig].path)
        cfg["acquisition"].update(channel_mode="single", single={"camera": 0, "led": led})
        return channels_from_config(cfg)[0]["suffix"]
    assert [name("surgery-wf-epi", led) for led in (0, 1)] == ["ch525", "ch610"]
    assert name("surgery-iron-maiden", 0) == "cam"
    assert name("rig1-wf-2c", 1) == name("rig1-wf-2c", 0)  # a camera of its own for each channel: its filter names the file


def test_choosing_the_led_in_the_window_changes_the_channel(opened):
    from pyris.engine.timing import channels_from_config
    w = opened("surgery-wf-epi")
    assert w.ch_led.isVisibleTo(w._led_cell.parentWidget())
    w.ch_led.setCurrentIndex(w.ch_led.findText("LED green"))
    assert channels_from_config(w.engine.cfg)[0]["suffix"] == "ch610"
