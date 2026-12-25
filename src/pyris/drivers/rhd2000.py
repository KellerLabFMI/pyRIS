"""The registers of the RHD2000 amplifier chips of Intan in a headstage, and the lists of commands that a Rhythm board sends them.

A chip is only told numbers: which resistors make its band, how it settles, which amplifiers are on. The numbers here are those that Open Ephys
sends for the same settings (compared for the settings of the lab and others, tests/test_openephys_board.py), so recordings stay as they were.

Follows rhd2000registers.cpp of the Rhythm API of Intan Technologies, as changed in the plugin rhythm-oni-plugin of Open Ephys, and for the impedances
its ImpedanceMeter.cpp (GPL-3.0 or later, Copyright (C) 2016 Open Ephys). Written new in Python and shortened. shunts() is pyRIS's own. The notice of the
first one:

  Copyright (c) 2013-2014 Intan Technologies LLC
  This software is provided 'as-is', without any express or implied warranty. In no event will the authors be held liable for any damages arising
  from the use of this software. Permission is granted to anyone to use this software for any applications that use Intan Technologies integrated
  circuits, and to alter it and redistribute it freely.
"""

from __future__ import annotations

import cmath
import math

import numpy as np

from ..engine.ephys.device import GROUND

CHIPS = {1: 32, 2: 16, 4: 64}  # chip ID: electrodes. RHD2132, RHD2216, RHD2164
MISO_A = 53  # register 59 of an RHD2164 in its first stream
CALIBRATE = 0x5500
# Impedances: the chip makes a sine, and sends it through one of three small capacitors to the electrode. That is a small current of known size
SCALES = ((0, 0.1e-12), (1, 1e-12), (3, 10e-12))  # (its number in register 5, farad)
SINE_V = 128 * 1.225 / 256  # half the height of the sine
OWN_F = 14e-12  # farad: of the input of the amplifier and its wires in the chip, beside the electrode
BEST_UV = 250.0  # neither lost in the noise nor too large for the amplifier
# Shunts
SHUNTED = 0.5  # of the voltage. More, and the way to the other electrode has less impedance than that electrode. Tissue between two passes on a third
#                at most, and wires to an input without an electrode about a quarter
ALIKE = 0.9  # of the voltage, at all others, too: all are connected, or the ground has no contact
SHORT_OHM, LOW_OHM = 100.0, 5e4  # an electrode has more; beside one with less, the voltage that drops at the ground electrode can matter
CONTACT_F = 300e-12  # farad: an input without an electrode is a smaller capacitor, also some of them together
LEAST_UV = 5.0  # less can be noise


def convert(channel: int) -> int:
    return channel << 8


def read(register: int) -> int:
    return 0xC000 | register << 8


def write(register: int, value: int) -> int:
    if not 0 <= value <= 255:
        raise ValueError(f"register {register} cannot be {value}")
    return 0x8000 | register << 8 | value


def _steps(target: float, base: float, coarse: tuple, fine: tuple) -> tuple[float, int, int]:
    """(resistance, coarse, fine): as many coarse steps as fit below the target, then fine ones. coarse, fine: (ohm, most)."""
    value, counts = base, []
    for (ohm, most), short in ((coarse, coarse[0] - fine[0] / 2), (fine, fine[0] / 2)):
        n = 0
        while n < most and value < target - short:
            value += ohm
            n += 1
        counts.append(n)
    return value, *counts


def _root(a: float, b: float, c: float) -> float:
    return 10 ** ((-b - math.sqrt(b * b - 4 * a * c)) / (2 * a))


class Registers:
    def __init__(self, rate: float):
        self.rate = float(rate)
        # bias currents of the multiplexer and the converter: they have to be quicker, the more samples there are
        self._mux, self._buffer = next((m, b) for most, m, b in (
            (3334, 40, 32), (4001, 40, 16), (5001, 40, 8), (6251, 32, 8), (8001, 26, 8), (10001, 18, 4), (12501, 16, 3), (15001, 7, 3),
            (math.inf, 4, 2)) if self.rate < most)
        self.dsp_on, self._dsp = True, 1
        self.fast_settle = False
        self.test = None  # (number of the scale, electrode from 0): the current for the impedance goes there
        self.set_band(1.0, 10000.0)

    def set_band(self, low: float, high: float) -> tuple[float, float]:
        """In Hz. Returns the nearest that the chip can."""
        return self._set_low(min(low, 1500.0)), self._set_high(min(high, 30000.0))

    def _set_high(self, hz: float) -> float:
        x = math.log10(hz)
        r1, self._h1b, self._h1a = _steps(0.9730 * 10 ** (8.0968 - 1.1892 * x + 0.04767 * x * x), 2200.0, (29400.0, 31), (600.0, 63))
        r2, self._h2b, self._h2a = _steps(1.0191 * 10 ** (8.1009 - 1.0821 * x + 0.03383 * x * x), 8700.0, (38400.0, 31), (763.0, 63))
        return math.sqrt(_root(0.04767, -1.1892, 8.0968 - math.log10(r1 / 0.9730)) * _root(0.03383, -1.0821, 8.1009 - math.log10(r2 / 1.0191)))

    def _set_low(self, hz: float) -> float:
        x = math.log10(hz)
        target = 1.0061 * 10 ** (4.9391 - 1.2088 * x + 0.5698 * x * x + 0.1442 * x ** 3 if hz < 4.0 else 4.7351 - 0.5916 * x + 0.08482 * x * x)
        self._l3 = int(hz < 0.15)
        r, self._l2, self._l1 = _steps(target, 3500.0 + 3000000.0 * self._l3, (12700.0, 63), (175.0, 127))
        r = max(r, 5100.0)
        return _root(0.08482, -0.5916, 4.7351 - math.log10(r / 1.0061)) if r < 30000 else _root(0.3303, -1.2100, 4.9873 - math.log10(r / 1.0061))

    def set_dsp(self, hz: float) -> float:
        """The filter of the chip that takes out the offset. 0: off. Returns the nearest frequency that it can."""
        self.dsp_on = hz > 0
        if not self.dsp_on:
            return 0.0
        can = {n: self.rate * math.log(2.0 ** n / (2.0 ** n - 1)) / (2 * math.pi) for n in range(1, 16)}
        self._dsp = min(can, key=lambda n: abs(math.log10(hz / can[n])))
        return can[self._dsp]

    def values(self) -> dict[int, int]:
        """Register: value. All amplifiers on; the three spare inputs of the chip off, and the current for impedances, too, if there is no test."""
        scale, electrode = self.test or (0, 0)
        return {
            0: 3 << 6 | self.fast_settle << 5 | 1 << 4 | 3 << 2 | 2,
            1: 1 << 6 | self._buffer,
            2: self._mux,
            4: 1 << 7 | self.dsp_on << 4 | self._dsp,
            5: 1 << 6 | scale << 3 | (self.test is not None),
            6: 128,
            7: electrode,
            8: self._h1a, 9: self._h1b, 10: self._h2a, 11: self._h2b,
            12: self._l1, 13: self._l3 << 6 | self._l2,
            **dict.fromkeys(range(14, 22), 255),
        }

    # ------------------------------------------------------------------ lists of 60 commands, which the board sends again and again
    def configuration(self, calibrate: bool = False) -> list[int]:
        """Writes all registers and reads who the chip is."""
        v = self.values()
        return [read(63), read(63), *(write(r, v[r]) for r in (0, 1, 2, 4, 5, *range(7, 18))),
                *(read(r) for r in (63, 62, 61, 60, 59, *range(48, 56), *range(40, 45), *range(18))),
                CALIBRATE if calibrate else read(63), *(write(r, v[r]) for r in range(18, 22)), read(63)]

    @staticmethod
    def sine(period: int) -> list[int]:
        """One period of the sine for the impedances, so many samples long."""
        return [write(6, min(255, math.floor(128 * math.sin(2 * math.pi * k / period) + 128.5))) for k in range(period)]

    @staticmethod
    def _third(k: int) -> int:
        """Register 3 at the command k: the thermometer is on, and its two switches go through their four states."""
        s1, s2 = 3 <= k < 15, 7 <= k < 23
        return s2 << 4 | s1 << 3 | 1 << 2

    def output_low(self) -> list[int]:
        """Holds the digital output of the chip low."""
        return [write(3, self._third(k)) for k in range(60)]

    def temperature(self) -> list[int]:
        """Reads the spare inputs, the thermometer and the supply of the chip."""
        last = {3: write(3, self._third(3)), 7: write(3, self._third(7)), 11: convert(49), 15: write(3, self._third(15)), 19: convert(49),
                23: write(3, self._third(23)), 27: convert(48)}
        return [last.get(k, read(63)) if k % 4 == 3 else convert(32 + k % 4) for k in range(60)]


def best(seen) -> int:
    """Which of the SCALES fits an electrode best. seen: uV at it for each of them."""
    return min(range(len(SCALES)), key=lambda k: abs(math.log(max(abs(seen[k]), 1e-9) / BEST_UV)))


def impedance(seen, period: int, rate: float) -> tuple[float, float]:
    """(ohm, degrees) of an electrode. seen: for each of the SCALES what was measured there, in uV, as a complex number: of the sine that has its zero at the
    first sample. period: samples of one sine."""
    hz = rate / period
    k = best(seen)
    volts, farad = seen[k], SCALES[k][1]
    ampere = 2 * math.pi * hz * SINE_V * farad
    # what was measured is 3 samples old; the size is a little too small if a period has only few samples
    z = cmath.rect(1e-6 * abs(volts) / ampere * (18 * (hz / rate) ** 2 + 1), cmath.phase(volts) + 2 * math.pi * 3 / period)
    z = z / (1 - 2j * math.pi * hz * OWN_F * z)  # without what is beside it
    # found by Intan by trying, for rates below 15 kHz, at which the sine has steps
    z = complex(z.real / (10 * math.exp(-rate / 2500) * math.cos(2 * math.pi * rate / 15000) + 1), z.imag)
    return abs(z), math.degrees(cmath.phase(z))


def shunts(volts: np.ndarray, hz: float, names: list) -> list[tuple]:
    """Electrodes of one chip that are connected with each other, or with the GROUND: [(name, name of the other one, how much of the voltage of one is also
    at the other)]. volts[scale, k, j]: uV at electrode k while j gets the current of this scale, as complex numbers.

    The other electrodes show something without a shunt, too: the current leaves the tissue through the ground electrode, and the voltage that drops
    there is common to all in the tissue. If the reference is an electrode of its own, inputs without an electrode show it instead. So the voltages are
    compared with that of the tissue, which is taken from the electrodes that differ most from the one with the current."""
    n = len(names)
    scales = [best(volts[:, j, j]) for j in range(n)]
    v = np.array([volts[s, :, j] for j, s in enumerate(scales)]).T  # [k, j]
    own, current = np.abs(v.diagonal()), 2 * math.pi * hz * SINE_V * np.array([farad for _, farad in SCALES])
    ohm = 1e-6 * own / current[scales]
    short, low = 1e-6 * np.abs(volts[-1].diagonal()) < SHORT_OHM * current[-1], ohm < LOW_OHM  # with less current there is only noise at a short one
    contact = ~short & (2 * math.pi * hz * CONTACT_F * ohm < 1)
    tissue, share = np.zeros(n, complex), np.zeros((n, n))
    for j in np.flatnonzero(low & ~short):
        others = sorted((k for k in np.flatnonzero(contact) if k != j), key=lambda k: abs(v[j, j] - v[k, j]))
        if others:
            tissue[j] = v[others[-1 - len(others) // 8], j]  # with many of them not the last one, which may not be in the tissue
    differs = np.abs(v.diagonal() - tissue)
    if 2 * np.count_nonzero((differs < (1 - ALIKE) * own) & ~short) > np.count_nonzero(low & ~short):
        tissue[:], differs = 0.0, own  # all show the same
    for j in np.flatnonzero(~short & (differs > LEAST_UV)):
        part = (v[:, j] - tissue[j]) / (v[j, j] - tissue[j])
        share[:, j] = np.where(abs(1 - part) < 1, part.real, 0.0)  # farther away than the tissue is no shunt
    share = np.minimum(np.maximum(share, share.T), 1.0)
    return [(names[j], GROUND, 1.0) for j in np.flatnonzero(short)] + [
        (names[a], names[b], round(float(share[a, b]), 3)) for a in range(n) for b in range(a + 1, n) if share[a, b] > SHUNTED]
