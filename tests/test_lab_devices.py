"""Only hardware of this lab, in the window for a new setup: from the lab-config, never from pyRIS."""

import pytest
import yaml
from PySide6 import QtWidgets

from pyris import rigs
from pyris.drivers import devices, lab_devices
from pyris.engine import config
from pyris.gui.rig_dialog import NONE_OF_LAB, RigDialog


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def lab(tmp_path, monkeypatch, private_settings, app):
    """write(name, data): a rig file in pyRIS, or with private=True in the lab-config."""
    monkeypatch.setattr(config, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(rigs, "RIG_FOLDER", tmp_path / "rigs")
    monkeypatch.setattr(RigDialog, "_in_thread", lambda self, ask, take, name: None)

    def write(name, data, private=False):
        file = (config.private_folder() if private else tmp_path) / "rigs" / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(yaml.safe_dump(data), encoding="utf-8")
    (tmp_path / "rigs").mkdir()
    return write


def rig(**hardware):
    return {"rig": {"engine": "widefield", "title": "A"}, "hardware": hardware, "leds": [{"name": "LED 470", "center_nm": 470, "fwhm_nm": 20, "do_line": "port0/line1"}]}


def window():
    d = RigDialog()
    d.engine_box.setCurrentIndex(d.engine_box.findData("widefield"))
    d.name_edit.setText("rig9-wf")
    d.title_edit.setText("Test")
    d.next_btn.click()
    return d


def offered(d, name):
    box = d.findChildren(QtWidgets.QComboBox, name)[-1]  # panels that were taken away live until the next event
    return [box.itemData(i) for i in range(box.count()) if box.itemData(i)]


def test_nothing_known_shows_everything(lab):
    lab("rig1/rig.yaml", rig(camera="kinetix"))  # of pyRIS, but not of this lab
    assert not lab_devices.of_lab().devices
    d = window()
    assert not d.lab_box.isEnabled() and not d.lab_box.isChecked()
    assert len(offered(d, "device camera")) > 20


def test_a_template_says_nothing(lab):
    lab("rig1/rig.yaml", rig(camera="kinetix"))
    lab("rig1/rig.yaml", {"rig": {"template": True}}, private=True)
    assert not lab_devices.of_lab().devices


def test_setups_of_the_lab_and_its_list(lab):
    lab("rig1/rig.yaml", rig(camera="auto", usual_camera="pco-panda-42", board="ni-pcie-6363", laser="auto"))
    lab("rig1/rig.yaml", {"rig": {"computers": ["PC"]}}, private=True)
    lab("lab.yaml", {"devices": ["obis-473", "no-such-thing"]}, private=True)
    known = lab_devices.of_lab()
    assert known.devices == {"pco-panda-42", "ni-pcie-6363", "led-470", "obis-473"}
    assert len(known.problems) == 1 and "no-such-thing" in known.problems[0]
    assert known.has("ni-inputs") and known.has("ni-pcie-6363-leds") and known.has("ni-board")  # the same board for another task
    assert not known.has("ni-usb-6001") and not known.has("ni-pxie-6386-pmts") and not known.has("ni-galvos")
    assert known.has("recorder-start-signal") and all(known.has(i) for i in devices("signal"))


def test_the_tick_box(lab):
    lab("lab.yaml", {"devices": ["kinetix", "ni-pcie-6363"]}, private=True)
    d = window()
    assert d.lab_box.isChecked() and offered(d, "device camera") == ["kinetix"]
    assert offered(d, "device laser") == [] and any(w.text() == NONE_OF_LAB for w in d.findChildren(QtWidgets.QLabel))
    assert not d.findChildren(QtWidgets.QComboBox, "add led")
    d.lab_box.setChecked(False)
    assert "prime-95b" in offered(d, "device camera") and offered(d, "add led")
    box = d.findChildren(QtWidgets.QComboBox, "device camera")[-1]
    box.setCurrentIndex(box.findData("prime-95b"))
    d.lab_box.setChecked(True)
    assert offered(d, "device camera") == ["kinetix", "prime-95b"]  # what is chosen stays
    assert d.cfg["hardware"]["camera"] == "prime-95b"


def test_a_list_that_cannot_be_read_stops_nothing(lab):
    lab("lab.yaml", {"devices": "kinetix"}, private=True)
    d = window()
    assert not d.lab_box.isChecked() and "has to be a list" in d.lab_box.toolTip()
