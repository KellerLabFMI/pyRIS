"""Simulated eye camera: a drawn mouse eye with a bright pupil that moves, dilates and is sometimes covered, a reflection,
an eyelid, whiskers, noise, and a whisker pad in a corner. truth() says what was drawn. With simulation.file it plays an
.eye file of a real recording instead.

The pupil is only bright while the shutter signal is high: there is no laser light otherwise. simulation.laser_always
leaves it on, to try the settings.
"""

from __future__ import annotations

import math
import time

import numpy as np

from ...engine.config import resolve_path
from ...engine.eyetracker.device import EyeCamera
from ...engine.eyetracker.eyefile import read_eye


class SimulatedEyeCamera(EyeCamera):
    driver, title, simulated = "simulated", "Simulated eye camera", True

    def __init__(self, cfg: dict, trigger=None, **_):
        super().__init__(cfg)
        self.trigger = trigger  # the simulated shutter signal
        self.s = cfg["simulation"]
        self._movie = None
        self._n = self._t0 = 0

    def open(self) -> str:
        self.width, self.height = int(self.s["width"]), int(self.s["height"])
        if self.s["file"]:
            self._movie = read_eye(resolve_path(self.cfg, self.s["file"]))[1]
            self.height, self.width = self._movie.shape[1:]
            self.label = "Playing a recorded file"
        else:
            self._scene()
        return self.label

    def start(self) -> None:
        self._n, self._t0 = 0, time.perf_counter()

    def read(self, timeout_s: float = 1.0):
        while self._n in self.s["lose_frames"]:
            self._n += 1
        n = self._n
        self._n += 1
        wait = self._t0 + (n + 1) / float(self.s["fps"]) / float(self.s["speed"]) - time.perf_counter()
        if wait > 0:
            time.sleep(wait)
        if self._movie is not None:
            return self._movie[n % len(self._movie)], n, time.perf_counter()
        lit = bool(self.s["laser_always"]) or self.trigger is None or self.trigger.high_now()
        return self.draw(n, lit), n, time.perf_counter()

    def stop(self) -> None:
        pass

    # ------------------------------------------------------------------ the drawing
    def _scene(self):
        rng = np.random.default_rng(5)
        h, w = self.height, self.width
        self._y, self._x = np.mgrid[:h, :w].astype(np.float32)
        fur = rng.normal(0, 1, (h + 80, w + 80)).astype(np.float32)
        for axis in (0, 1):  # hairs are a few pixels wide
            for _ in range(2):
                fur = (np.roll(fur, 1, axis) + fur + np.roll(fur, -1, axis)) / 3
        self._fur = 45 + 16 * fur / fur.std()
        self._noise = [rng.normal(0, 4, (h, w)).astype(np.float32) for _ in range(7)]

    def truth(self, n: int) -> dict:
        """What image n shows, in pixels."""
        t = n / float(self.s["fps"])
        jump = [(0, 0), (9, -3), (-7, 2), (4, 5)][int(t / 3.1) % 4]  # saccades
        return {"x": 0.5 * self.width + jump[0] + 2 * math.sin(0.7 * t), "y": 0.47 * self.height + jump[1] + math.sin(0.45 * t),
                "diameter": self.height * (0.17 + 0.07 * math.sin(0.55 * t) + 0.02 * math.sin(2.3 * t)),
                "lid": max(0.0, 1 - abs((t % 11) - 9) / 0.12),  # 0 open, 1 closed
                "pad_x": 5 * max(0.0, math.sin(0.8 * t)) * math.sin(2 * math.pi * 6 * t), "pad_y": 2 * math.sin(0.9 * t)}

    def draw(self, n: int, lit: bool = True) -> np.ndarray:
        g, h, w = self.truth(n), self.height, self.width
        x, y = self._x, self._y
        eye = np.clip((0.3 * h - np.hypot(x - 0.5 * w, (y - 0.47 * h) * 1.05)) / 3 + 0.5, 0, 1)
        image = self._fur[40:40 + h, 40:40 + w] * (1 - eye) + 38 * eye
        edge = np.clip((g["diameter"] / 2 - np.hypot(x - g["x"], y - g["y"])) / 2.5 + 0.5, 0, 1)
        flicker = 1 + 0.08 * math.sin(2.1 * n)
        image = image + (125 * flicker * edge if lit else -15 * edge)
        image = np.where(np.hypot(x - 0.5 * w - 0.05 * h, y - 0.42 * h) < 0.018 * h, 255, image)  # the infrared lamp
        for k in range(2):  # whiskers
            line = np.abs(y - (0.75 + 0.1 * k) * h + (0.55 + 0.1 * k) * x + 6 * math.sin(0.5 * n + k))
            image = np.where(line < 0.8, 90, image)
        if g["lid"] > 0:
            image = np.where((y < (0.17 + g["lid"] * 0.62) * h) & (eye > 0), 60, image)
        ph, pw = int(0.32 * h), int(0.3 * w)  # the whisker pad: the lower left corner
        rows, cols = np.arange(h - ph, h) + 40 - g["pad_y"], np.arange(pw) + 40 - g["pad_x"]
        image[h - ph:, :pw] = 25 + _between(self._fur, rows, cols)
        return np.clip(image + self._noise[n % 7], 0, 255).astype(np.uint8)


def _between(a, rows, cols):
    """a at places between its pixels."""
    j, i = np.floor(rows).astype(int), np.floor(cols).astype(int)
    v, u = (rows - j)[:, None], (cols - i)[None, :]
    return ((1 - v) * ((1 - u) * a[np.ix_(j, i)] + u * a[np.ix_(j, i + 1)])
            + v * ((1 - u) * a[np.ix_(j + 1, i)] + u * a[np.ix_(j + 1, i + 1)]))
