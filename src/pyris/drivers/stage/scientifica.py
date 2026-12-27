"""Scientifica stages and manipulators (SliceScope, HyperScope, PatchStar, MicroStar) at their Motion Card, version 2 or 3.

Commands: as in ACQ4 (acq4/drivers/Scientifica) and Micro-Manager (Scientifica), which both run them; Scientifica's own list was not available. Each ends
with a return and is answered with one line: "scientifica" with Y519, "ver" with the version of the card, PX, PY and PZ with a position, "abs x y" and
"absz z" (a move) and STOP with A, S with 0 when nothing moves. Errors begin with E.

The size of a count depends on the version: 0.1 µm for 2, 0.01 µm for 3. Micro-Manager goes by the baud rate instead, but a card of version 3 goes back to
9600 baud when its power was off (ACQ4), and would then be moved ten times too little. So the version is asked for, and both baud rates are tried.

The zero can be set anywhere (LinLab, ACQ4), and whether that is possible at a control device too is not known. So pyRIS moves the stage only if its zero lies
away from the allowed travel, as with the MCM5000.

LinLab must be closed: only one program can have the port. Not yet run with a real one. CHECK there with small moves, first of all the direction of z; and
the positions against the display of LinLab.
"""

import time

from ..serial_stage import SerialStage, wiring

BAUDS = (9600, 38400)
PER_UM = {2: 10, 3: 100}  # version of the card -> counts per µm


class Scientifica(SerialStage):
    driver, title = "scientifica", "Scientifica stage"
    wiring = wiring()
    COUNTS = PER_UM[2]  # that of this card from _hello on

    def _hello(self):
        first = int(self.d["baud"])
        heard = []
        for baud in (first, *(b for b in BAUDS if b != first)):
            self.port.baudrate = baud
            for _ in range(2):  # what was sent with the other baud rate can spoil the first answer
                try:
                    heard.append(self._ask("scientifica"))
                except RuntimeError:
                    continue
                if heard[-1] == "Y519":
                    break
            else:
                continue
            break
        else:
            raise RuntimeError(f"no Scientifica controller answered on {self.d['com_port']}" + (f", only {heard[-1]!r}" if heard else ""))
        version = self._ask("ver")
        try:
            self.COUNTS = PER_UM[int(float(version))]
        except (KeyError, ValueError):
            raise RuntimeError(f"pyRIS does not know version {version!r} of the Scientifica controller, so not how long its counts are") from None
        self.label = f"{self.title}, controller version {version} ({self.d['com_port']})"

    def _number(self, command) -> int:
        answer = self._ask(command)
        try:
            return int(float(answer))
        except ValueError:
            raise RuntimeError(f"the stage answered {answer!r} to {command}") from None

    def _count(self, motor) -> int:
        return self._number("P" + "XYZ"[int(motor) - 1])

    def _counted(self, motor):
        return self._count(motor) * type(self).COUNTS / self.COUNTS

    def _read_counts(self):
        return {a: self._count(self._motor(a)) for a in self.axes}

    def _order(self, command):
        answer = self._ask(command)
        if answer != "A":
            raise RuntimeError(f"the stage answered {answer!r} to {command}")

    def _send(self, counts):
        to = {int(self._motor(a)): round(c) for a, c in counts.items()}
        if 1 in to or 2 in to:  # x and y are one command: the other one stays where it is, or goes on to where it was sent
            both = {**self._under_way(), **to}
            self._order("abs {} {}".format(*(both[m] if m in both else self._count(m) for m in (1, 2))))
        if 3 in to:
            self._order(f"absz {to[3]}")

    def _stop(self):
        self._order("STOP")
        end = time.monotonic() + 1.0
        while self._number("S"):
            if time.monotonic() > end:
                raise RuntimeError("the stage still moves after Stop. Switch the controller off")
            time.sleep(0.05)
