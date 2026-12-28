"""Sharing setups with another laboratory, with the real windows (engine/setupzip.py has the rest)."""

import zipfile

import pytest
from PySide6 import QtCore, QtWidgets

from pyris import rigs
from pyris.engine import setupzip
from pyris.engine.config import load_config
from pyris.gui import share_dialog
from pyris.gui.lab_config_dialog import LabConfigDialog
from pyris.gui.profile_dialog import ProfileDialog
from pyris.gui.rig_dialog import RigDialog
from test_setupzip import a_setup, folder, ours  # noqa: F401 (fixtures)


@pytest.fixture(scope="module", autouse=True)
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def files(monkeypatch, tmp_path, name="shared"):
    """The windows for files answer with this one. The first is written without its ending."""
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / name), ""))
    monkeypatch.setattr(QtWidgets.QFileDialog, "getOpenFileName", lambda *a: (str(tmp_path / f"{name}.zip"), ""))
    return tmp_path / f"{name}.zip"


def start():
    return ProfileDialog(rigs.RIG_FOLDER / "rig9-wf/rig.yaml", rigs=[r for r in rigs.rigs().values() if not r.is_part])


def test_all_a_room_or_one_setup(ours, monkeypatch, tmp_path):  # noqa: F811
    d = share_dialog.Share(None, "rig2-2p-aux")
    assert [g.id for g in d.chosen()] == ["rig2-2p"] and "rig2-2p-aux/rig.yaml" in d.inside.toPlainText() and "com port" in d.stays.toPlainText()
    room = d.items["rig2-2p"].parent()
    room.setCheckState(0, QtCore.Qt.CheckState.Checked)
    assert {g.id for g in d.chosen()} == {"rig2-2p", "rig2-wf-1c"}
    d.tree.topLevelItem(0).setCheckState(0, QtCore.Qt.CheckState.Checked)
    assert len(d.chosen()) == len(setupzip.groups()) and d.ok.isEnabled()
    d.tree.topLevelItem(0).setCheckState(0, QtCore.Qt.CheckState.Unchecked)
    assert not d.chosen() and not d.ok.isEnabled() and not d.inside.toPlainText()
    d.items["surgery-iron-maiden"].setCheckState(0, QtCore.Qt.CheckState.Checked)
    d.words.setText("Iron Maiden, surgery-iron-maiden")
    file = files(monkeypatch, tmp_path)
    d.ok.click()
    assert d.saved == str(file)
    with zipfile.ZipFile(file) as z:
        text = "\n".join([*z.namelist(), *(z.read(n).decode() for n in z.namelist())])
    assert "maiden" not in text.lower() and setupzip.HIDDEN in text


def test_from_one_start_window_to_another(folder, monkeypatch, tmp_path):  # noqa: F811
    a_setup(folder)
    file, d = files(monkeypatch, tmp_path), start()
    d._go(1)
    monkeypatch.setattr(share_dialog.Share, "exec", lambda self: self.ok.click())
    d.share_btn.menu().actions()[0].trigger()
    assert file.exists() and str(file) in d.info.text()

    def bring(self):
        assert self.fields["rig9-wf"][1].text() == "rig9-wf-2" and self.ok.isEnabled()
        self.fields["rig9-wf"][1].setText("rig9-wf")
        assert not self.ok.isEnabled() and self.msg.text()
        self.fields["rig9-wf"][1].setText("their-wf")
        self.ok.click()
    monkeypatch.setattr(share_dialog.Bring, "exec", bring)
    d.share_btn.menu().actions()[1].trigger()
    assert d.rig.id == "their-wf" and d.sim_box.isChecked() and not d.sim_box.isEnabled()  # simulated until the wiring is confirmed
    assert not load_config(folder / "their-wf/rig.yaml")["rig"]["ready"]
    change = RigDialog(d, folder / "their-wf/rig.yaml")
    assert change.cfg["board"]["device"] == "Dev3"


def test_a_wrong_file_is_said(folder, monkeypatch, tmp_path):  # noqa: F811
    a_setup(folder)
    files(monkeypatch, tmp_path).write_text("no zip")
    d = start()
    d._import_setups()
    assert "Could not read it" in d.info.text() and list(rigs.rigs()) == ["rig9-wf"]


def test_nothing_is_written_without_import(ours, monkeypatch, tmp_path):  # noqa: F811
    file = tmp_path / "x.zip"
    setupzip.write_zip(setupzip.collect(setupzip.groups()), file)
    before = set(tmp_path.rglob("*"))
    d = share_dialog.Bring(None, setupzip.read(file))
    for box, *_ in d.fields.values():
        box.setChecked(False)
    assert not d.ok.isEnabled()
    d.reject()
    assert set(tmp_path.rglob("*")) == before and not d.names


def test_from_the_window_of_lab_config(folder, private_settings, monkeypatch, tmp_path):  # noqa: F811
    a_setup(folder)
    file = files(monkeypatch, tmp_path)
    monkeypatch.setattr(share_dialog.Share, "exec", lambda self: self.ok.click())
    d = LabConfigDialog()
    d.share_btn.click()
    assert file.exists() and str(private_settings) not in file.read_bytes().decode("latin-1")


def test_a_setup_that_came_with_the_program_becomes_one_of_the_lab(ours, monkeypatch):  # noqa: F811
    """Its wiring is taken over, and one list says what is still to be entered. The setup itself stays."""
    before = {f: f.read_bytes() for f in ours.parent.rglob("*") if f.is_file()}
    d = ProfileDialog(ours / "rig4-2p-aux/rig.yaml", rigs=[r for r in rigs.rigs().values() if not r.is_part])
    seen = []

    def take(self):
        seen.append(self.enter.toPlainText())
        self.fields["rig4-2p"][1].setText("lab-2p")
        self.fields["rig4-2p-aux"][1].setText("lab-2p-aux")
        self.ok.click()
    monkeypatch.setattr(share_dialog.Bring, "exec", take)
    d.share_btn.menu().actions()[2].trigger()
    assert "Windows name" in seen[0] and "COM port" in seen[0] and "piezo amplitude" in seen[0]
    known = rigs.rigs()
    assert not known["lab-2p"].ready and "lab-2p-aux" in known["lab-2p"].linked and "lab-2p/vrcontrol" not in known
    assert (ours / "lab-2p-aux/vrcontrol/rig.yaml").exists() and (ours / "lab-2p-aux/vr/rig.yaml").exists()  # with its parts
    a, b = load_config(ours / "rig4-2p/rig.yaml"), load_config(ours / "lab-2p/rig.yaml")
    assert all(a["scanner"][k] == b["scanner"][k] for k in ("device", "galvo_y", "resonant_amplitude", "piezo", "shutter_line")) and b["stage"]["com_port"] == ""
    assert "piezo amplitude" in (ours / "lab-2p/TODO.md").read_text(encoding="utf-8")
    assert all(f.read_bytes() == data for f, data in before.items())
