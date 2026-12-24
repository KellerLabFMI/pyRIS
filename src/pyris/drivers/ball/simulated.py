"""A simulated animal: it runs for some seconds, with a little turning, and stands still for some. Reports as from a real
sensor, every 8 ms, and none while it stands."""

from __future__ import annotations

import math
import time

from ...engine.vrcontrol.device import Ball


class SimulatedBall(Ball):
    driver, title, simulated = "simulated", "Simulated ball", True
    EVERY_S = 0.008

    def open(self) -> str:
        self.start()
        return self.label

    def start(self) -> None:
        self._t0, self._n = time.perf_counter(), 0

    def counts(self, n: int) -> tuple[int, int]:
        """Report n, always the same."""
        t = n * self.EVERY_S
        running = max(0.0, math.sin(2 * math.pi * t / 12))
        return -round(20 * running * (1 + 0.3 * math.sin(2 * math.pi * 3 * t))), round(4 * running * math.sin(t))

    def read(self, timeout_s: float) -> list[tuple[int, int]]:
        end = time.perf_counter() + timeout_s
        out = []
        while not out:
            due = int((time.perf_counter() - self._t0) / self.EVERY_S)
            new = [self.counts(n) for n in range(self._n, min(due, self._n + 50))]
            self._n += len(new)
            out = [c for c in new if c != (0, 0)]
            if not out:
                left = end - time.perf_counter()
                if left <= 0:
                    break
                time.sleep(min(left, self.EVERY_S / 4))
        return out
