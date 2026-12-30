"""Liquid lens in the head of the UCLA 2P Miniscope (Madruga et al. 2025, doi 10.1038/s41467-025-62534-y) as fine z axis: a Varioptic A-25H1 of Corning
with a driver chip MAX14574 on the head, on the I2C bus of an NI USB-8451 or 8452.

The registers and what is written to them are those of the authors' ETL_control.m (github.com/golshanilab/UCLA_2P_Miniscope). Their slider from 0 to 1000 is
volts here: 24.4 V and 0.0446 V for each step. They go up to 69 V; the data sheet of the lens allows 60 V, so more is refused
(devices/varioptic-lens.yaml).

It is slow and does not follow the clock of the scan, so there are no planes that are imaged in turn (lens.played).

The same adapter switches the amplifier of the mirror on (DIO0, wired so on their interface board). With no voltage at the mirror the beam would stand
still on the brain. So this driver and the scanner tell each other through the array that the devices share:
  mirror_zero  the scanner has 0 V at the inputs of the amplifier and scans nothing: only then the amplifier goes on or, if possible, off
  mirror_on    the amplifier is on, looked at with every reading. Without it no scan starts, and one that runs ends with the shutter closed

Not tried on hardware. CHECK on the first one:
- the line that switches the amplifier, with a meter, before the mirror is connected; and that it is low without the program
- which voltage gives which depth (lens.curve), with a slide on a stage that is moved by known steps; and that larger µm are deeper
- how long the lens takes (lens.slow_ms): no source gives it for this one
"""

import time

from ...engine.device import Need, Wire
from ...engine.follows import ORDERED
from ...engine.twophoton import lens
from ...engine.twophoton.devices import WORLD, Stage, do_all
from ...engine.twophoton.scan import MEMS
from ..needs import moved_by
from ..ni845x import Ni845x

ADDRESS = 0x77
MODE, LOW_BITS, HIGH_BITS, COMMAND, DRIVER = 0x03, 0x04, (0x05, 0x06, 0x07, 0x08), 0x09, 0x0A  # registers of the MAX14574
AWAKE, ASLEEP, UPDATE, CURRENT = 3, 0, 2, 2
FIRST_V, LAST_V, STEPS = 24.4, 70.0, 1023
AMPLIFIER = 0  # DIO0


def steps(volts: float) -> int:
    n = round((volts - FIRST_V) / (LAST_V - FIRST_V) * STEPS)
    if not 0 <= n <= STEPS:
        raise ValueError(f"The driver of the lens gives {FIRST_V:g} to {LAST_V:g} V, not {volts:g} V (lens.curve).")
    return n


class VariopticLens(Stage):
    driver, title = "varioptic_lens", "Varioptic lens on an NI USB-845x"
    position_is = ORDERED
    can_be_lens = True
    needs = (Need("A MEMS mirror: the lens is in the head of a miniscope and switches the amplifier of its mirror.", moved_by(MEMS), "scanner"),)
    wiring = (
        Wire("lens.resource", "Name of the NI USB-845x in NI MAX", "visa"),
        Wire("lens.slow_ms", "The lens has arrived after (ms)", "number", start=True, hint="Not known for this lens: measure it with a slide"),
    )
    WAIT_S = 20.0  # for the scanner, which is opened by another process at the same time
    bus = None

    def open(self):
        self.need(self.cfg["lens"], "lens", "resource")
        points = lens.curve(self.cfg)
        for v in points[:, 0]:
            steps(v)
        if self.world is None:
            raise RuntimeError("the lens works only together with the scanner: it switches the amplifier of the mirror")
        self._tell(mirror_on=0)
        self.bus = Ni845x(str(self.cfg["lens"]["resource"]), ADDRESS)
        try:
            self.bus.set_line(AMPLIFIER, False)
            self.bus.as_output(AMPLIFIER)
            self.bus.set_line(AMPLIFIER, False)
            for register, value in ((MODE, AWAKE), (COMMAND, UPDATE), (DRIVER, CURRENT)):
                self.bus.write(register, value)
            self.at = self.to = lens.rest_um(self.cfg)
            self.due = 0.0
            self._write(self.at)
            if not self._mirror_at_zero(self.WAIT_S):
                raise RuntimeError("the scanner is not connected, so the amplifier of the mirror stays off")
            self.bus.set_line(AMPLIFIER, True)
            self._look()
            self._tell(mirror_on=1)
        except Exception:
            self._end()
            raise
        self.label = f"Varioptic lens, {points[0, 1]:g} to {points[-1, 1]:g} µm"
        self.connected = True

    def _mirror_at_zero(self, wait_s):
        end = time.monotonic() + wait_s
        while not self.world[WORLD.index("mirror_zero")]:
            if time.monotonic() > end:
                return False
            time.sleep(0.02)
        return True

    def _look(self):
        """Is the adapter there, and the amplifier on? Asked twice, because the answer no ends a scan."""
        for _ in range(2):
            try:
                if self.bus.line(AMPLIFIER):
                    return
                why = "the amplifier of the mirror is off"
            except Exception as error:
                why = str(error)
        self._tell(mirror_on=0)
        raise RuntimeError(why)

    def _write(self, um):
        n = steps(float(lens.volts(self.cfg, um)))
        self.bus.write(LOW_BITS, (n & 3) * 0b01010101)
        for register in HIGH_BITS:
            self.bus.write(register, n >> 2)
        self.bus.write(COMMAND, UPDATE)

    def position(self):
        self._look()
        if time.monotonic() >= self.due:
            self.at = self.to
        return {"z_fine": self.at}

    def _move(self, target):
        self._write(target["z_fine"])
        self.to, self.due = target["z_fine"], time.monotonic() + float(self.cfg["lens"]["slow_ms"]) / 1000

    def _stop(self):
        """A move is over before anybody could stop it: waits for its end."""
        time.sleep(max(0.0, self.due - time.monotonic()))
        self.at = self.to

    def _end(self):
        """The scan ends first, then the amplifier goes off, then the lens."""
        bus, self.bus = self.bus, None
        self._tell(mirror_on=0)
        if bus is None:
            return
        self._mirror_at_zero(3.0)  # if the scanner does not answer, off is still better
        try:
            do_all(lambda: bus.set_line(AMPLIFIER, False), lambda: bus.write(MODE, ASLEEP))
        finally:
            bus.close()

    def close(self):
        try:
            super().close()
        finally:
            self._end()
