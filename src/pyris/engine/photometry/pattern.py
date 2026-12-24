"""One round of the lights: each is on once, one after the other, with a dark gap after each."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Pattern:
    lights: int
    on: int  # samples
    gap: int

    @classmethod
    def of(cls, cfg: dict) -> "Pattern":
        rate, p = float(cfg["modulation"]["sample_rate_hz"]), cfg["photometry"]
        return cls(len(cfg["lights"]), *(max(1, round(float(p[k]) * rate / 1000)) for k in ("on_ms", "gap_ms")))

    @property
    def samples(self) -> int:
        return self.lights * (self.on + self.gap)

    def table(self) -> np.ndarray:
        """[lights x samples], True: on. Never two at once, and dark at the end."""
        out = np.zeros((self.lights, self.samples), dtype=bool)
        for k in range(self.lights):
            start = k * (self.on + self.gap)
            out[k, start:start + self.on] = True
        return out
