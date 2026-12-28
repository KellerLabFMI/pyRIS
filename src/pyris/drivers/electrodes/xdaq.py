"""XDAQ of KonteX with headstages for stimulation and recording (chips RHS2116 of Intan, 16 electrodes each), through the maker's package pyxdaq.

Names of the inputs: 1-1 to 1-16 is the first chip at HDMI port 1, 1-17 to 1-32 the second one if the headstage has two; 1-7dc is the same
electrode without the filters, with coarse steps, to see what stimulation does to it; ADC1 to ADC8 are the analog inputs, TTL1 to TTL16 the digital ones.

  electrodes      0.195 uV for 1. The numbers of the chip, only counted from 0 instead of 32768
  unfiltered      19.23 mV for 1
  analog inputs   0.3125 mV for 1

Headstages that only record (chips RHD2000) are not found: the XDAQ is opened in the mode of the others, and has only one mode at a time. An XDAQ CORE2
has one headstage port in this mode, port 1, and digital inputs 1 and 3 to 8 (docs.kontex.io/XDAQ/CORE2, 2026-12-24).

The filter that takes out slow signals after the numbers are made (dsp_hz) is set here, because pyxdaq has no function for it and leaves it at 1.2 Hz.
Stimulation: load() writes the registers of the stimulator (../stim_sequencer.py) and the currents into the headstage, switch() turns the triggers. pyxdaq's
own function for it is not used: it cuts times off, limits currents without a word, and each electrode that it sets up sets the currents of the
others to 0. What a sample says about the current comes with the data: the marks of the stimulator, and the monitor of the headstage that tells
when its voltage did not suffice.

Written for pyxdaq 0.8 (MIT), whose own code was run with this driver against an imitation of the device. Not yet run with a real one. CHECK there:
  - a known signal at an electrode, and which electrode of the array it is
  - the band, with a sine from a generator: 1, 10, 100, 1000 and 5000 Hz
  - after Stop and Listen again, and after the program was ended in the Task Manager, the device can be opened
  - the cable pulled out while listening: an error, not a program that stands still
  - how late a block arrives, with block_ms 1, 2 and 5
  - the current into a resistor of 10 kOhm on an oscilloscope: size, direction, times, both electrodes of a pair, before an animal is connected
  - a train of one run starts at the rising edge of its trigger, once: 10 pulses, then none (ON_EDGE; the examples of pyxdaq use only the level)
  - the message about the voltage with a resistor of 1 MOhm at 20 uA, and no message with 10 kOhm
  - impedances of known resistors, and a resistor of 10 kOhm between two electrodes: only these two are named as shunted
  - Stop during a pulse, the program ended in the Task Manager during a train, the cable pulled out during a train: when does the current end
"""

from __future__ import annotations

import queue
import time

import numpy as np

from ...engine.ephys.settings import at_once, input_of
from ..counted import CountedBoard
from ..rhd2000 import shunts
from ..stim_sequencer import OFF, registers

CHIP = 16  # electrodes
BIT = {"amp": 0.195, "dc": 19.23, "adc": 0.3125e-3}  # uV, mV, V
UNITS = {"amp": "uV", "dc": "mV", "adc": "V"}
NO_DATA_S = 3.0
LIST = 128  # commands: createCommandListRegisterConfig of pyxdaq
READ_NEGATIVE, READ_POSITIVE = 85, 101  # where in it the currents of the electrodes are read back
READ_STEP, READ_BIAS = 74, 75  # and registers 34 and 35, which make the size of a step
STEP_REGISTERS = {  # step in uA -> what they have to hold (Intan, data sheet of the RHS2116): three numbers and the bias
    0.01: (64, 19, 3, 6), 0.02: (40, 40, 1, 7), 0.05: (64, 40, 0, 7), 0.1: (30, 20, 0, 7), 0.2: (25, 10, 0, 8), 0.5: (101, 3, 0, 9), 1: (98, 1, 0, 10),
    2: (94, 0, 0, 11), 5: (38, 0, 0, 14), 10: (15, 0, 0, 15)}
TRIGGERS = 8  # that a program can switch
END_S = 0.005  # for the last command to the headstage, that ends the current


class Xdaq(CountedBoard):
    driver, title = "xdaq", "XDAQ"
    note = "Which electrodes are recorded, and under which names, is chosen on the page Channels: 1-7 is electrode 7 of the headstage at port 1."
    digital, can_measure, can_stimulate = 16, True, True
    stream = "XDAQ"
    opens_s = 300  # the maker: "can take a few minutes", if it was used last with headstages that only record

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.xdaq = None
        self._receiving = None
        self._blocks: queue.SimpleQueue = queue.SimpleQueue()  # from the thread of pyxdaq
        self._wrong: RuntimeError | None = None  # what comes with the next read()
        self.found: dict[str, int] = {}  # port: electrodes
        self._places: dict = {}  # (port, which chip there): (its column in the data, its number for the registers)
        self._sites: list[list[tuple]] = []  # of each one that is loaded: (column of the chip, number of the chip, electrode there)

    # ------------------------------------------------------------------ opening
    def open(self) -> str:
        from pyxdaq.constants import SampleRate
        from pyxdaq.xdaq import get_XDAQ
        self.no_lfp()
        rates = {r.rate: r for r in SampleRate}
        if self.rate not in rates:
            raise RuntimeError(f"The XDAQ cannot take {self.rate:g} samples per second. It can: {', '.join(map(str, rates))}.")
        try:
            self.xdaq = get_XDAQ(rhs=True)  # opens it, finds the headstages, calibrates
        except IndexError as error:
            raise RuntimeError("No XDAQ is connected, or another program uses it.") from error
        self._triggers_off()  # a program that was killed during a train has left them on
        self._rate = rates[self.rate]
        self._find()
        self._filters()
        info = self.xdaq.dev.info
        words = [str(info[k]) for k in ("XDAQ Model", "Serial Number") if info.get(k)]
        self.label = " ".join(words if words and self.title in words[0] else [self.title, *words])
        self.check_identity(self.label)
        return self.label

    def _find(self) -> None:
        streams, places = self.xdaq.enabled_streams, self._places
        for port in self.xdaq.ports:
            here = [s for s in port if s.available]
            if here:
                self.found[str(port.portNumber + 1)] = CHIP * len(here)
            for k, s in enumerate(port):
                if s.available:
                    places[str(port.portNumber + 1), k] = streams.index(s), s.sid
        there = ", ".join(f"port {p} with {n} electrodes" for p, n in self.found.items()) or "none"
        self._columns = []
        for kind, port, number in self.inputs:
            if kind == "adc":
                self._columns.append(number - 1)
                continue
            column, _, electrode = self._place(port, number, there)
            self._columns.append((column, electrode))

    def _place(self, port: str, number: int, there: str = "") -> tuple[int, int, int]:
        """(column of its chip in the data, number of the chip, electrode there)"""
        chip = port, (number - 1) // CHIP
        if chip not in self._places:
            raise RuntimeError(f"There is no electrode {port}-{number}. " + (f"Headstages for stimulation and recording found: {there}." if there else ""))
        return *self._places[chip], (number - 1) % CHIP

    def _chip(self):
        """The registers of a headstage with the filters that are set, all currents 0."""
        e = self.cfg["electrodes"]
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
        chip.set_lower_bandwidth_a(1000)  # while the amplifiers settle, as pyxdaq has it
        return chip

    def _filters(self) -> None:
        """As XDAQ.update_sample_rate(), and the filter after the numbers are made. Sets all currents to 0."""
        self.xdaq.set_sample_rate(self._rate)
        chip, e = self._chip(), self.cfg["electrodes"]
        chip.upload_commands(self.xdaq, upper_bandwidth=float(e["high_hz"]), lower_bandwidth=float(e["low_hz"]))

    def about(self) -> dict:
        return {"headstages": [f"{p}: {n} electrodes" for p, n in self.found.items()], "low_hz": self.band[0], "high_hz": self.band[1],
                "dsp_hz": self.dsp}

    def per_bit(self, channel) -> float:
        kind = self.inputs[[c["name"] for c in self.cfg["channels"]].index(channel["name"])][0]
        if channel["units"] != UNITS[kind]:
            raise RuntimeError(f"Channel {channel['name']}: the units of {channel['input']} are {UNITS[kind]}.")
        return BIT[kind]

    def impedances(self, hz: float) -> tuple[dict, list]:
        """As XDAQ.measure_impedance() of pyxdaq, which only looks at the electrode with the current. The others tell the shunts."""
        from pyxdaq.impedance import Frequency, calculate_impedance
        test, rate = Frequency(float(hz)), self.rate
        try:
            seen = self.xdaq.send_ztest_signals(test, progress=False)  # [scale, electrode with the current, chip, electrode, sample]
        finally:
            self._filters()  # it sets its own
        hz, n, last = test.get_actual(rate), seen.shape[1], seen.shape[-1]
        own = np.stack([seen[:, e, :, e] for e in range(n)], axis=2)  # [scale, chip, electrode, sample]
        size, phase = (x.reshape(-1, n) for x in calculate_impedance(own.reshape(len(own), -1, last), rate, rhs=True, frequency=hz))
        volts = (seen.astype(float) - 32768) @ (np.exp(-2j * np.pi * hz / rate * np.arange(last)) * 2 / last * BIT["amp"])
        found, chips = {}, {}  # column of the chip: {electrode there: its input}
        for c, (kind, _, _), at in zip(self.cfg["channels"], self.inputs, self._columns):
            if kind == "amp" and np.isfinite(size[at]):
                found[c["input"]] = float(size[at]), float(phase[at])
                chips.setdefault(at[0], {})[at[1]] = c["input"]
        return found, [pair for chip, here in chips.items()
                       for pair in shunts(volts[:, list(here), chip][:, :, list(here)].transpose(0, 2, 1), hz, list(here.values()))]

    # ------------------------------------------------------------------ samples
    def start(self) -> None:
        self._blocks = blocks = queue.SimpleQueue()
        self._wrong = None
        self._triggers_off()
        self.xdaq.flush()
        self.sends = at_once(self.cfg, self.rate, bool(self._sites))
        size = self.sends * self.xdaq.sample_size_in_bytes()
        receiving = self.xdaq.start_receiving_samples([lambda s: blocks.put(s)], on_error=blocks.put, chunk_size=size)
        receiving.__enter__()
        self._receiving = receiving
        try:
            self.xdaq.start(continuous=True)
        except Exception:
            self.stop()
            raise
        self.begin(first=None)

    def read(self) -> np.ndarray:
        wrong, self._wrong = self._wrong, None
        if wrong is not None:
            raise wrong
        blocks, marks = [], []
        n = self.due(self.now() - self._taken)
        while n > 0:  # what the XDAQ sends at once may be less than a block
            try:
                blocks.append(self._next_ones())
            except RuntimeError as error:
                if not blocks:
                    raise
                self._wrong = error  # first what has come
                break
            marks.append((self.current, self.weak))
            n -= len(blocks[-1])
        if len(blocks) == 1:
            return blocks[0]
        if self._sites:
            self.current, self.weak = (np.concatenate(m) for m in zip(*marks))
        return np.concatenate(blocks)

    def _next_ones(self) -> np.ndarray:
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
        at = s.sample_index.astype(np.int64)
        if not self._sites:
            self.current = self.weak = None
            return self.in_order(at, out)
        out = self.in_order(at, np.concatenate([out, self._marks(s.stim[:, 0]), self._marks(s.aux[:, 2, :, 0])], axis=1))
        self.current, self.weak = out[:, -2], out[:, -1]
        return out[:, :-2]

    # ------------------------------------------------------------------ stimulation
    def _marks(self, chips: np.ndarray) -> np.ndarray:
        """chips: one bit for each electrode [samples x chips]. Returns one bit for each site [samples x 1], for either of its electrodes."""
        out = np.zeros((len(chips), 1), np.int16)
        for k, electrodes in enumerate(self._sites):
            for column, _, electrode in electrodes:
                out[:, 0] |= (chips[:, column] >> electrode & 1).astype(np.int16) << k
        return out

    def load(self, programs) -> None:
        from pyxdaq.constants import StimRegister
        self._triggers_off()
        write = self.xdaq.stim.program_reg
        for _, chip, electrode in sum(self._sites, []):
            for r, value in OFF.items():
                write(chip, electrode, StimRegister(r), value)
        before, self._sites = {c[:2] for s in self._sites for c in s}, []
        sites, currents = [], {c: {} for c in before}  # chip: {electrode: steps}
        steps = {}
        for k, p in enumerate(programs):
            sites.append([])
            for name, reverse in ((p.electrode, False), (p.back, True)):
                if not name:
                    continue
                _, port, number = input_of({"name": name, "input": name})
                column, chip, electrode = self._place(port, number)
                currents.setdefault((column, chip), {})[electrode] = round(p.current_ua / p.step_ua)
                steps[column, chip] = p.step_ua
                for r, value in registers(p, k, reverse).items():
                    write(chip, electrode, StimRegister(r), value)
                sites[-1].append((column, chip, electrode))
        for (column, chip), numbers in currents.items():
            self._set_currents(chip, numbers, steps.get((column, chip)))
        if currents:
            self._check_currents({column: numbers for (column, _), numbers in currents.items()}, {column: step for (column, _), step in steps.items()})
        self._sites = sites

    def _set_currents(self, number: int, numbers: dict[int, int], step_ua: float | None) -> None:
        """Into one chip. All its other electrodes get 0."""
        from pyxdaq.constants import StimStepSize
        x, chip = self.xdaq, self._chip()
        if step_ua is not None:
            chip.setStimStepSize(next(s for s in StimStepSize if abs(s.nA - 1000 * step_ua) < 0.5))
        for electrode, n in numbers.items():
            for way in ("negative", "positive"):
                chip.controller.set(f"{way}CurrentMagnitude{electrode}", n)
        x.enable_auxcmd_on_stream(number)
        try:
            self._run_list(chip.createCommandListRegisterConfig(update_stim=True, readonly=False))
        finally:
            x.enable_auxcmd_on_stream("all")

    def _check_currents(self, wanted: dict[int, dict[int, int]], step_ua: dict[int, float]) -> None:
        """Are they in every chip as they should be, and 0 in all the others? wanted: column of a chip: {electrode: steps}. step_ua: of the chips that give current.
        A wrong size of the step would be another current, up to 1000 times as much."""
        back = self._run_list(self._chip().createCommandListRegisterConfig(update_stim=False, readonly=True))
        for column in range(back.shape[1]):
            steps = [wanted.get(column, {}).get(e, 0) for e in range(CHIP)]
            for at in (READ_NEGATIVE, READ_POSITIVE):
                if (back[at:at + CHIP, column] & 0xFF).tolist() != steps:
                    raise RuntimeError("The headstage has not taken the currents.")
            if column in step_ua:
                one, two, three, bias = next(v for k, v in STEP_REGISTERS.items() if abs(k / step_ua[column] - 1) < 1e-6)
                if (int(back[READ_STEP, column]), int(back[READ_BIAS, column])) != (one | two << 7 | three << 13, bias | bias << 4):
                    raise RuntimeError("The headstage has not taken the size of the steps of the current.")

    def _run_list(self, commands) -> np.ndarray:
        """Send these commands once to the chips. Returns the lower 16 bits of each answer [commands x chips]."""
        self.xdaq.stim.disable()  # otherwise the headstage gets the commands of the stimulator, and not this list
        self.xdaq.upload_auxcmd(commands, 0, 0)
        self.xdaq.set_auxcmd_length(0, 0, len(commands) - 1)
        return self.xdaq.acquire_samples(LIST).aux[:, 0, :, 0]

    def switch(self, site, on) -> None:
        self.xdaq.stim.trigger(site, on)

    def _triggers_off(self) -> None:
        for k in range(TRIGGERS):
            self.xdaq.stim.trigger(k, False)
        self.xdaq.resetSequencers()

    def halt(self) -> None:
        self._triggers_off()

    # ------------------------------------------------------------------ end
    def stop(self) -> None:
        receiving, self._receiving = self._receiving, None
        if receiving is None:
            return
        self.ended()
        try:
            if self._sites:  # as long as the stimulator still sends its commands: they end the current
                self.halt()
                time.sleep(END_S)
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
