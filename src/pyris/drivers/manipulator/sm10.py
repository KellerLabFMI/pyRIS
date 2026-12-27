"""Luigs & Neumann SM-10, the present control box of their micromanipulators, over its serial line (USB).

Its messages are built like those of the SM-5 and have the same numbers, compared in three programs that run it: holypipette, LN-Remote and
Lnscope-GUI. The last one gives the contents of the maker's "SM10 Interface description V1.0" and answers of a real box. What differs:

- 115200 baud, and no connection to begin or to end: the box always listens to the PC and to the hand control.
- An answer names the message that it belongs to, but not the axis. So after silence a question is asked that is asked nowhere else, and what comes
  before its answer is thrown away: a late position cannot be taken for that of another axis.
- One real box ended all its answers with BB BB in place of the CRC. That is accepted, so with such a box a garbled number can only be seen by its value.
- The state of an axis has 8 bytes, not 7. The first two mean the same.

Only absolute moves are sent, at the slow positioning speed of the box: the authors of holypipette found relative ones to fail. Nothing is set in the box.

Not yet run by pyRIS with a real box. CHECK there, without a pipette: the numbers of the axes (a box with a stage and a manipulator counts them through:
for example 1 to 3 and 7 to 9), the direction of each, and Stop.
"""

import math
import time

from .sm5 import STOP, Sm5, crc, message

POWER = 0x011E  # asked only to find the place in the answers again
NO_CRC = b"\xbb\xbb"


class Sm10(Sm5):
    driver, title = "sm10", "Luigs & Neumann SM-10"
    BAUD = 115200

    def _answer(self) -> tuple:
        """The number of the message that is answered, and what it says."""
        head = self.port.read(4)
        if len(head) < 4:
            raise RuntimeError("the control box did not answer")
        if head[0] != 0x06:
            raise RuntimeError(f"the control box gave an answer that is none: {head!r}")
        rest = self.port.read(head[3] + 2)
        if len(rest) < head[3] + 2 or rest[-2:] not in (crc(rest[:-2]), NO_CRC):
            raise RuntimeError("an answer of the control box was garbled")
        return int.from_bytes(head[1:3], "big"), rest[:-2]

    def _exchange(self, number, data):
        self.port.reset_input_buffer()
        self.port.write(message(number, data))
        to, said = self._answer()
        if to != number:
            raise RuntimeError("an answer of the control box came late")
        return said

    def _find_place(self):
        """All that was asked before is answered, or will never be."""
        self.port.reset_input_buffer()
        self.port.write(message(POWER, bytes([min(self.axes.values())])))
        while self._answer()[0] != POWER:
            pass
        self._last = time.monotonic()

    def _ask(self, number, axis="", data=b""):
        whole = bytes([self.axes[axis]]) + data
        for attempt in range(3):
            try:
                if self._last == -math.inf:
                    if number == STOP:
                        self.port.write(message(number, whole))  # at once. Whether it was heard is found out below
                    self._find_place()
                return self._exchange(number, whole)
            except RuntimeError as error:
                problem = error
                self._last = -math.inf
        raise problem

    def take(self):
        self._find_place()

    def leave(self):
        """There is no connection to end."""
