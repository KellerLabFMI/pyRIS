"""Simulated PMTs."""

from ...engine.twophoton.devices import Detector
from .. import named


class SimulatedDetector(Detector):
    driver, title, simulated = "simulated", "Simulated PMTs", True

    def open(self):
        self._sim_open("detector")
        self.by_hand = named(self.cfg, "detector").by_hand
        self.label = "simulated detectors that are set by hand" if self.by_hand else "simulated PMTs"
        if self.by_hand:
            self.gain, self.on = [], []
            for k in range(len(self.d)):  # somebody has switched them on
                self._write_gain(k, 50.0)
                self._write_on(k, True)
            return
        for k in range(len(self.d)):
            self._write_on(k, False)

    def _write_gain(self, k, percent):
        if k < 2:
            self._tell(**{f"gain{k}": percent})

    def _write_on(self, k, on):
        if k < 2:
            self._tell(**{f"on{k}": on})
