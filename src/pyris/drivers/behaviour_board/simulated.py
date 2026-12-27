"""A simulated Harp Behavior board: a mouse pokes its nose into port 0 now and then, an encoder turns, and cameras get triggers."""

from __future__ import annotations

import threading
import time

from ...engine.licks.harpboard import problems
from ...engine.triggers.outside import EVENT_HIGH, BehaviourBoard, Came
from .harp import ANALOG, DIGITAL, DIO, running, signals


class SimulatedBoard(BehaviourBoard):
    driver, title, simulated = "simulated", "Simulated Harp Behavior board", True
    EVERY_S, HIGH_S, VALUE_S = 3.0, 0.2, 0.01

    def __init__(self, cfg: dict, **more):
        super().__init__(cfg, **more)
        self._over = threading.Event()
        self._recording = False
        self._cameras: dict[int, list] = {}  # camera -> [since when, how many triggers]

    def open(self) -> str:
        if wrong := problems(self.cfg["harp"]):
            raise ValueError(" ".join(wrong))
        return self.title

    def recording(self, on: bool) -> None:
        self._recording = on

    def signals(self):
        return signals(self.cfg)

    def start(self) -> None:
        for s in self.signals():
            if not s.name.startswith("Camera"):  # counted from the first trigger
                self.send(s.name, 0)
        threading.Thread(target=self._run, name="simulated Harp board", daemon=True).start()

    def send(self, name: str, value: int, at: float | None = None) -> None:
        now = time.perf_counter() if at is None else at
        digital = name in DIGITAL or name in DIO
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

            self._trigger_cameras()

    def _trigger_cameras(self) -> None:
        wanted, now = running(self.cfg, self._recording), time.perf_counter()
        self._cameras = {k: self._cameras.get(k, [now, 0]) for k in wanted}
        for k, c in self._cameras.items():
            hz = self.cfg["harp"][f"camera{k}_hz"]
            while (at := c[0] + c[1] / hz) <= now:
                c[1] += 1
                self.send(f"Camera {k}", c[1], at)

    @property
    def connected(self) -> bool:
        return not self._over.is_set()

    def state(self) -> tuple[str, str]:
        return "ok", "Simulated Harp board: a poke at port 0 every 3 s"

    def close(self) -> None:
        self._over.set()
