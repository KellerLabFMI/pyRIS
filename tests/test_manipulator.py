"""The micromanipulator: its protections with the simulated one, and the messages of the SM-5 with an imitated control box."""

import copy
import struct
import sys
import threading
import time
import types

import pytest

from pyris import drivers
from pyris.drivers.manipulator import sm5
from pyris.drivers.manipulator.simulated import SimulatedManipulator
from pyris.engine.ephys.settings import ELECTRODES, check
from pyris.engine.manipulator import Manipulator, NotDone


def until(done, seconds=10):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "took too long"
        time.sleep(0.005)


@pytest.fixture
def make():
    made = []

    def of(cfg=None, wait=True, quiet=lambda: False, device="mini-25-sm5", **changes):
        cfg = copy.deepcopy(cfg or ELECTRODES)
        cfg["hardware"]["manipulator"] = "simulated" if not changes.get("com_port") else device
        cfg["manipulator"].update(changes)
        told = []
        m = Manipulator(cfg, lambda text, level="INFO": told.append((level, text)), quiet)
        m.told = told
        made.append(m)
        if wait:
            m.wait_ready()
        return m
    yield of
    for m in made:
        try:
            m.close()
        except RuntimeError:
            pass


@pytest.fixture
def m(make):
    """The simulated one, with pyRIS in control and the tip at the surface of the brain."""
    m = make()
    m.take()
    m.set_surface()
    return m


def by_hand(m, axis, um):
    """Somebody turns the wheel."""
    d = m._device
    d.targets[axis] += um
    d.places[axis] += um


def arrived(m):
    until(lambda: not m.busy)
    assert not m.ended, m.ended


# ------------------------------------------------------------------ who moves it
def test_pyris_moves_nothing_until_it_is_told_to_take_control(make):
    m = make()
    assert m.connected and not m.taken and m.at == {}
    for do in (lambda: m.step("x", 1), m.set_surface, lambda: m.go_to_depth(10, 5), lambda: m.move_in(10, 5)):
        with pytest.raises(RuntimeError, match="Take control first"):
            do()
    m.take()
    assert m.at["x"] == 1240 and m.depth is None
    m.step("x", 5)
    arrived(m)
    assert m.at["x"] == 1245
    m.leave()
    assert not m.taken and m.at == {}


def test_control_is_not_taken_while_it_moves(make):
    m = make()
    d = m._device
    d.SPEED = 50.0
    d.go("y", 200.0)
    with pytest.raises(RuntimeError, match="is moving"):
        m.take()
    assert not m.taken


def test_the_hand_control_during_a_way_stops_it(m):
    m.go_to_depth(300, 30)
    until(lambda: m.depth > 3)
    by_hand(m, "x", 10)
    until(lambda: not m.taken)
    assert "x moved without an order" in m.ended and m.surface is None
    at = dict(m._device.places)
    time.sleep(0.3)
    assert m._device.places == at
    level, text = m.told[-1]
    assert level == "ERROR" and "sideways is not locked" in text


def test_the_hand_control_at_rest_is_only_shown_until_the_surface_is_set(make):
    alarms = []
    m = make()
    m._alarm = alarms.append
    m.take()
    by_hand(m, "approach", 40)  # to the brain
    until(lambda: m.at["approach"] == 840)
    time.sleep(0.5)
    assert m.taken and not m.ended and not alarms
    m.set_surface()
    until(lambda: len(m._rest) == len(m.at))
    by_hand(m, "approach", 2)  # less than unexpected_um
    time.sleep(0.5)
    assert m.taken and not alarms
    by_hand(m, "approach", 40)
    until(lambda: not m.taken)
    assert "Approach moved without an order" in m.ended and "without an order" in alarms[0] and "stopped" in alarms[0]


def test_one_garbled_position_at_rest_is_no_movement(m, monkeypatch):
    until(lambda: len(m._rest) == len(m.at))
    d, wrong = m._device, [500.0]
    right = d.position
    monkeypatch.setattr(d, "position", lambda axis: right(axis) + (wrong.pop() if wrong else 0))
    until(lambda: not wrong)
    time.sleep(0.5)
    assert m.taken and not m.ended


def test_what_goes_on_after_stop(m, monkeypatch):
    monkeypatch.setattr(Manipulator, "SETTLE_S", 0.5)
    m.go_to_depth(100, 50)
    until(lambda: m.depth > 3)
    d, start = m._device, time.monotonic()
    for counter in ("position", "second"):
        monkeypatch.setattr(d, counter, lambda axis, right=getattr(d, counter): right(axis) + (20 * (time.monotonic() - start) if axis == "approach" else 0))
    m.stop()
    until(lambda: not m.taken)
    assert "does not come to rest" in m.ended


# ------------------------------------------------------------------ ways
def test_to_a_depth_at_the_speed_and_back_out(m):
    start = time.monotonic()
    m.go_to_depth(40, 50)
    assert m.busy.startswith("To a depth of 40 µm")
    arrived(m)
    assert m.depth == pytest.approx(40, abs=0.01) and 0.6 < time.monotonic() - start < 2.5
    m.step_in(2)
    arrived(m)
    m.step_in(-4)
    arrived(m)
    assert m.depth == pytest.approx(38, abs=0.01)
    m.s["out_um"] = 60.0
    m.take_out(200)
    arrived(m)
    assert m.surface is None and m.at["approach"] == pytest.approx(740, abs=0.01)  # out by 60 µm: the surface was at 800


def test_a_way_is_gone_in_small_steps_so_it_ends_when_the_program_does(m):
    m.go_to_depth(500, 50)
    until(lambda: m.depth > 10)
    d = m._device
    assert abs(d.targets["approach"] - d.places["approach"]) <= 5.01  # never more than 0.1 s ahead


def test_the_other_direction(make):
    m = make(axes={"x": {"unit": 1}, "y": {"unit": 2}, "z": {"unit": 3, "deeper": -1}, "approach": {"unit": 4, "deeper": 1}}, goes_in_with="z")
    m.take()
    m.set_surface()
    m.go_to_depth(10, 50)
    arrived(m)
    assert m.at["z"] == 5010 and m.depth == 10


def test_steps_add_up_and_stop_ends_them(m):
    m.s["speed_um_s"] = 100.0
    m._device.SPEED = 100.0
    for _ in range(5):
        m.step_in(-20)
    until(lambda: m.at["approach"] < 795)
    m.stop()
    assert not m.busy and m.ended == "Stopped."
    at = m._device.places["approach"]
    time.sleep(0.2)
    assert m._device.places["approach"] == at > 705
    m.step("x", 1)  # and it goes on after that
    arrived(m)


# ------------------------------------------------------------------ limits: refused, not cut off
def test_limits(m):
    for do, words in ((lambda: m.go_to_depth(1001, 30), "deeper than allowed"), (lambda: m.go_to_depth(100, 51), "faster than allowed inwards"),
                      (lambda: m.go_to_depth(-1, 30), "counted from the surface"), (lambda: m.go_to_depth(float("nan"), 30), "Enter a number"),
                      (lambda: m.step("x", 101), "at most 100 µm"), (lambda: m.move_in(10, 10), "enter a depth"),
                      (lambda: m.take_out(201), "faster than allowed"), (lambda: m.step("w", 1), "not entered in the settings")):
        with pytest.raises(RuntimeError, match=words):
            do()
    assert not m.busy
    m.go_to_depth(200, 30)
    with pytest.raises(RuntimeError, match="Stop it first"):
        m.go_to_depth(10, 30)
    with pytest.raises(RuntimeError, match="Stop it first"):
        m.step("approach", 1)


def test_without_a_surface(make):
    m = make()
    m.take()
    with pytest.raises(RuntimeError, match="Set the surface"):
        m.go_to_depth(10, 30)
    with pytest.raises(RuntimeError, match="longer than allowed"):
        m.move_in(3001, 30)
    m.move_in(8, 50)
    arrived(m)
    assert m.at["approach"] == 808


def test_never_sideways_in_the_brain(m):
    m.go_to_depth(5, 50)
    arrived(m)
    for axis in ("x", "y", "z"):
        with pytest.raises(RuntimeError, match="Only the approach axis moves"):
            m.step(axis, 1)
    m.set_surface()  # it was set too early
    assert m.depth == 0
    m.go_to_depth(51, 50)
    arrived(m)
    with pytest.raises(RuntimeError, match="Take it out first"):
        m.set_surface()
    with pytest.raises(RuntimeError, match="Not while the tip is in the brain"):
        m.set_axis("z")


def test_the_direction_has_to_be_known(make):
    axes = {"x": {"unit": 1}, "approach": {"unit": 2, "deeper": None}}
    m = make(axes=axes)
    m.simulated = False
    m._device.axes = {"x": 1, "approach": 2}
    m.take()
    with pytest.raises(RuntimeError, match="in which direction the approach axis goes deeper"):
        m.set_surface()
    m.step("approach", 1)  # by hand it can still be tried out
    arrived(m)


def test_the_surface_is_forgotten_with_the_pipette_and_with_a_new_zero(m):
    m.take_out(200)
    until(lambda: m.surface is None)
    assert "the tip is out" in m.told[-1][1]
    arrived(m)
    m.set_surface()
    m._device.zero["x"] = 7.0  # the second counter was set to 0 there
    until(lambda: m.surface is None)
    assert "counts x from a new zero" in m.told[-1][1]


# ------------------------------------------------------------------ trouble
def test_an_axis_that_does_not_arrive(m, monkeypatch):
    monkeypatch.setattr(Manipulator, "UNMOVED_S", 0.3)
    monkeypatch.setattr(SimulatedManipulator, "go", lambda self, axis, um: None)
    monkeypatch.setattr(SimulatedManipulator, "hindered", lambda self, axis: "The axis has no power.")
    alarms = []
    monkeypatch.setattr(m, "_alarm", alarms.append)
    m.go_to_depth(10, 30)
    until(lambda: not m.taken)
    assert m.ended == "Approach was sent 3.0 µm, but its position does not change. The axis has no power."
    assert len(alarms) == 1 and "Look at the tip now" in alarms[0]


def test_a_stop_that_is_not_confirmed_is_an_error(m, monkeypatch):
    def broken(self, axis):
        raise RuntimeError("the control box did not answer")
    m.go_to_depth(100, 30)
    monkeypatch.setattr(SimulatedManipulator, "stop", broken)
    with pytest.raises(RuntimeError, match="stop it at the control box"):
        m.stop()
    with pytest.raises(RuntimeError, match="was not confirmed"):
        m.close()


@pytest.fixture
def slow(monkeypatch):
    """slow(seconds): the control box takes so long for its next answer."""
    position, wait = SimulatedManipulator.position, []

    def answers(self, axis):
        if wait:
            time.sleep(wait.pop())
        return position(self, axis)
    monkeypatch.setattr(SimulatedManipulator, "position", answers)

    def of(seconds):
        wait.append(seconds)
        until(lambda: not wait)
    return of


def test_what_waits_when_stop_is_pressed_is_not_done(m, slow):
    slow(0.6)
    said = []

    def go():
        try:
            m.go_to_depth(300, 30)
        except RuntimeError as error:
            said.append(error)
    thread = threading.Thread(target=go)
    thread.start()
    until(lambda: m._jobs.qsize())
    m.stop()
    thread.join()
    assert isinstance(said[0], NotDone)
    time.sleep(0.2)
    assert not m.busy and m.depth == 0 and m.taken


def test_an_order_that_nobody_waits_for_any_more_is_not_done(m, slow, monkeypatch):
    monkeypatch.setattr(Manipulator, "ANSWER_S", 0.4)
    slow(0.8)  # before the order begins
    with pytest.raises(RuntimeError, match="does not answer"):
        m.go_to_depth(300, 30)
    time.sleep(0.6)
    assert not m.busy and m.depth == 0
    monkeypatch.setattr(Manipulator, "LOOK_S", 5.0)
    time.sleep(0.3)
    read = Manipulator._read

    def slowly(self, axes):  # while it is looked at
        time.sleep(0.6)
        return read(self, axes)
    monkeypatch.setattr(Manipulator, "_read", slowly)
    with pytest.raises(RuntimeError, match="does not answer"):
        m.step("x", 5)
    time.sleep(0.5)
    assert not m.busy and m._device.targets["x"] == 1240


def test_a_wrong_reading_cannot_make_a_step_longer(m, monkeypatch):
    monkeypatch.setattr(Manipulator, "LOOK_S", 5.0)
    time.sleep(0.3)  # it does not look now
    position, wrong = SimulatedManipulator.position, ["x"]
    monkeypatch.setattr(SimulatedManipulator, "position", lambda self, axis: position(self, "y" if axis in wrong and not wrong.clear() else axis))
    try:
        m.step("x", 2)
    except RuntimeError:
        pass
    until(lambda: not m.busy)
    assert abs(m._device.targets["x"] - 1240) <= 2


def test_the_axis_that_moves_is_stopped_first_and_a_stop_can_be_tried_again(m, monkeypatch):
    stop, stopped, broken = SimulatedManipulator.stop, [], [1]

    def stops(self, axis):
        stopped.append(axis)
        if broken:
            raise RuntimeError("the control box did not answer")
        stop(self, axis)
    monkeypatch.setattr(SimulatedManipulator, "stop", stops)
    m.go_to_depth(300, 30)
    with pytest.raises(RuntimeError, match="Stop of Approach was not confirmed"):
        m.stop()
    assert stopped[0] == "approach" and sorted(stopped) == ["approach", "x", "y", "z"]
    with pytest.raises(RuntimeError, match="not confirmed"):  # the hand control gets it all the same
        m.leave()
    assert not m.taken and m.may_move
    with pytest.raises(RuntimeError, match="not confirmed"):
        m.stop()
    broken.clear()
    m.stop()
    assert not m.may_move


@pytest.mark.parametrize("off", [None, 7.0])
def test_both_counters_of_an_axis_set_to_0(m, off):
    d = m._device
    for a in d.places:
        d.zero[a] = off or 0.0  # their difference is the same as after both are at 0, or not
    m.leave()
    d.targets["approach"] = d.places["approach"] = 300.0
    m.take()
    m.set_surface()
    m.go_to_depth(200, 50)
    arrived(m)
    d.targets["approach"] = d.places["approach"] = d.zero["approach"] = 0.0
    until(lambda: m.surface is None)  # otherwise "200 µm deep" would be 400 now
    assert "counts Approach from a new zero" in m.told[-1][1] and m.taken
    m.set_surface()
    m.go_to_depth(10, 50)
    arrived(m)
    m.go_to_depth(0, 50)  # back to where both are 0: that is no new zero
    arrived(m)
    time.sleep(0.5)
    assert m.surface == 0 and m.depth == pytest.approx(0, abs=0.01)


def test_the_surface_is_not_set_while_it_moves(m):
    m._device.SPEED = 30.0
    m._device.targets["approach"] += 100
    m.LOOK_S = 5.0
    real, m._read = m._read, lambda axes: (real(axes), time.sleep(0.05))[0]
    with pytest.raises(RuntimeError, match="Wait until it stands still"):
        m.set_surface()


def test_during_a_recording_the_control_box_is_asked_rarely(make, monkeypatch):
    position, asked, runs = SimulatedManipulator.position, [], []
    monkeypatch.setattr(SimulatedManipulator, "position", lambda self, axis: (asked.append(axis), position(self, axis))[1])
    m = make(quiet=lambda: bool(runs))
    m.take()
    asked.clear()
    time.sleep(0.9)
    assert len(asked) >= 15
    runs.append(1)
    time.sleep(0.25)
    asked.clear()
    time.sleep(0.9)
    assert len(asked) <= 5
    m.move_in(8, 50)  # a way is watched as always
    arrived(m)
    until(lambda: m.at["approach"] == 808, 0.5)
    m.QUIET_S = 0.3
    by_hand(m, "x", 5)
    until(lambda: m.at["x"] == 1245, 1)


def test_settings():
    cfg = copy.deepcopy(ELECTRODES)
    check(cfg)
    for change, words in ((lambda s: s.update(goes_in_with="x"), "goes_in_with"), (lambda s: s["axes"]["x"].update(unit=0), "from 1 on"),
                          (lambda s: (s["axes"]["x"].update(unit=2), s["axes"]["y"].update(unit=2)), "twice"),
                          (lambda s: s["axes"]["z"].update(deeper=2), "deeper is 1 or -1"), (lambda s: s.update(deepest_um=0), "deepest_um")):
        bad = copy.deepcopy(cfg)
        change(bad["manipulator"])
        with pytest.raises(ValueError, match=words):
            check(bad)
    assert "manipulator" not in drivers.kinds(cfg)
    assert drivers.choices("manipulator")[:2] == [("none", "None"), ("simulated", "Simulated")]


# ------------------------------------------------------------------ SM-5
class Box:
    """An SM-5 as its description says: it answers a message only while there is a connection, which ends 3 s after the last one."""
    SPEED = 3000.0
    made = []

    def __init__(self, port, baud, timeout=0, write_timeout=0):
        assert (port, baud) == ("COM9", 38400)
        self.answer, self.seen, self.until, self.closed = b"", [], 0.0, False
        self.late, self.waits = 0, b""  # so many answers come only after the next message
        self.at, self.goal, self.zero = {u: 100.0 * u for u in range(1, 5)}, {}, dict.fromkeys(range(1, 5), 0.0)
        self.status, self.garble, self.silent, self.since = bytes([0, 1, 0, 0, 0, 0, 0]), 0, False, time.monotonic()
        Box.made.append(self)

    def reset_input_buffer(self):
        self.answer = b""

    def _run(self):
        now = time.monotonic()
        by, self.since = self.SPEED * (now - self.since), now
        for u, to in self.goal.items():
            d = to - self.at[u]
            self.at[u] = to if abs(d) <= by else self.at[u] + (by if d > 0 else -by)

    def write(self, data):
        self._run()
        number, n = int.from_bytes(data[1:3], "big"), data[3]
        body = data[4:4 + n]
        assert data[0] == 0x16 and len(data) == n + 6 and data[-2:] == sm5.crc(body)
        self.seen.append((number, body))
        if self.silent or number != sm5.CONNECT and time.monotonic() > self.until:
            return
        self.until = time.monotonic() + 3 if number != sm5.RELEASE else 0.0
        out = b""
        if number == sm5.PRESENT:
            out = bytes([body[0] in self.at])
        elif number == sm5.POSITION:
            out = struct.pack("<f", self.at[body[0]])
        elif number == sm5.SECOND:
            out = struct.pack("<f", self.at[body[0]] - self.zero[body[0]])
        elif number == sm5.GO_SLOWLY:
            self.goal[body[0]] = struct.unpack("<f", body[1:])[0]
        elif number == sm5.STOP:
            self.goal.pop(body[0], None)
        elif number == sm5.STATUS:
            out = self.status
        crc = sm5.crc(out)
        said = 0x040B if number in (sm5.CONNECT, sm5.RELEASE) else number
        if self.garble:
            self.garble -= 1
            crc = bytes([crc[0] ^ 1, crc[1]])
        answer = b"\x06" + said.to_bytes(2, "big") + bytes([len(out)]) + out + crc
        self.answer, self.waits = self.waits, b""
        if self.late:
            self.late, self.waits = self.late - 1, answer
        else:
            self.answer += answer

    def read(self, n):
        out, self.answer = self.answer[:n], self.answer[n:]
        return out

    def close(self):
        self.closed = True


AXES = {"x": {"unit": 1}, "y": {"unit": 2}, "z": {"unit": 3, "deeper": 1}, "approach": {"unit": 4, "deeper": -1}}


@pytest.fixture
def box(make, monkeypatch):
    monkeypatch.setitem(sys.modules, "serial", types.SimpleNamespace(Serial=Box))
    Box.made.clear()
    m = make(com_port="COM9", axes=copy.deepcopy(AXES))
    return m, Box.made[-1]


def test_messages_as_they_were_exchanged_with_a_real_box():
    """From the program LandNSM5 of Michael Graupner (MIT): position of unit 1, unit 1 by -15 µm. And the connection as holypipette asks for it."""
    assert sm5.message(0x0101, b"\x01").hex() == "16010101011021"
    assert sm5.message(0x004A, b"\x01" + struct.pack("<f", -15)).hex() == "16004a0501000070c16b65"
    assert sm5.message(sm5.CONNECT).hex() == "160400000000"


@pytest.mark.usefixtures("first_checks_done")
def test_sm5_goes_to_a_depth_and_is_left_to_the_hand_control(box):
    m, b = box
    assert m.label == "Luigs & Neumann SM-5 (COM9)" and b.until == 0.0  # it was looked at and released
    m.take()
    assert m.at == {"x": 100, "y": 200, "z": 300, "approach": 400}
    m.set_surface()
    m.go_to_depth(20, 50)
    arrived(m)
    assert b.at[4] == pytest.approx(380, abs=0.01)
    sent = {n for n, _ in b.seen}
    assert sent <= {sm5.CONNECT, sm5.RELEASE, sm5.GO_SLOWLY, sm5.STOP, sm5.POSITION, sm5.SECOND, sm5.STATUS, sm5.PRESENT}  # no setting is changed
    m.leave()
    n = len(b.seen)
    time.sleep(0.5)
    assert b.seen[-1][0] == sm5.RELEASE and len(b.seen) == n  # and it is not asked any more
    assert m.close() == "Stands still, left to the hand control" and b.closed


def test_sm5_a_garbled_answer_is_asked_for_again(box):
    m, b = box
    m.take()
    m.set_surface()
    b.garble = 1
    m.go_to_depth(6, 50)
    arrived(m)
    assert b.at[4] == pytest.approx(394, abs=0.01)


@pytest.mark.parametrize("late", [1, 2])
def test_sm5_late_answers_are_not_taken_for_others(box, late):
    m, b = box
    m.take()
    for _ in range(3):
        b.late = late
        until(lambda: not b.late)
        time.sleep(0.25)
        assert m.taken and m.at == {"x": 100, "y": 200, "z": 300, "approach": 400}, m.told


def test_sm5_after_the_cable_was_out_it_can_be_taken_again(box, monkeypatch):
    m, b = box
    m.take()
    out = [True]
    write = Box.write

    def writes(self, data):
        if out or self is b:  # its port does not come back with the cable
            raise OSError("The device does not recognize the command")
        write(self, data)
    monkeypatch.setattr(Box, "write", writes)
    until(lambda: not m.taken)
    assert "left to the hand control" in m.told[-1][1]
    with pytest.raises(RuntimeError, match="does not recognize"):
        m.take()
    assert not m.connected and "does not recognize" in m.error and b.closed
    out.clear()
    m.connect()
    m.take()
    assert m.connected and m.taken and len(Box.made) == 3 and m.at["x"] == 100


@pytest.mark.usefixtures("first_checks_done")
def test_sm5_silence_ends_the_way(box):
    m, b = box
    m.take()
    m.set_surface()
    m.go_to_depth(300, 50)
    until(lambda: m.depth > 5)
    b.silent = True
    until(lambda: not m.taken)
    assert "did not answer" in m.ended
    b.silent = False
    b._run()
    assert 380 < b.at[4] < 400  # it stood still after the last small step
    m.take()  # and again
    m.step("x", 1)
    arrived(m)


def test_sm5_says_why_an_axis_does_not_move(box, monkeypatch):
    m, b = box
    monkeypatch.setattr(Manipulator, "LATE_S", 0.3)
    b.SPEED = 0.0
    b.status = bytes([2, 1, 0, 0, 0, 0, 0])
    m.take()
    m.step("x", 10)
    until(lambda: not m.taken)
    assert m.ended == "x was sent 3.0 µm, but its position does not change. It is at its limit switch in positive direction."


@pytest.mark.parametrize("changes, words", [({"axes": {"x": {"unit": 7}}}, "no axis with the number 7"), ({"axes": {}}, "no axis is entered")])
def test_sm5_what_is_not_there_is_an_error(make, monkeypatch, changes, words):
    monkeypatch.setitem(sys.modules, "serial", types.SimpleNamespace(Serial=Box))
    m = make(com_port="COM9", wait=False, **changes)
    with pytest.raises(RuntimeError, match=words):
        m.wait_ready()
    assert not m.connected
    with pytest.raises(RuntimeError, match=words):
        m.take()
