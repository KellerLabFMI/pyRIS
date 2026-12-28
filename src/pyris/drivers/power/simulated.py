"""Simulated power control, as slow as a rotation stage."""

import time

from ...engine.follows import MEASURED
from ...engine.twophoton.devices import Power


class SimulatedPower(Power):
    driver, title, simulated = "simulated", "Simulated power control", True
    position_is = MEASURED
    with_mirrors = True
    _there = turned = 0.0

    def open(self):
        self._sim_open("power")
        self.label = "simulated rotation stage"
        self.set_percent(0.0)

    def _write(self, fraction):
        far = abs(self.phase(fraction) - self.phase(self.percent / 100)) * 45  # degrees
        self._there = time.monotonic() + far / 200 / float(self.cfg["simulation"].get("speed", 1))
        self._tell(power=100 * fraction)

    def arrived(self):
        return time.monotonic() >= self._there and self.off() <= 0.2

    def off(self):
        return abs(self.turned)  # degrees that something else has turned it
