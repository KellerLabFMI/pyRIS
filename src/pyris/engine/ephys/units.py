"""Numbers of each unit that the spike sorting has found: how often it fires, the intervals between its spikes, and how its waveform looks. No devices, no Qt.

    u = Units(rate, since)      # of one detector
    u.add(unit, sample)         # each spike, as it comes
    u.numbers(end)              # [Numbers, ...]

The window shows them since the units are known; the file _units.csv has those of one recording. All of it can be computed again from _events.csv and
the raw data.
"""

from __future__ import annotations

from collections import deque
from typing import NamedTuple

import numpy as np

SHORT_MS = 2.0  # hardly any cell fires twice within this time: if many intervals are shorter, the unit has the spikes of several cells
INTERVALS_MS = 100  # the histogram ends here, one bin for each ms
NOW_S = 10.0  # the rate at present is that of the last so many seconds
HEAD = ("detector", "electrodes", "unit", "spikes", "rate_hz", "peak", "peak_unit", "trough_to_peak_ms", "intervals_below_2_ms_percent")  # of _units.csv


class Shape(NamedTuple):
    """Of the mean waveform of a unit."""
    channel: int  # in the group of the detector: where it is largest
    peak: float  # the lowest value there
    width_ms: float | None  # from the lowest value to the highest one after it. None: that comes later than the waveform ends


def shape_of(wave: np.ndarray, rate: float) -> Shape:
    """wave: [samples x channels]"""
    channel = int(np.argmin(wave.min(axis=0)))
    y = wave[:, channel]
    low = int(np.argmin(y))
    high = low + int(np.argmax(y[low:]))
    return Shape(channel, float(y[low]), None if high >= len(y) - 1 else 1000 * (high - low) / rate)


class Numbers(NamedTuple):
    unit: int
    spikes: int
    rate_hz: float
    now_hz: float
    short_percent: float | None  # of the intervals, that are below SHORT_MS. None: there is no interval yet
    intervals: np.ndarray  # how many of each length, up to INTERVALS_MS


class _Unit:
    def __init__(self):
        self.spikes = self.short = 0
        self.sum, self.last = 0.0, None
        self.intervals, self.newest = np.zeros(INTERVALS_MS, np.int64), deque()


class Units:
    def __init__(self, rate: float, since: int = 0):
        """since: the sample from which on spikes got a unit."""
        self.rate, self.since = rate, since
        self._units: dict[int, _Unit] = {}

    def add(self, unit: int, at: int, value: float = 0.0) -> None:
        """A spike of a unit, or one that fits none (0), which does not count. In the order in which they come."""
        if not unit or at <= self.since:
            return
        u = self._units.setdefault(unit, _Unit())
        if u.last is not None:
            ms = 1000 * (at - u.last) / self.rate
            u.short += ms < SHORT_MS
            if 0 <= ms < INTERVALS_MS:
                u.intervals[int(ms)] += 1
        u.spikes, u.sum, u.last = u.spikes + 1, u.sum + value, at
        u.newest.append(at)
        while u.newest[0] < at - NOW_S * self.rate:
            u.newest.popleft()

    def numbers(self, end: int) -> list[Numbers]:
        """Up to the sample `end`."""
        seconds, first = (end - self.since) / self.rate, end - NOW_S * self.rate
        out = []
        for unit, u in sorted(self._units.copy().items()):
            n = u.spikes
            out.append(Numbers(unit, n, n / max(seconds, 1e-9), sum(at >= first for at in list(u.newest)) / max(min(seconds, NOW_S), 1e-9),
                               100 * u.short / (n - 1) if n > 1 else None, u.intervals.copy()))
        return out

    def rows(self, detector: str, electrodes: str, end: int, waves: dict, unit_of_values: str) -> list[tuple]:
        """The lines of _units.csv. waves: the mean waveform of each unit [samples x channels]; the peak is the mean of the values that came with the spikes."""
        out = []
        for n in self.numbers(end):
            width = shape_of(waves[n.unit], self.rate).width_ms if n.unit in waves else None
            out.append((detector, electrodes, n.unit, n.spikes, f"{n.rate_hz:.4g}", f"{self._units[n.unit].sum / n.spikes:.4g}", unit_of_values,
                        "" if width is None else f"{width:.3f}", "" if n.short_percent is None else f"{n.short_percent:.3g}"))
        return out
