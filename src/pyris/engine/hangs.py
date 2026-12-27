"""A process that hangs: it lives, but nothing in it goes on, for example because a driver does not return. What it had switched on stays on, and
nothing is recorded. It is ended, and what follows is the same as if it had died."""

from __future__ import annotations

import threading

EVERY_S = 1.0


def tell_alive(tell, over: threading.Event | None = None) -> None:
    """In the process: tell() every second, from a thread of its own."""
    over = over or threading.Event()

    def run():
        while not over.wait(EVERY_S):
            tell()
    threading.Thread(target=run, name="alive", daemon=True).start()


class HangWatch(threading.Thread):
    """Looks every second, and counts the looks since heard(), not the time: if it is this program that stood still, or the whole computer
    slept, nobody is blamed for it."""

    def __init__(self, process, told, looks: int = 15):
        """told(): said before the process is ended."""
        super().__init__(name=f"does {process.name} hang", daemon=True)
        self.process, self.told, self.looks = process, told, looks
        self._silent, self._over = None, threading.Event()  # None: it has said nothing yet, and may take long to start
        self.start()

    def heard(self) -> None:
        self._silent = 0

    def close(self) -> None:
        self._over.set()

    def run(self) -> None:
        while not self._over.wait(EVERY_S) and self.process.is_alive():
            if self._silent is None:
                continue
            self._silent += 1
            if self._silent > self.looks:
                self.told()
                self.process.kill()
                return
