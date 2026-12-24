"""Simulated lines of an NI board: their state, which the simulated board for electrodes takes at its inputs."""

from __future__ import annotations

import time

from ...engine.ephys.device import LineBoard


class SimulatedLines(LineBoard):
    driver, title, simulated = "simulated", "Simulated lines", True

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.sync_high = self.start_high = False
        self._armed: dict = {}
        self._busy: dict = {}  # output: until when its pulses run

    def open(self) -> str:
        return self.label

    def start_in(self) -> bool:
        return self.device is not None and self.device.leads(self.device.pos)

    def sync(self, high) -> None:
        self.sync_high = bool(high)

    def start_line(self, high) -> None:
        self.start_high = bool(high)

    def arm(self, output, delay_s, width_s, count, frequency_hz) -> None:
        self._armed[output] = delay_s + width_s + ((count - 1) / frequency_hz if count > 1 else 0)

    def fire(self, output) -> int:
        if time.perf_counter() < self._busy.get(output, 0):
            raise RuntimeError("the last pulses are still running")
        self._busy[output] = time.perf_counter() + self._armed[output]
        return 0

    def disarm(self) -> None:
        self._armed, self._busy = {}, {}

    def stop(self) -> None:
        self.disarm()
        self.sync_high = self.start_high = False
