"""The way of the piezo counts against the allowed travel of fine z (engine/twophoton/piezo.py), also for an offset that is typed."""

import pytest
from test_twophoton_engine import light, make, until

from pyris import rigs
from pyris.engine.config import load_config
from pyris.engine.twophoton import piezo
from pyris.engine.twophoton.engine import TwoPhotonEngine
from pyris.engine.twophoton.scan import make_plan


@pytest.fixture
def start(tmp_path):
    engines = []

    def begin(more_volts=piezo.DEEPER, um_per_v=10.0, room=50.0):
        """room: from the place of the stage to the end of its travel."""
        cfg = make(tmp_path)
        cfg["piezo"].update(um_per_v=um_per_v, more_volts=more_volts)
        e = TwoPhotonEngine(cfg)
        engines.append(e)
        e.wait_ready()
        until(e, lambda: e.position())
        light(e)
        e.links["stage"].driver.d["axes"]["z_fine"].update(min=-1000.0, max=e.position()["z_fine"] + room)
        return e
    yield begin
    for e in engines:
        e.shutdown()


def test_from_the_highest_place_of_the_piezo(tmp_path):
    cfg = make(tmp_path)
    cfg["piezo"].update(um_per_v=10.0, more_volts="deeper", limit_v=[1.0, 9.0])
    assert piezo.below_highest(cfg, (4.0,)) == 30
    cfg["piezo"]["more_volts"] = "higher"
    assert piezo.below_highest(cfg, (4.0,)) == 90  # 0 V, without power, is the deepest
    for unknown in ({"um_per_v": None}, {"more_volts": None}, {"um_per_v": -10.0}, {"um_per_v": float("nan")}):
        assert piezo.below_highest({**cfg, "piezo": {**cfg["piezo"], **unknown}}, (4.0,)) == 0
    cfg["acquisition"].update(roi=None, layers=3, piezo_amplitude_v=4.0, piezo_offset_v=1.0)
    for movement in ("steady", "steps"):
        cfg["acquisition"]["piezo_movement"] = movement
        assert max(piezo.volts_of(make_plan(cfg))) == max(piezo.chosen_volts(cfg)) == 5.0


def test_an_offset_or_amplitude_that_goes_too_deep_is_refused(start):
    e = start()
    a = e.cfg["acquisition"]
    a["piezo_offset_v"] = 5.0
    assert e.plan()[0] is not None
    a["piezo_offset_v"] = 5.1
    scan, plan = e.plan()
    assert scan is None and "allowed travel" in plan.errors[0]
    for begin in (e.start_live, e.start_recording):
        with pytest.raises(ValueError, match="allowed travel"):
            begin()
    assert e.state == "idle"
    a.update(roi=None, piezo_offset_v=2.0, layers=2, piezo_amplitude_v=3.1)
    assert e.plan()[0] is None
    a["piezo_amplitude_v"] = 3.0
    assert e.plan()[0] is not None


def test_the_stage_stops_earlier_also_after_the_offset_was_taken_back(start):
    e = start()
    a, driver, z = e.cfg["acquisition"], e.links["stage"].driver, e.position()["z_fine"]
    a["piezo_offset_v"] = 3.0
    until(e, lambda: driver.below_um == 30)
    driver.check({"z_fine": z + 20})
    with pytest.raises(ValueError, match="30 µm deeper"):
        e.go({"z_fine": z + 21})
    e.start_live()
    until(e, lambda: e.state == "live")
    e.stop()
    until(e, lambda: e.state == "idle")
    a["piezo_offset_v"] = 0.0  # but the piezo stands at 3 V until the next scan
    e.poll()
    assert driver.below_um == 30
    e.start_live()
    until(e, lambda: e.state == "live" and driver.below_um == 0)


def test_what_is_missing_is_said(start):
    e = start()
    assert not e.piezo_not_counted()
    e.links["stage"].driver.d["axes"]["z_fine"]["max"] = None
    e.cfg["piezo"]["more_volts"] = None
    assert "direction" in e.piezo_not_counted() and "allowed travel" in e.piezo_not_counted()
    e.cfg["scanner"]["piezo"] = ""
    assert not e.piezo_not_counted()


def test_the_test_of_the_output_too(start):
    e = start()
    e.set_pmt(0, False)
    e.set_power(0)
    with pytest.raises(ValueError, match="allowed travel"):
        e.by_hand.set("scanner.piezo", True, {"shape": "sine", "hz": 5.0, "amplitude_v": 4.0, "offset_v": 4.0}, True)


@pytest.mark.parametrize("rig", ["rig2-2p", "rig4-2p"])
def test_the_setups_of_the_lab_work_as_before(rig):
    """Nobody has entered how far their piezo moves, nor the travel of fine z: nothing is refused."""
    cfg = load_config(rigs.RIG_FOLDER / rig / "rig.yaml")
    assert piezo.um_per_v(cfg) is None and cfg["stage"]["axes"]["z_fine"]["max"] is None
    cfg["acquisition"].update(layers=4, piezo_amplitude_v=9.0)
    assert piezo.below_highest(cfg, piezo.volts_of(make_plan(cfg))) == 0
    piezo.check(cfg, {"z_fine": 1e6}, cfg["stage"]["axes"]["z_fine"], (9.0,))
