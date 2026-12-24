"""Thorlabs DC22 (and DC40) LED driver over USB, with TLDC_64.dll of Thorlabs' "DC22 and DC40" software (1.2).

In TTL mode the DC22 gives the set current while its input is high (2.6 to 5 V), up to 1 kHz. The current is the one
that was set last, here or with its knob. Functions and numbers are those of TLDC.h. CHECK on the rig: not yet used
with a real DC22.
"""

from __future__ import annotations

import ctypes
import math
import os
from ctypes import byref, c_char_p, c_double, c_int16, c_int32, c_uint16, c_uint32
from pathlib import Path

from ...engine.device import Wire
from ...engine.led import LedSource

TTL = 1  # TLDC_LED_MODE_TTL
SET, TEXT = 0, 512  # TLDC_ATTR_SET_VAL; size of its texts
NOT_FOUND = -1073807343  # VI_ERROR_RSRC_NFOUND


def _library():
    folders = [Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "IVI Foundation/VISA/Win64/Bin",
               Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Thorlabs/TLDC/Drivers/Instr/bin"]
    for folder in folders:
        if (folder / "TLDC_64.dll").exists():
            return ctypes.CDLL(str(folder / "TLDC_64.dll"))
    raise RuntimeError("Thorlabs' DC22 and DC40 software is not installed on this computer (TLDC_64.dll)")


class Dc22(LedSource):
    driver, title = "dc22", "Thorlabs DC22"
    wiring = (Wire("leds.*.driver_serial", "Serial number of the LED driver", "serial", needed=False, hint="Only if there are several"),)
    label = "Thorlabs DC22"

    def __init__(self, led: dict):
        super().__init__(led)
        self.lib = None
        self.handle = c_uint32(0)

    def _call(self, name: str, *args) -> None:
        f = getattr(self.lib, "TLDC_" + name)
        f.restype = c_int32
        code = f(*args)
        if code < 0:  # above 0: a warning
            text = ctypes.create_string_buffer(TEXT)
            self.lib.TLDC_errorMessage(self.handle, c_int32(code), text)
            raise RuntimeError(f"{name}: {text.value.decode(errors='replace') or hex(code & 0xffffffff)}")

    def _find(self) -> bytes:
        """The address of the DC22 with leds: driver_serial, or of the only one."""
        count = c_uint32(0)
        self.lib.TLDC_findRsrc.restype = c_int32
        if self.lib.TLDC_findRsrc(c_uint32(0), byref(count)) == NOT_FOUND:
            count.value = 0
        wanted, found = str(self.led.get("driver_serial") or "").strip(), []
        for i in range(count.value):
            model, serial, maker, address = (ctypes.create_string_buffer(TEXT) for _ in range(4))
            free = c_uint16(0)
            self._call("getRsrcInfo", c_uint32(0), c_uint32(i), model, serial, maker, byref(free))
            self._call("getRsrcName", c_uint32(0), c_uint32(i), address)
            name, number = model.value.decode(errors="replace"), serial.value.decode(errors="replace").strip()
            if name.upper().startswith(("DC22", "DC40")) and wanted in ("", number):
                found.append((name, number, address.value, bool(free.value)))
        if not found:
            raise RuntimeError("no DC22 found on USB" + (f" with serial number {wanted}" if wanted else ""))
        if len(found) > 1:
            raise RuntimeError("more than one found: " + ", ".join(f"{n} {s}" for n, s, *_ in found)
                               + ". Enter the serial number (Settings, LEDs)")
        name, number, address, free = found[0]
        if not free:
            raise RuntimeError(f"{name} {number} is in use by another program, for example Thorlabs' own")
        self.label = f"Thorlabs {name} {number}"
        return address

    def open(self) -> None:
        self.lib = _library()
        self._call("init", c_char_p(self._find()), c_uint16(0), c_uint16(0), byref(self.handle))

    def close(self) -> None:
        if self.handle.value:
            self.lib.TLDC_close(self.handle)
            self.handle.value = 0

    def read(self) -> dict:
        mode, on, now = c_uint32(0), c_uint16(0), c_double(0)
        user, own = c_double(0), c_double(0)
        self._call("getLedMode", self.handle, byref(mode))
        self._call("getLedOutputState", self.handle, byref(on))
        self._call("getLedCurrentSetpoint", self.handle, c_int16(SET), byref(now))
        # 100 %: the limit set in the DC22, and never more than the one stored in the LED
        self._call("getLedCurrentLimitUser", self.handle, c_int16(SET), byref(user))
        self._call("getLedInfo", self.handle, None, None, byref(own), None, None)
        return {"ttl": mode.value == TTL, "on": bool(on.value), "current_a": now.value,
                "limit_a": min(user.value, own.value)}

    def output(self, on: bool) -> None:
        self._call("switchLedOutput", self.handle, c_uint16(bool(on)))

    def ttl_mode(self) -> None:
        self._call("setLedMode", self.handle, c_uint32(TTL))

    def set_current(self, amps: float) -> None:
        self._call("setLedCurrentSetpoint", self.handle, c_double(math.floor(amps * 100 + 1e-6) / 100))  # 10 mA steps
