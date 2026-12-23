"""Simulated LED source."""

from ...engine.led import LedSource


class SimulatedLed(LedSource):
    driver, title, simulated = "simulated", "Simulated LED source", True
    label = "simulated LED source"

    def __init__(self, led: dict):
        super().__init__(led)
        self.device = {"ttl": False, "on": False, "current_a": 0.5, "limit_a": 4.0}  # as if set by hand before

    def read(self) -> dict:
        return dict(self.device)

    def output(self, on: bool) -> None:
        self.device["on"] = bool(on)

    def ttl_mode(self) -> None:
        self.device["ttl"] = True

    def set_current(self, amps: float) -> None:
        self.device["current_a"] = round(amps, 2)
