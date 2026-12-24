"""The panel of the micromanipulator, and what the ePhys engine does with it, with the simulated one."""

import copy
import json
import time

import pytest

from pyris.engine.ephys.engine import EphysEngine
from pyris.engine.ephys.settings import ELECTRODES, EPHYS
from pyris.engine.manipulator import Manipulator


def until(done, seconds=15, meanwhile=lambda: None):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "took too long"
        meanwhile()
        time.sleep(0.003)


@pytest.fixture
def panel():
    from PySide6 import QtWidgets

    from pyris.gui.manipulator_panel import ManipulatorPanel
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cfg = copy.deepcopy(ELECTRODES)
    cfg["hardware"]["manipulator"] = "simulated"
    m = Manipulator(cfg)
    m.wait_ready()
    said = []
    p = ManipulatorPanel(m, said.append)
    p.said = said
    p.show()

    def shown(done):
        until(done, meanwhile=lambda: (app.processEvents(), p.update_state()))
    p.until = shown
    yield p
    m.close()
    p.close()
    p.deleteLater()
    app.processEvents()


def test_nothing_can_be_pressed_before_control_is_taken(panel):
    p = panel
    assert p.state.text() == "Moved by the hand control" and p.values["x"].text() == "–"
    moving = [*p.keys.values(), p.surface, p.go, p.out, p.stop]
    assert not any(b.isEnabled() for b in moving) and "Take control" in p.go.toolTip()
    p.control.click()
    assert p.state.text() == "Moved by pyRIS" and p.values["x"].text() == "1,240.0 µm"
    assert all(b.isEnabled() for b in moving if b is not p.out) and not p.out.isEnabled()
    p.control.click()
    assert not any(b.isEnabled() for b in moving)


def test_down_to_a_depth_and_out(panel):
    p = panel
    p.control.click()
    assert p.go.text() == "Go in"
    p.to.setValue(5)
    p.speed.setValue(50)
    p.go.click()
    p.until(lambda: p.values["approach"].text() == "805.0 µm" and not p.m.busy)
    p.surface.click()
    assert p.go.text() == "Go to depth" and p.depth.text() == "0.0 µm"
    p.to.setValue(20)
    p.go.click()
    assert not p.keys["x", 1].isEnabled() and p.stop.isEnabled()
    p.until(lambda: p.depth.text() == "20.0 µm" and not p.m.busy)
    assert p.keys["approach", 1].isEnabled() and not p.keys["x", 1].isEnabled() and not p.into.isEnabled()
    p.keys["approach", 1].click()  # deeper by the 2 µm of the settings, twice
    p.keys["approach", 1].click()
    p.until(lambda: p.depth.text() == "24.0 µm" and not p.m.busy)
    p.to.setValue(900)
    p.go.click()
    p.until(lambda: p.m.depth > 30)
    p.stop.click()
    assert p.state.text() == "Moved by pyRIS. Stopped" and p.m.depth < 100
    p.speed.setValue(200)
    p.go.click()
    assert "faster than allowed inwards" in p.said[-1]
    p.m.s["out_um"] = 20.0
    p.out.click()
    p.until(lambda: p.depth.text() == "–" and p.go.text() == "Go in")
    assert len(p.said) == 1


def test_goes_in_with_z(panel):
    p = panel
    p.control.click()
    p.into.setCurrentIndex(p.into.findData("z"))
    p.into.activated.emit(p.into.currentIndex())
    p.surface.click()
    p.to.setValue(3)
    p.go.click()
    p.until(lambda: p.values["z"].text() == "5,023.0 µm" and not p.m.busy)
    assert p.depth.text() == "3.0 µm" and p.keys["z", 1].isEnabled() and not p.keys["approach", 1].isEnabled()


@pytest.mark.parametrize("defaults", [EPHYS, ELECTRODES])
def test_the_engine_opens_and_closes_it_and_writes_where_the_tip_was(tmp_path, monkeypatch, defaults):
    monkeypatch.setattr(EphysEngine, "PROCESS", False)
    cfg = copy.deepcopy(defaults)
    cfg.update(save_folder=str(tmp_path / "raw"), records_folder=str(tmp_path / "records"), test_stack_id_folder=str(tmp_path / "ids"),
               min_free_disk_gb=0, _path=str(tmp_path / "rig.yaml"), started_by="here")
    cfg["hardware"]["manipulator"] = "simulated"
    cfg["recorder"].update(pre_s=0.0, post_s=0.0)
    e = EphysEngine(cfg)
    try:
        e.wait_ready()
        steps = {i.name: i.text for i in e.startup().items}
        assert steps["Micromanipulator"] == "Simulated micromanipulator: connected, left to the hand control"
        m = e.manipulator
        m.take()
        m.set_surface()
        e.listen()
        e.record()
        until(lambda: e.state == "recording")
        m.step_in(5)
        until(lambda: not m.busy)
        e.end_recording()
        until(lambda: e.recordings)
        e.settle()
    finally:
        done = {i.name: (i.state, i.text) for i in e.shutdown().items}
    assert done["Micromanipulator"] == ("done", "Stands still, left to the hand control")
    about = json.loads(next((tmp_path / "records").rglob("*_ephys.json")).read_text(encoding="utf-8"))["manipulator"]
    assert (about["at_start"]["depth_um"], about["at_end"]["depth_um"]) == (0, 5) and about["at_end"]["positions_um"]["approach"] == 805


def test_a_setup_without_one(tmp_path, monkeypatch):
    monkeypatch.setattr(EphysEngine, "PROCESS", False)
    cfg = copy.deepcopy(EPHYS)
    cfg.update(save_folder=str(tmp_path), records_folder=str(tmp_path), test_stack_id_folder=str(tmp_path / "ids"), _path=str(tmp_path / "rig.yaml"))
    e = EphysEngine(cfg)
    e.wait_ready()
    assert e.manipulator is None and "Micromanipulator" not in [i.name for i in e.shutdown().items]
