"""Simulated electrodes in a brain: theta that comes and goes, ripples, and the spikes of a few cells, each strongest at its own electrode.

What is wired to it: the sync pulse of the simulated lines to ADC1, "pyRIS start trigger" to TTL1, ADC2 and the line, pulses of the closed loop
nowhere.
"""

from __future__ import annotations

import time

import numpy as np

from ...engine.ephys.device import ElectrodeBoard
from ..simulated_leader import SimulatedLeader

BIT = {"uV": float(np.float32(0.195)), "mV": 19.23, "V": 5 / 32768}
CELLS = 5
RIPPLE_S, RIPPLE_EVERY_S, RIPPLE_HZ = 0.06, 1.7, 180.0


class SimulatedElectrodes(ElectrodeBoard):
    driver, title, simulated = "simulated", "Simulated electrodes", True
    digital, can_measure = 8, True

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.lead = SimulatedLeader(cfg, self.rate)
        self.pos, self._t0 = 0, None

    def open(self) -> str:
        return self.label

    def about(self) -> dict:
        e, last = self.cfg["electrodes"], {}
        for kind, headstage, number in self.inputs:
            if kind != "adc":
                last[headstage] = max(number, last.get(headstage, 0))
        return {"headstages": [f"{h}: {n} electrodes" for h, n in last.items()], **{k: float(e[k]) for k in ("low_hz", "high_hz", "dsp_hz")}}

    def per_bit(self, channel) -> float:
        return BIT[channel["units"]]

    def leads(self, sample: int) -> bool:
        """The start trigger of the simulated leader, for the simulated lines."""
        return self.cfg["started_by"] == "trigger" and bool(self.lead.high(sample))

    def start(self) -> None:
        rng = self.rng = np.random.default_rng(int(self.cfg["simulation"]["seed"]))
        self.pos, self.lost, self._t0 = 0, 0, time.perf_counter()
        amplifiers = [k for k, (kind, _, _) in enumerate(self.inputs) if kind == "amp"]
        self._amp, n = np.array(amplifiers, int), len(amplifiers)
        depth = np.linspace(0, 1, n) if n else np.zeros(0)
        self._weights = np.stack([0.4 + 0.6 * depth, np.exp(-((depth - 0.6) / 0.15) ** 2)]).astype(np.float32)  # theta, ripples
        t = np.arange(round(0.002 * self.rate)) / self.rate * 1000
        self._spikes = []  # [samples x electrodes] of each cell
        for c in range(CELLS):
            width = 0.1 + 0.04 * c
            wave = -np.exp(-((t - 0.5) / width) ** 2) + 0.35 * np.exp(-((t - 1.0) / (2 * width)) ** 2)
            near = np.exp(-np.abs(np.arange(n) - (c + 0.5) * n / CELLS) / 0.8)
            self._spikes.append((wave[:, None] * near * (120 + 25 * c)).astype(np.float32))
        self._over = np.zeros((len(t), n), np.float32)  # spikes that go on into the next block
        self._white = rng.normal(0, 9, (4096, max(n, 1))).astype(np.float32)  # used again and again, from another place each time

    def now(self) -> int:
        if self._t0 is None:
            return 0
        return max(self.pos, int((time.perf_counter() - self._t0) * self.rate * float(self.cfg["simulation"]["speed"])))

    def read(self) -> np.ndarray:
        n = self.block
        wait = (self.pos + n) / self.rate / float(self.cfg["simulation"]["speed"]) - (time.perf_counter() - self._t0)
        if wait > 0:
            time.sleep(wait)
        i = np.arange(self.pos, self.pos + n)
        if self.cfg["started_by"] == "trigger":
            self.lead.look(self.pos, n)
            high = self.lead.high(i)
        else:
            high = np.full(n, self.lines is not None and self.lines.start_high)
        out = np.zeros((n, len(self.inputs) + 1))
        if len(self._amp):
            out[:, self._amp] = self._brain(i / self.rate, n) / BIT["uV"]
        for k, (kind, _, number) in enumerate(self.inputs):
            if kind == "adc":
                volts = 5.0 * (self.lines is not None and self.lines.sync_high) if number == 1 else 5.0 * high if number == 2 else 0.0
                out[:, k] = (0.95 * volts + self.rng.normal(0, 0.002, n)) / BIT["V"]
        out[:, -1] = high
        self.pos += n
        return np.clip(np.rint(out), -32767, 32767).astype(np.int16)

    def _brain(self, t: np.ndarray, n: int) -> np.ndarray:
        """uV [samples x electrodes]"""
        theta = 150 * (1 + 0.8 * np.sin(2 * np.pi * t / 7)) * np.sin(2 * np.pi * 7.5 * t) + 40 * np.sin(2 * np.pi * 1.3 * t)
        since = t % RIPPLE_EVERY_S
        ripple = np.where(since < RIPPLE_S, 130 * np.sin(np.pi * since / RIPPLE_S) ** 2 * np.sin(2 * np.pi * RIPPLE_HZ * since), 0.0)
        first = self.rng.integers(len(self._white))
        out = np.stack([theta, ripple], axis=1).astype(np.float32) @ self._weights + self._white[(first + np.arange(n)) % len(self._white)]
        length = len(self._over)
        sum_ = np.zeros((n + length, out.shape[1]), np.float32)
        sum_[:length] = self._over
        for c, wave in enumerate(self._spikes):
            for at in np.flatnonzero(self.rng.random(n) < (4 + 2 * c) / self.rate):
                sum_[at:at + length] += wave
        self._over = sum_[n:]
        return out + sum_[:n]

    def leader(self) -> dict | None:
        return self.lead.told

    def impedances(self, hz: float) -> dict:
        rng = np.random.default_rng(int(self.cfg["simulation"]["seed"]))
        found = {c["input"]: (float(rng.uniform(2e5, 6e5)), float(rng.uniform(-75, -55))) for c in self.cfg["channels"] if c["units"] == "uV"}
        if len(found) > 5:  # a broken one
            found[list(found)[5]] = (6e6, -86.0)
        return found

    def stop(self) -> None:
        """Nothing is driven here."""
