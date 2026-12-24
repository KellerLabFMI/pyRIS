"""Simulated stimulation lines. They start when the simulated start trigger is seen, and remember what they have given."""

from __future__ import annotations

import time

from ...engine.auxrec.pulse_out import PulseOut


class SimulatedPulseOut(PulseOut):
    driver, title, simulated = "simulated", "Simulated board", True

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.plays: list = []
        self._data = None
        self._t0 = None

    def open(self) -> str:
        return self.label

    def load(self, plays, at_once=False) -> None:
        self.end()
        self.fired = 0
        self.plays, self._data = list(plays), self.samples(plays)

    def saw_start(self) -> None:
        if self._data is not None and self._t0 is None:
            self._t0 = time.perf_counter()

    def fire(self) -> None:
        self._t0 = time.perf_counter()
        self.fired += 1

    def played(self) -> int:
        if self._data is None or self._t0 is None:
            return 0
        return min(self._data.shape[1], int((time.perf_counter() - self._t0) * float(self.cfg["simulation"]["speed"]) * self.rate))

    def levels(self) -> dict:
        """line -> is it high now?"""
        n = self.played()
        return {p.line: bool(row[n - 1]) if n else False for p, row in zip(self.plays, self._data if self._data is not None else ())}

    def end(self) -> None:
        self._data = self._t0 = None
