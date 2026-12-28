"""Largest step of the galvos (galvo.max_step_v): a longer way is made in several equal steps, each followed by the settle time,
and the laser is dark from the first of them until the mirrors stand still at the end.

With a value that covers the whole range (2 x galvo.limit_v, as entered on all rigs) there is nothing to divide, and Steps.of gives None.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np

from .laser import shutter_ms


@dataclass(frozen=True)
class Steps:
    volts: float  # the largest step of one mirror
    settle: int  # ticks after each step
    dark: int  # ticks until the light is gone after the laser's line has fallen (a shutter closes slowly)
    most: int  # steps of the longest way within the limits

    @classmethod
    def of(cls, galvo: dict, laser: dict, rate_hz: float) -> "Steps | None":
        volts, limit = float(galvo.get("max_step_v", math.inf)), float(galvo["limit_v"])
        if not volts > 0:  # nor what is not a number
            raise ValueError("The largest step of the galvos (galvo.max_step_v) has to be more than 0 V.")
        if volts >= 2 * limit:
            return None
        try:
            dark = math.ceil(shutter_ms(laser)[1] * 1e-3 * rate_hz)
        except ValueError:  # not measured: such a laser is refused elsewhere
            dark = 0
        return cls(volts, max(1, round(float(galvo["settle_us"]) * 1e-6 * rate_hz)), dark, math.ceil(2 * limit / volts))

    def count(self, a, b) -> int:
        """Steps from a to b, at least 1. The mirror with the longer way decides."""
        way = float(np.max(np.abs(np.subtract(b, a))))
        return max(1, math.ceil(way / self.volts - 1e-9))

    def path(self, a, b) -> list[tuple[float, float]]:
        """The places from a to b, without a; the last is b itself."""
        a, b, n = np.asarray(a, float), np.asarray(b, float), self.count(a, b)
        return [tuple(float(v) for v in a + (b - a) * k / n) for k in range(1, n)] + [tuple(float(v) for v in b)]

    def longest(self, volts, round_trip: bool = False) -> int:
        """Most steps between two places that follow each other. round_trip: also from the last to the first."""
        volts = np.asarray(volts, dtype=float).reshape(-1, 2)
        ways = np.diff(np.vstack([volts, volts[:1]]) if round_trip else volts, axis=0)
        return self.count((0.0, 0.0), (np.abs(ways).max(initial=0.0), 0.0))


def divide(table, park, steps: Steps | None, rate_hz: float):
    """The pulse table with every long move divided. A move is begun earlier if the next pulse needs it, and later if the light is still on.
    ValueError if the dark time is too short: nothing is played then. Moves that are short enough stay exactly where they are."""
    if steps is None or not len(table.galvo_t):
        return table
    at, free, times, volts = tuple(park), None, [], []  # free: the tick from which a divided move lets the next one begin
    for t, v in zip(table.galvo_t.tolist(), table.galvo_v.tolist()):
        way = steps.path(at, v)
        need = len(way) * steps.settle
        if len(way) > 1 or (free is not None and t < free):
            k = int(np.searchsorted(table.laser_on, t, side="right"))  # the pulse that comes next
            after = int(table.laser_on[k]) if k < len(table.laser_on) else None
            if after is not None:
                t = min(t, after - need)
            if free is not None:
                t = max(t, free)
            if k:
                t = max(t, int(table.laser_off[k - 1]) + steps.dark)
            if after is not None and t + need > after:
                raise ValueError(f"The mirrors need {len(way)} steps of at most {steps.volts:g} V before the pulse at {after / rate_hz:.3f} s, "
                                 f"{need / rate_hz * 1000:.1f} ms in the dark. Leave more time before it, or allow a larger step (Settings, Galvo).")
        times += [t + i * steps.settle for i in range(len(way))]
        volts += way
        free = times[-1] + steps.settle if len(way) > 1 else None
        at = v
    return replace(table, galvo_t=np.array(times, dtype=np.int64), galvo_v=np.array(volts, dtype=float).reshape(-1, 2))


class HandMoves:
    """Mirrors and laser set by hand while a run plays, as a list of changes at board ticks."""

    def __init__(self, steps: Steps):
        self.steps, self.seen, self.front, self.parked = steps, None, 0, False
        self.t, self.v, self.on = [], [], []

    def _add(self, t: int, v, on: bool) -> None:
        self.t.append(int(t))
        self.v.append(tuple(v))
        self.on.append(bool(on))

    def _go(self, t: int, v, on: bool) -> None:
        s = self.steps
        if not self.t:  # the run begins there
            self._add(t, v, on)
            return
        at, way = self.v[-1], s.path(self.v[-1], v)
        t = max(t, self.t[-1] + s.settle)
        if len(way) > 1:
            if self.on[-1]:
                self._add(t, at, False)
                t += max(1, s.dark)
            for place in way:
                self._add(t, place, False)
                t += s.settle
        if len(way) == 1 or on:
            self._add(t, v, on)

    def at(self, hand, start: int, n: int, park, end: int | None) -> tuple[np.ndarray, np.ndarray]:
        """(volts (2, n), laser on) for n ticks from start on. hand: (x, y, laser), a new one holds from the first tick that nobody has asked
        for yet. end: the tick at which the run parks the mirrors."""
        new = max(start, self.front)
        if hand is not self.seen and start + n > self.front and not self.parked:
            self._go(new, hand[:2], hand[2])
            self.seen = hand
        if end is not None and start + n > end and not self.parked:
            self._go(max(end, new), park, False)
            self.parked = True
        self.front = max(self.front, start + n)
        k = np.clip(np.searchsorted(self.t, np.arange(start, start + n), side="right") - 1, 0, None)
        return np.array(self.v, dtype=float)[k].T, np.array(self.on)[k]
