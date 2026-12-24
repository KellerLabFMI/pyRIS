"""What the drivers of the behaviour camera have in common: the camera (drivers/behaviour_camera/) and the start signal
(drivers/trigger_in/)."""

from __future__ import annotations

import numpy as np

from ..device import Driver


class BehaviourCamera(Driver):
    """The camera times itself. Its driver keeps the images until read() fetches them."""

    width = height = 0  # known after open()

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
    """The start signal of the leader."""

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

    def close(self) -> None:
        pass
