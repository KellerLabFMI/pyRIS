"""Sutter MPC-200, the controller of MP-285, MP-225 and MP-845 stages and manipulators and of Sutter's microscope MOM (with the box ROE-200).

Commands: Sutter's manual of the MPC-325 (revision 3.21), compared with ACQ4 (acq4/drivers/SutterMPC200), which runs this controller. 128000 baud, no line
ends: C asks for the drive and X, Y, Z (4 bytes each, lowest first), M and three positions moves all of them, the byte 3 stops. Microsteps per µm: 16 for
MP-285, MP-225, MP-265, 3DMS and MOM, 21.333 for MP-845, MP-865 and MPC-x8, 12.8 for MT-800.

A move is answered when it is over. Until then the controller takes no command but Stop, so there is no position to be read: position() then gives the
last known one, and the true one as soon as the answer has come. If it does not come in time, the stage is stopped and left to
the box. A move of less than 16 microsteps (1 µm) is ignored and never answered (found by the
authors of ACQ4), so it is refused here.

One controller has up to four drives, and a move goes to the one that is selected at the box. pyRIS keeps to the drive that is selected when it connects and
refuses to move if another one is selected later: that could be a pipette.

The zero is the upper end of the travel, found by the controller itself when it is calibrated (manual of the MPC-385), so there is no new one by hand. In
its Diagonal mode the display counts from the present place; whether C does so too is not known. pyRIS would take that for a movement and stop.

Not yet run with a real one. CHECK there with small moves, first of all the direction of z.
"""

import struct
import time

from ...engine.follows import COUNTED
from ..serial_stage import SerialStage, wiring

STOP = b"\x03"
SMALLEST = 16  # microsteps
HIGHEST = 1066667  # 50 mm, the longest axis that Sutter lists. Positions below zero must never be sent
PAUSE_S = 0.002  # between two commands (manual)
SLOWEST_UM_S, SPARE_S = 1000, 3.0  # for the end of a move to be told: rather too long, ACQ4 counts with 4650 µm/s


class Mpc200(SerialStage):
    driver, title = "mpc200", "Sutter MPC-200"
    position_is = COUNTED
    ZERO_BY_HAND = False
    wiring = wiring("16 for MP-285, MP-225 and MOM, 21.3333 for MP-845 and MP-865, 12.8 for MT-800", counts_needed=True)

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.drive = None
        self._now = None  # counts of X, Y, Z
        self._moving = False
        self._heard = b""  # of the answer to a move
        self._until = 0.0  # when that has to be there

    def _hello(self):
        self._ask_position()
        self.label = f"{self.title}, drive {self.drive} ({self.d['com_port']})"

    def _write(self, data: bytes) -> None:
        time.sleep(PAUSE_S)
        self.port.reset_input_buffer()  # after an interrupted move an I can still come
        self.port.write(data)

    def _ask_position(self) -> tuple:
        self._write(b"C")
        raw = self.port.read(14)
        if len(raw) != 14 or raw[-1:] != b"\r":
            raise RuntimeError(f"the stage gave no whole answer to the question for its position: {raw!r}")
        drive, *place = struct.unpack("<B3i", raw[:-1])
        if not 1 <= drive <= 4:
            raise RuntimeError(f"the device on {self.d['com_port']} is not an MPC-200: it gave {drive} as its drive")
        if self.drive is None:
            self.drive = drive
        if drive != self.drive:
            raise RuntimeError(f"drive {drive} is selected at the box of the MPC-200, and pyRIS was connected with drive {self.drive}. Select that one again")
        return tuple(place)

    def _over(self) -> bool:
        if self._moving and self.port.in_waiting:
            self._heard += self.port.read(self.port.in_waiting)
            self._moving = b"\r" not in self._heard
        return not self._moving

    def _unread(self, a):
        return not self._over()  # it says nothing until the move has ended

    def _read_counts(self):
        if not self._over() and time.monotonic() > self._until:
            self.release("The controller did not tell the end of a move.")
            if self._moving:
                raise RuntimeError("the stage does not answer any more. If it moves, switch the controller off")
        if self._over():
            self._now = self._ask_position()
        return {a: self._now[int(self._motor(a)) - 1] for a in self.axes}

    def _counted(self, motor):
        if self._over():
            self._now = self._ask_position()
        return self._now[motor - 1]

    def _send(self, counts):
        if not self._over():
            self._stop()  # a move that is still under way takes no new place
        now = self._ask_position()
        to = list(now)  # the other axes stay where they are, or go on to where they were sent
        for motor, c in self._under_way().items():
            to[motor - 1] = c
        for a, c in counts.items():
            to[int(self._motor(a)) - 1] = round(c)
        if not all(0 <= c <= HIGHEST for c in to):
            raise ValueError(f"The MPC-200 only takes places from 0 to {HIGHEST} microsteps, this one is at {to}.")
        way = max(abs(c - n) for c, n in zip(to, now))
        if way <= 1:
            return  # it is there
        if way < SMALLEST:
            raise ValueError(f"The MPC-200 does not move by less than {SMALLEST} microsteps (1 µm), this would be {way}.")
        self._heard = b""
        self._moving = True
        self._until = time.monotonic() + SPARE_S + way / min(abs(self._factor(a)) for a in self.axes) / SLOWEST_UM_S
        self._write(b"M" + struct.pack("<3i", *to))

    def _stop(self):
        if self.port is None or self._over():
            return  # nothing that was ordered here is under way
        self.port.write(STOP)
        end = time.monotonic() + 1.0
        while b"\r" not in self._heard:
            self._heard += self.port.read(1)
            if time.monotonic() > end:
                raise RuntimeError("the stage did not confirm Stop. If it moves, switch the controller off")
        self._moving = False
        time.sleep(0.05)  # the answer to Stop and that to the end of the move can both come
        self.port.reset_input_buffer()
