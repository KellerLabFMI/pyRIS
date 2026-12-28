"""A stage that is sent somewhere and does not go there, by its readings and by the images."""

import time
from collections import deque
from types import SimpleNamespace

import numpy as np
import pytest
from test_twophoton_engine import light, make, stands_at
from test_twophoton_engine import until as until_

from pyris.engine.twophoton import imagewatch
from pyris.engine.twophoton.devices import Stage
from pyris.engine.twophoton.engine import TwoPhotonEngine
from pyris.engine.twophoton.imagewatch import CHANGED, NOTHING, STANDS, alike


def until(e, done):
    until_(e, done, 40)


# ---------------------------------------------------------------- the readings, with a clock of the test
class Clock:
    now = 100.0

    def monotonic(self):
        return self.now

    def sleep(self, s):
        self.now += s


class Bench(Stage):
    """at: where the motor truly is. blocked: the axes that do not move. frozen: what it says instead of the truth."""

    speed = 1000.0

    def __init__(self, cfg, clock):
        super().__init__(cfg)
        self.clock, self.t = clock, clock.now
        self.at = {a: 0.0 for a in self.axes}
        self.to, self.blocked, self.frozen, self.stops, self.fails, self.noise = dict(self.at), {}, {}, 0, False, 0.0
        self.connected = True

    def _go_on(self):
        step, self.t = self.speed * (self.clock.now - self.t), self.clock.now
        for a, v in self.to.items():
            d = v - self.at[a]
            new = v if abs(d) <= step else self.at[a] + np.sign(d) * step
            if a in self.blocked:
                new = min(new, max(self.at[a], self.blocked[a]))
            self.at[a] = float(new)

    def position(self):
        self._go_on()
        if self.fails:
            raise RuntimeError("no answer")
        self.noise = -self.noise
        return {a: self.frozen.get(a, v) + self.noise * (a != "rotation") for a, v in self.at.items()}

    def _move(self, target):
        self._go_on()
        self.to.update(target)

    def _stop(self):
        self.stops += 1
        self.to = dict(self.at)


@pytest.fixture
def bench(tmp_path, monkeypatch):
    clock = Clock()
    monkeypatch.setattr("pyris.engine.twophoton.devices.time", clock)
    d = Bench(make(tmp_path), clock)
    d.take()
    d.read()

    def run(seconds, every=0.1):
        for _ in range(round(seconds / every)):
            clock.now += every
            try:
                d.read()
            except RuntimeError:
                pass
            if d.released:
                return
    d.run = run
    return d


def test_an_axis_that_does_not_move_is_stopped_at_once(bench):
    bench.blocked = {"z_fine": 0.0}
    bench.move_to({"z_fine": 50.0})
    began = bench.clock.now
    bench.run(5)
    assert bench.critical and bench.stops and "z fine was sent 50 µm deeper, but its position does not change" in bench.released
    assert bench.clock.now - began <= bench.d["unmoved_s"] + 0.3 and bench.stuck_since == began and not bench.room
    with pytest.raises(RuntimeError, match="Take control"):
        bench.move_to({"z_fine": -5.0})
    bench.blocked = {}
    bench.take()
    assert not bench.critical and not bench.released
    bench.move_to({"z_fine": 50.0})
    bench.run(3)
    assert not bench.released and bench.arrived


def test_a_stage_that_moves_without_an_order(bench):
    bench.run(1)
    bench.at["x"] = bench.to["x"] = 5.0  # less than unexpected_um
    bench.run(1)
    assert not bench.released
    bench.at["x"] = bench.to["x"] = 80.0
    bench.run(1)
    assert bench.critical and bench.stops and "moved without an order from pyRIS (x)" in bench.released and "If nobody used the control box" in bench.released
    assert bench.stuck_since is None  # the images are not asked whether it stood still
    stops = bench.stops
    bench.at["x"] = bench.to["x"] = 500.0  # the control box has it now
    bench.run(1)
    assert bench.stops == stops


def test_a_stage_that_does_not_stop(bench):
    bench.move_to({"x": 400.0})
    bench.run(0.1)
    bench.stop()
    for k in range(40):
        bench.at["x"] = bench.to["x"] = 100.0 + 30 * k
        bench.run(0.1)
    assert bench.critical and "does not come to rest" in bench.released


def test_an_axis_that_is_stopped_on_its_way(bench):
    bench.blocked = {"x": 120.0}
    bench.move_to({"x": 400.0, "y": 2000.0})
    bench.run(5)
    assert bench.critical and "x stopped 280 µm before the place" in bench.released
    assert bench.at["y"] < 2000  # the other one was stopped, too


def test_a_position_that_freezes_while_the_stage_moves(bench):
    bench.speed = 50.0
    bench.move_to({"z_fine": 400.0})
    bench.run(1)
    bench.frozen = {"z_fine": bench.at["z_fine"]}
    bench.run(5)
    assert bench.critical and bench.at["z_fine"] < 150


@pytest.mark.parametrize("step, every", [(1.0, 0.2), (1.0, 2.0), (10.0, 0.2), (2.0, 0.5)])
def test_small_steps_add_up_also_while_the_button_is_held(bench, step, every):
    """1 µm counts as arrived although nothing moved. And orders that go on coming must not start the time anew."""
    bench.blocked = {"z_fine": 0.0}
    for k in range(40):
        if bench.released:
            break
        bench.move_to({"z_fine": min(499.0, step * (k + 1)) if every < 1 else step})  # soon after one another they add up, as step_stage does
        bench.run(every)
    assert bench.critical and k * step <= 25 * step and k * every <= 9


def test_what_is_no_alarm(bench):
    d = bench
    d.noise = 0.2
    d.speed = 3.0  # very slow
    d.move_to({"z_fine": 20.0})
    d.run(9)
    assert not d.released and d.arrived
    d.speed = 1000.0
    for k in range(60):  # to and fro in steps that count as arrived at once
        d.move_to({"z_fine": 20.0 + k % 2})
        d.run(0.2)
    for k in range(30):
        d.move_to({"z_fine": 20.0 + k})
        d.run(0.2)
    d.run(20)
    assert not d.released
    d.move_to({"x": 100.0})
    d.stop()
    d.run(20)
    assert not d.released
    d.clock.now += 60  # nobody asked it for a minute
    d.move_to({"x": 300.0})
    d.run(5)
    assert not d.released


def test_a_step_right_after_ones_that_were_too_small_to_see(bench):
    bench.blocked = {"x": 0.0}
    bench.move_to({"x": 1.0})
    bench.run(1.4)
    bench.blocked = {}
    bench.speed = 10.0
    bench.move_to({"x": 200.0})
    bench.run(15)
    assert not bench.released


def test_no_position_on_the_way(bench):
    bench.run(1)
    bench.fails = True
    bench.run(5)
    assert not bench.critical  # nothing moves: the link looks after it
    bench.fails = False
    bench.move_to({"x": 2000.0})
    bench.run(0.5)
    bench.fails = True
    bench.run(5)
    assert bench.critical and "gives no position any more (no answer)" in bench.released


def test_a_controller_that_says_nothing_until_it_has_arrived(bench, monkeypatch):
    moving = [True]
    monkeypatch.setattr(bench, "_unread", lambda a: moving[0])
    bench.frozen, bench.speed = {"x": 0.0}, 100.0
    bench.move_to({"x": 500.0})
    bench.run(8)
    assert not bench.released
    bench.frozen = {}
    moving[0] = False
    bench.run(3)
    assert not bench.released
    bench.blocked, moving[0] = {"x": 500.0}, True
    bench.move_to({"x": 600.0})
    bench.run(3)
    moving[0] = False
    bench.run(3)
    assert bench.critical


# ---------------------------------------------------------------- the images
def scene(rng, shape=(400, 900), n=900):
    y, x = np.mgrid[-12:13, -12:13]
    cell, out = np.exp(-(x ** 2 + y ** 2) / 40), np.zeros(shape)
    for cy, cx, b in zip(rng.integers(12, shape[0] - 13, n), rng.integers(12, shape[1] - 13, n), rng.exponential(1, n)):
        out[cy - 12:cy + 13, cx - 12:cx + 13] += b * cell
    return out


def shots(rng, tissue, at, n=6, light=2.0, shape=(300, 700)):
    """Small images, as Preview.small makes them, with photon noise, stripes and a dim edge that stay where they are."""
    h, w = shape
    fixed = 1 - 0.4 * ((np.arange(w) - w / 2) / w * 2) ** 2
    cut = light * (0.1 + tissue[at[0]:at[0] + h, at[1]:at[1] + w]) * fixed
    stripes = 0.3 * light * (np.arange(w) % 40 < 4)
    return [(rng.poisson(cut) + stripes).reshape(h // 4, 4, w // 4, 4).mean(axis=(1, 3))[None] for _ in range(n)]


@pytest.mark.parametrize("light", [0.3, 2.0, 20.0])
def test_the_images_tell_whether_the_tissue_has_moved(light):
    rng = np.random.default_rng(3)
    tissue, deeper = scene(rng), scene(rng)
    a = shots(rng, tissue, (50, 100), light=light)
    assert alike(a, shots(rng, tissue, (50, 100), light=light)) == STANDS
    assert alike(a, shots(rng, tissue, (50, 100), light=3 * light)) == STANDS
    assert alike(a, shots(rng, tissue, (50, 114), light=light)) == CHANGED
    assert alike(a, shots(rng, deeper, (50, 100), light=light)) == CHANGED


def test_too_little_to_see_says_nothing():
    rng = np.random.default_rng(4)
    nothing = np.zeros((400, 900))
    for k in range(20):  # only noise, stripes and the dim edge: these are the same everywhere
        assert alike(shots(rng, nothing, (0, 0)), shots(rng, nothing, (0, 0))) == NOTHING
    a = shots(rng, scene(rng), (0, 0))
    assert alike(a[:3], a) == NOTHING and alike([x[..., :19] for x in a], [x[..., :19] for x in a]) == NOTHING


# ---------------------------------------------------------------- all together
@pytest.fixture
def engine(tmp_path):
    cfg = make(tmp_path)
    cfg["acquisition"].update(average=2, roi=[0, 0, 750, 400])  # as the setups image: the full field
    e = TwoPhotonEngine(cfg)
    e.wait_ready()
    until(e, lambda: driver(e)._ways)
    yield e
    e.shutdown()


def driver(e):
    return e.links["stage"].driver


def live(e, average=2):
    light(e)
    e.cfg["acquisition"]["average"] = average
    e.start_live()
    until(e, lambda: e.state == "live" and e.image_watch._here is not None and len(e.image_watch._here.samples) >= 6)


def lying(e, axis, where):
    """The readings say that the axis moves, and the tissue under the objective stays the same."""
    d = driver(e)
    tell = d._tell
    d._tell = lambda **at: tell(**{**at, **({axis: where} if axis in at else {})})


def test_blocked_and_the_image_stands_still(engine):
    e, d = engine, driver(engine)
    live(e)
    d._move = lambda target: None
    e.step_stage("z_fine", 50)
    until(e, lambda: e.alarms)
    assert "z fine was sent 50 µm deeper" in e.alarms[0] and "Look at the microscope now" in e.alarms[0]
    until(e, lambda: e.stage_released)  # the stage was stopped before the warning; the engine says it a moment later
    assert e.state == "live"  # the light and the images go on: they help to see what is wrong
    until(e, lambda: len(e.alarms) > 1)
    assert "did not change either" in e.alarms[1]


def test_moved_without_an_order(engine):
    e, d = engine, driver(engine)
    live(e)
    right = d.position
    d.position = lambda: {k: v + 200 * (k == "x") for k, v in right().items()}
    until(e, lambda: e.alarms)
    until(e, lambda: e.stage_released)
    assert "moved without an order" in e.alarms[0] and e.state == "live"
    until(e, lambda: len(e.alarms) > 1)  # here only the readings moved, and the images say so
    assert "the image is still the same" in e.alarms[1]


def test_the_stage_moves_and_is_not_read(engine):
    e, d = engine, driver(engine)
    live(e)
    right, at = d.position, d.position()
    d.position = lambda: right() and dict(at)
    e.step_stage("x", 60)
    until(e, lambda: len(e.alarms) > 1)
    assert "x was sent 60 µm" in e.alarms[0] and "the image did change" in e.alarms[1] and e.position()["x"] == 0


def test_the_position_moves_and_the_image_does_not(engine):
    e = engine
    live(e)
    lying(e, "x", 0.0)
    e.step_stage("x", 60)
    until(e, lambda: e.alarms)
    assert "but the image is still the same" in e.alarms[0] and "It was stopped" in e.alarms[0]
    until(e, lambda: e.stage_released)


def test_moves_that_the_image_follows_are_no_alarm(engine):
    e = engine
    live(e)
    for axis, by in (("x", 60), ("z_fine", 30), ("y", -60)):
        e.image_watch.said = ""
        at = e.position()[axis]
        e.step_stage(axis, by)
        until(e, stands_at(e, **{axis: at + by}))
        until(e, lambda: e.image_watch.said)
        assert e.image_watch.said == CHANGED
    assert not e.alarms and not e.stage_released


def test_the_light_is_off_on_the_way(engine):
    """As between two locations: no image during the move, and none while the scan is stopped."""
    e = engine
    live(e)
    lying(e, "y", 0.0)
    until(e, lambda: e.image_watch._before is not None)
    e.stop()
    until(e, lambda: e.state == "idle")
    e.step_stage("y", 80)
    until(e, stands_at(e, y=80))
    time.sleep(0.5)
    assert not e.alarms
    e.start_live()
    until(e, lambda: e.alarms)
    assert "(y +80 µm)" in e.alarms[0]


def test_blocked_without_any_image(engine):
    e, d = engine, driver(engine)
    d._move = lambda target: None
    e.go_to({"x": 300.0})
    until(e, lambda: e.alarms)
    until(e, lambda: e.image_watch._stuck is None)
    until(e, lambda: e.stage_released)
    assert len(e.alarms) == 1 and e._way is None


def test_an_image_ends_no_recording(engine):
    e = engine
    light(e)
    e.cfg["acquisition"]["duration_s"] = 2
    e.start_recording()
    until(e, lambda: e.state == "recording")
    e.image_does_not_follow("It does not follow.")
    assert e.wait_idle(60)["problems"] == []
    assert "has not stopped anything" in e.alarms[0] and not e.stage_released


def test_a_fault_in_the_comparison_harms_nothing(engine, monkeypatch):
    e = engine

    def broken(*_):
        raise ValueError("broken")
    monkeypatch.setattr(imagewatch.ImageWatch, "_sample", broken)
    until(e, lambda: any("could not be compared" in m[-1] for m in e.log))
    time.sleep(0.3)
    assert len([m for m in e.log if "could not be compared" in m[-1]]) == 1
    e.step_stage("x", 10)
    until(e, stands_at(e, x=10))


def test_the_window_shows_it_in_front(qtbot_or_app):
    from pyris.gui.base_window import BaseWindow
    w = SimpleNamespace(engine=SimpleNamespace(alarms=deque(["Stage: x."]), log=[]), _n_msgs=0, _alarm_box=None)
    from PySide6 import QtCore, QtWidgets
    parent = QtWidgets.QWidget()

    class Window(QtWidgets.QWidget):
        _show_alarm, _new_log_entries = BaseWindow._show_alarm, BaseWindow._new_log_entries
    window = Window(parent)
    window.engine, window._n_msgs, window._alarm_box = w.engine, 0, None
    window._new_log_entries()
    box = window._alarm_box
    assert box.isVisible() and not box.isModal() and box.windowFlags() & QtCore.Qt.WindowType.WindowStaysOnTopHint
    w.engine.alarms.append("Stage: the image.")
    window._new_log_entries()
    assert box.text() == "Stage: x.\n\nStage: the image." and not w.engine.alarms
    box.close()
    parent.deleteLater()


@pytest.fixture
def qtbot_or_app():
    from PySide6 import QtWidgets
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
