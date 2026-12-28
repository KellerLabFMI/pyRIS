"""The power of a Coherent OBIS as laser power control (../steady_laser.py). Its commands are those of ../laser/obis.py; constant power (CWP) and the lowest power as
in the adapters of Micro-Manager (CoherentScientificRemote, CoherentOBIS).

Not yet run with a laser. CHECK there: that SOUR:AM:SOUR? says CWP, and what SOUR:POW:LEV? says while the emission is off."""

import re

from ..laser import obis as laser
from ..steady_laser import SteadyLaser


class _Steady(laser.ObisLaser):
    MODE, MODES, MODE_NAME = "constant", ("CWP",), "constant power"

    def check_identity(self, name):
        super().check_identity(name)
        said, wanted = re.search(r"(\d{3,4})\s*nm", name), float(self.cfg["wavelength_nm"])
        if said and abs(float(said[1]) - wanted) > 6:
            raise RuntimeError(f"the laser says {said[1]} nm, the settings say {wanted:g} nm (imaging_laser.fixed_nm)")

    def _ready(self, chosen):
        if self._query(self.COMMANDS["mode"]).upper() not in self.MODES:
            self._command(self.COMMANDS[self.MODE])

    def _wrong(self):
        return self.check()

    def _hold(self, mw):
        self.set_power(mw)
        if abs((said := self.read_power()) - mw) > max(0.1, 0.01 * mw):
            raise RuntimeError(f"the laser was set to {mw:g} mW and says {said:g} mW")

    def _start(self):
        self.set_emission(True)

    def _is_on(self):
        answer = self._query(self.COMMANDS["emission"]).upper()
        if answer not in ("ON", "OFF"):
            raise RuntimeError(f"asked for its emission the laser said {answer!r}")
        return answer == "ON" and not self._delayed()

    def _why_not_on(self):
        return f". {why}" if (why := self.check()) else ""

    def _measured(self):
        return 1000 * float(self._query(self.COMMANDS["power"]))

    def _least(self):
        try:
            return 1000 * float(self._query(self.COMMANDS["least_power"]))
        except ValueError:  # it does not know the question. It then refuses what is too little
            return 0.0


class ObisPower(SteadyLaser):
    driver, title = "obis", "Power of a Coherent OBIS, over its cable"
    laser_class = _Steady
