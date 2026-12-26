"""The rules of the training: samples of the inputs go in, what happens comes out. Its only clock are the samples, so a test can play an hour at once.

A trial begins with a signal at an input or after a random pause. After a delay a window opens in which the first lick counts. What the mouse gets for it, or for no
lick, says the kind of the trial. This covers the tasks of the lab's LabVIEW programs: docs/training.md says which settings stand for which.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field

import numpy as np

from .settings import SPOUTS, WATER, after


@dataclass(frozen=True)
class Event:
    at: int  # sample since the start of listening
    what: str  # signal | trial | lick | give | left out | end
    trial: int = 0  # its number, 0: outside of the trials
    kind: str = ""
    which: str = ""  # spout, output, or how the trial ended
    why: str = ""


@dataclass
class _Trial:
    number: int
    kind: dict
    index: int
    opens: float
    closes: float
    open: bool = False
    lick: str = ""
    more: deque = field(default_factory=deque)  # samples at which more is given


class Steady:
    """True or false only after it was so for `hold` samples: not a glitch, not the passage to a higher level."""

    def __init__(self, hold: int):
        self.hold = max(1, hold)
        self._before = np.ones(self.hold - 1, bool)
        self.now = True  # what is there already at the start is not new

    def feed(self, raw: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Samples of this block at which it became true, and at which it became false."""
        many = np.concatenate([[0], np.cumsum(np.concatenate([self._before, raw]))])
        last = many[self.hold:] - many[:-self.hold]  # of the last `hold` samples, how many are true
        if self.hold > 1:
            self._before = np.concatenate([self._before, raw])[-(self.hold - 1):]
        sure = np.where((last == self.hold) | (last == 0), np.arange(len(raw)), -1)
        sure = np.maximum.accumulate(sure)
        state = np.where(sure >= 0, last[sure] > 0, self.now)
        before = np.concatenate([[self.now], state[:-1]])
        self.now = bool(state[-1])
        return np.flatnonzero(state & ~before), np.flatnonzero(before & ~state)


class Licks:
    """When the tongue touches one spout."""

    HOLD_S = 0.001
    NEXT_S = 0.05  # a mouse licks about 7 times per second; sooner it is the contact that bounces
    MEAN_S = 50.0  # of the last so many seconds, for a detector that drifts

    def __init__(self, s: dict, column: int, rate: float):
        self.counts, self.threshold, self.column, self.rate = s["counts"], float(s["threshold_v"]), column, rate
        self._steady = Steady(round(self.HOLD_S * rate))
        self._last = -math.inf
        self._means: deque = deque()  # (samples, median) of the last blocks
        self._n = 0

    def feed(self, block: np.ndarray, first: int) -> list[int]:
        v = block[:, self.column]
        if self.counts == "above":
            touches = v > self.threshold
        elif self.counts == "below":
            touches = v < self.threshold
        else:
            mean = float(np.median([m for _, m in self._means])) if self._n >= self.rate else math.nan
            touches = np.abs(v - mean) > self.threshold  # nothing in the first second
            self._means.append((len(v), float(np.median(v))))
            self._n += len(v)
            while self._n - self._means[0][0] > self.MEAN_S * self.rate:
                self._n -= self._means.popleft()[0]
            if math.isnan(mean):
                return []
        out = []
        for i in self._steady.feed(touches)[0].tolist():
            if first + i - self._last >= self.NEXT_S * self.rate:
                self._last = first + i
                out.append(first + i)
        return out


class Task:
    SIGNAL_S = 0.005  # a signal has to stay that long

    def __init__(self, s: dict, channels: list[str], rate: float, first: int = 0, rng=None):
        """s: from settings.joined(), without problems (settings.problems). channels: of the blocks. first: the sample with which the training begins."""
        self.s, self.rate, self.pos = s, rate, first
        self.rng = rng or np.random.default_rng()
        self.licks = {p: Licks(s["licks"][p], channels.index(s["licks"][p]["channel"]), rate) for p in SPOUTS if s["licks"][p]["counts"] != "off"}
        self.signals = [(channels.index(k["channel"]), float(k["from_v"]), float(k["to_v"]), Steady(round(self.SIGNAL_S * rate))) for k in s["kinds"]] \
            if s["starts"] == "signal" else []
        self.trials = self.water = 0
        self.trial: _Trial | None = None
        self.done = False  # the highest number of rewards was given
        self._more = after(s["more_after_s"]) if s["decides"] == "always" and s["starts"] != "none" else []
        self._outside_from = first  # outside of the trials licks count from here on
        self._rests_until = first  # and no trial begins before
        self._given = dict.fromkeys(s["outputs"], -math.inf)  # when it was last opened
        self._out: list[Event] = []
        self._starts_at = first + self._pause() if s["starts"] == "time" else math.inf

    # ------------------------------------------------------------------ in and out
    def feed(self, block: np.ndarray) -> list[Event]:
        """All inputs, [samples x channels], in turn. Returns what happened, in its order."""
        n, first = len(block), self.pos
        if not n:
            return []
        seen = [(at, 1, "lick", p) for p, licks in self.licks.items() for at in licks.feed(block, first)]
        for k, (column, low, high, steady) in enumerate(self.signals):
            v = block[:, column]
            on, off = steady.feed((v >= low) & (v <= high))
            seen += [(first + i, 0, "off", k) for i in off.tolist()] + [(first + i, 0, "on", k) for i in on.tolist()]
        for at, _, what, which in sorted(seen, key=lambda e: e[:2]):
            self._until(at)
            if self.done:
                break
            if what == "lick":
                self._lick(at, which)
            elif what == "on":
                self._signal(at, which)
            elif self.trial is not None and self.trial.index == which and self.s["while_on"]:
                self._end(at, "signal over")
        self.pos = first + n
        self._until(self.pos - 1)
        out, self._out = self._out, []
        return out

    def _until(self, at: int) -> None:
        """All that is due up to this sample."""
        while not self.done:
            t = self.trial
            due = self._starts_at if t is None else t.opens if not t.open else t.more[0] if t.more else t.closes
            if due > at:
                return
            due = int(due)
            if t is None:
                share = np.array([float(k["share"]) for k in self.s["kinds"]])
                self._begin(due, int(self.rng.choice(len(share), p=share / share.sum())))
            elif not t.open:
                self._open(due)
            elif t.more:
                t.more.popleft()
                self._give(due, t.kind["none"], float(t.kind["none_chance"]), "more")
                if not t.more and not self.done:
                    self._end(due, "given")
            else:
                self._decide(due)

    def _say(self, at, what, which="", why="") -> None:
        t = self.trial
        self._out.append(Event(at, what, t.number if t else 0, t.kind["name"] if t else "", which, why))

    def by_hand(self, what: str) -> list[Event]:
        """Water or a puff that a person gives now."""
        self._put(self.pos, what, "by hand")
        out, self._out = self._out, []
        return out

    # ------------------------------------------------------------------ trials
    def _pause(self) -> int:
        low, high = map(float, self.s["pause_s"])
        return round(self.rng.uniform(low, high) * self.rate)

    def _signal(self, at, k) -> None:
        if self.trial is not None or at < self._rests_until:
            self._out.append(Event(at, "signal", 0, self.s["kinds"][k]["name"], "", "during a trial" if self.trial else "too soon after a trial"))
            return
        self._begin(at, k)

    def _begin(self, at, k) -> None:
        self.trials += 1
        opens = at + round(float(self.s["delay_s"]) * self.rate)
        window = float(self.s["window_s"])
        self.trial = _Trial(self.trials, self.s["kinds"][k], k, opens, opens + round(window * self.rate) if window else math.inf)
        self._say(at, "trial")
        if self.s["starts"] == "time" and self.s["outputs"]["cue"]["line"]:
            self._give(at, "cue", 1.0, "trial")

    def _open(self, at) -> None:
        t, always = self.trial, self.s["decides"] == "always"
        t.open = True
        if always:
            due = at
            for wait in self._more:
                due += round(wait * self.rate)
                t.more.append(due)
            t.closes = at
            self._give(at, t.kind["none"], float(t.kind["none_chance"]), "always")
            if not t.more and not self.done:
                self._end(at, "given")
            return
        water = next((t.kind[p] for p in (*self.licks, "none") if t.kind[p] in WATER), "")
        if water and self._chance(float(self.s["free_chance"])):
            t.closes = at
            self._give(at, water, 1.0, "free")
            if not self.done:
                self._end(at, "free")

    def _decide(self, at) -> None:
        t = self.trial
        p = t.lick or "none"
        self._give(at, t.kind[p], float(t.kind[f"{p}_chance"]), f"lick {p.upper()}" if t.lick else "no lick")
        if not self.done:
            self._end(at, f"lick {p.upper()}" if t.lick else "no lick")

    def _end(self, at, how) -> None:
        self._say(at, "end", how)
        closes = self.trial.closes
        self._outside_from = max(at, closes) if closes < math.inf else at
        self.trial = None
        if self.s["starts"] == "time":
            self._starts_at = at + self._pause()
        else:
            self._rests_until = at + round(float(self.s["pause_s"][0]) * self.rate)

    # ------------------------------------------------------------------ licks
    def _lick(self, at, p) -> None:
        t = self.trial
        if t is not None:
            counts = t.open and not t.lick and self.s["decides"] != "always" and (t.closes < math.inf or t.kind[p] != "")  # without an end it waits for the right one
            self._say(at, "lick", p, "" if counts else "not counted")
            if counts:
                t.lick = p
                if self.s["decides"] == "first":
                    self._decide(at)
            return
        outside = self.s["outside"]
        what, counts = outside[p], at >= self._outside_from
        if what == "puff" and at - max(self._given[w] for w in WATER) < float(self.s["drink_s"]) * self.rate:
            counts = False
        self._say(at, "lick", p, "outside" if counts else "not counted")
        if counts:
            self._give(at, what, float(outside[f"{p}_chance"]), "outside")

    # ------------------------------------------------------------------ water and puffs
    def _chance(self, part: float) -> bool:
        return part > 0 and self.rng.random() < part

    def _give(self, at, what, chance, why) -> None:
        if not what:
            return
        if not self._chance(chance):
            self._say(at, "left out", what, f"{why}, by chance")
            return
        o = self.s["outputs"][what]
        if at - self._given[what] < max(float(o["gap_s"]), float(o["ms"]) / 1000) * self.rate:
            self._say(at, "left out", what, f"{why}, too soon after the last one")
            return
        self._put(at, what, why)

    def _put(self, at, what, why) -> None:
        self._given[what] = at
        self._say(at, "give", what, why)
        if what in WATER:
            self.water += 1
            if 0 < int(self.s["most_water"]) <= self.water:
                self.done = True
                if self.trial is not None:
                    self._say(at, "end", "last reward")
                    self.trial = None
