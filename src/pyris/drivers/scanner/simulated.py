"""Simulated scanner. It computes the same waveforms as the real one, so a plan that is refused there is refused here."""

from ...engine.twophoton.devices import Scanner
from ...engine.twophoton.flicker import is_timed, problem
from ...engine.twophoton.scan import GALVOS, RESONANT, waveforms


class SimulatedScanner(Scanner):
    driver, title, simulated = "simulated", "Simulated scanner", True

    mirrors = (RESONANT, GALVOS)

    def open(self):
        self.check_mirrors()
        self._sim_open("scanner")
        self.label = "simulated resonant scanner" if self.cfg["scan"]["mirrors"] == RESONANT else "simulated galvos"
        self._tell(shutter=0)

    def start(self, plan, pulses=None):
        waveforms(plan, self.cfg["scanner"], self.cfg["piezo"])

    def set_shutter(self, is_open):
        self._tell(shutter=is_open)

    def stop(self):
        self._tell(shutter=0)

    def resonance(self, is_on):
        pass

    def set_flicker(self, mode, times=()):
        if is_timed(mode, self.cfg) and problem(times, self.cfg):
            raise ValueError(problem(times, self.cfg))
