"""Simulated commutator, which turns at the speed that is set."""

import time

from ...engine.commutator import CommutatorDevice


class SimulatedCommutator(CommutatorDevice):
    driver, title, simulated = "simulated", "Simulated commutator", True

    def open(self):
        self.at = self.to = 0.0  # turns
        self.orders: list[float] = []
        self._t = time.monotonic()
        return self.title

    def place(self) -> float:
        now = time.monotonic()
        step, self._t = float(self.d["turns_per_s"]) * (now - self._t), now
        d = self.to - self.at
        self.at = self.to if abs(d) <= step else self.at + (step if d > 0 else -step)
        return self.at

    def go(self, turns):
        self.place()
        self.to = turns
        self.orders.append(turns)
        return True

    def stop(self):
        self.to = self.place()
