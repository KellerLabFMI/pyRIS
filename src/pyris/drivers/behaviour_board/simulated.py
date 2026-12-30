"""A simulated Harp Behavior board: a mouse pokes its nose into port 0 now and then, an encoder turns, and cameras get triggers. Where the setup has a microcontroller, the same with the
signals of that one."""

from __future__ import annotations

import threading
import time

from ...engine.licks import mcu
from ...engine.licks.harpboard import problems
from ...engine.triggers.outside import EVENT_HIGH, BehaviourBoard, Came
from . import microcontroller
from .harp import ANALOG, DIGITAL, DIO, signals


class SimulatedBoard(BehaviourBoard):
    driver, title, simulated = "simulated", "Simulated Harp Behavior board", True
    EVERY_S, HIGH_S, VALUE_S = 3.0, 0.2, 0.01

    def __init__(self, cfg: dict, **more):
        super().__init__(cfg, **more)
        self._over = threading.Event()
        self._micro = mcu.chosen(cfg, "behaviour_board")
        if self._micro:
            self.title = "Simulated Microcontroller"
        self._settings = cfg["microcontroller" if self._micro else "harp"]
        self._recording = False
        self._cameras: dict[int, list] = {}  # camera -> [since when, how many triggers]

    def open(self) -> str:
        if wrong := (mcu.problems if self._micro else problems)(self._settings):
            raise ValueError(" ".join(wrong))
        return self.title

    def recording(self, on: bool) -> None:
        self._recording = on

    def signals(self):
        return (microcontroller.signals if self._micro else signals)(self.cfg)

    def start(self) -> None:
        for s in self.signals():
            if not s.name.startswith("Camera"):  # counted from the first trigger
                self.send(s.name, 0)
        threading.Thread(target=self._run, name="simulated Harp board", daemon=True).start()

    def send(self, name: str, value: int, at: float | None = None) -> None:
        now = time.perf_counter() if at is None else at
        digital = name in (mcu.inputs(self._settings["inputs"]) if self._micro else (*DIGITAL, *DIO))
        self._came(Came("value", name, EVENT_HIGH * value if digital else float(value), now, (f"{now:.6f}", name, value)))

    def _run(self) -> None:
        s = self._settings
        pokes = next(iter(mcu.inputs(s["inputs"])), "") if self._micro else "Port 0"
        analog = [f"Analog {k}" for k in range(int(s["analog"]))] if self._micro else ANALOG if s["analog"] else ()
        turns = bool(mcu.encoder(s["encoder"])) if self._micro else s["encoder"] != "off"
        steps = not self._micro and s["encoder"] == "displacement"
        begun, high = time.monotonic(), False
        while not self._over.wait(self.VALUE_S):
            t = time.monotonic() - begun
            if pokes and (now := t % self.EVERY_S > self.EVERY_S - self.HIGH_S) != high:
                high = now
                self.send(pokes, int(high))
            for name in analog:
                self.send(name, 1000)
            if turns:
                self.send("Encoder", 1 if steps else int(t * 100))
            self._trigger_cameras()

    def _trigger_cameras(self) -> None:
        s, now = self._settings, time.perf_counter()
        wanted = {k for k in mcu.cameras(s) if self._recording or s[f"camera{k}"] == "always"}
        self._cameras = {k: self._cameras.get(k, [now, 0]) for k in wanted}
        for k, c in self._cameras.items():
            hz = s[f"camera{k}_hz"]
            while (at := c[0] + c[1] / hz) <= now:
                c[1] += 1
                self.send(f"Camera {k}", c[1], at)

    @property
    def connected(self) -> bool:
        return not self._over.is_set()

    def state(self) -> tuple[str, str]:
        return "ok", "Simulated microcontroller: its first input goes high every 3 s" if self._micro else "Simulated Harp board: a poke at port 0 every 3 s"

    def close(self) -> None:
        self._over.set()
