"""Events in the inputs of the auxiliary recorder at which photoconversion gives its light: running onset, visual onset, mismatch."""

from __future__ import annotations

import numpy as np

from .photoconversion import MISMATCH, RUNNING, VISUAL


class Events:
    """Finds the events in the inputs, block by block, each at the sample at which it is certain."""

    SPEED_S = 0.1  # the speed is the way in this time
    RISE_S = 0.5  # running onset: speed now against this long ago ...
    REST_S = 1.0  # ... and rest for this long before that
    HOLD_S = 0.005  # a signal has to stay that long: not a glitch, not the passage to a higher level
    WRAP_V = 20.0  # a position goes from 10 to -10 V

    def __init__(self, s: dict, cfg: dict, rate: float):
        names = [c["name"] for c in cfg["channels"]]
        e = cfg["events"]
        self.s, self.when, self.rate = s, s["when"], rate
        self.run = names.index(e[RUNNING]["channel"])
        self.position = e[RUNNING]["gives"] == "position"
        if self.when != RUNNING:
            self.signal = names.index(e[self.when]["channel"])
            self.band = float(e[self.when]["from_v"]), float(e[self.when]["to_v"])
        self.w, self.rise, self.rest = (round(t * rate) for t in (self.SPEED_S, self.RISE_S, self.REST_S))
        self.hold = max(1, round(self.HOLD_S * rate))
        self.path = np.full(self.w + self.rise + self.rest + 1, np.nan)  # in cm; not a number: before the start
        self.inside = np.ones(self.hold, bool)  # a signal that is there already at the start is no event
        self.last = None
        self.was = True

    def _way(self, v) -> np.ndarray:
        if not self.position:
            return v / self.rate
        d = np.diff(v, prepend=v[0] if self.last is None else self.last)
        self.last = v[-1]
        return d - self.WRAP_V * np.round(d / self.WRAP_V)

    def feed(self, block: np.ndarray) -> np.ndarray:
        """block: volts, [samples x channels]. Returns the samples of this block at which there is an event."""
        n = len(block)
        if not n:
            return np.zeros(0, int)
        start = self.path[-1] if np.isfinite(self.path[-1]) else 0.0
        way = np.cumsum(self._way(block[:, self.run])) * float(self.s["cm_per_v"])
        path = np.concatenate([self.path, start + way])
        keep = len(self.path)
        self.path = path[-keep:]
        speed = np.abs(path[self.w:] - path[:-self.w]) / self.SPEED_S  # its last n samples belong to the block
        now = speed[-n:]
        if self.when == RUNNING:
            moved = np.concatenate([[0], np.cumsum(~(speed <= float(self.s["rest_cm_s"])))])
            end = len(speed) - n + np.arange(n) - self.rise
            there = now - speed[end] >= float(self.s["rise_cm_s"])
            there &= moved[end + 1] == moved[end + 1 - self.rest]
        else:
            v = block[:, self.signal]
            inside = np.concatenate([self.inside, (v >= self.band[0]) & (v <= self.band[1])])
            self.inside = inside[-self.hold:]
            many = np.concatenate([[0], np.cumsum(inside)])
            there = (many[self.hold + 1:] - many[1:-self.hold]) == self.hold
        new = there & ~np.concatenate([[self.was], there[:-1]])
        self.was = bool(there[-1])
        if self.when == VISUAL:
            new &= now < float(self.s["below_cm_s"])
        elif self.when == MISMATCH:
            new &= now > float(self.s["above_cm_s"])
        return np.flatnonzero(new)
