"""The process that follows the body parts in the newest image (trackers.py says with what).

It runs at low priority and works on the newest images only: what arrives while it has no thread free is left out. The camera process never waits
for it, and if it ends, the recording goes on. An image comes here after it was saved.

The images of a recording that does not keep them all are followed one after the other instead: they wait in a line (frames.py, Line), which goes first.

A network may work on several images at the same time, if the computer has the cores for it: then more images are followed than one after the other.
Their points are told in the order of the images all the same.
"""

from __future__ import annotations

import collections
import math
import queue
import time
from concurrent.futures import Future, ThreadPoolExecutor
from typing import NamedTuple

from ..compression import _set_low_priority
from ..workers import _program_gone
from . import trackers
from .frames import Frame, Frames, Line


class _Work(NamedTuple):
    """An image that is being worked on."""
    image: Frame
    begin: float
    seen: Future  # what the first half of the work gives


class _Tracking:
    def __init__(self, images: Frames, line: Line, results: Frames, new_image, messages):
        self.images, self.line, self.results, self.new_image, self.messages = images, line, results, new_image, messages
        self.tracker, self.settings = None, {}
        self.saved_part = None  # of the image, as cfg["save"]["region"]
        self.least_s = 0.0  # between two images
        self.most = math.inf  # images at the same time, whatever the tracker can
        self.after = self.after_line = -1  # counts of the last images that were taken
        self.last_t = -1e9  # when the last one that is followed had arrived
        self.work: collections.deque[_Work] = collections.deque()  # oldest first
        self.threads: ThreadPoolExecutor | None = None

    def use(self, settings: dict, size: tuple[int, int]) -> None:
        self.finish(all_of_them=True)
        before, self.settings = self.settings, settings
        self.least_s = 0.8 / float(settings["max_rate_hz"]) if settings["max_rate_hz"] else 0.0  # 0.8: images do not come exactly evenly
        try:
            t = self.tracker
            if t is not None and all(settings[k] == before[k] for k in settings if k not in trackers.LIGHT):
                t.use(settings)
                self.tracker = t if t.parts else None
            else:
                self.tracker = t = None  # the old one is not used while the new one is loaded
                self.messages.put(("loading", None))
                self.tracker = trackers.load(settings, *size)
            t = self.tracker
            self.messages.put(("off", None) if t is None else ("ready", {"parts": list(t.parts), "others": list(t.others), **t.about}))
        except Exception as error:
            self.failed(error)
        self.end_threads()
        if self.tracker is not None:
            self.threads = ThreadPoolExecutor(self.tracker.at_a_time, "look")

    def failed(self, error: Exception) -> None:
        self.tracker = None
        self.work.clear()
        self.messages.put(("failed", str(error) or type(error).__name__))

    def end_threads(self) -> None:
        if self.threads is not None:
            self.threads.shutdown(wait=True, cancel_futures=True)
            self.threads = None

    def begin(self) -> None:
        """The next image in the line, or if none waits there the newest one, as long as there is a thread for it."""
        while self.tracker is not None and len(self.work) < min(self.most, self.tracker.at_a_time):
            if (new := self.line.next(self.after_line)) is not None:
                self.after_line = new.count
                if new.t - self.last_t < self.least_s:
                    self.line.done(new.count)
                    continue
            elif (new := self.images.newest(self.after)) is not None:
                self.after = new.count
                if new.waits or new.t - self.last_t < self.least_s:
                    return
            else:
                return
            self.last_t = new.t
            self.work.append(_Work(new, time.perf_counter(), self.threads.submit(self.tracker.look, new.image)))
            self.work[-1].seen.add_done_callback(lambda _: self.new_image.release())  # this process goes on at once

    def finish(self, all_of_them: bool = False) -> None:
        """The second half of the work, and the points are told, in the order of the images. all_of_them: also of those that are not ready yet."""
        while self.work and (all_of_them or self.work[0].seen.done()):
            image, begin, seen = self.work.popleft()
            try:
                self.tracker.t = image.t
                points, others = self.tracker.place(image.image, seen.result(), image.number, self.saved_part)
            except Exception as error:
                self.failed(error)
                return
            now = time.perf_counter()
            self.results.put(image.image, image.number, image.t, image.file, image.index, image.saved, points, others)
            self.messages.put(("points", (image.file, image.index, image.saved, image.t, 1000 * (now - image.t), 1000 * (now - begin), points, others,
                                          image.count if image.waits else -1)))


def tracking_worker(images: tuple, line: tuple, results: tuple, new_image, commands, messages) -> None:
    """images, line, results: Frames.shared of the memory for the newest images of the camera, for those that wait, and for those with points.
    new_image: a semaphore, released for each new image.

    commands: ("use", cfg["tracking"], (width, height) of the camera image), ("still", its name, an image of that size),
              ("at_a_time", at most so many images), ("saved_part", cfg["save"]["region"]), ("quit",)
    messages: ("loading", None), ("ready", {parts, others, name, network, trained_on, pupil_points, clicked, missing}), ("off", None), ("failed", why),
              ("still", (its name, {body part: (x, y, likelihood)})),
              ("points", (file, index, saved, t, delay in ms, time it took in ms, points, others, count in the line, or -1))"""
    _set_low_priority()
    images, line, results = Frames(*images), Line(*line), Frames(*results)
    t = _Tracking(images, line, results, new_image, messages)
    looked = 0.0
    while True:
        try:
            command, *values = commands.get_nowait()
        except queue.Empty:
            command = None
        if command == "quit":
            break
        if command == "use":
            t.use(*values)
        elif command == "at_a_time":
            t.most = values[0]
        elif command == "saved_part":
            t.saved_part = values[0]
        elif command == "still":
            messages.put(("still", (values[0], {} if t.tracker is None else t.tracker.find_still(values[1]))))
        else:
            if new_image.acquire(timeout=0.2):  # another image, or a thread is ready
                while new_image.acquire(block=False):
                    pass
            if (now := time.monotonic()) - looked > 1:
                looked = now
                if _program_gone():  # nobody saves the values any more
                    messages.cancel_join_thread()
                    break
            t.finish()
            t.begin()
    t.end_threads()
    for memory in (images, line, results):
        memory.close()
