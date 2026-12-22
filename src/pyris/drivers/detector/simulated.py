"""Simulated PMTs."""

from ...engine.twophoton.devices import Detector


class SimulatedDetector(Detector):
    driver, title, simulated = "simulated", "Simulated PMTs", True

    def open(self):
        self._sim_open("detector")
        self.label = "simulated PMTs"
        for k in range(len(self.d)):
            self._write_on(k, False)

    def _write_gain(self, k, percent):
        if k < 2:
            self._tell(**{f"gain{k}": percent})

    def _write_on(self, k, on):
        if k < 2:
            self._tell(**{f"on{k}": on})
