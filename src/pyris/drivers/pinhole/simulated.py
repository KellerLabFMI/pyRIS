"""Simulated pinhole wheel."""

from ...engine.confocal.pinhole import Pinhole
from ...engine.follows import MEASURED


class SimulatedPinhole(Pinhole):
    driver, title, simulated = "simulated", "Simulated pinhole wheel", True
    position_is = MEASURED
    at = 0

    def open(self):
        self._sim_open("pinhole")
        self.d["sizes_um"] = self.d["sizes_um"] or [25, 50, 100, 200]
        self.label = "simulated pinhole wheel"

    def _choose(self, k):
        self.at = k

    def position(self):
        return self.at
