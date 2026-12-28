"""The power of an Omicron LuxX, LuxX+ or PhoxX as laser power control (../steady_laser.py). Commands and operating mode are those of ../laser/omicron.py: power held, digital
and analog input off, which its adapter for Micro-Manager calls CW.

Its enable input still counts: there is light only while that is high, or not connected, as its manual says for the model. Not yet run with a laser."""

from ..laser import omicron as laser
from ..steady_laser import NOTE, STEADY, SteadyLaser


class _Steady(laser.OmicronLaser):
    INPUTS = (STEADY,)

    def _least(self):
        return 0.0


class OmicronPower(SteadyLaser):
    driver, title = "omicron", "Power of an Omicron LuxX, over its cable"
    laser_class = _Steady
    note = f"{NOTE} If there is no light, look at its enable input: some models need 5 V there."
