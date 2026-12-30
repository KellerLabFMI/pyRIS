"""Which way round does each camera of a widefield recording see the brain, compared with the first one? For the view of the data viewer: all images are to lie the same way,
also before somebody has aligned the channels (coregister.py).

Only left to right and top to bottom: that is what a mirror in the light path and a camera that is mounted the other way round do. A quarter turn needs the whole alignment.
"""

from __future__ import annotations

import threading

import numpy as np

from . import coregister


def of(placed) -> tuple[bool, bool] | None:
    """(left to right, top to bottom): how another image has to be flipped to lie as the first one. placed: from the first to it. None: it is turned by a quarter."""
    turned = np.degrees(np.arctan2(placed[1], placed[0]))
    if 45 <= abs(turned) <= 135:
        return None
    upside_down, mirrored = bool(abs(turned) > 135), bool(placed[4])
    return upside_down != mirrored, upside_down


def known(setup: str, first: str) -> dict[str, tuple[bool, bool]]:
    """{channel: of()} as the cameras of this setup were aligned last."""
    return {name: found for name, placed in coregister.seen_from(first, *coregister.last_of(setup)).items() if (found := of(placed)) is not None}


class Search:
    """By the blood vessels, in a thread that ends when rests() says so. found: {channel: of()} only of those that are sure; done: nothing more will come."""

    def __init__(self, movies: list, rests):
        """movies: the first one, and those that are compared with it."""
        self.found: dict[str, tuple[bool, bool]] = {}
        self.stopped, self.done, self._rests = False, False, rests
        self._thread = threading.Thread(target=self._run, args=(movies,), name="orientation of the cameras", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self.stopped = True

    def _stop(self) -> bool:
        if not self.stopped and self._rests():
            self.stopped = True
        return self.stopped

    def _run(self, movies) -> None:
        from .quests.own_making import mean_of_movie

        def step(_done, _of):
            if self._stop():
                raise coregister.Stopped("something more important is running")
        try:
            first = mean_of_movie(movies[0], step)
            for m in movies[1:]:
                try:
                    found = coregister.find(first, mean_of_movie(m, step), self._stop)
                except ValueError:  # an image shows nothing
                    continue
                if found.good and (way := of(found.placed)) is not None:
                    self.found = {**self.found, m.suffix: way}
        except (coregister.Stopped, OSError, ValueError):
            pass  # the images stay as they are; Align channels says what is wrong
        finally:
            self.done = True
