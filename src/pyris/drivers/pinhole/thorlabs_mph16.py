"""Thorlabs MPH16, the wheel with 16 round pinholes, over the library of its maker (ThorPinholeStepper.dll), which comes with the program for the wheel.

The numbers of the parameters stand in the file MPH16_SDK.h that comes with it: they are read from there and not written down here. Both files, and
ThorPinholeStepperSettings.xml with the place of each pinhole, are looked for in one folder. The order of the calls is that of the MATLAB wrapper by Andriy
Chmyrov (github.com/andriychmyrov/mph16), whose code is not used here.

Not yet run with a wheel. CHECK there: that the library loads in 64 bit, and that position 0 is the first pinhole of the list of sizes.
"""

import ctypes
import os
import re
import time
from ctypes import byref, c_double, c_long
from pathlib import Path

from ...engine.confocal.pinhole import SIZES, Pinhole
from ...engine.device import Wire
from ...engine.follows import UNKNOWN

NEEDED = ("PARAM_PINHOLE_POS", "PARAM_PINHOLE_POS_CURRENT", "PARAM_PINHOLE_ALIGNMENT_MODE", "STATUS_BUSY")


def read_numbers(text: str) -> dict:
    """name -> number, from #define lines and from enums of a C header."""
    text = re.sub(r"/\*.*?\*/|//[^\n]*", "", text, flags=re.S)
    out = {name: int(value, 0) for name, value in re.findall(r"#\s*define\s+(\w+)\s+\(?\s*(0[xX][0-9a-fA-F]+|\d+)", text)}
    for body in re.findall(r"\benum\b[^{};]*\{(.*?)\}", text, re.S):
        at = 0
        for entry in filter(None, (e.strip() for e in body.split(","))):
            name, _, value = (p.strip() for p in entry.partition("="))
            if value:
                if value not in out and not re.fullmatch(r"0[xX][0-9a-fA-F]+|\d+", value):
                    break  # an expression: what follows is not known either
                at = out[value] if value in out else int(value, 0)
            out[name] = at
            at += 1
    return out


class ThorlabsMph16(Pinhole):
    driver, title = "thorlabs_mph16", "Thorlabs MPH16 pinhole wheel"
    position_is = UNKNOWN
    wiring = (Wire("pinhole.library_folder", "Folder with ThorPinholeStepper.dll, MPH16_SDK.h and the settings file of the wheel", "file"), *SIZES)
    LIBRARY, HEADER, SETTINGS = "ThorPinholeStepper.dll", "MPH16_SDK.h", "ThorPinholeStepperSettings.xml"
    MOVE_S = 30.0
    dll = None

    def open(self):
        self.need(self.d, "pinhole", "library_folder", "sizes_um")
        folder = Path(self.d["library_folder"])
        for name in (self.LIBRARY, self.HEADER, self.SETTINGS):
            if not (folder / name).is_file():
                raise RuntimeError(f"{name} is not in {folder}: it comes with the Thorlabs program for the wheel")
        self.numbers = read_numbers((folder / self.HEADER).read_text(encoding="utf-8", errors="replace"))
        if missing := [n for n in NEEDED if n not in self.numbers]:
            raise RuntimeError(f"{self.HEADER} does not say the number of {', '.join(missing)}")
        before = os.getcwd()
        os.chdir(folder)  # the library reads its settings file from the working folder
        try:
            self.dll = self._load(folder / self.LIBRARY)
            found = c_long(0)
            self._call("FindDevices", byref(found))
            if found.value < 1:
                raise RuntimeError("no MPH16 found. Check its cable, and that the Thorlabs program is closed")
            self._call("SelectDevice", c_long(0))
        finally:
            os.chdir(before)
        self.connected = True
        self._set("PARAM_PINHOLE_ALIGNMENT_MODE", 0)
        self.label = "Thorlabs MPH16"

    @staticmethod
    def _load(file):
        return ctypes.CDLL(str(file))

    def _call(self, name, *args):
        if not getattr(self.dll, name)(*args):
            raise RuntimeError(f"the pinhole wheel reports an error after {name}")

    def _set(self, name, value):
        self._call("SetParam", c_long(self.numbers[name]), c_double(value))

    def _choose(self, k):
        self._call("PreflightPosition")
        self._set("PARAM_PINHOLE_POS", k)
        self._call("SetupPosition")
        self._call("StartPosition")
        status, end = c_long(self.numbers["STATUS_BUSY"]), time.monotonic() + self.MOVE_S
        while status.value == self.numbers["STATUS_BUSY"]:
            if time.monotonic() > end:
                raise RuntimeError("the pinhole wheel did not arrive")
            time.sleep(0.05)
            self._call("StatusPosition", byref(status))
        self._call("PostflightPosition")

    def position(self):
        at = c_double(-1)
        self._call("GetParam", c_long(self.numbers["PARAM_PINHOLE_POS_CURRENT"]), byref(at))
        return round(at.value)

    def close(self):
        try:
            if self.connected:
                self._call("TeardownDevice")
        finally:
            super().close()
