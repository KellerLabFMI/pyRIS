"""Messages of Thorlabs' motor controllers: their "APT Communications Protocol", as pylablib (Thorlabs/kinesis.py) sends it.

A message has 6 bytes, or 6 bytes and data, lowest byte first. The controller must appear as a COM port: Windows' Device Manager, the USB device,
"Load VCP". 115200 baud. Kinesis must be closed.
"""

import struct

HOST, UNIT, DATA = 0x01, 0x50, 0x80
WHO, SILENT, HOME, MOVE, STOP, WHERE, STATE, HABITS = 0x0005, 0x0012, 0x0443, 0x0453, 0x0465, 0x0411, 0x0429, 0x043B
I_AM, AT, STATE_IS, HABITS_ARE = 0x0006, 0x0412, 0x042A, 0x043C
MOVING, HOMED, ENABLED = 0x2F0, 1 << 10, 1 << 31  # MOVING: to either side, also by the buttons, or on the way to its zero
AT_ONCE, SLOWING_DOWN = 1, 2  # how to stop


class Apt:
    """For a driver with a `port`, and its first motor."""

    what = "motor"  # in its errors
    port = None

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
        raise RuntimeError(f"the {self.what} gave no whole answer to {number:04X}")

    def _who(self) -> tuple[str, int]:
        """Its model, and the number of the stage that a KDC101 or TDC001 has found at its plug."""
        info = self._ask(WHO, I_AM, 84)
        return info[4:12].split(b"\0")[0].decode("ascii", errors="replace").strip(), struct.unpack("<H", info[76:78])[0]

    def _state(self) -> int:
        return struct.unpack("<I", self._ask(STATE, STATE_IS, 6, first=1)[2:6])[0]

    def _at(self) -> int:
        return struct.unpack("<i", self._ask(WHERE, AT, 6, first=1)[2:6])[0]

    def _go(self, counts: int) -> None:
        self._order(MOVE, data=struct.pack("<Hi", 1, counts))
