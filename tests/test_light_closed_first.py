"""A half-wave plate that turns through full light when it connects (Elliptec): the light is closed before, or it is not connected."""

from types import SimpleNamespace

import pytest
from test_twophoton_engine import make, until

from pyris import drivers
from pyris.engine.twophoton.engine import TwoPhotonEngine


@pytest.fixture
def engine(tmp_path, monkeypatch):
    e = TwoPhotonEngine(make(tmp_path))
    e.wait_ready()
    e.set_laser_shutter(True)
    until(e, lambda: e.links["imaging_laser"].state["shutter"])
    monkeypatch.setattr(e, "READY_S", 0.3)
    yield e
    e.shutdown()


def test_the_shutter_of_the_laser_closes_before_the_plate_turns(engine, monkeypatch):
    laser, seen = engine.links["imaging_laser"], []

    def connect(cfg, kind, **links):
        seen.append(laser.driver.shutter)
        raise RuntimeError("imitated")
    monkeypatch.setattr(drivers, "is_simulated", lambda cfg, kind: False)
    monkeypatch.setattr(drivers, "named", lambda cfg, kind: drivers.load("power", "elliptec"))
    monkeypatch.setattr(drivers, "connect", connect)
    link = engine._link("power")
    until(engine, lambda: link.answered)
    link.close()
    assert seen == [False] and link.error == "imitated"
    monkeypatch.setattr(drivers, "named", lambda cfg, kind: SimpleNamespace(light_while_opening=False))
    laser.driver.shutter = True
    link = engine._link("power")
    until(engine, lambda: link.answered)
    link.close()
    assert seen == [False, True]  # others leave it alone


def test_without_a_shutter_that_is_known_to_be_closed_it_is_not_connected(engine, monkeypatch):
    laser = engine.links["imaging_laser"]
    monkeypatch.setattr(laser.driver, "set_shutter", lambda is_open: None)  # it does not do it
    engine.cfg["scanner"]["shutter_line"] = "port0/line3"  # that of the microscope is closed while nothing is scanned
    engine._close_light()
    engine.cfg["scanner"]["shutter_line"] = ""
    with pytest.raises(RuntimeError, match="does not say that its shutter is closed"):
        engine._close_light()
    laser._let_go("switched off")
    with pytest.raises(RuntimeError, match="the imaging laser is not connected, and the scanner gives no shutter line"):
        engine._close_light()
