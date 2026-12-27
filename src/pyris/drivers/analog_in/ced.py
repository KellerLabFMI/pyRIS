"""Analog inputs of a CED 1401 (Power1401 or Micro1401), sampled continuously on its own clock into a ring in its memory.

The 1401 is told with short lines of text, through the library use1401 that the software of CED installs. ADCMEM samples round a ring, one conversion at
every tick of the clock, so the inputs are read evenly one after the other. This program asks where it is and takes what is new. Lost samples end the
listening with an error, in two ways: the 1401 says that it missed some, or this program stood still for longer than the ring lasts.

Only the inputs. Pulses for valves are not offered: how the 1401 ends a pulse by itself (DIGTIM) differs between its models, and was not checked.

Written from the 1401 family programming manual, use1401.h of CED, and the working use of ADCMEM in the program WinWCP. Not tried on a 1401. CHECK there:
a known voltage (the range is set in the 1401 itself), a square wave of a known frequency for some minutes, and the highest rate with all channels.
"""

from __future__ import annotations

import ctypes
import sys
import time
from pathlib import Path

import numpy as np

from ...engine.auxrec.device import AnalogIn
from ...engine.device import Need, Wire
from ...engine.sampling import InputLimits
from ..needs import wired

# type of the 1401: name, inputs, samples a second of one input and of several together, clock H in MHz
MODELS = {2: ("Micro1401", 4, 250e3, 250e3, 4.0), 3: ("Power1401", 16, 400e3, 400e3, 10.0), 4: ("Micro1401 mk II", 4, 500e3, 500e3, 10.0),
          5: ("Power1401 mk II", 16, 1e6, 1e6, 10.0), 6: ("Micro1401-3", 4, 500e3, 500e3, 10.0), 7: ("Power1401-3", 16, 1e6, 1e6, 10.0)}
OLD = (0, 1)  # standard 1401 and 1401plus
MOST_INPUTS = 32
RING_SHARE = 0.75  # of the memory of the 1401
PIECE = 1 << 16  # bytes that are fetched at once
CHECK_S = 3.0  # after so long the clock is compared with the one of the computer
FILES = ("use1464.dll", "use1432.dll") if sys.platform == "win32" else ("libuse1401.so", "lib1401.so")


def _library(path: str):
    tried, places = [], [path] if path else [str(Path("/1401/utils") / f) for f in FILES if sys.platform == "win32"] + list(FILES)
    for place in places:
        try:
            return ctypes.CDLL(place)
        except OSError as error:
            tried.append(f"{place}: {error}")
    raise RuntimeError("the library of CED (use1401) is not installed on this computer, or not for 64 bit. Enter its path in the Settings (Other boards). " + "; ".join(tried))


def dividers(ticks: float) -> tuple[int, int]:
    """Two numbers from 2 to 65535 whose product is nearest to so many ticks of the clock."""
    if not 4 <= ticks <= 65535.0 ** 2:
        raise ValueError(f"The 1401 cannot count {ticks:g} ticks of its clock: choose another sampling rate.")
    best = None
    for pre in range(max(2, int(ticks / 65535)), 65536):
        count = min(65535, max(2, round(ticks / pre)))
        error = abs(pre * count - ticks)
        if best is None or error < best[0]:
            best = error, pre, count
        if error < 0.5 or pre > ticks / 2:
            break
    return best[1], best[2]


class CedAnalogIn(AnalogIn):
    driver, title = "ced", "CED 1401"
    wiring = (Wire("ced.input_range_v", "Range of its inputs (± V)", "number", start=True, hint="As set in the 1401 with the program Try1401: 5 or 10"),
              Wire("channels.*.input", "Input", "ai"))
    needs = (Need("Inputs that are measured against ground (RSE): a 1401 has no others.", wired("RSE"), fix=(("analog_in", "terminal"), "RSE", "Set Against ground")),)
    note = "ai0 is ADC input 0. Its inputs are measured against ground."
    _dll = _hand = None
    _runs = False

    # ------------------------------------------------------------------ the 1401
    def _ok(self, code: int, what: str) -> int:
        if code < 0:
            words = ctypes.create_string_buffer(200)
            try:
                self._dll.U14GetErrorString(ctypes.c_short(code), words, ctypes.c_ushort(200))
            except AttributeError:  # an older library
                pass
            raise RuntimeError(f"{self.label}: {what} failed: {words.value.decode('latin-1').strip() or code}")
        return code

    def _call(self, name: str, *args) -> int:
        f = getattr(self._dll, f"U14{name}")
        f.restype = ctypes.c_short
        return self._ok(f(self._hand, *args), name)

    def _say(self, words: str) -> None:
        self._call("SendString", words.encode("ascii"))

    def _ask(self, words: str, n: int = 1) -> list[int]:
        self._say(words)
        numbers = (ctypes.c_int32 * 4)()
        got = self._call("LongsFrom1401", numbers, ctypes.c_short(n))
        if got < n:
            raise RuntimeError(f"{self.label} does not answer {words}")
        return [int(v) for v in numbers[:n]]

    def open(self) -> str:
        s = self.cfg["ced"]
        if self.cfg["analog_in"]["terminal"] in ("DIFF", "NRSE"):
            raise ValueError("The inputs of a 1401 are measured against ground. Choose Against ground (RSE) (Settings, Board).")
        self._range = float(s["input_range_v"] or 0)
        if self._range not in (5.0, 10.0):
            raise ValueError("The range of the inputs of a 1401 is 5 or 10 V (ced.input_range_v), as set in it with the program Try1401.")
        self._dll = _library(str(s["library"]).strip())
        self._dll.U14Open1401.restype = ctypes.c_short
        self._hand = ctypes.c_short(self._ok(self._dll.U14Open1401(ctypes.c_short(int(s["number"]))), "opening it"))
        try:
            kind = self._call("TypeOf1401")
            if kind in OLD:
                raise RuntimeError("pyRIS needs a Power1401 or a Micro1401, not the older 1401.")
            name, inputs, one, together, clock = MODELS.get(kind, (f"1401 (type {kind})", 0, 0, 0, None))
            clock, inputs = float(s["clock_mhz"] or clock or 0), int(s["inputs"] or inputs)
            if not clock or not inputs:
                raise RuntimeError(f"pyRIS does not know this {name}: enter the frequency of its clock H and the number of its inputs (Settings, Other boards).")
            if not 1 <= inputs <= MOST_INPUTS:
                raise ValueError(f"ced.inputs has to be 1 to {MOST_INPUTS}.")
            self._clock_hz, self.label = clock * 1e6, f"CED {name}"
            self.inputs = tuple(f"ai{k}" for k in range(inputs))
            if one:
                self.limits = InputLimits(self.label, one, together)
            self._dll.U14SetTimeout.restype = None
            self._dll.U14SetTimeout(self._hand, ctypes.c_int(3000))  # ms
            self._say("CLEAR;")
            self._dll.U14Ld.restype = ctypes.c_uint32
            code = ctypes.c_int16(self._dll.U14Ld(self._hand, b"", b"ADCMEM") & 0xFFFF).value
            self._ok(code, "loading its command ADCMEM")
            memory = ctypes.c_uint32()
            self._call("GetUserMemorySize", ctypes.byref(memory))
            self._memory = memory.value
        except Exception:
            self.close()
            raise
        return self.label

    # ------------------------------------------------------------------ sampling
    def start(self) -> None:
        numbers = [int(c["input"].removeprefix("ai")) for c in self.cfg["channels"]]
        n = self._n = len(numbers)
        if self.limits and (why := self.limits.problem(n, self.rate)):
            raise ValueError(why)
        pre, count = dividers(self._clock_hz / (self.rate * n))
        self.rate = self._clock_hz / (pre * count * n)
        scan = 4 * n  # bytes of two samples of all channels: what the 1401 wants a multiple of
        size = min(int(self._memory * RING_SHARE), round(2 * n * self.rate * float(self.cfg["analog_in"]["buffer_s"])))
        self._size = max(size, 16 * self.block * n) // scan * scan
        if self._size > self._memory:
            raise ValueError(f"{self.label} has too little memory for blocks of this length (analog_in.block_ms).")
        self._at = self._waiting = self._came = 0  # bytes
        self._end = 0
        self._raw = np.empty(PIECE // 2, np.int16)
        self._say(f"ADCMEM,I,2,0,{self._size},{' '.join(str(k) for k in numbers)},0,H,{pre},{count};")
        self._runs = True  # from here on it may sample
        first, second = self._ask("ERR;", 2)
        if first or second:
            raise RuntimeError(f"{self.label} refuses to sample (error {first}, {second}).")
        self._first = self._looked = time.monotonic()
        self._checked = False

    def _look(self) -> None:
        """Asks how far it is. Raises if samples were lost."""
        state = self._ask("ADCMEM,?;")[0]
        if state < 0:
            raise RuntimeError(f"{self.label} missed samples: the rate is too high for it." if state == -1 else f"{self.label} has stopped sampling ({state}).")
        begin = time.monotonic()
        end = self._ask("ADCMEM,P;")[0]
        now, lasts = time.monotonic(), self._size / (2 * self._n * self.rate)
        came = (end - self._end) % self._size
        self._waiting += came
        self._came += came
        if now - self._looked >= 0.95 * lasts or self._waiting >= 0.95 * self._size:  # it may have gone round without being seen
            raise RuntimeError(f"Samples of {self.label} were lost: the program stood still for longer than its memory lasts (Settings, Board, Memory of the driver).")
        self._end, self._looked = end, begin
        if not self._checked and now - self._first > CHECK_S:
            self._checked = True
            found = self._came / (2 * self._n) / (now - self._first)
            if abs(found / self.rate - 1) > 0.05:
                raise RuntimeError(f"{self.label} gives {found:,.0f} samples a second instead of {self.rate:,.0f}: its clock is another one (ced.clock_mhz).")

    def _fetch(self, size: int) -> np.ndarray:
        out = []
        while size:
            piece = min(size, PIECE, self._size - self._at)
            self._call("ToHost", self._raw.ctypes.data_as(ctypes.c_char_p), ctypes.c_uint32(piece), ctypes.c_uint32(self._at), ctypes.c_short(0))
            out.append(self._raw[:piece // 2].copy())
            self._at = (self._at + piece) % self._size
            size -= piece
        return np.concatenate(out)

    def read(self) -> np.ndarray:
        wanted, last = 2 * self._n * self.block, time.monotonic() + 10 + 2 * self.block / self.rate
        while True:
            self._look()
            if self._waiting >= wanted:
                break
            if time.monotonic() > last:
                raise RuntimeError(f"{self.label} gives no samples.")
            time.sleep(min(0.005, (wanted - self._waiting) / (2 * self._n * self.rate)))
        values = self._fetch(wanted)
        self._look()  # nothing was written over while it was copied
        self._waiting -= wanted
        return values.reshape(-1, self._n) * (self._range / 32768)

    def stop(self) -> None:
        if self._runs:
            self._runs = False
            self._say("ADCMEM,K;")

    def close(self) -> None:
        if self._hand is None:
            return
        try:
            self.stop()
        finally:
            hand, self._hand = self._hand, None
            self._dll.U14Close1401(hand)
