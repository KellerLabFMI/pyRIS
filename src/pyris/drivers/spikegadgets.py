"""SpikeGadgets: what the Main Control Unit (MCU) is told and what it answers, in bytes. No connection here: that is in electrodes/spikegadgets.py (Ethernet) and
electrodes/spikegadgets_usb.py.

Follows Trodes 2.8.5 (bitbucket.org/mkarlsso/trodes; common.h, hardwaresettings.h, abstractTrodesSource.cpp, trodesglobaltypes.cpp, configuration.cpp;
GPL-3.0 or later, Copyright (C) 2012 Mattias Karlsson), written new in Python.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

import numpy as np

from ..engine.ephys.electrical import MOST_STEPS, STEPS_UA, Program

START, STOP, START_ECU, HEADSTAGE, CONTROLLER = 0x61, 0x62, 0x64, 0x81, 0x83  # commands; the last two are also the first byte of the answers
IMPEDANCE = 0xB0
PATTERN, CLEAR, RUN_GROUP, STOP_SLOT, STIM_SETTINGS, STIM_ACTION = 0x85, 0x86, 0x88, 0x89, 0x8C, 0x8D
PROBE_1, PROBE_2, PROBE_2_INFO = 0xC8, 0xCE, 0xCD  # how the probe at a place of the headstage is set; which one is there. The answers begin with the same byte
SLOTS = 256  # memories for a pattern
GROUP = 32  # electrodes
INTAN = ((300, 310), (400, 410), (1200, 1210), (1500, 1510), (2300, 2310), (3100, 3110), (3500, 3510))  # types of headstages with these chips
STIMULATES = ((303, 310),)  # Stimulation Headstage Combiner Unit
NEUROPIXELS_1, NEUROPIXELS_2 = ((1800, 1810), (3900, 3910)), ((4400, 4410),)
BARE_CHIPS = ((3800, 3810), (4000, 4010), (4100, 4110), (4200, 4210), (4300, 4310))  # Pixie384, Kodama: the chip of a probe 1.0, with other electrodes at its channels
DOCKS = (1700, 1799)  # control units that only read out loggers
# Motion sensors: (bit in the first of their bytes, bit of the headstage that says it is on, units for 1). They take turns
SENSORS = {"acc": (3, 0, 2 / 32767), "gyro": (2, 1, 2000 / 32767), "mag": (1, 2, 1.0)}
SENSOR_BYTES = 8
GAINS = (50, 125, 250, 500, 1000, 1500, 2000, 3000)  # of a probe 1.0, by the number that the headstage tells
PROBE_CHANNELS, PLACES = 384, 3


def within(number: int, ranges) -> bool:
    return any(a <= number <= b for a, b in ranges)


def column(number: int, electrodes: int) -> int:
    """Where electrode `number` (from 1) is among those of a packet."""
    group, k = divmod(number - 1, GROUP)
    return k * (electrodes // GROUP) + group


@dataclass(frozen=True)
class Headstage:
    type: int
    serial: int
    version: str
    electrodes: int
    rate: int
    settles: bool  # connects the electrodes to ground by itself when many are at the end of their range
    sensors: int  # those that are on, one bit each: SENSORS
    measures: bool  # impedances

    @classmethod
    def of(cls, answer: bytes) -> Headstage:
        kind, serial, minor, major, electrodes = struct.unpack_from("<HHBBH", answer, 1)
        return cls(kind, serial, f"{major}.{minor}", electrodes, struct.unpack_from("<H", answer, 20)[0], bool(answer[11] & 1), answer[18] & 7,
                   bool(answer[23] & 1 << 5))

    @property
    def generation(self) -> int:
        """Of the Neuropixels probes at it, 0 if it is one with Intan chips."""
        return 1 if within(self.type, NEUROPIXELS_1 + BARE_CHIPS) else 2 if within(self.type, NEUROPIXELS_2) else 0

    @property
    def bare(self) -> bool:
        """The chip of a probe without its shank: electrodes of any kind are at its channels, and it has no sites to choose."""
        return within(self.type, BARE_CHIPS)


@dataclass(frozen=True)
class Controller:
    model: int
    serial: int
    version: str
    ecu: bool
    packet: int  # bytes, without those of the ECU

    @classmethod
    def of(cls, answer: bytes) -> Controller:
        model, serial, minor, major, packet = struct.unpack_from("<HHBBH", answer, 1)
        return cls(model, serial, f"{major}.{minor}", bool(answer[11] & 1), packet)


# ------------------------------------------------------------------ Neuropixels probes
@dataclass(frozen=True)
class Probe:
    """One probe as Trodes has set it."""
    generation: int
    serial: int  # 0: not told
    shanks: int
    ap_gain: int
    lfp_gain: int
    sites: tuple  # of each channel, counted from 0 at the tip. Empty: not told

    @classmethod
    def of(cls, answer: bytes, generation: int) -> Probe | None:
        """None: there is no probe at this place, or it is switched off."""
        if generation == 2:
            if not any(answer[1:9]) or answer[1] & 4:
                return None
            return cls(2, 0, 4 if answer[1] & 8 else 1, 100, 100, ())
        serial, = struct.unpack_from("<Q", answer, 1)
        if not serial or answer[10] & 4:
            return None
        on = np.flatnonzero(np.unpackbits(np.frombuffer(answer, np.uint8, 120, 12), bitorder="little"))
        sites = [-1] * PROBE_CHANNELS
        for site in on.tolist():
            sites[site % PROBE_CHANNELS] = site
        return cls(1, serial, 1, GAINS[answer[11] & 7], GAINS[answer[11] >> 3 & 7], tuple(sites))

    def per_bit(self, lfp: bool) -> float:
        """uV for 1."""
        return 1000 / (self.lfp_gain if lfp else self.ap_gain) * 600 / 32767


def probe_column(probe: int, channel: int, probes: int, generation: int) -> int:
    """Where a channel of a probe is among the samples of a packet, all from 0. The converters of the probe take their first channels, then their second ones and
    so on; with several probes those of each come in turn."""
    converters, group = (32, 24) if generation == 1 else (24, 32)
    of_pair, k = divmod(channel, group)
    converter, turn = 2 * of_pair + k % 2, k // 2
    return (turn * probes + probe) * converters + converter


# ------------------------------------------------------------------ current through electrodes
def summed(*parts: bytes) -> bytes:
    """A command with its check sum."""
    whole = b"".join(parts)
    return whole + bytes([sum(whole) & 0xFF])


def action(enable: bool = False, abort: bool = False, reset: bool = False) -> bytes:
    """Patterns are written while the stimulator is off, and run while it is on."""
    return summed(struct.pack("<BH", STIM_ACTION, reset << 1 | abort << 2 | enable << 3))


def common_step(programs: list[Program]) -> float:
    """The step of the current in uA, one for all electrodes of the unit, the finest that gives all of these currents exactly."""
    for step in STEPS_UA:
        if all(p.current_ua / step <= MOST_STEPS + 1e-6 and abs(p.current_ua / step - round(p.current_ua / step)) < 1e-6 for p in programs):
            return step
    raise RuntimeError("These currents cannot be given together: all electrodes of a SpikeGadgets unit have the same step of the current, and there are "
                       f"{MOST_STEPS} steps. Choose currents that are nearer to each other.")


def stim_settings(step_ua: float) -> bytes:
    """Fast settling of the amplifiers, a switch for the charge that is left, as Trodes has them by itself."""
    return summed(struct.pack("<BH", STIM_SETTINGS, 1 << 2 | 1 << 3 | STEPS_UA.index(step_ua) << 4))


def pattern(p: Program, slot: int, step_ua: float, electrode: int, back: int | None) -> bytes:
    """One train. electrode, back: their numbers from 0. Slot and group have the same number, from 1.

    The unit plays a train of equal pulses and ends it by itself. It cannot repeat a burst."""
    pulses = p.pulses * p.runs
    if p.runs > 1 and p.length != p.pulses * p.period:
        raise RuntimeError(f"{p.name}: a SpikeGadgets unit gives trains of equal pulses. More than one burst in a train is not possible.")
    if back is None:
        if p.first != "negative":
            raise RuntimeError(f"{p.name}: against the ground, a SpikeGadgets unit always begins with the negative phase.")
        back = electrode  # as the maker has it for one electrode alone
    cathode, anode = (electrode, back) if p.first == "negative" else (back, electrode)
    never, stop, amount = 0xFFFF, p.width, round(p.current_ua / step_ua)
    recovery = (stop + 1, stop + 1 + p.recovery) if p.recovery else (never, never)
    end = (recovery[1] if p.recovery else stop) + 1
    period = p.period if pulses > 1 else end
    if not 1 <= pulses <= never or max(end, period) >= never:
        raise RuntimeError(f"{p.name}: the SpikeGadgets unit cannot count so far.")
    marks = (never, never, 0, p.phase, p.phase + p.gap, stop, period, *recovery, never, never, end)  # settling: not, as with the XDAQ
    return summed(struct.pack("<BBBHB12HHHBB", PATTERN, slot, slot | 0x80, pulses - 1, 1, *marks, cathode, anode, amount, amount))
