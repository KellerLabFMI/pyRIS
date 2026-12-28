"""Valves for water and air at a Harp Behavior board. The board times each opening, so a program that stands still leaves no valve open.

Lines: Harp/SupplyPort0 to 2 (12 V at the ports, made for valves), Harp/DOPort0 to 2, Harp/DO0 to 3, a tone or a dimmed light as Harp/PWM0 to 3 (out of DO0 to 3), lights as
Harp/LED0, 1 and Harp/RGB0, 1. Each works for itself, with whole ms.

Harp/Servo2 and 3 are motors at DO2 and DO3: they go to one place, and after the time back to rest. The board has no clock for that, so the way back is sent from here and can come
some ms late. If the program is ended by force, the motor stays where it is until pyRIS connects again. So nothing that must not last belongs there.

Not yet run on a board. What to check: ../harp_behavior.py.
"""

from __future__ import annotations

import copy
import threading
import time

from ...engine.device import Wire
from ...engine.licks.valves import HARP, Valves, split_line, takes_harp
from .. import harp_behavior

MARGIN_S = 0.002  # after an opening, before the next one of the same output
BACK_S = 0.5  # so long a servo motor still gets pulses at the end, for its way back to rest


class HarpValves(Valves):
    driver, title = "harp", "Harp Behavior board"
    wiring = (Wire("harp.port", "Serial port of the Harp board", "com"),
              *(Wire(f"valves.{key}.line", f"Output of {words}", "text", needed=False, hint="Harp/SupplyPort0")
                for key, words in (("water_a", "the water valve A"), ("water_b", "the water valve B"), ("puff", "the air puff"), ("cue", "the cue"))))
    note = "Valves belong to the 12 V outputs of the ports (Harp/SupplyPort0 to 2). Measure each output with an oscilloscope before an animal is there."

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self._board = None
        self._outputs: list[str] = []
        self._used: list[str] = []  # all that were touched
        self._until: dict[str, float] = {}
        self._back: dict[str, threading.Timer] = {}  # servo motor -> its way back
        self._places: dict[str, tuple[int, int]] = {}  # servo motor -> (rest, given), in µs
        self._moved, self._stuck = 0.0, ""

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
        self._low()
        self._stuck = ""
        h = copy.deepcopy(self.cfg["harp"])
        self._board.prepare(self._outputs, h)
        self._places = {o: (h[f"servo{o[-1]}_rest_us"], h[f"servo{o[-1]}_out_us"]) for o in self._outputs if o in harp_behavior.SERVOS}  # those that were checked

    def _over(self, line):
        output = split_line(line)[1]
        if output not in self._outputs:
            raise RuntimeError(f"{line} is not one of the lines in use.")
        if self._stuck:
            raise RuntimeError(self._stuck)
        return time.perf_counter() >= self._until.get(output, 0.0) and not (output in self._back and self._back[output].is_alive())

    def _pulse(self, line, ms):
        output, ms = split_line(line)[1], harp_behavior.whole_ms(ms)
        if output in harp_behavior.SERVOS:
            self._move(output, ms)
            return
        self._board.pulse(output, ms)
        self._until[output] = time.perf_counter() + ms / 1000 + MARGIN_S

    def _move(self, output, ms):
        board, (rest, out) = self._board, self._places[output]
        board.servo(output, out)
        self._moved = time.monotonic() + ms / 1000

        def back():
            try:
                board.servo(output, rest)
            except Exception as error:  # said with the next opening
                self._stuck = f"{output} has not gone back to rest: {error}"
        self._back[output] = t = threading.Timer(ms / 1000, back)
        t.daemon = True
        t.start()

    def _low(self):
        self._until = {}
        for t in self._back.values():
            t.cancel()
        if any(t.is_alive() for t in self._back.values()):
            self._moved = time.monotonic()
        self._back = {}
        if self._board is not None:
            self._board.low(self._used)

    def close(self):
        board = self._board
        if board is None:
            return
        try:
            super().close()
            if servos := [o for o in self._used if o in harp_behavior.SERVOS]:
                time.sleep(min(BACK_S, max(0.0, self._moved + BACK_S - time.monotonic())))
                board.servos_off(servos)
        finally:
            self._board = None
            harp_behavior.leave(board)
