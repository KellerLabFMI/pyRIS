"""Simulated micromanipulator with four axes, each of which goes to its target in a straight line."""

import time

from ...engine.manipulator import NAMES, ManipulatorDevice

START = {"x": 1240.0, "y": -310.0, "z": 5020.0, "approach": 800.0}


class SimulatedManipulator(ManipulatorDevice):
    driver, title, simulated = "simulated", "Simulated micromanipulator", True
    SPEED = 2000.0  # µm/s

    def open(self):
        self.axes = {a: n for n, a in enumerate(NAMES, 1)}
        self.places = dict(START)
        self.targets, self.zero = dict(START), dict.fromkeys(START, 0.0)  # zero: where the second counter is 0
        self.since = time.monotonic()
        return "Simulated micromanipulator"

    def _go_on(self):
        now = time.monotonic()
        step, self.since = self.SPEED * (now - self.since), now
        for a, v in self.targets.items():
            d = v - self.places[a]
            self.places[a] = v if abs(d) <= step else self.places[a] + (step if d > 0 else -step)

    def position(self, axis):
        self._go_on()
        return self.places[axis]

    def second(self, axis):
        self._go_on()
        return self.places[axis] - self.zero[axis]

    def go(self, axis, um):
        self._go_on()
        self.targets[axis] = um

    def stop(self, axis):
        self._go_on()
        self.targets[axis] = self.places[axis]
