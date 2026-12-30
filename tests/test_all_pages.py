"""Every program shows all modules of a setup, whatever it does itself: those of another machine locked, the others filled."""

import pytest

from pyris import rigs
from pyris.gui.page_list import MODULES, module_of


@pytest.fixture
def opened(tmp_path, monkeypatch):
    from PySide6 import QtWidgets

    from pyris.engine import viewing
    monkeypatch.setattr(viewing, "KEPT", tmp_path / "kept")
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
        for x in w.windows:  # its pages ephys and Behaviour camera have engines of their own, whose processes would go on and slow down all later tests
            x.timer.stop()  # it asks the engine for images
            x._may_close = True
            x.ended = True
            x.engine.shutdown()
        w.close()
        w.deleteLater()


@pytest.mark.parametrize("name", ["rig2-2p-aux", "rig1-wf-2c-aux", "behaviour-camera"])
def test_a_listener_has_all_modules(opened, name):
    from PySide6 import QtWidgets
    w = opened(name)
    shown = [module_of(p) for p in w.page_list.order()]
    recorder = w.HERE == "aux"  # the backup is beside its data viewer
    assert set(MODULES) - ({"Recordings"} if recorder else set()) <= set(shown) and ("Recordings" in shown) != recorder
    always = {"Playback", "Channels", "Devices", "Settings"} | (set() if recorder else {"Recordings"})
    assert not always & set(w.page_list.locked) and "Acquire" in w.page_list.locked and "Log" not in shown
    above = [p in w.page_list.locked for p in w.page_list.order()[:-3]]
    assert above == sorted(above) and shown[-3:] == ["Channels", "Devices", "Settings"]  # locked ones below the others
    for page in always:
        w.show_page(page)
        QtWidgets.QApplication.processEvents()
        assert w.PAGES[w.pages.currentIndex()] == page and w.pages.currentWidget().isVisible(), page
    w.show_backup()
    QtWidgets.QApplication.processEvents()
    assert w.pages.currentWidget().isAncestorOf(w.backup) and w.backup.check_btn.isVisible()
    if name != "behaviour-camera":  # that one belongs to no room yet
        assert "It is on Main of" in w.page_list.locked["Acquire"]


def test_the_lines_of_an_imaging_setup_and_the_test_of_its_outputs_are_on_channels(opened):
    w = opened("rig1-wf-2c")
    w.show_page("Channels")
    page = w.pages.currentWidget()
    outputs = page.parts.outputs.table
    assert [page.tabs.tabText(k) for k in range(2)] == ["Inputs", "Outputs"] and page.tabs.currentIndex() == 1  # its recorder is on another computer
    assert outputs.rowCount() > 3 and page.tests is w.devices.tests and page.tests.isVisible()
    assert all(outputs.item(r, 2).text() == "Dev1 (simulated)" for r in range(outputs.rowCount()))
    assert "Training" in w.page_list.locked  # on Aux


def test_inputs_and_outputs_of_the_imaging_and_the_recorder_in_one_window(opened):
    w = opened("rig1-wf-optostim")
    w.show_page("Channels")
    page = w.pages.currentWidget()
    assert page.tabs.currentIndex() == 0 and page.recorded.isVisible() and not page.tests.isVisible()
    others, outputs = ([[t.item(r, c).text() for c in (0, 1, 2, 4)] for r in range(t.rowCount())] for t in (page.parts.inputs.table, page.parts.outputs.table))
    assert others == [["Camera 0", "PFI1", "Dev6 (simulated)", "Exposure output of the camera"]]
    assert ["LED 470", "port0/line2", "Dev6 (simulated)", "TTL input of the light"] in outputs
    assert ["405 nm", "ao0", "Dev4 (simulated)", "Modulation input of the light"] in outputs  # another board
    assert {r.name for r in page.tests.rows.values()} <= {row[0] for row in outputs}
    page.tabs.setCurrentIndex(1)
    assert page.tests.isVisible() and not page.recorded.isVisible()


def test_the_board_of_a_line():
    from pyris import rigs
    from pyris.drivers import catalogue
    from pyris.engine.config import load_config
    cfg = load_config(rigs.rigs()["rig1-wf-optostim"].path)
    assert catalogue.device_of(cfg, "board", "port0/line2") == catalogue.device_of(cfg, "board", "/Dev6/PFI1") == "Dev6 (NI PCIe-6363)"
    assert catalogue.device_of(cfg, "board", "Dev2/ao0") == "Dev2"  # not the board that was chosen, so its model is not known
    inputs, outputs = catalogue.in_and_out(load_config(rigs.rigs()["rig2-wf-1c-aux"].path))
    assert ("LED 470", "PFI14") in [(x.name, x.line) for x in outputs] and ("ECT: Trigger line", "port0/line8") in [(x.name, x.line) for x in outputs]
    assert "PFI2" in [x.line for x in inputs] and "PFI14" not in [x.line for x in inputs]


def test_channels_devices_and_settings_are_at_the_lower_border_and_quests_is_last(opened):
    from PySide6 import QtWidgets
    w = opened("rig1-wf-2c")
    QtWidgets.QApplication.processEvents()
    order = w.page_list.order()
    assert order[-3:] == ["Channels", "Devices", "Settings"]
    free = [p for p in order[:-3] if p not in w.page_list.locked]
    assert free[-1] == "Quests" and "Optics" in free
    last, border = (w.nav.visualItemRect(w.page_list.item(p)) for p in (order[-4], "Channels"))
    end = w.nav.visualItemRect(w.page_list.item("Settings")).bottom()
    assert border.top() - last.bottom() > 20 and 0 <= w.nav.viewport().height() - end < 12


def test_quests_is_switched_off_for_a_setup_and_not_for_a_user(opened, tmp_path, monkeypatch):
    from pyris.engine import profiles, page_switch
    monkeypatch.setattr(page_switch, "_file", lambda cfg: tmp_path / "pages.yaml")
    w = opened("rig1-wf-2c")
    w.show_page("Settings")
    from pyris.gui.pages_part import PagesPart
    box = w.settings.findChild(PagesPart).boxes["Quests"]
    kept = profiles.comparable(profiles.snapshot(w.cfg))
    assert box.isChecked() and not w.page_list.item("Quests").isHidden()
    box.setChecked(False)
    assert w.page_list.item("Quests").isHidden() and profiles.comparable(profiles.snapshot(w.cfg)) == kept
    assert opened("rig1-wf-2c").page_list.item("Quests").isHidden()  # at the next start
    box.setChecked(True)
    assert not w.page_list.item("Quests").isHidden()


def test_the_eeg_of_the_rig_2_widefield_is_on_its_listener(opened):
    w = opened("rig2-wf-1c-aux")  # its inputs are not entered yet
    assert w.ephys.names == ["rig2-wf-1c eeg"] and not {"Ephys", "VR", "Record", "Stim"} & set(w.page_list.locked)
    w.show_page("Ephys")
    assert w.ephys.isVisible()
    assert "Ephys" in opened("rig2-wf-1c").page_list.locked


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
    assert w.ephys.names == ["xdaq-lfp"] and not {"Ephys", "Stim", "Record"} & set(w.page_list.locked)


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


@pytest.fixture
def private(tmp_path, monkeypatch):
    """The names that somebody gives in a test are not kept in rigs/."""
    from pyris.engine import aliases
    monkeypatch.setattr(aliases, "_file", lambda: tmp_path / "aliases.yaml")


@pytest.mark.parametrize("name, like", [("rig1-wf-2c-aux", "OpticsTab"), ("rig2-2p-aux", "OpticsPage")])
def test_quests_and_optics_are_on_a_listener_too(opened, name, like, tmp_path, monkeypatch):
    from PySide6 import QtWidgets

    from pyris.engine import page_switch
    from pyris.gui.pages_part import PagesPart
    monkeypatch.setattr(page_switch, "_file", lambda cfg: tmp_path / "pages.yaml")
    w = opened(name)
    assert not {"Quests", "Optics"} & set(w.page_list.locked)
    free = [p for p in w.page_list.order() if p not in w.page_list.locked]
    assert free[-4] == "Quests"  # then Channels, Devices, Settings
    w.show_page("Optics")
    QtWidgets.QApplication.processEvents()
    page = w.added_pages["Optics"].page
    assert type(page).__name__ == like and page.live_box.isHidden() and len(page.channels()) == 2
    w.show_page("Quests")
    QtWidgets.QApplication.processEvents()
    boxes = w.settings.findChild(PagesPart).boxes
    boxes["Optics"].setChecked(False)
    assert w.page_list.item("Optics").isHidden() and not w.page_list.item("Quests").isHidden()
    boxes["Quests"].setChecked(False)
    again = opened(name)
    assert again.page_list.item("Optics").isHidden() and again.page_list.item("Quests").isHidden()


def test_quests_waits_on_a_listener_that_records(opened, monkeypatch):
    from PySide6 import QtWidgets

    from pyris.engine import helpers
    w = opened("rig1-wf-2c-aux")
    monkeypatch.setattr(helpers, "recording", lambda: True)
    w.show_page("Quests")
    for _ in range(5):
        QtWidgets.QApplication.processEvents()
    assert w.added_pages["Quests"].page is None and w.added_pages["Quests"].why is not None


def test_a_page_without_a_microscope_in_its_setup_has_no_optics(opened):
    w = opened("behaviour-camera")
    assert "Optics" not in w.PAGES and "Quests" in w.PAGES


def test_a_machine_has_the_name_that_the_users_give_it(private):
    from pyris.engine import aliases, machines
    s = rigs.setups()["rig1-wf-2c"]
    aliases.give(s, s.machines[1], "Dome")
    s = rigs.setups()["rig1-wf-2c"]
    assert [m.words for m in s.machines] == ["Main", "Dome"] and s.machines[1].role == "Aux"
    why = machines.lock_reasons(rigs.setups(), "rig1-wf-2c", lambda opens: ["pc-9"])["VR"]
    assert why.startswith("It is on Dome (Aux, PC-9) of ") and why.endswith("You are on Main.")
    assert aliases.wrong(s, s.machines[0], "dome") and aliases.wrong(s, s.machines[0], "Aux 2") and aliases.wrong(s, s.machines[0], "Listener 2") and not aliases.wrong(s, s.machines[1], "Aux") and aliases.wrong(s, s.machines[0], "x" * 25)
    aliases.give(s, s.machines[1], "")
    assert rigs.setups()["rig1-wf-2c"].machines[1].words == "Aux"


def test_names_of_machines_in_the_private_settings(private):
    from pyris.engine import aliases, machines
    abouts = {"rig1-wf-2c": {**rigs.rigs()["rig1-wf-2c"].about, "aliases": {"main": "Microscope", 1: "Dome"}}}
    s = aliases.named(machines.combine(abouts), abouts)["rig1-wf-2c"]
    assert [m.words for m in s.machines] == ["Microscope", "Dome"]


def test_the_name_is_given_in_the_start_window(private, opened, monkeypatch):
    from PySide6 import QtCore

    from pyris.engine import aliases
    from pyris.gui import profile_dialog
    s = rigs.setups()["rig1-wf-2c"]
    known = rigs.rigs()
    d = profile_dialog.ProfileDialog(known["rig1-wf-2c-aux"].path, None, None, [r for r in known.values() if not r.is_part], True)
    monkeypatch.setattr(profile_dialog, "ask_alias", lambda parent, setup, machine: aliases.give(setup, machine, "Dome") or True)
    d.name_btn.click()
    box = d.machine_box
    assert box.currentText() == "Dome" and box.currentData() == "rig1-wf-2c-aux"
    assert box.itemData(box.currentIndex(), QtCore.Qt.ItemDataRole.ToolTipRole).startswith("Aux: ") and box.toolTip().startswith("Aux: ")
    d.deleteLater()
    assert s.machines[1].alias == ""  # the old answer is not changed


def test_the_data_viewer_of_a_listener_has_the_choices_of_the_user(opened):
    from pyris.engine import users, viewing
    w = opened("rig1-wf-2c-aux")
    view = w.added_pages["Playback"].page
    assert viewing.file_of(view.cfg) == users.folder(w.cfg["_path"]) / ".viewer" / "choices.yaml"
