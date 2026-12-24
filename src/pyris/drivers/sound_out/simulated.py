"""A simulated sound card. It starts when the simulated start trigger is seen."""

from __future__ import annotations

import time

from ...engine.auxrec.sound_out import SoundOut


class SimulatedSoundOut(SoundOut):
    driver, title, simulated = "simulated", "Simulated sound card", True

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.plays: list = []
        self._t0 = None

    def open(self) -> str:
        return self.label

    def load(self, plays) -> None:
        self.end()
        self.plays = list(plays)

    def saw_start(self) -> None:
        if self.plays and self._t0 is None:
            self._t0 = time.perf_counter()

    def played(self) -> int:
        if self._t0 is None or not self.plays:
            return 0
        now = int((time.perf_counter() - self._t0) * float(self.cfg["simulation"]["speed"]) * self.base)
        return min(max(int(p.off[-1]) for p in self.plays), now)

    def end(self) -> None:
        self.plays, self._t0 = [], None
