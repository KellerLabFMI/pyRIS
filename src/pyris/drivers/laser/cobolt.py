"""Cobolt laser over a COM port. Commands: Cobolt's own Python package (github.com/cobolt-lasers/pycobolt); the power goes to it in watts, as
in 561LaserPower.vi of the lab.

Only power and emission are set here. The board's laser line opens a shutter in the beam (laser.switched_by in devices/), so the laser stays on
behind it, and the times of the shutter have to be measured.

Not yet run with a laser. CHECK there: its start (`@cob1`) can take minutes until there is light, and needs the key.
"""

from __future__ import annotations

from ...engine.config import plays_opto
from ...engine.device import Wire
from ...engine.laser import OPTO_FROM, Laser


class CoboltLaser(Laser):
    driver, title = "cobolt", "Cobolt"
    wiring = (OPTO_FROM, Wire("laser.com_port", "COM port of the opto laser", "com", applies=plays_opto),
              Wire("laser.shutter_open_ms", "Opening time of its shutter (ms)", "number", applies=plays_opto, hint="From the edge of the TTL until the light is full"),
              Wire("laser.shutter_close_ms", "Closing time of its shutter (ms)", "number", applies=plays_opto, hint="From the edge of the TTL until the light is gone"))
    label = "Cobolt"
    port = None

    def open(self) -> None:
        import serial
        name = str(self.cfg.get("com_port", "")).strip()
        if not name:
            raise RuntimeError("the COM port of the Cobolt laser is not entered (laser.com_port).")
        self.port = serial.Serial(name, 115200, timeout=1, write_timeout=1)
        try:
            model, number = self._ask("glm?"), self._ask("sn?")
            known = [x for x in (model, number) if x and "error" not in x.lower()]
            if not known:
                raise RuntimeError(f"The device on {name} is not a Cobolt laser ({model or number!r}).")
            self.label = f"Cobolt {' '.join(known)}"
            self.check_identity(self.label)
            super().off()
        except Exception:
            self.port.close()
            self.port = None
            raise
        self.connected = True

    def close(self) -> None:
        try:
            super().close()
        finally:
            if self.port is not None:
                self.port.close()
                self.port = None

    def _ask(self, text: str) -> str:
        self.port.reset_input_buffer()
        self.port.write((text + "\r").encode("ascii"))
        return self.port.readline().decode("ascii", errors="replace").strip()

    def _command(self, text: str) -> None:
        if (answer := self._ask(text)).upper() != "OK":
            raise RuntimeError(f"the Cobolt laser answered {answer!r} to {text!r}")

    def off(self) -> None:
        super().off()
        if (answer := self._ask("l?")) != "0":
            raise RuntimeError(f"asked for its emission it said {answer!r}")

    def set_power(self, mw: float) -> None:
        self.check_power(mw)
        self._command(f"p {mw / 1000:.5f}")
        answer = self._ask("p?")
        try:
            ok = abs(1000 * float(answer) - mw) <= max(0.1, 0.01 * mw)
        except ValueError:
            ok = False
        if not ok:
            raise RuntimeError(f"the Cobolt laser was set to {mw:g} mW and says {answer!r} W")
        self.power_mw = float(mw)

    def set_emission(self, on: bool) -> None:
        if self.port is None:
            return
        self._command("@cob1" if on else "l0")
        self.emission = bool(on)
