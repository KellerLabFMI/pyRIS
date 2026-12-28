"""Luigs & Neumann SM-10: the driver with an imitated control box. Its answers have the form that Lnscope-GUI has read from a real one."""

import copy
import struct
import sys
import time
import types

import pytest

from pyris.drivers.manipulator import sm5, sm10
from pyris.engine.manipulator import Manipulator
from test_manipulator import arrived, make, until  # noqa: F401

pytestmark = pytest.mark.usefixtures("first_checks_done")

AXES = {"x": {"unit": 7}, "y": {"unit": 8}, "z": {"unit": None}, "approach": {"unit": 9, "deeper": -1}}


class Box:
    SPEED = 3000.0
    made = []

    def __init__(self, port, baud, timeout=0, write_timeout=0):
        assert (port, baud) == ("COM9", 115200)
        self.answer, self.seen, self.waits, self.late, self.closed = b"", [], [], 0, False
        self.at, self.goal, self.since = {7: 100.0, 8: 200.0, 9: 400.0}, {}, time.monotonic()
        self.state, self.end, self.garble, self.silent = bytes([0, 1, 0, 1, 0, 1, 0, 0]), None, 0, False
        Box.made.append(self)

    def reset_input_buffer(self):
        self.answer = b""

    def run(self):
        now = time.monotonic()
        by, self.since = self.SPEED * (now - self.since), now
        for u, to in self.goal.items():
            d = to - self.at[u]
            self.at[u] = to if abs(d) <= by else self.at[u] + (by if d > 0 else -by)

    def write(self, data):
        self.run()
        number, body = int.from_bytes(data[1:3], "big"), data[4:-2]
        assert data[0] == 0x16 and data[3] == len(body) and data[-2:] == sm5.crc(body)
        self.seen.append((number, body))
        if self.silent:
            return
        unit = body[0]
        said = {0x0101: lambda: struct.pack("<f", self.at[unit]), 0x0131: lambda: struct.pack("<f", self.at[unit] - 5), 0x0120: lambda: self.state,
                0x011F: lambda: bytes([unit in self.at]), 0x011E: lambda: b"\x01"}.get(number, lambda: b"")()
        if number == 0x0049:
            self.goal[unit] = struct.unpack("<f", body[1:])[0]
        if number == 0x00FF:
            self.goal.pop(unit, None)
        end = self.end or sm5.crc(said)
        if self.garble:
            self.garble -= 1
            end = bytes([end[0] ^ 1, end[1]])
        self.waits.append(b"\x06" + data[1:3] + bytes([len(said)]) + said + end)
        if self.late:  # the box is busy: this answer comes with that to the next message
            self.late -= 1
        else:
            self.answer, self.waits = self.answer + b"".join(self.waits), []

    def read(self, n):
        out, self.answer = self.answer[:n], self.answer[n:]
        return out

    def close(self):
        self.closed = True


@pytest.fixture
def box(make, monkeypatch):  # noqa: F811
    monkeypatch.setitem(sys.modules, "serial", types.SimpleNamespace(Serial=Box))
    Box.made.clear()

    def box(**changes):
        m = make(com_port="COM9", device="luigs-neumann-sm10", **{"axes": copy.deepcopy(AXES), **changes})
        return m, Box.made[-1]
    return box


@pytest.mark.parametrize("end", [None, b"\xbb\xbb"], ids=["crc", "no crc"])
def test_goes_to_a_depth_and_out(box, end):
    m, b = box()
    b.end = end
    assert m.label == "Luigs & Neumann SM-10 (COM9)"
    m.take()
    assert m.at == {"x": 100, "y": 200, "approach": 400}
    m.set_surface()
    m.go_to_depth(20, 50)
    arrived(m)
    assert b.at[9] == pytest.approx(380, abs=0.01) and b.at[7] == 100
    assert {n for n, _ in b.seen} <= {0x0049, 0x00FF, 0x0101, 0x0131, 0x0120, 0x011F, sm10.POWER}  # no setting is changed, and no relative move
    assert m.close() == "Stands still, left to the hand control" and b.closed


def test_an_answer_as_a_real_box_gave_it():
    dev = object.__new__(sm10.Sm10)
    answers = [bytes.fromhex("06010104265F87C6BBBB")]
    dev.port = types.SimpleNamespace(read=lambda n: (out := answers[0][:n], answers.__setitem__(0, answers[0][n:]))[0])
    number, said = dev._answer()
    assert number == sm5.POSITION and struct.unpack("<f", said)[0] == pytest.approx(-17327.574, abs=0.01)


@pytest.mark.parametrize("late", [1, 2])
def test_a_late_position_is_not_taken_for_that_of_another_axis(box, late):
    m, b = box()
    m.take()
    for _ in range(3):
        b.late = late
        until(lambda: not b.late)
        time.sleep(0.25)
        assert m.taken and m.at == {"x": 100, "y": 200, "approach": 400}, m.told


def test_a_garbled_answer_is_asked_for_again(box):
    m, b = box()
    m.take()
    m.set_surface()
    b.garble = 1
    m.go_to_depth(6, 50)
    arrived(m)
    assert b.at[9] == pytest.approx(394, abs=0.01)


def test_silence_ends_the_way_and_stop_is_sent_all_the_same(box):
    m, b = box()
    m.take()
    m.set_surface()
    m.go_to_depth(300, 50)
    until(lambda: m.depth > 5)
    b.silent = True
    n = len(b.seen)
    until(lambda: not m.taken)
    assert "did not answer" in m.ended
    assert (sm5.STOP, b"\x09") in b.seen[n:]
    b.silent = False
    b.run()
    assert 380 < b.at[9] < 400  # it stood still after the last small step
    m.take()
    m.step("x", 1)
    arrived(m)


def test_says_why_an_axis_does_not_move(box, monkeypatch):
    m, b = box()
    monkeypatch.setattr(Manipulator, "LATE_S", 0.3)
    b.SPEED, b.state = 0.0, bytes([1, 1, 0, 1, 0, 1, 0, 0])
    m.take()
    m.step("x", 10)
    until(lambda: not m.taken)
    assert m.ended == "x was sent 3.0 µm, but its position does not change. It is at its limit switch in negative direction."


def test_an_axis_that_is_not_there(box):
    with pytest.raises(RuntimeError, match="no axis with the number 5"):
        box(axes={"x": {"unit": 5}, "approach": {"unit": None}})
