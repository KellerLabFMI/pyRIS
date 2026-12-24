"""Simulated amplifier for patch clamp. As at a real one, the two outputs change places with the mode."""

from ...engine.ephys.amplifier import AmplifierDevice, Output, Told
from ...engine.ephys.protocol import SIMULATED_PER_V


class SimulatedAmplifier(AmplifierDevice):
    driver, title, simulated = "simulated", "Simulated amplifier", True

    def __init__(self, cfg, **_):
        super().__init__(cfg)
        self.mode, self.zero = cfg["command"]["mode"], False
        self.gains = {"current": [1.0, 1.0], "voltage": [1.0, 1.0]}  # of the primary and the secondary output

    def open(self):
        return self.title

    def turn(self, mode: str = "", zero: bool = False, gain: float | None = None) -> None:
        """What a hand does at a real one. gain: of the primary output."""
        self.zero = zero
        self.mode = "current" if zero else mode or self.mode
        if gain is not None:
            self.gains[self.mode] = [gain, self.gains[self.mode][1]]

    def told(self):
        mode, zero = self.mode, self.zero
        first, second = self.gains[mode]
        vm, im = ("Membrane Potential", "mV", 100.0), ("Membrane Current", "pA", 2000.0)
        one, other = (vm, im) if mode == "current" else (im, vm)
        return Told(mode, zero, Output(*one, first, 10000.0), Output(*other, second, 10000.0),
                    0.0 if zero else SIMULATED_PER_V["pa" if mode == "current" else "mv"])
