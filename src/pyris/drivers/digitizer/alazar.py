"""AlazarTech digitizers (ATS cards with PCI Express) for the detectors of a two-photon microscope with a resonant mirror.

The card only takes samples. The line clock, which the FPGA program makes in the other setups, comes from a counter of the scanner's NI board: with
every pulse of the resonant scanner it gives two ticks, half a period apart. They move the y galvo (scanner.line_clock_in), and a cable takes them to
the trigger input of the card. The first tick starts a record that holds both lines of the period; the card ignores the second one, because it is still
busy. The pixels are cut out of the record here, so the line offset can be changed while it runs. The counter starts when the card is armed, therefore
the first record and the first sample of the galvo belong together.

There is one buffer per frame (alazar_card.py). After a lost trigger the image would stand a line pair too low. So the driver refuses to start if a record, and the time
that the card needs after it (alazar.rearm_samples, in its data sheet), do not fit into the period.

The numbers of the pixels: 32767 is digitizer.input_range_v, whatever the resolution of the card.

Written from the ATS-SDK Guide of AlazarTech. Not tried on a card. CHECK on the first setup:
  - the edge and the level of the trigger, with an oscilloscope at the cable: one record per period, none lost in a long recording (a slide that
    does not move has to stay at the same line from the first frame to the last)
  - which line of the image is the first one, and that the galvo moves with it (scanner.line_clock_in is the counter's own output)
  - the layout of two channels in a buffer: a signal on one input only has to be in one channel only
  - the sign (digitizer.polarity), and that the end of digitizer.input_range_v is not reached
  - the pulses of the opto laser in the turn-round: the second tick comes 0.5 % of a period early
"""

import math

import numpy as np

from ...engine.device import Need, Wire
from ...engine.twophoton.devices import do_all, turn_lines
from ...engine.twophoton.scan import RESONANT, make_plan
from ..alazar_card import INPUTS, INPUTS_FIT, LEAST, REARM, STEP, AlazarCard
from ..scanner.ni_resonant import ticks

SPACING = 0.495  # of a period, between the two ticks: the counter has to be ready again before the next pulse


def _line_fits(cfg) -> tuple[int, int]:
    """(samples of a line, those that fit into half a period of the scanner) with the settings as they are."""
    d, plan = cfg["digitizer"], make_plan(cfg)
    return plan.full[0] * int(d["samples_per_pixel"]), math.floor(float(d["sample_rate_mhz"]) * 1e6 / plan.line_rate_hz)


class Alazar(AlazarCard):
    driver, title = "alazar", "AlazarTech digitizer"
    needs = (INPUTS_FIT,
             Need(lambda cfg: "Fewer samples for a pixel, or a higher rate: a line takes {:,} samples and only {:,} fit into half a period of the scanner. Both are entered with the "
                              "lines.".format(*_line_fits(cfg)),
                  lambda cfg, beside: _line_fits(cfg)[0] <= _line_fits(cfg)[1], applies=lambda cfg: cfg["scan"]["mirrors"] == RESONANT))
    wiring = (
        *INPUTS,
        Wire("digitizer.sample_rate_mhz", "Samples of each input (MS/s)", "number", start=True, hint="With an external clock: its frequency"),
        Wire("digitizer.samples_per_pixel", "Samples of a pixel, which are averaged", "number", start=True, hint="More give less noise, as long as a line fits into half a period of the scanner"),
        Wire("digitizer.start_delay", "Start delay (samples)", "number", start=True, hint="Brings the two scan directions in line"),
        REARM,
        Wire("alazar.sync_in", "Pulse of the resonant scanner, on its NI board", "terminal", full=True, hint="One per period"),
        Wire("alazar.counter", "Counter that makes the line clock", "counter",
             hint="Its output, for example PFI12 of ctr0, goes to the trigger input of the card. The line pulse of the scanner is then /Dev1/Ctr0InternalOutput"),
        Wire("alazar.delay_counter", "A second counter, to delay the line clock", "counter", needed=False,
             hint="Only if the pulse does not come where the mirror turns round"),
    )

    def __init__(self, cfg, world=None):
        super().__init__(cfg, world)
        self.plan, self.tasks, self.period_s = None, [], None

    def _entered(self):
        self.need(self.cfg["scanner"], "scanner", "line_clock_in")
        self.need(self.d, "digitizer", "sample_rate_mhz", "samples_per_pixel")
        self.need(self.a, "alazar", "sync_in", "counter")
        own = f"/{self.device}/{str(self.a['counter']).capitalize()}InternalOutput"
        if str(self.cfg["scanner"]["line_clock_in"]).lower() != own.lower():  # else the beam could stand on one line while images come
            raise RuntimeError(f"scanner.line_clock_in has to be {own}: the line clock of this digitizer comes from that counter.")
        if float(self.a["delay_us"]) and not self.a["delay_counter"]:
            raise RuntimeError("not entered in the rig file: alazar.delay_counter, the second counter that alazar.delay_us needs")

    # ------------------------------------------------------------------ the line clock
    def _measure(self):
        """Seconds of a period of the resonant scanner, which swings already. A wrong terminal is found here."""
        import nidaqmx
        from nidaqmx.constants import AcquisitionType
        nominal = 1 / float(self.cfg["scan"]["resonance_hz"])
        with nidaqmx.Task() as t:
            c = t.ci_channels.add_ci_period_chan(f"{self.device}/{self.a['counter']}", min_val=nominal / 2, max_val=nominal * 2)
            c.ci_period_term = str(self.a["sync_in"])
            t.timing.cfg_implicit_timing(sample_mode=AcquisitionType.FINITE, samps_per_chan=200)
            try:
                period = float(np.median(t.read(number_of_samples_per_channel=200, timeout=2.0)))
            except nidaqmx.errors.DaqError as error:
                raise RuntimeError(f"no pulses of the resonant scanner at {self.a['sync_in']} (alazar.sync_in): {error}") from error
        if abs(period / nominal - 1) > 0.05:
            raise RuntimeError(f"{self.a['sync_in']} gives {1 / period:.0f} pulses per second instead of {1 / nominal:.0f}, one per period of the "
                               "resonant scanner (alazar.sync_in).")
        return period

    def _clock(self):
        """Two ticks per period, from the next pulse on."""
        source, delay, counter = str(self.a["sync_in"]), float(self.a["delay_us"]) * 1e-6, f"{self.device}/{self.a['counter']}"
        if delay:
            source = f"/{self.device}/{str(self.a['delay_counter']).capitalize()}InternalOutput"
        ticks(self.tasks, counter, 200e-9, SPACING * self.period_s, 2, source)
        if delay:  # last: the other one is ready by then
            ticks(self.tasks, f"{self.device}/{self.a['delay_counter']}", delay, 400e-9, 1, str(self.a["sync_in"]))

    # ------------------------------------------------------------------ a scan
    def start(self, plan):
        self.stop()
        if plan.channels not in (1, 2, 4):
            raise RuntimeError(f"The card records 1, 2 or 4 channels together, not {plan.channels}.")
        if plan.swept_lines % 2:
            raise RuntimeError("This digitizer needs an even number of lines: each record holds two of them.")
        self.period_s = self._measure()
        delay = float(self.a["delay_us"]) * 1e-6
        if not 0 <= delay <= 0.95 * self.period_s:
            raise RuntimeError(f"alazar.delay_us has to be less than one period of the scanner, {self.period_s * 1e6:.1f} µs.")
        rate = self._rate()
        self.plan, self.n = None, 0
        self.per_pixel = int(self.d["samples_per_pixel"])
        self.half = round(self.period_s / 2 * rate)
        line = plan.full[0] * self.per_pixel
        room = math.floor(self.period_s * rate * 0.995) - int(self.a["rearm_samples"])  # the scanner is not perfectly steady
        needed = int(self.d["start_delay"]) + self.line_offset + self.half + line
        if line > self.half:
            raise RuntimeError(f"A line of {plan.full[0]} pixels with {self.per_pixel} samples each is longer than half a period of the scanner. "
                               "Take fewer samples for a pixel (digitizer.samples_per_pixel).")
        self.length = max(LEAST, min(math.ceil((needed + line // 20) / STEP), room // STEP) * STEP)  # and something for the line offset
        if needed > self.length or self.length > room:
            raise RuntimeError(f"Both lines of a period take {needed} samples from the trigger on, but the card has only {max(0, room // STEP * STEP)} until it has to be "
                               "ready for the next trigger. The pulse has to come when the mirror turns round: enter alazar.delay_us with a second counter, "
                               "and a smaller start delay; or take fewer samples for a pixel.")
        self.plan = plan
        self.records = plan.swept_lines // 2
        self._begin(plan, self.records, self.length, plan.scan_rate_hz)
        self._clock()  # last: now the galvo and the card begin with the same tick

    def _begins(self, late):
        """Where the lines of both directions begin in a record. The way back meets the other edge of the region first."""
        x0, _, w, _ = self.plan.roi
        return late + x0 * self.per_pixel, late + self.half + (self.plan.full[0] - x0 - w) * self.per_pixel

    def set_line_offset(self, samples):
        """Also while it runs: from the next frame on."""
        late = int(self.d["start_delay"]) + int(samples)
        if late < 0 or (self.plan is not None and late + self.half + self.plan.full[0] * self.per_pixel > self.length):
            raise ValueError("The phase offset has to leave both lines inside the time that the card records.")
        super().set_line_offset(samples)

    def read(self, timeout_s):
        buffer = self._next(timeout_s)
        if buffer is None:
            return None
        frame = self._pixels(buffer)
        self._post(buffer)
        i, self.n = self.n, self.n + 1
        return i, turn_lines(frame)

    def _pixels(self, buffer):
        c, w, per = self.plan.channels, self.plan.roi[2], self.per_pixel
        out = np.empty((c, 2 * self.records, w), np.int16)
        middle, more = (32768, 1) if self.wide else (128, 256)
        factor = np.float32(int(self.d["polarity"]) * more / per)
        for way, begin in enumerate(self._begins(int(self.d["start_delay"]) + self.line_offset)):
            for k in range(c):
                x = self._of_channel(buffer, k)[:, begin:begin + w * per].reshape(self.records, w, per)
                total = x[..., 0].astype(np.int32)
                for i in range(1, per):
                    total += x[..., i]
                out[k, way::2] = np.clip(np.rint((total - middle * per) * factor), -32768, 32767)
        return out

    def _end_clock(self):
        while self.tasks:
            self.tasks.pop().close()

    def stop(self):
        do_all(self._end_clock, self._abort)
