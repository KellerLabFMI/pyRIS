"""What the drivers of the valves (drivers/valves/) have in common: water, air puff and the line of a cue.

The board times each opening. Nothing in the program has to come in time to close a valve.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass

from ..device import Driver
from . import harpboard, mcu

HARP = "Harp"  # the board of drivers/valves/harp.py, in place of the name of an NI board
HARP_MS = 65535  # it counts whole ms
MCU, LABJACK, MCC, BPOD = "MCU", "LabJack", "MCC", "Bpod"  # likewise, of the drivers of these names
_LINE = re.compile(r"^/?([A-Za-z]\w*)/(port0/line(?:[0-9]|[12][0-9]|3[01])|ctr[0-7])$")
_HARP_LINE = re.compile(rf"^({HARP})/(SupplyPort[0-2]|DOPort[0-2]|DO[0-3]|PWM[0-3]|Servo[23]|LED[01]|RGB[01])$")


@dataclass(frozen=True)
class Other:
    """A board that is not from NI and not the Harp Behavior board."""
    driver: str  # in drivers/valves/; the devices in devices/ begin with it
    outputs: str  # regular expression
    tip: str
    longest_ms: float
    one_clock: bool = False  # one opening at a time on the whole board


OTHERS = {
    MCU: Other("microcontroller", r"pin(?:0|[1-9]\d?)", "Pin of the microcontroller, for example MCU/pin5 for GP5 of a Pico. Which pins: docs/microcontrollers.md", mcu.LONGEST_MS),
    LABJACK: Other("labjack", r"DIO(?:[0-9]|1[0-2])", "Line that can time a pulse: LabJack/DIO6 or 7 of a T4, DIO0 or 2 to 5 of a T7, DIO2 to 8, 11 or 12 of a T8", 400_000, True),
    MCC: Other("mcc", r"TMR[0-3]", "Timer output of the board: MCC/TMR0 or MCC/TMR1 of a USB-1808X. Its digital lines are set by software, so they are refused", 20_000),
    BPOD: Other("bpod", r"(?:Valve[1-8]|BNC[12]|Wire[1-4]|PWM[1-8])", "Output of the Bpod: Bpod/Valve1 to 8, Bpod/BNC1 or 2, Bpod/Wire1 to 4, Bpod/PWM1 to 8 (light of a port), as far as it has them",
               3_600_000, True),
}
_OTHER_LINE = re.compile("^(?:" + "|".join(f"(?:{name}/{o.outputs})" for name, o in OTHERS.items()) + ")$")


def split_line(line: str) -> tuple[str, str]:
    """("Dev1", "port0/line8" or "ctr0"), or ("Harp", "SupplyPort0"). ValueError for anything else: only these are timed by the board."""
    if _OTHER_LINE.match(str(line).strip()):
        return tuple(str(line).strip().split("/"))
    m = _HARP_LINE.match(str(line).strip()) or _LINE.match(str(line).strip())
    if m and m[1] in OTHERS:
        raise ValueError(f"{line} is not a line that the board can time. {OTHERS[m[1]].tip}.")
    if not m:
        raise ValueError(f"{line} is not a line such as Dev1/port0/line8 or Dev1/ctr0.")
    return m[1], m[2]


def takes_harp(line: str) -> bool:
    return split_line(line)[0] == HARP


def longest_ms(cfg: dict, line: str) -> float:
    """What the user allows for this line: of the valves of the training and of the own events."""
    same = [o["longest_ms"] for o in (*cfg["valves"].values(), *cfg.get("own_events", {}).values()) if o and harpboard.bare(o["line"]) == harpboard.bare(line)]
    if not same:
        raise ValueError(f"{line}: it is not known how long it may be open.")
    return min(map(float, same))


def shares_clock(a: str, b: str) -> bool:
    """Two lines of a board that opens only one of them at a time."""
    a, b = (harpboard.bare(line).split("/")[0] for line in (a, b))
    return a == b and any(o.one_clock and name.lower() == a for name, o in OTHERS.items())


def _of(board: str) -> str:
    """Prefix of the lines of this driver or device: Harp, MCU, ...; an empty text for NI."""
    return HARP if board.startswith("harp") else next((name for name, o in OTHERS.items() if board.startswith(o.driver)), "")


def _other_problem(name: str, output: str, ms: float, mcu_settings: dict | None) -> str:
    if float(ms) > (most := OTHERS[name].longest_ms):
        return f"This board opens for at most {most / 1000:g} s, not for {float(ms):g} ms."
    if name == BPOD and abs(float(ms) * 10 - round(float(ms) * 10)) > 1e-6:
        return f"The Bpod counts in steps of 0.1 ms, not {float(ms):g} ms."
    return mcu.output_problem(output, ms, mcu_settings) if name == MCU and mcu_settings else ""


def line_problem(line: str, ms: float, board: str, harp_settings: dict | None = None, mcu_settings: dict | None = None) -> str:
    """Why this board cannot open this line for so long, or an empty text. board: driver or device of cfg["hardware"]["valves"]; harp_settings: cfg["harp"];
    mcu_settings: cfg["microcontroller"]."""
    try:
        name, output = split_line(line)
    except ValueError as error:
        return str(error)
    harp = name == HARP
    if board != "simulated" and (name if harp or name in OTHERS else "") != _of(board):
        return f"{line} is not an output of the board that is chosen for water, air puffs and events (Settings, Training)."
    if name in OTHERS:
        return _other_problem(name, output, ms, mcu_settings)
    if harp and float(ms) > 0 and (float(ms) != int(ms) or ms > HARP_MS):
        return f"The Harp board opens for whole ms up to {HARP_MS:,}, not for {float(ms):g} ms."
    return harpboard.output_problem(output, harp_settings) if harp and harp_settings else ""


def line_tip(cfg: dict) -> str:
    """For the field of a line."""
    if (name := _of(str(cfg["hardware"].get("valves")))) in OTHERS:
        return OTHERS[name].tip
    if name == HARP:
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
