"""Simulated outputs for the lights, and the fibre: what the simulated inputs of the recorder then see (wires)."""

from __future__ import annotations

import numpy as np

from ...engine.photometry.device import Modulation


class SimulatedModulation(Modulation):
    driver, title, simulated = "simulated", "Simulated lights", True
    DARK_V = 0.05

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self._table = None

    def open(self) -> str:
        return self.label

    def start(self, pattern) -> None:
        self._table = pattern.table()

    def stop(self) -> None:
        self._table = None

    def lit(self, k: int, t: np.ndarray) -> np.ndarray:
        """Is its output high at these times (s)?"""
        table = self._table
        if table is None:
            return np.zeros(len(t), dtype=bool)
        return table[k, np.floor(t * self.rate + 1e-6).astype(np.int64) % table.shape[1]]

    def shines(self, k: int, t: np.ndarray) -> np.ndarray:
        """Is there light? Behind a shutter it comes and goes later."""
        light = self.cfg["lights"][k]
        opens, closes = (float(light.get(f"shutter_{w}_ms") or 0) / 1000 for w in ("open", "close"))
        if not opens and not closes:
            return self.lit(k, t)
        recent = np.zeros(len(t), dtype=bool)  # within the closing time, but not long enough for the opening
        for back in np.arange(0, closes, 0.001):
            recent |= self.lit(k, t - back)
        return recent & (self.lit(k, t - opens) | ~self.lit(k, t))

    @staticmethod
    def emission(control: bool, t: np.ndarray) -> np.ndarray:
        """Volts on the detector while this light is on. Movement is in all lights, activity not in the control."""
        moved = 1 + 0.05 * np.sin(2 * np.pi * t / 7)
        since = t % 4.0
        return 0.8 * moved if control else 1.6 * moved * (1 + 0.3 * np.exp(-since / 0.7))

    def wires(self, name: str, t: np.ndarray) -> np.ndarray | None:
        """Volts on the input of this channel at these times, None if it has nothing to do with the lights."""
        lights = self.cfg["lights"]
        for k, light in enumerate(lights):
            if light["channel"] == name:
                return self.high * self.lit(k, t)
        if name != self.cfg["photometry"]["detector"]:
            return None
        return self.DARK_V + sum(self.shines(k, t) * self.emission(bool(light.get("control")), t) for k, light in enumerate(lights))
