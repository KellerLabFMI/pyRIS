"""What the simulated miniscope sees: neurons with calcium transients in front of an uneven, unsharp background that is much brighter than they are, all moving a little
with the brain, and a head that looks around."""

from __future__ import annotations

import math
import time

import numpy as np

from ..registration import shifted, simulated_movement
from .orientation import from_angles

CELLS, WIDTH = 80, 5.0  # width: sigma in pixels
SHARP_AT = 20.0  # focus at which the neurons are sharp
GAINS = {"Low": 1.0, "Medium": 2.0, "High": 3.5, "4x": 4.0, "8x": 8.0, "16x": 16.0, "32x": 32.0}


def head(t: float) -> tuple[float, float, float]:
    """(heading, pitch, roll) in degrees after t seconds."""
    return (120 * math.sin(0.21 * t) + 60 * math.sin(0.57 * t + 1)) % 360, 15 * math.sin(0.9 * t) - 10, 12 * math.sin(0.7 * t + 2)


class MiniscopeWorld:
    def __init__(self, cfg: dict):
        h, w = int(cfg["sensor"]["height"]), int(cfg["sensor"]["width"])
        self.moves = float(cfg["simulation"].get("moves_px", 0))
        scope = cfg["cameras"][0].get("scope") or {}
        self.settings = {"led_percent": 10.0, "gain": "Low", "focus": 0.0, **({"led2_percent": 0.0} if scope.get("led2") else {})}
        self.turns = bool(scope.get("head_orientation", True))
        self.sharp_at = SHARP_AT if scope.get("focus_most", 127) else 0.0
        rng = self._rng = np.random.default_rng(7)
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        r2 = ((yy - h / 2) / h) ** 2 + ((xx - w / 2) / w) ** 2
        wide = sum(np.exp(-((yy - y) ** 2 + (xx - x) ** 2) / (2 * s * s)) * a for y, x, s, a in
                   zip(rng.uniform(0, h, 12), rng.uniform(0, w, 12), rng.uniform(60, 140, 12), rng.uniform(0.1, 0.4, 12)))
        self.background = ((0.4 + wide) * np.exp(-2.5 * r2)).astype(np.float32)
        for _ in range(7):  # blood vessels
            at, angle = rng.uniform(0, min(h, w)), rng.uniform(0, math.pi)
            away = (xx - w / 2) * math.sin(angle) - (yy - h / 2) * math.cos(angle) + at - w / 2 + 12 * np.sin((xx + yy) / 70)
            self.background *= 1 - 0.35 * np.exp(-(away / rng.uniform(3, 8)) ** 2)
        k = int(4 * WIDTH)
        self.places = np.stack([rng.integers(k + 12, h - k - 12, CELLS), rng.integers(k + 12, w - k - 12, CELLS)], axis=1)
        d = np.arange(-k, k + 1, dtype=np.float32)
        self._cell = np.exp(-(d[:, None] ** 2 + d[None] ** 2) / (2 * WIDTH ** 2))
        self._k = k
        self._light = np.exp(-2.5 * r2)[self.places[:, 0], self.places[:, 1]]
        self._active, self._t = rng.uniform(0.1, 0.3, CELLS), 0.0
        self._noise = rng.normal(0, 1, (8, h, w)).astype(np.float32)

    def adjust(self, settings: dict) -> None:
        self.settings.update({k: v for k, v in settings.items() if k in self.settings})

    def render(self, t: float) -> np.ndarray:
        """8 bits, as uint16. t: seconds since the start."""
        dt, self._t = max(0.0, t - self._t), t
        self._active = 0.1 + (self._active - 0.1) * math.exp(-dt / 0.8)
        self._active[self._rng.random(CELLS) < 0.15 * dt] += 0.6
        s = self.settings
        sharp = math.exp(-((s["focus"] - self.sharp_at) / 50) ** 2)
        bright = 900 * ((s["led_percent"] + s.get("led2_percent", 0)) / 100) * GAINS.get(s["gain"], 1.0)
        img = self.background * (1 + 0.06 * math.sin(0.5 * t))
        k = self._k
        for (y, x), a in zip(self.places, 0.25 * sharp * self._active * self._light):
            img[y - k:y + k + 1, x - k:x + k + 1] += np.float32(a) * self._cell
        img *= np.float32(bright)
        if self.moves:
            img = shifted(img, simulated_movement(t, self.moves))
        img += 2 + np.sqrt(img) * 0.4 * self._noise[self._rng.integers(len(self._noise))]
        return np.clip(np.rint(img), 0, 255).astype(np.uint16)

    def values(self, counter: int, t: float) -> dict:
        pose = {**dict(zip(("qw", "qx", "qy", "qz"), from_angles(*head(t)))), "sound": 1, "q_age": 0} if self.turns else {}
        return {"daq_frame": counter & 0xFFFF, "trigger": 0, **pose, "time_s": t, "clock_s": time.perf_counter(), **self.settings}
