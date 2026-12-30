"""Valves for water and air at the timer outputs of a board of Measurement Computing, such as the USB-1808X. The timer ends each pulse, so a program that stands still leaves no valve open.

Lines: MCC/TMR0 and MCC/TMR1. Each works for itself. The digital lines of these boards are set by software only: pyRIS refuses them, because nothing would close them if it stood still.

Not yet run on a board. CHECK there with an oscilloscope, before a mouse is there: that there is one pulse and how long it is, that the output is low after it, after Stop in the middle of
one, when the program is ended by force or the cable is pulled, and while the board starts.
"""

from __future__ import annotations

import time

from ...engine.device import Wire
from ...engine.licks.valves import MCC, Valves, split_line
from .. import mcc

MARGIN_S = 0.002


class MccValves(Valves):
    driver, title = "mcc", "Timer outputs of a Measurement Computing board"
    wiring = (Wire("mcc.device", "Serial number of the board", "text", needed=False, hint="Empty: the only one"),
              *(Wire(f"valves.{key}.line", f"Timer output of {words}", "text", needed=False, hint="MCC/TMR0")
                for key, words in (("water_a", "the water valve A"), ("water_b", "the water valve B"), ("puff", "the air puff"), ("cue", "the cue"))))
    note = "An output gives at most 2.5 mA: a valve needs a driver, with a resistor to ground at its input. Measure each output with an oscilloscope before an animal is there."

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self._device = None
        self._timers: list[int] = []
        self._used: list[int] = []  # all that were touched
        self._until: dict[int, float] = {}

    def open(self) -> str:
        self._device = mcc.take(self.cfg)
        self.label = f"{self._device.name} ({self._device.serial})"
        return self.label

    @staticmethod
    def _timer(line) -> int:
        return int(split_line(line)[1].removeprefix("TMR"))

    def _prepare(self, lines):
        if other := [line for line in lines if split_line(line)[0] != MCC]:
            raise ValueError(f"{', '.join(other)}: an output of this board has the form {MCC}/TMR0.")
        timers = [self._timer(line) for line in lines]
        self._used = list(dict.fromkeys([*self._used, *timers]))
        self._low()  # says now if the board has no such timer
        self._timers = timers

    def _over(self, line):
        if (t := self._timer(line)) not in self._timers:
            raise RuntimeError(f"{line} is not one of the lines in use.")
        return time.perf_counter() >= self._until.get(t, 0.0)

    def _pulse(self, line, ms):
        t = self._timer(line)
        self._device.pulse(t, ms / 1000)
        self._until[t] = time.perf_counter() + ms / 1000 + MARGIN_S

    def _low(self):
        """Each by itself: one that fails does not keep the others open."""
        self._until, failed = {}, None
        for t in self._used:
            try:
                self._device.pulse_off(t)
            except Exception as error:
                failed = error
        if failed is not None:
            raise RuntimeError(f"{self.label} cannot switch its timers off: {failed}") from failed

    def close(self):
        device = self._device
        if device is None:
            return
        try:
            super().close()
        finally:
            self._device = None
            mcc.leave(device)
