"""The template for the private settings of a lab that has none."""

import threading

import pytest
import yaml
from PySide6 import QtWidgets

from pyris import rigs
from pyris.engine import config, helpers, lab_config, lab_shared, labformats, users
from pyris.engine.config import REPO_ROOT, read_rig
from pyris.gui.lab_config_dialog import LabConfigDialog
from pyris.gui.profile_dialog import ProfileDialog

RIG = "rig1-wf-2c"
PATH = REPO_ROOT / "rigs" / RIG / "rig.yaml"


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def lab(private_settings, monkeypatch):
    """Where a lab-config would be, and is not."""
    monkeypatch.setenv("LAB_CONFIG", str(private_settings / "lab-config"))
    return private_settings / "lab-config"


def test_the_template_changes_no_setting_and_allows_no_hardware(lab):
    assert lab_config.missing()
    files = sorted([*(REPO_ROOT / "rigs").glob("*/rig.yaml"), *(REPO_ROOT / "rigs").glob("*/*/rig.yaml")])
    before = {p: read_rig(p) for p in files}
    lab_config.make()
    assert not lab_config.missing() and (lab / "README.md").is_file() and (lab / "pyris/rigs/lab.yaml").is_file()
    assert config.read_yaml(lab / "pyris/rigs/lab.yaml") == {}
    for path, was in before.items():
        assert config.private_file(path).is_file() == (config.on_computer_of(path) == path)  # one file for each computer
        now = read_rig(path)
        now["rig"].pop("template", None)
        now["rig"].setdefault("computers", [])
        was["rig"].setdefault("computers", [])
        assert now == was, path
        assert "template" in config.private_missing(path)
    known = rigs.rigs()
    assert all(r.missing for r in known.values()) and not rigs.for_computer(known)


def test_every_example_can_be_used_as_it_stands(lab):
    """With the # taken away each file is YAML, and has only settings that the setup knows."""
    lab_config.make()
    for file in lab.glob("pyris/rigs/**/*.yaml"):
        lines = file.read_text(encoding="utf-8").splitlines()
        used = [line.replace("# ", "", 1) if ": " in line and line.lstrip().startswith("# ") and line.split("# ", 1)[1].split(":")[0].strip().isidentifier()
                or line.rstrip().endswith(":") and line.lstrip().startswith("# ") or line.lstrip().startswith("# - ") else line for line in lines]
        data = yaml.safe_load("\n".join(used)) or {}
        if file.name == "rig.yaml":
            path = REPO_ROOT / file.relative_to(lab / "pyris")
            assert set(data) - {"parts"} <= set(read_rig(path)), file
            for name, section in data.get("parts", {}).items():
                part = next(f / name / "rig.yaml" for f in (path.parent, path.parent.parent) if (f / name / "rig.yaml").exists())
                assert section and set(section) <= set(read_rig(part)) and config.on_computer_of(part) == path, (file, name)
        else:
            assert set(data["formats"]) == {*labformats.SOURCES, *labformats.EXTRAS} and labformats.settings(data, "behaviour") and not labformats.unknown(data)
            assert {"file_prefix", "user_folder", "quest_folder", "backup_folders", "notes_folder"} <= set(data) and not config.prefix_problem(data["file_prefix"])
    assert "serial" in (lab / "pyris/rigs" / RIG / "rig.yaml").read_text(encoding="utf-8")
    assert "bitfile" in (lab / "pyris/rigs/rig4-2p/rig.yaml").read_text(encoding="utf-8")


def test_a_file_that_is_there_is_never_changed(lab):
    own = lab / "pyris" / "rigs" / RIG / "rig.yaml"
    own.parent.mkdir(parents=True)
    own.write_text("rig: {computers: [PC-1]}\n", encoding="utf-8")
    (lab / "README.md").write_text("ours", encoding="utf-8")
    written = lab_config.make()
    assert own not in written and own.read_text(encoding="utf-8") == "rig: {computers: [PC-1]}\n"
    assert (lab / "README.md").read_text(encoding="utf-8") == "ours" and (lab / "pyris/rigs/lab.yaml") in written
    assert lab_config.make() == []


def test_a_filled_in_file_counts_also_for_the_parts_of_the_setup(lab):
    lab_config.make()
    setup = REPO_ROOT / "rigs" / "rig1-wf-2c-aux" / "rig.yaml"
    part = setup.parent / "vrcontrol" / "rig.yaml"
    assert config.private_missing(setup) and config.private_missing(part)
    file = config.private_file(setup)
    file.write_text("".join(line for line in file.read_text(encoding="utf-8").splitlines(True) if "template: true" not in line), encoding="utf-8")
    assert not config.private_missing(setup) and not config.private_missing(part)


def press(d, button):
    getattr(d, button).click()
    return d.result() == QtWidgets.QDialog.DialogCode.Accepted


def filled_in(folder, name="PC-1", setup=RIG):
    file = folder / "pyris" / "rigs" / setup / "rig.yaml"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(yaml.safe_dump({"rig": {"computers": [name]}}), encoding="utf-8")
    return file


@pytest.fixture
def server(tmp_path, monkeypatch):
    """A folder on a file server, for a computer that has no lab-config yet."""
    monkeypatch.delenv("LAB_CONFIG")
    monkeypatch.setattr(config, "LAB_COPY", tmp_path / "copy")
    monkeypatch.setattr(config, "LAB_REPO", "none-beside-pyris")
    monkeypatch.setattr(config, "_shared", None)
    monkeypatch.setattr(lab_shared, "_state", ("", ""))
    monkeypatch.setattr(lab_shared, "_asked", None)
    monkeypatch.setattr(helpers, "recording", lambda: False)
    monkeypatch.setattr(users, "again", lambda say: None)
    return tmp_path / "server"


def computers():
    return rigs.rigs()[RIG].computers


def test_the_copy_follows_the_common_folder_at_each_start(server):
    file, other = filled_in(server), filled_in(server, setup="rig4-2p")
    lab_shared.choose(str(server))
    assert computers() == ("pc-1",) and config.private_folder() == config.LAB_COPY / "pyris"
    file.write_text(yaml.safe_dump({"rig": {"computers": ["PC-22"]}}), encoding="utf-8")
    other.unlink()
    assert computers() == ("pc-1",)  # not while the program runs
    config._shared = None  # another start
    lab_shared.start()
    assert computers() == ("pc-22",) and lab_shared.state()[0] == "ok"
    assert not (config.LAB_COPY / "pyris/rigs/rig4-2p/rig.yaml").exists()


def test_the_copy_is_used_when_the_server_is_gone_or_empty(server, tmp_path):
    filled_in(server)
    lab_shared.choose(str(server))
    server.rename(tmp_path / "gone")
    lab_shared.start()
    assert computers() == ("pc-1",) and lab_shared.state()[0] == "warning" and "not reached" in lab_shared.state()[1]
    server.mkdir()
    lab_shared.start()
    assert computers() == ("pc-1",) and lab_shared.state()[0] == "warning"


def test_the_start_does_not_wait_for_a_slow_server(server, monkeypatch):
    file = filled_in(server)
    lab_shared.choose(str(server))
    file.write_text(yaml.safe_dump({"rig": {"computers": ["PC-22"]}}), encoding="utf-8")
    go, read = threading.Event(), lab_shared._read
    monkeypatch.setattr(lab_shared, "_read", lambda *a: go.wait(30) and read(*a))
    lab_shared.start(0.05)
    assert computers() == ("pc-1",) and lab_shared.state()[0] == "warning"
    go.set()
    assert lab_shared._asked.done.wait(30)
    monkeypatch.setattr(helpers, "recording", lambda: True)
    assert not lab_shared.look() and computers() == ("pc-1",)  # nothing changes while something is recorded
    monkeypatch.setattr(helpers, "recording", lambda: False)
    assert lab_shared.look() and computers() == ("pc-22",)  # the start window looks again


def test_a_spoiled_file_does_not_replace_the_last_good_one(server):
    file = filled_in(server)
    lab_shared.choose(str(server))
    file.write_text("rig: {computers: [", encoding="utf-8")
    lab_shared.start()
    assert computers() == ("pc-1",) and lab_shared.state()[0] == "warning" and "cannot be read" in lab_shared.state()[1]


def test_a_wrong_folder_changes_nothing(server, tmp_path):
    filled_in(server)
    lab_shared.choose(str(server))
    for wrong in (str(tmp_path / "nothing"), str(tmp_path), "only/a/part"):
        with pytest.raises((OSError, ValueError)):
            lab_shared.choose(wrong)
    assert config.shared_lab() == str(server) and computers() == ("pc-1",)
    lab_shared.choose("")
    assert config.shared_lab() == "" and computers() == ()


def test_what_is_entered_goes_to_the_common_folder_and_not_over_that_of_others(server):
    file = filled_in(server)
    lab_shared.choose(str(server))
    copy = config.private_file(PATH)
    before = file.read_bytes()
    lab_shared.write(copy, "rig: {computers: [PC-3]}\n", before)
    assert "PC-3" in file.read_text(encoding="utf-8") and computers() == ("pc-3",)
    with pytest.raises(ValueError, match="changed by somebody else"):
        lab_shared.write(copy, "rig: {}\n", before)
    assert "PC-3" in file.read_text(encoding="utf-8")


def test_the_start_window_makes_one_in_a_common_folder(app, server):
    d = ProfileDialog(PATH, rigs=rigs.rigs().values(), simulate=False)
    assert "No lab-config yet" in d.lab.text() and "Choose the lab-config" in d.private.text()
    c = LabConfigDialog(d)
    c.edit.setText(str(server))
    assert c.make_btn.isHidden() and not press(c, "use_btn")
    assert "no lab-config" in c.msg.text() and not c.make_btn.isHidden()
    assert press(c, "make_btn") and (server / "README.md").is_file() and config.shared_lab() == str(server)
    d._lab_is_new()
    assert "still a template" in d.private.text() and str(server) in d.private.text()
    filled_in(server)
    c = LabConfigDialog(d)
    assert c.edit.text() == str(server) and press(c, "use_btn")
    d._lab_is_new()
    assert d.private.isHidden() and "the same" in d.lab.text()
    d.deleteLater()


def test_a_named_folder_comes_first(app, lab, monkeypatch):
    """LAB_CONFIG, as until now."""
    c = LabConfigDialog()
    assert not c.use_btn.isEnabled() and "LAB_CONFIG" in c.msg.text()
    assert press(c, "make_btn") and (lab / "README.md").is_file() and config.shared_lab() == ""
