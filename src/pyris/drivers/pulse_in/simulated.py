"""Simulated pulses of the stimulation: five of 0.2 s every PERIOD_S, at each input a little later than at the one before."""

from __future__ import annotations

import time

from ...engine.behaviour.device import PulseIn


class SimulatedPulseIn(PulseIn):
    driver, title, simulated = "simulated", "Simulated pulses", True
    PERIOD_S, FIRST_S, LATER_S = 6.0, 1.0, 2.5
    _t0 = _before = None

    def open(self) -> str:
        return self.label

    def start(self) -> None:
        self._t0, self._before = time.perf_counter(), None

    def read(self) -> list[tuple]:
        t = time.perf_counter() - self._t0 - self.FIRST_S
        now = tuple(self.high(t - k * self.LATER_S) for k in range(len(self.inputs)))
        if now == self._before:
            return []
        self._before = now
        return [now]

    def high(self, t: float) -> bool:
        t = t % self.PERIOD_S if t >= 0 else -1
        return 0 <= t < 2 and t % 0.4 < 0.2

    def stop(self) -> None:
        self._t0 = None
