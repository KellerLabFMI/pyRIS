"""Simulated scanner. It computes the same waveforms as the real one, so a plan that is refused there is refused here."""

from ...engine.twophoton.devices import Scanner
from ...engine.twophoton.flicker import is_timed, problem
from ...engine.twophoton.scan import GALVOS, RESONANT, waveforms


class SimulatedScanner(Scanner):
    driver, title, simulated = "simulated", "Simulated scanner", True

    mirrors = (RESONANT, GALVOS)
    swings = False

    def open(self):
        self.check_mirrors()
        self._sim_open("scanner")
        self.label = "simulated resonant scanner" if self.cfg["scan"]["mirrors"] == RESONANT else "simulated galvos"
        self._tell(shutter=0)

    def start(self, plan, pulses=None):
        waveforms(plan, self.cfg["scanner"], self.cfg["piezo"])
        self.resonance(True)

    def set_shutter(self, is_open):
        self._tell(shutter=is_open)

    def stop(self):
        self._tell(shutter=0)

    def resonance(self, is_on):
        self.swings = bool(is_on) and self.cfg["scan"]["mirrors"] == RESONANT

    def set_flicker(self, mode, times=()):
        if is_timed(mode, self.cfg) and problem(times, self.cfg):
            raise ValueError(problem(times, self.cfg))
        if is_timed(mode, self.cfg):
            self.resonance(True)  # its pulses are the clock
