"""SpikeGadgets: the Main Control Unit at its USB socket instead of its Ethernet one. The rest is in spikegadgets.py, also what to check.

The unit has a chip of FTDI in it. Its library, ftd2xx.dll, comes with the driver for the unit, which Windows Update or FTDI's page (ftdichip.com, "D2XX") installs.
The commands and packets are the same, but the packets come as one long row of bytes, so their beginnings have to be found.

Follows Trodes 2.8.5 (usbdaqThread.cpp; GPL-3.0 or later, Copyright (C) 2012 Mattias Karlsson), written new in Python. Not yet run with a real one. CHECK there:
  - an hour without lost samples with all electrodes of the headstage; the maker recommends Ethernet for many
  - the cable pulled out while listening: a message, not a program that stands still
  - Trodes open: a message
"""

from __future__ import annotations

import ctypes
import sys
import time
from ctypes import byref, c_char_p, c_ubyte, c_ulong, c_ushort, c_void_p

import numpy as np

from .spikegadgets import ANSWER_S, BIGGEST, ECU_AT, ECU_BYTES, LOOK, NO_DATA_S, SYNC, SpikeGadgets

NAMES = (b"Spikegadgets MCU A", b"Rat Backpack 2 A", b" A")  # how the unit calls itself, newest first. The last one: a chip without a name
TRANSFER = 64000  # bytes, as Trodes has it
IN_A_ROW = 3  # packets with numbers in a row: a beginning is found


class Ftdi:
    """The chip in the unit. Every call that fails is a RuntimeError."""

    def __init__(self):
        try:
            self._lib = ctypes.WinDLL("ftd2xx.dll") if sys.platform == "win32" else ctypes.CDLL("libftd2xx.so")
        except OSError:
            raise RuntimeError("The driver for the USB socket of the Main Control Unit (FTDI D2XX) is not installed on this computer.") from None
        self._handle = c_void_p()
        for name in NAMES:
            if self._lib.FT_OpenEx(c_char_p(name), c_ulong(2), byref(self._handle)) == 0:
                break
        else:
            raise RuntimeError("No Main Control Unit was found at USB. Is it on, is its USB cable in, and is Trodes closed?")
        try:
            self._call("ResetDevice")
            self._call("SetUSBParameters", c_ulong(TRANSFER), c_ulong(TRANSFER))
            self._call("SetFlowControl", c_ushort(0x100), c_ubyte(0), c_ubyte(0))
            self._call("SetChars", c_ubyte(0), c_ubyte(0), c_ubyte(0), c_ubyte(0))
            self._call("SetBitMode", c_ubyte(0xFF), c_ubyte(0x40))
            self.empty()
            self._call("SetLatencyTimer", c_ubyte(64))
            self._call("SetTimeouts", c_ulong(100), c_ulong(100))
        except RuntimeError:
            self.close()
            raise

    def _call(self, name: str, *args) -> None:
        if code := getattr(self._lib, f"FT_{name}")(self._handle, *args):
            raise RuntimeError(f"The USB connection of the Main Control Unit failed ({name}, {code}).")

    def write(self, data: bytes) -> None:
        done = c_ulong()
        self._call("Write", c_char_p(data), c_ulong(len(data)), byref(done))
        if done.value != len(data):
            raise RuntimeError("The Main Control Unit does not take commands over USB.")

    def read(self, most: int) -> bytes:
        """What is there. Nothing: b"" at once."""
        there = c_ulong()
        self._call("GetQueueStatus", byref(there))
        if not (n := min(there.value, most)):
            return b""
        data, done = ctypes.create_string_buffer(n), c_ulong()
        self._call("Read", data, c_ulong(n), byref(done))
        return data.raw[:done.value]

    def empty(self) -> None:
        self._call("Purge", c_ulong(3))

    def close(self) -> None:
        if self._handle:
            self._lib.FT_SetBitMode(self._handle, c_ubyte(0xFF), c_ubyte(0))
            self._lib.FT_Close(self._handle)
            self._handle = c_void_p()


def numbers_at(data: np.ndarray, begin: int, size: int, number: int) -> bool:
    """Do packets of this size begin here?"""
    if begin + IN_A_ROW * size > len(data):
        return False
    rows = data[begin:begin + IN_A_ROW * size].reshape(IN_A_ROW, size)
    at = rows[:, number:number + 4].copy().view("<u4")[:, 0]
    return bool((rows[:, 0] == SYNC).all() and (np.diff(at) == 1).all())


class SpikeGadgetsUsb(SpikeGadgets):
    driver, title = "spikegadgets_usb", "SpikeGadgets Main Control Unit at USB"
    note = ("Set the sampling rate of the headstage in Trodes, then close Trodes. After the first connection, the button Usual channels on the page Channels enters "
            "all electrodes of the headstage.")
    ethernet = False

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.chip: Ftdi | None = None
        self._left = bytearray()  # bytes that are here and not used yet

    def _connect(self) -> None:
        self.chip = Ftdi()

    def _warnings(self) -> list[str]:
        return ["over USB"]

    def _write(self, command: bytes) -> None:
        self.chip.write(command)

    def _go(self) -> None:
        super()._go()
        self._heard = time.monotonic()

    def _ask(self, command: int, size: int, silent: str, *more: int) -> bytes:
        until = time.monotonic() + ANSWER_S
        while time.monotonic() < until:  # the last packets from before Stop may still be on their way
            self._empty()
            time.sleep(0.02)
            if not self.chip.read(1):
                break
        return super()._ask(command, size, silent, *more)

    def _answer(self, command: int, size: int) -> bytes | None:
        got, until = b"", time.monotonic() + ANSWER_S
        while len(got) < size and time.monotonic() < until:
            if part := self.chip.read(size - len(got)):
                got += part
            else:
                time.sleep(0.005)
        return got if len(got) == size and got[0] == command else None

    def _empty(self) -> None:
        self.chip.empty()
        self._left.clear()

    def _more(self) -> bool:
        """Get what is there."""
        if part := self.chip.read(1 << 20):
            self._left += part
            self._heard = time.monotonic()
            return True
        if time.monotonic() - self._heard > NO_DATA_S:
            raise RuntimeError("No data come from the Main Control Unit over USB.")
        time.sleep(0.001)
        return False

    def _first_packets(self) -> list[bytes]:
        """The size of a packet is the one for which the packets begin alike and their numbers count up."""
        while len(self._left) < (LOOK + 2) * BIGGEST and not (len(self._left) > (IN_A_ROW + 1) * BIGGEST and self._size_of()):
            self._more()
        if not (found := self._size_of()):
            raise RuntimeError(f"The packets of the Main Control Unit are not built as expected for {self.headstage.electrodes} electrodes.")
        begin, size = found
        while len(self._left) < begin + LOOK * size:
            self._more()
        return [bytes(self._left[begin + k * size:begin + (k + 1) * size]) for k in range(LOOK)]

    def _size_of(self) -> tuple[int, int] | None:
        """(first beginning, bytes)"""
        data = np.frombuffer(bytes(self._left), np.uint8)
        electrodes = 4 + 2 * self.headstage.electrodes
        least = ECU_AT + ECU_BYTES * self.controller.ecu + electrodes
        for size in range(least, min(least + 512, BIGGEST), 2):
            for begin in np.flatnonzero(data[:size] == SYNC).tolist():
                if numbers_at(data, begin, size, size - electrodes):
                    return begin, size
        return None

    def _packets(self, n: int) -> np.ndarray:
        size, left = self._size, self._left
        while True:
            while len(left) <= n * size:
                self._more()
            raw = np.frombuffer(bytes(left[:n * size + 1]), np.uint8)
            wrong = np.flatnonzero(raw[::size] != SYNC)
            if not len(wrong):
                del left[:n * size]
                return raw[:-1].reshape(n, size)
            whole = max(0, int(wrong[0]) - 1)  # bytes are missing in the one before it
            del left[:whole * size]
            if whole:
                return raw[:whole * size].reshape(whole, size)
            del left[:1]
            self._find_begin()

    def _find_begin(self) -> None:
        """Bytes are missing: go on with the next packet that is whole. The numbers of the packets tell how many samples got lost."""
        size = self._size
        while True:
            while len(self._left) < (IN_A_ROW + 1) * size:
                self._more()
            data = np.frombuffer(bytes(self._left), np.uint8)
            last = len(data) - IN_A_ROW * size
            for begin in np.flatnonzero(data[:last] == SYNC).tolist():
                if numbers_at(data, begin, size, self._number):
                    del self._left[:begin]
                    return
            del self._left[:last]

    def close(self) -> None:
        try:
            super().close()
        finally:
            if self.chip is not None:
                self.chip.close()
            self.chip = None
