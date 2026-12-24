"""Simulated stimulation lines. They start when the simulated start trigger is seen, and remember what they have given."""

from __future__ import annotations

import time

import numpy as np

from ...engine.auxrec.pulse_out import PulseOut
from ...engine.stim.precision import BoardLimits


class SimulatedPulseOut(PulseOut):
    driver, title, simulated = "simulated", "Simulated board", True

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.plays: list = []
        self._t0 = None
        self._loaded = False
        self.failure = ""  # set by a test: the board has run dry

    def open(self) -> str:
        return self.label

    def limits(self) -> BoardLimits:
        return BoardLimits(self.label, 1e6, 900e3, 32, 4)  # those of a small X Series board

    def load(self, plays, at_once=False) -> None:
        self.end()
        self.fired = 0
        self.plays, self._loaded = list(plays), True

    def saw_start(self) -> None:
        if self._loaded and self._t0 is None:
            self._t0 = time.perf_counter()

    def fire(self) -> None:
        self._t0 = time.perf_counter()
        self.fired += 1

    def problem(self) -> str:
        return self.failure

    def played(self) -> int:
        if not self._loaded or self._t0 is None:
            return 0
        return min(self.length(self.plays), int((time.perf_counter() - self._t0) * float(self.cfg["simulation"]["speed"]) * self.rate))

    def levels(self) -> dict:
        """line -> is it high now?"""
        n = self.played() if self._loaded else 0
        return {p.line: n > 0 and bool(np.searchsorted(p.on, n - 1, side="right") > np.searchsorted(p.off, n - 1, side="right")) for p in self.plays} \
            if self._loaded else {}

    def end(self) -> None:
        self._loaded, self._t0, self.failure = False, None, ""
