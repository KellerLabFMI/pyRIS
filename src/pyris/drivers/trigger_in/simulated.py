"""Simulated shutter signal that comes again and again. It also plays the leader: it takes a test number just before the
signal rises, so that the recordings get names as on a real setup.
"""

from __future__ import annotations

import time

from ...engine import stackid
from ...engine.config import resolve_path
from ...engine.eyetracker.device import TriggerIn


class SimulatedTriggerIn(TriggerIn):
    driver, title, simulated = "simulated", "Simulated shutter signal", True

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.told = None
        self._t0 = None
        self._high = False

    def open(self) -> str:
        return self.label

    def start(self) -> None:
        self._t0, self._high = time.perf_counter(), False

    def high_now(self) -> bool:
        if self._t0 is None:
            return False
        s = self.cfg["simulation"]
        t = time.perf_counter() - self._t0 - float(s["first_s"])
        return t >= 0 and t % float(s["period_s"]) < float(s["high_s"])

    def read(self) -> bool:
        high = self.high_now()
        if high and not self._high:
            folder = resolve_path(self.cfg, self.cfg["test_stack_id_folder"])
            folder.mkdir(parents=True, exist_ok=True)
            number = stackid.take(folder, 1, {"setup": "simulated"})
            self.told = {"stack_ids": [number], "recording": f"{self.cfg['file_prefix']}{number}"}
        self._high = high
        return high

    def leader(self) -> dict | None:
        """In place of the file on the NAS."""
        return self.told
