"""Another program that is only simulated: it sends a value and now and then an event, and remembers what it was told."""

from __future__ import annotations

import math
import threading
import time
from collections import deque

from ...engine.triggers import osc
from ...engine.triggers.outside import Came, Exchange


class SimulatedExchange(Exchange):
    driver, title, simulated = "simulated", "Simulated Bonsai", True
    VALUE_S, EVENT_S = 0.05, 4.0

    def __init__(self, cfg: dict, **more):
        super().__init__(cfg, **more)
        self.told: deque = deque(maxlen=10_000)  # (address, values)
        self.shown: dict[str, tuple] = {}  # address -> (value, its age)
        self._over = threading.Event()

    def start(self) -> None:
        threading.Thread(target=self._run, name="simulated Bonsai", daemon=True).start()

    def send(self, kind: str, name: str, *values) -> None:
        self._came(Came(kind, name, float(values[0]) if values else 1.0, time.perf_counter(), ("from", f"/bonsai/{kind}/{name}", osc.words(values))))

    def _run(self) -> None:
        begun, events = time.monotonic(), 0
        while not self._over.wait(self.VALUE_S):
            t = time.monotonic() - begun
            self.send("value", "simulated", math.sin(t))
            if t // self.EVENT_S > events:
                events += 1
                self.send("event", "simulated event")

    @property
    def connected(self) -> bool:
        return not self._over.is_set()

    def tell(self, address: str, *values) -> None:
        self.told.append((address, values))

    def show(self, address: str, value: float, age_s: float) -> None:
        self.shown[address] = value, age_s

    def state(self) -> tuple[str, str]:
        return "ok", "Simulated Bonsai: sends a value and an event every 4 s"

    def close(self) -> None:
        self._over.set()
