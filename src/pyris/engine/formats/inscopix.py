"""Inscopix .isxd: images of a miniscope, and what was recorded beside them (GPIO), as Inscopix Data Processing writes them. Cells and their events, which are
.isxd too, are results (engine/results.py).

  images   one after the other. At the end of the file are details as JSON, a zero, and the length of them in 8 bytes
           straight from the microscope (hasFrameHeaderFooter): 5120 bytes before and after each image, with the state of the microscope in bits 4 to 11 of
           each number of 16 bits. The focus of the image is in numbers 1270 and 1271
  events   20 bytes for each value that is not that of before: time in µs (8 bytes), channel (8), value (4, a decimal)

An image that was lost is named in the details and is not in the file. The clock is the same in all files of a session, so that the inputs find their images.

This was found out from the files themselves; no code of Inscopix is in here.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .. import foreign
from .other import File, Part
from .pieces import MOST_CHANNELS, Piece, Pieces, lines_of

IMAGES, CELLS, INPUTS, EVENTS = 0, 1, 3, 5  # "type" in the details
OTHER = {2: "a video of the behaviour", 4: "a single image", 6: "metrics", 7: "the movement of the head (IMU)", 8: "blood vessels"}
NUMBERS = {0: np.dtype("<u2"), 1: np.dtype("<f4"), 2: np.dtype("u1")}
MOST_DETAILS = 1 << 28
AROUND = 5120  # bytes before, and after, each image
FOCUS = 1270
MOST_PLANES = 16
LOOKED_AT = 60  # images, to see whether the focus goes round
EVENT = np.dtype([("us", "<i8"), ("channel", "<i8"), ("value", "<f4")])
WORDS = "By the clock of the microscope"


@dataclass
class Details:
    about: dict
    size: int  # bytes of the numbers before them

    @property
    def kind(self) -> int:
        return int(self.about.get("type", -1))

    @property
    def period(self) -> float:
        return _ratio(self.about["timingInfo"]["period"])

    @property
    def times(self) -> int:
        return int(self.about["timingInfo"]["numTimes"])

    @property
    def start(self) -> float:
        """s since 1970"""
        t = self.about["timingInfo"]["start"] if "timingInfo" in self.about else self.about["global times"][0]
        return _ratio(t["secsSinceEpoch"])

    @property
    def end(self) -> float:
        return self.start + self.times * self.period if "timingInfo" in self.about else _ratio(self.about["global times"][-1]["secsSinceEpoch"])

    @property
    def shape(self) -> tuple[int, int]:
        n = self.about["spacingInfo"]["numPixels"]
        return int(n["y"]), int(n["x"])

    def edges(self, axis: str) -> tuple[float, float]:
        """(begin of the first pixel, width of one), by the scale that all files of a session have in common."""
        s = self.about["spacingInfo"]
        return _ratio(s["topLeft"][axis]), _ratio(s["pixelSize"][axis])


def _ratio(x) -> float:
    return float(x["num"]) / float(x["den"])


def details(path) -> Details:
    """ValueError if it is damaged."""
    path = Path(path)
    size = path.stat().st_size
    try:
        with open(path, "rb") as f:
            f.seek(max(0, size - 8))
            n = int.from_bytes(f.read(8), "little")
            if not 0 < n <= min(size - 9, MOST_DETAILS):
                raise ValueError("no details at its end")
            f.seek(size - 9 - n)
            about = json.loads(f.read(n))
        if not isinstance(about, dict) or not isinstance(about.get("type"), int):
            raise ValueError("no kind")
    except (ValueError, RecursionError) as error:
        raise ValueError(f"{path.name} is damaged, or was cut off: {foreign.words(error)[:200]}") from None
    return Details(about, size - 9 - n)


def kind(path) -> int:
    """-1: not known."""
    try:
        return details(path).kind
    except (OSError, ValueError):
        return -1


def _not_there(timing: dict, n: int) -> list[set]:
    """The images that may not be in the file: lost ones, and with them those that were cut out."""
    def places(name):
        out = set()
        for x in timing.get(name) or ():
            a, b = (x[0], x[-1]) if isinstance(x, list) and x else (x, x)
            out.update(range(max(0, int(a)), min(n - 1, int(b)) + 1))
        return out
    lost = places("dropped")
    return [lost, lost | places("cropped"), lost | places("cropped") | places("blank"), set()]


class InscopixFile(File):
    by_lines = True

    def __init__(self, path):
        super().__init__(path)
        d = details(self.path)
        if d.kind in (CELLS, EVENTS):
            raise ValueError(f"{self.path.name} holds cells that were found in a recording. Open the recording: they are shown with it.")
        if d.kind == INPUTS:
            self.ready()
            return
        if d.kind != IMAGES:
            raise ValueError(f"{self.path.name} holds {OTHER.get(d.kind, 'something')}, which pyRIS cannot show.")
        about, timing = d.about, d.about["timingInfo"]
        if about.get("dataType") not in NUMBERS:
            raise ValueError(f"{self.path.name}: the kind of its numbers is not known.")
        (h, w), dtype, n = d.shape, NUMBERS[about["dataType"]], d.times
        self._around = AROUND if about.get("hasFrameHeaderFooter") else 0
        self._record = h * w * dtype.itemsize + 2 * self._around
        if min(h, w, n) < 1 or n > 1 << 32:
            raise ValueError(f"{self.path.name} has no images.")
        written = d.size // self._record
        lost = next((s for s in _not_there(timing, n) if n - len(s) == written), None)
        notes = []
        if lost is None:  # cut off
            lost = _not_there(timing, n)[0]
            lost |= set(range(min(n, written + len(lost)), n))
            notes.append("the file is not complete: its last images are missing")
        there = np.ones(n, bool)
        there[list(lost)] = False
        self._place = np.where(there, np.cumsum(there) - 1, -1)
        if self._place.max(initial=-1) >= written:
            raise ValueError(f"{self.path.name} is damaged: it names {n - len(lost):,} images and has {written:,}.")
        self._bytes = np.memmap(self.path, "u1", "r", shape=(written, self._record)) if written else np.zeros((0, self._record), "u1")
        self.focus: tuple = ()
        channels, depths, step = ["channel 1"], 1, 0.0
        microscope = (about.get("extraProperties") or {}).get("microscope") or {}
        dual = microscope.get("dualColor") or {}
        if self._around and isinstance(dual, dict) and dual.get("enabled") and dual.get("mode") == "multiplexing":
            channels = ["images 1, 3, 5, …", "images 2, 4, 6, …"]
            notes.append("two colors in turn: the file does not say in words which images are green and which are red")
        elif self._around and (planes := self._planes(there)):
            depths, self.focus = len(planes), planes
            steps = np.diff(planes)
            step = float(steps[0]) if np.ptp(steps) == 0 else 0.0
            notes.append(f"electronic focus of the planes: {', '.join(f'{p:g}' for p in planes)} µm")
        turn = len(channels) * depths
        times = -(-n // turn)
        self._channels, self._depths, self._dtype = len(channels), depths, dtype
        missing = {(int(i) // turn, int(i) % turn) for i in np.flatnonzero(self._place < 0)} | {(times - 1, k) for k in range((n - 1) % turn + 1, turn)}
        if len(channels) > 1:  # a time without one of its colors is without both, so that the colors stay in step
            missing = {(t, 0) for t, _ in missing}
        period = d.period
        self.parts = [Part(h, w, dtype, channels, times=times, depths=depths, step_um=step, hz=1 / (period * turn) if period > 0 else 0.0, missing=missing, notes=notes)]
        self.ready()

    def _planes(self, there) -> tuple[float, ...]:
        """The focus of each plane, if it goes round between some."""
        which = np.unique(np.r_[np.arange(min(LOOKED_AT, len(there))), np.linspace(0, len(there) - 1, LOOKED_AT).astype(int)])
        which = which[there[which]]
        two = np.array([self._bytes[self._place[i], 2 * FOCUS:2 * FOCUS + 4].copy().view("<u2") for i in which]).reshape(-1, 2) >> 4 & 0xff
        focus = two[:, 0] + 256 * two[:, 1]
        for n in range(2, MOST_PLANES + 1):
            later = which >= n  # the first round can begin with another one
            if later.sum() < n:
                break
            turn = [set(focus[later & (which % n == k)].tolist()) for k in range(n)]
            if all(len(t) == 1 for t in turn) and len(set.union(*turn)) == n:
                return tuple(float(t.pop()) for t in turn)
        return ()

    def plane(self, part, channel, time, depth, y0, y1):
        k = self._place[time * self._channels * self._depths + (channel if self._channels > 1 else depth)]
        a = self._around + y0 * part.width * self._dtype.itemsize
        some = self._bytes[k, a:a + (y1 - y0) * part.width * self._dtype.itemsize]
        return np.frombuffer(some.tobytes(), self._dtype).reshape(y1 - y0, part.width)


def open_file(path) -> InscopixFile:
    return InscopixFile(path)


# ---------------------------------------------------------------------- moments
def values_of(path, d: Details) -> list[tuple[str, np.ndarray, np.ndarray]]:
    """(name, times in s from the start of the file, values) of each channel of a file of inputs or events."""
    names, counts = [foreign.words(c) for c in d.about["channel list"]], [int(n) for n in d.about["numSamples"]]
    kinds = d.about.get("signalTypes") or [0]
    if len(names) != len(counts) or len(names) > MOST_CHANNELS or min(counts, default=0) < 0 or sum(counts) * EVENT.itemsize != d.size or any(kinds):
        raise ValueError(f"{Path(path).name}: its values are written in a way that pyRIS does not know.")
    some = np.fromfile(path, EVENT, sum(counts))
    some = some[np.argsort(some["channel"], kind="stable")]
    ends = np.searchsorted(some["channel"], np.arange(len(names) + 1))
    return [(name, some["us"][a:b] * 1e-6, some["value"][a:b].astype(np.float32)) for name, a, b in zip(names, ends[:-1], ends[1:])]


def _inputs(path, d: Details, shift: float) -> Pieces | None:
    """The values go on until the next one, so they are made into a signal when they are drawn."""
    rows, kept, last = [], [], 0.0
    step = _ratio(d.about["signalSteps"][0])
    for name, at, value in values_of(path, d):
        if not len(at) or np.any(np.diff(at) < 0):
            continue
        last = max(last, float(at[-1]))
        if np.isin(value, (0, 1)).all():
            if value.any():
                rows.append(lines_of(name, at + shift, value > 0))
        kept.append((name, np.round(at / step).astype(np.int64), value))
    if not kept or not step > 0:
        return None

    def read(a, b):
        at = np.arange(a, b)
        return np.stack([v[np.clip(np.searchsorted(k, at, "right") - 1, 0, None)] for _, k, v in kept], 1)
    moving = [k for k, (_, _, v) in enumerate(kept) if np.ptp(v) > 0]
    out = Pieces(path, "Inputs, Inscopix", [(name, "") for name, _, _ in kept], 1.0, 1 / step, [Piece(int(round(last / step)) + 1, shift, read)], np.float32, words=WORDS, rows=rows)
    out.at_first = moving[:len(out.at_first)] or out.at_first[:1]
    return out


def signals_of(path, zero: float = 0.0) -> tuple[list, list[str]]:
    """Of images: the inputs in the same folder that were recorded at the same time."""
    path, d = Path(path), details(path)
    if d.kind == INPUTS:
        return [s for s in [_inputs(path, d, 0.0)] if s], []
    out, problems = [], []
    for name in sorted(os.listdir(path.parent)):
        other = path.with_name(name)
        if other == path or other.suffix.lower() != ".isxd":
            continue
        try:
            o = details(other)
            if o.kind == INPUTS and d.start > 0 and o.start < d.end and o.end > d.start:  # 0: nobody knows when it was
                out.append(_inputs(other, o, o.start - d.start))
        except (OSError, ValueError, KeyError, TypeError) as error:
            problems.append(f"{name} cannot be read: {foreign.words(error)[:200]}")
    return [s for s in out if s], problems
