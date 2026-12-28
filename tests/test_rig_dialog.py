"""The window for a new setup, used with its real widgets."""

import time

import pytest
import yaml
from PySide6 import QtWidgets

from pyris import rigs
from pyris.drivers import found
from pyris.engine import computer, config, machines, newrig, profiles
from pyris.engine.config import load_config
from pyris.gui.profile_dialog import ProfileDialog
from pyris.gui.rig_dialog import NOT_SET, RigDialog


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def folder(tmp_path, monkeypatch, private_settings, app):
    (tmp_path / "rigs").mkdir()
    monkeypatch.setattr(config, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(rigs, "RIG_FOLDER", tmp_path / "rigs")
    monkeypatch.setattr(newrig, "host", lambda: "KELLER-TEST")
    return tmp_path / "rigs"


def pick(d, name, data):
    box = d.findChild(QtWidgets.QComboBox, name)
    assert box.findData(data) >= 0, f"{name}: {data}"
    box.setCurrentIndex(box.findData(data))


def add_led(d, led):
    # panels that were taken away live until the next event: the last one is the present one
    d.findChildren(QtWidgets.QComboBox, "add led")[-1].setCurrentIndex(d.findChildren(QtWidgets.QComboBox, "add led")[-1].findData(led))
    d.findChildren(QtWidgets.QPushButton, "add led button")[-1].click()


def field(d, *path):
    return d.fields[path][1]


def widefield(name="rig9-wf"):
    d = RigDialog()
    d.engine_box.setCurrentIndex(d.engine_box.findData("widefield"))
    assert not d.next_btn.isEnabled()
    d.name_edit.setText(name)
    assert not d.next_btn.isEnabled()  # no title yet
    d.title_edit.setText("Widefield, test")
    d.next_btn.click()
    pick(d, "device camera", "pco-panda-42")
    pick(d, "device board", "ni-board")
    add_led(d, "led-470")
    d.next_btn.click()
    return d


def test_new_setup_with_open_lines(folder, app):
    d = widefield()
    assert d.page == 2 and all(p.value(d.cfg) is None for p, *_ in d.fields.values() if not p.wire.start)
    _, _, status = d.fields["leds", 0, "do_line"]
    assert status.text() == NOT_SET
    field(d, "leds", 0, "do_line").setText("line3")
    assert not d.next_btn.isEnabled() and "port0/line2" in status.text()
    field(d, "leds", 0, "do_line").setText("port0/line3")
    assert d.next_btn.isEnabled() and d.cfg["leds"][0]["do_line"] == "port0/line3"
    field(d, "board", "camera_trigger_lines", 0).setText("port0/line3")
    assert not d.next_btn.isEnabled() and "the same" in d.msg.text()
    field(d, "board", "camera_trigger_lines", 0).setText("")
    d.next_btn.click()
    assert d.page == 3 and not d.checked_box.isEnabled() and d.here_box.isEnabled()
    d.here_box.setChecked(True)
    d.next_btn.click()
    assert d.result() == QtWidgets.QDialog.DialogCode.Accepted
    rig = rigs.rigs()["rig9-wf"]
    assert not rig.ready and rig.computers == ("keller-test",) and not rig.missing
    assert load_config(rig.path)["leds"][0]["do_line"] == "port0/line3"


def test_change_until_the_hardware_may_be_used(folder, app, private_settings):
    d = widefield()
    d.next_btn.click()
    d.next_btn.click()
    path = folder / "rig9-wf" / "rig.yaml"
    file = config.private_file(path)
    file.write_text(yaml.safe_dump({"stack_id_folder": "//nas/ids", "rig": {"computers": []}}), encoding="utf-8")

    def change():
        d = RigDialog(path=path)
        assert d.page == 1
        d.next_btn.click()
        return d
    d = change()
    field(d, "board", "device").setCurrentText("Dev2")
    field(d, "board", "camera_trigger_lines", 0).setText("port0/line0")
    field(d, "leds", 0, "do_line").setText("port0/line1")
    d.next_btn.click()
    assert d.checked_box.isEnabled() and not d.checked_box.isChecked()  # complete, but nobody has checked it
    d.checked_box.setChecked(True)
    d.next_btn.click()
    assert rigs.rigs()["rig9-wf"].ready
    assert "nas" not in path.read_text(encoding="utf-8")  # the private settings stay private

    d = change()
    d.next_btn.click()
    assert d.checked_box.isChecked()
    d.back_btn.click()
    field(d, "leds", 0, "do_line").setText("port0/line2")
    d.next_btn.click()
    assert not d.checked_box.isChecked()  # another line: to be checked again
    d.next_btn.click()
    assert not rigs.rigs()["rig9-wf"].ready


def test_led_of_another_wavelength(folder, app):
    d = widefield()
    d.back_btn.click()
    add_led(d, "led-other")
    assert len(d.cfg["leds"]) == 1 and "wavelength" in d.msg.text()  # not guessed
    d.findChildren(QtWidgets.QSpinBox, "wavelength")[-1].setValue(617)
    d.findChildren(QtWidgets.QPushButton, "add led button")[-1].click()
    assert [(e["name"], e["center_nm"], e["suffix"]) for e in d.cfg["leds"]][1] == ("LED 617", 617, "led617")


def test_who_starts_the_frames_changes_the_lines(folder, app):
    d = widefield()
    assert ("board", "camera_trigger_lines", 0) in d.fields
    box = field(d, "board", "frames_started_by")
    box.setCurrentIndex(box.findData("camera"))
    app.processEvents()
    assert ("board", "camera_trigger_lines", 0) not in d.fields and d.cfg["acquisition"]["mode"] == "simultaneous"


def test_look_on_this_computer_chooses_nothing(folder, app, monkeypatch):
    monkeypatch.setattr(found, "here", lambda: {"board": ["Dev1", "Dev7"], "com": []})
    d = widefield()
    d.look_btn.click()
    assert d.found.busy() and not d.look_btn.isEnabled()
    end = time.monotonic() + 20
    while d.found.busy() and time.monotonic() < end:
        app.processEvents()
    assert d.look_btn.isEnabled()
    box = field(d, "board", "device")
    assert [box.itemText(i) for i in range(box.count())] == ["Dev1", "Dev7"] and box.currentText() == ""
    assert d.cfg["board"]["device"] == "" and "Dev7" in d.found.text()


@pytest.mark.parametrize("engine", [e for e, made in rigs.ENGINES.items() if made is not None])
def test_every_kind_of_setup_can_be_made(engine, folder, app):
    d = RigDialog()
    d.engine_box.setCurrentIndex(d.engine_box.findData(engine))
    d.name_edit.setText("rig9")
    d.title_edit.setText("Test")
    for _ in range(4):
        assert d.next_btn.isEnabled(), d.msg.text()
        d.next_btn.click()
    assert rigs.rigs()["rig9"].engine == engine


def test_start_window_shows_the_new_setup(folder, app, monkeypatch):
    first = widefield("first")
    first.next_btn.click()
    first.next_btn.click()
    (folder / "byhand").mkdir()
    (folder / "byhand" / "rig.yaml").write_text("rig: {title: By hand, engine: widefield}\n", encoding="utf-8")
    known = rigs.rigs()
    d = ProfileDialog(known["byhand"].path, rigs=known.values(), simulate=True)
    d._add(d.user_list, "Anna", "Anna", True)
    d.next_btn.click()
    assert d.steps.currentIndex() == 1 and d.change_rig_btn.text() == "Add equipment"

    def use(self):
        self.name_edit.setText("second")
        self.title_edit.setText("Second")
        for _ in range(4):
            self.next_btn.click()
        return self.result()
    monkeypatch.setattr(RigDialog, "exec", use)
    d.new_rig_btn.click()
    assert d.setup_box.currentText() == "Second" and d.room_box.currentText() == "Other" and d.cfg_path == folder / "second" / "rig.yaml"
    assert d.change_rig_btn.isEnabled() and d.simulate and not d.sim_box.isEnabled() and d.open_btn.isEnabled()
    d.open_btn.click()  # the user is new there and gets a profile
    assert d.chosen == "Anna" and profiles.names(d.cfg_path) == ["Anna"]


def test_made_setup_is_offered_beside_those_of_this_computer(folder, app):
    d = widefield("made")
    d.next_btn.click()
    d.next_btn.click()
    (folder / "own").mkdir()
    (folder / "own" / "rig.yaml").write_text("rig: {computers: [pc-1], ready: true}\n", encoding="utf-8")
    offered, rig, simulate = rigs.preselect(rigs.rigs(), folder, "pc-1")
    assert [r.id for r in offered] == ["own", "made"] and (rig, simulate) == ("own", False)
    rigs.remember("made", False, folder)
    assert rigs.preselect(rigs.rigs(), folder, "pc-1")[1:] == ("made", True)


def test_recommended_computer_follows_the_devices(folder, app, monkeypatch):
    monkeypatch.setattr(computer, "here", lambda: computer.Here(16, 31.9, "D:", 2e12))
    d = RigDialog()
    d.engine_box.setCurrentIndex(d.engine_box.findData("widefield"))
    d.name_edit.setText("rig9-wf")
    d.title_edit.setText("Widefield, test")
    d.next_btn.click()
    assert d.computer_table.isHidden() and not d.no_camera.isHidden()
    pick(d, "device camera", "pco-edge-42-cl")
    assert not d.computer_table.isHidden() and d.no_camera.isHidden()
    (_, _, cores), (_, memory, has), (_, _, disk) = d.computer_rows
    end = time.monotonic() + 20
    while d.this_computer is None and time.monotonic() < end:
        app.processEvents()
    assert memory.text() == "64 GB" and (cores.text(), has.text()) == ("16 cores", "32 GB") and "2.0 TB free on D:" in disk.text()
    pick(d, "number of cameras", 2)
    assert memory.text() == "128 GB" and d.next_btn.isEnabled()  # it only informs
    for _ in range(3):
        d.next_btn.click()
    todo = (folder / "rig9-wf" / "TODO.md").read_text(encoding="utf-8")
    assert "- Memory: 128 GB." in todo and "D:" not in todo  # nothing about this computer


def test_a_listener_is_offered_only_the_modules_that_are_free(folder, app, tmp_path):
    other = tmp_path / "other" / "rigs" / "rig9-wf"  # the pyRIS of the Main machine
    other.mkdir(parents=True)
    (other / "rig.yaml").write_text(yaml.safe_dump({"rig": {"title": "Widefield", "engine": "widefield", "room": "rig8", "machines": {
        "main": ["imaging", "stim"], 1: {"opens": "rig9-aux", "modules": ["vr"]}}}}), encoding="utf-8")
    d = RigDialog()
    m = d.machine
    d.engine_box.setCurrentIndex(d.engine_box.findData("auxrec"))
    d.name_edit.setText("rig9-second")
    d.title_edit.setText("Second auxiliary computer")
    assert d.next_btn.isEnabled()
    m.role.setCurrentIndex(1)
    assert not d.next_btn.isEnabled() and "Main machine first" in d.msg.text()

    def look(where):
        m.folder.setText(str(where))
        m.look()
        end = time.monotonic() + 20
        while m.found.busy() and time.monotonic() < end:
            app.processEvents()
    look(tmp_path / "nowhere")
    assert "cannot be reached" in m.found.text() and not d.next_btn.isEnabled()
    look(tmp_path / "other")
    assert m.of.currentData() == "rig9-wf" and m.number.value() == 2  # 1 is taken
    assert [k for k, box in m.boxes.items() if not box.isEnabled()] == ["imaging", "stim", "vr"] and m.boxes["vr"].text() == "VR controller (on Listener 1)"
    m.number.setValue(1)
    assert not d.next_btn.isEnabled() and "already" in d.msg.text()
    m.number.setValue(2)
    m.boxes["auxrec"].setChecked(True)
    for _ in range(4):
        assert d.next_btn.isEnabled(), d.msg.text()
        d.next_btn.click()
    setup, machine = machines.find(rigs.setups(), "rig9-second")
    assert (setup.id, setup.room, setup.title, machine.words, machine.modules) == ("rig9-wf", "rig8", "Widefield", "Listener 2", ("auxrec",))
    assert [x.words for x in setup.machines] == ["Main", "Listener 1", "Listener 2"]
    assert "It is on Listener 1 of Widefield" in machines.lock_reasons(rigs.setups(), "rig9-second")["VR"]
    assert str(tmp_path / "other") not in (folder / "rig9-second" / "rig.yaml").read_text(encoding="utf-8")  # paths are private
    again = RigDialog(path=folder / "rig9-second" / "rig.yaml").machine
    assert again.listener and again.number.value() == 2 and again.modules() == ["auxrec"] and again.wrong() == ""


def test_a_main_machine_in_a_room(folder, app, private_settings):
    file = private_settings / "pyris" / "rigs" / "lab.yaml"
    file.parent.mkdir(parents=True)
    file.write_text("rooms: {surgery: Surgery}\n", encoding="utf-8")
    d = RigDialog()
    d.engine_box.setCurrentIndex(d.engine_box.findData("widefield"))
    d.name_edit.setText("surgery-wf")
    d.title_edit.setText("Epifluorescence")
    d.machine.room.setCurrentIndex(d.machine.room.findData("surgery"))
    d.machine.boxes["imaging"].setChecked(True)
    for _ in range(4):
        d.next_btn.click()
    s = rigs.setups()["surgery-wf"]
    assert (s.room, s.title, s.machines[0].modules) == ("surgery", "Epifluorescence", ("imaging",))


def test_a_new_listener_remembers_the_shared_folder_of_its_main(folder, app, tmp_path):
    from pyris.engine import shared
    far = tmp_path / "far"
    (far / "rig9-wf" / "setups").mkdir(parents=True)
    main = {"title": "Widefield", "engine": "widefield", "room": "rig8", "machines": {"main": ["imaging"], 1: {"opens": "rig9-aux", "modules": ["vr"]}}}
    (far / "rig9-wf" / "setups" / "rig9-wf.yaml").write_text(yaml.safe_dump({"setup": "rig9-wf", "computer": "x", "rig": main}), encoding="utf-8")
    d = RigDialog()
    d.engine_box.setCurrentIndex(d.engine_box.findData("auxrec"))
    d.name_edit.setText("rig9-second")
    d.title_edit.setText("Second auxiliary computer")
    m = d.machine
    m.role.setCurrentIndex(1)
    m.folder.setText(str(far))
    m.look()
    end = time.monotonic() + 20
    while m.found.busy() and time.monotonic() < end:
        app.processEvents()
    assert m.of.currentData() == "rig9-wf" and m.number.value() == 2 and not m.boxes["vr"].isEnabled()
    m.boxes["auxrec"].setChecked(True)
    for _ in range(4):
        assert d.next_btn.isEnabled(), d.msg.text()
        d.next_btn.click()
    path = folder / "rig9-second" / "rig.yaml"
    assert shared.place(path).root == str(far)
    assert config.load_config(path)["current_stack_id_file"] == str(far / "rig9-wf" / "current_stackid.json")
    told = far / "rig9-wf" / "setups" / "rig9-second.yaml"
    while not told.is_file():
        assert time.monotonic() < end + 20
        time.sleep(0.01)
    assert [x.modules for x in shared.setups_in(str(far))["rig9-wf"].machines] == [("imaging",), ("vr",), ("auxrec",)]
