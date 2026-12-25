"""The panel of the micromanipulator, and what the ePhys engine does with it, with the simulated one."""

import copy
import json
import threading
import time
from types import SimpleNamespace

import pytest

from pyris.drivers.manipulator.simulated import SimulatedManipulator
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
        p.update_state()
    p.until = shown

    def press(button):
        shown(button.isEnabled)  # a click on a grey button does nothing, and it can be grey for one look when a step has just ended
        button.click()
        shown(lambda: not p.waiting)
    p.press = press
    yield p
    m.close()
    p.close()
    p.deleteLater()
    app.processEvents()


def test_the_stop_is_red_also_while_nothing_moves(panel):
    p = panel
    p.press(p.control)
    p.until(lambda: not p.m.busy)
    assert p.stop.isEnabled() and p.stop.property("kind") == "danger"


def test_nothing_can_be_pressed_before_control_is_taken(panel):
    p = panel
    assert p.state.text() == "Moved by the hand control" and p.values["x"].text() == "–"
    moving = [*p.keys.values(), p.surface, p.go, p.out, p.stop]
    assert not any(b.isEnabled() for b in moving) and "Take control" in p.go.toolTip()
    p.press(p.control)
    assert p.state.text() == "Moved by pyRIS" and p.values["x"].text() == "1,240.0 µm"
    assert all(b.isEnabled() for b in moving if b is not p.out) and not p.out.isEnabled()
    p.press(p.control)
    assert not any(b.isEnabled() for b in moving)


def test_down_to_a_depth_and_out(panel):
    p = panel
    p.press(p.control)
    assert p.go.text() == "Go in"
    p.to.setValue(5)
    p.speed.setValue(50)
    p.press(p.go)
    p.until(lambda: p.values["approach"].text() == "805.0 µm" and not p.m.busy)
    p.press(p.surface)
    assert p.go.text() == "Go to depth" and p.depth.text() == "0.0 µm"
    p.to.setValue(20)
    p.press(p.go)
    assert not p.keys["x", 1].isEnabled() and p.stop.isEnabled()
    p.until(lambda: p.depth.text() == "20.0 µm" and not p.m.busy)
    assert p.keys["approach", 1].isEnabled() and not p.keys["x", 1].isEnabled() and not p.into.isEnabled()
    p.press(p.keys["approach", 1])  # deeper by the 2 µm of the settings, twice
    p.press(p.keys["approach", 1])
    p.until(lambda: p.depth.text() == "24.0 µm" and not p.m.busy)
    p.to.setValue(900)
    p.press(p.go)
    p.until(lambda: p.m.depth > 30)
    p.press(p.stop)
    assert p.state.text() == "Moved by pyRIS. Stopped" and p.m.depth < 100
    p.speed.setValue(200)
    p.press(p.go)
    assert "faster than allowed inwards" in p.said[-1]
    p.m.s["out_um"] = 20.0
    p.press(p.out)
    p.until(lambda: p.depth.text() == "–" and p.go.text() == "Go in")
    assert len(p.said) == 1


def test_the_window_does_not_wait_for_a_silent_control_box(panel, monkeypatch):
    p = panel
    p.press(p.control)
    p.press(p.surface)
    position, silent = SimulatedManipulator.position, [1]

    def answers(self, axis):
        while silent:
            time.sleep(0.01)
        return position(self, axis)
    monkeypatch.setattr(SimulatedManipulator, "position", answers)

    def quickly(button):
        start = time.monotonic()
        button.click()
        assert time.monotonic() - start < 0.9 * Manipulator.ANSWER_S  # so long it would take if it waited for the box
    quickly(p.go)
    assert not p.go.isEnabled() and not p.control.isEnabled() and p.stop.isEnabled()
    p.until(lambda: p.state.text() == "Waiting for the control box")
    quickly(p.stop)
    silent.clear()
    p.until(lambda: not p.waiting)
    assert p.said == [] and not p.m.busy and p.m.depth == 0 and p.state.text().startswith("Moved by pyRIS")
    silent.append(1)
    monkeypatch.setattr(Manipulator, "ANSWER_S", 0.3)
    quickly(p.go)
    p.until(lambda: p.said)
    assert "does not answer" in p.said[0]
    silent.clear()


def test_the_keys_stay_on_when_a_step_ends_during_a_look(panel, monkeypatch):
    """The step ends in another thread, at any moment: also between two questions of the same look."""
    p = panel
    p.press(p.control)
    a_step = SimpleNamespace(axis="x", target=0.0, speed=1000.0, words="One step", step=True)
    for before in range(12):  # so many questions of the window are answered with the step, those after them without
        left = [a_step] * before
        with monkeypatch.context() as now:
            now.setattr(Manipulator, "_way", property(lambda m: left.pop() if left and threading.current_thread() is threading.main_thread() else None),
                        raising=False)
            p.update_state()
            assert all(b.isEnabled() for b in p.keys.values()), before


def test_goes_in_with_z(panel):
    p = panel
    p.press(p.control)
    p.into.setCurrentIndex(p.into.findData("z"))
    p.into.activated.emit(p.into.currentIndex())
    p.until(lambda: not p.waiting)
    p.press(p.surface)
    p.to.setValue(3)
    p.press(p.go)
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


@pytest.mark.parametrize("defaults", [EPHYS, ELECTRODES])
def test_the_program_is_closed_while_it_moves_and_the_control_box_is_slow(tmp_path, monkeypatch, defaults):
    monkeypatch.setattr(EphysEngine, "PROCESS", False)
    cfg = copy.deepcopy(defaults)
    cfg.update(save_folder=str(tmp_path / "raw"), records_folder=str(tmp_path / "records"), test_stack_id_folder=str(tmp_path / "ids"),
               min_free_disk_gb=0, _path=str(tmp_path / "rig.yaml"), started_by="here")
    cfg["hardware"]["manipulator"] = "simulated"
    e = EphysEngine(cfg)
    e.wait_ready()
    m = e.manipulator
    m.take()
    m.set_surface()
    e.listen()
    e.record()
    until(lambda: e.state == "recording")
    m.go_to_depth(300, 50)
    until(lambda: m.depth > 5)
    stop, ask, halts, asked = SimulatedManipulator.stop, EphysEngine._ask, [], {}

    def slowly(self, axis):
        halts.append(time.monotonic())
        time.sleep(0.3)
        stop(self, axis)
    monkeypatch.setattr(SimulatedManipulator, "stop", slowly)

    def asks(self, name, *args, **kw):
        asked.setdefault(name, time.monotonic())
        return ask(self, name, *args, **kw)
    monkeypatch.setattr(EphysEngine, "_ask", asks)
    start = time.monotonic()
    done = {i.name: (i.state, i.text) for i in e.shutdown().items}
    assert asked["stop"] - start < 0.1 and halts[0] - start < 0.3  # neither waits for the other
    assert done["Micromanipulator"] == ("done", "Stands still, left to the hand control")
    about = json.loads(next((tmp_path / "records").rglob("*_ephys.json")).read_text(encoding="utf-8"))["manipulator"]
    assert about["at_end"]["read"] and 5 < about["at_end"]["depth_um"] < 100


def test_a_setup_without_one(tmp_path, monkeypatch):
    monkeypatch.setattr(EphysEngine, "PROCESS", False)
    cfg = copy.deepcopy(EPHYS)
    cfg.update(save_folder=str(tmp_path), records_folder=str(tmp_path), test_stack_id_folder=str(tmp_path / "ids"), _path=str(tmp_path / "rig.yaml"))
    e = EphysEngine(cfg)
    e.wait_ready()
    assert e.manipulator is None and "Micromanipulator" not in [i.name for i in e.shutdown().items]
