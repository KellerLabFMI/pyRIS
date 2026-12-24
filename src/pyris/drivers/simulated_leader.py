"""In place of the program that starts the recordings, for simulated boards of the ePhys page: its start trigger, and the stack IDs that it takes."""

from __future__ import annotations

import numpy as np

from ..engine import stackid
from ..engine.config import resolve_path


TELLS_S = 0.02  # its file comes so long after its start trigger: when the trigger comes, the program may have to start something at once


class SimulatedLeader:
    def __init__(self, cfg: dict, rate: float):
        self.cfg, self.rate = cfg, rate
        self.told: dict | None = None  # as the leader's file on the NAS
        self._tells_at: float | None = None  # at this sample it gets a new one
        # On the page ePhys of an imaging program its recordings lead: is one running? None: this leader has its own
        self.led: bool | None = False if cfg.get("_led") else None

    def high(self, i: np.ndarray) -> np.ndarray:
        """Is the start trigger high at these samples?"""
        if self.led is not None:
            return np.full(np.shape(i), self.led)
        s = self.cfg["simulation"]
        t = np.asarray(i) / self.rate - float(s["first_s"])
        return (t >= 0) & (t % float(s["period_s"]) < float(s["high_s"]))

    def look(self, first: int, n: int) -> None:
        """Take a stack ID soon after the signal has risen in these samples."""
        if self.led is not None:
            return
        high = self.high(np.arange(first - 1, first + n))
        if (high[1:] & ~high[:-1]).any():
            self._tells_at = first + TELLS_S * self.rate
        if self._tells_at is not None and first + n > self._tells_at:
            self._tells_at = None
            folder = resolve_path(self.cfg, self.cfg["test_stack_id_folder"])
            folder.mkdir(parents=True, exist_ok=True)
            number = stackid.take(folder, 1, {"setup": "simulated"})
            self.told = {"stack_ids": [number], "recording": f"{self.cfg['file_prefix']}{number}"}
