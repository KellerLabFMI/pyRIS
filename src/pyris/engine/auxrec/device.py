"""What the analog input drivers (drivers/analog_in/) have in common."""

from __future__ import annotations

import copy

import numpy as np

from ..device import Driver


class AnalogIn(Driver):
    """The board samples all channels on its own clock into the memory of its driver; read() empties that."""

    inputs: tuple = ()  # names of all inputs of the board, known once it is open

    def __init__(self, cfg: dict, **_):
        self.cfg = cfg
        a = cfg["analog_in"]
        self.rate = float(a["sample_rate_hz"])  # start() puts the rate here that the board really has
        self.block = max(1, round(self.rate * float(a["block_ms"]) / 1000))
        self.label = self.title

    def open(self) -> str:
        """Find the board. Returns its name."""
        raise NotImplementedError

    def use(self, sections: dict) -> None:
        """Other channels or another trigger, from the next start() on. A driver has settings of its own (drivers.connect)."""
        self.cfg.update(copy.deepcopy(sections))

    def start(self) -> None:
        raise NotImplementedError

    def read(self) -> np.ndarray:
        """The next samples in volts, [samples x channels]; waits for them. An error if any were lost."""
        raise NotImplementedError

    def stop(self) -> None:
        raise NotImplementedError

    def close(self) -> None:
        self.stop()
