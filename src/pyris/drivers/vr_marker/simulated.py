"""Simulated marker outputs: they remember what they were set to."""

from __future__ import annotations

from ...engine.vr.device import Marker


class SimulatedMarker(Marker):
    driver, title, simulated = "simulated", "Simulated board", True

    def open(self) -> str:
        self.volts = [0.0] * len(self.lines)
        return self.label

    def write(self, volts: list[float]) -> None:
        self.volts = list(volts)

    def close(self) -> None:
        self.volts = [0.0] * len(self.lines)
