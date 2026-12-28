"""Scientifica micromanipulators (PatchStar, MicroStar, IVM) at their Motion Card, version 2 or 3: see ../motion_card.py. A stage at such a card is refused.

They have three motors, X, Y and Z. The way along a tilted pipette is made of X and Z: with the angle of the pipette above the horizontal, 1 µm along it is
cos(angle) of X and sin(angle) of Z. The card can do that for its hand control ("approach"), but no public program orders it from the PC, and ACQ4 found that
even to set its angle switches it. So here each order names the places of X and Z. "x" then means where the line of the pipette meets the zero of Z: it stays
the same all along the pipette, and moving x alone moves only the motor X. X and Z may not arrive at the same moment, but a piece of a way is only a few µm.
z alone and the way along the pipette cannot both be used: they would move each other.

The speed within a piece is the one that is set in LinLab or at the hand control. pyRIS does not change it, but orders the pieces one after the other.

What ACQ4 found with real ones: the card can say that nothing moves shortly before that is true, and with the approach switch on, the limit switch of X can stop Z.

Not yet run with a real one. CHECK there, without a pipette: the direction of each axis, that the way along the pipette follows it over some
millimetres, and how far it goes when Stop is pressed.
"""

import math

from ...engine.device import Wire
from ...engine.follows import COUNTED
from ...engine.manipulator import NAMES, ManipulatorDevice
from ..motion_card import MANIPULATORS, MotionCard

ALONG = 4  # as the number of an axis: X and Z together
AXES = {1: "X", 2: "Y", 3: "Z", ALONG: "X and Z together, along the pipette"}


def _along(cfg) -> bool:
    return cfg["manipulator"]["axes"]["approach"].get("unit") == ALONG


class ScientificaManipulator(MotionCard, ManipulatorDevice):
    driver, title = "scientifica", "Scientifica micromanipulator"
    position_is = COUNTED
    what = "manipulator"
    arrived_um = 0.5
    wiring = (Wire("manipulator.com_port", "COM port", "com"),
              *(Wire(f"manipulator.axes.{a}.unit", f"{NAMES[a]}: 1, 2 or 3 for its X, Y or Z" + (", 4 for X and Z together" if a == "approach" else ""), "number",
                     needed=lambda cfg, a=a: a == cfg["manipulator"]["goes_in_with"]) for a in NAMES),
              *(Wire(f"manipulator.axes.{a}.deeper", f"{NAMES[a]}: its count while the tip goes deeper", "choice",
                     needed=lambda cfg, a=a: a == cfg["manipulator"]["goes_in_with"], options=((1, "goes up"), (-1, "goes down")))
                for a in ("z", "approach")),
              Wire("manipulator.approach_deg", "Angle of the pipette above the horizontal", "number", needed=_along),
              Wire("manipulator.approach_x", "Along the pipette, the count of X goes", "choice", needed=_along,
                   options=((1, "the same way as that of Z"), (-1, "against that of Z"))))
    port = None
    _line = None  # x while it goes along the pipette
    _piece = 0.0  # length of the last piece along it
    _sent = math.nan  # its end

    def open(self):
        import serial
        if not self.d["com_port"]:
            raise RuntimeError("its COM port is not entered (manipulator.com_port)")
        if not self.axes:
            raise RuntimeError("no axis is entered (manipulator.axes)")
        used = set(self.axes.values())
        if not used <= set(AXES) or ALONG in used and self.axes.get("approach") != ALONG:
            raise RuntimeError("the number of an axis is 1 for X, 2 for Y or 3 for Z, and for Approach also 4 for X and Z together (manipulator.axes)")
        self.along = ALONG in used
        if self.along:
            if 3 in used:
                raise RuntimeError("z alone and the way along the pipette cannot both be used: leave the number of z empty")
            if self.d["approach_deg"] is None or self.d["approach_x"] is None:
                raise RuntimeError("the angle of the pipette or the direction of X along it is not entered (manipulator.approach_deg, manipulator.approach_x)")
            angle = math.radians(float(self.d["approach_deg"]))
            self.up, self.over = math.sin(angle), math.cos(angle) * int(self.d["approach_x"])  # of Z and of X, for 1 µm along the pipette
        self.port = serial.Serial(self.d["com_port"], 38400, timeout=0.3, write_timeout=1)
        try:
            version = self._find(38400)
            kind = self._ask("type")
            if kind not in MANIPULATORS:
                raise RuntimeError(f"the device on {self.d['com_port']} says that it is of type {kind!r}. pyRIS knows no manipulator of that type: is it the stage?")
        except Exception:
            self.close()
            raise
        return f"Scientifica {MANIPULATORS[kind]}, controller version {version} ({self.d['com_port']})"

    def _ask(self, command: str) -> str:
        self.port.reset_input_buffer()
        self.port.write(f"{command}\r".encode("ascii"))
        raw = self.port.read_until(b"\r")
        if not raw.endswith(b"\r"):
            raise RuntimeError(f"the manipulator gave no whole answer to {command!r}: {raw!r}")
        return raw.decode("ascii", errors="replace").strip()

    # ------------------------------------------------------------------ what it can do
    def _at(self, motor: int) -> float:
        return self._count(motor) / self.COUNTS

    def take(self):
        self._line = None

    def position(self, axis):
        motor = self.axes[axis]
        if motor == ALONG:
            return self._at(3) / self.up
        if motor != 1 or not self.along:
            return self._at(motor)
        on_the_way = self._line is not None and self.moves()  # asked first: what is read after it stands still is final
        line = self._at(1) - self.over * self._at(3) / self.up
        return self._line if on_the_way and abs(line - self._line) <= self._piece + self.arrived_um else line  # one motor can be ahead of the other

    def second(self, axis):
        """It has only one counter for each axis."""
        return self.position(axis)

    def go(self, axis, um):
        motor, at = self.axes[axis], {m: self._at(m) for m in (1, 2, 3)}
        if motor == ALONG:
            along = at[3] / self.up
            line = at[1] - self.over * along
            # an order that is sent again can find X there and Z not yet: the line is that of the first order, unless somebody has moved it since
            if self._line is None or abs(line - self._line) > abs(um - along) + self.arrived_um:
                self._line = line
            self._piece = max(self._piece if um == self._sent else 0.0, abs(um - along))
            self._sent = um
            at.update({1: self._line + self.over * um, 3: self.up * um})
        else:
            self._line = None
            at[motor] = um + (self.over * at[3] / self.up if self.along and motor == 1 else 0.0)
        self._order("abs {} {} {}".format(*(round(at[m] * self.COUNTS) for m in (1, 2, 3))))

    def moves(self):
        return self._number("S") != 0

    def stop(self, axis):
        """Of the whole manipulator."""
        self._line = None
        self._stand_still()

    def hindered(self, axis):
        return "Is something in its way, or an axis at its end? With the approach switch of the hand control on, the end of X also stops Z."

    def close(self):
        if self.port is not None:
            self.port.close()
        self.port = None
