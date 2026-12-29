"""A simulated screen for a person: it takes pictures at the usual rate and shows them nowhere. The window of pyRIS shows what it gets."""

from __future__ import annotations

from ...engine.person.device import PersonScreen


class SimulatedPersonScreen(PersonScreen):
    driver, title, simulated = "simulated", "Simulated screen for a participant", True
    waits = False

    def open(self) -> str:
        return self.label

    def show(self, picture: dict) -> None:
        """The caller keeps the time."""
