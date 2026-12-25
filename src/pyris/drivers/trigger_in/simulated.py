"""Simulated start signal that comes again and again. It also plays the Main computer: it takes a test number just before the signal
rises and writes it into its file, so that the recordings get names as on a real setup. In a page of another program, the recordings of that
program are the start signal (`wire`), and it has the stack ID.
"""

from __future__ import annotations

import time

from ...engine import stackid
from ...engine.behaviour.device import TriggerIn
from ...engine.config import resolve_path


class SimulatedTriggerIn(TriggerIn):
    driver, title, simulated = "simulated", "Simulated start signal", True

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self._t0 = None
        self._high = False
        self.wire = False if cfg.get("_in_a_page") else None

    def open(self) -> str:
        return self.label

    def start(self) -> None:
        self._t0, self._high = time.perf_counter(), False

    def read(self) -> bool:
        if self.wire is not None:
            return self.wire
        if self._t0 is None:
            return False
        s = self.cfg["simulation"]
        t = time.perf_counter() - self._t0 - float(s["first_s"])
        high = t >= 0 and t % float(s["period_s"]) < float(s["high_s"])
        if high and not self._high:
            folder = resolve_path(self.cfg, self.cfg["test_stack_id_folder"])
            folder.mkdir(parents=True, exist_ok=True)
            number = stackid.take(folder, 1, {"setup": "simulated"})
            stackid.write_current(self.cfg["current_stack_id_file"], f"{self.cfg['file_prefix']}{number}", "simulated", [number])
        self._high = high
        return high
