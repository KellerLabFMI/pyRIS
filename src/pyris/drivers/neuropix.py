"""The functions of imec's library for Neuropixels probes that pyRIS needs, called with ctypes. Windows only: imec has no other version.

The library (NeuropixAPI_x64_4_1_*.dll) belongs to imec. It is not in this repository: the plugin "Neuropixels PXI" of Open Ephys, which is also the one for
the OneBox, puts it on the computer, with the libraries for the USB chip that it loads.

The names, numbers and structures here are those of its header NeuropixAPI.h 4.1.3.
"""

from __future__ import annotations

import ctypes
import os
import sys
from ctypes import byref, c_bool, c_char, c_double, c_int, c_int16, c_uint8, c_uint64
from pathlib import Path

import numpy as np

from .oni import open_ephys_folders

LIBRARY = "NeuropixAPI_x64_4_1*.dll"  # another version can have other structures
PXI, USB = 1, 2  # platforms
RECORDING = 0
EXTERNAL, TIP, GROUND, NOTHING = 0, 1, 3, 0xFF  # references
SOFTWARE, SMA = 0x01000001, 0x01000005  # inputs of the switch matrix
SMA_OUT, ACQUISITION, STATUS = 0x02000001, 0x02000002, 0x02000003  # its outputs: the socket, the start of sampling, a bit in every sample
SYNC_BIT = 6  # of the status
TOGETHER, CHANNELS = 12, 384
PATHS = "mbcs" if sys.platform == "win32" else "utf-8"  # it opens files by names in the code page of Windows
AP = 0  # source of the packets
# one packet of a probe 1.0
PACKET = np.dtype([("time", "<u4", TOGETHER), ("ap", "<i2", (TOGETHER, CHANNELS)), ("lfp", "<i2", CHANNELS), ("status", "<u2", TOGETHER)])
INFO = np.dtype([("time", "<u4"), ("status", "<u2"), ("length", "<u2")])


class _Device(ctypes.Structure):
    _fields_ = [("platform", c_int), ("id", c_int)]


class _Hardware(ctypes.Structure):
    _pack_ = 1
    _layout_ = "ms"
    _fields_ = [("serial", c_uint64), ("product", c_char * 64), ("major", c_char * 16), ("minor", c_char * 16)]


def find_library(folder: str = "") -> Path:
    """The library in this folder, or where Open Ephys has put it. RuntimeError if it is not there."""
    if sys.platform != "win32":
        raise RuntimeError("Neuropixels probes at a PXIe basestation or a OneBox need Windows: imec's library exists only for it.")
    for p in [Path(folder)] if folder else open_ephys_folders():
        if found := sorted(p.glob(LIBRARY), reverse=True):
            return found[0]
    raise RuntimeError(f"{LIBRARY} is not in {folder}." if folder else
                       f"{LIBRARY}, imec's library for Neuropixels, was not found. It comes with the plugin \"Neuropixels PXI\" of Open Ephys; its folder is "
                       "entered in electrodes.library.")


class Neuropix:
    """Every call that fails is a RuntimeError with the words of the library. where: slot, port and dock of a probe."""

    def __init__(self, library: Path):
        if hasattr(os, "add_dll_directory"):
            self._folder = os.add_dll_directory(str(library.parent))  # for the libraries that this one loads
        self._lib = ctypes.CDLL(str(library))
        self._lib.np_getErrorMessage.restype = ctypes.c_char_p
        self._lib.np_tryGetSlotID.restype = c_bool

    def call(self, name: str, *args) -> None:
        """A function that returns an error code, without the np_ of its name."""
        if code := getattr(self._lib, f"np_{name}")(*(str(a).encode(PATHS) if isinstance(a, Path) else a for a in args)):
            words = (self._lib.np_getErrorMessage(code) or b"").decode(errors="replace")
            raise RuntimeError(f"{name}: {words} ({code})")

    def version(self) -> str:
        numbers = [c_int() for _ in range(3)]
        self._lib.np_getAPIVersion(*map(byref, numbers))
        return ".".join(str(n.value) for n in numbers)

    def devices(self) -> list[tuple[int, int]]:
        """(platform, number) of all basestations and OneBoxes. That of a OneBox is its serial number."""
        self.call("scanBS")
        here = (_Device * 32)()
        n = self._lib.np_getDeviceList(here, len(here))
        return [(d.platform, d.id) for d in here[:max(0, n)]]

    def slot(self, platform: int, number: int) -> int | None:
        """The slot of a basestation in its chassis."""
        slot = c_int()
        return slot.value if self._lib.np_tryGetSlotID(byref(_Device(platform, number)), byref(slot)) else None

    def _asked(self, kind, name: str, *args):
        out = kind()
        self.call(name, *args, byref(out))
        return out.value

    def headstage(self, slot: int, port: int) -> bool:
        return self._asked(c_bool, "detectHeadStage", slot, port)

    def docks(self, slot: int, port: int) -> int:
        return self._asked(c_int, "getHSSupportedProbeCount", slot, port)

    def flex(self, *where: int) -> bool:
        return self._asked(c_bool, "detectFlex", *where)

    def probe(self, *where: int) -> tuple[str, str]:
        """(part number, serial number)"""
        h = _Hardware()
        self.call("getProbeHardwareID", *where, byref(h))
        return h.product.decode(errors="replace").strip(), str(h.serial)

    def broken(self, *where: int) -> list[int] | None:
        """The self-test of the shift registers: the shanks that do not answer, from 1. None: all is well."""
        good = c_uint8(0)
        try:
            self.call("bistSR", *where, byref(good))
        except RuntimeError:
            return [k + 1 for k in range(4) if not good.value >> k & 1]
        return None

    def attenuation(self, *where: int) -> float:
        """where: slot, port, dock, colour, site"""
        return self._asked(c_double, "getEmissionSiteAttenuation", *where)

    def packets(self, *where: int, most: int) -> np.ndarray:
        """Of a probe 1.0 or Opto, what is there, at most so many."""
        out, n = np.empty(most, PACKET), c_int()
        self.call("readElectrodeData", *where, out.ctypes.data_as(ctypes.c_void_p), byref(n), most)
        return out[:n.value]

    def samples(self, *where: int, most: int) -> tuple[np.ndarray, np.ndarray]:
        """Of a probe 2.0, what is there, at most so many: (INFO of each, [samples x channels])"""
        info, out, n = np.empty(most, INFO), np.empty((most, CHANNELS), np.int16), c_int()
        self.call("readPackets", *where, AP, info.ctypes.data_as(ctypes.c_void_p), out.ctypes.data_as(ctypes.POINTER(c_int16)), CHANNELS, most, byref(n))
        return info[:n.value], out[:n.value]
