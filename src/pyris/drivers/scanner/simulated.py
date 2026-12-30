"""Simulated scanner. It computes the same waveforms as the real one, so a plan that is refused there is refused here."""

import time

from ...engine.twophoton.devices import Scanner
from ...engine.twophoton.flicker import is_timed, problem
from ...engine.twophoton.scan import GALVOS, MEMS, RESONANT, waveforms_of


class SimulatedScanner(Scanner):
    driver, title, simulated = "simulated", "Simulated scanner", True

    mirrors = (RESONANT, GALVOS, MEMS)
    swings = False

    def open(self):
        self.check_mirrors()
        self._sim_open("scanner")
        self.label = {RESONANT: "simulated resonant scanner", GALVOS: "simulated galvos", MEMS: "simulated MEMS mirror"}[self.cfg["scan"]["mirrors"]]
        self._tell(shutter=0)
        self.is_open = False

    def start(self, plan, pulses=None):
        waveforms_of(self.cfg, plan)
        if plan.mirrors == MEMS and pulses is not None:
            raise RuntimeError("pulses of the opto laser are not possible yet with a MEMS mirror")
        self.begun = time.monotonic()
        self.resonance(True)

    def moving(self):
        return self.cfg["scan"]["mirrors"] != MEMS or time.monotonic() - self.begun >= float(self.cfg["mems"]["ramp_ms"]) / 1000

    def _test(self, key, wave):
        if key == "scanner.shutter_line":
            self.set_shutter(True)

    def _test_off(self, key):
        if key == "scanner.shutter_line":
            self.set_shutter(False)

    def set_shutter(self, is_open):
        self._tell(shutter=is_open)
        self.is_open = bool(is_open)

    def stop(self):
        self._tell(shutter=0)
        self.is_open = False

    def resonance(self, is_on):
        self.swings = bool(is_on) and self.cfg["scan"]["mirrors"] == RESONANT

    def set_flicker(self, mode, times=()):
        if is_timed(mode, self.cfg) and problem(times, self.cfg):
            raise ValueError(problem(times, self.cfg))
        if is_timed(mode, self.cfg):
            self.resonance(True)  # its pulses are the clock
