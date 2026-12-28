"""Valves for water and air at an Arduino, Teensy, Pico or ESP32 with the firmware of pyRIS. The board times each opening, so a program that stands still leaves no valve open.

Lines: MCU/pin5 for pin 5 (GP5 of a Pico, IO5 of an ESP32). Each works for itself, in steps of 1 µs (4 µs on an Arduino Uno or Mega). The board holds the longest opening of each line and the
pause after it, and refuses more. With a pattern (cfg["microcontroller"]["patterns"]) an output is a tone, a dimmed light or a train of pulses while it is given.

Not yet run on a board. What to check: ../microcontroller.py.
"""

from __future__ import annotations

import time

from ...engine.device import Wire
from ...engine.licks import mcu
from ...engine.licks.valves import MCU, Valves, longest_ms, split_line
from .. import microcontroller

MARGIN_S = 0.002  # after an opening and its pause, before the next one of the same output


class MicrocontrollerValves(Valves):
    driver, title = "microcontroller", "Microcontroller"
    wiring = (Wire("microcontroller.port", "Serial port of the microcontroller", "com", hint="As in the device manager, for example COM5"),
              *(Wire(f"valves.{key}.line", f"Output of {words}", "text", needed=False, hint="MCU/pin5")
                for key, words in (("water_a", "the water valve A"), ("water_b", "the water valve B"), ("puff", "the air puff"), ("cue", "the cue"))))
    note = "It needs the firmware of pyRIS: docs/microcontrollers.md. A pin cannot drive a valve: it needs a transistor or a valve driver, and a resistor of 4.7 kΩ from the pin to ground. Measure each output with an oscilloscope before an animal is there."

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self._board = None
        self._pins: list[int] = []
        self._used: list[int] = []  # all that were touched
        self._until: dict[int, float] = {}
        self._pause_s = 0.0

    def open(self) -> str:
        self._board = microcontroller.take(self.cfg["microcontroller"])
        self.label = f"{self._board.name} (firmware {self._board.firmware})"
        return self.label

    def _prepare(self, lines):
        if other := [line for line in lines if split_line(line)[0] != MCU]:
            raise ValueError(f"{', '.join(other)}: an output of the microcontroller has the form {MCU}/pin5.")
        s = self.cfg["microcontroller"]
        if wrong := mcu.problems(s):
            raise ValueError(wrong[0])
        if self._board.problem:
            old, self._board = self._board, None
            microcontroller.leave(old)
            self._board = microcontroller.take(s)
        longest = {int(split_line(line)[1].removeprefix("pin")): round(longest_ms(self.cfg, line) * 1000) for line in lines}
        self._used = list(dict.fromkeys([*self._used, *longest]))
        self._low()
        self._board.prepare(longest, round(float(s["pause_ms"]) * 1000), mcu.patterns(s["patterns"]))
        self._pins, self._pause_s = [*longest], float(s["pause_ms"]) / 1000

    def _over(self, line):
        pin = int(split_line(line)[1].removeprefix("pin"))
        if pin not in self._pins:
            raise RuntimeError(f"{line} is not one of the lines in use.")
        if self._board.problem:
            raise RuntimeError(f"The microcontroller cannot be used: {self._board.problem}")
        return time.perf_counter() >= self._until.get(pin, 0.0)

    def _pulse(self, line, ms):
        pin = int(split_line(line)[1].removeprefix("pin"))
        self._board.pulse(pin, round(ms * 1000))
        self._until[pin] = time.perf_counter() + ms / 1000 + self._pause_s + MARGIN_S

    def _low(self):
        """Nothing is sent to a board that has set everything low by itself, or is gone: its outputs are low."""
        now = time.perf_counter()
        self._until = {pin: min(t, now + self._pause_s + MARGIN_S) for pin, t in self._until.items()}
        if self._board is not None and not self._board.problem:
            self._board.low(self._used)

    def close(self):
        board = self._board
        if board is None:
            return
        try:
            super().close()
        finally:
            self._board = None
            microcontroller.leave(board)
