"""Scientifica PatchStar: the driver with an imitated Motion Card, which answers as ACQ4 (acq4/drivers/Scientifica) expects of a real one."""

import copy
import math
import re
import time

import pytest

from pyris import drivers
from pyris.engine.ephys.settings import ELECTRODES, check
from pyris.engine.manipulator import Manipulator
from test_common_hardware import AWAY, MotionCard, stage
from test_ephys_window import make as window  # noqa: F401
from test_manipulator import arrived, until

pytestmark = pytest.mark.usefixtures("first_checks_done")

TILTED = {"x": {"unit": 1}, "y": {"unit": 2}, "z": {"unit": None}, "approach": {"unit": 4, "deeper": -1}}
UPRIGHT = {"x": {"unit": 1}, "y": {"unit": 2}, "z": {"unit": 3, "deeper": -1}, "approach": {"unit": None}}


class PatchStar(MotionCard):
    """Counts of 0.01 µm. Each motor goes at 400 µm/s, so X and Z do not arrive together."""
    version, baud, kind, speed, stuck = "3", 38400, "3.05", 40000.0, ""

    def __init__(self, monkeypatch):
        super().__init__(monkeypatch)
        self.at = {"X": 100000.0, "Y": 200000.0, "Z": 300000.0}
        self.goal, self.since, self.path = dict(self.at), time.monotonic(), []

    def answer(self, data):
        now = time.monotonic()
        by, self.since = self.speed * (now - self.since), now
        for a, to in self.goal.items():
            left = to - self.at[a]
            self.at[a] = self.at[a] if a in self.stuck else to if abs(left) <= by else self.at[a] + math.copysign(by, left)
        self.path.append((self.at["X"], self.at["Z"]))
        text = data.decode().strip()
        if text == "type":
            return f"{self.kind}\r".encode()
        if m := re.fullmatch(r"P([XYZ])", text):
            return f"{round(self.at[m[1]])}\r".encode()
        if m := re.fullmatch(r"abs (-?\d+) (-?\d+) (-?\d+)", text):
            self.goal = dict(zip("XYZ", map(float, m.groups())))
            return b"A\r"
        if text == "STOP":
            self.goal = dict(self.at)
            return b"A\r"
        return f"{int(self.goal != self.at)}\r".encode() if text == "S" else super().answer(data)

    @property
    def um(self):
        return {a: self.at[a] / 100 for a in "XYZ"}


@pytest.fixture
def of(monkeypatch):
    made = []

    def of(card=None, wait=True, **changes):
        cfg = copy.deepcopy(ELECTRODES)
        cfg["hardware"]["manipulator"] = "scientifica-manipulator"
        cfg["manipulator"].update({"com_port": "COM5", "axes": copy.deepcopy(TILTED), "approach_deg": 30, "approach_x": 1, "fastest_in_um_s": 200, **changes})
        check(cfg)
        c = PatchStar(monkeypatch)
        for key, value in (card or {}).items():
            setattr(c, key, value)
        m = Manipulator(cfg)
        m.card = c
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


def test_nothing_moves_when_it_is_opened_and_no_speed_is_set(of):
    m = of()
    m.take()
    m.step("y", 10)
    arrived(m)
    assert "PatchStar" in m.label and m.card.um == {"X": 1000, "Y": 2010, "Z": 3000}
    assert not [s for s in m.card.sent if re.match(rb"TOP|FIRST|ACC|ANGLE|APPROACH|ZERO|P[XYZ] ", s)]


def test_the_way_in_follows_the_pipette_and_back(of):
    m = of()
    m.take()
    m.set_surface()
    m.card.path.clear()
    m.go_to_depth(100, 150)
    arrived(m)
    assert m.depth == pytest.approx(100, abs=0.5)
    into = m.card.um
    assert into["Z"] == pytest.approx(3000 - 50, abs=0.3) and into["X"] == pytest.approx(1000 - 100 * math.cos(math.radians(30)), abs=0.5)
    aside = [(x / 100 - 1000) * 0.5 - (z / 100 - 3000) * math.cos(math.radians(30)) for x, z in m.card.path]  # distance from the line of the pipette
    assert max(map(abs, aside)) < 5  # never more than a part of one piece of the way
    with pytest.raises(RuntimeError, match="Only the approach axis moves"):
        m.step("x", 10)
    m.take_out(150)
    arrived(m)
    assert m.surface is None
    assert m.card.um["Z"] == pytest.approx(3000 + 250, abs=0.3) and m.card.um["X"] == pytest.approx(1000 + 500 * math.cos(math.radians(30)), abs=0.5)


def test_x_alone_moves_only_the_motor_x(of):
    m = of(approach_x=-1)
    m.take()
    m.step("x", 50)
    arrived(m)
    assert m.card.um == {"X": 1050, "Y": 2000, "Z": 3000}


def test_a_new_order_does_not_leave_the_line_when_z_is_stuck(of):
    m = of()
    m.take()
    m.card.stuck = "Z"
    m.move_in(20, 100)
    until(lambda: not m.busy)
    assert "does not change" in m.ended and "approach switch" in m.ended
    piece = 10  # µm, at 100 µm/s
    assert abs(m.card.um["X"] - 1000) <= piece * math.cos(math.radians(30)) + 0.1  # X has not gone on alone, although the order was sent five times


def test_stop(of):
    m = of()
    m.take()
    m.move_in(500, 100)
    time.sleep(0.4)
    m.stop()
    at = m.card.um
    time.sleep(0.2)
    assert m.card.um == at and at["Z"] > 2750 and m.card.sent.count(b"STOP\r") >= 1


def test_z_alone(of):
    m = of(axes=UPRIGHT, goes_in_with="z", approach_deg=None, approach_x=None)
    m.take()
    m.set_surface()
    m.go_to_depth(30, 100)
    arrived(m)
    assert m.card.um["Z"] == pytest.approx(2970, abs=0.5) and m.card.um["X"] == 1000


@pytest.mark.parametrize("card, changes, why", [
    ({"kind": "3.11"}, {}, "is it the stage"),
    ({"version": "1"}, {}, "does not know version '1'"),
    ({}, {"approach_deg": None}, "angle of the pipette"),
    ({}, {"axes": {**TILTED, "z": {"unit": 3, "deeper": -1}}}, "cannot both be used"),
    ({}, {"axes": {**TILTED, "x": {"unit": 5}}}, "1 for X, 2 for Y or 3 for Z"),
    ({}, {"com_port": ""}, "COM port is not entered")])
def test_what_cannot_be_used(of, card, changes, why):
    m = of(card, wait=False, **changes)
    with pytest.raises(RuntimeError, match=why):
        m.wait_ready()
    assert not any(s.lower().startswith(b"abs") for s in m.card.sent)


@pytest.mark.parametrize("key, value", [("approach_deg", 5), ("approach_deg", 88), ("approach_deg", "30"), ("approach_x", 2)])
def test_settings_are_checked(of, key, value):
    with pytest.raises(ValueError, match=key):
        of(**{key: value})


def test_the_stage_driver_refuses_a_manipulator(monkeypatch):
    c = PatchStar(monkeypatch)
    with pytest.raises(RuntimeError, match="a micromanipulator .PatchStar., not a stage"):
        stage("scientifica-motion-card", **AWAY)
    assert c.closed


def test_its_settings(window):  # noqa: F811
    from pyris.gui.ephys.window import _manipulator_section
    cfg = copy.deepcopy(ELECTRODES)
    cfg["hardware"]["manipulator"] = "scientifica-manipulator"
    *_, fields = _manipulator_section(cfg)
    by = {f.path: f for f in fields}
    assert ("manipulator", "approach_deg") in by and ("manipulator", "device_number") not in by
    assert [v for v, _ in by["manipulator", "axes", "approach", "unit"].options][-1] == 4
    assert [v for v, _ in by["manipulator", "axes", "z", "unit"].options][-1] == 3
    assert drivers.devices("manipulator")["scientifica-manipulator"].driver == "scientifica"
