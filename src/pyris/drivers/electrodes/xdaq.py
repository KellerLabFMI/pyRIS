"""XDAQ of KonteX with headstages for stimulation and recording (chips RHS2116 of Intan, 16 electrodes each), through the maker's package pyxdaq.

Names of the inputs: 1-1 to 1-16 is the first chip at HDMI port 1, 1-17 to 1-32 the second one if the headstage has two; 1-7dc is the same
electrode without the filters, with coarse steps, to see what stimulation does to it; ADC1 to ADC8 are the analog inputs, TTL1 to TTL16 the digital ones.

  electrodes      0.195 uV for 1. The numbers of the chip, only counted from 0 instead of 32768
  unfiltered      19.23 mV for 1
  analog inputs   0.3125 mV for 1

The filter that takes out slow signals after the numbers are made (dsp_hz) is set here, because pyxdaq has no function for it and leaves it at 1.2 Hz.
This driver only records: all stimulation is off. Written for pyxdaq 0.8 (MIT), whose own code was run with this driver against an imitation of
the device. Not yet run with a real one. CHECK there:
  - a known signal at an electrode, and which electrode of the array it is
  - the band, with a sine from a generator: 1, 10, 100, 1000 and 5000 Hz
  - after Stop and Listen again, and after the program was ended in the Task Manager, the device can be opened
  - the cable pulled out while listening: an error, not a program that stands still
  - how late a block arrives, with block_ms 1, 2 and 5
"""

from __future__ import annotations

import queue

import numpy as np

from ..counted import CountedBoard

CHIP = 16  # electrodes
BIT = {"amp": 0.195, "dc": 19.23, "adc": 0.3125e-3}  # uV, mV, V
UNITS = {"amp": "uV", "dc": "mV", "adc": "V"}
NO_DATA_S = 3.0


class Xdaq(CountedBoard):
    driver, title = "xdaq", "XDAQ"
    digital, can_measure = 16, True
    stream = "XDAQ"

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.xdaq = None
        self._receiving = None
        self._blocks: queue.SimpleQueue = queue.SimpleQueue()  # from the thread of pyxdaq
        self.found: dict[str, int] = {}  # port: electrodes

    # ------------------------------------------------------------------ opening
    def open(self) -> str:
        from pyxdaq.constants import SampleRate
        from pyxdaq.xdaq import get_XDAQ
        rates = {r.rate: r for r in SampleRate}
        if self.rate not in rates:
            raise RuntimeError(f"The XDAQ cannot take {self.rate:g} samples per second. It can: {', '.join(map(str, rates))}.")
        try:
            self.xdaq = get_XDAQ(rhs=True)  # opens it, finds the headstages, calibrates
        except IndexError as error:
            raise RuntimeError("No XDAQ is connected, or another program uses it.") from error
        self._rate = rates[self.rate]
        self._find()
        self._filters()
        info = self.xdaq.dev.info
        words = [str(info[k]) for k in ("XDAQ Model", "Serial Number") if info.get(k)]
        self.label = " ".join(words if words and self.title in words[0] else [self.title, *words])
        self.check_identity(self.label)
        return self.label

    def _find(self) -> None:
        streams, places = self.xdaq.enabled_streams, {}
        for port in self.xdaq.ports:
            here = [s for s in port if s.available]
            if here:
                self.found[str(port.portNumber + 1)] = CHIP * len(here)
            for k, s in enumerate(port):
                if s.available:
                    places[str(port.portNumber + 1), k] = streams.index(s)
        there = ", ".join(f"port {p} with {n} electrodes" for p, n in self.found.items()) or "none"
        self._columns = []
        for kind, port, number in self.inputs:
            if kind == "adc":
                self._columns.append(number - 1)
                continue
            if (port, (number - 1) // CHIP) not in places:
                raise RuntimeError(f"There is no electrode {port}-{number}. Headstages found: {there}.")
            self._columns.append((places[port, (number - 1) // CHIP], (number - 1) % CHIP))

    def _filters(self) -> None:
        """As XDAQ.update_sample_rate(), and the filter after the numbers are made."""
        e = self.cfg["electrodes"]
        self.xdaq.set_sample_rate(self._rate)
        chip = self.xdaq.getreg(self._rate)
        low, high, dsp = (float(e[k]) for k in ("low_hz", "high_hz", "dsp_hz"))
        self.band = float(chip.set_lower_bandwidth_b(low)), float(chip.set_upper_bandwidth(high))
        chip.controller.set("dspEnable", int(dsp > 0))
        self.dsp = 0.0
        if dsp > 0:
            steps = chip._get_dsp_freq_table(self.rate)  # of 1 to 15
            k = int(np.argmin(np.abs(np.log(steps / dsp)))) + 1
            chip.controller.set("dspCutoffFreq", k)
            self.dsp = float(steps[k - 1])
        chip.upload_commands(self.xdaq, upper_bandwidth=high, lower_bandwidth=low)

    def about(self) -> dict:
        return {"headstages": [f"{p}: {n} electrodes" for p, n in self.found.items()], "low_hz": self.band[0], "high_hz": self.band[1],
                "dsp_hz": self.dsp}

    def per_bit(self, channel) -> float:
        kind = self.inputs[[c["name"] for c in self.cfg["channels"]].index(channel["name"])][0]
        if channel["units"] != UNITS[kind]:
            raise RuntimeError(f"Channel {channel['name']}: the units of {channel['input']} are {UNITS[kind]}.")
        return BIT[kind]

    def impedances(self, hz: float) -> dict:
        from pyxdaq.impedance import Frequency
        try:
            size, phase = self.xdaq.measure_impedance(Frequency(float(hz)), progress=False)
        finally:
            self._filters()  # it sets its own
        return {c["input"]: (float(size[at]), float(phase[at]))
                for c, (kind, _, _), at in zip(self.cfg["channels"], self.inputs, self._columns) if kind == "amp" and np.isfinite(size[at])}

    # ------------------------------------------------------------------ samples
    def start(self) -> None:
        self._blocks = blocks = queue.SimpleQueue()
        self.xdaq.flush()
        size = self.block * self.xdaq.sample_size_in_bytes()
        self._receiving = self.xdaq.start_receiving_samples([lambda s: blocks.put(s)], on_error=blocks.put, chunk_size=size)
        self._receiving.__enter__()
        self.xdaq.start(continuous=True)
        self.begin(first=None)

    def read(self) -> np.ndarray:
        try:
            s = self._blocks.get(timeout=NO_DATA_S + self.block / self.rate)
        except queue.Empty:
            raise RuntimeError("The XDAQ sends nothing any more.") from None
        if isinstance(s, str):
            raise RuntimeError(f"The XDAQ reports: {s}")
        out = np.empty((s.n, len(self.inputs) + 1), np.int16)
        for k, ((kind, _, _), at) in enumerate(zip(self.inputs, self._columns)):
            if kind == "adc":
                out[:, k] = (s.adc[:, at] ^ 0x8000).view(np.int16)
            elif kind == "amp":
                out[:, k] = (s.amp[:, *at, 1] ^ 0x8000).view(np.int16)
            else:
                out[:, k] = 512 - s.amp[:, *at, 0].astype(np.int16)  # the chip turns the sign round
        out[:, -1] = s.ttlin[:, 0].astype(np.uint16).view(np.int16)
        return self.in_order(s.sample_index.astype(np.int64), out)

    # ------------------------------------------------------------------ end
    def stop(self) -> None:
        receiving, self._receiving = self._receiving, None
        if receiving is None:
            return
        self.ended()
        try:
            self.xdaq.stop(wait=True)
        finally:
            receiving.__exit__(None, None, None)

    def close(self) -> None:
        try:
            self.stop()
        finally:
            xdaq, self.xdaq = self.xdaq, None
            if xdaq is not None:
                xdaq.dev.__exit__(None, None, None)  # otherwise it cannot be opened again
