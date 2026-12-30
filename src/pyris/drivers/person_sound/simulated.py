"""A simulated sound card for a person: it tells the sounds at their times and gives none."""

from __future__ import annotations

import time

from ...engine.person.device import PersonSound


class SimulatedPersonSound(PersonSound):
    driver, title, simulated = "simulated", "Simulated sound for a participant", True

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self._wait: list = []

    def open(self) -> str:
        return self.label

    def give(self, sounds) -> None:
        self._wait = [(k, at) for k, at, _ in sounds]

    def stop(self) -> None:
        self._wait = []

    def told(self) -> list[tuple[int, float]]:
        now = time.perf_counter()
        n = next((i for i, (_, at) in enumerate(self._wait) if at > now), len(self._wait))
        out, self._wait = self._wait[:n], self._wait[n:]
        return out
