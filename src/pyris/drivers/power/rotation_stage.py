"""Half-wave plate on an AllMotion rotation stage in front of a polariser.

Light = sin(2 (angle - zero))^2, so 45 degrees of the plate go from the least to the most light. Commands are those of the
AllMotion controllers: /1A<counts>R goes to a position, /1?8 asks for the encoder, /1TR stops. While it moves, the controller
refuses a new position, so a move that is still going on is ended first (dragging the slider).

Not yet run on a rig. CHECK there: counts per degree, the angle with the least light, and that the stage finds its zero
again after it was switched off (otherwise the power is wrong).
"""

import re
import time

from ...engine.device import Wire
from ...engine.follows import MEASURED
from ...engine.twophoton.devices import Power


class RotationStage(Power):
    driver, title = "rotation_stage", "Half-wave plate on a rotation stage"
    position_is = MEASURED
    wiring = (Wire("power.com_port", "COM port of the rotation stage", "com"),
              Wire("power.zero_deg", "Angle with the least light (degrees)", "number"), Wire("power.counts_per_deg", "Counts per degree", "number"))
    port, ready = None, True

    def _open_port(self):
        import serial
        self.port = serial.Serial(self.d["com_port"], 9600, timeout=0.5, write_timeout=1)

    def open(self):
        self.need(self.d, "power", "com_port", "zero_deg", "counts_per_deg")
        self._open_port()
        try:
            self.label = f"rotation stage ({self.d['com_port']}), at {self._counts() / float(self.d['counts_per_deg']):.1f} degrees"
        except RuntimeError:
            self.port.close()
            self.port = None
            raise
        self.connected = True
        self.set_percent(0.0)

    def _ask(self, command):
        self.port.reset_input_buffer()
        self.port.write(f"/{self.d['motor']}{command}\r".encode("ascii"))
        answer = self.port.read_until(b"\n").decode("latin-1")
        m = re.search(r"/0(.)([^\x03]*)", answer, re.S)  # /0, a status byte, the value
        if m is None:
            raise RuntimeError(f"the rotation stage answered {answer!r} to {command}")
        self.ready = bool(ord(m.group(1)) & 0x20)  # else it still moves
        if ord(m.group(1)) & 0x0F:
            raise RuntimeError(f"the rotation stage reports error {ord(m.group(1)) & 0x0F} after {command}")
        return m.group(2).strip()

    def _counts(self):
        value = self._ask("?8")
        try:
            return int(value)
        except ValueError:
            raise RuntimeError(f"the rotation stage gave the position {value!r}") from None

    def _write(self, fraction):
        degrees = float(self.d["zero_deg"]) + 45 * self.phase(fraction)
        self.target = round(degrees * float(self.d["counts_per_deg"]))
        self._goto(self.target)

    def _goto(self, counts):
        self._counts()
        for _ in range(20):
            if self.ready:
                break
            self._ask("TR")
            time.sleep(0.02)  # until it stands
            self._counts()
        self._ask(f"A{counts}R")

    def _halt(self):
        self._ask("TR")

    def arrived(self):
        # a tolerance in light would be tiny near zero: 0.2 degrees are less than 0.7 % of the light everywhere
        return self.off() <= 0.2

    def off(self):
        return abs(self._counts() - self.target) / abs(float(self.d["counts_per_deg"]))

    def close(self):
        try:
            super().close()
        finally:
            if self.port is not None:
                self.port.close()
                self.port = None
