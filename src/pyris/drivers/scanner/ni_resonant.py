"""Resonant scanner with a y galvo and a piezo on one NI board.

Galvo and piezo are played by one analog output task, one sample per line, clocked by the line pulse that the FPGA of the
digitizer makes (scanner.line_clock_in). The same samples are repeated, so nothing has to be sent while it runs. The
amplitude of the resonant scanner is a fixed voltage; it is set first, because without resonance there is no line pulse. It stays
on between scans, until the driver is closed: the animal must not hear when a scan starts.

Pulses of the opto laser are played on the same line pulses, on one output, scanner.opto_line. As a digital line it has a task of its own
(PulseOutput). As an analog output, 0 or 5 V, it is played together with galvo and piezo (ScanPulseOutput). The monitor flicker
(MonitorOutput) needs the only timing that the board has for digital outputs, so with it the opto laser has to be on an analog one.

On rig4 only resonance() and pulses_per_second() have run. CHECK there: that the board keeps the amplitude when the task takes over its output, and that the
first line of a frame in the digitizer is the first sample here.
"""

import threading
import time

import numpy as np

from ...engine.twophoton.devices import Device, Scanner, do_all
from ...engine.twophoton.flicker import pattern, problem
from ...engine.twophoton.scan import waveforms


TOGETHER = "the monitor flicker and opto pulses only go together when the opto laser is on an analog output (scanner.opto_line, for example ao1)"


class PulseOutput:
    """The TTL input of the opto laser, on a hardware timed digital line of the scanner's board.

    Whole pulses: one sample per line, clocked by the line pulse. Light only in the turn-round: two samples per line, on and
    off. Their clock comes from two counters. The first one gives a tick when the turn-round begins, counted from the line pulse;
    the second one gives a tick at once and one more when the light has to go off. It takes two, because the turn-round
    lasts beyond the next line pulse, and a counter that is still busy would miss it.

    The samples of a long recording do not fit into the buffer of the board. A thread fills it some seconds ahead; it has no part in
    the timing. If it cannot keep up, the board reports it, the line goes low and the recording ends.

    CHECK on the rig with an oscilloscope: light in the turn-round only, dark after Stop, first pulse at the right line; and
    that the shutter, a line of the same port that is not timed, can be switched meanwhile."""

    AHEAD_S, CHUNK_S = 8.0, 1.0
    TICK_S = 200e-9
    moves_the_beam = False

    def __init__(self, s, pulses):
        self.s, self.dev, self.line, self.pulses = s, s["device"], f"{s['device']}/{s['opto_line']}", pulses
        self.clock, self.counters = str(s["line_clock_in"]), [str(c) for c in s["opto_counters"]]
        self.tasks, self.problem, self.sent = [], "", 0
        self.per_line = 1 if pulses.turn_us is None else 2
        self.total = pulses.lines + 1  # the last one is dark
        self._end = threading.Event()
        self._thread = None

    def samples(self, first, end):
        gate = self.pulses.gate(first, end)
        return gate if self.per_line == 1 else np.column_stack([gate, np.zeros_like(gate)]).ravel()

    def start(self):
        """Armed: the first sample goes out with the first line."""
        import nidaqmx
        from nidaqmx.constants import RegenerationMode
        rate, source = self.pulses.line_rate_hz, self.clock
        if self.per_line == 2:
            begin, length = (v * 1e-6 for v in self.pulses.turn_us)
            self._ticks(self.counters[0], begin, 2 * self.TICK_S, 1, self.clock)
            self._ticks(self.counters[1], self.TICK_S, length, 2, self._output(self.counters[0]))
            rate, source = max(2 * rate, 1 / length), self._output(self.counters[1])
        chunk = int(self.CHUNK_S * self.pulses.line_rate_hz)
        t = nidaqmx.Task()
        self.tasks.insert(0, t)  # closed first
        room = min(self.total, int(self.AHEAD_S * self.pulses.line_rate_hz))
        self._add_lines(t, rate * 1.05, source, room * self.per_line)
        t.out_stream.output_buf_size = room * self.per_line
        t.out_stream.regen_mode = RegenerationMode.DONT_ALLOW_REGENERATION
        self.sent = room
        t.write(self.samples(0, room), auto_start=False)
        t.start()
        self._thread = threading.Thread(target=self._feed, args=(t, chunk), name="opto pulses", daemon=True)
        self._thread.start()

    def _add_lines(self, task, rate, source, _room):
        from nidaqmx.constants import AcquisitionType
        task.do_channels.add_do_chan(self.line)
        task.timing.cfg_samp_clk_timing(rate, source=source, sample_mode=AcquisitionType.FINITE,
                                        samps_per_chan=self.total * self.per_line)

    def _output(self, counter):
        return f"/{self.dev}/{counter.capitalize()}InternalOutput"

    def _ticks(self, counter, delay, period, n, trigger):
        """n ticks after every trigger, the first one after the delay."""
        import nidaqmx
        from nidaqmx.constants import AcquisitionType
        t = nidaqmx.Task()
        self.tasks.append(t)
        c = t.co_channels.add_co_pulse_chan_time(f"{self.dev}/{counter}", initial_delay=delay, low_time=period - self.TICK_S,
                                                 high_time=self.TICK_S)
        c.co_enable_initial_delay_on_retrigger = True
        t.timing.cfg_implicit_timing(sample_mode=AcquisitionType.FINITE, samps_per_chan=n)
        t.triggers.start_trigger.cfg_dig_edge_start_trig(trigger)
        t.triggers.start_trigger.retriggerable = True
        t.start()

    def _feed(self, task, chunk):
        try:
            while self.sent < self.total and not self._end.wait(0.1):
                task.is_task_done()  # raises what went wrong on the board
                while self.sent < self.total and not self._end.is_set() and task.out_stream.space_avail >= chunk * self.per_line:
                    end = min(self.total, self.sent + chunk)
                    task.write(self.samples(self.sent, end), auto_start=False)
                    self.sent = end
        except Exception as error:
            if not self._end.is_set():
                self.problem = f"The pulses of the opto laser stopped{' and the galvo with them' if self.moves_the_beam else ''}: {error}"
                self.dark()

    def dark(self):
        while self.tasks:
            try:
                self.tasks.pop(0).close()
            except Exception:  # a task that failed; the line is set below in any case
                pass
        opto_dark(self.s)

    def stop(self):
        self._end.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
        self.dark()


class ScanPulseOutput(PulseOutput):
    """The same on an analog output, in one task with galvo, piezo and the amplitude of the resonant scanner, because the board has only one
    timing for analog outputs as well. The samples do not repeat then: they are sent 8 s ahead for as long as the scan lasts. If the
    computer cannot keep up, the scan ends.

    Light only in the turn-round: at its begin the galvo already goes to the next line, a little earlier than without pulses.

    CHECK on the rig: 5 V are enough for the TTL input of the laser and not too much; and what PulseOutput says."""

    moves_the_beam = True

    def __init__(self, s, pulses, outputs, waves):
        """outputs: physical channels; waves: volts of each for every line of a round."""
        super().__init__(s, pulses)
        self.outputs, self.waves = outputs, waves
        self.total = float("inf")

    def samples(self, first, end):
        n, light = self.waves.shape[1], float(self.s["opto_high_v"]) * self.pulses.gate(first, end)
        lines = np.arange(first, end)
        if self.per_line == 1:
            return np.vstack([self.waves[:, lines % n], light])
        scan = np.repeat(self.waves[:, (lines + 1) % n], 2, axis=1)
        return np.vstack([scan, np.column_stack([light, np.zeros_like(light)]).ravel()])

    def _add_lines(self, task, rate, source, room):
        from nidaqmx.constants import AcquisitionType
        for name, wave in zip(self.outputs, self.waves):
            top = max(1.0, float(np.abs(wave).max()))
            task.ao_channels.add_ao_voltage_chan(name, min_val=-top, max_val=top)
        high = float(self.s["opto_high_v"])
        task.ao_channels.add_ao_voltage_chan(self.line, min_val=-high, max_val=high)
        task.timing.cfg_samp_clk_timing(rate, source=source, sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=room)


def is_digital(line) -> bool:
    return "port" in str(line).lower()


def opto_dark(s):
    import nidaqmx
    with nidaqmx.Task() as t:
        if is_digital(s["opto_line"]):
            t.do_channels.add_do_chan(f"{s['device']}/{s['opto_line']}")
            t.write(False, auto_start=True)
        else:
            high = float(s["opto_high_v"])
            t.ao_channels.add_ao_voltage_chan(f"{s['device']}/{s['opto_line']}", min_val=-high, max_val=high)
            t.write(0.0, auto_start=True)


class MonitorOutput:
    """The digital lines of the monitor. Flicker: a counter gives one tick per µs, as many as the pattern is long, started anew by
    every period of the resonant scanner; the lines take the next sample at each tick and keep the last one, which is lit, until
    the next period. So nothing drifts, and without the scanner the monitor is lit. The same way as in Iris.

    CHECK on the rig with a photodiode or an oscilloscope: dark while pixels are recorded, lit when the program has ended."""

    COUNT_S = 0.2

    def __init__(self, cfg):
        self.cfg, self.f, self.dev = cfg, cfg["flicker"], cfg["scanner"]["device"]
        self.lines = [f"{self.dev}/{name}" for name in (self.f["line"], self.f["inverted_line"]) if name]
        self.tasks, self.used, self.clock_seen = [], False, False

    def flicker(self, times):
        """The resonant scanner has to swing already."""
        import nidaqmx
        from nidaqmx.constants import AcquisitionType, RegenerationMode
        wrong = problem(times, self.cfg)
        if wrong:
            raise ValueError(wrong)
        Device.need(self.f, "flicker", "line", "clock_in", "counter")
        lit = pattern(times)
        self._end()
        self.used = True
        try:
            if not self.clock_seen:
                self._check_clock()
            ticks = nidaqmx.Task()
            self.tasks.append(ticks)
            ticks.co_channels.add_co_pulse_chan_freq(f"{self.dev}/{self.f['counter']}", freq=1e6, duty_cycle=0.5)
            ticks.timing.cfg_implicit_timing(sample_mode=AcquisitionType.FINITE, samps_per_chan=len(lit))
            ticks.triggers.start_trigger.cfg_dig_edge_start_trig(str(self.f["clock_in"]))
            ticks.triggers.start_trigger.retriggerable = True
            t = nidaqmx.Task()
            self.tasks.append(t)
            for line in self.lines:
                t.do_channels.add_do_chan(line)
            t.do_channels.all.do_use_only_on_brd_mem = True  # the computer has no part in it
            t.timing.cfg_samp_clk_timing(1e6, source=f"/{self.dev}/{str(self.f['counter']).capitalize()}InternalOutput",
                                         sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=len(lit))
            t.out_stream.regen_mode = RegenerationMode.ALLOW_REGENERATION
            t.write(np.stack([lit, ~lit][:len(self.lines)]) if len(self.lines) > 1 else lit, auto_start=False)
            t.start()
            ticks.start()  # last: the first tick finds the lines ready
        except Exception:
            self.steady(True)
            raise

    def _check_clock(self):
        """Counted once: a wrong terminal would leave the monitor lit, and nobody would know why."""
        import nidaqmx
        with nidaqmx.Task() as t:
            c = t.ci_channels.add_ci_count_edges_chan(f"{self.dev}/{self.f['counter']}")
            c.ci_count_edges_term = str(self.f["clock_in"])
            t.start()
            first, begin = t.read(), time.perf_counter()
            time.sleep(self.COUNT_S)
            last, end = t.read(), time.perf_counter()
        found, wanted = (last - first) / (end - begin), float(self.cfg["scan"]["resonance_hz"])
        if abs(found / wanted - 1) > 0.05:
            raise RuntimeError(f"{self.f['clock_in']} gives {found:.0f} pulses per second instead of {wanted:.0f}, one per period of the "
                               "resonant scanner (flicker.clock_in).")
        self.clock_seen = True

    def steady(self, lit):
        """Lit or dark all the time."""
        import nidaqmx
        Device.need(self.f, "flicker", "line")
        self._end()
        self.used = True
        for line, level in zip(self.lines, (bool(lit), not lit)):
            with nidaqmx.Task() as t:
                t.do_channels.add_do_chan(line)
                t.write(level, auto_start=True)

    def _end(self):
        while self.tasks:
            try:
                self.tasks.pop(0).close()
            except Exception:  # a task that failed; the lines are set afterwards in any case
                pass

    @property
    def problem(self):
        try:
            for t in self.tasks:
                t.is_task_done()  # raises what went wrong on the board
        except Exception as error:
            return f"The monitor flicker stopped: {error}"
        return ""

    def close(self):
        """Lit, so that the screen can be used. Lines that were never switched stay as they are."""
        if self.used:
            self.steady(True)


class NiResonant(Scanner):
    driver, title = "ni_resonant", "Resonant scanner on an NI board"

    def __init__(self, cfg, world=None):
        super().__init__(cfg, world)
        self.s = cfg["scanner"]
        self.task = self.output = None
        self.piezo_at = None  # V, None: not known
        self.first_layer_v, self.layered = 0.0, False
        self.is_open = True  # the shutter; not known at first
        self.swinging_v = None  # amplitude of the resonant scanner, None: not known
        self.monitor = MonitorOutput(cfg)

    def _ao(self, name):
        return f"{self.s['device']}/{self.s[name]}"

    def open(self):
        self.need(self.s, "scanner", "device", "galvo_y", "resonant_amplitude", "shutter_line", "line_clock_in")
        if not 0 <= float(self.s["resonant_amplitude_v"]) <= float(self.s["resonant_limit_v"]):
            raise RuntimeError("scanner.resonant_amplitude_v is outside 0 to scanner.resonant_limit_v.")
        import nidaqmx
        import nidaqmx.system
        product = nidaqmx.system.Device(self.s["device"]).product_type
        self.check_identity(product)
        self.label = f"NI {product} ({self.s['device']})"
        self.connected = True
        do_all(self._opto_dark, self.stop, lambda: self.resonance(False))

    def close(self):
        try:
            if self.connected:
                do_all(self.stop, self._opto_dark, self.monitor.close, lambda: self.resonance(False))
        finally:
            self.connected = False

    def _opto_dark(self):
        if self.s["opto_line"]:
            opto_dark(self.s)

    @property
    def problem(self):
        if self.output is not None and self.output.problem:
            return self.output.problem
        if self.task is not None:
            try:
                ended = self.task.is_task_done()  # raises what went wrong on the board
            except Exception as error:
                return f"The galvo stopped: {error}"
            if ended:
                return "The galvo stopped."
        return ""

    @property
    def flicker_problem(self):
        return self.monitor.problem

    def _volts(self, names, values):
        import nidaqmx
        limit = max(float(self.s["galvo_limit_v"]), float(self.s["resonant_limit_v"]),
                    *(abs(float(v)) for v in self.cfg["piezo"]["limit_v"]))
        with nidaqmx.Task() as t:
            for n in names:
                t.ao_channels.add_ao_voltage_chan(self._ao(n), min_val=-limit, max_val=limit)
            t.write([float(v) for v in values], auto_start=True)

    def start(self, plan, pulses=None):
        import nidaqmx
        from nidaqmx.constants import AcquisitionType, RegenerationMode
        if pulses is not None:
            self.need(self.s, "scanner", "opto_line")
            if self.monitor.tasks and is_digital(self.s["opto_line"]):
                raise RuntimeError(TOGETHER)
            if self.s["opto_line"] in (self.s["galvo_y"], self.s["resonant_amplitude"], self.s["piezo"]):
                raise RuntimeError(f"scanner.opto_line is {self.s['opto_line']}, which the scanner itself uses")
            if pulses.turn_us is not None and self.monitor.tasks and self.cfg["flicker"]["counter"] in self.s["opto_counters"]:
                raise RuntimeError(f"{self.cfg['flicker']['counter']} is entered for the opto pulses and for the monitor flicker "
                                   "(scanner.opto_counters, flicker.counter)")
            if pulses.galvo_v is not None:
                raise RuntimeError("the scan head of the opto laser has no driver yet (hardware.opto_scan_head)")
            if pulses.turn_us is not None and not all(self.s["opto_counters"]):
                raise RuntimeError("not entered in the rig file: scanner.opto_counters")
        wave = waveforms(plan, self.s, self.cfg["piezo"])
        if "piezo" in wave or plan.piezo_v[0]:
            self.need(self.s, "scanner", "piezo")
        if self.s["piezo"]:  # without layers it stands at the offset
            self._put_piezo(float(wave["piezo"][0]) if "piezo" in wave else plan.piezo_v[0])
        amplitude = float(self.s["resonant_amplitude_v"]) / plan.zoom  # CHECK that the field follows the voltage in proportion
        self._volts(["galvo_y"], [wave["galvo_y"][0]])
        self._swing(amplitude)
        names = ["galvo_y", "resonant_amplitude"] + (["piezo"] if "piezo" in wave else [])
        n = len(wave["galvo_y"])
        data = np.stack([wave.get(k, np.full(n, amplitude)) for k in names])
        if "piezo" in wave:
            self.first_layer_v, self.layered, self.piezo_at = plan.piezo_v[0], True, None
        if pulses is not None and not is_digital(self.s["opto_line"]):
            self.output = ScanPulseOutput(self.s, pulses, [self._ao(k) for k in names], data)
            self.output.start()
            return
        t = self.task = nidaqmx.Task()
        for k, row in zip(names, data):
            top = max(1.0, float(np.abs(row).max()))
            t.ao_channels.add_ao_voltage_chan(self._ao(k), min_val=-top, max_val=top)
        t.timing.cfg_samp_clk_timing(plan.line_rate_hz * 1.05, source=str(self.s["line_clock_in"]),
                                     sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=n)
        t.out_stream.regen_mode = RegenerationMode.ALLOW_REGENERATION
        t.write(data, auto_start=False)
        t.start()  # moves with the first line pulse
        if pulses is not None:
            self.output = PulseOutput(self.s, pulses)
            self.output.start()

    def resonance(self, is_on):
        """Only the resonant scanner. Galvo, piezo and shutter stay as they are."""
        volts = float(self.s["resonant_amplitude_v"]) if is_on else 0.0
        if not 0 <= volts <= float(self.s["resonant_limit_v"]):
            raise RuntimeError("scanner.resonant_amplitude_v is outside 0 to scanner.resonant_limit_v.")
        self._swing(volts)

    def set_flicker(self, mode, times=()):
        if mode != "flicker":
            self.monitor.steady(mode != "dark")
            return
        if self.output is not None and is_digital(self.s["opto_line"]):
            raise RuntimeError(TOGETHER)
        if not self.swinging_v:
            self.resonance(True)  # its pulses are the clock
        self.monitor.flicker(times)

    def _swing(self, volts):
        if volts == self.swinging_v:
            return
        self.swinging_v = None
        self._volts(["resonant_amplitude"], [volts])
        if volts:
            time.sleep(float(self.s["resonant_start_ms"]) / 1000)  # until it swings fully; the shutter is still closed
        self.swinging_v = volts

    def pulses_per_second(self, terminal, seconds=1.0, counter="ctr0"):
        """Counts the pulses on a terminal of the board: finds the one that gets the line pulses."""
        import nidaqmx
        with nidaqmx.Task() as t:
            c = t.ci_channels.add_ci_count_edges_chan(f"{self.s['device']}/{counter}")
            c.ci_count_edges_term = f"/{self.s['device']}/{terminal}"
            t.start()
            first, begin = t.read(), time.perf_counter()
            time.sleep(seconds)
            last, end = t.read(), time.perf_counter()
        return (last - first) / (end - begin)

    def _put_piezo(self, volts):
        if volts != self.piezo_at:
            self._volts(["piezo"], [volts])
            self.piezo_at = volts
            time.sleep(float(self.cfg["piezo"]["settle_ms"]) / 1000)  # before the scan; no frame is timed by this

    def set_shutter(self, is_open):
        import nidaqmx
        with nidaqmx.Task() as t:
            t.do_channels.add_do_chan(f"{self.s['device']}/{self.s['shutter_line']}")
            t.write(bool(is_open), auto_start=True)
        if is_open != self.is_open:  # the way of the blade; no frame is timed by this
            time.sleep(float(self.s["shutter_open_ms"]) / 1000)
        self.is_open = bool(is_open)

    def stop(self):
        output, self.output = self.output, None
        try:
            if output is not None and not output.moves_the_beam:  # the light first
                output.stop()
        finally:
            # the beam moves until the blade is closed: it never stands still on the sample
            do_all(lambda: self.set_shutter(False), self._end_task, output.stop if output is not None and output.moves_the_beam else lambda: None,
                   lambda: self._volts(["galvo_y"], [float(self.s["galvo_park_v"])]), self._piezo_back)

    def _end_task(self):
        task, self.task = self.task, None
        if task is not None:
            task.close()

    def _piezo_back(self):
        if self.layered:  # from somewhere between the layers back to the first one
            self.layered = False
            self._put_piezo(self.first_layer_v)
