"""Closed loop: what happens when a detector has found something.

A rule names a detector, an output and what the output does. Everything that can be prepared is given to the board beforehand, so that only the
start is left. The delay, the width and the frequency of the pulses are made by the clock of the board; the moment of the start is not, because it depends on
what the computer has just seen. How late it was is measured each time and saved, and the pulse itself is in the recorded signals.

Every decision is written down, also the ones not to do anything: "sham" where chance has decided against it (probability), which gives the
control trials of the same recording.
"""

from __future__ import annotations

import numpy as np

from .detectors import channels_of
from .protocol import pulse_train, to_volts
from .settings import number


def check_rule(rule: dict, detectors: list[str], outputs: list[str], channels: list[str]) -> None:
    name = f"Rule {rule.get('name', '')}"
    if rule.get("detector") not in detectors:
        raise ValueError(f"{name}: there is no detector {rule.get('detector')!r}.")
    if rule.get("output") not in outputs:
        raise ValueError(f"{name}: there is no output {rule.get('output')!r}.")
    if rule.get("gate") and rule["gate"] not in channels:
        raise ValueError(f"{name}: there is no channel {rule['gate']!r}.")
    number(rule["delay_ms"], f"{name}: the delay in ms", 0, 60000)
    width = number(rule["width_ms"], f"{name}: the width of a pulse in ms", 0, 60000, above=True)
    count = number(rule["pulses"], f"{name}: the number of pulses", 1, 10000)
    if count > 1:
        hz = number(rule["frequency_hz"], f"{name}: the frequency in Hz", 0, 10000, above=True)
        if width >= 1000 / hz:
            raise ValueError(f"{name}: pulses of {width:g} ms do not fit a frequency of {hz:g} Hz.")
    number(rule["probability"], f"{name}: the probability", 0, 1)
    number(rule["wait_s"], f"{name}: the shortest time between two in s", 0, 3600)
    number(rule["most"], f"{name}: the highest number per recording", 0)
    number(rule["amplitude"], f"{name}: the amplitude")
    number(rule["spike_unit"], f"{name}: the unit", 0)


def command_volts(cfg: dict, rule: dict, rate: float) -> np.ndarray:
    """The waveform of a rule that uses the command output, with this number of values per second. ValueError if it is beyond the limits."""
    pulses = pulse_train(rate, float(rule["delay_ms"]), float(rule["width_ms"]), int(rule["pulses"]), float(rule["frequency_hz"]))
    return to_volts(cfg, np.append(pulses * float(rule["amplitude"]), 0.0))


class Loop:
    """fire(rule, sample of the event) starts what was prepared for it and gives the sample at which the board was then, or raises."""

    def __init__(self, rules: list[dict], rate: float, fire, rng=None, latency_ms: float = np.inf):
        """latency_ms: an answer that begins later than this after its event is counted as late."""
        self.rules, self.rate, self.fire, self.latency_ms = [r for r in rules if r["on"]], rate, fire, latency_ms
        self.rng = rng or np.random.default_rng()
        self._last: dict = {}
        self._count: dict = {}
        self.delays_ms: list[float] = []  # from the event to the start, of the last ones
        self.done = self.sham = self.failed = self.late = 0

    def new_recording(self) -> None:
        self._count = {}

    @property
    def gates(self) -> set[str]:
        return {r["gate"] for r in self.rules if r["gate"]}

    def event(self, detector: str, sample: int, unit: int, levels: dict, recording: bool, started: bool = False) -> list[tuple]:
        """[(rule, "started" | "sham" | "failed: why", sample of the start or of the decision)]. unit: of a spike, 0 for all other events and for a
        spike that has only begun. levels: newest value of the gates. recording: a file is written. started: its start trigger has come and not ended."""
        out = []
        for r in self.rules:
            name = r["name"]
            if r["detector"] != detector or int(r["spike_unit"]) != unit:
                continue
            if r["recording_only"] and not recording or r.get("started_only") and not started or r["gate"] and not levels[r["gate"]] > float(r["gate_above"]):
                continue
            if sample - self._last.get(name, -np.inf) < float(r["wait_s"]) * self.rate:
                continue
            if int(r["most"]) and self._count.get(name, 0) >= int(r["most"]):
                continue
            self._last[name] = sample
            self._count[name] = self._count.get(name, 0) + 1
            if self.rng.random() >= float(r["probability"]):
                self.sham += 1
                out.append((name, "sham", sample))
                continue
            try:
                at = self.fire(name, sample)
            except Exception as error:
                self.failed += 1
                out.append((name, f"failed: {error}", sample))
                continue
            self.done += 1
            self.delays_ms = [*self.delays_ms[-199:], 1000 * (at - sample) / self.rate]
            self.late += self.delays_ms[-1] > self.latency_ms
            out.append((name, "started", at))
        return out


def used_channels(detectors: list[dict]) -> list[str]:
    return list(dict.fromkeys(c for d in detectors for c in channels_of(d)))
