"""The power of a Cobolt 06 laser with 12 V as laser power control (../steady_laser.py). Its commands are those of ../laser/cobolt_06.py; those of the constant power
(laser:runmode, laser:cp:power:setpoint) as in Cobolt's own adapter for Micro-Manager (CoboltOfficial).

A laser with 5 V is refused: its start gives constant light of up to its full power, and its manual does not say that a lower power set before is kept.

Not yet run with a laser. CHECK there: that it starts with the power that was set, and how long it takes."""

from ..laser import cobolt_06 as laser
from ..steady_laser import NOTE, STEADY, SteadyLaser


class _Steady(laser.Cobolt06):
    INPUTS = (STEADY,)

    def _hello(self):
        name = super()._hello()
        if not self.new:
            raise RuntimeError(f"{name} is a laser with 5 V: it starts with constant light of up to its full power. Use it with a modulator in its beam")
        return name

    def _set_input(self, chosen):
        self._do("laser:runmode ConstantPower")

    def _wrong_input(self, chosen):
        mode = self._ask("laser:runmode?")
        return "" if mode.replace(" ", "").lower() == "constantpower" else f"The laser does not hold a constant power (it says {mode!r})."

    def _write_power(self, mw):
        self._do(f"laser:cp:power:setpoint {mw:.3f}")

    def _set_to(self):
        return self._number(self._ask("laser:cp:power:setpoint?"), "power")

    def _least(self):
        return 0.0


class CoboltPower(SteadyLaser):
    driver, title = "cobolt_06", "Power of a Cobolt 06 (12 V), over its cable"
    laser_class = _Steady
    note = f"{NOTE} Its key has to be turned after each power-up, while the beam is blocked."
