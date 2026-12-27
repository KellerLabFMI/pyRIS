"""Simulated light modulator. It looks into the pattern that it gets, as the light would."""

import time

from ...engine.twophoton.slm import Slm


class SimulatedSlm(Slm):
    driver, title, simulated = "simulated", "Simulated light modulator", True
    WRITE_S = 0.01
    written = None

    def open(self):
        self._sim_open("slm")
        self.ready()
        self.label = f"simulated light modulator, {self.size[0]} x {self.size[1]} pixels"

    def _write(self, levels):
        time.sleep(self.WRITE_S + (float(self.cfg["simulation"]["slm_late_s"]) if self.written is not None else 0.0))
        self.written = levels
