"""Simulated stage: every axis goes to its target in a straight line."""

import time

import numpy as np

from ...engine.follows import MEASURED
from ...engine.twophoton import lens
from ...engine.twophoton.devices import Stage

# number, counts of the encoder and steps of the motor per µm or degree, as in Iris
MOTORS = {"x": (1, 2.0, 25.6), "y": (2, 2.0, 25.6), "z_fine": (3, -10.0, -25.6), "rotation": (4, 873.0, 23728.1), "z_coarse": (5, 1.0, 5.0)}
START = {"x": 0.0, "y": 0.0, "z_fine": 150.0, "z_coarse": 0.0, "rotation": 0.0}


class SimulatedStage(Stage):
    driver, title, simulated = "simulated", "Simulated stage", True
    position_is = MEASURED
    can_be_lens = True

    def open(self):
        self._sim_open("stage")
        self.label = "simulated stage"
        self.speed = float(self.cfg["simulation"]["stage_um_per_s"]) * float(self.cfg["simulation"]["speed"])
        self.at = {a: START[a] for a in self.axes}
        if lens.present(self.cfg):  # in the middle of its reach
            self.at["z_fine"] = float(np.mean(lens.reach(self.cfg)))
        self.to, self.t = dict(self.at), time.monotonic()
        self._tell(**self.at)

    def _go_on(self):
        now = time.monotonic()
        step, self.t = self.speed * (now - self.t), now
        for a, v in self.to.items():
            d = v - self.at[a]
            self.at[a] = v if abs(d) <= step else self.at[a] + (step if d > 0 else -step)
        self._tell(**self.at)

    def _move(self, target):
        self._go_on()
        self.to.update({a: float(v) for a, v in target.items()})

    def position(self):
        self._go_on()
        return dict(self.at)

    def counts(self):
        at = self.position()
        return {m: (round(at[a] * counts), round(at[a] * steps)) for a, (m, counts, steps) in MOTORS.items() if a in at}

    def _stop(self):
        self._go_on()
        self.to = dict(self.at)
