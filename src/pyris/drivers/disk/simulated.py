"""Simulated disk unit. Its motor needs a moment for another speed."""

import time

from ...engine.confocal.device import Disk
from ...engine.follows import MEASURED


class SimulatedDisk(Disk):
    driver, title, simulated = "simulated", "Simulated disk unit", True
    position_is = MEASURED
    can = ("speed", "spin", "shutter", "in_beam")
    GAINS = 8000.0  # rpm per second

    def open(self):
        self._sim_open("disk")
        self.label = "simulated disk unit"
        self.d["min_rpm"], self.d["max_rpm"] = self.d["min_rpm"] or 1500, self.d["max_rpm"] or 10000
        self.d["images_per_turn"] = self.d["images_per_turn"] or 12
        self.parts = {"emission": 6, "dichroic": 3}
        self.at, self.wanted, self.turning, self.now, self.since = dict.fromkeys(self.parts, 1), self.highest, False, 0.0, time.monotonic()
        self.shutter, self.beam = False, True

    def _go_on(self):
        t, to = time.monotonic(), self.wanted if self.turning else 0.0
        step, self.since = self.GAINS * (t - self.since), t
        self.now = to if abs(to - self.now) <= step else self.now + (step if to > self.now else -step)

    def _speed(self, rpm):
        self._go_on()
        self.wanted = rpm

    def _spin(self, on):
        self._go_on()
        self.turning = on

    def _shutter(self, is_open):
        self.shutter = is_open

    def _in_beam(self, on):
        self.beam = on

    def _part(self, name, position):
        self.at[name] = position

    def status(self):
        self._go_on()
        return {"rpm": round(self.now), "wanted": self.wanted, "spinning": self.now > 0, "shutter": self.shutter, "in_beam": self.beam, "parts": dict(self.at)}
