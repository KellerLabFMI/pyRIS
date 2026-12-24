"""What the drivers that switch the lights in turn (drivers/modulation/) have in common."""

from __future__ import annotations

from ..device import Driver
from .pattern import Pattern


class Modulation(Driver):
    """The board repeats the pattern on its own clock until stop(). All outputs are 0 V (dark) before, and after."""

    def __init__(self, cfg: dict, **_):
        self.cfg = cfg
        self.rate = float(cfg["modulation"]["sample_rate_hz"])
        self.high = float(cfg["modulation"]["high_v"])
        self.label = self.title

    def open(self) -> str:
        """Find the board and set all outputs to 0 V. Returns its name."""
        raise NotImplementedError

    def start(self, pattern: Pattern) -> None:
        raise NotImplementedError

    def check(self) -> None:
        """An error if the board does not play any more."""

    def stop(self) -> None:
        """All outputs to 0 V. An error if that is not certain."""
        raise NotImplementedError

    def close(self) -> None:
        self.stop()
