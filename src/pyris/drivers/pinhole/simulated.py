"""Simulated pinhole wheel, or pinhole that is changed by hand."""

from ...engine.confocal.pinhole import OUT, Pinhole
from ...engine.follows import MEASURED
from .. import named


class SimulatedPinhole(Pinhole):
    driver, title, simulated = "simulated", "Simulated pinhole wheel", True
    position_is = MEASURED
    at = 0

    def open(self):
        self._sim_open("pinhole")
        self.d["sizes_um"] = self.d["sizes_um"] or [25, 50, 100, 200]
        self.label = "simulated pinhole wheel"

    @property
    def sizes(self):
        given = super().sizes
        by_hand = named(self.cfg, "pinhole").driver == "by_hand"
        return [*given, OUT] if by_hand and OUT not in given else given  # as by_hand.py

    def _choose(self, k):
        self.at = k

    def position(self):
        return self.at
