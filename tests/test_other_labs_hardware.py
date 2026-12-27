"""PI's stages and Thorlabs' rotation mounts, each with an imitated device that takes the messages of the maker's protocol."""

import re
import struct

import pytest

from pyris import drivers
from test_common_hardware import Line, cfg_of, settle, stage


# --- Physik Instrumente ---------------------------------------------
class Gcs(Line):
    """C-884, or C-863 in a daisy chain: {(controller, axis): mm}."""
    right_baud, name = 115200, "(c)2015 Physik Instrumente (PI) GmbH & Co. KG, C-884.4DC, 115012345, 1.2.0.0"

    def __init__(self, monkeypatch, at=None):
        super().__init__(monkeypatch)
        self.at = at or {("", "1"): 10.0, ("", "2"): 11.0, ("", "3"): 12.0}
        self.error = {c: 0 for c, _ in self.at}
        self.set = {"FRF?": "1", "RON?": "1", "SVO?": "1", "ONT?": "1", "PUN?": "mm", "VEL?": "1.500000"}
        self.unknown, self.reply = (), None

    def answer(self, data):
        if self.baudrate != self.right_baud:
            return b"\xf3"
        text = data.decode()
        assert text.endswith("\n")
        controller, command = re.fullmatch(r"(?:(\d+) )?(\S.*)\n", text).groups(default="")
        who = f"0 {controller} " if controller else ""
        name, *more = command.split()
        if name in self.unknown:
            self.error[controller] = 2
            return b""
        if name == "*IDN?":
            return f"{who}{self.name}\n".encode()
        if name == "ERR?":
            error, self.error[controller] = self.error[controller], 0
            return f"{who}{error}\n".encode()
        if name == "SAI?":
            return " \n".join(a for c, a in self.at if c == controller).encode() + b"\n"
        if name == "POS?":
            return f"{who}{more[0]}={self.at[controller, more[0]]:.7f}\n".encode()
        if name in self.set:
            return f"{who}{more[0]}={self.set[name]}\n".encode()
        if name == "SPA?":
            return f"{who}{more[0]} {more[1]}=MM\n".encode()
        if name == "MOV":
            if self.reply is not None:
                self.error[controller] = self.reply
            else:
                self.at.update({(controller, a): float(v) for a, v in zip(more[::2], more[1::2])})
            return b""
        assert name in ("HLT", "STP"), command
        self.error[controller] = 10
        return b""


def test_pi(first_checks_done, monkeypatch):
    c = Gcs(monkeypatch)
    dev = stage("pi-c-884", x={"min": 0, "max": 25000}, y={"min": 0, "max": 25000}, z_fine={"min": -25000, "max": 0, "invert": True})
    assert dev.label == "PI stage, C-884.4DC (COM9)"
    assert dev.position() == {"x": 10000, "y": 11000, "z_fine": -12000}  # its zero cannot be changed by hand, so it can be in the travel
    dev.move_to({"x": 10010.5, "y": 11002.0})
    assert b"MOV 1 10.010500 2 11.002000\n" in c.sent
    settle(dev)
    assert dev.arrived
    dev.move_to({"z_fine": -12001.0})
    assert c.at["", "3"] == 12.001
    c.set["ONT?"] = "0"
    settle(dev)
    assert not dev.arrived  # it is there, and still settles
    c.set["ONT?"] = "1"
    settle(dev)
    assert dev.arrived and dev.counts() == {1: (10010, None), 2: (11002, None), 3: (12001, None)}
    c.sent.clear()
    dev.stop()
    assert [s for s in c.sent if s != b"ERR?\n"] == [b"HLT 3\n", b"HLT 1\n", b"HLT 2\n"]  # z first
    c.unknown = ("HLT",)
    dev.stop()
    assert c.sent[-2:] == [b"STP\n", b"ERR?\n"]
    dev.close()
    assert c.closed and not [s for s in c.sent if s[:3] in (b"SVO", b"FRF", b"POS") and b"?" not in s]


def test_pi_daisy_chain_and_another_baud_rate(monkeypatch):
    c = Gcs(monkeypatch, {("1", "1"): 10.0, ("2", "1"): 11.0, ("3", "1"): 12.0})
    c.right_baud = 38400
    travel = {"min": 0, "max": 25000}
    dev = stage("pi-c-884", x={"motor": 1.1, **travel}, y={"motor": 2.1, **travel}, z_fine={"motor": 3.1, **travel})
    dev.move_to({"x": 10001.0, "y": 11001.0})
    assert c.at == {("1", "1"): 10.001, ("2", "1"): 11.001, ("3", "1"): 12.0}
    c.answer = lambda data: b"0 2 1=10.0\n"
    with pytest.raises(RuntimeError, match="another controller answered"):
        dev.position()


def test_pi_unit_is_asked_in_two_ways_and_never_guessed(monkeypatch):
    c = Gcs(monkeypatch)
    travel = dict.fromkeys(("x", "y", "z_fine"), {"min": 0, "max": 25000})
    c.unknown = ("PUN?",)
    assert stage("pi-c-884", **travel).position()["x"] == 10000
    c.unknown = ()
    c.set["PUN?"] = "um"
    assert stage("pi-c-884", **travel).position()["x"] == 10
    c.set["PUN?"] = "deg"
    with pytest.raises(RuntimeError, match="but in deg"):
        stage("pi-c-884", **travel)


@pytest.mark.parametrize("change, words", [({"FRF?": "0"}, "does not know where x is"), ({"SVO?": "0"}, "motor of x is off"), ({"VEL?": "20.0"}, "up to 20 mm/s"),
                                           ({"RON?": "0"}, "zero of the controller lies in the allowed travel")])
def test_pi_is_refused(monkeypatch, change, words):
    c = Gcs(monkeypatch)
    c.set.update(change)
    with pytest.raises(RuntimeError, match=words):
        stage("pi-c-884", **dict.fromkeys(("x", "y"), {"min": 0, "max": 25000}), z_fine={"min": 2000, "max": 25000})
    assert not [s for s in c.sent if s.startswith(b"MOV")]


@pytest.mark.parametrize("error, words", [(5, "reference and servo"), (7, "limits that are set in the controller"), (-1024, "Is it blocked"), (999, "error 999")])
def test_pi_says_why_it_does_not_move(monkeypatch, error, words):
    c = Gcs(monkeypatch)
    dev = stage("pi-c-884", **dict.fromkeys(("x", "y", "z_fine"), {"min": 0, "max": 25000}))
    c.reply = error
    with pytest.raises(RuntimeError, match=words):
        dev.move_to({"x": 10010.0})
    assert b"HLT 3\n" in c.sent


# --- rotation mounts of Thorlabs ------------------------------------
class Apt(Line):
    model, stage_id, at, state, homes, takes_new = "KDC101", 6, 0, 0, 0, True

    def __call__(self, port, baud, rtscts=False, **k):
        assert rtscts
        return super().__call__(port, baud, **k)

    def message(self, number, data):
        return struct.pack("<HHBB", number, len(data), 0x81, 0x50) + data

    def answer(self, data):
        number, = struct.unpack("<H", data[:2])
        assert len(data) == (12 if number == 0x0453 else 6) and data[4] & 0x7F == 0x50 and data[5] == 1
        if number == 0x0005:
            info = struct.pack("<I8s", 27000001, self.model.encode()).ljust(76, b"\0") + struct.pack("<HHHH", self.stage_id, 1, 0, 1)
            return self.message(0x0006, info)
        if number == 0x0443:
            self.homes, self.at, self.state = self.homes + 1, 0, 0x400
            return struct.pack("<HBBBB", 0x0444, 1, 0, 1, 0x50)  # "homed": nobody waits for it
        if number == 0x0429:
            return self.message(0x042A, struct.pack("<HI", 1, self.state))
        if number == 0x0411:
            return self.message(0x0464, bytes(14)) + self.message(0x0412, struct.pack("<Hi", 1, self.at))  # a move is over: comes in between
        if number == 0x0465:
            self.state &= ~0x2F0
        if number == 0x0453:
            assert not self.state & 0x2F0
            self.at, = struct.unpack("<i", data[8:])
        return b""


@pytest.mark.parametrize("model, per_deg", [("KDC101", 1919.6418578623391), ("K10CR1/M", 409600 / 3)])
def test_rotation_mount(first_checks_done, monkeypatch, model, per_deg):
    c = Apt(monkeypatch)
    c.model = model
    power = drivers.connect(cfg_of("power", "thorlabs-rotation-mount", zero_deg=10.0), "power")[0]
    assert power.label == f"Thorlabs {model} (COM9)"
    assert c.homes == 1 and c.at == round(10 * per_deg) and power.arrived()  # it starts with the least light
    power.set_percent(100)
    assert c.at == round(55 * per_deg)
    c.state |= 0x10
    assert not power.arrived()
    power.set_percent(50)  # in the middle of a move: that one is ended first
    assert c.at == round(32.5 * per_deg) and power.arrived()
    c.at += round(5 * per_deg)
    assert not power.arrived()
    power.close()
    assert c.at == round(10 * per_deg) and c.closed  # dark first, then closed
    drivers.connect(cfg_of("power", "thorlabs-rotation-mount", zero_deg=10.0), "power")
    assert c.homes == 1  # it still knows its zero


def test_a_motor_that_may_be_no_rotation_mount_is_not_moved(monkeypatch):
    c = Apt(monkeypatch)
    c.stage_id = 9  # a linear actuator
    with pytest.raises(RuntimeError, match="counts per degree"):
        drivers.connect(cfg_of("power", "thorlabs-rotation-mount", zero_deg=10.0), "power")
    assert c.closed and not c.homes and c.at == 0
    power = drivers.connect(cfg_of("power", "thorlabs-rotation-mount", zero_deg=10.0, counts_per_deg=100.0), "power")[0]
    assert c.homes == 1 and c.at == 1000 and power.arrived()


def test_new_devices_are_untested():
    for name in ("pi-c-884", "thorlabs-rotation-mount", "luigs-neumann-sm10"):
        d = drivers.devices()[name]
        assert not d.automatic and not d.tried and (name, d.words) in drivers.choices(d.kind) and drivers.named({"_simulate": False, "hardware": {d.kind: name}}, d.kind)
