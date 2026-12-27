"""Half-wave plate in a motorised rotation mount of Thorlabs in front of a polariser: K10CR1, or PRM1-Z8 at a KDC101 or TDC001.

Light = sin(2 (angle - zero))^2, so 45 degrees of the plate go from the least to the most light. Commands: Thorlabs' "APT Communications Protocol", as
pylablib (Thorlabs/kinesis.py) sends them: a message of 6 bytes, or 6 bytes and data, lowest byte first. The motor must appear as a COM port: Windows'
Device Manager, the USB device, "Load VCP". 115200 baud. Kinesis must be closed.

Counts per degree: 409600 / 3 for the K10CR1, 1919.6418578623391 for the PRM1-Z8 (Thorlabs' table, as in pylablib). A KDC101 can run other things than
a rotation mount, and a stage that is sent to its zero can hit something. So it has to say itself that a PRM1-Z8 is at it, or somebody has entered the counts per
degree of the mount.

The motor does not know its angle after its power was off. It then finds its zero when pyRIS connects, which takes up to a minute, and on the way the plate
can let all the light through. So pyRIS closes the shutter of the laser first, as with the Elliptec. One that still knows its zero is left where it is.

Not yet run with a real one. CHECK there: the angle with the least light, and how long it takes to its zero.
"""

import struct
import time

from ...engine.device import Wire
from ...engine.twophoton.devices import Power
from ..needs import SHUTTER

HOST, UNIT, DATA = 0x01, 0x50, 0x80
WHO, SILENT, HOME, MOVE, STOP, WHERE, STATE = 0x0005, 0x0012, 0x0443, 0x0453, 0x0465, 0x0411, 0x0429
I_AM, AT, STATE_IS = 0x0006, 0x0412, 0x042A
MOVING, HOMED = 0x2F0, 1 << 10  # to either side, also by the buttons, or on the way to its zero
COUNTS = {"K10CR1": 409600 / 3, "PRM1-Z8": 1919.6418578623391}  # per degree
STAGES = {6: "PRM1-Z8"}  # what a KDC101 or TDC001 says that it runs


class Kinesis(Power):
    driver, title = "kinesis", "Half-wave plate in a Thorlabs rotation mount"
    light_while_opening = True
    needs = (SHUTTER,)
    note = "The plate turns once when pyRIS connects after its power was off, to find its zero. pyRIS closes the laser's shutter before that."
    wiring = (Wire("power.com_port", "COM port of the rotation mount", "com"), Wire("power.zero_deg", "Angle with the least light (degrees)", "number"),
              Wire("power.counts_per_deg", "Counts per degree", "number", needed=False, hint="Only for a mount that is neither a K10CR1 nor a PRM1-Z8"))
    HOME_S, STOP_S = 90.0, 2.0
    port = None
    counts_per_deg = 0.0
    target = 0

    def open(self):
        import serial
        self.need(self.d, "power", "com_port", "zero_deg")
        self.port = serial.Serial(self.d["com_port"], 115200, timeout=0.5, write_timeout=1, rtscts=True)
        try:
            self._order(SILENT)  # no messages that nobody asked for
            info = self._ask(WHO, I_AM, 84)
            model = info[4:12].split(b"\0")[0].decode("ascii", errors="replace").strip()
            mount = model.split("/")[0]
            if mount in ("KDC101", "TDC001"):
                mount = STAGES.get(struct.unpack("<H", info[76:78])[0], "")
            self.counts_per_deg = float(self.d["counts_per_deg"] or COUNTS.get(mount, 0))
            if not self.counts_per_deg:
                raise RuntimeError(f"the {model} on {self.d['com_port']} does not say that it runs a rotation mount that pyRIS knows. If it does run one, enter its "
                                   "counts per degree")
            if not self._state() & HOMED:
                self._home()
        except Exception:
            self.port.close()
            self.port = None
            raise
        self.label = f"Thorlabs {model} ({self.d['com_port']})"
        self.connected = True
        self.set_percent(0.0)

    # ------------------------------------------------------------------ messages
    def _order(self, number, first=0, second=0, data=b""):
        if data:
            self.port.write(struct.pack("<HHBB", number, len(data), UNIT | DATA, HOST) + data)
        else:
            self.port.write(struct.pack("<HBBBB", number, first, second, UNIT, HOST))

    def _ask(self, number, answer, length, first=0) -> bytes:
        """What it says by itself, as that a move is over, can come in between."""
        self.port.reset_input_buffer()
        self._order(number, first)
        for _ in range(10):
            head = self.port.read(6)
            if len(head) < 6:
                break
            came, size, to, _ = struct.unpack("<HHBB", head)
            data = self.port.read(size) if to & DATA else b""
            if came == answer and len(data) >= length:
                return data
        raise RuntimeError(f"the rotation mount gave no whole answer to {number:04X}")

    def _state(self) -> int:
        return struct.unpack("<I", self._ask(STATE, STATE_IS, 6, first=1)[2:6])[0]

    def _at(self) -> int:
        return struct.unpack("<i", self._ask(WHERE, AT, 6, first=1)[2:6])[0]

    def _home(self):
        self._order(HOME, 1)
        end = time.monotonic() + self.HOME_S
        while time.monotonic() < end:
            time.sleep(0.2)
            if self._state() & (HOMED | MOVING) == HOMED:
                return
        raise RuntimeError("the rotation mount did not find its zero")

    # ------------------------------------------------------------------ light
    def _write(self, fraction):
        degrees = (float(self.d["zero_deg"]) + 45 * self.phase(fraction)) % 360
        self.target = round(degrees * self.counts_per_deg)
        if self._state() & MOVING:  # whether every motor takes a new place in the middle of a move is not in the protocol
            self._order(STOP, 1, 2)  # 2: slowing down, so that it does not lose steps
            end = time.monotonic() + self.STOP_S
            while self._state() & MOVING:
                if time.monotonic() > end:
                    raise RuntimeError("the rotation mount did not stop")
                time.sleep(0.02)
        self._order(MOVE, data=struct.pack("<Hi", 1, self.target))

    def arrived(self):
        if self._state() & MOVING:
            return False
        # a tolerance in light would be tiny near zero: 0.2 degrees are less than 0.7 % of the light everywhere
        return abs(self._at() - self.target) <= 0.2 * self.counts_per_deg

    def close(self):
        try:
            super().close()
        finally:
            if self.port is not None:
                self.port.close()
                self.port = None
