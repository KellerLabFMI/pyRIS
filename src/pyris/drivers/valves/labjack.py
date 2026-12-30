"""Valves for water and air at a LabJack T4, T7 or T8. The board times each opening with its extended feature "Pulse Out" (T-series datasheet, 13.2.4), so a program that stands still
leaves no valve open.

Lines: LabJack/DIO2. Only some lines have the feature: DIO6 and 7 of a T4, DIO0 and 2 to 5 of a T7, DIO2 to 8, 11 and 12 of a T8. They share clock 0 of the board, which begins anew
with each pulse: openings come one after the other.

Not yet run on a board. CHECK there with an oscilloscope, before a mouse is there: that there is one pulse and how long it is, that the line is low after it, after Stop in the middle of
one, and when the program is ended by force or the cable is pulled in the middle of one; that a long opening ends while the analog inputs are sampled; and what the lines do while the
board starts (they are inputs then, with a weak pull-up on some models: put a resistor to ground at the input of the valve driver).
"""

from __future__ import annotations

import time

from ...engine.device import Wire
from ...engine.licks.valves import LABJACK, Valves, split_line
from .. import labjack

MARGIN_S = 0.002
BEFORE = 10  # counts of the clock from its start to the begin of the pulse: 1 or 1.6 µs


class LabJackValves(Valves):
    driver, title = "labjack", "LabJack T4, T7 or T8"
    wiring = (Wire("labjack.device", "Serial number of the LabJack", "text", needed=False, hint="Empty: the only one"),
              *(Wire(f"valves.{key}.line", f"Line of {words}", "text", needed=False, hint="LabJack/DIO2")
                for key, words in (("water_a", "the water valve A"), ("water_b", "the water valve B"), ("puff", "the air puff"), ("cue", "the cue"))))
    note = "A line gives 3.3 V and little current: a valve needs a driver, with a resistor to ground at its input. Measure each line with an oscilloscope before an animal is there."

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self._device = None
        self._pins: list[int] = []
        self._used: list[int] = []  # all that were touched
        self._until = 0.0

    def open(self) -> str:
        self._device = labjack.take(self.cfg)
        self.label = self._device.name
        return self.label

    @staticmethod
    def _pin(line) -> int:
        return int(split_line(line)[1].removeprefix("DIO"))

    def _prepare(self, lines):
        if other := [line for line in lines if split_line(line)[0] != LABJACK]:
            raise ValueError(f"{', '.join(other)}: a line of the LabJack has the form {LABJACK}/DIO2.")
        d, pins = self._device, [self._pin(line) for line in lines]
        can = labjack.PULSE_PINS[d.model]
        if wrong := [p for p in pins if p not in can]:
            raise ValueError(f"DIO{wrong[0]} of a LabJack T{d.model} cannot time a pulse. These can: {', '.join(f'DIO{p}' for p in can)}.")
        self._used = list(dict.fromkeys([*self._used, *pins]))
        self._low()
        for p in pins:
            d.write((f"DIO{p}_EF_INDEX", 2), (f"DIO{p}_EF_CLOCK_SOURCE", 0))
        self._pins = pins

    def _over(self, line):
        if self._pin(line) not in self._pins:
            raise RuntimeError(f"{line} is not one of the lines in use.")
        return time.perf_counter() >= self._until

    def _pulse(self, line, ms):
        d, p = self._device, self._pin(line)
        counts = round(ms / 1000 * labjack.CORE_HZ[d.model] / labjack.DIVISOR[d.model])
        if not 1 <= counts < 2 ** 32 - 2 * BEFORE:
            raise ValueError(f"A LabJack T{d.model} cannot time {ms:g} ms.")
        d.write(("DIO_EF_CLOCK0_ENABLE", 0), (f"DIO{p}_EF_ENABLE", 0), (f"DIO{p}", 0),
                ("DIO_EF_CLOCK0_DIVISOR", labjack.DIVISOR[d.model]), ("DIO_EF_CLOCK0_ROLL_VALUE", 0),  # 0: 2^32 counts
                (f"DIO{p}_EF_CONFIG_B", BEFORE), (f"DIO{p}_EF_CONFIG_A", BEFORE + counts), (f"DIO{p}_EF_CONFIG_C", 1),  # high from B to A, once
                (f"DIO{p}_EF_ENABLE", 1), ("DIO_EF_CLOCK0_ENABLE", 1))
        self._until = time.perf_counter() + ms / 1000 + MARGIN_S

    def _low(self):
        """Each by itself: one that fails does not keep the others open."""
        self._until, failed = 0.0, None
        for p in self._used:
            try:
                self._device.write((f"DIO{p}_EF_ENABLE", 0), (f"DIO{p}", 0))
            except Exception as error:
                failed = error
        if failed is not None:
            raise RuntimeError(f"{self.label} does not answer: {failed}") from failed

    def close(self):
        device = self._device
        if device is None:
            return
        try:
            super().close()
        finally:
            self._device = None
            labjack.leave(device)
