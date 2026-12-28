"""The driver of the Coherent OBIS, with a stand-in for its serial port that answers as the operator's manual says: `OK` after a command, the value and then
`OK` after a question, `ERR` and a number for what it refuses. What a real laser says can only be seen on the setup."""

import types

import pytest

from pyris.drivers.laser.obis import ObisLaser


class Obis:
    """The laser at the other end of the cable. Its commands are those of the manual, in full."""

    def __init__(self, port="COM7", baudrate=0, timeout=None):
        assert timeout, "a laser that does not answer must not stop the program"
        self.handshake, self.out, self.log, self.closed = False, [], [], False
        self.mode, self.emission, self.watts, self.fault, self.lock, self.auto, self.identity = "CWP", "ON", 0.15, "00000000", "ON", "OFF", "Coherent, Inc - OBIS 637nm 140mW C - V1.0.1"
        self.silent, self.status, self.knows_status = False, 0, True

    def reset_input_buffer(self):
        self.out.clear()

    def write(self, data):
        if self.silent:
            return
        text = data.decode("ascii")
        assert text.endswith("\r\n")
        name, _, value = text.strip().partition(" ")
        self.log.append(text.strip())
        questions = {"*IDN?": self.identity, "SOUR:AM:STAT?": self.emission, "SOUR:POW:LEV:IMM:AMPL?": f"{self.watts:.5f}", "SOUR:AM:SOUR?": self.mode,
                     **({"SYST:STAT?": f"{self.status:08X}"} if self.knows_status else {}), "SOUR:POW:LIM:HIGH?": "0.14000", "SYST:LOCK?": self.lock, "SYST:FAUL?": self.fault, "SYST:AUT?": self.auto}
        if name in questions:
            self.out.append(questions[name])
        elif name == "SYST:COMM:HAND":
            self.handshake = value == "ON"
        elif name == "SYST:COMM:PROM":
            assert value == "OFF"
        elif name == "SOUR:AM:STAT":
            self.emission = value
        elif name == "SOUR:AM:EXT":
            self.mode = {"DIG": "DIGITAL"}[value]
        elif name == "SOUR:POW:LEV:IMM:AMPL" and float(value) <= 0.14:
            self.watts = float(value)
        else:
            self.out.append("ERR-220")  # invalid parameter
            return
        if self.handshake:
            self.out.append("OK")

    def readline(self):
        return (self.out.pop(0) + "\r\n").encode() if self.out else b""

    def close(self):
        self.closed = True


@pytest.fixture
def obis(monkeypatch):
    import serial
    made = types.SimpleNamespace(change={}, port=None)

    def port(*args, **kwargs):
        made.port = Obis(*args, **kwargs)
        vars(made.port).update(made.change)
        return made.port
    monkeypatch.setattr(serial, "Serial", port)
    monkeypatch.setattr("pyris.drivers.laser.obis.time.sleep", lambda s: None)
    return made


def laser(**cfg):
    return ObisLaser({"laser": {"com_port": "COM7", "max_power_mw": 100, **cfg}})


def test_a_laser_that_was_left_on_is_dark_and_waits_for_the_ttl_line_once_connected(obis):
    d = laser()
    d.open()
    p = obis.port
    assert d.connected and p.emission == "OFF" and p.mode == "DIGITAL" and d.check() == ""
    assert d.max_mw == 100 and p.watts == 0.1  # 150 mW were left by another program
    assert p.log.index("SOUR:AM:STAT OFF") < p.log.index("SOUR:AM:EXT DIG")
    d.set_power(42.5)
    d.set_emission(True)
    assert p.watts == 0.0425 and d.read_power() == 42.5 and d.read_emission()
    d.off()
    assert p.emission == "OFF" and not d.read_emission()
    d.close()
    assert p.closed


def test_the_limit_of_the_laser_itself_counts_if_it_is_lower(obis):
    d = laser(max_power_mw=500)
    d.open()
    assert d.max_mw == pytest.approx(140)
    with pytest.raises(ValueError):
        d.set_power(141)
    d.max_mw = 1000  # if that were not known: what the laser refuses is an error, and the power is not taken for set
    before = d.power_mw
    with pytest.raises(RuntimeError, match="refused.*ERR"):
        d.set_power(300)
    assert d.power_mw == before


@pytest.mark.parametrize("change, words", [({"mode": "CWP"}, "CWP mode, not Digital"), ({"lock": "OFF"}, "interlock"), ({"fault": "00000008"}, "fault .code 00000008"),
                                           ({"fault": "ERR-100"}, "fault")])
def test_what_keeps_the_laser_from_being_used_is_said(obis, change, words):
    import re
    d = laser()
    d.open()
    vars(obis.port).update(change)
    assert re.search(words, d.check())


def test_a_laser_that_is_silent_is_not_taken_for_a_good_one(obis):
    d = laser()
    d.open()
    obis.port.silent = True
    with pytest.raises(RuntimeError, match="does not answer"):
        d.check()
    with pytest.raises(ValueError):
        d.read_power()
    assert d.read_emission() is False
    with pytest.raises(RuntimeError, match="does not answer"):
        d.off()


def test_another_device_on_the_port_is_left_alone(obis):
    obis.change = {"identity": "THORLABS PM100D"}
    d = laser()
    with pytest.raises(RuntimeError, match="not an OBIS"):
        d.open()
    assert obis.port.closed and obis.port.log == ["*IDN?"] and not d.connected


def test_light_without_the_program_is_told(obis):
    obis.change = {"auto": "ON"}
    d = laser()
    d.open()
    assert "Auto-start" in d.message


def test_the_port_is_found_only_if_one_device_names_an_obis(obis, monkeypatch):
    from serial.tools import list_ports

    def ports(*descriptions):
        monkeypatch.setattr(list_ports, "comports", lambda: [types.SimpleNamespace(device=f"COM{k}", description=t, manufacturer=None, product=None)
                                                             for k, t in enumerate(descriptions, 1)])
    ports("USB Serial Port", "Coherent OBIS Device")
    assert ObisLaser._find_port() == "COM2"
    ports("USB Serial Port")
    with pytest.raises(RuntimeError, match="no COM port"):
        ObisLaser._find_port()
    ports("Coherent OBIS Device", "Coherent OBIS Device")
    with pytest.raises(RuntimeError, match="more than one"):
        ObisLaser._find_port()


def test_a_command_without_an_answer_is_not_taken_for_done(obis):
    d = laser()
    d.open()
    d.set_power(40)
    obis.port.silent = True  # its cable is out, or its key is off
    with pytest.raises(RuntimeError, match="does not answer"):
        d.set_power(80)
    assert d.power_mw == 40
    with pytest.raises(RuntimeError, match="does not answer"):
        d.set_emission(True)
    assert not d.emission


@pytest.mark.parametrize("knows", [True, False])
def test_the_light_comes_some_seconds_after_the_command(obis, monkeypatch, knows):
    """5 s, a rule for laser safety: pulses before that would be dark."""
    now = [100.0]

    def sleep(s):
        now[0] += s
        if now[0] > 105.0:
            obis.port.status = 0x02
    monkeypatch.setattr("pyris.drivers.laser.obis.time.monotonic", lambda: now[0])
    d = laser()
    d.open()
    monkeypatch.setattr("pyris.drivers.laser.obis.time.sleep", sleep)
    obis.port.status, obis.port.knows_status = 0x12, knows
    d.set_emission(True)
    assert d.emission and not d.read_emission()  # the fiber engine waits for this
    d.wait_for_light(60.0)
    assert now[0] == 100.0  # the first pulse comes long after it
    d.wait_for_light()
    assert 105.0 <= now[0] < 106.5 and d.read_emission()
    d.set_emission(True)  # is on
    d.wait_for_light()
    assert now[0] < 106.5
    obis.port.emission = "OFF"
    with pytest.raises(RuntimeError, match="does not say"):
        d.wait_for_light()
