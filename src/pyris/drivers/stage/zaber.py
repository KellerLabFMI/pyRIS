"""Zaber stages with the ASCII protocol (X series, and controllers X-MCB and X-MCC).

Commands: Zaber's "ASCII Protocol Manual", compared with Micro-Manager (Zaber) and Zaber's own package zaber-motion (its list of warnings). "/1 1 move abs
10000" goes to a position in microsteps, "get pos" asks for it, "stop" stops; the answer is "@01 1 OK BUSY -- 0". 115200 baud.

Each answer names only the most urgent warning, so a lost reference position can hide behind a stall. "warnings" names them all ("03 FS WM WR"); it is asked
before anything moves. A fault stays until it is cleared (command "warnings clear"), and the stage takes a move all the same: so it is asked first, not after.

Motor number: that of the device in the chain; for the second axis of a controller 1.2, for the third 1.3. Counts per µm: microsteps per µm, which
follow from the "microstep size" in the data sheet of each stage.

A stage that has lost its reference position (after its power was off) does not know where it is, and pyRIS refuses it. It is never sent home from here,
because that is a long way with an objective above the animal: home it in Zaber's program.

Only a stage with an encoder can notice that it is blocked: it then says FS (Zaber, "Stall Detection and Recovery"). One without an encoder does not know the
setting encoder.count, and its position is that of the steps.

The knob of a stage has no way to set a new zero (manual of the X-MCC): it is where the home sensor is.

Not yet run with a real one. CHECK there with small moves, first of all the direction of z.
"""

import re

from ...engine.follows import COUNTED, MEASURED, UNKNOWN, worst
from ...engine.twophoton.devices import do_all
from ..serial_stage import SerialStage, wiring

FASTEST_MM_S = 8.0  # as at the stages of ASI: pyRIS looks about every 0.3 s whether the stage is where it should be. Zaber's own setting is often more
STALLED = "FS"  # stalled and stopped
NO_REFERENCE = ("WR", "WH")  # no reference position; it has one, but not that of its calibration
ANSWER = re.compile(r"@(\d\d) (\d) (OK|RJ) (IDLE|BUSY) (\S\S) (.*?)(?::[0-9A-F]{2})?")


class Zaber(SerialStage):
    driver, title = "zaber", "Zaber stage"
    position_is = UNKNOWN
    wiring = wiring("1 / its microstep size in µm", counts_needed=True)
    ZERO_BY_HAND = False
    MOTORS = ()  # any device of the chain

    def _address(self, axis) -> tuple:
        device, _, number = str(self._motor(axis)).partition(".")
        return int(device), int(number or 1)

    def _hello(self):
        self._stands = ""  # the axis that said last that it is blocked
        for a in self.axes:
            self._ready(a)
        self.position_is = worst(*map(self._place, self.axes))

    def _place(self, axis) -> str:
        try:
            self._tell(axis, "get encoder.count")
        except RuntimeError:
            return COUNTED
        return MEASURED

    def _stalled(self):
        return self._stands

    def _ready(self, axis, moves=False) -> None:
        """Refuses an axis that does not know where it is and, before a move, one with a fault."""
        flags = self._tell(axis, "warnings").split()[1:]
        self._homed(axis, flags)
        fault = [f for f in flags if f.startswith("F")]
        if moves and fault:
            raise RuntimeError(f"the stage reports the fault {', '.join(fault)} of {axis} and is not moved. Look for the cause, then clear it in Zaber's program "
                               "(command: warnings clear)")

    @staticmethod
    def _homed(axis, flags) -> None:
        if any(f in NO_REFERENCE for f in flags):
            raise RuntimeError(f"the stage has not been homed since its power was off, so it does not know where {axis} is. Home it in Zaber's program, "
                               "with the objective well away")

    def take(self):
        self._stands = ""
        for a in self.axes:
            per_mm_s = 1.6384 * 1000 * abs(self._factor(a))  # maxspeed counts microsteps in 1.6384 s
            speed = float(self._tell(a, "get maxspeed")) / per_mm_s
            if speed > FASTEST_MM_S:
                raise RuntimeError(f"The controller moves {a} with up to {speed:.3g} mm/s. pyRIS could not stop it in time, and moves it only with {FASTEST_MM_S:g} mm/s or "
                                   f"less: set maxspeed of this axis to {int(5 * per_mm_s)} (5 mm/s) in Zaber's program")
        super().take()

    def _tell(self, axis, command) -> str:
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
        if command != "stop":  # which it has carried out, homed or not
            self._homed(axis, (m[5],))
        if m[5] == STALLED:
            self._stands = axis
        return m[6]

    def _read_counts(self):
        return {a: int(self._tell(a, "get pos")) for a in self.axes}

    def _send(self, counts):
        for a in counts:  # all of them before the first one moves
            self._ready(a, moves=True)
        for a, c in counts.items():
            self._tell(a, f"move abs {round(c)}")

    def _stop(self):
        do_all(*(lambda a=a: self._tell(a, "stop") for a in self._z_first()))
