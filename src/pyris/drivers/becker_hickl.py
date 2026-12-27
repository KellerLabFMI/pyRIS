"""Photon timing boards of Becker & Hickl over the maker's library SPCM-DLL (spcm64.dll): SPC-150 and its later kinds, SPC-140, SPC-160, SPC-180N.

The library and its driver for Windows come with the board and are installed with the maker's setup; they are not part of pyRIS.

What is different from the units of PicoQuant:
- Such a board has one input. Several detectors share it over a router (the number of the detector is in each record), or each has a board of its own.
- It measures from the photon to the next laser pulse, so that a late photon has a small number. Turned around here.
- Its clock can count the laser pulses (macro_time_clk 1). It is used in this way: a photon belongs to a laser pulse, see records.py.
So its records have the same content as T3 records of PicoQuant, and are written as such: one format of files, which many programs read. Nothing is lost: 12 bits of
time go into 15, and the number of the laser pulse stays what it was.

Written from the maker's manual of the library (2023), from the declarations in pybhspc (MIT licence) and the format of the records in phconvert's documentation.
Tested against a stand-in for the library. NOT TRIED WITH A REAL BOARD. CHECK there: the rate of the laser that is shown (also with a divider), the lifetime of a dye
that is known, that the decay rises on the left, and that the image fits on that of the digitizer.
"""

from __future__ import annotations

import ctypes
import os
import tempfile
import threading
import time
from ctypes import byref, c_char, c_float, c_short, c_uint32, create_string_buffer
from pathlib import Path

import numpy as np

from ..engine.twophoton.flim.device import LifetimeUnit
from ..engine.twophoton.flim.records import WRAP, encode

KINDS = {140: "SPC-140", 150: "SPC-150", 151: "SPC-150N", 152: "SPC-150NX", 153: "SPC-150NXX", 160: "SPC-160", 161: "SPC-160X", 162: "SPC-160PCIE",
         180: "SPC-180N", 181: "SPC-180NX", 182: "SPC-180NXX"}  # all with the same records and the same settings
MOST = 32  # boards that the library looks for
CFD_LOW, CFD_ZERO, SYNC_ZERO, SYNC_DIV, SYNC_LEVEL, TAC_RANGE, TAC_GAIN, TAC_OFFSET, TAC_LOW, TAC_HIGH, ADC_BITS = 0, 2, 4, 5, 7, 8, 9, 10, 11, 12, 13
COLLECT_S, STOP_ON_TIME, STOP_ON_OVERFLOW, DEAD_TIME_COMP, ROUTING, MODE, SCAN_POLARITY, PIXEL_CLOCK, TRIGGER, MACRO_CLOCK = 15, 18, 19, 23, 25, 27, 32, 36, 38, 41
FIFO_32M = 5  # photons and markers, 32 bits each
RATES_NOT_READY = -30
FULL = 0x400
MACRO, STEPS = 1 << 12, 1 << 12  # of the clock and of the time in one record
INVALID, TURNED, GAP, MARK = 1 << 31, 1 << 30, 1 << 29, 1 << 28


class _Rates(ctypes.Structure):
    _fields_ = [(k, c_float) for k in ("sync", "cfd", "tac", "adc")]


class _Eeprom(ctypes.Structure):
    _fields_ = [("kind", c_char * 16), ("serial", c_char * 16), ("rest", c_char * 480)]  # longer than the library writes


class Spcm:
    """The library, once in a process: opening it opens all boards. Shared by the boards of a setup."""
    names = ("spcm64.dll",)
    folders = (r"C:\Program Files (x86)\BH\SPCM\DLL", r"C:\Program Files\BH\SPCM\DLL")
    shared: "Spcm | None" = None
    lock = threading.Lock()

    def __init__(self, dll):
        self.dll, self.held, self.serials = dll, set(), {}

    @classmethod
    def open(cls, entered: str) -> "Spcm":
        with cls.lock:
            if cls.shared is None:
                new = cls(cls.load(entered))
                new._start()
                cls.shared = new
            return cls.shared

    @classmethod
    def load(cls, entered: str):
        if os.name != "nt":
            raise RuntimeError("the boards of Becker & Hickl only work on Windows")
        name = cls.names[0]
        where = [os.path.join(entered, name) if os.path.isdir(entered) else entered] if entered else [*(os.path.join(f, name) for f in cls.folders), name]
        problem = ""
        for path in where:
            try:
                return ctypes.CDLL(path)
            except OSError as error:
                problem = str(error)
        raise RuntimeError(f"the library {name} cannot be loaded ({problem}). Install the software of Becker & Hickl (SPCM), or enter where the library is (lifetime.library)")

    def raw(self, name: str, *args) -> int:
        f = getattr(self.dll, f"SPC_{name}")
        f.restype = c_short
        return f(*(c_short(a) if isinstance(a, int) else a for a in args))

    def call(self, name: str, *args) -> int:
        """RuntimeError with the maker's words."""
        code = self.raw(name, *args)
        if code < 0:
            raise RuntimeError(f"{name}: {self.words(code)}")
        return code

    def words(self, code: int) -> str:
        text = create_string_buffer(256)
        self.raw("get_error_string", code, text, 256)
        return text.value.decode("latin-1").strip() or f"error {code}"

    def _start(self) -> None:
        """All boards with the maker's own settings, before those of pyRIS are written into the one that is used."""
        with tempfile.TemporaryDirectory() as folder:
            ini = Path(folder) / "spcm.ini"
            ini.write_text(";      SPCM DLL initialisation file for SPC modules\n[spc_base]\nsimulation = 0\npci_bus_no = -1\npci_card_no = -1\n[spc_module]\n", encoding="ascii")
            code = self.raw("init", str(ini).encode("mbcs" if os.name == "nt" else "utf-8"))
        for k in range(MOST):
            if self.raw("get_init_status", k) == 0:
                about = _Eeprom()
                self.serials[k] = about.serial.decode("latin-1").strip() if self.raw("get_eeprom_data", k, byref(about)) == 0 else ""
        if not self.serials:
            words = self.words(code) if code < 0 else "is it built in, and not in use by another program?"
            self.raw("close")
            raise RuntimeError(f"no board of Becker & Hickl found: {words}")

    def give_back(self, number: int) -> None:
        with self.lock:
            self.held.discard(number)
            if not self.held and type(self).shared is self:
                type(self).shared = None
                self.raw("close")


class SpcReader:
    """The records of the board -> T3 records. One for each measurement."""

    def __init__(self):
        self.base = self.last = 0

    def feed(self, r: np.ndarray) -> np.ndarray:
        mark = (r & MARK) != 0
        if (r & GAP).any():
            raise RuntimeError("photons were lost: the memory of the board is full, because this computer was too slow or there is too much light")
        turned, bad = (r & TURNED) != 0, (r & INVALID) != 0
        many = bad & turned & ~mark  # only turns of the clock, and how many
        turns = np.where(many, r & (MARK - 1), turned).astype(np.int64)
        pulse = self.base + MACRO * np.cumsum(turns) + (r & (MACRO - 1))
        if len(r):
            self.base += MACRO * int(turns.sum())
        use = mark | ~bad
        r, mark, pulse = r[use], mark[use], pulse[use]
        if not len(r):
            return np.empty(0, np.uint32)
        pulse = np.maximum(np.maximum.accumulate(pulse), self.last)  # a marker can come out behind a photon that is a little younger
        out = encode(pulse - self.last // WRAP * WRAP, np.where(mark, 0, STEPS - 1 - (r >> 16 & STEPS - 1)), r >> 12 & 15, mark)
        self.last = int(pulse[-1])
        return out


class SpcBoard(LifetimeUnit):
    COVERED = 0.9  # of the time that the board can measure: its ends are not even
    BUFFER = 1 << 20  # records that one call reads at most
    kinds: tuple = ()  # that this driver takes
    board = number = None
    measures = False
    inputs = 16  # numbers of a router

    def open(self):
        self.check()
        used = [n for n in self.used if n is not None]
        if max(used) >= self.inputs:
            raise RuntimeError(f"lifetime.inputs: a router has the numbers 1 to {self.inputs}. Without one, the only input is 1")
        missing = [k for k in ("sync_level_mv", "input_level_mv") if self.d[k] in (None, "")]
        if missing:
            raise RuntimeError(f"not entered in the rig file: {', '.join(f'lifetime.{k}' for k in missing)}")
        sync, light, zero = (float(self.d[k]) for k in ("sync_level_mv", "input_level_mv", "zero_cross_mv"))
        if not -500 <= sync <= -20 or not -500 <= light <= 0:
            raise RuntimeError("these boards take only negative pulses: lifetime.sync_level_mv has to be -500 to -20 mV, lifetime.input_level_mv -500 to 0 mV")
        if abs(zero) > 96:
            raise RuntimeError("lifetime.zero_cross_mv has to be -96 to 96 mV")
        self.divider = int(self.d["sync_divider"]) or 1
        if self.divider not in (1, 2, 4):
            raise RuntimeError("lifetime.sync_divider has to be 1, 2 or 4 (0: 1)")
        board = Spcm.open(str(self.d["library"] or ""))
        try:
            self._find(board)
            self._settings(sync, light, zero)
        except Exception:
            if self.number is None and not board.held:
                board.give_back(-1)
            raise
        self.reader, self._rates, self._opened = SpcReader(), None, time.monotonic()
        self.buffer = np.empty(2 * self.BUFFER, np.uint16)
        self.label = f"{self.model} ({self.serial}), {self.resolution_ps:.1f} ps"

    def _find(self, board) -> None:
        wanted = str(self.d["serial"] or "")
        mine = [k for k, s in board.serials.items() if k not in board.held and (not wanted or s.lstrip("0") == wanted.lstrip("0"))]
        if not mine:
            raise RuntimeError(f"no board with the serial number {wanted} found, only {', '.join(s or '?' for s in board.serials.values())}")
        if len(mine) > 1:
            raise RuntimeError(f"{len(mine)} boards found ({', '.join(board.serials[k] for k in mine)}): enter the serial number of one (lifetime.serial)")
        kind = board.raw("test_id", mine[0])
        if kind not in self.kinds:
            raise RuntimeError(f"it is a {KINDS.get(kind, f'board of another kind ({kind})')}, not one of {', '.join(KINDS[k] for k in self.kinds)}")
        self.board, self.number, self.model, self.serial = board, mine[0], KINDS[kind], board.serials[mine[0]]
        board.held.add(self.number)

    def _set(self, what: int, value: float) -> None:
        self.board.call("set_parameter", self.number, what, c_float(value))

    def _get(self, what: int) -> float:
        value = c_float()
        self.board.call("get_parameter", self.number, what, byref(value))
        return value.value

    def _settings(self, sync, light, zero) -> None:
        span = 1000 / float(self.d["laser_mhz"]) * self.divider / self.COVERED  # ns
        wide = max(50.0, span)
        gain = min(15, int(wide // span))
        line, frame = int(self.d["line_marker"]), int(self.d["frame_marker"])
        wanted = self.markers
        edges = sum(1 << 12 + n - 1 for n in wanted) if self.d["marker_edge"] == "rising" else 0
        for what, value in ((MODE, FIFO_32M), (MACRO_CLOCK, 1), (ADC_BITS, 12), (CFD_LOW, light), (CFD_ZERO, zero), (SYNC_LEVEL, sync), (SYNC_ZERO, zero),
                            (SYNC_DIV, self.divider), (TAC_RANGE, wide), (TAC_GAIN, gain), (TAC_OFFSET, 4), (TAC_LOW, 2), (TAC_HIGH, 98),
                            (COLLECT_S, 100000), (STOP_ON_TIME, 0), (STOP_ON_OVERFLOW, 0), (DEAD_TIME_COMP, 0), (TRIGGER, 0), (SCAN_POLARITY, 0),
                            (PIXEL_CLOCK, int(1 in wanted)), (ROUTING, sum(1 << 8 + n - 1 for n in wanted) | edges)):
            self._set(what, value)
        if round(self._get(MODE)) != FIFO_32M or round(self._get(MACRO_CLOCK)) != 1:
            raise RuntimeError(f"the {self.model} did not take the mode for photons with markers, or the clock from the laser. Its firmware may be too old")
        covers = self._get(TAC_RANGE) / self._get(TAC_GAIN)  # the board rounds them
        self.resolution_ps = covers * 1000 / STEPS
        if covers * 0.95 < span * self.COVERED:
            raise RuntimeError(f"the board measures only {covers:.3g} ns after a photon, but the timed laser pulses come every {span * self.COVERED:.3g} ns")

    # ------------------------------------------------------------------ measuring
    def rates(self):
        end = time.monotonic() + (3.0 if self._rates is None else 0.0)  # the first ones take a second
        while True:
            found = _Rates()
            code = self.board.raw("read_rates", self.number, byref(found))
            if code == 0:
                self._rates = found
            elif code != RATES_NOT_READY:
                raise RuntimeError(f"read_rates: {self.board.words(code)}")
            if self._rates is not None or time.monotonic() > end:
                break
            time.sleep(0.05)
        if self._rates is None:
            raise RuntimeError("the board gives no rates")
        sync, laser = float(self._rates.sync), float(self.d["laser_mhz"]) * 1e6
        if self.divider > 1 and abs(sync * self.divider / laser - 1) < 0.05:  # counted behind the divider
            sync *= self.divider
        return {"sync": sync, "inputs": [round(self._rates.cfd)]}

    def warnings(self):
        state = c_short()
        self.board.call("get_sync_state", self.number, byref(state))
        return "" if state.value == 1 else "it sees no laser pulses" if state.value == 0 else "the pulses of the laser are too strong for its sync input"

    def start(self, plan):
        self.stop()
        self.trouble, self.reader = {}, SpcReader()
        self.board.call("start_measurement", self.number)
        self.measures = True

    def read(self):
        n = c_uint32(len(self.buffer))
        self.board.call("read_fifo", self.number, byref(n), self.buffer.ctypes.data_as(ctypes.POINTER(ctypes.c_uint16)))
        state = c_short()
        self.board.call("test_state", self.number, byref(state))
        if state.value & FULL:
            raise RuntimeError("photons were lost: the memory of the board is full, because this computer was too slow or there is too much light")
        return self.reader.feed(self.buffer[:n.value // 2 * 2].view(np.uint32).copy())

    def stop(self):
        if self.measures:
            self.measures = False
            self.board.call("stop_measurement", self.number)

    def close(self):
        try:
            self.stop()  # also after a start that was only half done
            super().close()
        finally:
            board, number, self.board, self.number = self.board, self.number, None, None
            if board is not None:
                board.give_back(number)
