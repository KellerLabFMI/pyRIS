"""Zaber stages with the ASCII protocol (X series, and controllers X-MCB and X-MCC).

Commands: Zaber's "ASCII Protocol Manual", compared with Micro-Manager (Zaber) and Zaber's own package zaber-motion (its list of warnings). "/1 1 move abs
10000" goes to a position in microsteps, "get pos" asks for it, "stop" stops; the answer is "@01 1 OK BUSY -- 0". 115200 baud.

Motor number: that of the device in the chain; for the second axis of a controller 1.2, for the third 1.3. Counts per µm: microsteps per µm, which
follow from the "microstep size" in the data sheet of each stage.

A stage that has lost its reference position (after its power was off) does not know where it is, and pyRIS refuses it. It is never sent home from here,
because that is a long way with an objective above the animal: home it in Zaber's program.

The knob of a stage has no way to set a new zero (manual of the X-MCC): it is where the home sensor is.

Not yet run with a real one. CHECK there with small moves, first of all the direction of z.
"""

import re

from ...engine.twophoton.devices import do_all
from ..serial_stage import SerialStage, wiring

ANSWER = re.compile(r"@(\d\d) (\d) (OK|RJ) (IDLE|BUSY) (\S\S) (.*?)(?::[0-9A-F]{2})?")


class Zaber(SerialStage):
    driver, title = "zaber", "Zaber stage"
    wiring = wiring("1 / its microstep size in µm", counts_needed=True)
    ZERO_BY_HAND = False
    MOTORS = ()  # any device of the chain

    def _address(self, axis) -> tuple:
        device, _, number = str(self._motor(axis)).partition(".")
        return int(device), int(number or 1)

    def _tell(self, axis, command, moves=False) -> str:
        device, number = self._address(axis)
        self.port.reset_input_buffer()
        self.port.write(f"/{device} {number} {command}\n".encode("ascii"))
        for _ in range(10):  # alerts (!) and notes (#) can come in between
            raw = self.port.read_until(b"\n")
            if not raw.endswith(b"\n"):
                raise RuntimeError(f"the stage gave no whole answer to {command!r} of {axis}: {raw!r}")
            text = raw.decode("ascii", errors="replace").strip()
            m = ANSWER.fullmatch(text)
            if m and (int(m[1]), int(m[2])) == (device, number):
                break
        else:
            raise RuntimeError(f"the stage did not answer {command!r} of {axis}")
        if m[3] != "OK":
            raise RuntimeError(f"the stage refused {command!r} of {axis}: {m[6]}")
        if m[5] in ("WR", "WH"):  # no reference position, not homed
            raise RuntimeError(f"the stage has not been homed since its power was off, so it does not know where {axis} is. Home it in Zaber's program, "
                               "with the objective well away")
        if moves and m[5].startswith("F"):
            raise RuntimeError(f"the stage reports the fault {m[5]} of {axis}")
        return m[6]

    def _read_counts(self):
        return {a: int(self._tell(a, "get pos")) for a in self.axes}

    def _send(self, counts):
        for a, c in counts.items():
            self._tell(a, f"move abs {round(c)}", moves=True)

    def _stop(self):
        do_all(*(lambda a=a: self._tell(a, "stop") for a in self._z_first()))
