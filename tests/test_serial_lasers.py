"""Lasers on a COM port that the board switches through their own input (drivers/serial_laser.py), with stand-ins that answer as the makers' documents and
programs say. A stand-in gives light as a real one would: from its emission, its mode, and what lies at its inputs. The board's line is low throughout."""

import copy
import re
import types

import pytest

from pyris.drivers.laser.cobolt_06 import Cobolt06
from pyris.drivers.laser.omicron import OmicronLaser
from pyris.drivers.laser.stradus import StradusLaser


class Head:
    """What every stand-in has. `digital` is what lies at the digital input: 0, or 1 for a cable that is not there."""

    def __init__(self, port="COM7", baudrate=0, timeout=None, write_timeout=None):
        assert timeout and write_timeout, "a laser that does not answer must not stop the program"
        self.baud, self.out, self.log, self.closed, self.silent = baudrate, b"", [], False, False
        self.on, self.mw, self.digital, self.enable, self.broken_start = True, 90.0, 0, 0, False
        self.setup()

    def setup(self): ...

    def reset_input_buffer(self):
        self.out = b""

    def write(self, data):
        text = data.decode("latin-1")
        assert text.endswith("\r")
        self.log.append(text.strip())
        if not self.silent:
            self.out += self.reply(text.strip())

    def read_until(self, end=b"\n"):
        line, found, self.out = self.out.partition(end)
        return line + found

    def readline(self):
        return self.read_until()

    def close(self):
        self.closed = True


class New06(Head):
    """Cobolt 06, 12 V: manual D0951-C."""

    model = "0473-06-01-0100-1100"

    def setup(self):
        self.runmode, self.digital_on, self.analog_on, self.by, self.locked, self.fault, self.key = "ConstantPower", "0", "1", "Command", "1", "0", "1"
        self.state = "autostart_laser_on"

    @property
    def light(self):
        lit = self.runmode == "ConstantPower" or self.digital_on == "0" or self.by != "External" or self.digital
        return self.mw if self.state.endswith("laser_on") and lit else 0.0

    def reply(self, text):
        name, _, value = text.partition(" ")
        q = {"glm?": self.model, "gsn?": "4711", "state?": self.state, "laser:runmode?": self.runmode, "laser:pm:digital:enabled?": self.digital_on,
             "laser:pm:analog:enabled?": self.analog_on, "laser:pm:digital:modulator?": self.by, "laser:power:setpoint:max?": "100.0",
             "laser:pm:power:setpoint?": f"{self.mw:.3f}", "laser:power?": f"{self.light:.3f}", "interlock?": self.locked, "fault:state?": self.fault,
             "fault?": "TemperatureFault", "keyswitch:enabled?": "1", "keyswitch?": self.key}
        if text in q:
            return f"{q[text]}\r\n".encode()
        if text == "stop":
            self.state = "autostart_standby"
        elif text == "start":
            self.state = "autostart_warming_up" if self.broken_start else "autostart_laser_on"
        elif name == "laser:runmode":
            self.runmode = value
        elif name == "laser:pm:digital:enabled":
            self.digital_on = value
        elif name == "laser:pm:analog:enabled":
            self.analog_on = value
        elif name == "laser:pm:digital:modulator":
            self.by = value
        elif name == "laser:pm:power:setpoint":
            self.mw = float(value)
        else:
            return b"Syntax error: illegal command\r\n"
        return b"OK\r\n"


class Old06(Head):
    """Cobolt 06-MLD, 5 V: pycobolt. It has another setting for the constant power."""

    model = "0488-06-01-0100-100"

    def setup(self):
        self.mode, self.dig, self.ana, self.watts, self.lock, self.fault, self.forgets = "1", "0", "1", 0.1, "0", "0", False

    @property
    def light(self):
        if not self.on:
            return 0.0
        return 1000 * self.watts if self.mode == "1" else self.mw if self.dig == "0" or self.digital else 0.0

    def reply(self, text):
        name, _, value = text.partition(" ")
        q = {"glm?": self.model, "gsn?": "Syntax error: illegal command", "sn?": "815", "l?": str(int(self.on)), "gam?": self.mode, "gdmes?": self.dig,
             "games?": self.ana, "gmlp?": "100.0", "glmp?": f"{self.mw:.3f}", "p?": f"{self.watts:.4f}", "pa?": f"{self.light / 1000:.5f}", "ilk?": self.lock,
             "f?": self.fault, "gom?": "0"}
        if text in q:
            return f"{q[text]}\r\n".encode()
        if text in ("l0", "@cob1"):
            self.on = text == "@cob1" and not self.broken_start
            if self.on and self.forgets:
                self.mode = "1"
        elif text == "em":
            self.mode = "2"
        elif name == "sdmes":
            self.dig = value
        elif name == "sames":
            self.ana = value
        elif name == "slmp":
            self.mw = float(value)
        elif name == "p":
            self.watts = float(value)
        else:
            return b"Syntax error: illegal command\r\n"
        return b"OK\r\n"


class LuxX(Head):
    """Omicron: its adapter for Micro-Manager, navigate."""

    has_digital, speeds = True, (500000,)

    def setup(self):
        self.mode, self.level, self.faults = 0x6118, 4095, 0  # sends messages, auto-start, power held, constant light

    @property
    def light(self):
        lit = self.digital if self.mode & 0x20 else self.enable
        return self.level * 80 / 4095 if self.on and lit else 0.0

    def reply(self, text):
        if self.baud not in self.speeds:
            return b"\xff\xfe"
        name, value = text[1:4], text[4:]
        q = {"GSI": "473\xa780", "GSN": "LX1", "GMP": "80", "GOM": f"{self.mode:04X}", "GLP": f"{self.level:03X}", "MDP": f"{self.light:.2f}",
             "GAS": f"{2 * self.on:04X}", "GFB": f"{self.faults:04X}"}
        said = q.get(name)
        if name in ("LOn", "LOf"):
            self.on, said = name == "LOn" and not self.broken_start, ">"
        elif name == "SOM":
            self.mode, said = int(value, 16) & (~0 if self.has_digital else ~0x20), ">"
        elif name == "SLP":
            self.level, said = int(value, 16), ">"
        chatter = b"$MDP12.3\r" if self.mode & 0x2000 else b""  # what it sends by itself
        return chatter + (b"!UK\r" if said is None else f"!{name}{said}\r".encode("latin-1"))


class Stradus(Head):
    """Vortran: its manual. PP is only taken while the emission is on, PUL is forgotten without power."""

    def setup(self):
        self.v = {"LE": "1", "PUL": "0", "EPC": "1", "C": "1", "PP": "100", "LW": "472", "LI": "ST-472", "MAXP": "100.0", "IL": "1", "FC": "0", "DELAY": "1"}

    @property
    def light(self):
        return float(self.v["PP"]) if self.v["LE"] == "1" and (self.v["PUL"] == "0" or self.digital) else 0.0

    def reply(self, text):
        name, _, value = text.lstrip("?").partition("=")
        if name in ("ECHO", "PROMPT"):
            return f"\r\n{name}={value}\r\n".encode()
        if not text.startswith("?") and (name != "PP" or self.v["LE"] == "1" and self.v["C"] == "0") and not (name == "LE" and value == "1" and self.broken_start):
            self.v[name] = value
        return f"\r\n{name}={self.light if name == 'LP' else self.v.get(name, '')}\r\n".encode()


KINDS = {"new": (Cobolt06, New06, 473), "old": (Cobolt06, Old06, 488), "luxx": (OmicronLaser, LuxX, 473), "stradus": (StradusLaser, Stradus, 472)}


class Bench:
    """One laser at a COM port. `change` is what it is like before pyRIS connects."""

    def __init__(self, kind):
        self.cls, self.head, self.nm = KINDS[kind]
        self.change, self.port, self.kind = {}, None, kind

    def plug(self, *args, **kwargs):
        self.port = self.head(*args, **kwargs)
        for name, value in self.change.items():
            if isinstance(value, dict):
                getattr(self.port, name).update(value)
            else:
                setattr(self.port, name, value)
        return self.port

    def laser(self, opened=True, **cfg):
        d = self.cls({"laser": {"com_port": "COM7", "max_power_mw": 50, "wavelength_nm": self.nm, **cfg}})
        if opened:
            d.open()
        return d


@pytest.fixture
def clock(monkeypatch):
    """Time that passes only while the driver waits."""
    now = [0.0]
    # only the driver's own `time`: threads that an earlier test left would otherwise move this clock too
    own = types.SimpleNamespace(monotonic=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s))
    monkeypatch.setattr("pyris.drivers.serial_laser.time", own)
    monkeypatch.setattr("pyris.drivers.laser.stradus.time", own)
    return now


@pytest.fixture(params=list(KINDS))
def bench(request, monkeypatch, clock):
    import serial
    b = Bench(request.param)
    monkeypatch.setattr(serial, "Serial", b.plug)
    return b


def one(kind, monkeypatch):
    import serial
    b = Bench(kind)
    monkeypatch.setattr(serial, "Serial", b.plug)
    return b


def test_a_laser_that_was_left_shining_is_dark_and_follows_the_line_once_connected(bench):
    d = bench.laser()
    assert d.connected and not d.read_emission() and bench.port.light == 0
    assert str(bench.nm) in d.label and d.check() == "" and d.max_mw == 50
    d.set_power(20)
    d.set_emission(True)
    assert d.emission and d.read_emission() and bench.port.light == 0  # it waits for the line
    assert d.read_power() == pytest.approx(20, abs=0.05)
    bench.port.digital = 1
    assert bench.port.light == pytest.approx(20, abs=0.05)
    d.close()
    assert bench.port.light == 0 and bench.port.closed and not d.connected


def test_the_dark_comes_before_anything_else_is_set(bench):
    bench.laser()
    off = {"new": "stop", "old": "l0", "luxx": "?LOf", "stradus": "LE=0"}[bench.kind]
    before = bench.port.log[:bench.port.log.index(off)]
    assert all("?" in x or x in ("ECHO=0", "PROMPT=0") for x in before), before


def test_power_above_the_limit_is_refused_and_one_left_by_another_program_is_lowered(bench):
    d = bench.laser()
    with pytest.raises(ValueError):
        d.set_power(51)
    with pytest.raises(ValueError):
        d.set_power(float("nan"))
    d.set_emission(True)
    bench.port.digital = 1
    assert bench.port.light <= 50.05
    assert bench.laser(max_power_mw=500).max_mw == {"luxx": 80}.get(bench.kind, 100)  # that of the laser itself


def test_a_cable_at_the_wrong_input_is_found_and_the_laser_goes_off(bench):
    bench.change = {"digital": 1}
    d = bench.laser()
    d.set_power(20)
    with pytest.raises(RuntimeError, match="although the line of the board is low.*digital input"):
        d.set_emission(True)
    assert not d.emission and bench.port.light == 0 and not d.read_emission()


def test_a_start_that_fails_says_so_and_leaves_it_off(bench):
    bench.change = {"broken_start": True}
    d = bench.laser()
    with pytest.raises(RuntimeError, match="did not switch its emission on"):
        d.set_emission(True)
    assert not d.emission and not d.read_emission()


def test_a_laser_that_is_silent_is_not_taken_for_a_good_one(bench):
    d = bench.laser()
    bench.port.silent = True
    for ask in (d.check, d.read_emission, d.off, lambda: d.set_power(5) or d.set_emission(True)):
        with pytest.raises(RuntimeError, match="does not answer"):
            ask()


def test_another_wavelength_or_another_device_is_let_go(bench):
    with pytest.raises(RuntimeError, match="the settings say 640 nm"):
        bench.laser(wavelength_nm=640)
    assert bench.port.closed and all("?" in x or x in ("ECHO=0", "PROMPT=0") for x in bench.port.log)
    bench.change = {"silent": True}
    d = bench.laser(opened=False)
    with pytest.raises(RuntimeError):
        d.open()
    assert bench.port.closed and not d.connected
    with pytest.raises(RuntimeError, match="COM port"):
        bench.laser(com_port="")


def test_what_another_program_changed_is_set_right_before_the_light(bench):
    d = bench.laser()
    d.set_power(20)
    p = bench.port
    if bench.kind == "stradus":
        p.v["PUL"] = "0"  # after a loss of power
    elif bench.kind == "luxx":
        p.mode &= ~0x20
    elif bench.kind == "new":
        p.runmode = "ConstantPower"
    else:
        p.mode = "1"
    assert d.check()
    d.set_emission(True)
    assert d.check() == "" and p.light == 0


@pytest.mark.parametrize("kind, change, words", [
    ("new", {"locked": "0"}, "interlock"), ("new", {"fault": "1"}, "TemperatureFault"), ("new", {"key": "0"}, "key"),
    ("old", {"lock": "1"}, "interlock"), ("old", {"fault": "4"}, "constant power"),
    ("luxx", {"faults": 1 << 9}, "interlock open"), ("luxx", {"faults": 1 << 12}, "diode temperature"),
    ("stradus", {"v": {"IL": "0"}}, "interlock"), ("stradus", {"v": {"FC": "160"}}, "cooler off, diode temperature")])
def test_what_keeps_the_laser_from_being_used_is_said_and_no_start_is_tried(kind, change, words, monkeypatch, clock):
    b = one(kind, monkeypatch)
    b.change = change
    d = b.laser()
    assert re.search(words, d.check())
    with pytest.raises(RuntimeError, match=words):
        d.set_emission(True)
    assert not {"start", "@cob1", "?LOn", "LE=1"} & set(b.port.log)


@pytest.mark.parametrize("kind", KINDS)
def test_with_a_voltage_for_the_power_the_laser_is_set_to_the_highest_allowed(kind, monkeypatch, clock):
    b = one(kind, monkeypatch)
    with pytest.raises(RuntimeError, match="belong together"):
        b.laser(input="digital_analog")
    with pytest.raises(RuntimeError, match="belong together"):
        b.laser(power_control="analog")
    d = b.laser(input="digital_analog", power_control="analog")
    d.set_power(10)
    d.set_emission(True)
    assert d.power_mw == d.read_power() == 10 and d._set_to() == pytest.approx(50, abs=0.05) and b.port.light == 0


def test_an_older_cobolt_never_keeps_a_constant_power_above_the_one_asked_for(monkeypatch, clock):
    b = one("old", monkeypatch)
    d = b.laser()
    assert b.port.watts <= 0.05  # what it shines with once somebody turns its key
    d.set_power(5)
    assert b.port.watts == pytest.approx(0.005)
    b.port.forgets, seen = True, []  # it starts in constant power
    write = b.port.write
    b.port.write = lambda data: (write(data), seen.append(b.port.light))
    d.set_emission(True)
    assert max(seen) == pytest.approx(5) and seen[-1] == 0 and d.check() == ""


def test_an_older_dpl_is_refused_because_its_power_is_not_known(monkeypatch, clock):
    b = one("old", monkeypatch)
    b.change = {"model": "0532-06-91-0100-100"}
    with pytest.raises(RuntimeError, match="as a current in mA"):
        b.laser(wavelength_nm=532)
    assert b.port.log == ["glm?"]


def test_commands_to_a_cobolt_are_a_tenth_of_a_second_apart(monkeypatch, clock):
    b = one("new", monkeypatch)
    d, times = b.laser(), []
    write = b.port.write
    b.port.write = lambda data: times.append(clock[0]) or write(data)
    d.check()
    assert len(times) > 3 and all(y - x >= 0.0999 for x, y in zip(times, times[1:]))


def test_the_older_cobolt_behind_a_shutter_waits_too():
    from pyris.drivers.laser.cobolt import CoboltLaser
    assert CoboltLaser.GAP_S == Cobolt06.GAP_S


def test_a_luxx_without_a_digital_input_is_told_and_its_enable_input_works(monkeypatch, clock):
    b = one("luxx", monkeypatch)
    b.change = {"has_digital": False}
    with pytest.raises(RuntimeError, match="choose the enable input"):
        b.laser()
    d = b.laser(input="enable")
    assert not b.port.mode & 0x2000 and "Auto-start" in d.message
    d.set_power(40)
    d.set_emission(True)
    assert b.port.light == 0 and b.port.mode & 0x100  # its power is held
    b.port.enable = 1
    assert b.port.light == pytest.approx(40, abs=0.02)


def test_a_luxx_is_found_at_both_speeds(monkeypatch, clock):
    b = one("luxx", monkeypatch)
    b.change = {"speeds": (57600,)}
    assert b.laser().connected and b.port.baud == 57600


def test_the_stradus_waits_for_its_delay_and_takes_whole_milliwatts(monkeypatch, clock):
    b = one("stradus", monkeypatch)
    d = b.laser()
    with pytest.raises(ValueError, match="whole mW"):
        d.set_power(12.5)
    d.set_power(12)
    assert b.port.v["PP"] == "100"  # it takes the power only while its emission is on
    began = clock[0]
    d.set_emission(True)
    assert clock[0] - began > 5 and b.port.v["PP"] == "12" and b.port.light == 0 and b.port.v["DELAY"] == "1"
    d.set_power(30)
    assert b.port.v["PP"] == "30"


def test_the_time_for_the_start_covers_the_delay():
    assert StradusLaser.START_S > StradusLaser.DELAY_S  # the two-photon engine waits as long (_arm_opto)


@pytest.mark.parametrize("engine", ["widefield", "twophoton"])
@pytest.mark.parametrize("device, inputs", [("cobolt-06-mld", 1), ("omicron-luxx", 2), ("obis-473", 0)])
def test_the_inputs_of_the_chosen_laser_are_a_setting(engine, device, inputs):
    from PySide6 import QtWidgets

    from pyris.engine.config import complete, defaults
    from pyris.gui.settings_page import default_sections
    from pyris.gui.twophoton.settings import sections
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cfg = complete(copy.deepcopy(defaults(engine)))
    cfg["hardware"].update(laser=device, opto=True)
    fields = {f.path: f for s in (default_sections if engine == "widefield" else sections)(cfg) if isinstance(s[3], list) for f in s[3]}
    offered = [v for v, _ in fields[("laser", "input")].options] if ("laser", "input") in fields else []
    # a voltage for the power comes from the widefield board only
    assert offered == [i for i in ("digital", "digital_analog", "enable", "enable_analog")[:2 * inputs] if engine == "widefield" or "analog" not in i]
    assert ("laser", "wavelength_nm") in fields
