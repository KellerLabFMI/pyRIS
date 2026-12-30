"""Applied Scientific Instrumentation: MS-2000 and Tiger controllers.

Commands: ASI's manual "MS2000 Programming" (docs.asiimaging.com), compared with Micro-Manager (ASIStage, ASITiger) and navigate (TheDeanLab), which run
them. "W X" gives a position, "M X=1234" moves and is answered at once, HALT stops; answers begin with :A, errors with :N. 9600 baud at the MS-2000, 115200
at the Tiger.

What the controller is set to is asked, not assumed: UM, the units per mm (10000, so 0.1 µm, when it is new; Micro-Manager can set -10000), and B, how far it
goes past each target to come to it always from the same side (0.04 mm with most screws). That way belongs to the move, and to its limits. "/" says whether a
move is going on (B) or not (N): an axis at its target may only be passing.

Each axis is asked for alone: the positions of several come in the order of the cards in the controller, not in the order of the question (navigate).

The button ZERO of the controller makes the present place the new zero, and ends a move that was ordered here (manual, "MS2000 Operation"). So pyRIS moves
the stage only if its zero lies away from the allowed travel, as with the MCM5000.

Not yet run with a real one. CHECK there with small moves, first of all the direction of z; the letters of the axes at a Tiger can be others than X, Y, Z.
"""

import re

from ...engine.follows import MEASURED
from ..serial_stage import SerialStage, wiring

ERRORS = {"-1": "unknown command", "-2": "unknown axis", "-3": "a value is missing", "-4": "out of range", "-5": "failed", "-6": "undefined error"}
BACKLASH_MM = 0.04  # the largest that a controller has when it is new; for one that does not tell it
FASTEST_MM_S = 8.0  # the usual screws do not go faster. pyRIS looks about every 0.3 s whether the stage is where it should be


class Asi(SerialStage):
    driver, title = "asi", "ASI stage"
    position_is = MEASURED
    wiring = wiring()
    COUNTS = 10  # of an axis that does not tell its units

    def _hello(self):
        self._units, self._past = {}, {}  # axis: units of the controller per µm; µm
        for a in self.axes:
            units, past = self._per_um(self._letter(a)), self._setting("B", self._letter(a))
            if units < 1:
                raise RuntimeError(f"the controller counts {a} in steps of {1 / units if units else 0:g} µm (its setting UM {self._letter(a)}), pyRIS needs 1 µm or less")
            self._units[a], self._past[a] = units, 1000 * (BACKLASH_MM if past is None else abs(past))

    def _per_um(self, letter) -> float:
        units = self._setting("UM", letter)
        return self.COUNTS if units is None else abs(units) / 1000  # places and moves both have its sign

    def _counted(self, motor):
        letter = "XYZ"[motor - 1]
        try:
            return self._where(letter) * self.COUNTS / self._per_um(letter)
        except (RuntimeError, ZeroDivisionError):  # not every controller has all three
            return None

    def _setting(self, name, letter) -> float | None:
        """None: this controller does not know it."""
        command = f"{name} {letter}?"
        answer = self._ask(command, end=b"\n")  # ":X=0.040000 A" or ":A X=5.745920"
        if m := re.search(rf"\b{letter}=\s*(-?\d+(?:\.\d*)?)", answer):
            return float(m[1])
        if answer.startswith(":N"):
            return None
        raise RuntimeError(f"the stage answered {answer!r} to {command}")

    def _factor(self, axis):
        return self._units[axis] * (-1 if self.d["axes"][axis].get("invert") else 1)

    def _beyond(self, a):
        return self._past[a]

    def _busy(self):
        answer = self._ask("/", end=b"\n")
        if answer[:1] not in ("N", "B"):
            raise RuntimeError(f"the stage answered {answer!r} to the question whether it moves")
        return answer[0] == "B"

    def take(self):
        for a in self.axes:
            speed = self._setting("S", self._letter(a))
            if speed is not None and speed > FASTEST_MM_S:
                raise RuntimeError(f"The controller moves {a} with up to {speed:g} mm/s. pyRIS could not stop it in time, and moves it only with {FASTEST_MM_S:g} mm/s or "
                                   f"less: send S {self._letter(a)}=5 in ASI's program")
        super().take()

    def _letter(self, axis) -> str:
        return "XYZ"[int(self._motor(axis)) - 1]

    def _tell(self, command) -> str:
        answer = self._ask(command, end=b"\n")
        if not answer.startswith(":A"):
            code = answer.removeprefix(":N")
            raise RuntimeError(f"the stage answered {answer!r} to {command}" + (f": {ERRORS[code]}" if code in ERRORS else ""))
        return answer[2:].strip()

    def _where(self, letter) -> float:
        command = f"W {letter}"
        answer = self._tell(command)
        try:
            return float(answer)
        except ValueError:
            raise RuntimeError(f"the stage answered {answer!r} to {command}") from None

    def _read_counts(self):
        return {a: self._where(self._letter(a)) for a in self.axes}

    def _send(self, counts):
        self._tell("M " + " ".join(f"{self._letter(a)}={c:.1f}" for a, c in counts.items()))

    def _stop(self):
        answer = self._ask("HALT", end=b"\n")
        if not answer.startswith((":A", ":N-21")):  # -21: a move was ended by it
            raise RuntimeError(f"the stage did not confirm Stop (its answer: {answer!r}). If it moves, switch the controller off")
