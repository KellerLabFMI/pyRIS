"""Does something that was told to move do it, and does it stay where it is otherwise? For everything that pyRIS moves, except the stage and the micromanipulator, which follow each reading of a way
(twophoton/devices.py, manipulator.py). And what the position of a device is worth: a motor that only counts its own steps cannot tell that it is blocked.

    watch.order("emission", 3, 20, "The emission filter was sent to position 3")     # after the device has taken the order
    watch.look("emission", 2)                                                        # with each reading; None: it does not say
    watch.late()                                                                     # the words of what is not there in time, each only once
    watch.look("emission", 2, lambda was, now: f"The filter went from {was} to {now}")   # with words it is followed at rest as well
    watch.moved()                                                                    # the words of what changed without an order, each only once
"""

from __future__ import annotations

import time
from dataclasses import dataclass

MEASURED = "measured"  # by a sensor or an encoder at the motor or at what it moves
COUNTED = "counted"  # from the steps that were sent
UNKNOWN = "unknown"  # one of these two: no source says which
ORDERED = "ordered"  # nothing comes back: only what was ordered is known
NOTHING_MOVES = "nothing moves"  # or a person moves it

_WATCH = "pyRIS cannot notice from the position that something is in its way. Watch it while it moves."
WORDS = {
    COUNTED: f"Its position is counted from the steps that were sent, not measured. {_WATCH}",
    UNKNOWN: f"It is not known whether its position is measured or only counted from the steps that were sent. If it is counted, {_WATCH}",
    ORDERED: f"It does not tell its position, only what was ordered is known. {_WATCH}",
}
SHORT = "An obstruction may go unnoticed"
PIEZO = "The piezo gets a voltage and gives no position back, so pyRIS cannot notice that something is in its way."
NOT_ORDERED = "without a command from pyRIS. If nobody did that at the device itself, something is wrong with it."
TWICE = 2  # readings one after the other: one garbled answer is no movement
LATEST = 4  # times the wait: orders that keep coming do not put it off for longer


def unseen(place: str | None) -> str:
    """What pyRIS cannot notice, in words; empty if the position is measured, or nothing moves."""
    return WORDS.get(place, "")


def worst(*places) -> str:
    """Of a device with several motors."""
    order = (NOTHING_MOVES, MEASURED, UNKNOWN, COUNTED, ORDERED)
    return max(places, key=order.index, default=UNKNOWN)


class Blocked(RuntimeError):
    """It was told to move and did not do it, or says nothing any more."""


@dataclass
class _Order:
    value: object
    wait_s: float
    words: str
    first: float
    last: float


@dataclass
class _Rest:
    value: object
    missed: object = None  # what was ordered last and did not come in time: that it comes later is no news
    others: int = 0  # readings one after the other that say something else


class Watch:
    def __init__(self, clock=time.monotonic):
        self._clock, self._orders = clock, {}
        self._rest: dict[str, _Rest] = {}
        self._missed: dict[str, object] = {}
        self._moved: list[str] = []

    @property
    def waits(self) -> bool:
        """Is anything still under way?"""
        return bool(self._orders)

    def order(self, name: str, value, wait_s: float, words: str) -> None:
        now, before = self._clock(), self._orders.get(name)
        self._orders[name] = _Order(value, wait_s, words, before.first if before else now, now)
        self.forget(name)

    def forget(self, name: str) -> None:
        """Where it rests has to be found out anew: an order may have moved it."""
        self._rest.pop(name, None)
        self._missed.pop(name, None)

    def on_its_way(self, name: str) -> bool:
        return name in self._orders

    def look(self, name: str, value, says=None) -> None:
        """says(before, now): the words if it changes at rest. Without them it is not followed any more once it was there."""
        o = self._orders.get(name)
        if o is not None:
            if value is None or value == o.value:
                del self._orders[name]
            else:
                return
        if value is None or says is None:
            return
        r = self._rest.get(name)
        if r is None:
            self._rest[name] = _Rest(value, self._missed.pop(name, None))
        elif value == r.value:
            r.others = 0
        elif value == r.missed:
            self._rest[name] = _Rest(value)
        else:
            r.others += 1
            if r.others >= TWICE:
                self._rest[name] = _Rest(value)
                self._moved.append(f"{says(r.value, value)} {NOT_ORDERED}")

    def moved(self) -> list[str]:
        out, self._moved = self._moved, []
        return out

    def late(self) -> list[str]:
        now = self._clock()
        gone = [n for n, o in self._orders.items() if now - o.last >= o.wait_s or now - o.first >= LATEST * o.wait_s]
        self._missed.update({n: self._orders[n].value for n in gone})
        return [self._orders.pop(n).words for n in gone]
