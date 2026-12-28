"""Yokogawa CSU-22, the unit before the CSU-X1. Its commands are not those of the later units (drivers/yokogawa.py).

A command ends with CR. The second letter of the answer is A when it was done and N when it was not understood; that to a new speed comes once the disk has it.
`rsn` tells the shutter and the filter for less light in the bits of its third character, `rsm` the speed. The facts are those that Micro-Manager's adapter
for this unit uses; its code is not used here.

No command stops the motor. The filter cubes are not here: the adapter reads their place in a way that cannot be right, so it could not be checked.

Not yet run with a unit. CHECK there: the baud rate, and whether `rsm` tells the speed of the disk itself or the one that was set.
"""

import re

from ...engine.confocal.device import SerialDisk
from ...engine.follows import UNKNOWN
from ..disk_wires import COM_PORT

FULL_LIGHT, SHUT = 4, 2  # bits of rsn


class Csu22(SerialDisk):
    driver, title = "yokogawa_csu22", "Yokogawa CSU-22"
    position_is = UNKNOWN
    wiring = (COM_PORT,)
    can = ("speed", "shutter")
    TIMEOUT_S = 20.0  # for a new speed
    wanted = None

    def open(self):
        self.open_port()
        try:
            self.wanted = self._rpm()
            self._bits()
            self._shutter(False)
        except Exception:
            self.close_port()
            raise
        self.parts = {"neutral": 2}  # 10 %, all of the light
        self.label = f"{self.title} ({self.d['com_port']})"
        self.connected = True

    def tell(self, command):
        answer = self.ask(command)
        if answer[1:2] == "N":
            raise RuntimeError(f"the disk unit did not understand {command}")
        if answer[1:2] != "A":
            raise RuntimeError(f"the disk unit answered {answer!r} to {command}")

    def _bits(self):
        answer = self.ask("rsn", 2.0)
        if not answer[2:3].isdigit():
            raise RuntimeError(f"the disk unit answered {answer!r} to rsn")
        return int(answer[2])

    def _rpm(self):
        answer = self.ask("rsm", 2.0)
        found = re.match(r"\s*(\d+)", answer)
        if found is None:
            raise RuntimeError(f"the disk unit answered {answer!r} to rsm")
        return int(found[1])

    def _speed(self, rpm):
        self.tell(f"ms{round(rpm)}")
        self.wanted = round(rpm)

    def _shutter(self, is_open):
        self.tell("sh0" if is_open else "sh1")

    def _part(self, name, position):
        """The unit moves it only behind a closed shutter."""
        was_open = not self._bits() & SHUT
        if was_open:
            self._shutter(False)
        self.tell(f"nd{position - 1}")
        if was_open:
            self._shutter(True)

    def status(self):
        rpm, bits = self._rpm(), self._bits()
        return {"rpm": rpm, "wanted": self.wanted, "spinning": rpm > 0, "shutter": not bits & SHUT, "in_beam": None,
                "parts": {"neutral": 2 if bits & FULL_LIGHT else 1}}
