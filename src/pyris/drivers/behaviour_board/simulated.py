"""A simulated Harp Behavior board: a mouse pokes its nose into port 0 now and then, and an encoder turns."""

from __future__ import annotations

import threading
import time

from ...engine.triggers.outside import EVENT_HIGH, BehaviourBoard, Came
from .harp import ANALOG, signals


class SimulatedBoard(BehaviourBoard):
    driver, title, simulated = "simulated", "Simulated Harp Behavior board", True
    EVERY_S, HIGH_S, VALUE_S = 3.0, 0.2, 0.01

    def __init__(self, cfg: dict, **more):
        super().__init__(cfg, **more)
        self._over = threading.Event()

    def signals(self):
        return signals(self.cfg)

    def start(self) -> None:
        for s in self.signals():
            self.send(s.name, 0)
        threading.Thread(target=self._run, name="simulated Harp board", daemon=True).start()

    def send(self, name: str, value: int) -> None:
        now = time.perf_counter()
        digital = name in ("Port 0", "Port 1", "Port 2", "DI3")
        self._came(Came("value", name, EVENT_HIGH * value if digital else float(value), now, (f"{now:.6f}", name, value)))

    def _run(self) -> None:
        begun, high = time.monotonic(), False
        while not self._over.wait(self.VALUE_S):
            t = time.monotonic() - begun
            if (now := t % self.EVERY_S > self.EVERY_S - self.HIGH_S) != high:
                high = now
                self.send("Port 0", int(high))
            if self.cfg["harp"]["analog"]:
                for name in ANALOG:
                    self.send(name, 1000)
            if self.cfg["harp"]["encoder"] != "off":
                self.send("Encoder", int(t * 100) if self.cfg["harp"]["encoder"] == "position" else 1)

    @property
    def connected(self) -> bool:
        return not self._over.is_set()

    def state(self) -> tuple[str, str]:
        return "ok", "Simulated Harp board: a poke at port 0 every 3 s"

    def close(self) -> None:
        self._over.set()
