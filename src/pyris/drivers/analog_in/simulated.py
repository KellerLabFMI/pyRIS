"""Simulated analog inputs: a shutter signal that comes again and again, a sawtooth or steps on the other channels.

It also plays the leader: it takes a test number just before the shutter signal rises (leader), so that the recordings
get names as on a real setup.
"""

from __future__ import annotations

import time

import numpy as np

from ...engine import stackid
from ...engine.auxrec.device import AnalogIn
from ...engine.config import resolve_path


class SimulatedAnalogIn(AnalogIn):
    driver, title, simulated = "simulated", "Simulated board", True
    led: bool | None = None  # as a page of an imaging program: does that record? None: this board has recordings of its own

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.told = None
        names = [c["name"] for c in cfg["channels"]]
        self._trigger = names.index(cfg["trigger"]["channel"])

    def open(self) -> str:
        return self.label

    def start(self) -> None:
        self.pos, self._t0 = 0, time.perf_counter()

    def high(self, i: np.ndarray) -> np.ndarray:
        """Is the shutter signal high at these samples?"""
        if self.led is not None:
            return np.full(np.shape(i), self.led)
        s = self.cfg["simulation"]
        t = i / self.rate - float(s["first_s"])
        return (t >= 0) & (t % float(s["period_s"]) < float(s["high_s"]))

    def signal(self, start: int, n: int) -> np.ndarray:
        """The samples from start on: always the same ones for the same place, so that a test can compare."""
        i = np.arange(start, start + n)
        out = np.empty((n, len(self.cfg["channels"])))
        for c, channel in enumerate(self.cfg["channels"]):
            if "analog" in str(channel.get("key", "")):
                period = 0.7 + 0.45 * c
                out[:, c] = 20 * ((i / self.rate / period) % 1) - 10
            else:
                out[:, c] = 5.0 * ((i / self.rate) % (4 + c) < 0.8)
        t, names, e = i / self.rate, [c["name"] for c in self.cfg["channels"]], self.cfg["events"]
        if e["running"]["channel"] in names:  # rest for 5 s, then 3 s of running at 1 V per s
            way = 3.0 * (t // 8) + np.maximum(0, t % 8 - 5)
            out[:, names.index(e["running"]["channel"])] = (way + 10) % 20 - 10 if e["running"]["gives"] == "position" else 1.0 * (t % 8 >= 5)
        if e["mismatch"]["channel"] in names:  # 1 s of halted visual flow, now and then while it runs
            out[:, names.index(e["mismatch"]["channel"])] = 1.0 * ((t % 8 >= 6.5) & (t % 8 < 7.5))
        out[:, self._trigger] = 5.0 * self.high(i)
        return out

    def read(self) -> np.ndarray:
        n = self.block
        wait = (self.pos + n) / self.rate / float(self.cfg["simulation"]["speed"]) - (time.perf_counter() - self._t0)
        if wait > 0:
            time.sleep(wait)
        high = self.high(np.arange(self.pos - 1, self.pos + n))
        for _ in range(int(np.sum(high[1:] & ~high[:-1]))):
            folder = resolve_path(self.cfg, self.cfg["test_stack_id_folder"])
            folder.mkdir(parents=True, exist_ok=True)
            number = stackid.take(folder, 1, {"setup": "simulated"})
            self.told = {"stack_ids": [number], "recording": f"{self.cfg['file_prefix']}{number}"}
        out = self.signal(self.pos, n)
        self.pos += n
        return out

    def leader(self) -> dict | None:
        """In place of the file on the NAS."""
        return self.told

    def stop(self) -> None:
        pass
