"""ONIX of Open Ephys (PCI Express card and breakout board) with a headstage-64 at port A or B.

Names of the inputs:

  A1-1 to A1-64    the electrodes (Intan RHD2164) of the headstage at port A; B1-1 at port B. 0.195 uV for 1
  ADC1 to ADC12    analog inputs of the breakout board, all with the range from the settings. They are taken more often than the electrodes; each sample gets the
                   value that came last before it
  TTL1 to TTL8     its digital inputs 0 to 7, taken as often as the electrodes

One headstage in a setup: every headstage has a clock of its own, so two of them do not make one stream of samples. The other headstages of ONIX (Neuropixels, RHS2116,
NRIC1384) are not known here, and are refused.

The voltage at the port gives the headstage its power, and too much of it breaks a headstage. A headstage-64 needs 5.0 to 5.5 V at its own end, the cable takes some. So
pyRIS switches a port on only if the settings say which headstage is there, finds the voltage in the same way as the maker's software or takes the one that is entered,
asks the headstage who it is, and switches it off if it is another one, after an error, and when it closes.

The stimulators of the headstage (current, light) are switched off here and not used, nor are its motion sensor and position tracking.

Follows bonsai-onix1 0.7 of Open Ephys (github.com/open-ephys/bonsai-onix1; ContextTask.cs, ConfigurePortController.cs, ConfigureHeadstage64.cs, ConfigureRhd2164.cs,
Rhd2164Data.cs, ConfigureAnalogIO.cs, ConfigureDigitalIO.cs), written new in Python. Its notice:

  MIT License. Copyright (c) 2024 Open Ephys and Contributors
  Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the
  Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the
  Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions: The above copyright notice and this permission
  notice shall be included in all copies or substantial portions of the Software. THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED,
  INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT
  HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE
  SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

Not yet run with a real one. CHECK there, in this order:
  - first without a headstage: the voltage at the port with a meter. It is 0 before pyRIS connects, after it has closed and after an error
  - with a headstage: the voltage that pyRIS finds against the one that Bonsai shows for the same cable
  - pyRIS ended in the Task Manager: the port then stays on. Bonsai or pyRIS switches it off again
  - the same signal recorded with Bonsai and with pyRIS: size, sign, order of the electrodes
  - a pulse at a digital and an analog input at once: the same sample
  - an hour with all electrodes and analog inputs: no lost samples; the headstage unplugged while listening: an error, not a program that stands still
"""

from __future__ import annotations

import time

import numpy as np

from ...engine.device import Need
from ...engine.ephys.settings import ONIX_HEADSTAGES as HEADSTAGES
from ...engine.ephys.settings import ONIX_RANGES as RANGES
from ...engine.ephys.settings import ONIX_VOLTS, at_once
from .. import oni
from ..counted import CountedBoard
from ..rhd2000 import Registers

RATE = 30000.0
# addresses and numbers of the devices, and what they have to be at least: (address, number, version)
ANALOG, DIGITAL = (6, 22, 2), (7, 18, 2)
PORT_CONTROL, AMPLIFIER = (23, 2), (3, 1)
CURRENT, LIGHT = 3, 4  # stimulators of the headstage: their place there
OFF = {CURRENT: (14, 13), LIGHT: (10,)}  # registers that enable them and give them power
HUB, HUB_ID, HUB_VERSION, HUB_CLOCK = 254, 0, 2, 4
PORT_ENABLE, PORT_POWER, PORT_VOLTAGE, PORT_LINK = 0, 2, 3, 5
FORMAT, STREAM = 4, 0x8000  # registers of the amplifier: how its numbers are made; is it on
BANDS = {8: 0x3F, 9: 0x1F, 10: 0x3F, 11: 0x1F, 12: 0x7F, 13: 0x7F}  # its registers for the band, and which bits of them
DIGITAL_CLOCK, DIGITAL_PERIOD = 5, 7
SIZE, ANALOG_SIZE, DIGITAL_SIZE = 8 + 2 * (64 + 3), 8 + 2 * 12, 12  # bytes: time, then the values
FRAME_HEAD = 16
SMALLEST, BIGGEST = 2048, 65536  # bytes that the card hands over at once


class Onix(CountedBoard):
    driver, title = "onix", "Open Ephys ONIX"
    note = ("Say in Settings which headstage is at which port: only then does pyRIS give it power. Close Bonsai first. A1-1 is the first electrode at port A, B1-1 at port B.")
    channels = tuple({"name": f"CH{k}", "input": f"A1-{k}", "units": "uV"} for k in range(1, 65))
    digital, analog = 8, 12
    needs = (Need("The headstage at its port, entered in Settings, ONIX. Without it the port gets no voltage, and the wrong one can break the headstage.",
                  lambda cfg, beside: cfg["onix"]["headstage"] in HEADSTAGES),  # on purpose without a button that enters it
             Need(f"{RATE:,.0f} samples per second: this headstage has no other rate.", lambda cfg, beside: float(cfg["electrodes"]["sample_rate_hz"]) == RATE,
                  fix=(("electrodes", "sample_rate_hz"), RATE, "Set 30 kHz")))
    source, stream = "ONIX", "headstage-64"

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.wish = cfg["onix"]
        self.board = None
        self._powered = self._running = False
        self.volts = 0.0

    # ------------------------------------------------------------------ opening
    def _library(self):
        return oni.Oni(oni.find_library(str(self.cfg["electrodes"]["library"]).strip(), "the package clroni of Open Ephys, which Bonsai installs with OpenEphys.Onix1"))

    def open(self) -> str:
        self.no_lfp()
        port = self.wish["port"]
        if self.wish["headstage"] not in HEADSTAGES:
            raise RuntimeError(f"It is not entered which headstage is at port {port}. The wrong voltage can break one, so pyRIS does not try: Settings, ONIX.")
        for c, (kind, where, number) in zip(self.cfg["channels"], self.inputs):
            if kind == "dc" or kind == "amp" and (where != f"{port}1" or number > 64):
                raise RuntimeError(f"Channel {c['name']}: {c['input']} is not there. The electrodes are {port}1-1 to {port}1-64, as port {port} is chosen in Settings.")
        if self.rate != RATE:
            raise RuntimeError(f"This headstage takes {RATE:g} samples per second, not {self.rate:g}.")
        try:
            return self._open()
        except BaseException:
            self.close()
            raise

    def _open(self) -> str:
        if self.wish["volts"] is not None and not ONIX_VOLTS[0] <= self.wish["volts"] <= ONIX_VOLTS[1]:
            raise RuntimeError(f"{self.wish['volts']} V at the port are refused.")
        self.port = "AB".index(self.wish["port"]) + 1
        self.board = b = self._library()
        b.open(oni.PCIE_DRIVER)
        version = b.read(HUB, HUB_VERSION)
        if version >> 8 != 2:
            raise RuntimeError(f"The ONIX card has the gateware {version >> 8}.{version & 0xFF}. This driver knows 2.x.")
        name = f"{self.title}, gateware {version >> 8}.{version & 0xFF}"
        self.check_identity(name)
        b.set_option(oni.CUSTOM, b.option(oni.CUSTOM) & ~(1 << 2 * (self.port - 1)))  # the headstage makes its own frames, not a raw stream
        b.set_option(oni.RESET, 1)
        self._need(self.port, *PORT_CONTROL)
        self._power()
        b.set_option(oni.RESET, 1)  # only now is the headstage in the list of the devices
        self._hub = self.port << 8
        if (found := b.read(self._hub + HUB, HUB_ID)) != HEADSTAGES[self.wish["headstage"]]:
            raise RuntimeError(f"At port {self.wish['port']} is another headstage (number {found}) than the {self.wish['headstage']} that is entered. Its power is off again.")
        self._clock = b.read(self._hub + HUB, HUB_CLOCK)
        self._set_up()
        self.label = f"{name}, {self.wish['headstage']} at port {self.wish['port']}"
        return self.label

    def _need(self, address: int, number: int, version: int) -> None:
        d = self.board.devices().get(address)
        if d is None or d.id != number or d.version < version:
            raise RuntimeError(f"The ONIX system has not the device that is expected at the address {address:#x} (number {number}, version {version} or newer).")

    def _linked(self) -> bool:
        return bool(self.board.read(self.port, PORT_LINK) & 1)

    def _volts(self, volts: float, wait_s: float) -> bool:
        """Give this voltage. Does the headstage answer after so long?"""
        self._powered = True
        self.board.write(self.port, PORT_VOLTAGE, round(volts * 10))
        time.sleep(wait_s)
        return self._linked()

    def _power(self) -> None:
        """As the maker's software does it. The times are those that the headstage needs to lose or get its power."""
        self.board.write(self.port, PORT_ENABLE, 1)
        self.board.write(self.port, PORT_POWER, 1)
        self._volts(0, 1.0)
        if self.wish["volts"] is not None:
            self.volts, linked = float(self.wish["volts"]), self._volts(float(self.wish["volts"]), 0.5)
        else:
            self.volts, linked = self._search()
        if not linked:
            raise RuntimeError(f"The headstage at port {self.wish['port']} does not answer ({self.volts:.1f} V were tried). Is its cable in, and is the port switched on at "
                               "the breakout board?")

    def _search(self) -> tuple[float, bool]:
        """Which voltage is lost in the cable? Told by the lowest one at which the headstage still answers."""
        self._volts(10.0, 0.01)  # its capacitors are full sooner
        steps = [round(6.5 - 0.2 * k, 1) for k in range(17)]  # down to 3.3 V
        lost = next((v for v in steps if not self._volts(v, 0.2)), 3.1)
        if lost == steps[0]:
            return lost, False
        self._volts(3.3, 0.1)
        self._volts(0, 1.0)
        volts = round(1.4 * lost + 2.0, 1)  # 5.0 to 5.3 V at the headstage, for cables of different lengths
        return volts, self._volts(volts, 0.2)

    def _set_up(self) -> None:
        b, e, amplifier = self.board, self.cfg["electrodes"], self._hub
        there = b.devices()
        for place, registers in OFF.items():
            if self._hub + place in there:
                for register in registers:
                    b.write(self._hub + place, register, 0)
        self._need(amplifier, *AMPLIFIER)
        r = Registers(RATE)
        self.band, self.dsp = r.set_band(float(e["low_hz"]), float(e["high_hz"])), r.set_dsp(float(e["dsp_hz"]))
        values = r.values()
        for register, bits in BANDS.items():
            b.write(amplifier, register, b.read(amplifier, register) & ~bits | values[register] & bits)
        b.write(amplifier, FORMAT, b.read(amplifier, FORMAT) & ~0x5F | values[FORMAT] & 0x1F)  # no signal is 32768
        b.write(amplifier, STREAM, 1)
        uses = any(kind == "adc" for kind, _, _ in self.inputs)
        self._need(*ANALOG)
        self._need(*DIGITAL)
        b.write(ANALOG[0], 1, 0)  # all are inputs: no voltage at any of them
        for k in range(self.analog):
            b.write(ANALOG[0], 2 + k, RANGES[float(self.wish["analog_range_v"])])
        b.write(ANALOG[0], 0, int(uses))
        b.write(DIGITAL[0], 0, 1)
        b.write(DIGITAL[0], DIGITAL_PERIOD, round(b.read(DIGITAL[0], DIGITAL_CLOCK) / RATE) - 2)  # 2: known issue of its version 2, as in the maker's software
        b.set_option(oni.RESET, 1)  # takes over what was set
        self._held = {DIGITAL[0]: np.zeros(DIGITAL_SIZE, np.uint8), **({ANALOG[0]: np.zeros(ANALOG_SIZE, np.uint8)} if uses else {})}
        self._electrodes = [(k, 2 * (n - 1) if n <= 32 else 2 * (n - 33) + 1) for k, (kind, _, n) in enumerate(self.inputs) if kind == "amp"]
        self._analog = [(k, n - 1) for k, (kind, _, n) in enumerate(self.inputs) if kind == "adc"]
        sample = FRAME_HEAD + SIZE + FRAME_HEAD + DIGITAL_SIZE + uses * 4 * (FRAME_HEAD + ANALOG_SIZE)  # bytes that come for each
        size = min(BIGGEST, max(SMALLEST, b.option(oni.LARGEST), at_once(self.cfg, RATE) * sample))
        self._size = -(-size // 4) * 4
        self.sends = max(1, self._size // sample)

    def about(self) -> dict:
        return {"headstages": [f"{self.wish['port']}1: 64 electrodes, {self.volts:.1f} V at the port"], "electrodes": {f"{self.wish['port']}1": 64},
                "low_hz": self.band[0], "high_hz": self.band[1], "dsp_hz": self.dsp}

    def per_bit(self, channel) -> float:
        return float(self.wish["analog_range_v"]) / 32768 if channel["units"] == "V" else 0.195

    # ------------------------------------------------------------------ samples
    def start(self) -> None:
        for h in self._held.values():
            h[:] = 0
        self.board.set_option(oni.BLOCK_READ, self._size)
        self._running = True
        self.board.set_option(oni.RESET_COUNTER, 2)  # counts from 0 and starts
        self.begin(first=None)

    def read(self) -> np.ndarray:
        raw, beside = self.board.frames_with(self._hub, self.due(self.now() - self._taken), SIZE, self._held)
        out = np.empty((len(raw), len(self.inputs) + 1), np.int16)
        if self._electrodes:
            to, columns = zip(*self._electrodes)
            out[:, to] = np.maximum(raw[:, 8:].view("<u2")[:, columns].astype(np.int32) - 32768, -32767)
        if self._analog:
            to, columns = zip(*self._analog)
            out[:, to] = beside[:, DIGITAL_SIZE + 8:].copy().view("<i2")[:, columns]
        out[:, -1] = beside[:, 8]
        return self.in_order(self.numbers(raw[:, :8].copy().view("<u8")[:, 0].astype(np.int64), self._clock), out)

    # ------------------------------------------------------------------ end
    def stop(self) -> None:
        if self.board is None or not self._running:
            return
        self._running = False
        self.ended()
        self.board.set_option(oni.RUNNING, 0)

    def close(self) -> None:
        board = self.board
        if board is None:
            return
        try:
            self.stop()
        finally:
            try:
                if self._powered:
                    self._powered = False
                    board.write(self.port, PORT_VOLTAGE, 0)
            finally:
                self.board = None
                board.close()
