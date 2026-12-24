"""What comes again and again around an event: the mean of a signal, and how often the spikes of a detector come. No devices here.

An event is what a detector finds, or a pulse that comes after a pause, so that a train of pulses counts once. Everything is in samples of the
recording; the values are those that the window shows (electrodes less the reference). Open Ephys has the second part as its plugin Online PSTH.
"""

from __future__ import annotations

from collections import deque
from typing import NamedTuple

import numpy as np

AROUND = {"event": "", "signal": "", "spikes": "", "before_s": 0.5, "after_s": 1.0}  # empty: the first one there is
PULSES = "Pulses: "  # before the name of a line of the stimulation, where it is an event
KEPT = 50_000  # events and spikes of the last time
POINTS = 1000  # of the mean, at most about so many: each is the mean of some samples
BINS = 60
LATE_S = 0.1  # a spike is told only when its waveform is complete


class Came(NamedTuple):
    """Something that came."""
    name: str
    at: int  # sample
    unit: int = 0
    pause: float = float("inf")  # samples since the last pulse of the same line; not looked at with a detector


class Around:
    """The mean around one kind of event. Whoever has the signal asks which event is complete (next) and adds it."""

    def __init__(self, event: str, spikes: str, before_s: float, after_s: float, rate: float):
        self.event, self.spikes, self.rate = event, spikes, rate
        self.before, self.after = max(1, round(before_s * rate)), max(1, round(after_s * rate))
        self.n = self.before + self.after
        self.step = max(1, self.n // POINTS)
        self.count = self.missed = 0  # missed: the signal was not there any more
        self._sum = self._squares = np.zeros(self.n // self.step)
        self._bins: dict[int, np.ndarray] = {}  # unit: spikes in each bin
        self._waits: deque[int] = deque()

    def came(self, c: Came) -> None:
        if c.name == self.event and c.pause >= self.after:
            self._waits.append(c.at)

    def next(self, end: int) -> int | None:
        """The next event around which everything has come, if the samples before `end` are there."""
        if self._waits and self._waits[0] + self.after + LATE_S * self.rate <= end:
            return self._waits.popleft()
        return None

    def add(self, at: int, signal: np.ndarray | None, all_: list[Came]) -> None:
        """signal: the n samples from at - before on. None: they are gone. all_: what came, in about the order in which it came."""
        if signal is None:
            self.missed += 1
            return
        x = signal[:len(self._sum) * self.step].reshape(-1, self.step).mean(axis=1, dtype=float)
        self._sum, self._squares, self.count = self._sum + x, self._squares + x ** 2, self.count + 1
        for c in reversed(all_):
            if c.at < at - self.before - 2 * LATE_S * self.rate:
                break
            if c.name == self.spikes and -self.before <= c.at - at < self.after and not (c.at == at and self.spikes == self.event):
                self._bins.setdefault(c.unit, np.zeros(BINS))[(c.at - at + self.before) * BINS // self.n] += 1

    def mean(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(s, the mean, its standard error; that is 0 with one event only)"""
        t = ((np.arange(len(self._sum)) + 0.5) * self.step - self.before) / self.rate
        if not self.count:
            return t, self._sum, self._sum
        mean = self._sum / self.count
        spread = np.sqrt(np.maximum(self._squares / self.count - mean ** 2, 0))
        return t, mean, spread / np.sqrt(max(1, self.count - 1)) * (self.count > 1)

    def rates(self) -> tuple[np.ndarray, dict[int, np.ndarray]]:
        """(s, {unit: spikes per second})"""
        t = ((np.arange(BINS) + 0.5) * self.n / BINS - self.before) / self.rate
        return t, {u: b / max(1, self.count) / (self.n / BINS / self.rate) for u, b in sorted(self._bins.items())}
