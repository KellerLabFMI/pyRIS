"""A simulated projector: it takes pictures at the usual rate and shows them nowhere. The replica in the window of pyRIS shows them
(engine/vr/replica.py)."""

from __future__ import annotations

from ...engine.vr.device import Screen


class SimulatedScreen(Screen):
    driver, title, simulated = "simulated", "Simulated projector", True
    waits = False

    def open(self) -> str:
        self.period_s = 1 / float(self.cfg["simulation"]["refresh_hz"])
        return self.label

    def show(self, picture: dict) -> None:
        """The caller keeps the time."""
