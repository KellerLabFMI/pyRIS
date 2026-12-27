"""Analog inputs of a board of Measurement Computing, such as the USB-1808X, sampled continuously on its clock into a ring in the memory of the computer.

Not yet run on a board. CHECK there: a known signal in each range, the highest rate with all channels, and how late the values come at a low rate (the board sends them in packets).
"""

from __future__ import annotations

import time

import numpy as np

from ...engine.auxrec.device import AnalogIn
from ...engine.device import Need, Wire
from ...engine.sampling import InputLimits
from .. import mcc
from ..needs import wired

RANGES = (5.0, 10.0)  # plus and minus


class MccAnalogIn(AnalogIn):
    driver, title = "mcc", "Measurement Computing board"
    wiring = (Wire("mcc.device", "Serial number of the board", "text", needed=False, hint="Empty: the only one"), Wire("channels.*.input", "Input", "ai"))
    needs = (Need("Inputs that are measured against ground (RSE) or differential: this board has no AI SENSE.", wired("RSE", "DIFF"),
                  fix=(("analog_in", "terminal"), "RSE", "Set Against ground")),)
    note = "ai0 is CH0."
    _device = None
    _runs = False

    def open(self) -> str:
        wiring = self.cfg["analog_in"]["terminal"]
        if wiring == "NRSE":
            raise ValueError("The inputs of this board cannot be wired against AI SENSE. Choose Against ground (RSE) or Differential (Settings, Board).")
        d = self._device = mcc.take(self.cfg)
        self.label = f"{d.name} ({d.serial})"
        self._differential = wiring == "DIFF"
        self.inputs = tuple(f"ai{k}" for k in range(d.inputs(self._differential)))
        if d.name in mcc.KNOWN:
            self.limits = InputLimits(self.label, *mcc.KNOWN[d.name])
        return self.label

    def start(self) -> None:
        a, numbers = self.cfg["analog_in"], [int(c["input"].removeprefix("ai")) for c in self.cfg["channels"]]
        low, high = min(numbers), max(numbers)
        self._columns, self._n = [k - low for k in numbers], high - low + 1  # it reads all inputs in between
        if self.limits and (why := self.limits.problem(self._n, self.rate)):
            raise ValueError(why)
        size = self._n * max(20 * self.block, round(self.rate * float(a["buffer_s"])))
        volts = next((r for r in RANGES if r >= float(a["range_v"])), RANGES[-1])
        self.rate = self._device.scan(low, high, self._differential, volts, size, self.rate)
        self._runs = True
        self._ring = np.ctypeslib.as_array(self._device.ring, (size,))
        self._at = self._count = self._waiting = 0  # next value to read; all values at the last look; those not read yet

    def _ready(self) -> int:
        """Values that wait. Raises if the ring went round."""
        runs, count, index = self._device.progress()
        if not runs:
            raise RuntimeError(f"{self.label} has stopped sampling: it or the USB was too slow. Take a lower sampling rate or fewer channels.")
        size = len(self._ring)
        came, self._count = (count - self._count) % 2 ** 32, count
        self._waiting += came
        if self._waiting >= size:
            raise RuntimeError(f"Samples of {self.label} were lost: the program stood still for longer than its memory lasts (Settings, Board, Memory of the driver).")
        return 0 if index < 0 else (index + self._n - self._at) % size

    def read(self) -> np.ndarray:
        wanted, last = self.block * self._n, time.monotonic() + 10 + 2 * self.block / self.rate
        while (there := self._ready()) < wanted:
            if time.monotonic() > last:
                raise RuntimeError(f"{self.label} gives no samples.")
            time.sleep(min(0.005, (wanted - there) / self._n / self.rate))
        out = self._ring[np.arange(self._at, self._at + wanted) % len(self._ring)].reshape(-1, self._n)[:, self._columns]
        self._ready()  # nothing was written over while it was copied
        self._at = (self._at + wanted) % len(self._ring)
        self._waiting -= wanted
        return out

    def stop(self) -> None:
        if self._runs:
            self._runs, self._ring = False, None
            self._device.scan_off()

    def close(self) -> None:
        device = self._device
        if device is None:
            return
        try:
            self.stop()
        finally:
            self._device = None
            mcc.leave(device)
