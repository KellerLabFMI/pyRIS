"""The newest values from the process that reads a device straight to the triggers, past the window: that asks its processes only 30 times a second, and later while it draws."""

from __future__ import annotations

import queue
import time

WANTED_S = 1.0  # nobody has asked for so long: nothing is sent
ROOM = 100  # values that may wait. More are left out here; what the window shows and what is saved goes another way


class Quick:
    """Made by the engine, given to its process as an argument."""

    def __init__(self, ctx):
        self._q = ctx.Queue(ROOM)
        self._until = ctx.Value("d", 0.0, lock=False)  # perf_counter, the same in all processes of a computer

    @property
    def wanted(self) -> bool:
        return time.perf_counter() < self._until.value

    def offer(self, *item) -> None:
        """In the process that has the values. Returns at once."""
        if self.wanted:
            try:
                self._q.put_nowait(item)
                self._q.cancel_join_thread()  # at its end the process does not wait until somebody has read them
            except queue.Full:
                pass

    def take(self) -> list:
        """In the program: all that came since the last call. To be called again and again while the values are wanted."""
        now = time.perf_counter()
        old, self._until.value = self._until.value < now, now + WANTED_S
        out = []
        while True:
            try:
                out.append(self._q.get_nowait())
            except queue.Empty:
                return [] if old else out  # after a break: what was left from before it
