"""The control box beside the microscope moves the same stage as pyRIS: movement that was not ordered, Stop, and who has the control."""

import time

import pytest
from test_twophoton_engine import make, stands_at, until

from pyris.engine.twophoton.engine import HANDED_OVER, TwoPhotonEngine


@pytest.fixture
def engine(tmp_path):
    e = TwoPhotonEngine(make(tmp_path))
    e.wait_ready()
    until(e, lambda: driver(e)._ways)  # seen to stand still
    yield e
    e.shutdown()


def driver(e):
    return e.links["stage"].driver


def by_box(e, **target):
    """As the control box does it: past pyRIS."""
    e.links["stage"].do(lambda d: d._move(target)).result(timeout=5)


def said(e, text):
    return any(text in m[-1] for m in e.log)


def slow(e, um_per_s=100.0):
    driver(e).speed = um_per_s


def test_movement_by_the_box_stops_the_stage_and_takes_the_control(engine):
    e = engine
    slow(e, 200)
    by_box(e, x=2000.0)  # as a garbled command could
    until(e, lambda: e.stage_released)
    at = e.position()["x"]
    assert 10 < at < 200 and "without an order from pyRIS (x)" in e.stage_released
    time.sleep(0.3)
    until(e, lambda: driver(e).to["x"] == driver(e).at["x"])
    assert e.position()["x"] < 250  # it was stopped
    for refused in (lambda: e.go({"x": 0.0}), lambda: e.step_stage("x", 10), lambda: e.go_to({"x": 0.0}), lambda: e.finder.calibrate()):
        with pytest.raises(RuntimeError, match="Take control|live"):
            refused()
    until(e, lambda: said(e, "Take control"))
    e.take_stage()
    until(e, lambda: not e.stage_released)
    e.step_stage("x", 10)
    target = e._target[1]
    until(e, stands_at(e, x=target))


def test_small_corrections_and_ordered_moves_are_no_alarm(engine):
    e = engine
    by_box(e, y=5.0)
    until(e, stands_at(e, y=5))
    slow(e, 1000)
    e.go({"x": 300.0})
    time.sleep(0.1)
    e.go({"x": -100.0, "z_fine": 200.0})  # turned back on the way
    until(e, stands_at(e, x=-100, z_fine=200))
    e.go({"x": 100.0})
    time.sleep(0.05)
    e.stop_stage()
    time.sleep(0.4)
    assert not e.stage_released and e.position()["x"] < 100


def test_another_axis_that_moves_during_a_go_to_stops_it(engine):
    e = engine
    slow(e, 200)
    e.go_to({"x": 400.0})
    until(e, lambda: e.position()["x"] > 20)
    by_box(e, z_coarse=1000.0)
    until(e, lambda: e.stage_released)
    assert "z coarse" in e.stage_released
    until(e, lambda: driver(e).to == driver(e).at)
    assert e.position()["x"] < 400 and e._way is None


def test_one_garbled_answer_is_no_movement(engine, monkeypatch):
    d, wrong = driver(engine), []
    right = d.position

    def position():
        at = right()
        if not wrong:
            wrong.append(1)
            return {**at, "x": 1234.0}
        return at
    monkeypatch.setattr(d, "position", position)
    until(engine, lambda: wrong)
    time.sleep(0.3)
    assert not engine.stage_released


def test_move_that_does_not_arrive_is_stopped(engine):
    e = engine
    e.cfg["stage"]["timeout_s"] = 0.5
    slow(e, 50)
    e.go_to({"x": 400.0})
    until(e, lambda: e.stage_released)
    assert "did not reach x 400" in e.stage_released
    assert driver(e).to["x"] < 100
    until(e, lambda: said(e, "did not reach"))


def test_stop_goes_first_and_drops_the_moves_that_wait(engine):
    e, order = engine, []
    link = e.links["stage"]
    link.do(lambda d: time.sleep(0.3))  # the device is busy
    e.go({"x": 500.0})
    link.do(lambda d: order.append("other"))
    e.links["stage"].do(lambda d: order.append("first"), first=True)
    e.stop_stage()
    link.do(lambda d: None).result(timeout=5)
    time.sleep(0.2)
    assert order == ["first", "other"] and e.position()["x"] == 0


def test_control_is_left_to_the_box_and_taken_back(engine):
    e = engine
    slow(e, 300)
    e.go({"x": 400.0})
    e.leave_stage()
    until(e, lambda: e.stage_released == HANDED_OVER)
    assert driver(e).to["x"] < 400
    by_box(e, z_coarse=100.0)
    time.sleep(0.05)
    with pytest.raises(RuntimeError, match="is moving"):
        e.links["stage"].do(lambda d: d.take(), quiet=True).result(timeout=5)
    until(e, stands_at(e, z_coarse=100))  # not stopped: it is the box's
    e.take_stage()
    until(e, lambda: not e.stage_released)


def test_go_to_has_a_longest_way_in_x_and_y(engine):
    engine.cfg["stage"]["max_goto_xy_um"] = 1000.0
    with pytest.raises(ValueError, match="µm away in y"):
        engine.go_to({"x": 0.0, "y": 1500.0})


def test_z_series_ends_when_the_box_moves_the_stage(engine):
    e = engine
    e.cfg["acquisition"]["type"] = "z"
    e.cfg["zseries"].update(start_um=150.0, stop_um=200.0, step_um=10.0, frames=100)
    e.start_recording()
    until(e, lambda: e.progress.get("saving"))
    by_box(e, z_coarse=500.0)
    until(e, lambda: e.state != "recording")
    assert "z coarse" in e.stage_released and any("z series was stopped" in p for p in e.last_result["problems"])


def test_the_stop_is_red_also_while_nothing_moves(engine):
    from labstyle import COLOR, apply_style
    from PySide6 import QtGui, QtWidgets

    from pyris.gui.twophoton.stage_panel import StagePanel
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    panel = StagePanel(engine, lambda text: pytest.fail(text))
    panel.show()
    panel.update_state()
    app.processEvents()
    assert panel.stop.isEnabled() and not engine.stage_released
    assert panel.stop.grab().toImage().pixelColor(6, panel.stop.height() // 2) == QtGui.QColor(COLOR["error"])
    panel.close()
    panel.deleteLater()


def test_buttons_follow_the_control(engine):
    from PySide6 import QtWidgets

    from pyris.gui import theme
    from pyris.gui.twophoton.stage_panel import StagePanel
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    assert app and theme
    panel = StagePanel(engine, lambda text: pytest.fail(text))
    panel.update_state()
    assert panel.buttons[0].isEnabled() and panel.control.text() == "Leave to box"
    panel.control.click()
    until(engine, lambda: engine.stage_released)
    panel.update_state()
    assert not panel.buttons[0].isEnabled() and panel.stop.isEnabled() and panel.control.text() == "Take control"
    panel.control.click()
    until(engine, lambda: not engine.stage_released)
    panel.deleteLater()


def test_a_typed_position_counts_from_the_origin_and_moves_that_axis_alone(engine):
    e = engine
    e.leave_stage()
    until(e, lambda: e.stage_released == HANDED_OVER)
    by_box(e, z_coarse=2000.0, x=40.0, y=7.0)
    until(e, stands_at(e, x=40, y=7, z_coarse=2000))
    e.take_stage()
    until(e, lambda: not e.stage_released)
    e.set_origin()
    z = e.position()["z_fine"]
    e.go_shown("z_fine", 120.0)
    until(e, stands_at(e, x=40, y=7, z_fine=z + 120, z_coarse=2000))
    e.go_shown("x", -30.0)
    until(e, stands_at(e, x=10, y=7, z_fine=z + 120, z_coarse=2000))
    until(e, lambda: not e.on_the_way)
    before = dict(driver(e).to)
    for axis, value, why in (("z_fine", 700.0, "at most 500"), ("x", 5100.0, "at most 5000"), ("x", 3000.0, "x"), ("z_coarse", 0.0, "not sent"), ("rotation", 1.0, "not sent")):
        with pytest.raises(ValueError, match=why):
            e.go_shown(axis, value)
    assert driver(e).to == before
    e.leave_stage()
    until(e, lambda: e.stage_released == HANDED_OVER)
    with pytest.raises(RuntimeError, match="Take control"):
        e.go_shown("x", 0.0)


def test_the_typed_position_moves_the_stage_only_with_its_button(engine):
    from PySide6 import QtCore, QtTest, QtWidgets

    from pyris.gui.twophoton.stage_panel import StagePanel
    app, e, refused = QtWidgets.QApplication.instance() or QtWidgets.QApplication([]), engine, []
    e.set_origin()  # the simulated stage starts at another z
    z = e.position()["z_fine"]
    p = StagePanel(e, refused.append)
    p.fold.caret.setChecked(True)
    p.show()
    p.update_state()
    assert p.typed.currentText() == "Fine z" and p.place.value() == 0 and p.by.text() == "Here" and not p.go.isEnabled()
    e.step_stage("z_fine", 20)
    until(e, stands_at(e, z_fine=z + 20))
    p.update_state()
    assert p.place.value() == 20 and not p.go.isEnabled()  # it follows until somebody types

    line = p.place.lineEdit()
    line.selectAll()
    QtTest.QTest.keyClicks(line, "32")
    QtTest.QTest.keyClick(line, QtCore.Qt.Key.Key_Return)
    p.update_state()
    app.processEvents()
    assert p.by.text() == "12.0 µm deeper" and p.go.isEnabled() and "12.0 µm deeper" in p.go.toolTip()
    time.sleep(0.3)
    assert e.position()["z_fine"] == z + 20 and not e.on_the_way  # Enter moved nothing
    p.go.click()
    until(e, stands_at(e, z_fine=z + 32))
    p.update_state()
    assert p.by.text() == "Here" and p.place.value() == 32

    p.typed.setCurrentIndex(p.typed.findData("x"))
    p.update_state()
    assert p.place.value() == 0 and p.by.text() == "Here"  # the number of the other axis is not kept
    p.place.setValue(9000)
    p.update_state()
    p.go.click()
    assert refused and "at most 5000" in refused[-1]
    e.lock_stage()
    p.update_state()
    from pyris.engine.twophoton.devices import LOCKED
    assert all(not w.isEnabled() and w.toolTip() == LOCKED for w in (p.typed, p.place, p.go)) and not p.by.text()
    with pytest.raises(RuntimeError, match="physical controller"):
        e.go_shown("x", 5.0)
    p.close()


def test_the_panel_says_what_is_not_known(engine, monkeypatch):
    """An axis at the end of its travel, and a coarse z that gives no number."""
    from PySide6 import QtWidgets

    from pyris.gui.twophoton.stage_panel import ONE_Z, TOGETHER, StagePanel
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    e = engine
    e.set_origin()
    p = StagePanel(e, lambda _: None)
    p.update_state()
    assert p.values["z"].text() == "0.0 µm" and p.values["z"].toolTip() == TOGETHER and p.unseen.isHidden()
    e.lock_stage()  # pyRIS moves no stage that does not give all numbers
    d = driver(e)
    right = d.position
    monkeypatch.setattr(d, "position", lambda: {a: v for a, v in right().items() if a != "z_coarse"})
    d.at_end = ("x", "z_fine")
    until(e, lambda: "z_coarse" not in e.position() and e.links["stage"].state["at_end"])
    p.update_state()
    assert p.values["z_coarse"].text() == p.values["z"].text() == "–" and p.values["z_fine"].text() == "0.0 µm"
    assert p.values["z"].toolTip() == ONE_Z and p.zero.isEnabled()
    assert not p.unseen.isHidden() and p.unseen.text() == "x, Fine z: end of travel"
