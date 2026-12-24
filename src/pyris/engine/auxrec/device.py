"""What the analog input drivers (drivers/analog_in/) have in common."""

from __future__ import annotations

import numpy as np

from ..device import Driver
from ..sampling import InputLimits


class AnalogIn(Driver):
    """The board samples all channels on its own clock into the memory of its driver; read() empties that."""

    def __init__(self, cfg: dict, **_):
        self.cfg = cfg
        a = cfg["analog_in"]
        self.rate = float(a["sample_rate_hz"])  # start() puts the rate here that the board really has
        self.block = max(1, round(self.rate * float(a["block_ms"]) / 1000))
        self.label = self.title
        self.limits: InputLimits | None = None  # open() puts here what the board can do

    def open(self) -> str:
        """Find the board. Returns its name."""
        raise NotImplementedError

    def start(self) -> None:
        raise NotImplementedError

    def read(self) -> np.ndarray:
        """The next samples in volts, [samples x channels]; waits for them. An error if any were lost."""
        raise NotImplementedError

    def stop(self) -> None:
        raise NotImplementedError

    def close(self) -> None:
        self.stop()
