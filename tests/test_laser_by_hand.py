"""A two-photon laser that pyRIS does not talk to (drivers/imaging_laser/fixed.py): it is never said that its shutter is closed."""

import copy

import pytest
from test_twophoton_engine import make, until

from pyris import drivers
from pyris.engine.twophoton.devices import shutter_words
from pyris.engine.twophoton.engine import NAMES, TwoPhotonEngine


def by_hand(tmp_path, device="axon-920", shutter_line="port0/line3"):
    tmp_path.mkdir(exist_ok=True)
    cfg = make(tmp_path)
    drivers.apply(cfg, device)
    cfg["hardware"]["imaging_laser"] = device
    cfg["scanner"]["shutter_line"] = shutter_line
    return cfg


def test_the_driver(tmp_path):
    cfg = {**by_hand(tmp_path), "_simulate": False}
    laser, _, _ = drivers.connect(cfg, "imaging_laser")
    assert laser.driver == "fixed" and laser.connected and laser.status() == {
        "wavelength_nm": 920.0, "shutter": None, "ready": True, "output_w": None, "text": "Shutter by hand"}
    laser.set_wavelength(920)
    with pytest.raises(ValueError, match="outside 920 to 920 nm"):
        laser.set_wavelength(1040)
    with pytest.raises(RuntimeError, match="do it at the laser"):
        laser.set_shutter(True)
    laser.close()
    cfg = {**copy.deepcopy(by_hand(tmp_path / "other", "fixed-laser")), "_simulate": False}
    with pytest.raises(RuntimeError, match="imaging_laser.fixed_nm"):
        drivers.connect(cfg, "imaging_laser")


def test_words():
    assert [shutter_words(s) for s in ({}, {"shutter": False}, {"shutter": 0}, {"shutter": 1}, {"shutter": True}, {"shutter": None})] == [
        "closed", "closed", "closed", "open", "open", "by hand"]


@pytest.mark.parametrize("shutter_line", ["port0/line3", ""])
def test_the_program_never_says_that_its_shutter_is_closed(tmp_path, shutter_line):
    e = TwoPhotonEngine(by_hand(tmp_path, shutter_line=shutter_line))
    try:
        e.wait_ready()
        until(e, lambda: e.links["imaging_laser"].state)
        state = e.light_state()
        assert state["laser_shutter"] and state["laser_shutter_words"] == "by hand" and state["nm"] == 920 and e.nm_range == (920, 920)
        started = next(i.text for i in e.startup().items if i.name == NAMES["imaging_laser"])
        assert "cannot close its shutter" in started and "shutter closed" not in started
        assert any("only the laser power control" in text for _, level, text in e.log if level == "WARN") == (not shutter_line)
        assert not any("Open the shutter" in reason for reason in e.sample_power.problems())
        if shutter_line:
            e._close_light()  # a half-wave plate may connect: the shutter of the microscope keeps the light away
        else:
            e.READY_S = 0.3
            with pytest.raises(RuntimeError, match="does not say that its shutter is closed"):
                e._close_light()
        e.set_power(5)
        e.start_recording()
        e.wait_idle(30)
        assert not e.last_result["problems"]
    finally:
        done = e.shutdown()
    laser = next(item for item in done.items if "laser" in item.name.lower())
    assert "Close it by hand" in laser.text and not done.failed


def test_with_a_line_its_shutter_is_closed_and_pyris_says_so(tmp_path):
    cfg = by_hand(tmp_path)
    cfg["imaging_laser"]["shutter_line"] = "Dev1/port0/line5"
    e = TwoPhotonEngine(cfg)
    try:
        e.wait_ready()
        until(e, lambda: e.links["imaging_laser"].state)
        assert e.light_state()["laser_shutter_words"] == "closed" and e.nm_range == (920, 920)
        e._close_light()
    finally:
        done = e.shutdown()
    assert "Its shutter is closed" in next(item.text for item in done.items if item.name == NAMES["imaging_laser"])


def test_the_driver_itself_in_the_program(tmp_path, monkeypatch):
    """Not its simulated version: pyRIS said at the end that the shutter of this laser is closed."""
    cfg, simulated = by_hand(tmp_path), drivers.is_simulated
    monkeypatch.setattr(drivers, "is_simulated", lambda cfg, kind: kind != "imaging_laser" and simulated(cfg, kind))
    e = TwoPhotonEngine(cfg)
    try:
        e.wait_ready()
        until(e, lambda: e.links["imaging_laser"].state)
        assert e.links["imaging_laser"].driver.driver == "fixed" and "imaging_laser" not in e.guard.kinds
    finally:
        done = e.shutdown()
    assert "Close it by hand" in next(item.text for item in done.items if item.name == NAMES["imaging_laser"])


@pytest.mark.parametrize("device, line, watched", [("axon-920", "", False), ("axon-920", "Dev1/port0/line5", True), ("chameleon", "", True)])
def test_what_is_closed_after_a_crash(device, line, watched):
    """A wavelength that was entered for another laser before does not keep the shutter of a tuneable one open."""
    cfg = {**copy.deepcopy(drivers.DEFAULTS), "hardware": {"imaging_laser": device}}
    assert drivers.named(cfg, "imaging_laser").has_shutter({"fixed_nm": 920, "shutter_line": line}) == watched


def test_the_window(tmp_path):
    pytest.importorskip("PySide6")
    from PySide6 import QtWidgets

    from pyris.gui.twophoton.window import TwoPhotonWindow
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cfg = by_hand(tmp_path, "fixed-laser")
    cfg["imaging_laser"]["fixed_nm"] = 1040
    e = TwoPhotonEngine(cfg)
    e.wait_ready()
    w = TwoPhotonWindow(e)
    try:
        until(e, lambda: e.links["imaging_laser"].state)
        w._tick()
        panel = w.laser
        assert panel.shutter.text() == "Shutter by hand" and not panel.shutter.isEnabled()
    finally:
        assert w.close()
