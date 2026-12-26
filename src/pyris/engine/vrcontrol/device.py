"""What the drivers of the VR controller have in common: drivers/ball/ and drivers/analog_out/."""

from __future__ import annotations

import numpy as np

from ..device import Driver
from .signals import signed


class Ball(Driver):
    """What measures how the ball turns: an optical mouse that looks at it, or an encoder at its axis."""

    LARGEST = 127  # the largest value that one report can hold; 0: no limit
    GLITCHES = True  # sudden values count half, as in VR_controller.vi (signals.Deglitch)

    def __init__(self, cfg: dict, **_):
        self.cfg = cfg
        self.label = self.title

    def open(self) -> str:
        """Find the sensor. Returns its name."""
        raise NotImplementedError

    def start(self) -> None:
        """Forget what the sensor has reported until now."""

    def read(self, timeout_s: float) -> list[tuple[float, float]]:
        """(forward, rotation) in counts of every report since the last call; waits until there is one or time is up.
        A ball at rest gives no reports."""
        raise NotImplementedError

    def close(self) -> None:
        """Can be called at any time."""

    def _counts(self, report) -> tuple[int, int]:
        b = self.cfg["ball"]
        try:
            return signed(report[int(b["forward_byte"])]), signed(report[int(b["rotation_byte"])])
        except IndexError:
            raise RuntimeError(f"the sensor's report has only {len(report)} bytes; is it the right one?") from None


class Outputs(Driver):
    """Analog outputs, set one by one or, for playback, on the clock of the board; and the inputs of the external
    gate and of the signal that starts perturbations.
    The board also belongs to the auxiliary recorder: only the lines in the settings are touched, never the whole board.

    Signals are called as in the section `outputs` of the settings. One without a line there is left out."""

    PLAYED = ("perturbation", "visual_flow", "running_playback", "light_playback")  # rows of the data for arm()

    def __init__(self, cfg: dict, **_):
        self.cfg = cfg
        self.label = self.title

    def line(self, signal: str) -> str:
        return str(self.cfg["outputs"][signal] or "")

    def open(self) -> str:
        raise NotImplementedError

    def begin(self, signals) -> None:
        """Get ready to set these with write()."""
        raise NotImplementedError

    def write(self, volts: dict) -> None:
        raise NotImplementedError

    def gate(self) -> bool:
        """Level of the external gate for perturbations."""
        raise NotImplementedError

    def start_level(self) -> bool:
        """Level of the signal whose rising edge starts a perturbation."""
        raise NotImplementedError

    def arm(self, data: np.ndarray, rate: float) -> None:
        """data: [PLAYED x samples] in volts. The first sample is put out now, the rest starts with the trigger."""
        raise NotImplementedError

    def played(self) -> tuple[int, bool]:
        """(samples given out since the trigger, finished)"""
        raise NotImplementedError

    def end(self) -> None:
        """Stop, and all signals to 0 V. Can be called at any time."""
        raise NotImplementedError

    def close(self) -> None:
        self.end()
