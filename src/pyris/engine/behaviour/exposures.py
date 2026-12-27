"""When each image of a behaviour camera was really exposed, from the pulse that the camera gives for every exposure. No Qt.

An image arrives after its exposure, the readout and the transfer, and later still if the computer is busy. The pulses are recorded by the auxiliary recorder on the same
computer (auxrec/edges.py). Here each image gets its pulse:

1. The camera starts while the recorder listens already: its first image belongs to the first pulse. From there on they are counted, with the numbers that the driver gives
   the images. If the first pulse was not seen, or the camera gives pulses also while it does not run, the pulse is taken that fits with the shortest way: that may be
   wrong by whole images, so it is said (`certain`).
2. The time from the end of a pulse to the arrival of its image is never shorter than readout and transfer. An image can be late, but the next ones catch up again. If all that
   follow stay late by the time of one image, an image was lost that the driver did not notice, and the count goes on by one more.

The exposures without an image are the lost ones. Nothing here touches the images and their times of arrival, and nobody waits for it.
"""

from __future__ import annotations

import array
from typing import NamedTuple

import numpy as np

from ..auxrec.edges import TRIGGER, EdgeHearer, place
from ..auxrec.start_signal import forget
from .eyefile import _File

EARLY_S = 0.003  # the times of the board are known on the clock of the computer to about this: an image may seem to come so much before the end of its exposure
SETTLED_S = 0.5  # images that come so long after a jump show whether it was a lost image
FREE_RUN = 5  # a pulse so few periods before the camera was started: it gives them all the time
RISE_S = 0.1  # the start signal as this program and as the recorder saw it are not further apart
KEPT = 20_000  # images that are kept for the next recording
MANY = 300_000


class Row(NamedTuple):
    """One exposure. index: which image it is of the recording, -1: none. on_ms, off_ms: from the start signal. arrived: time of arrival."""
    index: int
    on_ms: float
    off_ms: float
    arrived: float


class Match(NamedTuple):
    rows: list
    certain: bool
    by_board: bool  # the times count from the start signal as the recorder saw it, not as this program did
    delay_ms: tuple  # from the end of the exposure to the arrival: shortest, median, longest
    exposure_ms: float
    without: int  # images of the recording whose pulse is not known


def align(number: np.ndarray, arrived: np.ndarray, off: np.ndarray, period: float, first: int | None, least: float = np.inf) -> tuple[np.ndarray, float, int]:
    """(which pulse belongs to each image, -1: it is not known yet; shortest way from the end of a pulse to the arrival; the pulse of the first image)
    first: the pulse of the first image, None: not known; least: the shortest way as it is known from before."""
    count = number - number[0]
    if first is None:
        tolerance = min(EARLY_S, period / 3)
        some = slice(0, 2000)
        late = np.searchsorted(off, arrived[some] + tolerance, "right") - 1 - count[some]  # the newest pulse that was over by then
        first = int(late.min())
    k = count + first
    there = (k >= 0) & (k < len(off))
    pulse = np.full(len(k), -1)
    if not there.any():
        return pulse, least, first
    way = arrived[there] - off[k[there]]
    settled = max(10, round(SETTLED_S / period))
    ahead = np.minimum.accumulate(way[::-1])[::-1]  # the shortest way of this image and all later ones
    if len(ahead) > settled:
        ahead[-settled:] = np.minimum(ahead[-settled:], ahead[-settled - 1])
    else:
        ahead[:] = ahead[0]
    least = min(least, float(ahead[0]))
    lost = np.maximum(0, np.floor((ahead - least) / period + 0.5)).astype(int)
    found = k[there] + lost
    pulse[there] = np.where(found < len(off), found, -1)
    return pulse, least, first


class Exposures:
    """The pulses of one camera and its images, since it was started."""

    def __init__(self, teller: str, channel: str, low: bool = False):
        """teller: start_signal.name_for() of the recorder; channel: its channel with the pulses; low: the line is low during the exposure."""
        self.channel, self._low = channel, low
        self._places = place(teller, channel), place(teller, TRIGGER)
        self._pulses, self._trigger = map(EdgeHearer, self._places)
        self.problem = ""  # why no pulses are known now
        self._known = 0.0
        self.begin(0.0)
        self._forget_pulses()

    def begin(self, zero: float) -> None:
        """The camera is started at this time."""
        self._zero = zero
        self._number, self._file, self._index = (array.array("q") for _ in range(3))
        self._arrived = array.array("d")
        self._first, self._least, self._certain = None, np.inf, True  # which pulse the first of the images has; not known yet
        self._anchored = False

    def close(self, simulated: bool) -> None:
        """The program ends. simulated: nobody else has these pulses."""
        if simulated:
            for name in self._places:
                forget(name)

    def _forget_pulses(self) -> None:
        self._on, self._off = np.zeros((0, 2)), np.zeros((0, 2))  # [sample, time]
        self._half: tuple | None = None  # one that has begun
        self._rises = np.zeros((0, 2))
        self._rate, self._since = 1.0, np.inf

    def arrived(self, images) -> None:
        """images: (number of the driver, time of arrival, file or 0, index in the recording, ...) of each, oldest first."""
        for number, t, file, index, *_ in images:
            self._number.append(number)
            self._arrived.append(t)
            self._file.append(file)
            self._index.append(index)

    def look(self) -> None:
        """Takes what the recorder has told since. Several times a second."""
        edges, known, since, self.problem = self._pulses.look()
        rises, _, _, _ = self._trigger.look()
        if self.problem:
            return
        if since is not None:
            if len(self._off):  # the recorder began anew: what comes now cannot be counted on
                there = len(self._number)
                self.begin(self._zero)
                self._certain = not there
            self._forget_pulses()
            self._since = since
        self._known, self._rate = known, edges.rate
        up = np.flatnonzero(rises.up)
        self._rises = np.concatenate([self._rises, np.column_stack([rises.samples[up], rises.times[up]])])[-1000:]
        on, off = [], []
        for sample, t, high in zip(edges.samples.tolist(), edges.times.tolist(), (edges.up != self._low).tolist()):
            if high:
                self._half = sample, t
            elif self._half is not None:
                on.append(self._half)
                off.append((sample, t))
                self._half = None
        if on:
            self._on, self._off = np.concatenate([self._on, on]), np.concatenate([self._off, off])

    def known(self, until: float) -> bool:
        """Is everything known up to this time, or will it never be?"""
        return bool(self.problem) or self._known > until

    @property
    def period(self) -> float:
        return float(np.median(np.diff(self._on[-1000:, 1]))) if len(self._on) > 2 else 0.0

    def _anchor(self) -> None:
        """The first pulse after the start of the camera is that of its first image."""
        after = int(np.searchsorted(self._on[:, 1], self._zero))
        free_running = after > 0 and self._on[after - 1, 1] > self._zero - FREE_RUN * self.period
        self._certain = self._certain and self._since < self._zero and not free_running
        self._first = after + self._number[0] if self._certain else None  # the driver counts from 0: those before were lost
        self._anchored = True

    def _align(self) -> np.ndarray:
        period = self.period
        if not period or not self._number:
            return np.full(len(self._number), -1)
        if not self._anchored:
            self._anchor()
        pulse, self._least, self._first = align(np.array(self._number), np.array(self._arrived), self._off[:, 1], period, self._first, self._least)
        if self._least < -min(EARLY_S, period / 3) - 1 / self._rate:  # images before their exposure: they do not belong to these pulses
            self._certain = False
        return pulse

    def match(self, file: int, rise: float) -> Match | None:
        """The exposures of this recording, whose start signal rose at this time. None: there are no pulses at all for it."""
        pulse, mine = self._align(), np.array(self._file) == file
        known = np.flatnonzero(mine & (pulse >= 0))
        without = int(mine.sum()) - len(known)
        if not len(known):
            return None
        image_of = {int(pulse[i]): i for i in known}
        near = np.abs(self._rises[:, 1] - rise)
        by_board = bool(len(near)) and near.min() < RISE_S
        ms = (lambda edge: 1000 * (edge[0] - self._rises[near.argmin(), 0]) / self._rate) if by_board else (lambda edge: 1000 * (edge[1] - rise))
        rows = []
        for p in range(min(image_of), max(image_of) + 1):
            i = image_of.get(p)
            rows.append(Row(-1, ms(self._on[p]), ms(self._off[p]), np.nan) if i is None else
                        Row(self._index[i], ms(self._on[p]), ms(self._off[p]), self._arrived[i]))
        way = 1000 * (np.array(self._arrived)[known] - self._off[pulse[known], 1])
        exposure = 1000 * float(np.median(self._off[pulse[known], 0] - self._on[pulse[known], 0])) / self._rate
        return Match(rows, self._certain, by_board, (float(way.min()), float(np.median(way)), float(way.max())), exposure, without)

    def tidy(self) -> None:
        """Lets go of what no recording needs any more. Not during one."""
        if len(self._number) <= KEPT:
            if not self._number and len(self._on) > KEPT:
                self._on, self._off = self._on[-KEPT:], self._off[-KEPT:]
            return
        pulse = self._align()
        known = np.flatnonzero(pulse[:-KEPT // 2] >= 0)
        if not len(known) or self._first is None:
            if len(self._number) > MANY:  # no pulses for so long
                self.begin(self._zero)
                self._certain = False
            return
        i, p = int(known[-1]), int(pulse[known[-1]])
        for name in ("_number", "_arrived", "_file", "_index"):
            setattr(self, name, getattr(self, name)[i:])
        self._on, self._off, self._first = self._on[p:], self._off[p:], 0


class ExposuresWriter(_File):
    """image: which one of the recording, counted from 0, as in the other files; empty for an exposure whose image was lost. on_ms, off_ms: begin and end of the exposure, since the start signal rose. arrived_ms: as ms in the file with the times."""

    def write(self, match: Match, rise: float) -> None:
        self._put(b"image,on_ms,off_ms,arrived_ms\r\n", "".join(
            f"{r.index if r.index >= 0 else ''},{r.on_ms:.3f},{r.off_ms:.3f},"
            f"{'' if r.index < 0 else f'{1000 * (r.arrived - rise):.3f}'}\r\n" for r in match.rows).encode())
