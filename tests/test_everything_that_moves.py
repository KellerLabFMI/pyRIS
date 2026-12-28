"""Whatever is told to move and does not: a critical warning. And pyRIS says so where it cannot notice that something is in the way."""

import time
from types import SimpleNamespace

import pytest
from test_commutator import make as commutator  # noqa: F401
from test_commutator import turn as turn_head
from test_commutator import until
from test_confocal import make as confocal  # noqa: F401
from test_confocal import poll
from test_twophoton_engine import make as settings

from pyris import drivers
from pyris.drivers.imaging_laser.simulated import SimulatedImagingLaser
from pyris.drivers.manipulator.simulated import SimulatedManipulator
from pyris.drivers.pinhole.simulated import SimulatedPinhole
from pyris.drivers.power.simulated import SimulatedPower
from pyris.engine import follows
from pyris.engine.follows import COUNTED, MEASURED, NOTHING_MOVES, ORDERED, UNKNOWN, Blocked, Watch
from pyris.engine.manipulator import Stuck
from pyris.engine.twophoton.link import Link

MOVE = ("stage", "manipulator", "power", "disk", "pinhole", "commutator")


# ------------------------------------------------------------------ what is ordered and what is there
class Clock:
    now = 0.0

    def __call__(self):
        return self.now


def test_what_is_not_there_in_time_is_said_once():
    w = Watch(clock := Clock())
    w.order("wheel", 3, 10, "wheel")
    w.order("slider", 1, 10, "slider")
    w.look("slider", 1)
    clock.now = 9
    w.look("wheel", 2)
    assert not w.late() and w.waits
    clock.now = 10
    assert w.late() == ["wheel"] and not w.late() and not w.waits


def test_what_was_there_may_be_moved_by_hand_later():
    w = Watch(clock := Clock())
    w.order("wheel", 3, 10, "wheel")
    w.look("wheel", 3)
    w.look("wheel", 5)
    clock.now = 100
    assert not w.late()


def test_a_device_that_does_not_say_where_it_is_gives_no_warning():
    w = Watch(clock := Clock())
    w.order("wheel", 3, 10, "wheel")
    w.look("wheel", None)
    clock.now = 100
    assert not w.late()


def test_orders_that_keep_coming_do_not_put_the_warning_off_for_ever():
    w, said = Watch(clock := Clock()), []
    for k in range(60):
        clock.now = float(k)
        w.order("power", True, 10, f"{k}")
        w.look("power", False)
        said += w.late()
    assert said == ["40"]


def test_what_changes_at_rest_without_an_order_is_said_once():
    w = Watch(clock := Clock())

    def look(*values):
        for v in values:
            w.look("filter", v, lambda was, now: f"{was} to {now}")
        return w.moved()
    assert not look(1, 1, None, 4, 1, 4, 1)  # one garbled answer is no movement
    said, = look(4, 4, 4, 4)
    assert said.startswith("1 to 4 without a command from pyRIS")
    w.order("filter", 6, 10, "sent")
    assert not look(4, 5, 5, 6, 6)  # on its way
    assert look(5, 5)
    w.order("filter", 3, 10, "sent")
    look(5)
    clock.now += 11
    assert w.late() and not look(5, 5, 3, 3, 3)  # it comes after all
    assert look(2, 2)
    w.look("other", 1)
    w.look("other", 2)
    w.look("other", 2)
    assert not w.moved()  # without words it is not followed at rest


# ------------------------------------------------------------------ what a position is worth
def test_every_driver_of_something_that_moves_says_what_its_position_is_worth():
    for kind in MOVE:
        for name in drivers.drivers(kind):
            cls = drivers.load(kind, name)
            assert cls.position_is in (MEASURED, COUNTED, UNKNOWN, ORDERED, NOTHING_MOVES), f"{kind} {name}"


def test_it_is_said_where_an_obstruction_cannot_be_noticed():
    assert not follows.unseen(MEASURED) and not follows.unseen(NOTHING_MOVES) and not follows.unseen(None)
    for place in (COUNTED, UNKNOWN, ORDERED):
        assert "cannot notice from the position that something is in its way" in follows.unseen(place)
    assert follows.worst(MEASURED, COUNTED) == COUNTED and follows.worst(MEASURED, MEASURED) == MEASURED


@pytest.mark.parametrize("device, said", [("mpc-200", True), ("mcm5000", False)])
def test_it_is_said_when_a_device_is_chosen(device, said):
    from pyris.drivers import details
    about = details.of(device)
    assert any("counted from the steps" in text for text in about.limits) == said


# ------------------------------------------------------------------ through the thread of a device
@pytest.fixture
def link():
    made = []

    def start(device, period=0.01):
        made.append(Link("Thing", lambda: device, lambda d: d.status(), period))
        until(lambda: made[-1].answered)
        assert made[-1].connected, made[-1].error
        return made[-1]
    yield start
    for one in made:
        if not one.lost:
            one.close()


def opened(cls, cfg):
    d = cls(cfg)
    d.open()
    return d


def with_wheel(tmp_path):
    cfg = settings(tmp_path)
    cfg["hardware"]["pinhole"] = "simulated"
    return cfg


def alarm(one):
    heard = []
    until(lambda: heard.extend(one.take_alarms()) or heard)
    return heard


def test_a_plate_that_does_not_turn(link, tmp_path, monkeypatch):
    monkeypatch.setattr(SimulatedPower, "ARRIVE_S", 0.2)
    d = opened(SimulatedPower, settings(tmp_path))
    halts = []
    d._halt = lambda: halts.append(1)
    one = link(d)
    one.do(lambda d: d.set_percent(5)).result(5)
    time.sleep(0.5)
    assert not one.take_alarms() and not halts
    d.arrived = lambda: False
    one.do(lambda d: d.set_percent(2)).result(5)
    said, = alarm(one)
    assert "set to 2 %" in said and "Close the shutter" in said and halts == [1]


def test_a_plate_that_turns_by_itself(link, tmp_path):
    d = opened(SimulatedPower, settings(tmp_path))
    halts = []
    d._halt = lambda: halts.append(1)
    one = link(d)
    one.do(lambda d: d.set_percent(5)).result(5)
    until(lambda: not d.watch.waits)
    d.turned = 0.5  # it swings a little
    time.sleep(0.3)
    assert not one.take_alarms()
    d.turned = 4.0
    said, = alarm(one)
    assert "not the 5 %" in said and "without a command from pyRIS" in said and halts == [1]
    time.sleep(0.2)
    assert not one.take_alarms()


def test_a_shutter_and_a_wheel_that_move_by_themselves(link, tmp_path):
    cfg = with_wheel(tmp_path)
    laser, wheel = link(opened(SimulatedImagingLaser, cfg)), link(opened(SimulatedPinhole, cfg))
    time.sleep(0.1)
    laser.driver.shutter = True
    assert "The shutter opened without a command from pyRIS" in alarm(laser)[0]
    wheel.do(lambda d: d.choose(100)).result(5)
    until(lambda: wheel.state["um"] == 100)
    time.sleep(0.1)
    wheel.do(lambda d: d._choose(d.sizes.index(25))).result(5)
    assert "from the pinhole of 100 µm to the pinhole of 25 µm without a command" in alarm(wheel)[0]


def test_a_laser_shutter_that_stays_open(link, tmp_path, monkeypatch):
    monkeypatch.setattr(SimulatedImagingLaser, "SHUTTER_S", 0.2)
    one = link(opened(SimulatedImagingLaser, settings(tmp_path)))
    one.do(lambda d: d.set_shutter(True)).result(5)
    until(lambda: one.state["shutter"])
    monkeypatch.setattr(SimulatedImagingLaser, "_write_shutter", lambda self, is_open: None)
    one.do(lambda d: d.set_shutter(False)).result(5)
    said, = alarm(one)
    assert "still open" in said


def test_a_pinhole_wheel_that_is_at_another_pinhole(link, tmp_path, monkeypatch):
    monkeypatch.setattr(SimulatedPinhole, "ARRIVE_S", 0.2)
    one = link(opened(SimulatedPinhole, with_wheel(tmp_path)))
    one.do(lambda d: d.choose(100)).result(5)
    until(lambda: one.state["um"] == 100)
    time.sleep(0.3)
    assert not one.take_alarms()
    monkeypatch.setattr(SimulatedPinhole, "_choose", lambda self, k: None)
    one.do(lambda d: d.choose(25)).result(5)
    assert "pinhole of 25 µm" in alarm(one)[0]


def test_a_wheel_that_reports_that_it_did_not_arrive(link, tmp_path, monkeypatch):
    def stuck(self, k):
        raise RuntimeError("the pinhole wheel did not arrive")
    one = link(opened(SimulatedPinhole, with_wheel(tmp_path)))
    monkeypatch.setattr(SimulatedPinhole, "_choose", stuck)
    with pytest.raises(Blocked):
        one.do(lambda d: d.choose(25)).result(5)
    assert "did not arrive" in alarm(one)[0] and not one.take_errors()


def test_a_motor_that_falls_silent_on_its_way(link, tmp_path, monkeypatch):
    monkeypatch.setattr(Link, "LOST_S", 0.1)
    d = opened(SimulatedPower, settings(tmp_path))
    one = link(d)

    def silent():
        raise RuntimeError("no answer")
    d.arrived = lambda: False
    one.do(lambda d: d.set_percent(5)).result(5)
    d.arrived = silent
    assert "Nobody knows where it is" in alarm(one)[0]
    assert "does not answer any more" in one.take_errors()[0]


# ------------------------------------------------------------------ a setup with cameras and a disk unit
def test_a_filter_wheel_that_does_not_turn_goes_to_the_window_and_the_recording_goes_on(confocal, monkeypatch):  # noqa: F811
    e = confocal()
    disk = e.confocal.device("disk")
    disk.PART_S = 0.2
    e.confocal.set_part("emission", 3)
    poll(e, lambda: e.confocal.state("disk")["parts"]["emission"] == 3)
    disk._part = lambda name, position: None
    e.confocal.set_part("emission", 5)
    poll(e, lambda: e.alarms)
    assert "Emission filter was sent to position 5" in e.alarms[0] and "blocked" in e.alarms[0]
    assert [t for _, level, t in e.log if level == "ERROR" and "position 5" in t]


def test_a_unit_that_changes_by_itself(confocal):  # noqa: F811
    e = confocal()
    disk = e.confocal.device("disk")
    e.confocal.set_part("emission", 3)
    e.confocal.spin(True)
    poll(e, lambda: e.confocal.state("disk")["spinning"] and not disk.watch.waits)
    time.sleep(0.5)
    e.poll()
    assert not e.alarms
    disk.at["emission"] = 5
    poll(e, lambda: e.alarms)
    assert "Emission filter went from position 3 to 5 without a command" in e.alarms[0]
    disk.turning = False
    poll(e, lambda: len(e.alarms) > 1)
    assert "The disk stopped without a command" in e.alarms[1]


def test_a_disk_that_does_not_start(confocal):  # noqa: F811
    e = confocal()
    disk = e.confocal.device("disk")
    disk.SPIN_S = 0.2
    disk._spin = lambda on: None
    e.confocal.spin(True)
    poll(e, lambda: e.alarms)
    assert "The disk was told to turn" in e.alarms[0]


# ------------------------------------------------------------------ commutator
def test_a_commutator_that_stops_while_it_follows(commutator):  # noqa: F811
    c, alarms = commutator(), []
    c._alarm = alarms.append

    def broken(turns):
        raise RuntimeError("the motor is overloaded")
    c.device.go = broken
    c.by_hand(0.5)  # nobody hangs at it: an error, not an alarm
    until(lambda: c.error)
    assert not alarms
    until(lambda: c.ready, 20)
    c.device.go = broken
    c.look([(1, 0, 0, 0)])
    c.follow(True)
    turn_head(c, 0, 360)
    until(lambda: alarms)
    assert "overloaded" in alarms[0] and "twists" in alarms[0] and not c.following


def test_a_commutator_that_takes_no_turn(commutator):  # noqa: F811
    c, alarms = commutator(), []
    c._alarm, c.BUSY_S = alarms.append, 0.2
    c.device.go = lambda turns: False
    c.look([(1, 0, 0, 0)])
    c.follow(True)
    turn_head(c, 0, 360)
    until(lambda: alarms)
    assert "has taken no turn" in alarms[0] and "does not tell its position" in c.unseen


# ------------------------------------------------------------------ micromanipulator
@pytest.fixture
def m():
    from pyris.engine.config import defaults
    from pyris.engine.manipulator import Manipulator
    cfg = {"hardware": {"manipulator": "simulated"}, "manipulator": __import__("copy").deepcopy(defaults("ephys")["manipulator"])}
    alarms = []
    one = Manipulator(cfg, alarm=alarms.append)
    one.wait_ready()
    one.take()
    one.alarms = alarms
    yield one
    one.close()


def test_a_tip_that_does_not_move_is_noticed_sooner_than_one_that_stops_short(m, monkeypatch):
    monkeypatch.setattr(SimulatedManipulator, "go", lambda self, axis, um: None)
    began = time.monotonic()
    m.step("x", 10)
    until(lambda: m.alarms)
    assert time.monotonic() - began < m.LATE_S and "its position does not change" in m.alarms[0]
    assert not m.taken


def test_a_tip_that_gives_no_position_on_its_way(m, monkeypatch):
    m.step("x", 100)

    def silent(self, axis):
        raise RuntimeError("no answer")
    monkeypatch.setattr(SimulatedManipulator, "position", silent)
    until(lambda: m.alarms)
    assert "gives no position any more" in m.alarms[0] and issubclass(Stuck, RuntimeError)


def test_a_manipulator_says_what_it_cannot_notice(m):
    assert m.unseen == ""
    m._device = SimpleNamespace(position_is=COUNTED, **{k: getattr(m._device, k) for k in ("axes", "leave", "stop", "close", "position", "second")})
    assert "counted from the steps" in m.unseen


def test_the_panel_says_it_too(m):
    from PySide6 import QtWidgets

    from pyris.gui.manipulator_panel import ManipulatorPanel
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    panel = ManipulatorPanel(m, print)
    assert panel.unseen.isHidden()
    m._device.position_is = COUNTED
    panel.update_state()
    assert not panel.unseen.isHidden() and panel.unseen.text() == follows.SHORT and "counted" in panel.unseen.toolTip()
    panel.close()
    panel.deleteLater()
