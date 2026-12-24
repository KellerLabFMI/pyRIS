"""What the simulated camera sees on a fiber photometry setup: six fibers with slow activity, which glow when the laser is on
them and answer to laser pulses. From FiberQuest's simulated camera."""

from __future__ import annotations

import numpy as np

# four at equal distances, and below them one between the first two and one between the last two
CENTRES = [(480, 550), (560, 550), (640, 550), (720, 550), (520, 650), (680, 650)]
RADIUS = 18  # sensor pixels
BACKGROUND, NOISE = 100.0, 5.0
SPOT_GAIN = 4.0
RESPONSE_PER_MW, NEIGHBOURS, DECAY_S = 0.03, 0.1, 0.4


class FiberWorld:
    def __init__(self, cfg):
        self.map = np.asarray(cfg["simulation"]["true_volts_to_px"], dtype=float)
        self.always_lit = not cfg["leds"][0]["do_line"]
        rng = self._rng = np.random.default_rng(1)
        n = len(CENTRES)
        self._brightness = np.linspace(800, 2500, n)
        self._hz, self._phase = rng.uniform(0.05, 0.6, (3, n)), rng.uniform(0, 2 * np.pi, (3, n))
        self._transient, self._response = np.zeros(n), np.zeros(n)
        self._t = 0.0

    def configure(self, roi, binning: int, exposure_s: float) -> None:
        x0, y0, w, h = roi
        b = self._b = binning
        self._scale = exposure_s / 0.011
        self._discs = []
        yy, xx = np.mgrid[y0:y0 + h // b * b, x0:x0 + w // b * b]
        for x, y in CENTRES:
            disc = ((xx - x) ** 2 + (yy - y) ** 2 <= RADIUS ** 2).astype(np.float32)
            disc = disc.reshape(h // b, b, w // b, b).mean(axis=(1, 3))
            rows, cols = np.flatnonzero(disc.any(axis=1)), np.flatnonzero(disc.any(axis=0))
            if len(rows):
                at = slice(rows[0], rows[-1] + 1), slice(cols[0], cols[-1] + 1)
                self._discs.append((*at, disc[at].copy()))
            else:
                self._discs.append(None)
        self._noise = self._rng.normal(BACKGROUND, NOISE / b, (8, h // b, w // b)).astype(np.float32)

    def _on_fiber(self, volts):
        """How much of the laser spot is on each fiber, 0 to 1."""
        x, y = self.map[:, :2] @ volts + self.map[:, 2]
        c = np.array(CENTRES)
        return np.exp(-((np.hypot(c[:, 0] - x, c[:, 1] - y) / RADIUS) ** 6))

    def render(self, light: dict, t: float) -> np.ndarray:
        """t: seconds since the start. light: see SimulatedCamera."""
        dt, self._t = max(0.0, t - self._t), t
        self._transient *= np.exp(-dt)
        self._transient[self._rng.random(len(CENTRES)) < 0.2 * dt] += 0.5
        self._response *= np.exp(-dt / DECAY_S)
        if light.get("pulse"):
            x, y, mw = light["pulse"]
            hit = self._on_fiber(np.array([x, y]))
            answer = RESPONSE_PER_MW * mw * (hit + NEIGHBOURS * (1 - hit))
            self._response = np.maximum(self._response, answer)
        lit = 1.0 if self.always_lit else (light.get("led") or [0])[0]
        signal = lit * (1 + 0.1 * np.sin(2 * np.pi * self._hz * t + self._phase).sum(axis=0) + self._rng.normal(0, 0.01, len(CENTRES))
                        + self._transient + self._response)
        if light.get("laser", 0) > 0:
            signal = signal + SPOT_GAIN * light["laser"] * self._on_fiber(np.array(light["galvo"]))
        img = self._noise[self._rng.integers(len(self._noise))].copy()
        for disc, value in zip(self._discs, self._brightness * signal * self._scale):
            if disc is not None:
                img[disc[0], disc[1]] += np.float32(value) * disc[2]
        return np.clip(img, 0, 65535).astype(np.uint16)
