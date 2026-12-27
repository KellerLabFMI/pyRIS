"""The shared folder of the Main (engine/shared.py): a Listener needs to know nothing else."""

import json
import socket
import time
from pathlib import Path

import pytest
import yaml
from PySide6 import QtWidgets

from pyris import rigs
from pyris.engine import ledswitch, linked, machines, profiles, shared, stackid
from pyris.engine.config import REPO_ROOT, load_config
from pyris.gui.shared_part import SharedPart

MAIN, AUX = "rig2-wf-1c", "rig2-wf-1c-aux"
RIGS = REPO_ROOT / "rigs"


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def private(folder, setup, **values):
    file = folder / "pyris" / "rigs" / setup / "rig.yaml"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(yaml.safe_dump(values), encoding="utf-8")


def file_of(*parts):
    return load_config(RIGS.joinpath(*parts, "rig.yaml"), session=False)["current_stack_id_file"]


def test_the_main_keeps_it_and_the_listeners_find_it_by_the_name_of_its_computer(private_settings):
    assert file_of(AUX) == ""  # nobody knows yet where the Main is
    private(private_settings, MAIN, rig={"computers": ["server"]})
    private(private_settings, AUX, rig={"computers": ["pc-aux"]})
    assert Path(file_of(MAIN)) == shared.here() / MAIN / "current_stackid.json"
    there = str(Path("\\\\SERVER\\pyRIS", MAIN, "current_stackid.json"))
    assert file_of(AUX) == there
    assert file_of(MAIN, "eeg") == there  # a part of the Main whose board is on the Listener


def test_what_was_entered_comes_before_the_lab_and_the_lab_before_the_name(private_settings):
    private(private_settings, MAIN, rig={"computers": ["server"], "shared_folder": "//server/other"})
    assert shared.place(RIGS / AUX / "rig.yaml").root == "//server/other"
    shared.enter(MAIN, "//nas/pyRIS")
    where = shared.place(RIGS / AUX / "rig.yaml")
    assert (where.root, where.entered, where.main, where.own) == ("//nas/pyRIS", True, MAIN, False)
    shared.enter(MAIN, "")
    assert not shared.place(RIGS / AUX / "rig.yaml").entered
    private(private_settings, AUX, current_stack_id_file="//nas/now.json")
    assert file_of(AUX) == "//nas/now.json"  # still possible in the private settings


def test_two_programs_of_one_computer_use_its_own_folder(private_settings):
    private(private_settings, MAIN, rig={"computers": [socket.gethostname()]})
    assert file_of(AUX) == file_of(MAIN) != ""
    assert file_of("rig1-wf-1c-4x", "B") == str(shared.here() / "rig1-wf-1c-4x" / "B" / "current_stackid.json")


def test_a_setup_that_no_rig_file_names_is_told_its_main():
    path = RIGS / "behaviour-camera" / "rig.yaml"
    assert file_of("behaviour-camera") == "" and not shared.place(path).says
    shared.enter(MAIN, "//nas/pyRIS", "behaviour-camera")
    assert shared.place(path).main == MAIN and Path(file_of("behaviour-camera")) == Path("//nas/pyRIS", MAIN, "current_stackid.json")


def test_an_old_profile_does_not_hide_it():
    path = RIGS / MAIN / "rig.yaml"
    cfg = load_config(path, session=False)
    profiles.save("Anna", {**cfg, "current_stack_id_file": "data/current_stackid.json"}, None)
    assert Path(profiles.load("Anna", path)["current_stack_id_file"]) == shared.here() / MAIN / "current_stackid.json"


def test_settings_outside_the_setups_name_their_file_themselves(tmp_path):
    (tmp_path / "rig.yaml").write_text("current_stack_id_file: x.json\n", encoding="utf-8")
    assert load_config(tmp_path / "rig.yaml")["current_stack_id_file"] == "x.json" and shared.of({"_path": str(tmp_path / "rig.yaml")}) is None


@pytest.fixture
def two(tmp_path, monkeypatch):
    """The Main has been started once, and its folder is shared: what the Listener reaches as `far` is that folder."""
    main = RIGS / MAIN / "rig.yaml"
    pyris = tmp_path / "pyRIS of the Main"
    with monkeypatch.context() as patch:
        patch.setattr(shared, "here", lambda: pyris / "data" / "shared")
        shared.tell(main, shared.place(main))
        written = file_of(MAIN)
    return pyris, pyris / "data" / "shared", written


def test_the_stack_id_and_the_save_folders_arrive(two, monkeypatch):
    _, far, written = two
    shared.enter(MAIN, str(far))
    aux = load_config(RIGS / AUX / "rig.yaml", session=False)
    assert Path(aux["current_stack_id_file"]) == Path(written)
    assert stackid.read_current(aux["current_stack_id_file"]) is None  # reached, and nothing recorded yet
    stackid.write_current(written, "S1-T350000", MAIN, [350000])
    assert stackid.read_current(aux["current_stack_id_file"])["stack_ids"] == [350000]
    assert linked.Linked(aux).folder == Path(written).with_name("current_stackid_computers")
    shared.tell(RIGS / AUX / "rig.yaml", shared.place(RIGS / AUX / "rig.yaml"))
    assert yaml.safe_load((far / MAIN / "setups" / f"{AUX}.yaml").read_text(encoding="utf-8"))["computer"] == socket.gethostname()


def test_the_leds_are_asked_for_through_it(two):
    """The Listener of rig 2 switches the LEDs of its Main (ledswitch.py): both have to look into the same folder."""
    _, far, written = two
    shared.enter(MAIN, str(far))
    aux = load_config(RIGS / AUX / "rig.yaml", session=False)
    aux["hardware"]["led_switch"] = "simulated"
    main = {**load_config(RIGS / MAIN / "rig.yaml", session=False), "current_stack_id_file": written}
    link, switcher = ledswitch.LedLink(main), ledswitch.Switcher(aux, lambda *a: None)
    try:
        assert ledswitch.letters(aux) == ledswitch.letters(main) == Path(written).with_name("current_stackid_leds")
        end = time.monotonic() + 20
        while (why := link.not_ready()) and time.monotonic() < end:
            switcher.step()
            time.sleep(0.02)
        assert why == ""
    finally:
        switcher.close()
        link.close()


def test_where_it_is_looked_for(two, tmp_path):
    pyris, far, _ = two
    assert [shared.look(str(f), MAIN) for f in (far, pyris, far / MAIN)] == [str(far)] * 3
    assert [m.opens for m in shared.setups_in(str(far))[MAIN].machines] == [MAIN, AUX]
    (tmp_path / "empty").mkdir()
    with pytest.raises(ValueError, match="has nothing from"):
        shared.look(str(tmp_path / "empty"), MAIN)
    with pytest.raises(ValueError, match="cannot be reached"):
        shared.look(str(tmp_path / "away"), MAIN)


def test_a_listener_never_makes_the_folder(tmp_path):
    shared.enter(MAIN, str(tmp_path / "off"))
    shared.tell(RIGS / AUX / "rig.yaml", shared.place(RIGS / AUX / "rig.yaml"))
    assert not (tmp_path / "off").exists()


def test_reading_alone_is_not_enough(two, monkeypatch):
    shared.enter(MAIN, str(two[1]))
    assert shared.state(shared.place(RIGS / AUX / "rig.yaml")) == ("ok", f"Connected to {MAIN}")

    def refuse(self, data):
        raise PermissionError
    monkeypatch.setattr(Path, "write_bytes", refuse)
    kind, words = shared.state(shared.place(RIGS / AUX / "rig.yaml"))
    assert kind == "error" and "not written to" in words


def until(app, what):
    end = time.monotonic() + 20
    while not what():
        assert time.monotonic() < end, "took too long"
        app.processEvents()
        time.sleep(0.01)


def test_it_is_entered_in_the_settings_of_a_listener(app, two):
    part = SharedPart(load_config(RIGS / AUX / "rig.yaml", session=False))
    assert part.main_field.isHidden() and part.own_field.isHidden() and not part.folder_field.isHidden() and MAIN in part.role.text()
    part.folder.setText(str(two[0]))  # the whole pyRIS folder will do
    part._entered()
    until(app, lambda: "Connected" in part.note.text())
    assert part.folder.text() == str(two[1]) == shared.place(RIGS / AUX / "rig.yaml").root
    assert (two[1] / MAIN / "setups" / f"{AUX}.yaml").is_file()
    part.deleteLater()


def test_the_main_says_what_has_to_be_shared(app, monkeypatch):
    part = SharedPart(load_config(RIGS / MAIN / "rig.yaml", session=False))
    monkeypatch.setattr(linked, "from_outside", lambda folder: "")
    part.check()
    until(app, lambda: "Not shared yet" in part.note.text())
    assert part.own.text() == str(shared.here()) and part.folder_field.isHidden()
    monkeypatch.setattr(linked, "from_outside", lambda folder: "\\\\NAS\\pyRIS")
    part.check()
    until(app, lambda: "\\\\NAS\\pyRIS" in part.note.text())
    part.deleteLater()


def test_no_page_asks_for_the_file_any_more(app):
    from pyris.gui import settings_page
    from pyris.gui.auxrec import window as auxrec
    from pyris.gui.behaviour import window as behaviour
    from pyris.gui.ephys import window as ephys
    from pyris.gui.twophoton import settings as twophoton
    for sections, setup in ((settings_page.default_sections, MAIN), (auxrec.sections, AUX), (behaviour.sections, "behaviour-camera"),
                            (ephys.sections, "rig4-ephys"), (twophoton.sections, "rig4-2p")):
        found = sections(load_config(RIGS / setup / "rig.yaml", session=False))
        assert not [s for s in found if "current_stack_id_file" in s[1]]


def join(folder, name="rig2-second", computer="NAS-AUX", number=2, modules=("training",)):
    file = folder / MAIN / "setups" / f"{name}.yaml"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(yaml.safe_dump({"setup": name, "computer": computer, "rig": {
        "title": "Second", "engine": "auxrec", "machine": {"of": MAIN, "number": number, "modules": list(modules)}}}), encoding="utf-8")


def test_the_main_knows_a_listener_that_was_made_on_its_own_computer(monkeypatch):
    listener = {m.opens: m for m in rigs.setups()[MAIN].machines}[AUX]
    monkeypatch.setattr(machines, "DEVICES", {**machines.DEVICES, "more": ("More", "More")})
    join(shared.here(), modules=["more"])
    found = rigs.setups()[MAIN]
    assert [(m.opens, m.number) for m in found.machines] == [(MAIN, 0), (AUX, 1), ("rig2-second", 2)] and listener in found.machines
    assert "Listener 2 (NAS-AUX)" in machines.lock_reasons(rigs.setups(), MAIN, rigs.computers_of)["More"]


def test_a_listener_that_does_not_fit_stops_nothing():
    before = rigs.setups()
    join(shared.here(), number=1)
    assert rigs.setups() == before
    join(shared.here(), modules=["no such module"])
    assert rigs.setups() == before


def test_the_main_lists_its_listeners_and_where_they_save(app, monkeypatch):
    folder = shared.here() / MAIN
    monkeypatch.setattr(linked, "from_outside", lambda folder: "")
    shared.tell(RIGS / MAIN / "rig.yaml", shared.place(RIGS / MAIN / "rig.yaml"))
    assert shared.listeners(MAIN) == [("idle", f"Listener 1, {AUX}: has not connected yet")]
    (folder / "setups" / f"{AUX}.yaml").write_text(yaml.safe_dump({"setup": AUX, "computer": "NAS", "rig": {}}), encoding="utf-8")
    assert "Its save folder comes once" in shared.listeners(MAIN)[0][1]
    (folder / "current_stackid_computers").mkdir()
    (folder / "current_stackid_computers" / "x.json").write_text(json.dumps({"computer": "NAS", "setup": AUX, "folders": [
        {"local": "D:\\Raw", "network": "\\\\NAS\\Raw", "records": False}, {"local": "E:\\x", "network": "", "records": False}]}), encoding="utf-8")
    [(kind, words)] = shared.listeners(MAIN)
    assert kind == "ok" and "on NAS." in words and "Auxiliary recorder" in words and "\\\\NAS\\Raw, E:\\x (not shared there)" in words
    part = SharedPart(load_config(RIGS / MAIN / "rig.yaml", session=False))
    shown = []
    part.listed.connect(shown.append)
    part.check()
    until(app, lambda: shown)
    assert shown[0][1] == (kind, words)
    part.deleteLater()
