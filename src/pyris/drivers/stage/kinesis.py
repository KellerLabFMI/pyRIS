"""One linear stage or actuator of Thorlabs with a DC servo motor (Z8 and Z9 series, as at PT1 and MTS stages) at a KDC101 or TDC001. Its messages: apt.py.

Such a controller has one motor, so it is mostly the controller of fine z alone, beside another one for x and y (stage.z_device, two_stages.py).

Counts per µm: Thorlabs lists them for each stage in the protocol. They have to be entered: the controller does not tell them, and the ones that differ by
little are the ones that nobody notices. Moving by hand shows whether they are right (Program settings, Stage).

The zero is where the switch at one end of the travel is, and nothing at the panel sets another one. A controller whose power was off does not know where it
is, and pyRIS refuses it. It is never sent home from here, because that is the whole travel, with an objective above the animal.

After a move to smaller counts the controller goes past the target and comes back (its backlash correction, set in Kinesis). It says how far, and that much has to be
inside of the allowed travel.

Not yet run with a real one. CHECK there with small moves, first of all the direction of z and how soon it stops.
"""

import struct
import time

from ...engine.follows import MEASURED
from ..apt import AT_ONCE, ENABLED, HABITS, HABITS_ARE, HOMED, MOVING, SILENT, STOP, Apt
from ..serial_stage import SerialStage, wiring

MODELS = ("KDC101", "TDC001")
TURNS = {5: "CR1-Z7", 6: "PRM1-Z8"}  # rotation mounts, by what the controller says is at its plug


class Kinesis(Apt, SerialStage):
    driver, title = "kinesis", "Thorlabs DC servo stage"
    position_is = MEASURED
    what = "stage"
    wiring = wiring("From Thorlabs' table for this stage, divided by 1,000: they give counts per mm", counts_needed=True)
    MOTORS = (1,)
    ZERO_BY_HAND = False
    FLOW = True
    STOP_S = 0.5
    past = 0

    def _hello(self):
        self._order(SILENT)  # no messages that nobody asked for
        model, plugged = self._who()
        if model.split("/")[0] not in MODELS:
            raise RuntimeError(f"the device on {self.d['com_port']} is a {model or 'device without a name'}, not a {' or '.join(MODELS)}")
        if plugged in TURNS:
            raise RuntimeError(f"a rotation mount ({TURNS[plugged]}) is at this {model}, not a linear stage")
        self.label = f"{self.title}, {model} ({self.d['com_port']})"
        self.past = abs(struct.unpack("<i", self._ask(HABITS, HABITS_ARE, 6, first=1)[2:6])[0])

    def _beyond(self, a):
        return self.past / abs(self._factor(a))

    def _busy(self):
        return bool(self._state() & MOVING)

    def _counted(self, motor):
        return self._at()

    def take(self):
        state = self._state()
        if not state & HOMED:
            raise RuntimeError("The stage has not been homed since its power was off, so it does not know where it is. Home it in Kinesis or at its panel, with the "
                               "objective well away")
        if not state & ENABLED:
            raise RuntimeError("The motor is off. Switch it on in Kinesis or at the panel of its controller")
        super().take()

    def _read_counts(self):
        return {a: self._at() for a in self.axes}

    def _send(self, counts):
        for c in counts.values():
            self._go(round(c))

    def _stop(self):
        self._order(STOP, 1, AT_ONCE)
        end = time.monotonic() + self.STOP_S
        while self._state() & MOVING:
            if time.monotonic() > end:
                raise RuntimeError("the stage still moves after Stop. Switch its controller off")
            time.sleep(0.02)
