"""What the drivers of the valves (drivers/valves/) have in common: water, air puff and the line of a cue.

The board times each opening. Nothing in the program has to come in time to close a valve.
"""

from __future__ import annotations

import re
import threading

from ..device import Driver
from . import harpboard

HARP = "Harp"  # the board of drivers/valves/harp.py, in place of the name of an NI board
HARP_MS = 65535  # it counts whole ms
_LINE = re.compile(r"^/?([A-Za-z]\w*)/(port0/line(?:[0-9]|[12][0-9]|3[01])|ctr[0-7])$")
_HARP_LINE = re.compile(rf"^({HARP})/(SupplyPort[0-2]|DOPort[0-2]|DO[0-3]|PWM[0-3]|Servo[23]|LED[01]|RGB[01])$")


def split_line(line: str) -> tuple[str, str]:
    """("Dev1", "port0/line8" or "ctr0"), or ("Harp", "SupplyPort0"). ValueError for anything else: only these are timed by the board."""
    m = _HARP_LINE.match(str(line).strip()) or _LINE.match(str(line).strip())
    if not m:
        raise ValueError(f"{line} is not a line such as Dev1/port0/line8 or Dev1/ctr0.")
    return m[1], m[2]


def takes_harp(line: str) -> bool:
    return split_line(line)[0] == HARP


def line_problem(line: str, ms: float, board: str, harp_settings: dict | None = None) -> str:
    """Why this board cannot open this line for so long, or an empty text. board: driver or device of cfg["hardware"]["valves"]; harp_settings: cfg["harp"]."""
    try:
        harp = takes_harp(line)
    except ValueError as error:
        return str(error)
    if board != "simulated" and harp != board.startswith("harp"):
        return f"{line} is not an output of the board that is chosen for the valves (Settings, Training)."
    if harp and float(ms) > 0 and (float(ms) != int(ms) or ms > HARP_MS):
        return f"The Harp board opens for whole ms up to {HARP_MS:,}, not for {float(ms):g} ms."
    return harpboard.output_problem(split_line(line)[1], harp_settings) if harp and harp_settings else ""


def line_tip(cfg: dict) -> str:
    """For the field of a line."""
    if str(cfg["hardware"].get("valves")).startswith("harp"):
        return ("Output of the Harp board: Harp/SupplyPort0 to 2, Harp/DOPort0 to 2, Harp/DO0 to 3, Harp/PWM0 to 3, Harp/LED0 or 1, Harp/RGB0 or 1, Harp/Servo2 or 3. "
                "How they are is in Settings, Harp outputs")
    return "A counter, for example Dev1/ctr0, or port0 of an X Series board, for example Dev1/port0/line8"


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
