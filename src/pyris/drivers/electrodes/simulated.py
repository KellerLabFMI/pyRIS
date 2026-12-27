"""Simulated electrodes in a brain: theta that comes and goes, ripples, and the spikes of a few cells, each strongest at its own electrode.

What is wired to it: the sync pulse of the simulated lines to ADC1, "pyRIS start trigger" to TTL1, ADC2 and the line, pulses of the closed loop
nowhere. Its stimulator is the imitation in ../stim_sequencer.py; electrodes near the one with the current see it, too.
"""

from __future__ import annotations

import cmath
import math
import time

import numpy as np

from ...engine.ephys.device import ElectrodeBoard
from ...engine.ephys.settings import UNITS, input_of, of_person
from ..rhd2000 import SCALES, SINE_V, shunts
from ..simulated_clock import wait_until
from ..simulated_leader import SimulatedLeader
from ..simulated_scalp import Scalp
from ..stim_sequencer import MANUAL, Sequencer, registers

BIT = {"uV": float(np.float32(0.195)), "mV": 19.23, "V": 5 / 32768, "0/1": 1.0, "g": 2 / 32767, "deg/s": 2000 / 32767, "steps": 1.0}
MOVES = {"acc": (0.2, 1.0), "gyro": (90.0, 0.0), "mag": (3000.0, 0.0)}  # the head, slowly: how far; what is at the vertical one of the three beside it (1 g)
CELLS = 5
RIPPLE_S, RIPPLE_EVERY_S, RIPPLE_HZ = 0.06, 1.7, 180.0
LFP_EVERY = 12  # samples: the LFP band of a probe is slower, each value of it comes so often
AHEAD_S = 0.005  # the brain is computed for so long at once, while the program waits for the next samples: a real one takes no time of the computer
SHUNT_OHM = 5000.0  # between two of the electrodes, as moisture at a connector can do
SEEN_UV = 30.0  # of 1 uA, at the electrode itself. The amplifier takes 6.4 mV


class SimulatedElectrodes(ElectrodeBoard):
    driver, title, simulated = "simulated", "Simulated electrodes", True
    digital, can_measure, can_stimulate = 8, True, True

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.lead = SimulatedLeader(cfg, self.rate)
        self.pos, self._t0 = 0, None
        self._person, self._marks = None, []
        if of_person(cfg):  # as the amplifiers in ../scalp.py
            self.digital, self.can_measure, self.finds_shunts, self.can_stimulate = 0, False, False, False
        self._sites: list[tuple] = []  # (Program, [(Sequencer, how much each electrode sees of it)])
        self._triggers = self._were = 0  # as they are now; as they were at the sample that comes next
        self._turned: list[tuple[int, int]] = []  # (sample, triggers from then on)

    def open(self) -> str:
        return self.label

    def about(self) -> dict:
        if of_person(self.cfg):
            return {"headstages": [f"{sum(kind == 'eeg' for kind, _, _ in self.inputs)} electrodes on a scalp"]}
        e, last = self.cfg["electrodes"], {}
        for kind, headstage, number in self.inputs:
            if kind in ("amp", "dc", "lfp"):
                last[headstage] = max(number, last.get(headstage, 0))
        return {"headstages": [f"{h}: {n} electrodes" for h, n in last.items()], **{k: float(e[k]) for k in ("low_hz", "high_hz", "dsp_hz")}}

    def per_bit(self, channel) -> float:
        return 1.0 if of_person(self.cfg) else BIT[channel["units"]]

    def leads(self, sample: int) -> bool:
        """The start trigger of the simulated leader, or of an imaging that listens, for the simulated lines."""
        return bool(self.lead.high(sample)) if self.cfg["started_by"] == "trigger" else self.lead.follows

    def start(self) -> None:
        self._marks = []
        self._person = Scalp(self.cfg, self.inputs, self.rate, int(self.cfg["simulation"]["seed"])) if of_person(self.cfg) else None
        rng = self.rng = np.random.default_rng(int(self.cfg["simulation"]["seed"]))
        self.pos, self.lost, self._t0 = 0, 0, time.perf_counter()
        sites, n = self._places(), len(self._places())
        self._amp, self._lfp = ([(k, sites.index((h, number))) for k, (kind, h, number) in enumerate(self.inputs) if kind == wanted] for wanted in ("amp", "lfp"))
        self._held = np.zeros((1, len(self.inputs) + 1))  # the last sample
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
        self._ahead = np.zeros((0, n), np.float32)  # uV [samples x electrodes] that come next
        self._white = rng.normal(0, 9, (4096, max(n, 1))).astype(np.float32)  # used again and again, from another place each time

    def _places(self) -> list[tuple[str, int]]:
        """(headstage, number) of the electrodes, each once, also if its LFP band is recorded, too."""
        return list(dict.fromkeys((h, number) for kind, h, number in self.inputs if kind in ("amp", "lfp")))

    def sample_at(self, seconds: float) -> int | None:
        return None if self._t0 is None else round((seconds - self._t0) * self.rate * float(self.cfg["simulation"]["speed"]))

    def now(self) -> int:
        if self._t0 is None:
            return 0
        return max(self.pos, int((time.perf_counter() - self._t0) * self.rate * float(self.cfg["simulation"]["speed"])))

    def read(self) -> np.ndarray:
        n = self.due(self.now() - self.pos)
        while len(self._ahead) < n and self._person is None:
            m, first = round(AHEAD_S * self.rate), self.pos + len(self._ahead)
            self._ahead = np.concatenate([self._ahead, self._brain(np.arange(first, first + m) / self.rate, m)])
        wait_until(self._t0 + (self.pos + n) / self.rate / float(self.cfg["simulation"]["speed"]))
        i = np.arange(self.pos, self.pos + n)
        if self.cfg["started_by"] == "trigger":
            self.lead.look(self.pos, n)
            high = self.lead.high(i)
        else:
            high = self.lead.follow(self.lines is not None and self.lines.start_high, self.pos, n)
        if self._person is not None:
            self._marks += self._person.markers(self.pos, n)
            self.pos += n
            return self._person.samples(self.pos - n, n, high)
        out = np.zeros((n, len(self.inputs) + 1))
        brain = (self._ahead[:n] + self._stimulate(n)) / BIT["uV"]
        if self._amp:
            to, of = zip(*self._amp)
            out[:, to] = brain[:, of]
        if self._lfp:
            to, of = zip(*self._lfp)
            since = np.minimum(np.arange(n), i % LFP_EVERY)  # samples since the last value, or since the first one here
            out[:, to] = np.where((i % LFP_EVERY > np.arange(n))[:, None], self._held[:, to], brain[np.arange(n) - since][:, of])
        self._ahead = self._ahead[n:]
        for k, (kind, _, number) in enumerate(self.inputs):
            if kind == "adc":
                volts = 5.0 * (self.lines is not None and self.lines.sync_high) if number == 1 else 5.0 * high if number == 2 else 0.0
                out[:, k] = (0.95 * volts + self.rng.normal(0, 0.002, n)) / BIT["V"]
            elif kind == "line":  # each one twice as slow as the one before it
                out[:, k] = i // round(self.rate * 0.05 * 2 ** (number % 8)) % 2
            elif kind in MOVES:
                far, always = MOVES[kind]
                out[:, k] = (far * np.sin(2 * np.pi * i / self.rate / (2 + number)) + always * (number == 3)) / BIT[UNITS[kind]]
        out[:, -1] = high
        self.pos += n
        self._held = out[-1:].copy()
        return np.clip(np.rint(out), -32767, 32767).astype(np.int16)

    def markers(self) -> list[tuple[int, str, str]]:
        out, self._marks = self._marks, []
        return out

    # ------------------------------------------------------------------ stimulation
    def load(self, programs) -> None:
        self._sites = []
        self.halt()
        for k, p in enumerate(programs):
            both = []
            for name, reverse in ((p.electrode, False), (p.back, True)):
                if name:
                    _, headstage, number = input_of({"name": name, "input": name})
                    near = [np.exp(-abs(n - number)) if h == headstage else 0.0 for h, n in self._places()]
                    both.append((Sequencer(registers(p, k, reverse)), SEEN_UV * p.current_ua * np.array(near)))
            self._sites.append((p, both))

    def switch(self, site, on) -> None:
        self._triggers = self._triggers | 1 << site if on else self._triggers & ~(1 << site)
        self._turned.append((self.now(), self._triggers))

    def halt(self) -> None:
        self._triggers = self._were = 0
        self._turned = []
        for _, both in self._sites:
            for q, _ in both:
                q.stop()

    def _stimulate(self, n: int) -> np.ndarray | float:
        """uV [samples x electrodes]"""
        if not self._sites:
            self.current = self.weak = None
            return 0.0
        self.current, self.weak, seen = np.zeros(n, np.int16), np.zeros(n, np.int16), 0.0  # there is always enough voltage
        parts, at = [], 0  # (samples, triggers)
        while self._turned and self._turned[0][0] < self.pos + n:
            sample, then = self._turned.pop(0)
            k = max(at, sample - self.pos)
            parts.append((k - at, self._were))
            at, self._were = k, then
        parts.append((n - at, self._were))
        for k, (_, both) in enumerate(self._sites):
            for q, near in both:
                way = np.concatenate([q.run(m, triggers << MANUAL) for m, triggers in parts])
                if way.any():
                    seen = seen + way[:, None] * near
                    self.current |= (way != 0).astype(np.int16) << k
        return seen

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

    def impedances(self, hz: float) -> tuple[dict, list]:
        rng = np.random.default_rng(int(self.cfg["simulation"]["seed"]))
        names = [c["input"] for c in self.cfg["channels"] if input_of(c)[0] == "amp"]
        ohm = np.array([cmath.rect(rng.uniform(2e5, 6e5), math.radians(rng.uniform(-75, -55))) for _ in names])
        if len(names) > 5:  # a broken one
            ohm[5] = cmath.rect(6e6, math.radians(-86))
        siemens = np.diag(1 / ohm)
        if len(names) > 9:  # two that are connected
            siemens[8:10, 8:10] += np.array([[1, -1], [-1, 1]]) / SHUNT_OHM
        z = np.linalg.inv(siemens)  # [electrode, the one with the current]
        current = 2 * math.pi * hz * SINE_V * np.array([farad for _, farad in SCALES])
        return ({name: (abs(x), math.degrees(cmath.phase(x))) for name, x in zip(names, z.diagonal().tolist())},
                shunts(1e6 * z * current[:, None, None], hz, names))

    def stop(self) -> None:
        self.halt()
