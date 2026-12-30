"""Coherent OBIS over its USB virtual COM port (SCPI commands).

Compared with Coherent's manual of the CellX, whose lasers take the same commands ("External Control Host Interface"); of the manual of the OBIS LX/LS only
parts could be read. With its handshake on, the laser answers each command with OK or ERR and a number.

The light comes about 5 s after the command for the emission, a rule for laser safety (SYST:CDRH, on when the laser is new). pyRIS leaves it as it is and
waits: SYST:STAT? says while it lasts."""

from __future__ import annotations

import threading
import time

from ...engine.config import plays_opto
from ...engine.device import Wire
from ...engine.laser import OPTO_FROM, Laser


class ObisLaser(Laser):
    """Coherent OBIS. CHECK on the rig: the laser should be in DIGITAL (or MIXED) mode."""

    driver, title = "obis", "Coherent OBIS"
    wiring = (OPTO_FROM, Wire("laser.com_port", "COM port of the opto laser", "com", needed=False, applies=plays_opto, hint="Empty: found by itself"),)
    label = "OBIS"
    DELAY_S = 6.0  # the light comes "five seconds or more" after its command
    START_S = 10.0
    DELAYED = 0x10  # in the status
    COMMANDS = {
        "identity": "*IDN?",
        "handshake_on": "SYST:COMM:HAND ON",
        "prompt_off": "SYST:COMM:PROM OFF",
        "emission_on": "SOUR:AM:STAT ON",
        "emission_off": "SOUR:AM:STAT OFF",
        "emission": "SOUR:AM:STAT?",
        "set_power": "SOUR:POW:LEV:IMM:AMPL {watts:.5f}",
        "power": "SOUR:POW:LEV?",
        "mode": "SOUR:AM:SOUR?",
        "digital": "SOUR:AM:EXT DIG",
        "constant": "SOUR:AM:INT CWP",
        "max_power": "SOUR:POW:LIM:HIGH?",
        "least_power": "SOUR:POW:LIM:LOW?",
        "setpoint": "SOUR:POW:LEV:IMM:AMPL?",
        "interlock": "SYST:LOCK?",
        "fault": "SYST:FAUL?",
        "auto_start": "SYST:AUT?",
        "status": "SYST:STAT?",
    }
    # light comes out only while the TTL line is high (OBIS manual 9.5.1): current or power controlled
    MODE, MODES, MODE_NAME = "digital", ("DIGITAL", "DIGSO"), "Digital"

    def __init__(self, cfg: dict):
        super().__init__(cfg)
        self.port = None
        self._asked = float("-inf")  # when the emission was switched on
        self._lock = threading.RLock()  # one command on the cable at a time

    def open(self) -> None:
        import serial
        name = str(self.cfg.get("com_port", "")).strip()
        if not name:
            name = self._find_port()
        self.port = serial.Serial(name, 115200, timeout=0.5)
        ident = self._query(self.COMMANDS["identity"])
        if "OBIS" not in ident.upper():
            self.port.close()
            raise RuntimeError(f"The device on {name} is not an OBIS ({ident!r}).")
        try:
            self.check_identity(ident)
        except RuntimeError:
            self.port.close()
            raise
        self._write(self.COMMANDS["handshake_on"])
        time.sleep(0.2)
        self.port.reset_input_buffer()
        self._write(self.COMMANDS["prompt_off"])  # "> " after each answer, if another program has switched it on. Not every laser may know this command
        time.sleep(0.2)
        self.port.reset_input_buffer()
        self.label = ident.strip()
        try:
            self.max_mw = min(self._max_mw, 1000 * float(self._query(self.COMMANDS["max_power"])))
        except ValueError:
            pass
        self._command(self.COMMANDS["emission_off"])
        self._command(self.COMMANDS[self.MODE])
        try:  # a power set by another program must not stay above the limit
            if self.read_power() > self.max_mw + 1e-3:
                self._command(self.COMMANDS["set_power"].format(watts=self.max_mw / 1000.0))
        except ValueError:
            pass
        if self._query(self.COMMANDS["auto_start"]).upper() == "ON":
            self.message = "Auto-start is on: the laser emits by itself when it is switched on, without pyRIS."
        self.connected = True

    @staticmethod
    def _find_port() -> str:
        """Without laser.com_port: the port whose USB description names the laser. Other ports are not opened,
        they may belong to other devices. CHECK on the rig what an OBIS calls itself there."""
        from serial.tools import list_ports
        found = [p.device for p in list_ports.comports()
                 if any(w in f"{p.description} {p.manufacturer} {p.product}".lower() for w in ("obis", "coherent"))]
        if len(found) != 1:
            raise RuntimeError(("no COM port names an OBIS" if not found else f"more than one laser: {', '.join(found)}")
                               + ". Enter its port in laser.com_port.")
        return found[0]

    def close(self) -> None:
        try:
            super().close()
        finally:
            if self.port is not None:
                self.port.close()
                self.port = None

    def off(self) -> None:
        """The laser itself has to say that its emission is off. CHECK on the rig: the answer is OFF."""
        super().off()
        answer = self._query(self.COMMANDS["emission"])
        if answer.upper() != "OFF":
            raise RuntimeError(f"asked for its emission it said {answer!r}")

    def _write(self, text: str) -> None:
        self.port.write((text + "\r\n").encode("ascii"))

    def _query(self, text: str) -> str:
        with self._lock:
            self.port.reset_input_buffer()
            self._write(text)
            answer = ""
            for _ in range(5):
                line = self.port.readline().decode("ascii", errors="replace").strip()
                if not line or line.upper() == "OK":
                    break
                if not answer:
                    answer = line
            return answer

    # CHECK on the rig: what SYST:LOCK? says on a laser without OBIS Remote, and the name of the mode
    def check(self) -> str:
        mode, interlock, fault = (self._query(self.COMMANDS[k]) for k in ("mode", "interlock", "fault"))
        if not mode:
            raise RuntimeError("the laser does not answer")
        if mode.upper() not in self.MODES:
            return f"The laser is in {mode} mode, not {self.MODE_NAME}."
        if interlock.upper() != "ON":
            return "The interlock of the laser is open."
        try:
            fault = "" if int(fault, 16) == 0 else f"code {fault}"  # a hexadecimal number
        except ValueError:
            pass  # not a number: counts as a fault as it is
        return f"The laser reports a fault ({fault})." if fault else ""

    def read_power(self) -> float:
        return 1000 * float(self._query(self.COMMANDS["setpoint"]))

    def read_emission(self) -> bool:
        """True once its TTL line gives light."""
        return self._query(self.COMMANDS["emission"]).upper() == "ON" and not self._delayed()

    def _delayed(self) -> bool:
        """The light does not come yet, although the emission is on."""
        status = self._query(self.COMMANDS["status"])
        try:
            return bool(int(status, 16) & self.DELAYED)
        except ValueError:  # it does not tell
            return time.monotonic() < self._asked + self.DELAY_S

    def wait_for_light(self, lead_s: float = 0.0) -> None:
        while not self.read_emission():
            left = self._asked + self.START_S - time.monotonic()
            if left <= 0:
                raise RuntimeError("the laser does not say that its emission is on")
            if lead_s >= left:
                return
            time.sleep(0.1)

    def _command(self, text: str) -> None:
        with self._lock:
            self.port.reset_input_buffer()  # nothing late from before counts as the answer
            self._write(text)
            line = self.port.readline().decode("ascii", errors="replace").strip()
        if not line:
            raise RuntimeError(f"the laser does not answer {text!r}. Is it on, and its cable in?")
        if line.upper() != "OK":
            raise RuntimeError(f"OBIS refused {text!r}: {line}")

    def set_power(self, mw: float) -> None:
        self.check_power(mw)
        self._command(self.COMMANDS["set_power"].format(watts=mw / 1000.0))
        self.power_mw = float(mw)

    def set_emission(self, on: bool) -> None:
        if self.port is None:
            return
        if on and not self.emission:
            self._asked = time.monotonic()
        self._command(self.COMMANDS["emission_on" if on else "emission_off"])
        self.emission = bool(on)
