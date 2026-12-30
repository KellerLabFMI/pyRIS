"""Simulated micromanipulator with four axes, each of which goes to its target in a straight line. In place of one that keeps to the speed of pyRIS
(manipulator.device_number) it does so, too, and has its travel."""

import time

from ...engine.follows import MEASURED
from ...engine.manipulator import NAMES, ManipulatorDevice

START = {"x": 1240.0, "y": -310.0, "z": 5020.0, "approach": 800.0}


class SimulatedManipulator(ManipulatorDevice):
    driver, title, simulated = "simulated", "Simulated micromanipulator", True
    position_is = MEASURED
    SPEED = 2000.0  # µm/s

    def __init__(self, cfg):
        self.keeps_speed = cfg["manipulator"]["device_number"] is not None
        super().__init__(cfg)

    def open(self):
        self.axes = {a: n for n, a in enumerate(NAMES, 1)}
        self.places = {a: abs(v) if self.d["travel_um"] else v for a, v in START.items()}
        self.targets, self.zero = dict(self.places), dict.fromkeys(START, 0.0)  # zero: where the second counter is 0
        self.since = time.monotonic()
        return "Simulated micromanipulator"

    def _go_on(self):
        now = time.monotonic()
        step, self.since = (max(1.0, self.speed_um_s) if self.keeps_speed else self.SPEED) * (now - self.since), now
        for a, v in self.targets.items():
            d = v - self.places[a]
            self.places[a] = v if abs(d) <= step else self.places[a] + (step if d > 0 else -step)

    def position(self, axis):
        self._go_on()
        return self.places[axis]

    def second(self, axis):
        self._go_on()
        return self.places[axis] - self.zero[axis]

    def travel(self, axis):
        return (0.0, float(self.d["travel_um"])) if self.d["travel_um"] else None

    def go(self, axis, um):
        self._go_on()
        self.targets[axis] = um

    def moves(self):
        self._go_on()
        return self.targets != self.places if self.keeps_speed else None

    def stop(self, axis):
        self._go_on()
        self.targets[axis] = self.places[axis]
