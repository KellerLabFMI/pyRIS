"""The attenuator inside a Light Conversion CRONUS-3P as laser power control, over the web service of its program Light Composer (see
imaging_laser/cronus_3p.py, whose address, serial number and output it takes). For lasers that have one ("Power control" in the data sheet).

What is set is its transmission in %. A motor moves it, so it is as slow as a half-wave plate: it cannot be dark while the mirrors turn round.

Not yet run with a laser. CHECK there: that 0 % is no light, and how long a change takes.
"""

from ...engine.device import Wire
from ...engine.follows import UNKNOWN
from ...engine.twophoton.devices import Power
from ..imaging_laser.cronus_3p import LightComposer

NEAR = 0.2  # %: the maker's package takes 0.1


class CronusAttenuator(Power):
    driver, title = "cronus_3p", "Attenuator in the CRONUS-3P"
    position_is = UNKNOWN
    wiring = (Wire("imaging_laser.serial", "Serial number of the laser", "serial", hint="As Light Composer shows it"),)
    service, target = None, 0.0

    def open(self):
        laser = self.cfg["imaging_laser"]
        self.need(laser, "imaging_laser", "serial")
        self.service, self.beam = LightComposer(laser.get("address"), laser["serial"]), f"Ch{int(laser.get('channel') or 1)}"
        self.service.number(f"{self.beam}/ActualAttenuatorPercentage")  # refuses a laser without one
        self.label = f"attenuator in the CRONUS-3P {laser['serial']}"
        self.connected = True
        self.set_percent(0.0)

    def _write(self, fraction):
        self.target = round(100 * fraction, 3)
        self.service.ask("PUT", f"{self.beam}/TargetAttenuatorPercentage", {"AttenuatorPercentage": self.target})

    def arrived(self):
        return self.off() <= NEAR

    def off(self):
        return abs(self.service.number(f"{self.beam}/ActualAttenuatorPercentage") - self.target)
