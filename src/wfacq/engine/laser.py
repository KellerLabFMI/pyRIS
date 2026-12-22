"""Opto laser control (slow path). The light itself is switched by the board's TTL line,
so the laser must be in a digital modulation mode; this module only sets power and
emission, and reads the state.

  ObisLaser      Coherent OBIS over its USB virtual COM port (SCPI commands)
  GateOnly       any laser whose power is set by hand; only the TTL is used
  SimulatedLaser for testing

Safety: power above laser.max_power_mw (config) is refused, never clipped.
Emission is switched off when the program closes.
"""

from __future__ import annotations

import time

from .config import has_opto


class Laser:
    label = "laser"

    def __init__(self, cfg: dict):
        self.cfg = cfg["laser"]
        self.max_mw = float(self.cfg["max_power_mw"])
        self.connected = False
        self.emission = False
        self.power_mw = 0.0
        self.message = ""

    def open(self) -> None:
        self.connected = True

    def close(self) -> None:
        try:
            if self.connected:
                self.set_emission(False)
        finally:
            self.connected = False

    def check_power(self, mw: float) -> None:
        if mw < 0 or mw > self.max_mw:
            raise ValueError(f"{mw} mW is outside 0..{self.max_mw} mW (laser.max_power_mw in the config).")

    def set_power(self, mw: float) -> None:
        self.check_power(mw)
        self.power_mw = float(mw)

    def set_emission(self, on: bool) -> None:
        self.emission = bool(on)

    def status(self) -> dict:
        return {"label": self.label, "connected": self.connected, "emission": self.emission,
                "power_mw": self.power_mw, "max_mw": self.max_mw, "message": self.message}


class SimulatedLaser(Laser):
    label = "simulated laser"


class GateOnly(Laser):
    label = "TTL only (power set on the laser)"

    def set_power(self, mw: float) -> None:
        self.check_power(mw)
        self.power_mw = float(mw)
        self.message = "Set this power on the laser by hand."

    def set_emission(self, on: bool) -> None:
        self.emission = bool(on)


class ObisLaser(Laser):
    """Coherent OBIS. CHECK on the rig: the laser should be in DIGITAL (or MIXED) mode."""

    label = "OBIS"
    COMMANDS = {
        "identity": "*IDN?",
        "handshake_on": "SYST:COMM:HAND ON",
        "emission_on": "SOUR:AM:STAT ON",
        "emission_off": "SOUR:AM:STAT OFF",
        "set_power": "SOUR:POW:LEV:IMM:AMPL {watts:.5f}",
        "power": "SOUR:POW:LEV?",
        "mode": "SOUR:AM:SOUR?",
        "digital": "SOUR:AM:EXT DIG",
        "max_power": "SOUR:POW:LIM:HIGH?",
    }

    def __init__(self, cfg: dict):
        super().__init__(cfg)
        self.port = None

    def open(self) -> None:
        import serial
        name = str(self.cfg.get("com_port", "")).strip()
        if not name:
            raise ValueError("No COM port is set for the laser (laser.com_port).")
        self.port = serial.Serial(name, 115200, timeout=0.5)
        ident = self._query(self.COMMANDS["identity"])
        if "OBIS" not in ident.upper():
            self.port.close()
            raise RuntimeError(f"The device on {name} is not an OBIS ({ident!r}).")
        self._write(self.COMMANDS["handshake_on"])
        time.sleep(0.2)
        self.port.reset_input_buffer()
        self.label = ident.strip()
        try:
            self.max_mw = min(self.max_mw, 1000 * float(self._query(self.COMMANDS["max_power"])))
        except ValueError:
            pass
        self._command(self.COMMANDS["emission_off"])
        self._command(self.COMMANDS["digital"])
        self.connected = True

    def close(self) -> None:
        try:
            super().close()
        finally:
            if self.port is not None:
                self.port.close()
                self.port = None

    def _write(self, text: str) -> None:
        self.port.write((text + "\r\n").encode("ascii"))

    def _query(self, text: str) -> str:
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

    def _command(self, text: str) -> None:
        self._write(text)
        line = self.port.readline().decode("ascii", errors="replace").strip()
        if line.upper().startswith("ERR"):
            raise RuntimeError(f"OBIS refused {text!r}: {line}")

    def set_power(self, mw: float) -> None:
        self.check_power(mw)
        self._command(self.COMMANDS["set_power"].format(watts=mw / 1000.0))
        self.power_mw = float(mw)

    def set_emission(self, on: bool) -> None:
        if self.port is None:
            return
        self._command(self.COMMANDS["emission_on" if on else "emission_off"])
        self.emission = bool(on)


class NoLaser(Laser):
    """A rig without opto stimulation: never connected, cannot be switched on."""

    label = "none"

    def open(self) -> None:
        pass

    def set_power(self, mw: float) -> None:
        raise RuntimeError("This rig has no opto stimulation (Settings, General).")

    def set_emission(self, on: bool) -> None:
        if on:
            raise RuntimeError("This rig has no opto stimulation (Settings, General).")


def create_laser(cfg: dict) -> Laser:
    if not has_opto(cfg):
        return NoLaser(cfg)
    kind = cfg["hardware"]["laser"]
    if kind == "obis":
        return ObisLaser(cfg)
    if kind == "gate_only":
        return GateOnly(cfg)
    return SimulatedLaser(cfg)
