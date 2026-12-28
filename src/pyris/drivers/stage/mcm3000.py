"""Thorlabs MCM3000 series (MCM3001, MCM3002, MCM3003), the three-axis controller of Cerna microscopes.

Commands: Thorlabs' "MCM3000 Direct Serial Communication", version 2, compared with two Python programs that run it (package MCM3000, and thorlabs_MCM3000
by amsikking). Binary messages, lowest byte first, 460800 baud: 0x040A asks for the encoder of a channel, 0x0453 sends it to a count, 0x0465 stops it. Only
the question is answered. The question whether a motor is busy (0x0480) did not work for the author of thorlabs_MCM3000, so it is not used: after Stop the
encoder has to stand still.

The knob box has no button for a new zero, only Thorlabs' own program (manual), which cannot have the port while pyRIS has it.

Counts per µm, from Thorlabs' table: 25.6 for LNR50S, PHYS24M, MTM-FN1 and DRV014, 4.72441 for ZFM2020, ZFM2030 and PLS-X, 2 for MMP-2XY.

Not yet run by pyRIS with a real one. CHECK there with small moves, first of all the direction of z, and Stop.
"""

import struct
import time

from ...engine.follows import MEASURED
from ...engine.twophoton.devices import do_all
from ..serial_stage import SerialStage, wiring


class Mcm3000(SerialStage):
    driver, title = "mcm3000", "Thorlabs MCM3000"
    position_is = MEASURED
    wiring = wiring("4.72441 for ZFM and PLS-X, 25.6 for LNR50S and PHYS24M, 2 for MMP-2XY", counts_needed=True)
    ZERO_BY_HAND = False
    STANDS = 1  # count that a standing axis may differ between two readings

    def _channel(self, axis) -> int:
        return int(self._motor(axis)) - 1

    def _counted(self, motor):
        try:
            return self._encoder(motor - 1, f"motor {motor}")
        except RuntimeError:  # not every slot of the controller has a motor
            return None

    def _count(self, axis) -> int:
        return self._encoder(self._channel(axis), axis)

    def _encoder(self, channel, axis) -> int:
        self.port.reset_input_buffer()
        self.port.write(struct.pack("<HB3x", 0x040A, channel))
        raw = self.port.read(12)
        if len(raw) != 12 or struct.unpack("<HxxxxH", raw[:8]) != (0x040B, channel):
            raise RuntimeError(f"the stage gave no whole answer to the position of {axis}: {raw!r}")
        return struct.unpack("<i", raw[8:])[0]

    def _read_counts(self):
        return {a: self._count(a) for a in self.axes}

    def _send(self, counts):
        for a, c in counts.items():
            self.port.write(struct.pack("<HHHHi", 0x0453, 6, 0, self._channel(a), round(c)))

    def _stop(self):
        for a in self._z_first():  # all of them first
            self.port.write(struct.pack("<HBBxx", 0x0465, self._channel(a), 1))
        do_all(*(lambda a=a: self._stands(a) for a in self._z_first()))

    def _stands(self, axis):
        end = time.monotonic() + 1.0
        last = self._count(axis)
        while time.monotonic() < end:
            time.sleep(0.1)
            now = self._count(axis)
            if abs(now - last) <= self.STANDS:
                return
            last = now
        raise RuntimeError(f"the stage did not stop {axis}. If it moves, switch the controller off")
