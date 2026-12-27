"""What the drivers of the behaviour camera have in common: the camera (drivers/behaviour_camera/), the start signal (drivers/trigger_in/)
and the copies of the stimulation lines (drivers/pulse_in/)."""

from __future__ import annotations

import numpy as np

from ..device import Driver
from .settings import pulse_inputs


class BehaviourCamera(Driver):
    """The camera times itself. Its driver keeps the images until read() fetches them."""

    width = height = 0  # known after open()
    stamp: int | None = None  # ns, on the clock of the camera, of the image that read() gave last. None: it gives none
    clock: dict | None = None  # drivers/genicam.py, network_clock(). None: its clock follows no other

    def __init__(self, cfg: dict, **_):
        self.cfg = cfg
        self.label = self.title

    def open(self) -> str:
        """Find the camera. Returns its name."""
        raise NotImplementedError

    def start(self) -> None:
        raise NotImplementedError

    def read(self, timeout_s: float = 1.0) -> tuple[np.ndarray, int, float] | None:
        """The next image, uint8 [rows x columns], never changed afterwards; the number the driver gave it, so that a gap means
        lost images; and time.perf_counter() when it arrived. None: there was none in this time."""
        raise NotImplementedError

    def exposure_range(self) -> tuple[float, float] | None:
        """Shortest and longest exposure in ms, None if it cannot be set."""
        return None

    def set_exposure(self, ms: float) -> float:
        """Returns the exposure that the camera has now. Also while it runs."""
        return ms

    def stop(self) -> None:
        raise NotImplementedError

    def close(self) -> None:
        self.stop()


class TriggerIn(Driver):
    """The start signal of the Main computer."""

    timed = False  # True: look() gives the times of the changes, and read() is never called

    def __init__(self, cfg: dict, **_):
        self.cfg = cfg
        self.label = self.title

    def open(self) -> str:
        raise NotImplementedError

    def start(self) -> None:
        """From now on read() is called."""

    def read(self) -> bool:
        """Is the signal high now?"""
        raise NotImplementedError

    def look(self) -> tuple[list, float, str, bool]:
        """(changes since the last call, known, problem, gap), see engine/auxrec/start_signal.py, Hearer.look. Never waits."""
        raise NotImplementedError

    def close(self) -> None:
        pass


class PulseIn(Driver):
    """Digital inputs with the pulses that another computer gives, for example through a T junction at the line of the opto laser."""

    def __init__(self, cfg: dict, **_):
        self.cfg = cfg
        self.inputs = pulse_inputs(cfg, self.simulated)
        self.label = self.title

    def open(self) -> str:
        """Find the inputs. Returns what they are on."""
        raise NotImplementedError

    def start(self) -> None:
        """From now on read() is called."""

    def read(self) -> list[tuple]:
        """The states of all inputs, one tuple of bool for each change since the last call, oldest first; the first call after start() gives the
        present state. Never waits."""
        raise NotImplementedError

    def stop(self) -> None:
        pass

    def close(self) -> None:
        self.stop()
