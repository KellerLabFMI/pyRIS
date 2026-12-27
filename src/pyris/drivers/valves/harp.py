"""Valves for water and air at a Harp Behavior board. The board times each opening, so a program that stands still leaves no valve open.

Lines: Harp/SupplyPort0 to 2 (12 V at the ports, made for valves), Harp/DOPort0 to 2, Harp/DO0 to 3. Each works for itself, with whole ms.

Not yet run on a board. What to check: ../harp_behavior.py.
"""

from __future__ import annotations

import time

from ...engine.device import Wire
from ...engine.licks.valves import HARP, Valves, split_line, takes_harp
from .. import harp_behavior

MARGIN_S = 0.002  # after an opening, before the next one of the same output


class HarpValves(Valves):
    driver, title = "harp", "Harp Behavior board"
    wiring = (Wire("harp.port", "Serial port of the Harp board", "com"),
              *(Wire(f"valves.{key}.line", f"Output of {words}", "text", needed=False, hint="Harp/SupplyPort0")
                for key, words in (("water_a", "the water valve A"), ("water_b", "the water valve B"), ("puff", "the air puff"), ("cue", "the cue"))))
    note = "Valves belong to the 12 V outputs of the ports (Harp/SupplyPort0 to 2). Measure each output with an oscilloscope before a mouse is there."

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self._board = None
        self._outputs: list[str] = []
        self._used: list[str] = []  # all that were touched
        self._until: dict[str, float] = {}

    def open(self) -> str:
        self._board = harp_behavior.take(self.cfg["harp"]["port"])
        self.label = f"Harp Behavior board (firmware {self._board.firmware})"
        return self.label

    def _prepare(self, lines):
        if other := [line for line in lines if not takes_harp(line)]:
            raise ValueError(f"{', '.join(other)}: an output of the Harp board has the form {HARP}/SupplyPort0.")
        if self._board.problem:
            old, self._board = self._board, None
            harp_behavior.leave(old)
            self._board = harp_behavior.take(self.cfg["harp"]["port"])
        self._outputs = [split_line(line)[1] for line in lines]
        self._used = list(dict.fromkeys([*self._used, *self._outputs]))
        self._until = {}
        self._board.low(self._used)
        self._board.prepare(self._outputs)

    def _over(self, line):
        output = split_line(line)[1]
        if output not in self._outputs:
            raise RuntimeError(f"{line} is not one of the lines in use.")
        return time.perf_counter() >= self._until.get(output, 0.0)

    def _pulse(self, line, ms):
        output, ms = split_line(line)[1], harp_behavior.whole_ms(ms)
        self._board.pulse(output, ms)
        self._until[output] = time.perf_counter() + ms / 1000 + MARGIN_S

    def _low(self):
        self._until = {}
        if self._board is not None:
            self._board.low(self._used)

    def close(self):
        board = self._board
        if board is None:
            return
        try:
            super().close()
        finally:
            self._board = None
            harp_behavior.leave(board)
