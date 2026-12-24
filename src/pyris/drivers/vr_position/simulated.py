"""A simulated animal: it runs for some seconds and stands still for some. The voltage goes from +10 V on to -10 V, as from the VR controller."""

from __future__ import annotations

import math
import time

from ...engine.vr.device import PositionInput


class SimulatedPosition(PositionInput):
    driver, title, simulated = "simulated", "Simulated position", True

    def open(self) -> str:
        self._t0 = time.perf_counter()
        return self.label

    def way(self, t: float) -> float:
        """Volts without the jumps: 6 s running, 6 s standing."""
        n, rest = divmod(t, 12.0)
        w = math.pi / 6
        return 15.0 / w * (2 * n + (1 - math.cos(w * min(rest, 6.0))))

    def read(self) -> float:
        return (self.way(time.perf_counter() - self._t0) + 10) % 20 - 10
