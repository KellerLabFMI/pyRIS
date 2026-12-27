"""A simulated board with an amplifier and a cell, and a mouse in a virtual reality.

The cell has a membrane (resistance, capacitance), fires when it is depolarised enough, and gets input when the visual flow stops while the
mouse runs (perturbation). Light on the first pulse output excites it. It follows the command as the real one would, so that the seal
test, protocols and the closed loop can be tried. Channels are filled by their names; one that has the name of a pulse output gets its pulses.
"""

from __future__ import annotations

import time

import numpy as np

from ...engine.ephys.device import PatchBoard
from ...engine.ephys.protocol import command_scale, seen
from ...engine.ephys.settings import MODES
from ...engine.sampling import InputLimits
from ...engine.stim.precision import BoardLimits
from ..simulated_clock import wait_until
from ..simulated_leader import SimulatedLeader

REST_MV, THRESHOLD_MV, R_GOHM, TAU_S = -72.0, -42.0, 0.12, 0.018
SERIES_GOHM, FAST_S = 0.02, 0.0008  # voltage clamp: series resistance, and how quickly the capacitance is charged
LIGHT_PA, MISMATCH_PA = 420.0, 180.0


class SimulatedPatch(PatchBoard):
    driver, title, simulated = "simulated", "Simulated cell", True

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.names = [c["name"] for c in cfg["channels"]]
        self.lead = SimulatedLeader(cfg, self.rate)
        self.held, self._wave = self.rest, None  # (volts, values for each sample, first sample, again)
        self._armed: dict = {}
        self._pulses: dict = {}  # output: (first sample, waveform)
        self._high = False
        self._t0 = None

    def open(self) -> str:
        return self.label

    def start(self) -> None:
        from scipy.signal import lfilter
        self._filter = lfilter
        self.rng = np.random.default_rng(int(self.cfg["simulation"]["seed"]))
        self.pos, self._t0 = 0, time.perf_counter()
        self._inputs = [c["input"] for c in self.cfg["channels"]]
        self._v, self._slow, self._syn, self._fast = 0.0, np.zeros(1), 0.0, np.zeros(1)
        self._spike_left = np.zeros(0)
        t = np.arange(round(0.003 * self.rate)) / self.rate * 1000
        self._spike = 85 * np.exp(-((t - 0.45) / 0.28) ** 2) - 12 * np.exp(-((t - 1.6) / 0.7) ** 2)

    def now(self) -> int:
        """Never behind what was read already, never ahead of the clock."""
        if self._t0 is None:
            return 0
        return max(self.pos, int((time.perf_counter() - self._t0) * self.rate * float(self.cfg["simulation"]["speed"])))

    # ------------------------------------------------------------------ outputs
    def hold(self, volts) -> None:
        self.held, self._wave = float(volts), None

    def limits(self) -> tuple[BoardLimits, InputLimits]:
        return BoardLimits(self.title, analog_hz=1e6, analog_lines=1, inside=True), InputLimits(self.title, 2e6, 1e6)

    def play(self, volts, hz, again=False) -> int:
        at = self.now()
        self._wave = (np.asarray(volts, dtype=float), hz / self.rate, at, again)
        return at

    def arm(self, output, delay_s, width_s, count, frequency_hz) -> None:
        n = [round(x * self.rate) for x in (delay_s, width_s, 1 / frequency_hz if count > 1 else width_s)]
        wave = np.zeros(n[0] + (count - 1) * n[2] + n[1])
        for k in range(count):
            wave[n[0] + k * n[2]:n[0] + k * n[2] + n[1]] = 1
        self._armed[output] = wave

    def fire(self, output) -> int:
        at = self.now()
        if output in self._pulses and at < self._pulses[output][0] + len(self._pulses[output][1]):
            raise RuntimeError("the last pulses are still running")
        self._pulses[output] = (at, self._armed[output])
        return at

    def disarm(self) -> None:
        self._armed, self._pulses = {}, {}

    def start_line(self, high) -> None:
        self._high = bool(high)

    def stop(self) -> None:
        self.hold(self.rest)
        self.disarm()
        self._high = False

    # ------------------------------------------------------------------ inputs
    def _command(self, i: np.ndarray) -> np.ndarray:
        if self._wave is None:
            return np.full(len(i), self.held)
        volts, per, first, again = self._wave
        given = volts[np.maximum(i - first, 0) % len(volts)] if again else seen(volts, per, int(i[0]) - first, len(i))
        return np.where(i < first, self.held, given)

    def _light(self, output: str, i: np.ndarray) -> np.ndarray:
        out = np.zeros(len(i))
        if output in self._pulses:
            first, wave = self._pulses[output]
            k = i - first
            inside = (k >= 0) & (k < len(wave))
            out[inside] = wave[k[inside]]
        return out

    def read(self) -> np.ndarray:
        n = self.due(self.now() - self.pos)
        wait_until(self._t0 + (self.pos + n) / self.rate / float(self.cfg["simulation"]["speed"]))
        i = np.arange(self.pos, self.pos + n)
        if self.cfg["started_by"] == "trigger":
            self.lead.look(self.pos, n)
            high = self.lead.high(i)
        else:
            high = self.lead.follow(self._high, self.pos, n)
        t = i / self.rate
        perturbed = (t % 8 > 6) & (t % 8 < 7)
        running = np.maximum(0, 1.2 + 0.6 * np.sin(2 * np.pi * t / 11) + 0.15 * np.sin(2 * np.pi * 3.1 * t))
        command = self._command(i)
        lights = {o["name"]: self._light(o["name"], i) for o in self.cfg["pulse_outputs"]}
        excited = LIGHT_PA * next(iter(lights.values())) if lights else np.zeros(n)
        vm, im = self._cell(command, excited + MISMATCH_PA * perturbed)
        signals = {self.cfg["patch"]["vm"]: vm, self.cfg["patch"]["im"]: im, self.cfg["patch"]["readback"]: command,
                   self.cfg["trigger"]["channel"]: 5.0 * high, "Running": running, "VisualFlow": running * ~perturbed,
                   "Perturbation": 5.0 * perturbed, **{k: 5.0 * v for k, v in lights.items()}}
        out = np.empty((n, len(self._inputs)))
        noise = {self.cfg["patch"]["vm"]: 0.1, self.cfg["patch"]["im"]: 4.0}
        wired = {c["input"]: c for c in self.cfg["channels"]}  # an amplifier may change what comes to an input
        open_ = iter([c for c in self.cfg["channels"] if not c["input"]])  # not entered yet, in a setup made in the start window
        for k, at in enumerate(self._inputs):
            name = (channel := wired[at] if at else next(open_))["name"]
            v = signals.get(name, np.zeros(n)) + self.rng.normal(0, noise.get(name, 0.002), n)
            out[:, k] = v * float(channel["gain"]) / self.units_per_volt(channel)
        self.pos += n
        return np.clip(np.rint(out / self.step), -32768, 32767).astype(np.int16)

    def leader(self) -> dict | None:
        return self.lead.told

    def _per_volt(self) -> float:
        c = self.cfg["command"]
        return 0.0 if c[f"{MODES[c['mode']][1]}_per_v"] == 0 else command_scale(self.cfg)[1]  # 0: off at the amplifier

    def _cell(self, command: np.ndarray, extra_pa: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(mV, pA) of the next samples."""
        n = len(command)
        a = np.exp(-1 / (0.003 * self.rate))
        syn, z = self._filter([1 - a], [1, -a], extra_pa + self.rng.normal(0, 6 * np.sqrt(self.rate / 100), n), zi=[a * self._syn])
        self._syn = z[0] / a
        if self.cfg["command"]["mode"] == "voltage":
            mv = command * self._per_volt()
            a = np.exp(-1 / (FAST_S * self.rate))
            smooth, self._fast = self._filter([1 - a], [1, -a], mv, zi=self._fast)
            self._spike_left, self._v = np.zeros(0), 0.0
            return mv + 0.0, (mv - REST_MV) / (R_GOHM + SERIES_GOHM) + (mv - smooth) * (1 / SERIES_GOHM - 1 / (R_GOHM + SERIES_GOHM)) - syn
        pa = command * self._per_volt()
        a = np.exp(-1 / (TAU_S * self.rate))
        drive = R_GOHM * (pa + syn) * (1 - a)
        v, at = np.empty(n), 0
        while at < n:
            if len(self._spike_left):  # the rest of an action potential; the membrane starts again below its rest
                m = min(n - at, len(self._spike_left))
                v[at:at + m] = THRESHOLD_MV - REST_MV + self._spike_left[:m]
                self._spike_left, at, self._v = self._spike_left[m:], at + m, 3.0
                continue
            part, _ = self._filter([1], [1, -a], drive[at:], zi=[a * self._v])
            over = np.flatnonzero(part > THRESHOLD_MV - REST_MV)
            m = int(over[0]) if len(over) else len(part)
            v[at:at + m] = part[:m]
            if m:
                self._v = part[m - 1]
            at += m
            if len(over):
                self._spike_left = self._spike
        return REST_MV + v, pa + 0.0
