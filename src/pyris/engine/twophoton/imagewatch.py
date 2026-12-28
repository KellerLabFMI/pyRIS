"""Does the image agree with the stage? A second look at each move, beside the readings of the controller (Stage in devices.py).

The images on screen are compared before and after a move, both while the stage stood still. Whether there was a scan during the move does not matter: at several
locations the light is off on the way, and the last images there are compared with the first ones here.

  The position changed, the image is the same   the objective did not follow, the specimen sticks to it, or the readings are wrong: a critical warning. The stage
                                                is stopped as well, but nothing that records is ended because of an image
  The position did not change (Stage said so)   the image tells which of the two it is: the stage stands still, or it moves and is not read

It says only what an image can tell. Too dark, too little to see, or too short a move: then it says nothing. All of it is in a thread of its own, from small copies
of what the screen gets, so no frame that is saved waits for it.
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from dataclasses import dataclass, field

import numpy as np

from .register import prepare
from .stage import depth

BIN = 4  # pixels in each direction that become one
LOOK_S = 0.1
ENOUGH, KEPT = 4, 8  # images of a place, at least and at most
STILL_UM, STILL_DEG = 0.5, 0.1
MARGIN_S = 0.3  # the position is read so much later than it was true, at most
FAR_PX, FAR_Z_UM = 12, 20.0  # a shorter move does not change every image for certain: a cell is as large as this
LEAST_PIXELS = 1500  # small ones
SEEN = 0.3  # so alike have two halves of the images of one place to be: else there is too little to see
SAME, OTHER = 0.9, 0.6  # share of that: more is the same image, less is another one
STUCK_WAIT_S = 6.0  # so long it waits for images after the stage has stopped

NOTHING, STANDS, CHANGED = "", "the same", "another"


@dataclass
class Sample:
    images: np.ndarray  # [channel, line, pixel], small
    begin: float  # perf_counter: it is the mean of what was seen from here to `end`
    end: float
    key: tuple  # images with another key cannot be compared


@dataclass
class Place:
    at: dict
    key: tuple
    samples: deque = field(default_factory=lambda: deque(maxlen=KEPT))


def alike(before, after) -> str:
    """STANDS, CHANGED or NOTHING (it cannot be told). Each: a list of small images."""
    if len(before) < ENOUGH or len(after) < ENOUGH or before[0].shape != after[0].shape or before[0][0].size < LEAST_PIXELS:
        return NOTHING

    def halves(images):
        out = []
        for k in (0, 1):
            x = np.mean(images[k::2], axis=0, dtype=np.float32)
            x = x - x.mean(axis=-1, keepdims=True) - x.mean(axis=-2, keepdims=True)  # stripes stay where they are, also when the tissue moves
            x = prepare(x, BIN)
            x -= x.mean(axis=(-1, -2), keepdims=True)
            out.append(x / (np.sqrt((x ** 2).sum(axis=(-1, -2), keepdims=True)) + 1e-9))
        return out
    a, b = halves(before), halves(after)

    def r(p, q):
        return (p * q).sum(axis=(-1, -2))
    own = np.sqrt(np.clip(r(*a), 0, 1) * np.clip(r(*b), 0, 1))  # how alike two images of one place are, with their noise
    across = np.mean([r(p, q) for p in a for q in b], axis=0)
    use = own >= SEEN
    if not use.any():
        return NOTHING
    share = across[use] / own[use]
    return STANDS if share.min() > SAME else CHANGED if share.max() < OTHER else NOTHING


class ImageWatch:
    def __init__(self, engine):
        self.e = engine
        self._seq = -1
        self._waiting: deque = deque(maxlen=40)  # samples of which nobody knows yet whether the stage stood still
        self._recent: deque = deque(maxlen=100)  # all, for what comes before an order that was not followed
        self._here: Place | None = None  # where the stage stands now
        self._before: Place | None = None  # the place that the next one is compared with
        self._stuck = None  # (since when, when it was stopped), perf_counter: waits for images
        self.said = ""  # of the last comparison, for tests and the log
        self._end = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="image watch", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def close(self) -> None:
        self._end.set()
        if self._thread.is_alive():
            self._thread.join(timeout=2)

    def stuck(self, since: float | None) -> None:
        """The stage did not follow an order that was sent at `since` (time.monotonic()), and was stopped now."""
        now = time.perf_counter()
        self._stuck = (now - (time.monotonic() - since) if since is not None else now, now)

    # ------------------------------------------------------------------ in the thread
    def _loop(self) -> None:
        while not self._end.wait(LOOK_S):
            try:
                self._look()
            except Exception as error:  # a second look only: the first one does not depend on it
                self._waiting.clear()
                self._recent.clear()
                self._here = self._before = self._stuck = None
                if (text := f"The images could not be compared with the stage: {error}") != self.said:
                    self.said = text
                    self.e._msg(text, "WARN")

    def _look(self) -> None:
        if (s := self._sample()) is not None:
            self._waiting.append(s)
            self._recent.append(s)
        if self._stuck is not None:
            self._look_stuck()
        readings = list(self.e.links["stage"].readings) if "stage" in self.e.links else []
        while self._waiting and readings and readings[-1][0] > self._waiting[0].end + MARGIN_S:
            s = self._waiting.popleft()
            if (at := self._rested(readings, s)) is not None:
                self._add(s, at)

    def _sample(self) -> Sample | None:
        e = self.e
        job = e.job
        if e.state not in ("live", "recording") or job is None or e.registering:  # then the image on screen is moved
            return None
        scan = job["scan"]
        if scan.zoom != 1:
            return None
        got = e.previews[0].small(BIN, self._seq)
        if got is None:
            return None
        self._seq, first, end = got
        images = [first]
        for p in e.previews[1:]:
            if (more := p.small(BIN)) is None or more[1].shape != first.shape:
                return None
            images.append(more[1])
        begin = end - max(1, int(e.cfg["acquisition"]["average"])) / float(scan.look_rate_hz)
        if self._recent and begin < self._recent[-1].end:  # partly the same frames as in the one before: their noise would look like tissue
            return None
        return Sample(np.stack(images), begin, end, (tuple(scan.roi), scan.layers, e.layer))

    @staticmethod
    def _rested(readings, s: Sample) -> dict | None:
        """Where the stage stood all the time while this image was made."""
        seen = [{a: v for a, v in state.items() if isinstance(v, float)} for t, state in readings if s.begin - MARGIN_S <= t <= s.end + 2 * MARGIN_S]
        if not seen or not seen[0] or any(x.keys() != seen[0].keys() or not _same(x, seen[0]) for x in seen):
            return None
        return seen[-1]

    def _add(self, s: Sample, at: dict) -> None:
        here = self._here
        if here is None or here.key != s.key or not _same(here.at, at):
            here = self._here = Place(at, s.key)
        here.samples.append(s)
        if len(here.samples) < ENOUGH or here is self._before:
            return
        before = self._before
        if before is None or before.key != here.key or abs(before.at.get("rotation", 0.0) - at.get("rotation", 0.0)) > 0.5:
            self._before = here
        elif self._far(before.at, at):
            self.said = alike([x.images for x in before.samples], [x.images for x in here.samples])
            self._before = here
            if self.said == STANDS:
                self._not_followed(before.at, at)

    def _far(self, a: dict, b: dict) -> bool:
        size = self.e.finder.um_per_px() or self.e.cfg["scan"]["um_per_px"]
        px = math.hypot(*((b.get(k, 0.0) - a.get(k, 0.0)) / float(um) for k, um in zip("xy", size)))
        return px >= FAR_PX or abs(depth(b) - depth(a)) >= FAR_Z_UM

    def _not_followed(self, a: dict, b: dict) -> None:
        far = ", ".join(f"{k.replace('_', ' ')} {b[k] - a[k]:+,.0f} µm" for k in a if k != "rotation" and abs(b[k] - a[k]) >= 1)
        self.e.image_does_not_follow(f"The position of the stage changed ({far}), but the image is still the same. The specimen may stick to the objective, or the "
                                     "stage may not move although its position says so.")

    def _look_stuck(self) -> None:
        since, stopped = self._stuck
        before = [s.images for s in self._recent if s.end < since][-KEPT:]
        after = [s.images for s in self._recent if s.begin > stopped + MARGIN_S]
        if self._recent and before and self._recent[-1].key != next(s.key for s in reversed(self._recent) if s.end < since):
            after = []
        if len(before) >= ENOUGH and len(after) < ENOUGH and time.perf_counter() - stopped < STUCK_WAIT_S and self.e.state in ("live", "recording"):
            return
        self._stuck, self.said = None, alike(before, after)
        if self.said == STANDS:
            self.e.critical("Stage: the image did not change either, so it did stand still. Something may be in its way.")
        elif self.said == CHANGED:
            self.e.critical("Stage: the image did change. So the stage has moved, and its position is not read correctly. Do not trust the position.")


def _same(a: dict, b: dict) -> bool:
    return all(abs(a[k] - b.get(k, math.inf)) <= (STILL_DEG if k == "rotation" else STILL_UM) for k in a)
