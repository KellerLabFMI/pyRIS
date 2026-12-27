"""Applied Scientific Instrumentation: MS-2000 and Tiger controllers.

Commands: ASI's manual "MS2000 Programming" (docs.asiimaging.com), compared with Micro-Manager (ASIStage, ASITiger) and navigate (TheDeanLab), which run
them. "W X" gives a position, "M X=1234" moves and is answered at once, HALT stops; positions in 0.1 µm, answers begin with :A, errors with :N. 9600 baud at
the MS-2000, 115200 at the Tiger.

Each axis is asked for alone: the positions of several come in the order of the cards in the controller, not in the order of the question (navigate).

The button ZERO of the controller makes the present place the new zero, and ends a move that was ordered here (manual, "MS2000 Operation"). So pyRIS moves
the stage only if its zero lies away from the allowed travel, as with the MCM5000.

Not yet run with a real one. CHECK there with small moves, first of all the direction of z; the letters of the axes at a Tiger can be others than X, Y, Z.
"""

from ..serial_stage import SerialStage, wiring

ERRORS = {"-1": "unknown command", "-2": "unknown axis", "-3": "a value is missing", "-4": "out of range", "-5": "failed", "-6": "undefined error"}


class Asi(SerialStage):
    driver, title = "asi", "ASI stage"
    wiring = wiring()
    COUNTS = 10

    def _letter(self, axis) -> str:
        return "XYZ"[int(self._motor(axis)) - 1]

    def _tell(self, command) -> str:
        answer = self._ask(command, end=b"\n")
        if not answer.startswith(":A"):
            code = answer.removeprefix(":N")
            raise RuntimeError(f"the stage answered {answer!r} to {command}" + (f": {ERRORS[code]}" if code in ERRORS else ""))
        return answer[2:].strip()

    def _count(self, axis) -> float:
        command = f"W {self._letter(axis)}"
        answer = self._tell(command)
        try:
            return float(answer)
        except ValueError:
            raise RuntimeError(f"the stage answered {answer!r} to {command}") from None

    def _read_counts(self):
        return {a: self._count(a) for a in self.axes}

    def _send(self, counts):
        self._tell("M " + " ".join(f"{self._letter(a)}={c:.1f}" for a, c in counts.items()))

    def _stop(self):
        answer = self._ask("HALT", end=b"\n")
        if not answer.startswith((":A", ":N-21")):  # -21: a move was ended by it
            raise RuntimeError(f"the stage did not confirm Stop (its answer: {answer!r}). If it moves, switch the controller off")
