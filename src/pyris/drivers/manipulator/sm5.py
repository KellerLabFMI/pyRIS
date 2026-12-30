"""Luigs & Neumann SM-5, the control box of the Mini 25 micromanipulators (also SM-6, SM-7, SM-8 with the same serial protocol; the SM-10: sm10.py).

After the maker's "Interface description V1.8" of 2011, and checked against the messages that the program LandNSM5 of Michael Graupner (MIT) has
exchanged with a real box. A message: 0x16, two bytes with its number, the number of data bytes, the data, two bytes of CRC (polynomial
0x1021) over the data. The box answers 0x06, two bytes, the number of data bytes, data, CRC. Numbers have their lowest byte first. 38400 baud.

The box listens to the PC only while there is a connection, which ends by itself 3 s after the last message. Nothing is set in the box that it
keeps: speeds and ramps stay as they are at the hand control, which also gives the speed within one step.

Not yet run with a real box. CHECK there, without a pipette: the numbers of the axes, the direction of each, and whether the hand control works
while there is a connection.
"""

import math
import struct
import time

from ...engine.device import Wire
from ...engine.follows import UNKNOWN
from ...engine.manipulator import NAMES, ManipulatorDevice

CONNECT, RELEASE = 0x0400, 0x0401
GO_SLOWLY, STOP = 0x0049, 0x00FF
POSITION, SECOND, STATUS, PRESENT = 0x0101, 0x0131, 0x0120, 0x011F
KEPT_S = 2.5  # the box ends the connection after 3 s without a message
CONNECTED = b"\x04\x0b\x00"  # its answer to CONNECT. Those to other messages do not say what they answer, so after silence everything begins with this one:
# otherwise a late answer would be taken for that to the next question, and be the position of another axis


def crc(data: bytes) -> bytes:
    value = 0
    for byte in data:
        value ^= byte << 8
        for _ in range(8):
            value = (value << 1 ^ 0x1021 if value & 0x8000 else value << 1) & 0xFFFF
    return value.to_bytes(2, "big")


def message(number: int, data: bytes = b"") -> bytes:
    return b"\x16" + number.to_bytes(2, "big") + bytes([len(data)]) + data + crc(data)


class Sm5(ManipulatorDevice):
    driver, title = "sm5", "Luigs & Neumann SM-5"
    position_is = UNKNOWN
    BAUD = 38400
    wiring = (Wire("manipulator.com_port", "COM port", "com"),
              *(Wire(f"manipulator.axes.{a}.unit", f"{NAMES[a]}: number of the axis in the control box", "number",
                     needed=lambda cfg, a=a: a == cfg["manipulator"]["goes_in_with"]) for a in NAMES),
              *(Wire(f"manipulator.axes.{a}.deeper", f"{NAMES[a]}: its count while the tip goes deeper", "choice",
                     needed=lambda cfg, a=a: a == cfg["manipulator"]["goes_in_with"], options=((1, "goes up"), (-1, "goes down")))
                for a in ("z", "approach")))
    port = None

    def open(self):
        import serial
        if not self.d["com_port"]:
            raise RuntimeError("its COM port is not entered (manipulator.com_port)")
        if not self.axes:
            raise RuntimeError("no axis is entered (manipulator.axes)")
        self.port = serial.Serial(self.d["com_port"], self.BAUD, timeout=0.3, write_timeout=1)
        self._last = -math.inf  # last message: no connection yet
        for a, unit in self.axes.items():
            if self._ask(PRESENT, a)[:1] != b"\x01":
                raise RuntimeError(f"the control box has no axis with the number {unit} ({NAMES[a]})")
        self.leave()
        return f"{self.title} ({self.d['com_port']})"

    # ------------------------------------------------------------------ messages
    def _exchange(self, number: int, data: bytes) -> bytes:
        self.port.reset_input_buffer()
        self.port.write(message(number, data))
        head = self.port.read(4)
        if len(head) < 4:
            raise RuntimeError("the control box did not answer")
        if head[0] != 0x06:
            raise RuntimeError(f"the control box did not accept the command {number:04x}")
        if number == CONNECT and head[1:] != CONNECTED:
            raise RuntimeError("an answer of the control box came late")
        rest = self.port.read(head[3] + 2)
        if len(rest) < head[3] + 2 or crc(rest[:-2]) != rest[-2:]:
            raise RuntimeError("an answer of the control box was garbled")
        self._last = time.monotonic()
        return rest[:-2]

    def _ask(self, number: int, axis: str = "", data: bytes = b"") -> bytes:
        """Sent up to three times. An order that arrives twice does no harm: it names a place, or stops."""
        whole = bytes([self.axes[axis]]) + data if axis else data
        for attempt in range(3):
            try:
                if number != RELEASE and time.monotonic() - self._last > KEPT_S:
                    self._exchange(CONNECT, b"")
                return self._exchange(number, whole)
            except RuntimeError as error:
                problem = error
                self._last = -math.inf  # begin with a new connection
        raise problem

    def _um(self, number, axis):
        answer = self._ask(number, axis)
        value = struct.unpack("<f", answer)[0] if len(answer) == 4 else math.nan
        if not math.isfinite(value):
            raise RuntimeError(f"the control box gave no position of {NAMES[axis]}")
        return value

    # ------------------------------------------------------------------ what it can do
    def take(self):
        self._ask(CONNECT)

    def leave(self):
        self._ask(RELEASE)
        self._last = -math.inf

    def position(self, axis):
        return self._um(POSITION, axis)

    def second(self, axis):
        return self._um(SECOND, axis)

    def go(self, axis, um):
        self._ask(GO_SLOWLY, axis, struct.pack("<f", um))

    def stop(self, axis):
        self._ask(STOP, axis)

    def hindered(self, axis):
        status = self._ask(STATUS, axis)
        if len(status) < 2:
            return ""
        if status[1] == 0:
            return "The axis has no power: switch it on at the control box."
        return {1: "It is at its limit switch in negative direction.", 2: "It is at its limit switch in positive direction."}.get(status[0], "")

    def close(self):
        if self.port is not None:
            self.port.close()
            self.port = None
