"""Resonant scanner with a y galvo and a piezo on one NI board.

Galvo and piezo are played by one analog output task, one sample per line, clocked by the line pulse that the FPGA of the
digitizer makes (scanner.line_clock_in). The same samples are repeated, so nothing has to be sent while it runs. The
amplitude of the resonant scanner is a fixed voltage; it is set first, because without resonance there is no line pulse. It stays
on between scans, until the driver is closed: the animal must not hear when a scan starts.

Pulses of the opto laser are played on one digital line (PulseOutput), on the same line pulses. The monitor flicker has a line of its own
(MonitorOutput). Both are hardware timed digital outputs, and the board has only one timing for these: they exclude each other.

On rig4 only resonance() and pulses_per_second() have run. CHECK there: that the board keeps the amplitude when the task takes over its output, and that the
first line of a frame in the digitizer is the first sample here.
"""

import threading
import time

import numpy as np

from ...engine.config import plays_opto
from ...engine.device import Wire
from ...engine.function_generator import Blinker, one_period
from ...engine.twophoton import gate, slm
from ...engine.twophoton.beam import same_beam, timed, why_not
from ...engine.twophoton.devices import Device, Scanner, do_all
from ...engine.twophoton.flicker import is_timed, pattern, problem
from ...engine.twophoton.scan import waveforms
from ...engine.twophoton.settings import with_piezo
from .. import devices
from ..ni_aim import AimOutput
from ..ni_light import LightOutput, dark as no_light, missing as not_entered


def write_lines(lines, levels):
    """Digital lines without a clock."""
    import nidaqmx
    for line, level in zip(lines, levels):
        with nidaqmx.Task() as t:
            t.do_channels.add_do_chan(line)
            t.write(bool(level), auto_start=True)


def gates_on(cfg, device):
    """[(line with its board, level at which the gate is closed)] of the PMTs that have one."""
    return [(f"{device}/{line}", high) for _, line, high in gate.gated(cfg)]


def ticks(tasks, counter, delay, period, n, trigger, high_s=200e-9):
    """n ticks after every trigger, the first one after the delay. The task that makes them goes to the end of `tasks`, also if it fails."""
    import nidaqmx
    from nidaqmx.constants import AcquisitionType
    t = nidaqmx.Task()
    tasks.append(t)
    c = t.co_channels.add_co_pulse_chan_time(counter, initial_delay=delay, low_time=period - high_s, high_time=high_s)
    c.co_enable_initial_delay_on_retrigger = True
    t.timing.cfg_implicit_timing(sample_mode=AcquisitionType.FINITE, samps_per_chan=n)
    t.triggers.start_trigger.cfg_dig_edge_start_trig(trigger)
    t.triggers.start_trigger.retriggerable = True
    t.start()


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

    def __init__(self, s, pulses, cfg=None, light=True, keeper=None):
        """cfg: for the gates of the PMTs, which are further lines of the same task. light False: only these, the laser has no line. keeper: of the
        holograms (slm.py)."""
        self.keeper = keeper
        if keeper is not None:
            self.AHEAD_S, self.CHUNK_S = float(cfg["slm"]["ahead_s"]), slm.CHUNK_S
        self.dev, self.line, self.pulses = s["device"], f"{s['device']}/{s['opto_line']}" if light else "", pulses
        self.cfg, self.gates = cfg, gates_on(cfg, s["device"]) if cfg is not None and pulses.turn_us is None else []
        self.lines = [*([self.line] if light else []), *(line for line, _ in self.gates)]
        self.clock, self.counters = str(s["line_clock_in"]), [str(c) for c in s["opto_counters"]]
        self.tasks, self.problem, self.sent = [], "", 0
        self.per_line = 1 if pulses.turn_us is None else 2
        self.total = pulses.lines + 1  # the last one is dark
        self._end = threading.Event()
        self._thread = None

    def lit(self, first, end):
        """Lines with light, of those that the board gets now."""
        return self.pulses.gate(first, end) if self.keeper is None else self.keeper.lit(first, end)

    def samples(self, first, end):
        gate = self.lit(first, end)
        return gate if self.per_line == 1 else np.column_stack([gate, np.zeros_like(gate)]).ravel()

    def rows(self, first, end):
        """The levels of all lines: of the laser, then of each gate."""
        out = [self.samples(first, end)] if self.line else []
        if self.gates:
            shut = gate.closed(*gate.spans(self.cfg, self.pulses, self.per_line), first * self.per_line, end * self.per_line)
            out += [shut == high for _, high in self.gates]
        return np.stack(out) if len(out) > 1 else out[0]

    def _rest(self):
        """Dark, and the gates open."""
        write_lines(self.lines, [*([False] if self.line else []), *(not high for _, high in self.gates)])

    def _add(self, t):
        for line in self.lines:
            t.do_channels.add_do_chan(line)

    def start(self):
        """Armed: the first sample goes out with the first line."""
        import nidaqmx
        from nidaqmx.constants import AcquisitionType, RegenerationMode
        rate, source = self.pulses.line_rate_hz, self.clock
        if self.per_line == 2:
            begin, length = (v * 1e-6 for v in self.pulses.turn_us)
            self._ticks(self.counters[0], begin, 2 * self.TICK_S, 1, self.clock)
            self._ticks(self.counters[1], self.TICK_S, length, 2, self._output(self.counters[0]))
            rate, source = max(2 * rate, 1 / length), self._output(self.counters[1])
        chunk = int(self.CHUNK_S * self.pulses.line_rate_hz)
        t = nidaqmx.Task()
        self.tasks.insert(0, t)  # closed first
        self._add(t)
        t.timing.cfg_samp_clk_timing(rate * 1.05, source=source, sample_mode=AcquisitionType.FINITE,
                                     samps_per_chan=self.total * self.per_line)
        room = min(self.total, int(self.AHEAD_S * self.pulses.line_rate_hz))
        t.out_stream.output_buf_size = room * self.per_line
        t.out_stream.regen_mode = RegenerationMode.DONT_ALLOW_REGENERATION
        self.sent = room
        t.write(self.rows(0, room), auto_start=False)
        t.start()
        self._thread = threading.Thread(target=self._feed, args=(t, chunk), name="opto pulses", daemon=True)
        self._thread.start()

    def _soon(self, task, chunk):
        """With holograms: are these lines played within AHEAD_S? What the board has taken into its own memory counts as not played."""
        if self.keeper is None:
            return True
        played = task.out_stream.total_samp_per_chan_generated // self.per_line
        self.keeper.played(played)
        return self.sent + chunk - played <= self.AHEAD_S * self.pulses.line_rate_hz

    def _output(self, counter):
        return f"/{self.dev}/{counter.capitalize()}InternalOutput"

    def _ticks(self, counter, delay, period, n, trigger):
        ticks(self.tasks, f"{self.dev}/{counter}", delay, period, n, trigger, self.TICK_S)

    def _feed(self, task, chunk):
        try:
            while self.sent < self.total and not self._end.wait(0.1 if self.keeper is None else slm.LOOK_S):
                task.is_task_done()  # raises what went wrong on the board
                while self.sent < self.total and task.out_stream.space_avail >= chunk * self.per_line and self._soon(task, chunk):
                    end = min(self.total, self.sent + chunk)
                    task.write(self.rows(self.sent, end), auto_start=False)
                    self.sent = end
        except Exception as error:
            if not self._end.is_set():
                self.problem = f"The pulses of the opto laser stopped: {error}"
                self.dark()

    def dark(self):
        while self.tasks:
            try:
                self.tasks.pop(0).close()
            except Exception:  # a task that failed; the line is set below in any case
                pass
        self._rest()

    def stop(self):
        self._end.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
        self.dark()


class MonitorOutput:
    """The digital lines of the monitor. Flicker: a counter gives one tick per µs, as many as the pattern is long, started anew by
    every period of the resonant scanner; the lines take the next sample at each tick and keep the last one, which is lit, until
    the next period. So nothing drifts, and without the scanner the monitor is lit. The same way as in Iris.

    The second line (flicker.second_line) has the pattern of the monitor, and keeps it when the monitor is dark. When the monitor is lit all
    the time it is high.

    CHECK on the rig with a photodiode or an oscilloscope: dark while pixels are recorded, lit when the program has ended."""

    COUNT_S = 0.2

    def __init__(self, cfg):
        self.cfg, self.f, self.dev = cfg, cfg["flicker"], cfg["scanner"]["device"]
        self.lines = {k: f"{self.dev}/{self.f[k]}" for k in ("line", "inverted_line", "second_line") if self.f[k]}
        self.tasks, self.used, self.clock_seen = [], False, False

    def flicker(self, times, dark=False):
        """The resonant scanner has to swing already. dark: only the second line has the pattern."""
        import nidaqmx
        from nidaqmx.constants import AcquisitionType, RegenerationMode
        wrong = problem(times, self.cfg)
        if wrong:
            raise ValueError(wrong)
        Device.need(self.f, "flicker", "line", "clock_in", "counter")
        lit = pattern(times)
        monitor = np.zeros_like(lit) if dark else lit
        rows = {"line": monitor, "inverted_line": ~monitor, "second_line": lit}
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
            for line in self.lines.values():
                t.do_channels.add_do_chan(line)
            t.do_channels.all.do_use_only_on_brd_mem = True  # the computer has no part in it
            t.timing.cfg_samp_clk_timing(1e6, source=f"/{self.dev}/{str(self.f['counter']).capitalize()}InternalOutput",
                                         sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=len(lit))
            t.out_stream.regen_mode = RegenerationMode.ALLOW_REGENERATION
            t.write(np.stack([rows[k] for k in self.lines]) if len(self.lines) > 1 else monitor, auto_start=False)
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
        """Lit or dark all the time, without a pattern on the second line."""
        import nidaqmx
        Device.need(self.f, "flicker", "line")
        self._end()
        self.used = True
        level_of = {"line": bool(lit), "inverted_line": not lit, "second_line": True}
        for k, line in self.lines.items():
            with nidaqmx.Task() as t:
                t.do_channels.add_do_chan(line)
                t.write(level_of[k], auto_start=True)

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


def own_laser(cfg):
    """The stimulation laser is one of its own. Also in the window for a new setup, where the settings of the devices are not applied yet."""
    device = devices("laser").get(cfg["hardware"].get("laser"))
    return plays_opto(cfg) and not same_beam(cfg) and (device is None or device.driver != "imaging_beam")


def has_head(cfg):
    return own_laser(cfg) and bool(cfg["hardware"].get("opto_scan_head"))


def has_gate(cfg):
    return any(d.get("gate_line") for d in cfg["detectors"])


GATES = (  # of the PMTs, see engine/twophoton/gate.py
    Wire("detectors.*.gate_line", "Gate of the PMT", "do_timed", needed=False, applies=plays_opto,
         hint="Only for a PMT with a gate: closed while the stimulation laser is on. On the board of the scanner"),
    Wire("detectors.*.gate_closed", "It is closed when the line is", "choice", needed=has_gate, applies=has_gate, options=(("high", "high"), ("low", "low")),
         hint="From its data sheet"),
)


def two_lasers(cfg):
    return bool(cfg["second_laser"]["present"])


SECOND = (  # an imaging laser that takes turns with the first one, see engine/twophoton/beam.py
    Wire("second_laser.analog_line", "Second laser: control voltage of its modulator", "ao", full=True, applies=two_lasers),
    Wire("second_laser.zero_v", "Second laser: voltage with the least light (V)", "number", applies=two_lasers),
    Wire("second_laser.full_v", "Second laser: voltage with the most light (V)", "number", applies=two_lasers),
    Wire("second_laser.nm", "Second laser: wavelength (nm)", "number", applies=two_lasers),
    Wire("second_laser.mw_at_full", "Second laser: power at the sample with the most light (mW)", "number", applies=two_lasers, hint="Measured with a power meter"),
)


AIM = (  # a scan head for the opto laser, see ../ni_aim.py
    Wire("hardware.opto_scan_head", "The opto laser is aimed", "choice", start=True, applies=own_laser,
         options=((False, "no, it lights the whole field"), (True, "by two galvos of its own"))),
    Wire("galvo.device", "Board of the opto laser's galvos, in NI MAX", "board", applies=has_head, hint="Not the board of the imaging scanner"),
    Wire("galvo.galvo_x", "Opto laser: galvo x", "ao", applies=has_head),
    Wire("galvo.galvo_y", "Opto laser: galvo y", "ao", applies=has_head),
    Wire("galvo.clock_in", "Clock of the imaging scanner on that board", "terminal", full=True, applies=has_head,
         hint="Its line pulse; with two imaging galvos the pulse for each pixel (scanner.pixel_clock_out). Over a cable or RTSI"),
)


def _module(cfg) -> bool:
    """The piezo is a module of this setup (../piezo/), made with New setup."""
    return bool(cfg["rig"].get("made_in_pyris"))


PIEZO = Wire("scanner.piezo", "Piezo", "ao", needed=lambda cfg: _module(cfg) and with_piezo(cfg), applies=lambda cfg: not _module(cfg) or with_piezo(cfg),
             hint="The input of its controller. Without it there are no layers")


class NiResonant(Scanner):
    driver, title = "ni_resonant", "Resonant scanner on an NI board"
    wiring = (
        Wire("scanner.device", "Name in NI MAX", "board"),
        Wire("scan.resonance_hz", "Frequency of the resonant scanner", "choice", options=((12000, "12 kHz"), (8000, "8 kHz")), start=True),
        Wire("scanner.resonant_amplitude", "Amplitude of the resonant scanner", "ao"),
        Wire("scanner.resonant_amplitude_v", "Its voltage for the full field (V)", "number", start=True),
        Wire("scanner.galvo_y", "Galvo y", "ao"),
        Wire("scanner.shutter_line", "Shutter of the imaging laser", "do"),
        Wire("scanner.line_clock_in", "Line pulse of the FPGA card", "terminal", full=True),
        PIEZO,
        Wire("scanner.opto_line", "TTL input of the opto laser", "do_timed", applies=own_laser),
        Wire("scanner.opto_counters.*", "Free counter for the opto pulses", "counter", needed=False, applies=own_laser,
             hint="Two, for light in the turn-round of the lines only"),
        *AIM,
        *GATES,
        *SECOND,
        Wire("flicker.line", "Monitor flicker", "do_timed", needed=False),
        Wire("flicker.inverted_line", "Monitor flicker, inverted", "do_timed", needed=False, hint="For a projector"),
        Wire("flicker.second_line", "Monitor flicker, gate", "do_timed", needed=False, hint="Goes on when the monitor is dark"),
        Wire("flicker.clock_in", "Pulse of the resonant scanner", "terminal", needed=False, full=True, hint="For the monitor flicker"),
        Wire("flicker.counter", "Free counter for the monitor flicker", "counter", needed=False),
    )

    def __init__(self, cfg, world=None):
        super().__init__(cfg, world)
        self.s = cfg["scanner"]
        self.task = self.output = self.aim = self.light = None
        self.piezo_at = None  # V, None: not known
        self.piezo_rest_v, self.layered = 0.0, False
        self.is_open = True  # the shutter; not known at first
        self.swinging_v = None  # amplitude of the resonant scanner, None: not known
        self.monitor = MonitorOutput(cfg)

    def _ao(self, name):
        return f"{self.s['device']}/{self.s[name]}"

    def open(self):
        self.check_mirrors()
        self.need(self.s, "scanner", "device", "galvo_y", "resonant_amplitude", "shutter_line", "line_clock_in")
        if not 0 <= float(self.s["resonant_amplitude_v"]) <= float(self.s["resonant_limit_v"]):
            raise RuntimeError("scanner.resonant_amplitude_v is outside 0 to scanner.resonant_limit_v.")
        import nidaqmx
        import nidaqmx.system
        product = nidaqmx.system.Device(self.s["device"]).product_type
        self.check_identity(product)
        self.label = f"NI {product} ({self.s['device']})"
        self.connected = True
        do_all(self._check_light, self._opto_dark, self.stop, lambda: self.resonance(False))

    def close(self):
        try:
            if self.connected:
                do_all(self.tests_off, self.stop, self._opto_dark, self.monitor.close, lambda: self.resonance(False))
        finally:
            self.connected = False

    @property
    def _gated(self):
        """The pulses are on a digital line; else the modulator makes them."""
        return not same_beam(self.cfg) and (self.cfg["laser"]["power_control"] != "analog" or self.cfg["laser"]["gate"] == "ttl")

    def _can_aim(self, pulses):
        self.keeper = slm.Keeper(pulses, self.world) if pulses.patterns else None
        if AimOutput.needed(self.cfg, pulses):
            missing = AimOutput.missing(self.cfg, pulses.galvo_v is not None)
            if missing:
                raise RuntimeError(f"not entered in the rig file: {', '.join(missing)}")
            if str(self.cfg["galvo"]["device"]).lower() == str(self.s["device"]).lower():
                raise RuntimeError("the scan head and modulator of the stimulation laser need a board of their own (galvo.device): the outputs of this one "
                                   "already move the imaging scanner")

    def _check_light(self):
        if timed(self.cfg):
            wrong = why_not(self.cfg)
            if wrong:
                raise RuntimeError(wrong)
            if not_entered(self.cfg):
                raise RuntimeError(f"not entered in the rig file: {', '.join(not_entered(self.cfg))}")
            no_light(self.cfg)

    def _start_output(self, pulses, kind, *more):
        """The digital lines of the pulses: the laser and the gates of the PMTs, as far as there are any."""
        if pulses is not None and (self._gated or pulses.turn_us is None and gate.gated(self.cfg)):
            self.output = kind(self.s, pulses, *more, cfg=self.cfg, light=self._gated, keeper=self.keeper if self._gated else None)
            self.output.start()

    def _stop_light(self):
        """The gate first, then the modulator and the galvos of the stimulation laser, then the modulator of the imaging laser."""
        output, aim, light, self.output, self.aim, self.light = self.output, self.aim, self.light, None, None, None
        do_all(*(o.stop for o in (output, aim, light) if o is not None))

    def _opto_dark(self):
        if self.s["opto_line"]:
            write_lines([f"{self.s['device']}/{self.s['opto_line']}"], [False])
        gates = gates_on(self.cfg, self.s["device"])
        write_lines([line for line, _ in gates], [not high for _, high in gates])

    @property
    def problem(self):
        for output in (self.light, self.aim, self.output):
            if output is not None and output.problem:
                return output.problem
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

    def _range(self, name) -> float:
        """± V of an output, the same in every task: an output that holds a voltage makes a step when its range is changed."""
        if name == "piezo":
            most = (abs(float(v)) for v in self.cfg["piezo"]["limit_v"])
        elif name == "resonant_amplitude":
            most = (float(self.s["resonant_limit_v"]),)
        else:
            most = (float(self.s["galvo_limit_v"]), abs(float(self.s["galvo_park_v"])))
        return max(1.0, *most)

    def _volts(self, names, values):
        import nidaqmx
        with nidaqmx.Task() as t:
            for n in names:
                t.ao_channels.add_ao_voltage_chan(self._ao(n), min_val=-self._range(n), max_val=self._range(n))
            t.write([float(v) for v in values], auto_start=True)

    def start(self, plan, pulses=None):
        import nidaqmx
        from nidaqmx.constants import AcquisitionType, RegenerationMode
        if pulses is not None:
            if self._gated:
                self.need(self.s, "scanner", "opto_line")
            if self.monitor.tasks and (self._gated or gate.gated(self.cfg)):
                raise RuntimeError("the opto pulses and the monitor flicker need the same timing of the board")
            self._can_aim(pulses)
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
            self.piezo_rest_v, self.layered, self.piezo_at = plan.piezo_offset_v, True, None
        t = self.task = nidaqmx.Task()
        for k in names:
            t.ao_channels.add_ao_voltage_chan(self._ao(k), min_val=-self._range(k), max_val=self._range(k))
        t.timing.cfg_samp_clk_timing(plan.line_rate_hz * 1.05, source=str(self.s["line_clock_in"]),
                                     sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=n)
        t.out_stream.regen_mode = RegenerationMode.ALLOW_REGENERATION
        t.write(data, auto_start=False)
        t.start()  # moves with the first line pulse
        if AimOutput.needed(self.cfg, pulses):  # before the gate: no light goes where nobody has aimed
            self.aim = AimOutput(self.cfg, pulses, keeper=None if self._gated else self.keeper)
            self.aim.start()
        if timed(self.cfg):
            self.light = LightOutput(self.cfg, self.world, plan, self.calm)
            self.light.start()
        self._start_output(pulses, PulseOutput)

    def resonance(self, is_on):
        """Only the resonant scanner. Galvo, piezo and shutter stay as they are."""
        volts = float(self.s["resonant_amplitude_v"]) if is_on else 0.0
        if not 0 <= volts <= float(self.s["resonant_limit_v"]):
            raise RuntimeError("scanner.resonant_amplitude_v is outside 0 to scanner.resonant_limit_v.")
        self._swing(volts)

    @property
    def swings(self):
        return self.swinging_v != 0  # not known, after an error: it may be on

    def set_flicker(self, mode, times=()):
        if not is_timed(mode, self.cfg):
            self.monitor.steady(mode != "dark")
            return
        if self.output is not None:
            raise RuntimeError("the opto pulses and the monitor flicker need the same timing of the board")
        if not self.swinging_v:
            self.resonance(True)  # its pulses are the clock
        self.monitor.flicker(times, dark=mode == "dark")

    def _swing(self, volts):
        if volts == self.swinging_v:
            return
        self.swinging_v = None
        self._volts(["resonant_amplitude"], [volts])
        if volts:
            time.sleep(float(self.s["resonant_start_ms"]) / 1000)  # until it swings fully; the shutter is still closed
        self.swinging_v = volts

    # ---- one output by hand (engine/twophoton/hand_tests.py)
    TEST_HZ = 10000.0  # samples of a wave
    GLIDE_V, GLIDE_S = 0.1, 0.01  # the piezo carries the objective: it goes to the first volts of a wave in steps
    hand = None  # what makes the wave: a task of the board, or a Blinker

    def _test(self, key, wave):
        name = key.split(".")[1]
        if key in ("scanner.galvo_x", "scanner.galvo_y", "scanner.piezo"):
            self._test_wave(name, wave)
            return
        put = self.set_shutter if name == "shutter_line" else lambda high: write_lines([self._hand_line(key)], [high])
        if key.startswith("flicker."):
            self.monitor.used = True  # lit again afterwards
        if wave is None:
            put(True)
        else:
            self.hand = Blinker(put, wave, lambda text: setattr(self, "test_problem", text))

    def _hand_line(self, key):
        *path, name = key.split(".")
        at = self.cfg
        for k in path:
            at = at[k]
        return f"{self.s['device']}/{at[name]}"

    def _test_wave(self, name, wave):
        """The board repeats one period from its own clock."""
        import nidaqmx
        from nidaqmx.constants import AcquisitionType, RegenerationMode
        volts = one_period(wave, self.TEST_HZ)
        low, high = (float(v) for v in self.cfg["piezo"]["limit_v"]) if name == "piezo" else (-float(self.s["galvo_limit_v"]), float(self.s["galvo_limit_v"]))
        if volts.min() < low - 1e-9 or volts.max() > high + 1e-9:
            raise ValueError(f"this wave leaves the limits of scanner.{name}")
        if name == "piezo":
            self._glide(float(volts[0]))
            self.piezo_at = None
        else:
            self._volts([name], [volts[0]])
        t = self.hand = nidaqmx.Task()
        top = max(1.0, float(np.abs(volts).max()))
        t.ao_channels.add_ao_voltage_chan(self._ao(name), min_val=-top, max_val=top)
        t.timing.cfg_samp_clk_timing(self.TEST_HZ, sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=len(volts))
        t.out_stream.regen_mode = RegenerationMode.ALLOW_REGENERATION
        t.write(volts, auto_start=False)
        t.start()

    def _glide(self, volts):
        begin = self.piezo_rest_v if self.piezo_at is None else self.piezo_at
        for v in np.linspace(begin, volts, max(2, int(abs(volts - begin) / self.GLIDE_V) + 1)):
            self._volts(["piezo"], [v])
            time.sleep(self.GLIDE_S)
        self.piezo_at = volts

    def _test_off(self, key):
        hand, self.hand = self.hand, None
        name = key.split(".")[1]
        if name == "piezo":
            steps = [self._glide_back]
        elif name in ("galvo_x", "galvo_y"):
            steps = [lambda: self._volts([name], [float(self.s["galvo_park_v"])])]
        elif name == "shutter_line":
            steps = [lambda: self.set_shutter(False)]
        elif key.startswith("flicker."):
            steps = [lambda: self.monitor.steady(True)]
        else:
            steps = [lambda: write_lines([self._hand_line(key)], [False])]
        do_all(*([] if hand is None else [hand.end if isinstance(hand, Blinker) else hand.close]), *steps)

    def _glide_back(self):
        """From wherever the wave has ended, so the first step can be as large as the wave."""
        self._glide(self.piezo_rest_v)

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

    def _blade(self, is_open):
        write_lines([f"{self.s['device']}/{self.s['shutter_line']}"], [is_open])

    def set_shutter(self, is_open):
        self._blade(is_open)
        if is_open != self.is_open:  # the way of the blade; no frame is timed by this
            time.sleep(float(self.s["shutter_open_ms"]) / 1000)
        self.is_open = bool(is_open)

    def blink(self, seconds):
        """Without waiting for the blade: it is open again as soon as it can."""
        try:
            self._blade(False)
            time.sleep(seconds)
        finally:
            self._blade(True)

    def stop(self):
        try:
            self._stop_light()
        finally:
            # the beam moves until the blade is closed: it never stands still on the sample
            do_all(lambda: self.set_shutter(False), self._end_task,
                   lambda: self._volts(["galvo_y"], [float(self.s["galvo_park_v"])]), self._piezo_back)

    def _end_task(self):
        task, self.task = self.task, None
        if task is not None:
            task.close()

    def _piezo_back(self):
        if self.layered:  # from somewhere between the layers back to where they begin
            self.layered = False
            self._put_piezo(self.piezo_rest_v)
