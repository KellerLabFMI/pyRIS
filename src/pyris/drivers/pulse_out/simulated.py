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
        self.on_call: dict = {}
        self.fired: list[str] = []  # names, since load()
        self._t0 = None
        self._loaded = False
        self.failure = ""  # set by a test: the board has run dry

    def open(self) -> str:
        return self.label

    def limits(self) -> BoardLimits:
        return BoardLimits(self.label, 1e6, 900e3, 32, 4)  # those of a small X Series board

    def load(self, plays, on_call=None) -> None:
        self.end()
        self.fired = []
        self.plays, self.on_call, self._loaded = list(plays), dict(on_call or {}), True

    def saw_start(self) -> None:
        if self._loaded and self._t0 is None:
            self._t0 = time.perf_counter()

    def fire(self, name) -> bool:
        assert name in self.on_call
        self.fired.append(name)  # when they are over is worked out by engine/auxrec/stim.py: here the time may be faster than on the wall
        return True

    def problem(self) -> str:
        return self.failure

    def played(self) -> int:
        if not self._loaded or self._t0 is None or not self.plays:
            return 0
        return min(self.length(self.plays), int((time.perf_counter() - self._t0) * float(self.cfg["simulation"]["speed"]) * self.rate))

    def levels(self) -> dict:
        """line -> is it high now?"""
        n = self.played() if self._loaded else 0
        return {p.line: n > 0 and bool(np.searchsorted(p.on, n - 1, side="right") > np.searchsorted(p.off, n - 1, side="right")) for p in self.plays} \
            if self._loaded else {}

    def end(self) -> None:
        self._loaded, self._t0, self.failure = False, None, ""
