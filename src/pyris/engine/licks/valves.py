"""What the drivers of the valves (drivers/valves/) have in common: water, air puff and the line of a cue.

The board times each opening. Nothing in the program has to come in time to close a valve.
"""

from __future__ import annotations

import re
import threading

from ..device import Driver

_LINE = re.compile(r"^/?([A-Za-z]\w*)/(port0/line(?:[0-9]|[12][0-9]|3[01])|ctr[0-7])$")


def split_line(line: str) -> tuple[str, str]:
    """("Dev1", "port0/line8" or "ctr0"). ValueError for anything else: only these are timed by the board."""
    m = _LINE.match(str(line).strip())
    if not m:
        raise ValueError(f"{line} is not a line such as Dev1/port0/line8 or Dev1/ctr0.")
    return m[1], m[2]


def is_counter(line: str) -> bool:
    return split_line(line)[1].startswith("ctr")


class Valves(Driver):
    """Lines that are low, and high for a time that the board keeps. Safe to call from several threads: stop() comes between any two openings,
    and nothing opens after it until use()."""

    def __init__(self, cfg: dict, **_):
        self.cfg, self.label = cfg, self.title
        self._stopped = threading.Event()
        self._stopped.set()
        self._lock = threading.Lock()

    def open(self) -> str:
        """Returns its name. No line is touched before use()."""
        return self.label

    def use(self, lines: list[str]) -> None:
        """These lines from now on. All are low when it returns. An exception if the board cannot time them."""
        with self._lock:
            self._prepare(list(lines))
            self._stopped.clear()

    def give(self, line: str, ms: float) -> bool:
        """High for so long, from now on. Returns at once, or when the opening before is over if the board can only do one of them. False: it was
        stopped, nothing was opened."""
        with self._lock:
            while not self._stopped.is_set():
                if self._over(line):
                    self._pulse(line, ms)
                    return True
                self._stopped.wait(0.001)
            return False

    def stop(self) -> None:
        """All lines low at once, also in the middle of an opening."""
        self._stopped.set()
        with self._lock:
            self._low()

    def close(self) -> None:
        self.stop()

    # what a board has to do
    def _prepare(self, lines: list[str]) -> None:
        raise NotImplementedError

    def _over(self, line: str) -> bool:
        """Can the board open this line now?"""
        raise NotImplementedError

    def _pulse(self, line: str, ms: float) -> None:
        raise NotImplementedError

    def _low(self) -> None:
        raise NotImplementedError
