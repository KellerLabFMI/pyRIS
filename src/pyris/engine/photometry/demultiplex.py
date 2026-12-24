"""From one detector and the recorded copies of the light signals to one trace for each light.

A pulse is a time in which exactly one copy is high. Its value is the mean of the detector over the pulse, without the first
`settle` samples (the detector needs time) and the last one, minus the same mean of the last dark gap. Nothing but the recording is
needed, so it also works with a recording of the LabVIEW programs, and with lights that anything else has switched.

A light behind a shutter comes and goes later than its signal: `lags` gives (opening, closing) of each light in samples, and they are left
out too, at the start of its pulse and of the gap after it.

Use on a recording:
    pulses = from_file("S1-T350001.lvd", detector=3, copies=[4, 5], threshold=2.5, settle=2)
    pulses.at[pulses.light == 1] / rate, pulses.volts[pulses.light == 1]
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

HEAD = 4  # numbers at the start of an .lvd file


@dataclass
class Pulses:
    light: np.ndarray  # its number
    at: np.ndarray  # middle of the samples that were used, in samples since the start
    volts: np.ndarray  # without the dark value
    dark: np.ndarray

    def __len__(self) -> int:
        return len(self.at)

    @classmethod
    def joined(cls, parts: list) -> "Pulses":
        if not parts:
            return cls(np.zeros(0, dtype=np.int64), *(np.zeros(0) for _ in range(3)))
        return cls(*(np.concatenate([getattr(p, k) for p in parts]) for k in ("light", "at", "volts", "dark")))


class Demultiplexer:
    KEPT = 100_000  # samples of a pulse or gap that does not end

    def __init__(self, detector: int, copies, threshold: float, settle: int, lags=None):
        self.detector, self.copies = detector, list(copies)
        self.threshold, self.settle = threshold, max(1, int(settle))
        lags = np.array(lags if lags is not None else [(0, 0)] * len(self.copies), dtype=np.int64).reshape(-1, 2)
        self._opens = np.append(lags[:, 0], [lags[:, 0].max(initial=0)] * 2)  # by the numbers of feed(): lights, then -2 and -1
        self._longest = int(lags[:, 1].max(initial=0))
        self._rest: np.ndarray | None = None  # since the last change of the light
        self._first = 0  # number of its first sample
        self._dark = np.nan

    def feed(self, block: np.ndarray) -> Pulses:
        """The pulses that are over by the end of this block [samples x channels]. How the samples are cut into blocks does not matter."""
        block = np.asarray(block)[:, [self.detector, *self.copies]]
        v = block if self._rest is None else np.concatenate([self._rest, block])
        if not len(v):
            return Pulses.joined([])
        high = v[:, 1:] > self.threshold
        what = np.where(high.any(axis=1), np.argmax(high, axis=1), -1)  # -1: dark, -2: more than one light
        what[high.sum(axis=1) > 1] = -2
        starts = np.concatenate([[0], np.flatnonzero(np.diff(what)) + 1])
        kind = what[starts]
        total = np.concatenate([[0.0], np.cumsum(v[:, 0], dtype=np.float64)])
        # after a pulse any light may still be going out: the longest closing time holds for every gap
        wait = np.where(kind[:-1] == -1, self._longest, self._opens[kind[:-1]])
        a, b = starts[:-1] + self.settle + wait, starts[1:] - 1  # the last one goes on
        ok = b > a
        mean = np.full(len(a), np.nan)
        mean[ok] = (total[b[ok]] - total[a[ok]]) / (b - a)[ok]
        dark = ok & (kind[:-1] == -1)
        values = np.concatenate([[self._dark], mean[dark]])
        before = values[np.cumsum(dark)]  # the newest dark value at each place
        self._dark = values[-1]
        use = ok & (kind[:-1] >= 0) & np.isfinite(before)
        out = Pulses(kind[:-1][use].astype(np.int64), self._first + (a[use] + b[use] - 1) / 2, mean[use] - before[use], before[use])
        keep = max(int(starts[-1]), len(v) - self.KEPT)
        self._rest = v[keep:].copy()
        self._first += keep
        return out


def from_file(path, detector: int, copies, threshold: float, settle: int, lags=None, block: int = 1_000_000) -> Pulses:
    """All pulses of an .lvd file, which is only read."""
    raw = np.memmap(path, dtype=">f8", mode="r")
    channels = int(raw[1])
    n = (len(raw) - HEAD) // channels
    d, parts = Demultiplexer(detector, copies, threshold, settle, lags), []
    for k in range(0, n, block):
        part = raw[HEAD + k * channels:HEAD + min(n, k + block) * channels]
        parts.append(d.feed(np.asarray(part, dtype=np.float64).reshape(-1, channels)))
    return Pulses.joined(parts)


def corrected(t: np.ndarray, v: np.ndarray, t_control: np.ndarray, control: np.ndarray) -> np.ndarray:
    """ΔF/F with the control light (baseline is 1, as everywhere in the lab): the trace divided by the straight-line fit of the control to
    it. What both lights have in common (movement of the fibre, bleaching) goes, what only this light shows stays. NaN if there is too little."""
    nothing = np.full(len(v), np.nan)
    if len(v) < 3 or len(control) < 3:
        return nothing
    c = np.interp(t, t_control, control)
    spread = c - c.mean()
    power = float(spread @ spread)
    slope = max(0.0, float(spread @ (v - v.mean())) / power) if power > 0 else 0.0  # the control never counts the wrong way round
    fit = v.mean() + slope * spread
    return v / fit if (fit > 0).all() else nothing
