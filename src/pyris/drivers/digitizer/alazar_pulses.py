"""AlazarTech digitizers for lasers with few pulses, as for three photons, with two galvos: one number for each pulse of the laser, out of many samples.

The NI board of the galvos makes a tick of each pulse of the laser (ni_laser_clock.py). The galvos move on these ticks, and a cable takes them to the trigger input of the
card, so record n belongs to position n of the mirrors, from the first tick on. Here, unlike with one sample of an NI board, the amplifier does not have to stretch
the light of a pulse, and what the detector gives without light is taken away pulse by pulse:

  number = mean of the samples in the time with the light (alazar.signal_from_ns, signal_ns)  -  mean of those just before it (alazar.background_ns)

The numbers become pixels as those of an NI board (samples.py). 32767 is digitizer.input_range_v. If a sample in the time with the light is at the end of the range,
the pulse counts as the whole range: its mean would be too low, and nobody would see it.

A record has at least 256 samples (data sheet of the ATS9371; the others are taken to be alike), and the card needs some time after it. So its rate has to be high
enough for the pulses: with 256 samples until it is ready again, 1 GS/s are enough for 1 MHz, and 500 MS/s for 0.9 MHz.

Written from the ATS-SDK Guide of AlazarTech. Not tried on a card. CHECK on the first setup, besides what alazar.py lists:
  - on an oscilloscope: the tick at the trigger input, and the light of a pulse after it. The light must not come before the tick: else raise digitizer.clock_delay_us
    until the tick comes just before the next pulse
  - the counter makes its ticks in steps of 10 ns, so the light moves by that much in the records. The time with the light has to be longer by 20 ns
  - record a slide that does not move, for long: a trigger that is lost moves the image sideways by one pulse, and the card does not say so
"""

import math
import time

import numpy as np

from ...engine.device import Need, Wire
from ...engine.twophoton.scan import GALVOS, by_laser
from .. import ni_laser_clock
from ..alazar_card import INPUTS, INPUTS_FIT, LEAST, REARM, STEP, AlazarCard
from ..samples import Samples

BUFFER_S, MOST_BYTES = 0.02, 1 << 24  # of one buffer: soon enough for the screen, and not too large for the card
BLOCK = 512  # records that are taken together: they stay in the cache of the processor
SPARE_NS = 20  # by which two ticks can come closer to each other
FASTER = 1.02  # and the pulses can be faster than what was entered


def _window(cfg) -> tuple[float, float, float]:
    """(begin of the background, begin and end of the time with the light) in ns after the trigger."""
    a = cfg["alazar"]
    begin = float(a["signal_from_ns"])
    return begin - float(a["background_ns"]), begin, begin + float(a["signal_ns"])


def _fit(cfg) -> tuple[int, int]:
    """(samples of a record, those that there is time for between two pulses). The card records only whole multiples of STEP."""
    rate = float(cfg["alazar"]["card_rate_mhz"]) * 1e6
    length = max(LEAST, math.ceil(_window(cfg)[2] * 1e-9 * rate / STEP - 1e-9) * STEP)
    between = 1 / (float(cfg["imaging_laser"]["pulse_mhz"]) * 1e6 * FASTER) - SPARE_NS * 1e-9
    return length, math.floor(between * rate) - int(cfg["alazar"]["rearm_samples"] or 0)


def _known(cfg) -> bool:
    return bool(cfg["alazar"]["card_rate_mhz"] and cfg["imaging_laser"]["pulse_mhz"])


class AlazarPulses(Samples, AlazarCard):
    driver, title = "alazar_pulses", "AlazarTech digitizer, for each pulse of the laser"
    mirrors = (GALVOS,)
    reads_pulses = True
    RATE = "alazar.card_rate_mhz"
    note = "A cable takes the output of the first counter of the NI board (PFI12 for ctr0 on most boards) to the trigger input of the card."
    needs = (INPUTS_FIT,
             Need(lambda cfg: "A card with a higher rate, a shorter time with the light, or fewer pulses: a record takes {:,} samples, and between two pulses there is time for {:,}. They are "
                              "entered with the lines.".format(*_fit(cfg)), lambda cfg, beside: _fit(cfg)[0] <= _fit(cfg)[1], applies=_known))
    wiring = (
        *INPUTS,
        Wire("alazar.card_rate_mhz", "Samples of each input (MS/s)", "number", hint="With an external clock: its frequency"),
        REARM,
        Wire("alazar.signal_from_ns", "Light of a pulse: from (ns)", "number", start=True, hint="After the trigger, as an oscilloscope shows it. In small steps until the image is brightest"),
        Wire("alazar.signal_ns", "Light of a pulse: for (ns)", "number", start=True, hint="As long as the signal lasts, and 20 ns more"),
        Wire("alazar.background_ns", "Taken away: the mean of the time before it (ns)", "number", start=True, hint="0: nothing is taken away"),
        *ni_laser_clock.wires("the trigger of the card", "Longer only if the light of a pulse comes before the trigger"),
    )

    def _entered(self):
        if not by_laser(self.cfg):
            raise RuntimeError("this way to read the card needs the pulses of the laser as clock (digitizer.clock: laser)")
        if ni_laser_clock.missing(self.cfg):
            raise RuntimeError(f"not entered in the rig file: {', '.join(ni_laser_clock.missing(self.cfg))}")
        self.need(self.a, "alazar", "card_rate_mhz", "signal_from_ns", "signal_ns", "background_ns")
        begin, light, end = _window(self.cfg)
        if not 0 <= begin <= light < end:
            raise RuntimeError("the time with the light has to begin after the trigger and after the background, and to last (alazar.signal_from_ns, signal_ns, background_ns)")

    def start(self, plan):
        self.stop()
        if plan.channels not in (1, 2, 4):
            raise RuntimeError(f"The card records 1, 2 or 4 channels together, not {plan.channels}.")
        length, room = _fit(self.cfg)
        if length > room:
            raise RuntimeError(f"A record takes {length} samples, and between two pulses of the laser there is time for {max(0, room)}: a trigger would get lost. Take a higher rate of "
                               "the card (alazar.card_rate_mhz), a shorter time with the light, or fewer pulses.")
        rate, pulses = self._rate(), float(self.cfg["imaging_laser"]["pulse_mhz"]) * 1e6
        self.window = [round(ns * 1e-9 * rate) for ns in _window(self.cfg)]
        if self.window[2] - self.window[1] < 1:
            raise RuntimeError("the time with the light is shorter than a sample (alazar.signal_ns)")
        size = length * plan.channels * (2 if self.wide else 1)
        records = max(1, min(round(BUFFER_S * pulses), MOST_BYTES // size, plan.line_px * int(self.d["samples_per_pixel"]) * plan.roi[3]))
        self._prepare(plan, records, np.float32)
        self._begin(plan, records, length, pulses / records)

    def _numbers(self, buffer):
        """[detector, pulse], in steps of 16 bit."""
        before, begin, end = self.window
        sign, middle, more = int(self.d["polarity"]), 32768 if self.wide else 128, 1 if self.wide else 256
        last = ((1 << self.bits) - 1) << ((16 if self.wide else 8) - self.bits) if sign > 0 else 0
        out = np.empty((self.shape[2], self.shape[0]), np.float32)
        every = (buffer.view(np.uint16) if self.wide else buffer).reshape(self.shape) if self.interleaved else None
        for r in range(0, self.shape[0], BLOCK):
            if self.interleaved:  # the detectors take turns in the memory: gone through once for all of them, or it takes most of the time
                near = every[r:r + BLOCK, before:end].copy()
                parts = [near[:, :, int(self.order[k])] for k in range(len(out))]
            else:
                parts = [self._of_channel(buffer, k)[r:r + BLOCK, before:end] for k in range(len(out))]
            for k, part in enumerate(parts):
                part = part.T.copy()  # turned, so that numpy adds up whole rows
                light, dark = part[begin - before:], part[:begin - before]
                v = light.sum(axis=0, dtype=np.uint32) / np.float32(end - begin)
                v -= dark.sum(axis=0, dtype=np.uint32) / np.float32(begin - before) if begin > before else np.float32(middle)
                v[light.max(axis=0) >= last if sign > 0 else light.min(axis=0) <= last] = sign * middle
                out[k, r:r + BLOCK] = v
        out *= np.float32(more)
        return out

    def read(self, timeout_s):
        end = time.monotonic() + timeout_s
        while self._missing() > 0:  # what is here already stays for the next call
            buffer = self._next(max(0.001, end - time.monotonic()))
            if buffer is None:
                return None
            n = self.shape[0]
            self.samples[:, self.filled:self.filled + n] = self._numbers(buffer)
            self._post(buffer)
            self.filled += n
        return self._frame()

    def waiting(self):
        return super().waiting() * self.shape[0] // self.per_frame if self.running else 0

    def stop(self):
        self._abort()
