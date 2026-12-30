"""The commutator turns with the head, by whole turns too, and what it is sent is right. The drivers talk to devices that are imitated from the makers' descriptions."""

import json
import time

import numpy as np
import pytest

from pyris import drivers
from pyris.drivers.commutator.ezstepper import MIDDLE, STEPS, EzStepper
from pyris.drivers.commutator.open_ephys import OpenEphysCommutator
from pyris.engine.commutator import DEFAULTS, Commutator, Turned
from pyris.engine.miniscope.orientation import _times, from_angles


def until(done, seconds=15):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "took too long"
        time.sleep(0.005)


# ------------------------------------------------------------------ how far the head has turned
def turned(poses, held=()):
    t = Turned()
    for p in poses:
        t.add(p, held)
    return t.degrees


@pytest.mark.parametrize("to", [900, -900, 30])
def test_whole_turns_are_counted(to):
    assert turned(from_angles(h, 0, 0) for h in np.linspace(0, to, 120)) == pytest.approx(to, abs=0.1)


def test_nodding_and_shaking_do_not_add_up():
    """The small turns alone would drift away: the heading keeps them right."""
    t = np.linspace(0, 60, 3000)
    assert turned(from_angles(20 * np.sin(3 * a), 50 * np.sin(5 * a), 50 * np.cos(5 * a)) for a in t) == pytest.approx(20 * np.sin(180), abs=1)


def test_a_head_that_goes_over_the_vertical_makes_no_turn():
    up = [from_angles(40, p, 0) for p in range(0, 86, 5)]
    over = [_times(from_angles(0, 0, 0), from_angles(40, 180 - p, 0)) for p in range(95, 180, 5)]  # on its back, heading 220
    assert abs(turned([*up, *over, *over[::-1], *up[::-1]])) < 1


def test_a_sensor_that_sits_steeply_on_the_head():
    """Its own heading says nothing, but the pose that was held level does."""
    sits = from_angles(10, 85, 20)
    poses = [tuple(_times(from_angles(h, 0, 0), sits)) for h in np.linspace(0, 720, 200)]
    assert turned(poses, held=poses[0]) == pytest.approx(720, abs=0.5)
    assert turned(poses) == pytest.approx(720, abs=5)


def test_what_cannot_be_a_pose_is_left_out():
    t = Turned()
    for q in [(1, 0, 0, 0), (0, 0, 0, 0), (float("nan"),) * 4, from_angles(10, 0, 0)]:
        t.add(q)
    assert t.degrees == pytest.approx(10)


# ------------------------------------------------------------------ following
@pytest.fixture
def make():
    made = []

    def make(**settings):
        told = []
        c = Commutator({"hardware": {"commutator": "simulated"}, "commutator": {**DEFAULTS, "turns_per_s": 50.0, **settings}}, lambda text, level: told.append((level, text)))
        c.told = told
        made.append(c)
        until(lambda: c.ready)
        return c
    yield make
    for c in made:
        c.close()


def turn(c, a, b, n=60):
    c.look([from_angles(h, 0, 0) for h in np.linspace(a, b, n)])


def test_it_follows_the_head_and_the_cable_stays_free(make):
    c = make()
    c.look([from_angles(0, 0, 0)])
    c.follow(True)
    turn(c, 0, 720)  # to the left
    until(lambda: c.device.orders and c.device.orders[-1] == pytest.approx(-2, abs=0.02))  # to the right is positive
    assert abs(c.twist) < 0.02
    n = len(c.device.orders)
    turn(c, 720, 723)  # too small to follow
    time.sleep(0.3)
    assert len(c.device.orders) == n


def test_what_was_twisted_before_is_turned_back_unless_the_cable_was_freed(make):
    c = make()
    turn(c, 0, 360)
    until(lambda: c.twist == pytest.approx(-1, abs=0.01))
    assert not c.device.orders  # it does not turn unasked
    c.free()
    assert c.twist == 0
    turn(c, 360, 540)
    until(lambda: c.twist == pytest.approx(-0.5, abs=0.01))
    c.follow(True)
    until(lambda: c.device.orders)
    time.sleep(0.2)
    assert c.device.orders[-1] == pytest.approx(-0.5, abs=0.01) and abs(c.twist) < 0.01


def test_the_buttons_turn_it_and_are_not_followed_back(make):
    c = make()
    c.look([from_angles(0, 0, 0)])
    c.by_hand(0.25)
    until(lambda: c.device.orders == [0.25])
    c.follow(True)
    time.sleep(0.2)
    assert c.device.orders == [0.25] and c.twist == 0
    turn(c, 0, -90)
    until(lambda: c.device.orders[-1] == pytest.approx(0.5, abs=0.02))


def test_the_other_way_round(make):
    c = make(reversed=True)
    c.look([from_angles(0, 0, 0)])
    c.follow(True)
    turn(c, 0, 360)
    until(lambda: c.device.orders and c.device.orders[-1] == pytest.approx(1, abs=0.02))
    assert abs(c.twist) < 0.02


def test_a_device_that_fails_ends_following_and_says_so(make, monkeypatch):
    c = make()
    c.look([from_angles(0, 0, 0)])
    c.follow(True)

    def broken(turns):
        raise OSError("the port is gone")
    monkeypatch.setattr(c.device, "go", broken)
    turn(c, 0, 90)
    until(lambda: not c.following)
    assert any(level == "ERROR" and "the port is gone" in text and "recording goes on" in text for level, text in c.told)
    until(lambda: c.ready)  # opened again, and it stands still until somebody has looked at it
    assert not c.following


def test_a_missing_device_holds_nothing_up():
    told = []
    begin = time.monotonic()
    c = Commutator({"hardware": {"commutator": "ezstepper-commutator"}, "commutator": dict(DEFAULTS)}, lambda *m: told.append(m))
    assert time.monotonic() - begin < 1
    until(lambda: told)
    assert "COM port is not entered" in told[0][0] and not c.ready
    c.close()


# ------------------------------------------------------------------ the drivers
class Port:
    """A serial port with a device behind it: answer(message) gives what it says."""

    def __init__(self, answer):
        self.answer, self.sent, self._in, self.closed = answer, [], b"", False

    def __call__(self, *_, **__):
        return self

    def write(self, data):
        self.sent.append(data.decode())
        self._in += self.answer(data.decode())

    def read_until(self, end):
        at = self._in.find(end)
        got, self._in = (self._in, b"") if at < 0 else (self._in[:at + len(end)], self._in[at + len(end):])
        return got

    def reset_input_buffer(self):
        self._in = b""

    def close(self):
        self.closed = True


class Motor:
    """As in the maker's command set: a command to a motor that turns is refused with error 15."""

    def __init__(self, at=123456):
        self.at, self.busy, self.speed, self.moves, self.had_a, self.microsteps = at, 0, None, [], False, 16

    def __call__(self, message):
        assert message.startswith("/2") and message.endswith("\r")
        text, error, said = message[2:-1], 0, ""
        if text == "T":
            self.busy = 0
        elif text == "?0":
            said = str(self.at)
        elif text != "Q":
            assert text.endswith("R")
            name, value = text[0], int(text[1:-1])
            if self.busy:
                error = 15
            elif name == "A":
                self.had_a = True
                if value != self.at:
                    self.moves.append(value - self.at)
                    self.busy = 3
                self.at = value
            elif name == "z":
                assert self.had_a and value % 1024 == self.at % 1024
                self.at = value
            elif name == "V":
                self.speed = value
            elif name == "j":
                assert not self.moves
                self.microsteps = value
            else:
                error = 2
        ready = not self.busy
        self.busy = max(0, self.busy - 1)
        return b"\xff/0" + bytes([0x40 | 0x20 * ready | error]) + said.encode() + b"\x03\r\n"


def ez(monkeypatch, motor, **settings):
    import serial
    port = Port(motor)
    monkeypatch.setattr(serial, "Serial", port)
    d = EzStepper({"commutator": {"com_port": "COM3", "motor_address": 2, "gear_ratio": 2.5, **settings}})
    d.label = d.open()
    return d, port


def test_the_stepper_motor(monkeypatch):
    motor = Motor()
    d, port = ez(monkeypatch, motor)
    assert motor.moves == [] and d.zero == MIDDLE + 123456 % 1024 and motor.speed == round(0.5 * 2.5 * STEPS) and motor.microsteps == 256  # it did not turn when it was opened
    assert d.go(1.0) and motor.moves == [2.5 * STEPS]
    assert not d.go(1.5)  # it still turns: asked again later
    until(lambda: d.go(1.5))
    until(lambda: d.go(-1.0))
    assert sum(motor.moves) == -2.5 * STEPS
    d.stop()
    assert port.sent[-1] == "/2T\r"
    d.close()
    assert port.closed


def test_the_stepper_motor_says_what_is_wrong(monkeypatch):
    with pytest.raises(RuntimeError, match="did not answer"):
        ez(monkeypatch, lambda message: b"")
    with pytest.raises(RuntimeError, match="garbled"):
        ez(monkeypatch, lambda message: b"\x00\x11\x03")
    with pytest.raises(RuntimeError, match="gear ratio"):
        ez(monkeypatch, Motor(), gear_ratio=0)
    d, _ = ez(monkeypatch, Motor())
    d.port.answer = lambda message: b"\xff/0" + bytes([0x69]) + b"\x03\r\n"
    with pytest.raises(RuntimeError, match="overloaded"):
        d.go(1)


class Box:
    """The commutator of Open Ephys: {turn} adds up, and does nothing while it is switched off."""

    def __init__(self):
        self.on, self.target, self.charged = False, 0.0, True

    def __call__(self, message):
        got = json.loads(message)
        self.on = got.get("enable", self.on)
        if self.on:
            self.target += got.get("turn", 0)
        return json.dumps({"type": "Single Channel Coax Rev. A", "enable": self.on, "power_good": self.charged}).encode() + b"\n" if "print" in got else b""


def test_the_commutator_of_open_ephys(monkeypatch):
    import serial
    box = Box()
    port = Port(box)
    monkeypatch.setattr(serial, "Serial", port)
    d = OpenEphysCommutator({"commutator": {"com_port": "COM4"}})
    assert "Coax" in d.open() and box.on and box.target == 0
    assert d.go(1.25) and d.go(-0.5) and box.target == pytest.approx(-0.5)
    d.ASK_S, box.charged = -1, False  # asked each time, also if the clock of Windows has not gone on
    assert not d.go(3) and box.target == pytest.approx(-0.5)
    box.charged, box.on = True, False  # somebody has pressed Stop on the box
    with pytest.raises(RuntimeError, match="switched off at the box"):
        d.go(3)
    box.on = True
    with pytest.raises(RuntimeError, match="cannot be right"):
        d.go(500)
    d.stop()
    assert not box.on


def test_only_for_setups_with_a_miniscope():
    from pyris.engine.config import defaults
    assert "commutator" in defaults("miniscope")["hardware"] and defaults("miniscope")["hardware"]["commutator"] == "none"
    assert all("commutator" not in defaults(e)["hardware"] for e in ("widefield", "twophoton"))
    assert {d.id for d in drivers.devices("commutator").values()} == {"open-ephys-commutator", "ezstepper-commutator"}
    assert not any(d.tried for d in drivers.devices("commutator").values())
