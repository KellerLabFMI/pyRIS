"""The reference image of the place where the stage is now.

Not the image on screen: that one is a running average, and it can be late, so after a move it still shows the place before. These are frames of
their own, all taken after the stage had come to rest, and the stage has to be at the same place when the last one is there.
"""

from __future__ import annotations

import time
from collections import deque

import numpy as np

from .stagejob import Cancelled, StageJob

REST_S = 0.15  # so long all readings have to agree
SAME = {"rotation": 0.1}  # degrees; within this a place counts as the same, before and after the frames
SAME_UM = 0.5  # the other axes


class Images(dict):
    """channel -> [image]. `at`: where the stage was, as the controller counts."""

    def __init__(self, images: dict, at: dict):
        super().__init__(images)
        self.at = dict(at)


def check_place(images: dict | None, now: dict) -> None:
    """Images are saved with a position only if they were taken there."""
    if not images:
        return
    at = getattr(images, "at", None)
    if at is None:
        raise ValueError("It is not known where these images were taken.")
    if not _same(at, now):
        raise RuntimeError("The stage has moved since the image was taken. Save it again.")


def _same(a: dict, b: dict) -> bool:
    return a.keys() == b.keys() and all(abs(a[k] - b[k]) < SAME.get(k, SAME_UM) for k in a)


class PlaceImage(StageJob):
    TITLE = "Taking the reference image"

    def __init__(self, engine):
        super().__init__(engine)
        self.images: Images | None = None  # of the last take()

    @property
    def possible(self) -> bool:
        """Live view of the full field runs."""
        return self.e.state == "live" and self.e.job is not None and not self.e.job.get("stopped") and self.e.job["scan"].zoom == 1

    def take(self) -> None:
        """Returns at once. When `busy` is empty again there are `images`, or an `error`. Does not move the stage."""
        self._possible(moves=False)
        if not self.possible:
            raise RuntimeError("Start Live first.")
        if self.e.on_the_way:
            raise RuntimeError("The stage is still on its way: wait until it has arrived.")
        self.images = None
        self._start("Taking the reference image", self._take)

    def _take(self) -> None:
        e, scan = self.e, self._job["scan"]
        frames = max(8, int(scan.rate_hz / 4), int(e.cfg["acquisition"]["average"]))
        end = time.monotonic() + float(e.cfg["stage"]["timeout_s"])
        while True:
            at = self._rest(end)
            halves = self._grab_halves(frames)
            if _same(at, self._read()[0]):
                break  # else the control box has moved it meanwhile
        images = np.clip(np.rint(halves.mean(0)), -32768, 32767).astype(np.int16)[:, scan.flyback_lines:]
        self.images = Images({s: [image] for s, image in zip(e.channels, images)}, at)

    def _read(self) -> tuple[dict, bool]:
        """Position, and whether everything that was ordered has arrived. Not follow(): the control box may have the stage."""
        return self.e.links["stage"].do(lambda d: (d.read(), d.arrived), quiet=True).result(timeout=10)

    def _rest(self, end: float) -> dict:
        seen: deque = deque()
        begin = time.monotonic()

        def rests(part):
            late = [p for t, p in seen if t >= seen[-1][0] - REST_S]
            return seen[-1][0] - seen[0][0] >= REST_S and all(np.ptp([p[a] for p in late]) < SAME.get(a, SAME_UM) * part for a in late[-1])
        while time.monotonic() < end:
            if self._cancelled():
                raise Cancelled
            at, arrived = self._read()
            if not arrived or (seen and not _same(at, seen[0][1])):
                seen.clear()
            seen.append((time.monotonic(), at))
            if rests(0.2) or (time.monotonic() - begin > 2 and rests(1)):  # its readings can vary a little at rest
                return at
            time.sleep(0.02)
        raise RuntimeError("The stage does not come to rest.")

    def _halt(self) -> None:
        """Nothing was moved from here."""
