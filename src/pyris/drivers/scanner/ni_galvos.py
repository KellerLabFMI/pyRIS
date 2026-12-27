"""Two galvos and a piezo on one NI board.

One analog output task plays x, y and piezo, one sample per pixel (scan.pixel_waveforms), and repeats it from the memory of the computer. It
waits for the start of the analog inputs of the same board (drivers/digitizer/ni_analog.py). Both divide the same clock of the board, so
a pixel of the image stays at its place for as long as the scan runs.

With digitizer.clock at laser both get the pulses of the laser as their clock instead (drivers/ni_laser_clock.py). Then there is one sample per pulse here too,
the same one for all pulses of a pixel: a divided clock would begin at a pulse that nobody knows.

Without a resonant mirror the beam stands still on the sample as soon as the task does. So the shutter opens only when samples go out
(moving), closes before the task ends, and a board that reports a problem ends the scan.

Not tried on hardware. CHECK on the first setup, with the laser off or blocked:
- with an oscilloscope at the position outputs of both galvos: do they follow, also in the turns (scan.pixel_us, scan.turn_us)?
- how late they follow (scan.mirror_lag_us, then Line offset in the window)
- that the shutter is closed whenever they stand still
"""

import threading

import numpy as np

from ...engine.device import Wire
from ...engine.twophoton.beam import Waves, modulators, timed
from ...engine.twophoton.devices import do_all
from ...engine.twophoton.scan import GALVOS, by_laser, waveforms
from .. import ni_laser_clock
from ..ni_aim import AimOutput
from ..ni_light import Fed, dark
from .ni_resonant import AIM, GATES, SECOND, NiResonant, PulseOutput, has_head, own_laser


class PixelPulseOutput(PulseOutput):
    """The TTL input of the opto laser, on a hardware timed digital line, clocked by the galvos' samples: `each` of them per pixel. The light in
    the turn of every line needs no counters here."""

    def __init__(self, s, pulses, plan, each=1, cfg=None, light=True, keeper=None):
        super().__init__({**s, "line_clock_in": f"/{s['device']}/ao/SampleClock"}, pulses, cfg, light, keeper)
        self.per_line, self.pixel_us = (plan.roi[2] + plan.turn_px) * each, plan.pixel_us / each

    def samples(self, first, end):
        gate = self.lit(first - 1, end)[:, None]
        if self.pulses.turn_us is None:
            return np.repeat(gate[1:], self.per_line)
        begin, length = self.pulses.turn_us
        light = np.zeros(2 * self.per_line, bool)  # it can last beyond the end of its line
        at = int(np.ceil(begin / self.pixel_us - 1e-6))
        light[at:int((begin + length) / self.pixel_us + 1e-6)] = True
        return ((gate[1:] & light[:self.per_line]) | (gate[:-1] & light[self.per_line:])).ravel()

    def start(self):
        """Armed: the first sample goes out with the first one of the galvos."""
        import nidaqmx
        from nidaqmx.constants import AcquisitionType, RegenerationMode
        rate = self.pulses.line_rate_hz
        t = nidaqmx.Task()
        self.tasks.append(t)
        self._add(t)
        t.timing.cfg_samp_clk_timing(rate * self.per_line, source=self.clock, sample_mode=AcquisitionType.FINITE,
                                     samps_per_chan=self.total * self.per_line)
        room = min(self.total, int(self.AHEAD_S * rate))
        t.out_stream.output_buf_size = room * self.per_line
        t.out_stream.regen_mode = RegenerationMode.DONT_ALLOW_REGENERATION
        self.sent = room
        t.write(self.rows(0, room), auto_start=False)
        t.start()
        self._thread = threading.Thread(target=self._feed, args=(t, max(1, int(self.CHUNK_S * rate))), name="opto pulses", daemon=True)
        self._thread.start()


class NiGalvos(NiResonant):
    """Shutter, piezo, monitor and the way to stop are those of NiResonant."""

    driver, title = "ni_galvos", "Two galvos on an NI board"
    mirrors = (GALVOS,)
    wiring = (
        Wire("scanner.device", "Name in NI MAX", "board"),
        Wire("scanner.galvo_x", "Galvo x", "ao"),
        Wire("scanner.galvo_y", "Galvo y", "ao"),
        Wire("scanner.shutter_line", "Shutter of the imaging laser", "do", hint="Without a shutter the beam would stand still on the sample between scans"),
        Wire("scan.pixel_us", "Time for a pixel (µs)", "number", start=True),
        Wire("scan.turn_us", "Time to turn round at the end of a line (µs)", "number", start=True, hint="What these galvos can do: see their manual"),
        Wire("scan.mirror_lag_us", "The mirrors follow their voltage after (µs)", "number", start=True, hint="Brings the two scan directions in line"),
        Wire("scanner.piezo", "Piezo", "ao", needed=False, hint="Without it there are no layers"),
        Wire("scanner.opto_line", "TTL input of the opto laser", "do_timed", applies=own_laser),
        *AIM,
        *GATES,
        *SECOND,
        Wire("scanner.pixel_clock_out", "Terminal that gives the clock of the pixels to that board", "terminal", needed=False, full=True, applies=has_head),
        Wire("flicker.line", "Monitor on or dark", "do_timed", needed=False),
        Wire("flicker.inverted_line", "Monitor on or dark, inverted", "do_timed", needed=False, hint="For a projector"),
    )

    def __init__(self, cfg, world=None):
        super().__init__(cfg, world)
        self._lock = threading.Lock()  # of the shutter

    def open(self):
        self.check_mirrors()
        self.need(self.s, "scanner", "device", "galvo_x", "galvo_y", "shutter_line")
        import nidaqmx.system
        product = nidaqmx.system.Device(self.s["device"]).product_type
        self.check_identity(product)
        self.label = f"NI {product} ({self.s['device']}), two galvos"
        self.connected = True
        do_all(self._check_light, self._opto_dark, self.stop)

    clock = None  # the pulses of the laser, if they are the clock of the scan

    def start(self, plan, pulses=None):
        """Armed: everything moves when the analog inputs start, or with go()."""
        import nidaqmx
        from nidaqmx.constants import AcquisitionType, RegenerationMode
        each = 1  # samples for a pixel
        if by_laser(self.cfg):
            each = round(plan.pixel_us * float(self.cfg["imaging_laser"]["pulse_mhz"]))
            self.clock = ni_laser_clock.LaserClock(self.cfg, self._stands)
            self.clock.arm()  # before anything else: without pulses there is nothing to begin with
        if pulses is not None:
            if self._gated:
                self.need(self.s, "scanner", "opto_line")
            self._can_aim(pulses)
        wave = waveforms(plan, self.s, self.cfg["piezo"])
        if "piezo" in wave or plan.piezo_v[0]:
            self.need(self.s, "scanner", "piezo")
        if self.s["piezo"]:
            self._put_piezo(float(wave["piezo"][0]) if "piezo" in wave else plan.piezo_v[0])
        self._volts(["galvo_x", "galvo_y"], [wave["galvo_x"][0], wave["galvo_y"][0]])
        if "piezo" in wave:
            self.piezo_rest_v, self.layered, self.piezo_at = plan.piezo_offset_v, True, None
        waves = Waves(self.cfg, plan, wave, pulses) if timed(self.cfg) else None
        t = self.task = nidaqmx.Task()
        for k, row in wave.items():
            top = max(1.0, float(np.abs(row).max()))
            t.ao_channels.add_ao_voltage_chan(self._ao(k), min_val=-top, max_val=top)
        for d in modulators(self.cfg) if waves else ():
            lo, hi = (float(v) for v in d["limit_v"])
            t.ao_channels.add_ao_voltage_chan(str(d["analog_line"]), min_val=min(lo, 0.0), max_val=hi)
        rate, n = each * 1e6 / plan.pixel_us, each * len(wave["galvo_x"])
        if self.clock is None:
            t.timing.cfg_samp_clk_timing(rate, sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=n)
            same_rate(t, rate)
            t.triggers.start_trigger.cfg_dig_edge_start_trig(f"/{self.s['device']}/ai/StartTrigger")
        else:
            t.timing.cfg_samp_clk_timing(rate * 1.05, source=ni_laser_clock.output(self.cfg), sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=n)
        if waves:
            self.feeder = Fed(self.cfg, self.world, self.calm)
            self.feeder.prepare(t, rate, waves.rows if each == 1 else repeated(waves.rows, each))
        else:
            t.out_stream.regen_mode = RegenerationMode.ALLOW_REGENERATION
            t.write(np.repeat(np.stack(list(wave.values())), each, axis=1), auto_start=False)
        if AimOutput.needed(self.cfg, pulses):  # before the galvos, whose samples are the clock of all
            if self.s["pixel_clock_out"]:
                from nidaqmx.constants import Signal
                t.export_signals.export_signal(Signal.SAMPLE_CLOCK, str(self.s["pixel_clock_out"]))
            self.aim = AimOutput(self.cfg, pulses, (plan.roi[2] + plan.turn_px) * each, None if self._gated else self.keeper)
            self.aim.start()
        self._start_output(pulses, PixelPulseOutput, plan, each)
        t.start()
        if waves:
            self.feeder.run(self._gone)

    def go(self):
        """The inputs are ready too: now the ticks may come."""
        if self.clock is not None:
            self.clock.start()
            self.clock_mhz = self.clock.mhz

    def _stands(self):
        """No more pulses of the laser come, so everything stands as it is, called in the thread of the clock: the shutter first, then all else that is lit.
        The scan ends by itself (problem)."""
        lit = [o.dark for o in (self.output, self.aim) if o is not None]  # they have the same clock, and would stay lit
        do_all(lambda: self._blade(False), *lit, self._end_task, lambda: self.set_shutter(False))

    def _blade(self, is_open):
        """Two threads may want something else: once the clock has failed, nobody can open it any more."""
        with self._lock:
            if is_open and self.clock is not None and self.clock.problem:
                raise RuntimeError(self.clock.problem)
            super()._blade(is_open)

    feeder = None

    def _gone(self):
        """The voltages could not be given to the board in time, so the mirrors stand still: no light at once, then the shutter. The scan ends by itself (problem)."""
        do_all(super()._end_task, lambda: dark(self.cfg), lambda: self.set_shutter(False))

    def _end_task(self):
        feeder, self.feeder = self.feeder, None
        if feeder is not None:
            feeder.end()
        do_all(super()._end_task, *([lambda: dark(self.cfg)] if timed(self.cfg) else []))

    @property
    def problem(self):
        if self.clock is not None and self.clock.problem:
            return self.clock.problem
        return self.feeder.trouble if self.feeder is not None and self.feeder.trouble else super().problem

    def moving(self):
        task = self.task
        return task is not None and task.out_stream.total_samp_per_chan_generated > 0

    swings = False

    def resonance(self, is_on):
        """There is no resonant mirror."""

    def set_flicker(self, mode, times=()):
        if mode == "flicker":
            raise RuntimeError("the monitor can only flicker with a resonant mirror")
        self.monitor.steady(mode != "dark")

    def stop(self):
        clock = self.clock
        if clock is not None:
            clock.quiet()  # what it has begun is done first
        park = float(self.s["galvo_park_v"])
        try:
            # the beam moves until the blade is closed: it never stands still on the sample
            do_all(self._stop_light, lambda: self.set_shutter(False), self._end_task, *([clock.stop] if clock is not None else []),
                   lambda: self._volts(["galvo_x", "galvo_y"], [park, park]), self._piezo_back)
        finally:
            self.clock = self.clock_mhz = None


def repeated(rows, n):
    """Each sample n times. rows(first, end, percents), as Waves.rows."""
    def more(a, b, percents):
        first = a // n
        return np.repeat(rows(first, -(-b // n), percents), n, axis=1)[:, a - first * n:b - first * n]
    return more


def same_rate(task, rate, setting="scan.pixel_us"):
    """The board divides its clock by a whole number. A rate that it can only come near to would move the image sideways, a little more in every line."""
    got = float(task.timing.samp_clk_rate)
    if abs(got / rate - 1) > 1e-9:
        raise RuntimeError(f"the board cannot do {rate:g} samples per second, only {got:.10g}: "
                           + ("choose another time for a pixel (scan.pixel_us)" if setting == "scan.pixel_us" else f"choose another rate ({setting})"))
