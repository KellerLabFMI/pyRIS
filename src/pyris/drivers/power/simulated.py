"""Simulated power control, as slow as a rotation stage. Or a wave plate that is turned in steps, for a setup with one."""

import time

from ... import drivers
from ...engine.follows import MEASURED
from ...engine.twophoton.devices import Power
from ...engine.twophoton.plate import BEGINS_AT, SPAN_DEG, StepPlate, share


class SimulatedPower(Power):
    driver, title, simulated = "simulated", "Simulated power control", True
    position_is = MEASURED
    with_mirrors = True
    _there = turned = 0.0

    def __new__(cls, cfg, *args, **kwargs):
        """As the one that it stands for."""
        steps = cls is SimulatedPower and drivers.named(cfg, "power").by_steps
        return super().__new__(SimulatedSteps if steps else cls)

    def open(self):
        self._sim_open("power")
        self.label = "simulated rotation stage"
        self.set_percent(0.0)

    def _write(self, fraction):
        far = abs(self.phase(fraction) - self.phase(self.percent / 100)) * 45  # degrees
        self._turning(far)
        self._tell(power=100 * fraction)

    def _turning(self, degrees):
        self._there = time.monotonic() + degrees / 200 / float(self.cfg["simulation"].get("speed", 1))

    def arrived(self):
        return time.monotonic() >= self._there and self.off() <= 0.2

    def off(self):
        return abs(self.turned)  # degrees that something else has turned it


class SimulatedSteps(StepPlate, SimulatedPower):
    LEAST, MOST = BEGINS_AT + 70000, BEGINS_AT + 175000  # what pyRIS has to find; as far apart as on a rig of the lab
    with_mirrors = False
    count = 0

    def open(self):
        self._sim_open("power")
        kept = self._kept()
        self.count = kept[2] if kept else 0  # its controller stayed on
        self.begin()
        self._shine()
        self.label = "simulated wave plate, turned in steps"

    def _counts(self):
        return self.count if self.still() else self.count - 1000

    def still(self):
        return time.monotonic() >= self._there

    def _step(self, n):
        self._goto(self.count + n)

    def _goto(self, counts):
        self._turning(abs(counts - self.count) * SPAN_DEG / (self.MOST - self.LEAST))
        self.count = counts
        self._shine()

    def _shine(self):
        self._tell(power=100 * share(self.count, self.LEAST, self.MOST))

    def _number(self, n):
        self.count = n

    def _halt(self): ...
