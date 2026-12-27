"""The controller of the stage can get a new zero, change the objective or move several axes together, all at its own panel. Nothing in it tells."""

import re
import time

import pytest
from test_twophoton_engine import make, stands_at, until

from pyris.engine.twophoton.devices import NOT_TAKEN, zero_too_near
from pyris.engine.twophoton.engine import INTERRUPTED, TwoPhotonEngine
from pyris.gui.twophoton.settings import sections

FAR = {"x": -35000.0, "y": 5000.0, "z_fine": -9000.0}


@pytest.fixture
def engine(tmp_path):
    """The stage stands far from its zero, with an allowed travel around it, and pyRIS has not got it yet."""
    cfg = make(tmp_path, stage_taken=False)
    cfg["stage"]["max_goto_um"] = 5000.0  # else it refuses first
    for a, v in FAR.items():
        cfg["stage"]["axes"][a].update(min=v - 2900, max=v + 2900)
    e = TwoPhotonEngine(cfg)
    e.wait_ready()
    driver(e).at.update(FAR)
    driver(e).to.update(FAR)
    until(e, stands_at(e, **FAR))
    yield e
    e.shutdown()


def driver(e):
    return e.links["stage"].driver


def take(e):
    e.take_stage()
    until(e, lambda: not e.stage_released)


def new_zero(e, *axes):
    """At the panel: the controller counts from here, and an axis under way goes on to the same number."""
    def do(d):
        d._go_on()
        for a in axes:
            stands = d.to[a] == d.at[a]
            d.at[a] = 0.0
            if stands:
                d.to[a] = 0.0
    e.links["stage"].do(do).result(timeout=5)


def test_nothing_is_moved_before_take_control(engine):
    e = engine
    assert e.stage_released == NOT_TAKEN and not e.stage_room
    for refused in (lambda: e.go({"x": -35010.0}), lambda: e.step_stage("z_fine", 1), lambda: e.go_to({"x": -35010.0})):
        with pytest.raises(RuntimeError, match="Take control"):
            refused()
    assert not [m for m in e.log if "control" in m[-1]]  # that is no problem to tell
    take(e)
    e.step_stage("z_fine", 10)
    until(e, stands_at(e, z_fine=-8990))


def test_the_room_counts_from_where_control_was_taken(engine):
    e = engine
    take(e)
    assert e.stage_room["z_fine"] == (2000, 500) and e.stage_room["x"] == (2500, 2500) and "z_coarse" not in e.stage_room
    for target, words in (({"z_fine": -8499.0}, "501 µm deeper than where Take control was pressed, and pyRIS may go 500 µm"),
                          ({"z_fine": -11001.0}, "2,001 µm higher"), ({"y": 7501.0}, "2,501 µm away"), ({"rotation": 11.0}, "11° away")):
        with pytest.raises(ValueError, match=re.escape(words)):
            driver(e).check(target)
    with pytest.raises(ValueError, match="deeper than where Take control"):
        e.go_to({"z_fine": -8499.5})
    e.go_to({"z_fine": -8600.0})
    until(e, stands_at(e, z_fine=-8600))
    assert e.stage_room["z_fine"][1] == pytest.approx(100, abs=1)  # it does not wander on with the stage
    e.leave_stage()
    until(e, lambda: e.stage_released)
    assert not e.stage_room
    take(e)
    assert e.stage_room["z_fine"][1] == pytest.approx(500, abs=1)
    with pytest.raises(ValueError, match="allowed travel"):  # which holds as well
        driver(e).check({"z_fine": -11901.0})


def test_a_new_zero_from_before_does_not_shift_the_room(engine):
    """Set and then moved on by hand to where the old travel seems to allow it: nothing can tell, but the room is counted from the place itself."""
    e = engine
    new_zero(e, "z_fine")
    driver(e).at["z_fine"] = driver(e).to["z_fine"] = -11000.0  # truly -20 mm
    until(e, stands_at(e, z_fine=-11000))
    take(e)
    with pytest.raises(ValueError, match="deeper than where Take control"):
        e.go_to({"z_fine": -10499.0})  # the old travel would allow 4.9 mm more


def test_after_a_new_zero_control_is_refused_and_the_reason_is_told(engine):
    e = engine
    new_zero(e, "y")
    until(e, stands_at(e, y=0))
    with pytest.raises(RuntimeError, match="now says 0 for y, outside of its allowed travel 2,100 to 7,900.*has a new zero.*measure the travel again"):
        e.links["stage"].do(lambda d: d.take(), quiet=True).result(timeout=5)
    assert e.stage_released == NOT_TAKEN


def test_a_new_zero_while_the_stage_rests_is_noticed(engine):
    e = engine
    take(e)
    new_zero(e, "x")
    until(e, lambda: e.stage_released)
    assert "without an order from pyRIS (x)" in e.stage_released and "has a new zero" in e.stage_released and not e.stage_room


@pytest.mark.parametrize("start, target", [(-9000.0, -7500.0), (-7500.0, -9000.0)])  # towards the zero, and away from it
def test_a_new_zero_during_a_move_stops_the_stage(engine, start, target):
    e, d = engine, driver(engine)
    d.at["z_fine"] = d.to["z_fine"] = start
    until(e, stands_at(e, z_fine=start))
    d.d.update(room_up_um=5000.0, room_down_um=5000.0)
    take(e)
    d.speed = 2000.0
    e.go({"z_fine": target})
    until(e, lambda: abs(e.position()["z_fine"] - start) > 300)
    new_zero(e, "z_fine")  # it goes on to the same number, which is another place now
    until(e, lambda: e.stage_released)
    assert "has a new zero" in e.stage_released
    until(e, lambda: d.to == d.at)
    assert -2100 < d.at["z_fine"] <= 0  # stopped long before, and it went up


def test_on_its_way_it_does_not_go_back(engine):
    """A new zero whose first reading lies between the start of the move and its end, as with a zero that is too near."""
    e, d = engine, driver(engine)
    take(e)
    d.speed = 1000.0
    e.go({"x": -33000.0})
    until(e, lambda: e.position()["x"] > -34000)
    e.links["stage"].do(lambda d: d.at.update(x=-34600.0)).result(timeout=5)
    until(e, lambda: e.stage_released)
    assert "without an order from pyRIS (x)" in e.stage_released and d.to["x"] < -33000


def test_the_objective_or_several_axes_from_the_panel_stop_it(engine):
    e, d = engine, driver(engine)
    d.speed = 500.0
    for moved in ({"z_fine": -10000.0}, {"x": -34000.0, "y": 5500.0, "z_fine": -8700.0}):  # up with the objective; along a virtual axis
        take(e)
        e.links["stage"].do(lambda d, m=moved: d._move(m)).result(timeout=5)
        until(e, lambda: e.stage_released)
        assert "without an order" in e.stage_released and "new zero" not in e.stage_released
        until(e, lambda: d.to == d.at)
        assert all(abs(d.at[a] - v) > 100 for a, v in moved.items() if a != "y")
        time.sleep(0.3)


def test_a_new_connection_does_not_give_the_control_back(engine):
    e = engine
    take(e)
    link = e.links["stage"]
    link.do(lambda d: link._let_go("no answer")).result(timeout=5)
    link.reopen()
    until(e, lambda: e.stage_released == INTERRUPTED)


def test_the_travel_has_to_be_away_from_the_zero():
    for axis, low, high in (("x", -40000, -30000), ("y", 2000, 9000), ("rotation", -10, 10), ("z_fine", -12000, -2000)):
        assert not zero_too_near(axis, low, high)
    for axis, low, high in (("x", -1000, 1000), ("y", 1999, 9000), ("x", -9000, -1999), ("z_fine", -9000, -1999)):
        assert "2 mm" in zero_too_near(axis, low, high)
    assert "2 mm deeper" in zero_too_near("z_fine", 6000, 12000)  # after a new zero it would go down until it is stopped


def test_the_real_controller_is_not_taken_with_its_zero_in_the_travel(tmp_path):
    from pyris.drivers.stage.mcm5000 import Mcm5000
    cfg = make(tmp_path)
    cfg["stage"]["axes"] = {"x": {"motor": 1, "counts": 2.0, "steps": 25.6, "min": -500.0, "max": 500.0}}
    d = Mcm5000(cfg)
    d.position = lambda: {"x": 0.0}
    with pytest.raises(RuntimeError, match="zero of the controller lies in the allowed travel of x"):
        d.take()
    cfg["stage"]["axes"]["x"].update(min=3000.0, max=9000.0)
    d.position = lambda: {"x": 5000.0}
    d.take()
    assert d.room == {"x": (2500.0, 7500.0)} and not d.released


def test_the_panel_and_the_settings_say_how_far(engine):
    from PySide6 import QtWidgets

    from pyris.gui.twophoton.stage_panel import StagePanel
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    panel = StagePanel(engine, lambda text: pytest.fail(text))
    panel.update_state()
    assert app and panel.control.text() == "Take control" and "500 µm down" in panel.control.toolTip()
    panel.control.click()
    until(engine, lambda: not engine.stage_released)
    panel.update_state()
    assert "Fine z by -2,000 to +500 µm" in panel.control.toolTip()
    panel.deleteLater()
    labels = [f.label for s in sections(engine.cfg) for f in s[3] if f.path[:1] == ("stage",) and str(f.path[1]).startswith("room_")]
    assert len(labels) == 4
