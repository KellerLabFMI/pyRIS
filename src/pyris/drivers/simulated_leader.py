"""In place of the program that starts the recordings, for simulated boards of the ePhys page: its start trigger, and the stack IDs that it takes."""

from __future__ import annotations

import numpy as np

from ..engine import stackid
from ..engine.config import resolve_path
from ..engine.files import file_minutes

TELLS_S = 0.02  # its file comes so long after its start trigger: when the trigger comes, the program may have to start something at once
LOW_S = 0.01  # so long its start trigger is low between two files


class SimulatedLeader:
    def __init__(self, cfg: dict, rate: float):
        self.cfg, self.rate = cfg, rate
        self.told: dict | None = None  # as the main program's file on the NAS
        self._tells_at: float | None = None  # at this sample it gets a new one
        # On the page ePhys of an imaging program its recordings lead: is one running? None: this leader has its own
        self.led: bool | None = False if cfg.get("_led") else None
        self.follows = False  # is the start trigger of an imaging that listens high now?
        self._from = self._to = None  # samples at which its recording begins, and ends

    def high(self, i: np.ndarray) -> np.ndarray:
        """Is the start trigger high at these samples?"""
        if self.led is not None:
            return np.full(np.shape(i), self.led)
        s = self.cfg["simulation"]
        t = np.asarray(i) / self.rate - float(s["first_s"])
        return (t >= 0) & (t % float(s["period_s"]) < float(s["high_s"]))

    def follow(self, started: bool, first: int, n: int) -> np.ndarray:
        """Instead of high() if the recordings are started here: the start trigger of an imaging that listens. It begins follows_s later, and has files of the
        same length by its own clock. started: the start trigger of this program."""
        out, later = np.zeros(n, bool), self.cfg["simulation"]["follows_s"]
        if later is None or not n:
            return out
        if started:
            self._from, self._to = first + round(later * self.rate) if self._from is None else self._from, None
        elif self._from is not None and self._to is None:
            self._to = first + round(later * self.rate)
        if self._from is not None:
            i = first + np.arange(n) - self._from
            out = i >= 0
            if later and (minutes := file_minutes(self.cfg)):
                file = round(60 * minutes * self.rate)
                out &= (i % file < file - LOW_S * self.rate)
            if self._to is not None:
                out[max(0, self._to - first):] = False
                if first + n >= self._to:
                    self._from = None if later else self._from
        self.follows = bool(out[-1])
        return out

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
