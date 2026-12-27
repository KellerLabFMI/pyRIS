"""Simulated behaviour camera: a drawn eye in fur, with a bright pupil that moves and changes its size, a small reflection and
noise; or with simulation.view: below a mouse that walks on a transparent floor; or, if the method of the tracking is arena when it is opened, a dark mouse
from above that walks and stops. truth() and mouse() say what was drawn. If a channel with
the pulses of its exposures is entered, it gives them too, in place of the auxiliary recorder. With simulation.own_clock its images have time stamps. With simulation.file it plays the beginning of a real recording (.avi, .eye) instead, over and over.
"""

from __future__ import annotations

import math
import time

import numpy as np

from ...engine.auxrec.edges import EdgeTeller, place
from ...engine.behaviour.device import BehaviourCamera
from ...engine.behaviour.from_below import Mouse
from ...engine.behaviour.video import read_images
from ...engine.config import resolve_path


class SimulatedBehaviourCamera(BehaviourCamera):
    driver, title, simulated = "simulated", "Simulated behaviour camera", True
    PULSES_HZ = 10_000.0
    CLOCK_NS, FASTER = 7_000_000_000, 3e-5  # of its own clock, with simulation.own_clock: when the first image is taken, and by how much it is faster
    MOVIE_BYTES = 4e8  # so much of a recording is played: from the memory, because a camera does not wait for the disk

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.s = cfg["simulation"]
        self._movie = self._mouse = None
        self._n = self._t0 = 0
        self._exposure = float(self.s["exposure_ms"])
        self._tells = None  # the pulses of the exposures

    def open(self) -> str:
        self.width, self.height = int(self.s["width"]), int(self.s["height"])
        if self.s["file"]:
            movie = read_images(resolve_path(self.cfg, self.s["file"]))[1]
            self.height, self.width = movie.shape[1:]
            self._movie = np.array([movie[k] for k in range(min(len(movie), int(self.MOVIE_BYTES // (self.height * self.width)) or 1))])
            self.label = f"Playing a recorded file, {self.width} x {self.height}"
        elif self.s["view"] == "below":
            self._mouse = Mouse(self.width, self.height)
        elif self.cfg["tracking"]["method"] == "arena":
            self.draw = self._draw_arena
            self._floor()
        else:
            self._scene()
        return self.label

    def start(self) -> None:
        if (channel := str(self.cfg["exposures"]["channel"]).strip()) and self.cfg.get("_edges_from"):
            self._tells = self._tells or EdgeTeller([place(self.cfg["_edges_from"], channel)])
            self._tells.begin(self.PULSES_HZ, 1 / self.PULSES_HZ)
            self._tells.feed(self._low(np.zeros(int(self.PULSES_HZ), bool)))  # it listened for a second already
            self._told = 0
        self._n, self._t0 = 0, time.perf_counter()

    def read(self, timeout_s: float = 1.0):
        while self._n in self.s["lose_frames"]:
            self._n += 1
        n = self._n
        self._n += 1
        image = self.draw(n) if self._movie is None else self._movie[n % len(self._movie)].copy()
        wait = self._t0 + (n + 1) / float(self.s["fps"]) / float(self.s["speed"]) - time.perf_counter()
        if wait > 0:
            time.sleep(wait)
        now = time.perf_counter()
        if self.s["own_clock"]:
            self.stamp = self.CLOCK_NS + round(1e9 * (1 + self.FASTER) * n / float(self.s["fps"]) / float(self.s["speed"]))
        if self._tells is not None:
            self._tell(now)
        return image, n, now

    def _low(self, high: np.ndarray) -> np.ndarray:
        return (high != bool(self.cfg["exposures"]["low"]))[:, None]

    def _tell(self, now: float) -> None:
        """Image n is exposed from n / fps on, and is here at (n + 1) / fps."""
        n, rate = int((now - self._t0) * self.PULSES_HZ), float(self.s["fps"]) * float(self.s["speed"])
        since = np.arange(self._told, n) / self.PULSES_HZ
        self._told = n
        self._tells.feed(self._low(since * rate % 1 < min(self._exposure / 1000 * rate, 0.8)), now)

    def exposure_range(self):
        return 0.1, 1000 / float(self.s["fps"])

    def set_exposure(self, ms: float) -> float:
        self._exposure = min(max(ms, 0.1), 1000 / float(self.s["fps"]))
        return self._exposure

    def stop(self) -> None:
        pass

    # ------------------------------------------------------------------ the drawing
    def _scene(self):
        rng = np.random.default_rng(5)
        h, w = self.height, self.width
        y, x = np.mgrid[:h, :w].astype(np.float32)
        fur = rng.normal(0, 1, (h, w)).astype(np.float32)
        for axis in (0, 1):  # hairs are a few pixels wide
            for _ in range(2):
                fur = (np.roll(fur, 1, axis) + fur + np.roll(fur, -1, axis)) / 3
        eye = np.clip((0.3 * h - np.hypot(x - 0.5 * w, (y - 0.47 * h) * 1.05)) / 3 + 0.5, 0, 1)
        self._still = np.clip((45 + 16 * fur / fur.std()) * (1 - eye) + 38 * eye, 0, 230).astype(np.uint8)
        self._noise = [rng.integers(0, 12, (h, w), dtype=np.uint8) for _ in range(7)]

    def truth(self, n: int) -> dict:
        """What image n shows, in pixels."""
        t, h = n / float(self.s["fps"]), self.height
        if self._mouse is not None:
            return self._mouse.truth(t)
        jump = [(0, 0), (0.04, -0.012), (-0.03, 0.008), (0.017, 0.02)][int(t / 3.1) % 4]  # saccades
        return {"x": 0.5 * self.width + h * (jump[0] + 0.008 * math.sin(0.7 * t)),
                "y": h * (0.47 + jump[1] + 0.004 * math.sin(0.45 * t)),
                "diameter": h * (0.17 + 0.07 * math.sin(0.55 * t) + 0.02 * math.sin(2.3 * t))}

    def _disc(self, image, x, y, r, value):
        """A bright disc with a soft edge. Only the pixels around it are touched: the camera has to be fast."""
        x0, x1 = max(0, int(x - r - 2)), min(self.width, int(x + r + 3))
        y0, y1 = max(0, int(y - r - 2)), min(self.height, int(y + r + 3))
        rows, cols = np.ogrid[y0:y1, x0:x1]
        inside = np.clip(r - np.hypot(cols - x, rows - y) + 0.5, 0, 1)
        part = image[y0:y1, x0:x1]
        part[...] = part + (value - part.astype(np.float32)) * inside

    def draw(self, n: int) -> np.ndarray:
        if self._mouse is not None:
            return self._mouse.draw(n / float(self.s["fps"]))
        g, h = self.truth(n), self.height
        image = self._still.copy()
        self._disc(image, g["x"], g["y"], g["diameter"] / 2, 165)
        self._disc(image, 0.5 * self.width + 0.05 * h, 0.42 * h, 0.012 * h, 235)  # the infrared lamp
        image += self._noise[n % 7]
        return image

    # ------------------------------------------------------------------ an arena from above
    def _floor(self):
        rng = np.random.default_rng(5)
        h, w = self.height, self.width
        y, x = np.mgrid[:h, :w].astype(np.float32)
        lit = 175 - 50 * np.hypot((x - 0.4 * w) / w, (y - 0.5 * h) / h)  # one lamp, not in the middle
        self._still = lit.astype(np.uint8)
        self._noise = [rng.integers(0, 10, (h, w), dtype=np.uint8) for _ in range(7)]

    def mouse(self, n: int) -> dict:
        """What image n shows: the middle of the body, its length in pixels, and the direction of its front in degrees, downwards."""
        w, h, t = self.width, self.height, n / float(self.s["fps"])
        long = w * float(self.cfg["tracking"]["arena"]["length_cm"]) / float(self.cfg["tracking"]["arena"]["width_cm"])

        def at(s):
            return 0.5 * w + 0.33 * w * math.sin(0.37 * s), 0.5 * h + 0.32 * h * math.sin(0.61 * s + 0.8)
        s = t + 0.95 / 0.9 * math.sin(0.9 * t)  # walks, and nearly stops
        (x, y), (x1, y1) = at(s), at(s + 0.02)
        return {"x": x, "y": y, "long": long, "direction": math.degrees(math.atan2(y1 - y, x1 - x)) % 360}

    def _draw_arena(self, n: int) -> np.ndarray:
        g, image = self.mouse(n), self._still.copy()
        a, long = math.radians(g["direction"]), g["long"]
        r = int(long) + 2
        x0, x1 = max(0, int(g["x"]) - r), min(self.width, int(g["x"]) + r + 1)
        y0, y1 = max(0, int(g["y"]) - r), min(self.height, int(g["y"]) + r + 1)
        rows, cols = np.ogrid[y0:y1, x0:x1]
        dx, dy = cols - g["x"], rows - g["y"]
        along, across = dx * math.cos(a) + dy * math.sin(a), dy * math.cos(a) - dx * math.sin(a)
        body = (along / (0.5 * long)) ** 2 + (across / (0.2 * long * (1 - 0.5 * along / long))) ** 2 < 1  # narrower at the front
        tail = (along < 0) & (along > -0.95 * long) & (np.abs(across) < max(1.0, 0.02 * long))
        image[y0:y1, x0:x1][body | tail] = 45
        image += self._noise[n % 7]
        return image
