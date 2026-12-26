"""Simulated outputs: they remember what they were set to. The trigger of a playback comes by itself after a while."""

from __future__ import annotations

import time

import numpy as np

from ...engine.vrcontrol.device import Outputs


class SimulatedOutputs(Outputs):
    driver, title, simulated = "simulated", "Simulated board", True

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.volts: dict = {}
        self.gate_level, self.high = True, False
        self._signals: tuple = ()
        self._data = None

    def line(self, signal: str) -> str:
        return super().line(signal) or "simulated"

    def open(self) -> str:
        return self.label

    def begin(self, signals) -> None:
        self._signals = tuple(signals)

    def write(self, volts: dict) -> None:
        self.volts.update({s: float(volts[s]) for s in self._signals})

    def gate(self) -> bool:
        return self.gate_level

    def start_level(self) -> bool:
        return self.high

    def arm(self, data: np.ndarray, rate: float) -> None:
        self._data, self._rate = data, rate
        self._starts = time.perf_counter() + float(self.cfg["simulation"]["trigger_after_s"])
        self.volts.update(zip(self.PLAYED, data[:, 0].tolist()))

    def played(self) -> tuple[int, bool]:
        n = self._data.shape[1]
        i = min(max(0, int((time.perf_counter() - self._starts) * self._rate)), n)
        self.volts.update(zip(self.PLAYED, self._data[:, max(0, i - 1)].tolist()))
        return i, i >= n

    def end(self) -> None:
        self._data = None
        self.volts = dict.fromkeys(("running", "visual_flow", "rotation", "gain", *self.PLAYED), 0.0)
