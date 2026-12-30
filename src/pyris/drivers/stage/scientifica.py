"""Scientifica stages (SliceScope, HyperScope) at their Motion Card, version 2 or 3: see ../motion_card.py. A micromanipulator at such a card is refused
here: it has a driver of its own (../manipulator/scientifica.py), which knows that a tip can be in the brain.

The zero can be set anywhere (LinLab, ACQ4), and whether that is possible at a control device too is not known. So pyRIS moves the stage only if its zero lies
away from the allowed travel, as with the MCM5000.

Not yet run with a real one. CHECK there with small moves, first of all the direction of z; and the positions against the display of LinLab.
"""

from ...engine.follows import COUNTED
from ..motion_card import MANIPULATORS, PER_UM, MotionCard
from ..serial_stage import SerialStage, wiring


class Scientifica(MotionCard, SerialStage):
    driver, title = "scientifica", "Scientifica stage"
    position_is = COUNTED
    what = "stage"
    wiring = wiring()
    COUNTS = PER_UM[2]  # that of this card from _hello on

    def _hello(self):
        version = self._find(int(self.d["baud"]))
        kind = self._ask("type")
        if kind in MANIPULATORS:
            raise RuntimeError(f"the device on {self.d['com_port']} is a micromanipulator ({MANIPULATORS[kind]}), not a stage")
        self.label = f"{self.title}, controller version {version} ({self.d['com_port']})"

    def _counted(self, motor):
        return self._count(motor) * type(self).COUNTS / self.COUNTS

    def _read_counts(self):
        return {a: self._count(self._motor(a)) for a in self.axes}

    def _send(self, counts):
        to = {int(self._motor(a)): round(c) for a, c in counts.items()}
        if 1 in to or 2 in to:  # x and y are one command: the other one stays where it is, or goes on to where it was sent
            both = {**self._under_way(), **to}
            self._order("abs {} {}".format(*(both[m] if m in both else self._count(m) for m in (1, 2))))
        if 3 in to:
            self._order(f"absz {to[3]}")

    def _stop(self):
        self._stand_still()
