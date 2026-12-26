"""Simulated valves. They remember what was opened, and for how long."""

from __future__ import annotations

import time

from ...engine.licks.valves import Valves


class SimulatedValves(Valves):
    driver, title, simulated = "simulated", "Simulated valves", True

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.lines: list[str] = []
        self.given: list[tuple] = []  # (line, ms)
        self.failure = ""  # set by a test: the board refuses
        self._until: dict = {}

    def _prepare(self, lines):
        self.lines, self._until = lines, {}

    def _over(self, line):
        return time.perf_counter() >= self._until.get(line, 0.0)

    def _pulse(self, line, ms):
        if self.failure:
            raise RuntimeError(self.failure)
        if line not in self.lines:
            raise RuntimeError(f"{line} is not one of the lines in use.")
        self._until[line] = time.perf_counter() + ms / 1000
        self.given.append((line, ms))

    def _low(self):
        self._until = {}

    def high(self, line: str) -> bool:
        return not self._over(line)
