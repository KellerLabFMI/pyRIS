"""Analog inputs of a LabJack T4, T7 or T8, sampled continuously on the clock of the board ("stream").

If samples were lost, the library puts -9999 in their place, or gives an error (1301) when its own memory is full; that memory cannot be set, so analog_in.buffer_s has no effect here. Both end the listening with an error: a file never has a gap that nobody knows of.

Not yet run on a board. CHECK there: a known signal in each range, and the highest rate with all channels.
"""

from __future__ import annotations

import numpy as np

from ...engine.auxrec.device import AnalogIn
from ...engine.device import Need, Wire
from ...engine.sampling import InputLimits
from .. import labjack
from ..needs import wired

INPUTS = {4: 4, 7: 14, 8: 8}  # AIN0 on. The lines of a T4 that can be analog as well are left to be digital
RATES = {4: (50e3, 50e3, False), 7: (100e3, 100e3, False), 8: (40e3, 320e3, True)}  # one channel; all together; at the same moment
RANGES = {4: (10.0,), 7: (0.01, 0.1, 1.0, 10.0), 8: (0.018, 0.036, 0.075, 0.15, 0.3, 0.6, 1.2, 2.4, 4.8, 9.6, 11.0)}
LOST = -9999.0
GROUND = 199


def _most(cfg: dict) -> float:
    """Samples per second of each channel that the quickest LabJack can take."""
    return max(min(one, together / max(1, len(cfg["channels"]))) for one, together, _ in RATES.values())


class LabJackAnalogIn(AnalogIn):
    driver, title = "labjack", "LabJack T4, T7 or T8"
    wiring = (Wire("labjack.device", "Serial number of the LabJack", "text", needed=False, hint="Empty: the only one"), Wire("channels.*.input", "Input", "ai"))
    needs = (Need("Inputs that are measured against ground (RSE, T4 and T7) or differential (DIFF, T7 and T8): a LabJack has no AI SENSE.", wired("RSE", "DIFF"),
                  fix=(("analog_in", "terminal"), "RSE", "Set Against ground")),
             Need(lambda cfg: f"At most {_most(cfg):,.0f} samples per second of each of these channels: no LabJack takes more. Enter a lower rate or fewer channels.",
                  lambda cfg, beside: float(cfg["analog_in"]["sample_rate_hz"]) <= _most(cfg)))
    note = "ai0 is AIN0. The T8 measures each input against its own minus terminal; the T4 and T7 against ground."
    _device = None
    _runs = False

    def open(self) -> str:
        d = self._device = labjack.take(self.cfg)
        self.label = d.name
        wiring, n = self.cfg["analog_in"]["terminal"], INPUTS[d.model]
        if wiring == "NRSE" or wiring == "DIFF" and d.model == 4 or wiring == "RSE" and d.model == 8:
            has = {4: "Against ground (RSE)", 7: "Against ground (RSE) or Differential", 8: "Differential"}[d.model]
            raise ValueError(f"The inputs of a LabJack T{d.model} cannot be wired like that. Choose {has} (Settings, Board).")
        self.inputs = tuple(f"ai{k}" for k in range(0, n, 2 if wiring == "DIFF" and d.model == 7 else 1))
        one, together, at_once = RATES[d.model]
        self.limits = InputLimits(self.label, one, one if at_once else together, at_once)
        return self.label

    def _range(self) -> float:
        """The smallest one that holds the range asked for."""
        wanted, there = float(self.cfg["analog_in"]["range_v"]), RANGES[self._device.model]
        return next((r for r in there if r >= wanted), there[-1])

    def start(self) -> None:
        d, a = self._device, self.cfg["analog_in"]
        numbers = [int(c["input"].removeprefix("ai")) for c in self.cfg["channels"]]
        total = self.rate * len(numbers)
        one, together, _ = RATES[d.model]
        if self.rate > one or total > together:
            raise ValueError(f"{self.label} takes at most {one:,.0f} samples a second of a channel and {together:,.0f} of all together, not {total:,.0f}.")
        if d.model != 4:
            d.write(*((f"AIN{k}_RANGE", self._range()) for k in numbers))
        if d.model == 7 and a["terminal"] != "DEFAULT":
            d.write(*((f"AIN{k}_NEGATIVE_CH", k + 1 if a["terminal"] == "DIFF" else GROUND) for k in numbers))
        if d.model != 8:
            d.write(("STREAM_SETTLING_US", 0))
        d.write(("STREAM_RESOLUTION_INDEX", 0), ("STREAM_TRIGGER_INDEX", 0), ("STREAM_CLOCK_SOURCE", 0))  # no trigger, its own clock
        scanned = [*range(min(numbers), max(numbers) + 1)] if d.model == 8 else numbers  # a T8 takes only neighbours, in their order
        self._width, self._columns = len(scanned), [scanned.index(k) for k in numbers]
        addresses = d.ljm.namesToAddresses(len(scanned), [f"AIN{k}" for k in scanned])[0]
        self.rate = float(d.ljm.eStreamStart(d.handle, self.block, len(scanned), addresses, self.rate))
        self._runs = True

    def read(self) -> np.ndarray:
        values = np.asarray(self._device.ljm.eStreamRead(self._device.handle)[0], float).reshape(-1, self._width)
        if n := int((values == LOST).any(1).sum()):
            raise RuntimeError(f"{self.label} has lost {n} samples: it or the USB was too slow. Take a lower sampling rate or fewer channels.")
        return values[:, self._columns]

    def stop(self) -> None:
        if self._runs:
            self._runs = False
            self._device.ljm.eStreamStop(self._device.handle)

    def close(self) -> None:
        device = self._device
        if device is None:
            return
        try:
            self.stop()
        finally:
            self._device = None
            labjack.leave(device)
