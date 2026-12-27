"""Photon timing units of PicoQuant over the maker's library: TimeHarp 260 (TH260Lib), MultiHarp 150 (MHLib) and PicoHarp 330 (PH330Lib).

The three libraries have nearly the same functions, each with its own prefix. The library and its driver for Windows come with the unit and are installed with
the maker's setup; they are not part of pyRIS and may not be. A library works only with its own kind of unit.

Written from the maker's published demo programs (TH260Lib 3.2, MHLib 3.1) and the manual of PH330Lib, and tested against a stand-in for the library. NOT TRIED
WITH A REAL UNIT. CHECK there: the rates that are shown against those of the maker's program, the trigger levels, and the lifetime of a dye that is known.
"""

from __future__ import annotations

import ctypes
import os
import time
from ctypes import byref, c_double, c_int, c_uint32, create_string_buffer

import numpy as np

from ..engine.twophoton.flim.device import LifetimeUnit
from ..engine.twophoton.flim.records import CHANNELS

T3 = 3
NOBODY = -1  # error of OpenDevice: no unit with this number
LONGEST_MS = 360_000_000  # 100 hours
FIFO_FULL = 0x0002
SYNC_LOST = 0x0004
HARDWARE_ERROR = 0x0010
NO_COUNTS = 0x0010  # warning: no photons. Before a scan there is no light yet
RATES_AFTER_S = 0.2  # the unit needs 150 ms for its first rates


class PicoQuantUnit(LifetimeUnit):
    prefix = ""
    names = ("", "")  # of the library: Windows, Linux
    most_units = 8
    block = 1 << 20  # records that one call reads at most
    asks_size = False  # ReadFiFo wants to be told how many there is room for
    clock_source = True  # Initialize has an argument for it
    dropped = 0x0040  # flag: photons were left out because there were too many
    most_sync_mhz = 78.0  # it can time fewer pulses than this without a divider, the maker's manual says; above it loses some
    text = 24  # characters of the model
    dll, number, measures = None, None, False
    held: set = set()  # (prefix, number) of the units that this process has open: another one of the same kind leaves them alone

    # ------------------------------------------------------------------ the library
    def _load(self):
        name = self.names[0 if os.name == "nt" else 1]
        entered = str(self.d["library"] or "")
        where = [os.path.join(entered, name) if os.path.isdir(entered) else entered] if entered else [name]
        problem = ""
        for path in where:
            try:
                return (ctypes.WinDLL if os.name == "nt" else ctypes.CDLL)(path)
            except OSError as error:
                problem = problem or str(error)
        raise RuntimeError(f"the library {name} cannot be loaded ({problem}). Install the software of PicoQuant for this unit, or enter where the library is (lifetime.library)")

    def _raw(self, name: str, *args) -> int:
        f = getattr(self.dll, f"{self.prefix}_{name}")
        f.restype = c_int
        return f(*(c_int(a) if isinstance(a, int) else a for a in args))

    def _call(self, name: str, *args) -> int:
        """A function for this unit. RuntimeError with the maker's words."""
        code = self._raw(name, self.number, *args)
        if code < 0:
            raise RuntimeError(f"{name}: {self._words(code)}")
        return code

    def _words(self, code: int) -> str:
        words = create_string_buffer(64)
        self._raw("GetErrorString", words, code)
        return words.value.decode("latin-1") or f"error {code}"

    def _get(self, name: str, *args, kind=c_int):
        value = kind()
        self._call(name, *args, byref(value))
        return value.value

    # ------------------------------------------------------------------ opening
    def open(self):
        self.check()
        self.need(self.d, "lifetime", "sync_level_mv", "input_level_mv")
        self.dll = self._load()
        self._find()
        self.connected = True  # from here on close() has something to do
        self._call("Initialize", T3, *([0] if self.clock_source else []))  # 0: its own clock
        model, part, version = (create_string_buffer(64) for _ in range(3))
        self._call("GetHardwareInfo", model, part, version)
        self.model = model.value.decode("latin-1").strip()
        self.check_identity(self.model)
        inputs = self._get("GetNumOfInputChannels")
        used = [n for n in self.used if n is not None]
        if max(used) >= inputs:
            raise RuntimeError(f"{self.model} has {inputs} input{'s' if inputs > 1 else ''}, but lifetime.inputs names number {max(used) + 1}")
        self.divider = self._divider()
        self._call("SetSyncDiv", self.divider)
        self._levels(used)
        self._call("SetSyncChannelOffset", int(self.d["sync_offset_ps"]))
        for n in range(inputs):
            self._call("SetInputChannelOffset", n, int(self.d["input_offset_ps"]))
            if inputs > 1:
                self._call("SetInputChannelEnable", n, int(n in used))
        self._call("SetOffset", 0)
        self._resolution()
        rising, wanted = int(self.d["marker_edge"] == "rising"), self.markers
        self._call("SetMarkerEdges", *([rising] * 4))
        self._call("SetMarkerEnable", *(int(k in wanted) for k in range(1, 5)))
        self._call("SetMarkerHoldoffTime", int(self._holdoff()))
        self.inputs, self._opened = inputs, time.monotonic()
        self.held.add((self.prefix, self.number))
        self.label = f"{self.model} ({self.serial}), {inputs} input{'s' if inputs > 1 else ''}, {self.resolution_ps:g} ps"

    def _find(self) -> None:
        """The unit with the serial number that was entered, or the only one. Others are left alone."""
        wanted, found, reasons = str(self.d["serial"] or ""), {}, []
        for i in (i for i in range(self.most_units) if (self.prefix, i) not in self.held):
            serial = create_string_buffer(64)
            code = self._raw("OpenDevice", i, serial)
            if code == 0:
                found[i] = serial.value.decode("latin-1").strip()
            elif code != NOBODY:
                reasons.append(self._words(code))
        mine = [i for i, s in found.items() if not wanted or s.lstrip("0") == wanted.lstrip("0")]
        for i in found:
            if len(mine) != 1 or i != mine[0]:
                self._raw("CloseDevice", i)
        if not mine:
            raise RuntimeError(f"no {self.title} found" + (f" with the serial number {wanted}, only {', '.join(found.values())}" if found else
                               f": {'; '.join(dict.fromkeys(reasons))}" if reasons else ". Is it switched on, and not in use by another program?"))
        if len(mine) > 1:
            raise RuntimeError(f"{len(mine)} units found ({', '.join(found.values())}): enter the serial number of one (lifetime.serial)")
        self.number, self.serial = mine[0], found[mine[0]]

    def _divider(self) -> int:
        n = self.d["sync_divider"]
        if n:
            return int(n)
        divider = 1
        while float(self.d["laser_mhz"]) / divider >= self.most_sync_mhz:
            divider *= 2
        return divider

    def _levels(self, used) -> None:
        sync, light = int(self.d["sync_level_mv"]), int(self.d["input_level_mv"])
        self._call("SetSyncEdgeTrg", sync, int(self.d["sync_edge"] == "rising"))
        for n in used:
            self._call("SetInputEdgeTrg", n, light, int(self.d["input_edge"] == "rising"))

    def _resolution(self) -> None:
        """The finest one with which all the time from one timed pulse to the next fits into a record."""
        span = 1e6 / float(self.d["laser_mhz"]) * self.divider
        for binning in range(12):
            self._call("SetBinning", binning)
            self.resolution_ps = float(self._get("GetResolution", kind=c_double))
            if self.resolution_ps * CHANNELS >= 1.05 * span:
                return
        raise RuntimeError(f"no resolution covers {span / 1000:g} ns from one laser pulse to the next")

    def _holdoff(self) -> float:
        """ns in which a marker is not seen a second time: a fifth of a line, against ringing. The time is the same for all markers, and a TAG lens gives a pulse
        every 2 to 14 µs."""
        if int(self.d["lens_marker"]):
            return 400
        return min(25_000, 0.2 * 1e9 / (2 * float(self.cfg["scan"]["resonance_hz"])))

    # ------------------------------------------------------------------ measuring
    def rates(self):
        wait = self._opened + RATES_AFTER_S - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        return {"sync": self._get("GetSyncRate"), "inputs": [self._get("GetCountRate", n) for n in range(self.inputs)]}

    def warnings(self):
        """Only valid after the rates were read."""
        found = self._get("GetWarnings") & ~NO_COUNTS
        if not found:
            return ""
        words = create_string_buffer(16384)
        self._call("GetWarningsText", words, found)
        return " ".join(words.value.decode("latin-1").split())

    def start(self, plan):
        self.stop()
        self.trouble = {}
        self.buffer = np.empty(self.block, np.uint32)
        self._call("StartMeas", LONGEST_MS)
        self.measures = True

    def read(self):
        flags = self._get("GetFlags")
        if flags & FIFO_FULL:
            raise RuntimeError("photons were lost: the memory of the unit is full, because this computer was too slow or there is too much light")
        if flags & self.dropped:
            self.trouble["dropped"] = "the unit left out photons because too many came at once: bright places are too dark. Use less laser power"
        if flags & SYNC_LOST:
            self.trouble["sync_lost"] = "the unit lost the pulses of the laser for a time. Lifetimes from then on can be wrong: check the laser and its cable"
        if flags & HARDWARE_ERROR:
            raise RuntimeError("the unit reports an error of its hardware")
        n = c_int()
        room = [len(self.buffer)] if self.asks_size else []
        self._call("ReadFiFo", self.buffer.ctypes.data_as(ctypes.POINTER(c_uint32)), *room, byref(n))
        if not n.value and self._get("CTCStatus"):
            raise RuntimeError("the unit has ended its measurement by itself")
        return self.buffer[:n.value].copy()

    def stop(self):
        if self.measures:
            self.measures = False
            self._call("StopMeas")

    def close(self):
        try:
            super().close()
        finally:
            number, self.number = self.number, None
            if number is not None:
                self.held.discard((self.prefix, number))
                self._raw("CloseDevice", number)
