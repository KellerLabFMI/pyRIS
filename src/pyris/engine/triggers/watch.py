"""One trigger that is waited for, with its limits: not before a time, at least so long between two, at most so many in a recording."""

from __future__ import annotations

import math

import numpy as np

from . import finders
from .live import Beside
from .script import Script, needed
from .settings import RECORDING, SCRIPT, TRACE


class Watch:
    """Something that does not wait for a trigger comes at fixed times of the recording: after after_s, and then every gap_s.

    found(sample, seconds) is called for each trigger that counts: its sample, and its time since the start of the recording. If it answers False, nothing
    could be given, and it does not count. failed(words): a script has ended; nothing is found any more.

    lock: that of the owner, in which everything here happens, also what a script answers in its own thread."""

    def __init__(self, t: dict, cfg: dict, names: list[str], rate: float, lock, found, failed=lambda words: None, said=lambda words: None, always: bool = False,
                 live=()):
        """names: the traces of the blocks. live: names of other values that can be used beside them (live.py). always: also while no recording runs."""
        self.t, self.rate, self.always = t, rate, always
        self.times = self.left_out = 0  # in this recording
        self._lock, self._found, self._failed = lock, found, failed
        self._start: int | None = None  # of this recording or the last one
        self._going = self._over = False
        self._last = -math.inf
        self._finder = self._script = None
        self._regular = t["starts"] == RECORDING
        self._columns, self._beside, everything = None, None, [*names, *live]  # columns of the blocks that count, None: all
        if self._regular:
            return
        if t["starts"] in (SCRIPT, TRACE):
            uses = [everything[k] for k in needed(t["script"], everything)] if t["starts"] == SCRIPT else [t["channel"]]
            known = {name: k for k, name in enumerate(names)}
            self._columns = [known[u] for u in uses if u in known]
            self._order = np.argsort([k for k, u in enumerate(uses) if u in known] + [k for k, u in enumerate(uses) if u not in known])
            if others := [u for u in uses if u not in known]:
                self._beside = Beside(others)
        if t["starts"] == SCRIPT:
            self._script = Script(t["script"], everything, rate, self._come, self._ended, said)
        else:
            self._finder = finders.make(t, cfg, names if self._columns is None else [t["channel"]], rate)

    def _of(self, block):
        """What this trigger needs: of the block, and of what is known beside it."""
        if self._columns is None:
            return block
        out = block[:, self._columns]
        return out if self._beside is None else np.concatenate([out, self._beside.rows(len(block))], axis=1)[:, self._order]

    @property
    def ready(self) -> bool:
        """A script needs a moment until it runs."""
        return self._script is None or self._script.ready

    def feed(self, block, first: int, start: int | None) -> None:
        """All inputs, in turn. first: number of the first sample; start: sample at which the recording began, None: none runs."""
        with self._lock:
            if self._over:
                return
            self._going = start is not None
            if self._going and start != self._start:
                self._start, self._last = start, -math.inf
                self.times = self.left_out = 0
            if self._regular:
                while self._going and not self._over and (at := self._next()) < first + len(block):
                    self._come(at)
                return
            if self._script is not None:
                self._script.feed(self._of(block), first, start, self.times)
                return
            for i in self._finder.feed(self._of(block)).tolist():
                self._come(first + i)

    def _next(self) -> float:
        """The sample of the next one at fixed times."""
        done = self.times + self.left_out
        if int(self.t["most"]) and done >= int(self.t["most"]):
            return math.inf
        return self._start + round((float(self.t["after_s"]) + done * float(self.t["gap_s"])) * self.rate)

    def _come(self, sample: int) -> None:
        with self._lock:
            inside = self._going and sample >= self._start
            if self._over or not (inside or self.always) or int(self.t["most"]) and self.times >= int(self.t["most"]):
                return
            seconds = (sample - self._start) / self.rate if inside else math.nan
            if inside and seconds < float(self.t["after_s"]) - 0.5 / self.rate:
                return
            # at fixed times the gap is kept already: from one to the next it is a sample less now and then, if it is no whole number of samples
            soon = not self._regular and sample - self._last < float(self.t["gap_s"]) * self.rate - 0.5
            if soon or self._found(sample, seconds) is False:
                self.left_out += 1
                return
            self.times += 1
            self._last = sample

    def _ended(self, words: str) -> None:
        with self._lock:
            if not self._over:
                self._over = True
                self._failed(words)

    def end(self) -> None:
        """Nothing is found any more. Returns at once."""
        with self._lock:
            self._over = True
            if self._script is not None:
                self._script.end()
