"""The process that follows the body parts in the newest image (trackers.py says with what).

It runs at low priority and works on the newest image only: what arrives meanwhile is left out. The camera process never waits for it, and
if it ends, the recording goes on. An image comes here after it was saved.
"""

from __future__ import annotations

import queue
import time

from ..compression import _set_low_priority
from ..workers import _program_gone
from . import trackers
from .frames import Frames


def tracking_worker(images: tuple, results: tuple, new_image, commands, messages) -> None:
    """images, results: (most pixels, name) of the shared memory for the images of the camera, and for those with points.

    commands: ("use", cfg["tracking"], (width, height) of the camera image), ("still", its name, an image of that size), ("quit",)
    messages: ("loading", None), ("ready", {parts, others, name, network, trained_on, pupil_points, clicked, missing}), ("off", None), ("failed", why),
              ("still", (its name, {body part: (x, y, likelihood)})),
              ("points", (file, index, saved, t, delay in ms, time it took in ms, points, others))"""
    _set_low_priority()
    images, results = Frames(*images), Frames(*results)
    tracker, settings, least_s, after, last_t = None, {}, 0.0, -1, -1e9
    while True:
        try:
            command = commands.get_nowait()
        except queue.Empty:
            command = None
        if command is not None:
            if command[0] == "quit":
                break
            if command[0] == "still":
                messages.put(("still", (command[1], {} if tracker is None else tracker.find_still(command[2]))))
                continue
            before, settings = settings, command[1]
            least_s = 0.8 / float(settings["max_rate_hz"])  # 0.8: images do not come exactly evenly
            try:
                if tracker is not None and all(settings[k] == before[k] for k in settings if k not in trackers.LIGHT):
                    tracker.use(settings)
                    tracker = tracker if tracker.parts else None
                else:
                    tracker = None  # the old one is not used while the new one is loaded
                    messages.put(("loading", None))
                    tracker = trackers.load(settings, *command[2])
                messages.put(("off", None) if tracker is None else
                             ("ready", {"parts": list(tracker.parts), "others": list(tracker.others), **tracker.about}))
            except Exception as error:
                tracker = None
                messages.put(("failed", str(error) or type(error).__name__))
            continue
        if new_image.acquire(timeout=0.2):
            while new_image.acquire(block=False):
                pass
        elif _program_gone():
            messages.cancel_join_thread()
            break
        if tracker is None:
            continue
        got = images.newest(after)
        if got is None or got.t - last_t < least_s:
            continue
        after, last_t = got.count, got.t
        begin = time.perf_counter()
        try:
            points, others = tracker.find(got.image)
        except Exception as error:
            tracker = None
            messages.put(("failed", str(error) or type(error).__name__))
            continue
        now = time.perf_counter()
        results.put(got.image, got.number, got.t, got.file, got.index, got.saved, points, others)
        messages.put(("points", (got.file, got.index, got.saved, got.t, 1000 * (now - got.t), 1000 * (now - begin), points, others)))
    images.close()
    results.close()
