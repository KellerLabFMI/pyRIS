"""Simulated power meter with its sensor under the objective."""

import random

from ...engine.twophoton.devices import WORLD, PowerMeter


class SimulatedPowerMeter(PowerMeter):
    driver, title, simulated = "simulated", "Simulated power meter", True
    nm = 930.0

    def open(self):
        self._sim_open("power_meter")
        self.label = "simulated power meter"
        self.max_mw, self.nm_range = 500.0, (190.0, 20000.0)  # as a thermal sensor

    def set_wavelength(self, nm):
        self.nm = float(nm)

    def read_mw(self):
        w = dict(zip(WORLD, self.world)) if self.world is not None else dict.fromkeys(WORLD, 0.0)
        s = self.cfg["simulation"]
        light = 0.0
        if w["shutter"] and w["beam"]:
            full = float(s["mw_at_full"]) * max(0.1, 1 - ((w["nm"] - 930) / 400) ** 2)
            light = full * (0.002 + 0.998 * w["power"] / 100)
        return float(s["room_light_mw"]) + light * random.gauss(1, 0.004)
