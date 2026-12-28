"""Stages, laser power and lasers that other laboratories use, against imitated controllers: no real one was tried. And that pyRIS says so."""

import copy
import re
import struct
import time

import pytest
import serial

from pyris import drivers
from pyris.drivers.stage import mpc200
from pyris.engine import startup
from pyris.engine.config import DEFAULTS, complete, defaults
from pyris.engine.shutdown import UNTESTED, Checklist

NEW = ("mpc-200", "scientifica-motion-card", "asi-ms-2000", "asi-tiger", "mcm3000", "zaber", "elliptec", "aom", "discovery",
       "orca-flash4-v3", "orca-fusion", "orca-fusion-bt", "zyla-4.2", "sona-4.2b-11")


class Line:
    """A COM port. What is written goes to `answer`, and what that gives can be read."""

    def __init__(self, monkeypatch):
        self.waiting, self.sent, self.closed, self.baudrate = b"", [], False, None
        monkeypatch.setattr(serial, "Serial", self)

    def __call__(self, _port, baud, **_):
        self.baudrate, self.closed = baud, False
        return self

    def answer(self, data: bytes) -> bytes:
        raise NotImplementedError

    def write(self, data):
        assert not self.closed
        self.sent.append(data)
        self.waiting += self.answer(data) or b""

    def read(self, n=1):
        got, self.waiting = self.waiting[:n], self.waiting[n:]
        return got

    def read_until(self, end=b"\n"):
        k = self.waiting.find(end)
        return self.read(len(self.waiting) if k < 0 else k + len(end))

    def readline(self):
        return self.read_until()

    @property
    def in_waiting(self):
        return len(self.waiting)

    def reset_input_buffer(self):
        self.waiting = b""

    def close(self):
        self.closed = True


def cfg_of(kind, device, **settings):
    cfg = complete(copy.deepcopy(defaults("twophoton")))
    cfg["_simulate"] = False
    cfg["hardware"][kind] = device
    cfg[kind].update(com_port="COM9", **settings)
    return cfg


AWAY = {"x": {"min": 2000, "max": 9000}, "y": {"min": -9000, "max": -2000}, "z_fine": {"min": -9000, "max": -2000}}  # from the zero (zero_too_near)


def stage(device, counts=None, **axes):
    """x, y and fine z at the motors 1, 2 and 3."""
    axis = {"motor": None, "counts": counts, "invert": False, "min": -5000, "max": 5000}
    cfg = cfg_of("stage", device, shared_line=False)
    cfg["stage"]["axes"] = {a: {**axis, "motor": m, **axes.get(a, {})} for a, m in (("x", 1), ("y", 2), ("z_fine", 3), ("z_coarse", None), ("rotation", None))}
    if counts is None:
        for a in cfg["stage"]["axes"].values():
            a["counts"] = None
    dev = drivers.connect(cfg, "stage")[0]
    dev.take()
    return dev


def settle(dev):
    for _ in range(3):
        dev.read()


# --- Sutter MPC-200 -------------------------------------------------
class Mpc(Line):
    at, drive, going = [16000, 32000, 48000], 1, None

    def answer(self, data):
        if data == b"\x03":
            self.going = None
            return b"I\r"
        assert self.going is None, "it takes nothing but Stop while it moves"
        if data == b"C":
            return struct.pack("<B3i", self.drive, *self.at) + b"\r"
        assert data[:1] == b"M" and len(data) == 13
        to = struct.unpack("<3i", data[1:])
        if max(abs(a - b) for a, b in zip(to, self.at)) >= 16:
            self.going = to  # else it does nothing and never answers

    def arrive(self):
        self.at, self.going = list(self.going), None
        self.waiting += b"\r"


@pytest.mark.usefixtures("first_checks_done")
def test_mpc200(monkeypatch):
    c = Mpc(monkeypatch)
    dev = stage("mpc-200", 16)
    assert dev.position() == {"x": 1000, "y": 2000, "z_fine": 3000} and c.baudrate == 128000
    dev.move_to({"x": 1100})
    assert c.going == (17600, 32000, 48000)  # the others stay
    assert dev.read()["x"] == 1000 and not dev.arrived  # it cannot be asked while it moves
    dev.move_to({"y": 2100})  # x goes on to where it was sent
    assert c.going == (17600, 33600, 48000) and b"\x03" in c.sent
    c.arrive()
    assert dev.read() == {"x": 1100, "y": 2100, "z_fine": 3000} and dev.arrived
    with pytest.raises(ValueError, match="less than 16 microsteps"):
        dev.move_to({"x": 1100.5})
    settle(dev)
    with pytest.raises(ValueError, match="only takes places"):
        dev.move_to({"x": -10})
    settle(dev)
    dev.move_to({"x": 1200})
    dev.stop()
    assert c.going is None and c.sent[-1] == b"\x03"
    sent = len(c.sent)
    dev.stop()  # nothing moves: a Stop would make the box answer at a time when nobody waits for it
    assert len(c.sent) == sent
    c.drive = 2
    with pytest.raises(RuntimeError, match="drive 2 is selected"):
        dev.position()
    dev.close()
    assert c.closed


@pytest.mark.usefixtures("first_checks_done")
def test_mpc200_that_never_tells_the_end_of_a_move(monkeypatch):
    c = Mpc(monkeypatch)
    dev = stage("mpc-200", 16)
    now = [time.monotonic()]
    monkeypatch.setattr(mpc200.time, "monotonic", lambda: now[0])
    dev.move_to({"x": 3000})
    now[0] += 4.9  # 2 mm, and 3 s to spare
    assert dev.read()["x"] == 1000 and not dev.released
    now[0] += 0.2
    c.at = [30000, 32000, 48000]
    assert dev.read()["x"] == 1875 and "did not tell the end of a move" in dev.released and c.going is None  # stopped, and asked where it is
    with pytest.raises(RuntimeError, match="Take control"):
        dev.move_to({"x": 1900})
    dev.take()
    dev.move_to({"x": 3000})
    monkeypatch.setattr(c, "answer", lambda data: b"")  # the cable
    now[0] += 6
    monkeypatch.setattr(mpc200.time, "monotonic", lambda: now.__setitem__(0, now[0] + 0.3) or now[0])
    with pytest.raises(RuntimeError, match="does not answer any more"):
        dev.read()
    assert "did not confirm Stop" in dev.released


def test_mpc200_needs_its_scale(monkeypatch):
    Mpc(monkeypatch)
    with pytest.raises(RuntimeError, match="counts"):
        stage("mpc-200")


# --- Scientifica ----------------------------------------------------
class MotionCard(Line):
    version, baud, busy = "3", 9600, 0

    def __init__(self, monkeypatch):
        super().__init__(monkeypatch)
        self.at = {"X": 300000, "Y": -400000, "Z": -500000}

    def answer(self, data):
        if self.baudrate != self.baud:
            return b"\xf0\x80"
        text = data.decode().strip()
        if text in ("scientifica", "ver"):
            return b"Y519\r" if text == "scientifica" else self.version.encode() + b"\r"
        if m := re.fullmatch(r"P([XYZ])", text):
            return f"{self.at[m[1]]}\r".encode()
        if m := re.fullmatch(r"abs (-?\d+) (-?\d+)", text):
            self.at.update(X=int(m[1]), Y=int(m[2]))
            return b"A\r"
        if m := re.fullmatch(r"absz (-?\d+)", text):
            self.at["Z"] = int(m[1])
            return b"A\r"
        if text == "S":
            self.busy = max(0, self.busy - 1)
            return f"{self.busy}\r".encode()
        return b"A\r" if text == "STOP" else b"E,1\r"


@pytest.mark.parametrize("version, per_um", [("2", 10), ("3", 100)])
@pytest.mark.parametrize("baud", [9600, 38400])
@pytest.mark.usefixtures("first_checks_done")
def test_scientifica_scale_goes_by_the_version_of_the_card(monkeypatch, version, per_um, baud):
    c = MotionCard(monkeypatch)
    c.version, c.baud = version, baud
    c.at = {"X": 3000 * per_um, "Y": -4000 * per_um, "Z": -5000 * per_um}
    dev = stage("scientifica-motion-card", **AWAY)
    assert dev.position() == {"x": 3000, "y": -4000, "z_fine": -5000}
    dev.move_to({"x": 3050.0, "z_fine": -5020.0})
    assert c.at == {"X": 3050 * per_um, "Y": -4000 * per_um, "Z": -5020 * per_um}
    c.busy = 3
    dev.stop()
    assert c.sent[-1] == b"S\r" and not c.busy
    dev.close()


def test_scientifica_unknown_card(monkeypatch):
    c = MotionCard(monkeypatch)
    c.version = "1"
    with pytest.raises(RuntimeError, match="does not know version '1'"):
        stage("scientifica-motion-card")
    assert c.closed


# --- ASI ------------------------------------------------------------
class Asi(Line):
    stops = b":A\r\n"

    def __init__(self, monkeypatch):
        super().__init__(monkeypatch)
        self.at = {"X": 30000.0, "Y": -40000.0, "Z": 50005.0}
        self.set, self.busy = {"UM": 10000.0, "B": 0.0, "S": 5.74592}, False

    def answer(self, data):
        text = data.decode().strip()
        if text == "/":
            return b"B\r\n" if self.busy else b"N\r\n"
        if (m := re.fullmatch(r"(UM|B|S) ([XYZ])\?", text)) and m[1] in self.set:
            return f"{':A ' if m[1] == 'S' else ':'}{m[2]}={self.set[m[1]]:.6f}{'' if m[1] == 'S' else ' A'}\r\n".encode()
        if text == "HALT":
            return self.stops
        if (m := re.fullmatch(r"W ([XYZ])", text)) and m[1] in self.at:
            return f":A {self.at[m[1]]:g} \r\n".encode()
        if text.startswith("M "):
            self.at.update({k: float(v) for k, v in (p.split("=") for p in text[2:].split())})
            return b":A \r\n"
        return b":N-1\r\n"


@pytest.mark.parametrize("device, baud", [("asi-ms-2000", 9600), ("asi-tiger", 115200)])
@pytest.mark.usefixtures("first_checks_done")
def test_asi(monkeypatch, device, baud):
    c = Asi(monkeypatch)
    dev = stage(device, **{**AWAY, "z_fine": {**AWAY["z_fine"], "invert": True}})
    assert dev.position() == {"x": 3000, "y": -4000, "z_fine": -5000.5} and c.baudrate == baud
    dev.move_to({"x": 3010.0, "z_fine": -4990.0})
    assert c.at == {"X": 30100, "Y": -40000, "Z": 49900}
    c.stops = b":N-21\r\n"  # a move was ended by it
    dev.stop()
    c.stops = b":N-1\r\n"
    with pytest.raises(RuntimeError, match="did not confirm Stop"):
        dev.stop()
    c.stops = b":A\r\n"
    dev.close()


def test_asi_with_other_units(monkeypatch):
    c = Asi(monkeypatch)
    c.set["UM"] = -100000.0  # 0.01 µm. Micro-Manager gives x a minus: places and moves both have it, so nothing changes here
    c.at = {"X": 300000.0, "Y": -400000.0, "Z": -500050.0}
    dev = stage("asi-ms-2000", **AWAY)
    assert dev.position() == {"x": 3000, "y": -4000, "z_fine": -5000.5}
    dev.move_to({"x": 3010.0})
    assert c.at["X"] == 301000
    dev.close()
    c.set["UM"] = 100.0  # 10 µm
    with pytest.raises(RuntimeError, match="in steps of 10 µm"):
        stage("asi-ms-2000", **AWAY)
    c.set["UM"] = 10000.0
    c.at["X"] = 30000.0
    c.set["S"] = 29.0
    with pytest.raises(RuntimeError, match=r"moves x with up to 29 mm/s.*S X=5"):
        stage("asi-ms-2000", **AWAY)


@pytest.mark.usefixtures("first_checks_done")
def test_asi_comes_to_each_target_from_the_same_side(monkeypatch):
    c = Asi(monkeypatch)
    c.set["B"] = 0.04
    dev = stage("asi-ms-2000", **{**AWAY, "z_fine": {**AWAY["z_fine"], "invert": True}})
    dev.move_to({"x": 2900.0})
    c.busy = True
    for at in (29500, 29001, 28700, 28600, 28800, 28999):  # past the target, and back
        c.at["X"] = at
        dev.read()
        assert not dev.released and not dev.arrived, at
    c.at["X"], c.busy = 29000, False
    dev.read()
    assert dev.arrived
    c.at["X"] = 28850  # now it has to stay
    dev.read()
    assert "moved without an order" in dev.released
    c.at["X"] = 29000
    dev.take()
    dev.check({"z_fine": -5000.5 + 460})  # it may go 500 µm deeper
    with pytest.raises(ValueError, match="goes 40 µm past each target"):
        dev.check({"z_fine": -5000.5 + 461})
    with pytest.raises(ValueError, match="outside the allowed travel 2000 to 9000. The controller goes 40 µm past"):
        dev.check({"x": 2030})
    del c.set["B"], c.set["UM"]  # an old one that does not know them
    dev = stage("asi-ms-2000", **{**AWAY, "z_fine": {**AWAY["z_fine"], "invert": True}})
    assert dev._beyond("x") == 40 and dev.position()["x"] == 2900


def test_what_the_motors_count_before_any_axis_is_entered(monkeypatch):
    """For finding motor, direction and travel by hand (stagevalues.py). Where the maker fixes the length of a count, 10 are 1 µm."""
    def once(device):
        cfg = cfg_of("stage", device)  # still locked: shared_line is not answered
        return drivers.named(cfg, "stage").counts_once(cfg)
    c = Asi(monkeypatch)
    c.set["UM"] = 100000.0
    del c.at["Z"]
    assert once("asi-tiger") == {1: (3000, None), 2: (-4000, None)} and c.baudrate == 115200 and c.closed
    c = Mpc(monkeypatch)
    assert once("mpc-200") == {1: (16000, None), 2: (32000, None), 3: (48000, None)} and c.baudrate == 128000 and c.sent == [b"C"] * 4
    MotionCard(monkeypatch)  # version 3: 100 for each µm
    assert once("scientifica-motion-card") == {1: (30000, None), 2: (-40000, None), 3: (-50000, None)}
    c = Mcm(monkeypatch)
    assert once("mcm3000").keys() == {1, 2, 3} and c.closed
    ZaberChain(monkeypatch)
    with pytest.raises(NotImplementedError):  # its numbers are in the data sheet, and any device of the chain can be meant
        once("zaber")
    c = Asi(monkeypatch)
    c.at["Z"] = -50000.0
    assert stage("asi-ms-2000", **AWAY).counts()[1] == (30000, None)  # also while it is connected


# --- Thorlabs MCM3000 -----------------------------------------------
class Mcm(Line):
    def __init__(self, monkeypatch):
        super().__init__(monkeypatch)
        self.at, self.stopped, self.drift = [2560, 5120, 7680], [], 0

    def answer(self, data):
        number, = struct.unpack("<H", data[:2])
        if number == 0x040A:
            k = data[2]
            self.at[k] += self.drift
            return struct.pack("<HHHHi", 0x040B, 6, 0, k, self.at[k])
        if number == 0x0453:
            _, _, _, k, to = struct.unpack("<HHHHi", data)
            self.at[k] = to
        elif number == 0x0465:
            assert len(data) == 6
            self.stopped.append(data[2])
        else:
            raise AssertionError(data)


def test_mcm3000(monkeypatch):
    c = Mcm(monkeypatch)
    dev = stage("mcm3000", 25.6)
    assert dev.position() == {"x": 100, "y": 200, "z_fine": 300} and c.baudrate == 460800
    dev.move_to({"z_fine": 290.0})
    assert c.at[2] == 7424
    dev.stop()
    assert c.stopped == [2, 0, 1]  # z first
    c.drift = 5  # Stop has no answer: only that it stands still shows that it worked
    with pytest.raises(RuntimeError, match="did not stop"):
        dev.stop()
    c.drift = 0
    dev.close()


# --- Zaber ----------------------------------------------------------
class ZaberChain(Line):
    warnings = ()  # the most urgent one first
    speed = 81920  # 5 mm/s at 10 microsteps per µm
    encoder = False

    def __init__(self, monkeypatch):
        super().__init__(monkeypatch)
        self.at = {(1, 1): 1000, (2, 1): 2000, (2, 2): 3000}

    def answer(self, data):
        device, axis, command = data.decode().strip("/\n").split(" ", 2)
        key = int(device), int(axis)
        out = 0
        if command == "get pos":
            out = self.at[key]
        elif command.startswith("move abs "):
            if int(command[9:]) > 100000:
                return f"@{key[0]:02d} {key[1]} RJ IDLE -- BADDATA\r\n".encode()
            self.at[key] = int(command[9:])
        elif command == "warnings":
            out = " ".join((f"{len(self.warnings):02d}", *self.warnings))
        elif command == "get maxspeed":
            out = self.speed
        elif command == "get encoder.count" and not self.encoder:
            return f"@{key[0]:02d} {key[1]} RJ IDLE -- BADCOMMAND\r\n".encode()
        else:
            assert command in ("stop", "get encoder.count")
        return f"!01 1 IDLE --\r\n@{key[0]:02d} {key[1]} OK IDLE {(*self.warnings, '--')[0]} {out}\r\n".encode()  # a message by itself comes first


def test_zaber_without_an_encoder_cannot_tell_that_it_is_blocked(monkeypatch):
    c = ZaberChain(monkeypatch)
    assert stage("zaber", 10, x={"motor": 1}, y={"motor": 2.1}, z_fine={"motor": "2.2"}).position_is == "counted"
    c.encoder = True
    dev = stage("zaber", 10, x={"motor": 1}, y={"motor": 2.1}, z_fine={"motor": "2.2"})
    assert dev.position_is == "measured"
    dev.take()
    dev.move_to({"z_fine": 310.0})
    c.at[2, 2], c.warnings = 3050, ("FS",)
    dev.read()
    assert dev.critical and "is blocked" in dev.released


def test_zaber(monkeypatch):
    c = ZaberChain(monkeypatch)
    motors = {"x": {"motor": 1}, "y": {"motor": 2.1}, "z_fine": {"motor": "2.2"}}
    dev = stage("zaber", 10, **motors)
    assert dev.position() == {"x": 100, "y": 200, "z_fine": 300}
    dev.move_to({"y": 210.0, "z_fine": 310.0})
    assert c.at == {(1, 1): 1000, (2, 1): 2100, (2, 2): 3100}
    dev.stop()
    assert [s for s in c.sent if b"stop" in s] == [b"/2 2 stop\n", b"/1 1 stop\n", b"/2 1 stop\n"]  # z first
    dev.close()
    for c.warnings in (("WR",), ("FS", "WM", "WR")):  # the second time hidden behind others: only "warnings" names it
        with pytest.raises(RuntimeError, match="has not been homed"):
            stage("zaber", 10, **motors)
    assert not [s for s in c.sent if b"home" in s]


def test_zaber_with_a_fault_is_not_moved_but_can_be_stopped(monkeypatch):
    c = ZaberChain(monkeypatch)
    dev = stage("zaber", 10, x={"motor": 1}, y={"motor": 2}, z_fine={"motor": "2.2"})
    c.warnings = ("FS",)
    with pytest.raises(RuntimeError, match="fault FS of"):
        dev.move_to({"x": 110.0, "y": 210.0})
    c.warnings = ("WT", "WR")  # its power was off in between
    with pytest.raises(RuntimeError, match="has not been homed"):
        dev.move_to({"x": 110.0})
    assert not [s for s in c.sent if b"move" in s]
    c.warnings = ("WR",)
    dev._stop()
    assert len([s for s in c.sent if b"stop" in s]) >= 3
    dev.close()


def test_zaber_that_is_too_fast_is_not_moved(monkeypatch):
    c = ZaberChain(monkeypatch)
    c.speed = 160000  # microsteps in 1.6384 s: 9.8 mm/s
    with pytest.raises(RuntimeError, match=r"up to 9\.77 mm/s.*maxspeed of this axis to 81920"):
        stage("zaber", 10, x={"motor": 1}, y={"motor": 2}, z_fine={"motor": "2.2"})
    assert not [s for s in c.sent if b"move" in s]


# --- what all of these stages have in common ------------------------
def test_stage_that_shares_its_line_is_not_opened(monkeypatch):
    c = Asi(monkeypatch)
    for shared in (None, True):
        cfg = cfg_of("stage", "asi-tiger", shared_line=shared)
        cfg["stage"]["axes"]["x"].update(motor=1, min=0, max=1)
        with pytest.raises(RuntimeError, match="shared_line"):
            drivers.connect(cfg, "stage")
    assert not c.sent


@pytest.mark.parametrize("axes, words", [({**AWAY, "x": {"min": 500, "max": 9000}}, "zero of the controller lies in the allowed travel of x"),
                                         ({**AWAY, "z_fine": {"min": -9000, "max": 100}}, "deeper than the allowed travel of fine z")])
def test_stage_whose_zero_can_be_set_by_hand(monkeypatch, axes, words):
    """During a move a new zero shows at the next reading only if it is away from the travel."""
    c = Asi(monkeypatch)
    with pytest.raises(RuntimeError, match=words):
        stage("asi-tiger", **axes)
    assert not [s for s in c.sent if s.startswith(b"M ")]
    dev = stage("asi-tiger", **{**AWAY, "z_fine": {**AWAY["z_fine"], "invert": True}})
    c.at["X"] = 0.0  # somebody pressed ZERO
    dev.read()
    assert "moved without an order" in dev.released and "new zero" in dev.released
    with pytest.raises(RuntimeError):
        dev.move_to({"x": 3010.0})
    dev.close()


@pytest.mark.parametrize("axes, words", [({"x": {"max": None}}, "max"), ({"y": {"motor": 1}}, "same motor"), ({"y": {"motor": 4}}, "one of 1, 2, 3"),
                                         ({"rotation": {"motor": 3}, "z_fine": {"motor": None}}, "no rotation")])
def test_stage_needs_its_axes(monkeypatch, axes, words):
    c = Asi(monkeypatch)
    with pytest.raises(RuntimeError, match=words):
        stage("asi-tiger", **axes)
    assert not c.sent


def test_stage_that_does_not_answer(monkeypatch):
    c = Asi(monkeypatch)
    c.answer = lambda data: b""
    for device, counts in (("asi-tiger", None), ("mcm3000", 1), ("mpc-200", 1), ("zaber", 1), ("scientifica-motion-card", None)):
        with pytest.raises(RuntimeError, match="answer"):
            stage(device, counts)
        assert c.closed


# --- Elliptec -------------------------------------------------------
class Mount(Line):
    at, homed, travel, slow, time_out = 0, False, 360, False, False

    def answer(self, data):
        text = data.decode()
        assert text[0] == "0"
        if text == "0in":
            return f"0IN0E1140060120231701{self.travel:04X}00023000\r\n".encode()
        if text == "0ho0":
            self.homed, self.at = True, 0
            return b"0GS09\r\n0PO00000000\r\n"
        if text == "0gp":
            return f"0PO{self.at & 0xFFFFFFFF:08X}\r\n".encode()
        assert text.startswith("0ma")
        self.to = int(text[3:], 16)
        return b"" if self.slow else self.arrive()

    def arrive(self):
        self.at = self.to
        return b"0GS02\r\n" if self.time_out else f"0PO{self.at:08X}\r\n".encode()


@pytest.mark.usefixtures("first_checks_done")
def test_elliptec(monkeypatch):
    c = Mount(monkeypatch)
    power = drivers.connect(cfg_of("power", "elliptec", zero_deg=10.0), "power")[0]
    per_deg = 0x23000 / 360
    assert c.homed and c.at == round(10 * per_deg) and power.arrived()  # it starts with the least light
    c.slow = True
    power.set_percent(100)
    assert not power.arrived()  # and pyRIS does not wait for it
    c.waiting += c.arrive()
    assert power.arrived() and c.at == round(55 * per_deg)
    c.slow, c.time_out = False, True  # it says so although it is there: its position counts
    power.set_percent(50)
    assert power.arrived() and c.at == round(32.5 * per_deg)
    c.at += round(5 * per_deg)
    assert not power.arrived() and power.off() == pytest.approx(5, abs=0.01) and power.off() > power.ASTRAY
    c.time_out = False
    power.close()
    assert c.at == round(10 * per_deg) and c.closed


def test_elliptec_slider_is_no_rotation_mount(monkeypatch):
    c = Mount(monkeypatch)
    c.travel = 31
    with pytest.raises(RuntimeError, match="no rotation mount"):
        drivers.connect(cfg_of("power", "elliptec", zero_deg=10.0), "power")
    assert c.closed and not c.homed


# --- lasers with a second beam --------------------------------------
class Discovery(Line):
    def __init__(self, monkeypatch):
        super().__init__(monkeypatch)
        self.now = {"VW": "920", "S": "0", "SFIXED": "1", "TS": "0", "UF": "2100", "L": "1", "GDDMIN": "0", "GDDMAX": "18500", "GDD": "9120X", "GDDCURVE": "3"}

    def answer(self, data):
        text = data.decode().strip()
        if text.startswith("?"):
            return f"{self.now[text[1:]]}\r\n".encode()
        name, _, value = text.partition("=")
        self.now.update({{"WAVELENGTH": "VW", "SHUTTER": "S"}.get(name, name): value} if value else {})
        self.now.update({"GDD": {"GDDCURVE": "-1"}, "GDDCURVE": {"GDD": "9120"}}.get(name, {}))
        return b"\r\n"


def test_discovery_closes_its_second_beam(monkeypatch):
    c = Discovery(monkeypatch)
    laser = drivers.connect(cfg_of("imaging_laser", "discovery"), "imaging_laser")[0]
    assert laser.status() == {"wavelength_nm": 920, "shutter": False, "ready": True, "output_w": 2.1, "text": "Ready, beam of the fixed wavelength open"}
    laser.set_wavelength(1000)
    laser.set_shutter(True)
    assert (c.now["VW"], c.now["S"]) == ("1000", "1")
    with pytest.raises(ValueError):
        laser.set_wavelength(1400)
    c.now["L"] = "0"
    assert laser.status()["text"].startswith("Off") and not laser.status()["ready"]
    assert not any(b"GDD" in s for s in c.sent)  # not asked for: left as it is
    laser.close()
    assert (c.now["S"], c.now["SFIXED"]) == ("0", "0") and c.closed


def test_dispersion_of_a_discovery_is_set_or_follows_its_curve(monkeypatch):
    c = Discovery(monkeypatch)
    laser = drivers.connect(cfg_of("imaging_laser", "discovery", dispersion=True), "imaging_laser")[0]
    assert laser.status()["dispersion"] == {"value": 9120, "lo": 0, "hi": 18500, "unit": "fs²", "curve": 3, "can_follow": True}
    laser.set_dispersion(12000)
    assert c.now["GDD"] == "12000" and laser.dispersion()["curve"] is None and laser.dispersion()["can_follow"]
    with pytest.raises(ValueError, match="0 to 18500 fs²"):
        laser.set_dispersion(20000)
    assert c.now["GDD"] == "12000"
    laser.follow_curve()
    assert laser.dispersion()["curve"] == 3
    laser.close()


class Tuneable(Line):
    name, byte, deepsee, motor = "Spectra Physics,InSight,0,1", 50 << 16 | 0b1011, True, "31.50"

    def answer(self, data):
        text = data.decode().strip()
        if text == "IRSHUTter 0":
            self.byte &= ~8
        if text.startswith("CONTrol:MTRMOV "):
            self.motor = text.split()[1]
        if self.deepsee and text.startswith("CONTrol:") and text.endswith("?"):
            return {"CONTrol:SLMIN?": b"19.39\n", "CONTrol:SLMAX?": b"82.10\n", "CONTrol:DSMPOSition?": f"{self.motor}\n".encode()}[text]
        return {"*IDN?": f"{self.name}\n", "WAVelength:MIN?": "680\n", "WAVelength:MAX?": "1300\n", "*STB?": f"{self.byte}\n", "SHUTter?": "0\n",
                "WAVelength?": "920\n", "READ:WAVelength?": "920nm\n", "READ:POWer?": "1.2W\n", "READ:PCTWarmedup?": "100%\n"}.get(text, "").encode()


def test_insight_tells_and_closes_its_second_beam(monkeypatch):
    c = Tuneable(monkeypatch)
    laser = drivers.connect(cfg_of("imaging_laser", "insight"), "imaging_laser")[0]
    assert "1040 nm beam open" in laser.status()["text"]
    laser.close()
    assert not c.byte & 8 and c.closed
    c.name = "Spectra Physics,MaiTai,0,1"
    laser = drivers.connect(cfg_of("imaging_laser", "mai-tai"), "imaging_laser")[0]
    assert "1040" not in laser.status()["text"]  # a Mai Tai has none, and that bit may mean something else
    laser.close()
    assert not [s for s in c.sent[c.sent.index(b"*IDN?\r", 3):] if b"IRSH" in s]
    assert not any(b"CONT" in s for s in c.sent)  # its dispersion is left alone


def test_a_laser_is_ready_only_when_it_is_on_and_mode_locked(monkeypatch):
    c = Tuneable(monkeypatch)
    laser = drivers.connect(cfg_of("imaging_laser", "insight"), "imaging_laser")[0]
    for byte, words in ((25 << 16, "Off"), (50 << 16 | 1, "Not mode-locked"), (60 << 16 | 3, "Alignment mode"), (50 << 16 | 3, "Ready")):
        c.byte = byte
        assert (laser.status()["text"], laser.status()["ready"]) == (words, words == "Ready")
    laser.close()


@pytest.mark.parametrize("name, device", [("InSight", "insight"), ("MaiTai", "mai-tai")])
def test_dispersion_of_a_deepsee_stays_within_the_limits_of_the_laser(monkeypatch, name, device):
    c = Tuneable(monkeypatch)
    c.name = f"Spectra Physics,{name},0,1"
    laser = drivers.connect(cfg_of("imaging_laser", device, dispersion=True), "imaging_laser")[0]
    assert laser.status()["dispersion"] == {"value": 31.5, "lo": 19.39, "hi": 82.1, "unit": "%", "curve": None, "can_follow": False}
    laser.set_dispersion(40.25)
    assert c.motor == "40.25"
    for value in (10, 90):  # the laser itself would go to its limit without a word
        with pytest.raises(ValueError, match="19.39 to 82.1 %"):
            laser.set_dispersion(value)
    assert c.motor == "40.25"
    laser.close()
    c.deepsee = False
    laser = drivers.connect(cfg_of("imaging_laser", device, dispersion=True), "imaging_laser")[0]
    assert "dispersion" not in laser.status()
    with pytest.raises(RuntimeError, match="no dispersion compensation"):
        laser.set_dispersion(40)
    laser.close()


# --- untested devices say so ----------------------------------------
def test_new_devices_are_not_found_by_themselves_and_say_that_they_are_untested():
    for name in NEW:
        d = drivers.devices()[name]
        assert not d.automatic and not d.tried and d.words == f"{d.name} (untested)"
        assert (name, d.words) in drivers.choices(d.kind)
    tried = drivers.devices()["ni5772-7975r"]
    assert tried.tried and tried.words == tried.name


def test_drivers_without_a_device_file_are_untested_too():
    for kind in ("camera", "stage", "power", "laser"):
        for value, words in drivers.choices(kind):
            assert "untested" in words or value in (drivers.AUTO, drivers.NONE, drivers.SIMULATED), (value, words)


def test_untested_names_what_the_setup_uses():
    cfg = complete(copy.deepcopy(DEFAULTS))
    cfg["_simulate"] = False
    cfg["hardware"].update({k: "simulated" for k in drivers.kinds(cfg)})
    assert drivers.untested(cfg) == {}
    cfg["hardware"]["camera"] = "orca-fusion"
    assert drivers.untested(cfg) == {"camera": "Hamamatsu ORCA-Fusion"}
    cfg["hardware"]["camera"] = "andor"  # a driver without a device file
    assert drivers.untested(cfg) == {"camera": "Andor camera"}
    cfg["_simulate"] = True
    assert drivers.untested(cfg) == {}
    cfg = cfg_of("stage", "zaber")
    cfg["hardware"].update({k: "simulated" for k in drivers.kinds(cfg) if k != "stage"}, digitizer="ni5772-7975r")
    assert drivers.untested(cfg) == {"stage": "Zaber stage"}  # the digitizer has been used


def test_startup_tells_what_is_untested():
    told = []

    class Program(startup.StartsUp):
        cfg = cfg_of("stage", "zaber")

        def _msg(self, text, level="INFO"):
            told.append((level, text))
    Program.cfg["hardware"].update({k: "simulated" for k in drivers.kinds(Program.cfg) if k != "stage"})
    c = Checklist("Starting")
    Program()._tell_untested(c)
    assert [(i.state, "Zaber stage" in i.text) for i in c.items] == [(UNTESTED, True)] and not c.failed
    assert told[0][0] == "WARN" and "Zaber stage" in told[0][1]
    told.clear()
    Program.cfg["hardware"]["stage"] = "simulated"
    Program()._tell_untested(c)
    assert not told
