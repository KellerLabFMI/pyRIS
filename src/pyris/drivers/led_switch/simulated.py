"""A board that switches LEDs with the exposures that a test gives it. `play()` is the camera."""

from __future__ import annotations

import numpy as np

from ...engine.ledswitch import LedSwitch


class SimulatedLedSwitch(LedSwitch):
    driver, title, simulated = "simulated", "Simulated LED switch", True

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.on: set = set()  # LEDs that stay on
        self._light, self._edges, self._new = None, 0, []

    def open(self) -> str:
        return self.label

    def _start(self, light) -> None:
        self._light, self._edges, self._new = light, 0, []
        self.on = set(light.leds) if light.stays_on else set()

    def play(self, starts_s, seconds: float, high_s: float = 0.002) -> None:
        """Exposures that begin at these times, within the next `seconds`. Each one that comes switches the next LED."""
        light, rate = self._light, self.RATE
        rows = np.zeros((1 + len(light.leds), round(seconds * rate)), bool)
        if light.stays_on:
            rows[1] = bool(self.on)
        for t in starts_s:
            rows[0, round(t * rate):round((t + high_s) * rate)] = True
            if not light.stays_on:
                led = 1 + self._edges % len(light.leds)
                rows[led, round((t + light.delay_s) * rate):round((t + light.delay_s + light.width_s) * rate)] = True
            self._edges += 1
        self._new.append(rows)

    def _samples(self):
        return self._new.pop(0) if self._new else None

    def off(self) -> None:
        self.on = set()
