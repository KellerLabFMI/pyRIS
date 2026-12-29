"""Cuts recordings out of the endless stream of samples: which samples belong to which recording is decided here only.

A recording begins `pre` samples before the trigger channel goes high and ends `post` samples after it has gone low.
Every rise is a recording of its own. If the signal rises again within the `post` samples, both get all their samples: the
last ones of one recording are then also the first ones of the next. Between two files of the same recording (`follows`) nothing is
missing, however few samples are wanted before and after.

If the main program goes on scanning between two files, the next one begins with the first image of its file, not `pre` samples before the rise: see movements.py.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

import numpy as np

from .movements import CannotCount, Movements


@dataclass(eq=False)
class Part:
    rise: int  # sample number since the start of listening
    first: int  # first sample that belongs to it
    follows: bool  # the signal was low only for a moment: next file of the same recording of the main program
    whole: bool  # False: the signal was high already when listening started
    fall: int | None = None
    end: int | None = None  # first sample that does not belong to it any more
    next: int = field(default=0)  # next sample to give out
    counted: bool = False  # it begins with the first image of a file of the main program
    why: str = ""  # it should, but does not


class Splitter:
    COUNTS_S = 5.0  # so late the signal may say that there is a new file of images

    def __init__(self, trigger: int, threshold: float, pre: int, post: int, gap: int, galvo: int | None = None, rate: float = 0.0):
        """All times in samples. gap: a rise so soon after the last fall `follows`. galvo: the channel with the frame galvo, sampled with this rate."""
        self.galvo, self.rate = galvo, rate
        self._moves: Movements | None = None  # of the recording that runs
        self._moves_of: Part | None = None
        self.trigger, self.threshold = trigger, threshold
        self.pre, self.post = pre, post  # may be changed at any time
        self.gap = gap
        self.pos = 0
        self._fall = self._ended = None  # the last fall, and the first sample that does not belong to the recording of it any more
        self.open: list[Part] = []
        self._high = None
        self._kept: deque = deque()  # (number of its first sample, block): the newest ones, at least `pre` samples
        self._told: list[tuple] = []  # by cut()

    def feed(self, block: np.ndarray, level: np.ndarray | None = None) -> list[tuple]:
        """("start", part), ("fall", part), ("data", part, samples) and ("end", part), in the order in which to do them.
        level: whether the trigger is high at each sample, if that is not to be read from the trigger channel. The samples from before a start come
        in the pieces in which they are kept: putting them together would hold up the caller. Nobody changes them any more, so they need no copy."""
        out, self._told = self._told, []
        if level is None:
            level = block[:, self.trigger] > self.threshold
        if not len(level):
            return out
        first = self._kept[0][0] if self._kept else self.pos
        self._kept.append((self.pos, block.copy()))
        if self._high is None:
            self._high = bool(level[0])
            if self._high:
                self._start(out, 0, first, whole=False)
        if self._moves is not None:
            self._moves.feed(self.pos, block[:, self.galvo])
        before = np.concatenate([[self._high], level[:-1]])
        for i in np.flatnonzero(level != before):
            at = self.pos + int(i)
            if level[i]:
                self._start(out, at, first)
            else:
                part = next(p for p in reversed(self.open) if p.fall is None)
                part.fall, part.end = at, at + self.post
                self._fall, self._ended = at, part.end
                out.append(("fall", part))
        self._high = bool(level[-1])
        self.pos += len(block)
        for part in list(self.open):
            end = self.pos if part.end is None else min(part.end, self.pos)
            if end > part.next:
                out += [("data", part, b[max(0, part.next - at):end - at]) for at, b in self._kept if at < end and at + len(b) > part.next]
                part.next = end
            if part.end is not None and self.pos >= part.end:
                self.open.remove(part)
                out.append(("end", part))
        needed = self.pos - self.pre
        if self._fall is not None and self.pos - self._fall <= self.gap:  # the next file may still come
            needed = min(needed, self._ended)
        elif self._moves is not None and not self.open:  # the recording is over
            self._moves = self._moves_of = None
        if self._moves is not None and self._moves.plan:
            needed = min(needed, self.pos - round(self.COUNTS_S * self.rate))
        while self._kept and self._kept[0][0] + len(self._kept[0][1]) <= needed:
            self._kept.popleft()
        return out

    @property
    def waits(self) -> bool:
        """A recording is open, or its next file may still come."""
        return bool(self.open) or self._fall is not None and self.pos - self._fall <= self.gap

    def cut(self) -> None:
        """What is open ends with the next sample, although the signal stays high: that is the rise of another recording."""
        for part in self.open:
            if part.fall is None:
                part.fall, part.end = self.pos, self.pos + self.post
                self._told.append(("fall", part))
        self._high, self._fall, self._ended = False, self.pos, self.pos + self.post

    def convert(self, how) -> None:
        """how(samples): the scale of the samples that come from now on is another one. Not while a recording is open."""
        self._kept = deque((at, how(b)) for at, b in self._kept)

    def _start(self, out, at, first, whole=True):
        follows = self._fall is not None and at - self._fall <= self.gap
        begin = max(first, min(at - self.pre, self._ended) if follows else at - self.pre)
        part = Part(rise=at, first=begin, next=begin, follows=follows, whole=whole)
        if self.galvo is not None:
            self._count(part, first)
        self.open.append(part)
        out.append(("start", part))

    # ---- files that begin with an image (movements.py)
    def images(self, rise: int, plan: list[int]) -> None:
        """What the main program says about the recording to which the file with this rise belongs: with how many movements of the galvo each file begins."""
        if self._moves is not None and self._moves_of is not None and self._moves_of.rise == rise:
            self._moves.plan = list(plan)

    def _count(self, part: Part, first: int) -> None:
        """first: the first sample that is there."""
        old = self._moves
        if part.follows and old is not None and old.plan:
            try:
                sample, before, low = old.next_file()
                sample = self._exactly(sample, old.step, low)
                if not first <= sample <= part.rise:
                    raise CannotCount("the signal came too late")
                part.first = part.next = sample
                part.counted = True
                self._moves, self._moves_of = old.after(sample, before, old.plan), part
                return
            except CannotCount as error:
                part.why = str(error)
        # also after a count that failed: the next file is not counted from here, but refused, because the galvo is not at rest
        self._moves, self._moves_of = Movements(self.rate), part
        if part.follows and old is not None:
            self._moves.plan = old.plan
        for at, b in self._kept:
            if at + len(b) > part.first:
                self._moves.feed(max(at, part.first), b[max(0, part.first - at):, self.galvo])

    def _exactly(self, sample: int, step: int, low: float) -> int:
        """The first of the samples between two that were counted."""
        while step > 1 and (v := self._volt(sample - 1)) is not None and v < low:
            sample, step = sample - 1, step - 1
        return sample

    def _volt(self, sample: int) -> float | None:
        return next((float(b[sample - at, self.galvo]) for at, b in self._kept if at <= sample < at + len(b)), None)
