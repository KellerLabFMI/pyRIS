"""How much the live view and the tracking may do during a recording: the raw data come first.

Both get an image only after it was saved, and none while others wait (camera.py). They run in processes of their own, the tracking at low priority,
but they still take processor time and memory. So if images wait longer than usual until they are saved all the same, first the live view and
then the tracking go down one step after the other, until the recording has caught up. After a quiet time it is tried one step up again. Each time
that this was too early, the quiet time is doubled.

In a recording that does not keep every image, the tracking does not give way.

As a page of an imaging program they give way in the same way when the images of that program wait for the disk, and with several behaviour cameras on this
computer when those of another one wait.
"""

from __future__ import annotations

import math
from typing import NamedTuple


class Step(NamedTuple):
    view_hz: float  # images per second on the screen. 0: none
    pixels: int  # one of so many is drawn, in x and in y
    tracking_hz: float  # images per second that are followed at most. 0: none
    at_a_time: float  # images that a network works on at the same time, at most
    words: str


STEPS = (Step(20, 1, math.inf, math.inf, "Full live view and tracking"),
         Step(5, 2, math.inf, 1, "Smaller live view, 5 times per second, and tracking with fewer cores"),
         Step(1, 4, 5, 1, "Live view once per second, tracking 5 times per second"),
         Step(0, 1, 0, 1, "Live view and tracking paused"))


# where not every image is saved the values are the raw data: the tracking goes on
VALUES_STEPS = tuple(step._replace(tracking_hz=math.inf, words=words) for step, words in zip(STEPS, (
    "Full live view", "Smaller live view, 5 times per second, and tracking with fewer cores", "Live view once per second", "Live view paused")))


class Room:
    LATE_S = 0.1  # from the arrival of an image until it is saved. Usually these are some milliseconds
    HOLD_S = 0.5  # late for so long without a break. After a short halt of the disk the images are saved quickly, whatever is on the screen
    QUIET_S, LONGEST_S = 10.0, 320.0  # without a late image, before it is tried one step up

    def __init__(self, tell):
        """tell(words, level): into the log."""
        self.tell = tell
        self.level = 0
        self.keep_tracking = False  # not every image of this recording is saved
        self._quiet_s = self.QUIET_S
        self._since: float | None = None  # images are late without a break, or have been since the last step down
        self._late = self._up = -math.inf  # when images were late, and when it went one step up

    @property
    def step(self) -> Step:
        return (VALUES_STEPS if self.keep_tracking else STEPS)[self.level]

    def look(self, recording: bool, now: float, late_s: float, around: str = "") -> bool:
        """For each message of the camera process. late_s: the longest that an image has waited since the message before. around: whose
        images wait beside those of this camera, in words. True: it is another step from now on. Between two recordings nothing is held back."""
        before = self.level
        if not recording:
            self.level, self._since, self._quiet_s, self._up = 0, None, self.QUIET_S, -math.inf
            return self.level != before
        if around or late_s > self.LATE_S:
            self._late = now
            self._since = now if self._since is None else self._since
        else:
            self._since = None
        if self._since is not None and now - self._since >= self.HOLD_S and self.level < len(STEPS) - 1:
            if now - self._up < self._quiet_s:  # the step up was too early
                self._quiet_s = min(self.LONGEST_S, 2 * self._quiet_s)
            self.level, self._since, self._up = self.level + 1, now, -math.inf
            why = around or f"Images waited up to {late_s:.1f} s until they were saved"
            self.tell(f"{why}. {self.step.words} from now on.", "WARN")
        elif self.level and now - max(self._late, self._up) > self._quiet_s:
            self.level, self._up = self.level - 1, now
            self.tell(f"The recording has caught up. {self.step.words} from now on.", "INFO")
        return self.level != before
