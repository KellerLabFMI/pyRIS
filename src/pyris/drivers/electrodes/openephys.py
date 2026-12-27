"""The acquisition board of Open Ephys with its own FPGA (ONI, USB chip FT600): the one that the plugin "OE FPGA Acquisition Board" uses.

Headstages with RHD2000 chips on the ports A to D, eight analog inputs (-5 to 5 V) and eight digital ones, all on one clock. pyRIS sets the board
as the plugin does and writes the same numbers as Open Ephys, so a recording can be read as before:

  electrodes      0.195 uV for 1, 0 is no signal
  analog inputs   5 V / 32768 for 1. Open Ephys takes 5.4096 V off the raw number, which is 35452 in the file

Names of the inputs: A1-1 to A1-32 is the first headstage at port A, A2-1 the second one (with a splitter); ADC1 to ADC8.

Follows the plugin rhythm-oni-plugin 0.2 of Open Ephys (github.com/open-ephys-plugins; DeviceThread.cpp, rhd2000ONIboard.cpp, ImpedanceMeter.cpp;
GPL-3.0 or later, Copyright (C) 2016 Open Ephys), written new in Python. Its register addresses are those of gateware 0.3 to 1.x of the board. The same steps were
compared register by register with the plugin's code against an imitation of the board. Not yet run with a real one. CHECK there:
  - the version of the gateware: newer plugins need 2.0 and have other addresses; this driver then refuses the board
  - the same signal recorded with Open Ephys and with pyRIS, electrodes and analog inputs
  - the impedances of known resistors, and that the signals are the same before and after; a resistor of 10 kOhm between two electrodes: only these two are
    named as shunted
  - after Stop and Listen again, and after the program was ended in the Task Manager, the board can be opened
  - the USB cable pulled out while listening: an error, not a program that stands still
  - the closed loop, with a rule in the list: the board then sends at least USB_LEAST at once instead of USB_BLOCK. Does its driver take that, does
    nothing get lost in an hour, and how late is a pulse that comes back to a digital input
"""

from __future__ import annotations

import math
import time

import numpy as np

from ...engine.ephys.settings import at_once
from .. import oni
from ..counted import CountedBoard
from ..rhd2000 import CHIPS, MISO_A, SCALES, Registers, impedance, shunts

RHYTHM, TTL_OUT, HUB, INFO = 0x0101, 0x0102, 0x01FE, 254  # devices in the board
CLOCK, CLOCK_BUSY = 0x2000, 0x2001  # of HUB
VERSION, MEMORY = 2, 0x1000  # of INFO
# registers of RHYTHM
MODE, MAX_STEP, DELAY, BANK, LENGTH, LOOP, SOURCE, STREAMS, FAST_SETTLE, DIGITAL_OUT, CLOCK_OUT, DAC, DAC_SOURCE, FILTER, ACTIVE = \
    1, 2, 3, 4, 7, 10, 13, 15, 16, 17, 21, 22, 23, 39, 40
COMMANDS = 0x4000  # the lists of commands, 1024 for each of 16 banks, in each of 3 slots
CONTINUOUS = 1 << 1  # of MODE. DSP settle, comparators at the digital outputs and the LEDs are the next bits, all off
MAGIC = 0xC691199927021942
USB_BLOCK, USB_LEAST = 24 * 1024, 1024  # bytes that it sends at once: as the plugin sets it, 5 ms or more; a packet of USB 3
FRAME_HEAD = 16  # bytes before each sample there
HEADSTAGES = ("A1", "A2", "B1", "B2", "C1", "C2", "D1", "D2")
SECOND = 8  # added to the source for the second half of a chip with 64 electrodes
OFFSET = 32768
ADC_OFFSET, ADC_BIT = 35452, 5 / 32768
# samples per second: (divide the clock, which clock, divider)
RATES = {1000: (1, 2, 9), 1250: (1, 1, 9), 1500: (1, 0, 9), 2000: (1, 2, 4), 2500: (1, 1, 4), 3000: (1, 0, 4), 5000: (1, 2, 1), 6250: (1, 1, 1),
         10000: (1, 2, 0), 12500: (1, 1, 0), 15000: (1, 0, 0), 20000: (0, 2, 0), 25000: (0, 1, 0), 30000: (0, 0, 0)}
LOOK = 64  # samples to find a headstage
TEST = 3  # bank of the list that sets the chips for an impedance


class OpenEphys(CountedBoard):
    driver, title = "openephys", "Open Ephys acquisition board"
    note = "Which electrodes and analog inputs are recorded, and under which names, is chosen on the page Channels: A1-7 is electrode 7 of headstage A1."
    digital, can_measure = 8, True
    source, stream = "OE FPGA Acquisition Board", "Rhythm Data"

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.board = None
        self.streams: list[int] = []  # sources of the streams that are on
        self.found: dict[str, int] = {}  # headstage: chip ID
        self._running = False

    # ------------------------------------------------------------------ opening
    def open(self) -> str:
        if any(k == "dc" for k, _, _ in self.inputs):
            raise RuntimeError("Headstages of this board have no unfiltered signal (dc).")
        self.no_lfp()
        if (rate := round(self.rate)) not in RATES:
            raise RuntimeError(f"The board cannot take {self.rate:g} samples per second. It can: {', '.join(map(str, RATES))}.")
        self.rate = float(rate)
        self.board = self._library()
        self.board.open()
        version = self.board.read(INFO, VERSION)
        self.version = version >> 8 & 0xFF, version & 0xFF
        name = f"{self.title}, gateware {self.version[0]}.{self.version[1]}"
        self.check_identity(name)
        if not (0, 3) <= self.version < (2, 0):
            raise RuntimeError(f"The board has the gateware {self.version[0]}.{self.version[1]}, this driver knows 0.3 to 1.x.")
        self._late = int(self.version <= (0, 4))  # these give the answers of the chips one sample later
        self._wait_for_memory()
        self._set_up()
        self._scan()
        self._use_streams()
        self.label = name
        return name

    def _library(self):
        return oni.Oni(oni.find_library(str(self.cfg["electrodes"]["library"]).strip()))

    def _wait_for_memory(self) -> None:
        until = time.monotonic() + 30  # after it is switched on
        while (state := self.board.read(INFO, MEMORY) & 3) == 0:
            if time.monotonic() > until:
                raise RuntimeError("The memory of the board does not get ready.")
            time.sleep(0.5)
        if state == 3:
            raise RuntimeError("The board reports a fault of its memory.")

    def _set(self, address: int, value: int, mask: int) -> None:
        old = self.board.read(RHYTHM, address)
        self.board.write(RHYTHM, address, old & ~mask | value & mask)

    def _reset(self) -> None:
        """Also needed after the number of streams has changed. The registers stay."""
        self.board.set_option(oni.RESET, 1)
        self.board.set_option(oni.BLOCK_READ, USB_BLOCK)

    def _set_up(self) -> None:
        b, e = self.board, self.cfg["electrodes"]
        self._reset()
        divide, clock, divider = RATES[round(self.rate)]
        b.write(HUB, CLOCK, divider << 3 | clock << 1 | divide)
        until = time.monotonic() + 5
        while b.read(HUB, CLOCK_BUSY):
            if time.monotonic() > until:
                raise RuntimeError("The clock of the board does not get ready.")
        b.write(RHYTHM, MODE, 0)
        for address in (FAST_SETTLE, *range(DIGITAL_OUT, DIGITAL_OUT + 4), CLOCK_OUT, DAC, *range(DAC_SOURCE, DAC_SOURCE + 8), FILTER):
            b.write(RHYTHM, address, 0)  # nothing on the analog outputs, nothing done by the digital inputs
        b.send(TTL_OUT, [0])
        r = Registers(self.rate)
        self.band = r.set_band(float(e["low_hz"]), float(e["high_hz"]))
        self.dsp = r.set_dsp(float(e["dsp_hz"]))
        self._registers = r
        for slot, lists in enumerate(((r.output_low(),), (r.temperature(),), (r.configuration(calibrate=True), r.configuration()))):
            for bank, commands in enumerate(lists):
                self._write_list(slot, bank, commands)
            b.write(RHYTHM, LOOP + slot, 0)
            b.write(RHYTHM, LENGTH + slot, len(lists[0]) - 1)
            b.write(RHYTHM, BANK + slot, 0)

    def _write_list(self, slot: int, bank: int, commands: list[int], old: list[int] = ()) -> None:
        """old: what is there already."""
        for k, command in enumerate(commands):
            if k >= len(old) or old[k] != command:
                self.board.write(RHYTHM, COMMANDS + (slot << 14) + (bank << 10) + k, command)

    def _bank(self, k: int) -> None:
        """0: the chips are set and calibrated, 1: only set. For all ports."""
        self.board.write(RHYTHM, BANK + 2, k * 0x1111)

    def _choose(self, sources: list[int]) -> None:
        """These are the streams, in this order."""
        b = self.board
        for first in (0, 8):
            b.write(RHYTHM, SOURCE + first // 8, sum(s << 4 * k for k, s in enumerate(sources[first:first + 8])))
        b.write(RHYTHM, STREAMS, (1 << len(sources)) - 1)
        self.streams = sources
        self._reset()

    def _run(self, forever: bool, samples: int = 0) -> None:
        b = self.board
        b.write(RHYTHM, MAX_STEP, samples)
        self._set(MODE, CONTINUOUS if forever else 0, CONTINUOUS)
        b.set_option(oni.RESET_COUNTER, 2)  # counts from 0 and starts
        self._running = True

    def _halt(self) -> None:
        self._running = False
        self.ended()
        self.board.set_option(oni.RUNNING, 0)

    # ------------------------------------------------------------------ headstages
    def _scan(self) -> None:
        """Which chips are there, and how late the numbers come through the cable of each port."""
        b = self.board
        self._bank(0)
        self._choose(list(range(8)))
        good = {h: [] for h in HEADSTAGES}
        for delay in range(16):
            b.write(RHYTHM, DELAY, delay * 0x1111)
            self._run(False, 128 * LOOK)
            try:
                _, words = self._frames(LOOK)
            finally:
                self._halt()
            for k, h in enumerate(HEADSTAGES):
                if chip := self._chip(words[:, 2 * 8 + k]):  # what the third slot has read
                    good[h].append((delay, chip))
        delays = [0] * 4
        for k, h in enumerate(HEADSTAGES):
            if g := good[h]:
                self.found[h] = g[0][1]
                delays[k // 2] = max(delays[k // 2], g[0 if len(g) < 3 else 1][0])
        b.write(RHYTHM, DELAY, sum(d << 4 * k for k, d in enumerate(delays)))

    def _chip(self, answers: np.ndarray) -> int:
        """ID of the chip, 0 if there is none."""
        a = [int(x) for x in answers[self._late:]]
        if bytes(x & 0xFF for x in (*a[32:37], *a[24:27])) != b"INTANRHD":
            return 0
        chip = a[19]
        return chip if chip in CHIPS and (CHIPS[chip] < 64 or a[23] == MISO_A) else 0

    def _use_streams(self) -> None:
        wanted = [h for h in HEADSTAGES if any(h == headstage for kind, headstage, _ in self.inputs if kind == "amp")]
        there = ", ".join(f"{h} with {CHIPS[c]} electrodes" for h, c in self.found.items()) or "none"
        for kind, headstage, number in self.inputs:
            if kind == "amp" and (headstage not in self.found or number > CHIPS[self.found[headstage]]):
                raise RuntimeError(f"There is no electrode {headstage}-{number}. Headstages found: {there}.")
        sources = []
        for h in wanted:
            k = HEADSTAGES.index(h)
            sources += [k] if CHIPS[self.found[h]] < 64 else [k, k + SECOND]
        self._choose(sources or [0])
        s = len(self.streams)
        columns = []  # of each channel in the 16 bit words of a sample, after its number
        for kind, headstage, number in self.inputs:
            if kind == "adc":
                columns.append(36 * s + number - 1)
                continue
            source, at = HEADSTAGES.index(headstage) + SECOND * (number > 32), (number - 1) % 32
            columns.append(3 * s + at * s + self.streams.index(source))
        self._columns = np.array(columns + [36 * s + 8])  # the last one: digital inputs
        self._zero = np.array([ADC_OFFSET if kind == "adc" else OFFSET for kind, _, _ in self.inputs], np.int32)

    def about(self) -> dict:
        return {"headstages": [f"{h}: {CHIPS[c]} electrodes" for h, c in self.found.items()], "low_hz": self.band[0], "high_hz": self.band[1],
                "dsp_hz": self.dsp}

    def per_bit(self, channel) -> float:
        # as Open Ephys writes it, a float32: 0.1949999928474426
        return ADC_BIT if channel["units"] == "V" else float(np.float32(0.195))

    def impedances(self, hz: float) -> tuple[dict, list]:
        """As the plugin measures them: one electrode of each headstage after the other, with three sizes of the current, and of each the one that fits best.
        Some 4 s for 32 electrodes at 30 kHz. The chip reads all its electrodes meanwhile, which tells the shunts between them."""
        b, r, period = self.board, self._registers, round(self.rate / hz)
        lowest, highest = max(1.5 * max(self.band[0], self.dsp), self.rate / 1024), min(self.band[1] / 1.5, self.rate / 4)
        if not lowest <= self.rate / period <= highest:
            raise RuntimeError(f"With this rate and this band, impedances can be measured from {math.ceil(lowest):,} to {int(highest):,} Hz.")
        wanted = {}  # headstage: {electrode: its input}
        for c, (kind, headstage, number) in zip(self.cfg["channels"], self.inputs):
            if kind == "amp":
                wanted.setdefault(HEADSTAGES.index(headstage), {})[number - 1] = c["input"]
        periods = max(5, int(0.02 * self.rate / period))
        n = max(2, -(-(periods + 2) * period // 256)) * 256
        begin = period * -(-(n - period - periods * period + 1) // period)  # the last whole periods; before them, the chips change to the electrode
        wave = np.exp(-2j * np.pi * np.arange(begin, begin + periods * period) / period) * 2 / (periods * period)
        s, commands = len(self.streams), []
        columns = {h: [3 * s + e % 32 * s + self.streams.index(h + SECOND * (e >= 32)) for e in here] for h, here in wanted.items()}
        seen = {h: np.zeros((len(SCALES), len(here), len(here)), complex) for h, here in wanted.items()}  # [scale, electrode, the one with the current]: uV
        try:
            self._write_list(0, 1, r.sine(period))
            b.write(RHYTHM, LENGTH, period - 1)
            b.write(RHYTHM, BANK, 0x1111)
            b.write(RHYTHM, BANK + 2, TEST * 0x1111)
            for k, (scale, _) in enumerate(SCALES):
                for electrode in sorted({e for here in wanted.values() for e in here}):
                    r.test, old = (scale, electrode), commands
                    commands = r.configuration()
                    self._write_list(2, TEST, commands, old)
                    self._run(False, 128 * n)
                    try:
                        _, words = self._frames(n)
                    finally:
                        self._halt()
                    for h, here in wanted.items():
                        if electrode in here:
                            x = words[begin:begin + len(wave), columns[h]].astype(float) - OFFSET
                            seen[h][k, :, list(here).index(electrode)] = 0.195 * (wave @ x)
        finally:
            r.test = None
            b.write(RHYTHM, BANK, 0)
            b.write(RHYTHM, LENGTH, 59)
            self._bank(1)
            self._run(False, 128 * 256)  # the chips are told at once: no current any more
            try:
                self._frames(256)
            finally:
                self._halt()
        found = {name: impedance(seen[h][:, n, n], period, self.rate) for h, here in wanted.items() for n, name in enumerate(here.values())}
        return found, [pair for h, here in wanted.items() for pair in shunts(seen[h], self.rate / period, list(here.values()))]

    # ------------------------------------------------------------------ samples
    def _usb_block(self) -> int:
        """A sample waits until so many bytes are there. More than what is read at once would only make it late."""
        if not self.cfg["closed_loop"]["rules"]:
            return USB_BLOCK
        size = at_once(self.cfg, self.rate) * (FRAME_HEAD + self._size())
        return min(USB_BLOCK, max(1, -(-size // USB_LEAST)) * USB_LEAST)

    def start(self) -> None:
        size = self._usb_block()
        self.sends = size // (FRAME_HEAD + self._size())
        self.board.set_option(oni.BLOCK_READ, size)
        self.board.write(RHYTHM, DAC, 0)
        self._bank(1)
        self._run(True)
        self.begin(first=0)

    def _size(self) -> int:
        """Bytes of a sample."""
        return 8 + 2 * (4 + 2 + 36 * len(self.streams) + 8 + 2)

    def _frames(self, n: int) -> tuple[np.ndarray, np.ndarray]:
        """(number of each sample, its words [n x words]): answers of the chips, electrodes, analog and digital inputs."""
        raw = self.board.frames(RHYTHM, n, self._size())[:, 8:]  # without the clock of ONI
        if not (raw[:, :8].copy().view("<u8") == MAGIC).all():
            raise RuntimeError("What the board sends cannot be read: a sample does not begin as it should.")
        return raw[:, 8:12].copy().view("<u4")[:, 0].astype(np.int64), raw[:, 12:].copy().view("<u2")

    def read(self) -> np.ndarray:
        at, words = self._frames(self.due(self.now() - self._taken))
        chosen = words[:, self._columns]
        out = np.empty(chosen.shape, np.int16)
        out[:, :-1] = np.clip(chosen[:, :-1].astype(np.int32) - self._zero, -32767, 32767)  # as Open Ephys: never -32768
        out[:, -1] = chosen[:, -1].view(np.int16)
        return self.in_order(at, out)

    # ------------------------------------------------------------------ end
    def stop(self) -> None:
        if self.board is None or not self._running:
            return
        self._set(MODE, 0, CONTINUOUS)
        self.board.write(RHYTHM, MAX_STEP, 0)
        self._halt()
        self._reset()

    def close(self) -> None:
        board, problem = self.board, None
        if board is None:
            return
        try:
            self.stop()
        finally:
            self.board = None
            board.close()
