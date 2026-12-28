"""MEMS mirror of a two-photon miniscope, and its focus lens, on one NI board.

One analog output task plays the sine of the fast axis, the slow axis and the lens (engine/twophoton/mems.py, lens.py). It waits for the start of the
analog inputs of the same board (drivers/digitizer/ni_analog.py) and has a whole share of their rate, so a pixel stays at its place.

The mirror must not start or stop at once: it would ring, and near its resonance it can break. So the samples are not repeated from memory, as with
galvos, but written by a thread mems.ahead_s ahead: the swing grows for mems.ramp_ms before the shutter opens (moving) and gets smaller after it has
closed. The thread has no part in the timing. If it cannot keep up, the board reports it and the scan ends with the shutter closed. The same thread
moves the lens: that takes effect with the next samples it writes, which is why the lens follows by mems.ahead_s while a scan runs.

The amplifier of the mirror (Mirrorcle PicoAmp, for example) is switched on with 0 V at its inputs when the program starts, and off with 0 V when it ends.
With the UCLA 2P Miniscope the driver of its lens does that (drivers/stage/varioptic_lens.py).
Its low pass filters need a clock: without it they let nothing through.

Not tried on hardware. CHECK on the first setup, before the mirror is connected, with an oscilloscope at the outputs:
- amplitudes, offsets and frequency are those of the data sheet of this very mirror (section mems of the rig file)
- the ramps at the start, at Stop, and when the program is closed; what happens when the program is ended in the task manager
- the clocks of the filters, and that the amplifier is off without the program
Then with the mirror, the laser blocked: how late it follows (mems.phase_us, then Phase offset (Line) in the window).
"""

import math
import threading
from collections import deque

import numpy as np

from ...engine.device import Need, Wire
from ...engine.twophoton import lens, mems
from ...engine.twophoton.devices import WORLD, do_all
from ...engine.twophoton.scan import MEMS, make_plan, waveforms_of
from .. import devices, needs as of_setup
from .ni_galvos import NiGalvos, same_rate


def _has_lens(cfg):
    """Also in the window for a new setup, where the settings of the devices are not applied yet."""
    device = devices("stage").get(cfg["hardware"].get("stage"))
    return lens.played(cfg) or (device is not None and device.driver == "focus_lens")


def _any_mirror(cfg):
    """The device in devices/ does not say which frequencies its mirror stands."""
    device = devices("scanner").get(cfg["hardware"].get("scanner"))
    return device is None or "min_hz" not in device.settings.get("mems", {})


PIXELS = 256  # in a line, as the published miniscopes have them


def _fits(cfg) -> tuple[float, float]:
    """(pixels that fit into a line with the chosen inputs, MS/s that are needed for PIXELS)."""
    lo, hi = (float(of_setup.value(cfg, "scanner", "mems", k)) for k in ("min_hz", "max_hz"))
    line_s, a_pixel = 1 / (lo + hi), float(cfg["mems"]["fill"]) * 2 / math.pi  # half a period; the mirror is fastest in the middle
    rate = float(of_setup.value(cfg, "digitizer", "digitizer", "input_rate_mhz")) * 1e6
    return a_pixel * line_s * rate, PIXELS / (a_pixel * line_s) / 1e6


def _rate_words(cfg) -> str:
    pixels, rate = _fits(cfg)
    return (f"Inputs with {rate:.2g} MS/s or more for each detector, to get {PIXELS} pixels into a line of this mirror, such as those of an NI PXIe-6386. "
            f"With the present rate of the inputs only {pixels:.0f} fit. The rate is entered with the lines.")


class NiMems(NiGalvos):
    """Shutter and monitor are those of NiResonant."""

    driver, title = "ni_mems", "MEMS mirror on an NI board"
    mirrors = (MEMS,)
    needs = (Need(_rate_words, lambda cfg, beside: _fits(cfg)[0] >= PIXELS, "digitizer",
                  applies=lambda cfg: not _any_mirror(cfg) and of_setup.is_there(cfg, "digitizer") and MEMS in of_setup.driver_of(cfg, "digitizer").mirrors),)
    wiring = (
        Wire("scanner.device", "Name in NI MAX", "board"),
        Wire("scanner.galvo_x", "Fast axis of the mirror", "ao"),
        Wire("scanner.galvo_y", "Slow axis of the mirror", "ao"),
        Wire("scanner.shutter_line", "Shutter of the imaging laser", "do", hint="Without a shutter the beam would stand still on the sample between scans"),
        Wire("mems.min_hz", "Lowest frequency that is allowed for this mirror (Hz)", "number", needed=_any_mirror),
        Wire("mems.max_hz", "Highest frequency that is allowed for this mirror (Hz)", "number", needed=_any_mirror),
        Wire("mems.frequency_hz", "Frequency of the fast axis (Hz)", "number", hint="As the maker or the authors of the microscope say for this mirror"),
        Wire("mems.fast_v", "Fast axis, amplitude for the full field (V)", "number", hint="At the input of the mirror's amplifier, from the data sheet of this mirror"),
        Wire("mems.slow_first_v", "Slow axis at the first line (V)", "number"),
        Wire("mems.slow_last_v", "Slow axis at the last line (V)", "number"),
        Wire("mems.fast_limit_v", "Most that the fast axis may get (± V)", "number", hint="Refused above: more can break the mirror"),
        Wire("mems.slow_limit_v", "Most that the slow axis may get (± V)", "number"),
        Wire("mems.enable_line", "Switches the mirror's amplifier on", "do", needed=False),
        Wire("mems.fast_filter", "Clock of the amplifier's filter, fast axis", "counter", needed=False, gives=True, hint="Without a clock a PicoAmp lets nothing through"),
        Wire("mems.fast_filter_hz", "Its frequency (Hz)", "number", needed=False, hint="60 times the limit of the filter with a PicoAmp"),
        Wire("mems.slow_filter", "Clock of the amplifier's filter, slow axis", "counter", needed=False, gives=True),
        Wire("mems.slow_filter_hz", "Its frequency (Hz), slow axis", "number", needed=False),
        Wire("scanner.piezo", "Focus lens", "ao", needed=_has_lens, hint="Input of the lens driver"),
        Wire("flicker.line", "Monitor on or dark", "do_timed", needed=False),
        Wire("flicker.inverted_line", "Monitor on or dark, inverted", "do_timed", needed=False, hint="For a projector"),
    )
    STEP_S = 0.05  # written at once

    def __init__(self, cfg, world=None):
        super().__init__(cfg, world)
        self.m, self.has_lens = cfg["mems"], lens.played(cfg)
        self.clocks, self.trouble, self.calm = [], "", False  # calm: a time series, nobody moves the lens soon
        self._thread, self._ending = None, threading.Event()
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ on and off
    def open(self):
        self.check_mirrors()
        self.need(self.s, "scanner", "device", "galvo_x", "galvo_y", "shutter_line", *(["piezo"] if self.has_lens else []))
        self.need(self.m, "mems", *mems.ASSUMED)
        filters = [(c, hz) for c, hz in ((self.m[f"{a}_filter"], self.m[f"{a}_filter_hz"]) for a in ("fast", "slow")) if c or hz]
        if any(not c or not hz for c, hz in filters):
            raise RuntimeError("each filter clock of the mirror needs a counter and a frequency (mems.fast_filter, fast_filter_hz and those of the slow axis)")
        waveforms_of(self.cfg, make_plan(self.cfg))  # refused now, before anything gets a voltage
        rest = lens.rest_um(self.cfg) if self.has_lens else 0.0
        import nidaqmx.system
        product = nidaqmx.system.Device(self.s["device"]).product_type
        self.check_identity(product)
        self.label = f"NI {product} ({self.s['device']}), MEMS mirror"
        self.connected = True
        self.set_shutter(False)
        self._mirror_at_zero()
        for counter, hz in filters:
            self._filter_clock(counter, float(hz))
        self._enable(True)
        if self.has_lens:
            self._volts(["piezo"], [lens.volts(self.cfg, rest)])
            self._tell(focus=rest, focus_at=rest, focus_live=1)

    def close(self):
        try:
            if self.connected:
                self._tell(focus_live=0)
                do_all(self.tests_off, self.stop, lambda: self._enable(False), self._filters_off, self.monitor.close)
        finally:
            self.connected = False

    def _range(self, name):
        if name == "piezo":
            return max(abs(float(self.cfg["lens"][e])) for e in ("lowest_v", "highest_v")) if self.has_lens else super()._range(name)
        return max(1.0, float(self.m["fast_limit_v" if name == "galvo_x" else "slow_limit_v"]))

    def _mirror_at_zero(self):
        self._volts(["galvo_x", "galvo_y"], [0.0, 0.0])
        self._tell(mirror_zero=1)

    def _enable(self, on):
        if not self.m["enable_line"]:
            return
        import nidaqmx
        with nidaqmx.Task() as t:
            t.do_channels.add_do_chan(f"{self.s['device']}/{self.m['enable_line']}")
            t.write(bool(on), auto_start=True)

    def _amplifier_on(self):
        """An error if it is another driver that switches it, and it is off: the beam would stand still."""
        if self.m["enabled_by_lens"] and (self.world is None or not self.world[WORLD.index("mirror_on")]):
            raise RuntimeError("the amplifier of the mirror is off. The focus lens switches it on: connect that first (Devices page).")

    def _filter_clock(self, counter, hz):
        import nidaqmx
        from nidaqmx.constants import AcquisitionType
        t = nidaqmx.Task()
        self.clocks.append(t)
        t.co_channels.add_co_pulse_chan_freq(f"{self.s['device']}/{counter}", freq=hz, duty_cycle=0.5)
        t.timing.cfg_implicit_timing(sample_mode=AcquisitionType.CONTINUOUS)
        t.start()

    def _filters_off(self):
        while self.clocks:
            self.clocks.pop().close()

    # ------------------------------------------------------------------ a scan
    def start(self, plan, pulses=None):
        """Armed: everything moves when the analog inputs start."""
        import nidaqmx
        from nidaqmx.constants import AcquisitionType, RegenerationMode
        if pulses is not None:
            raise RuntimeError("pulses of the opto laser are not possible yet with a MEMS mirror")
        self._end_task()
        self._amplifier_on()
        self.plan, self.per_line = plan, plan.line_samples // mems.PER_OUTPUT
        wave = waveforms_of(self.cfg, plan)
        rate = mems.rate_hz(self.cfg) / mems.PER_OUTPUT
        self.wave = np.stack([wave["galvo_x"], wave["galvo_y"]])
        self.round = self.wave.shape[1]
        self.lens_v = None
        if self.has_lens:
            self.need(self.s, "scanner", "piezo")
            self.focus = float(self.world[WORLD.index("focus")])
            lens.check_planes(self.cfg, plan, self.focus)
            self.lens_v = lens.samples(self.cfg, plan, self.focus, self.per_line, self.round // (plan.swept_lines * plan.layers * self.per_line))
        elif "piezo" in wave:
            self.need(self.s, "scanner", "piezo")
            self.lens_v = wave["piezo"]
            self.piezo_rest_v, self.layered, self.piezo_at = plan.piezo_offset_v, True, None
        elif self.s["piezo"]:
            self._put_piezo(plan.piezo_v[0])
        self._tell(mirror_zero=0)
        self.length = max(1, round(float(self.m["ramp_ms"]) / 1000 * rate))  # of the ramps
        self.down = None  # the sample with which the swing begins to get smaller
        self.sent, self.trouble, self.moves = 0, "", deque()
        self._ending.clear()
        self.chunk = max(1, int(self.STEP_S * rate))
        room = max(2 * self.chunk, int(float(self.m["ahead_recording_s" if self.calm else "ahead_s"]) * rate))
        t = self.task = nidaqmx.Task()
        for k in ("galvo_x", "galvo_y", *([] if self.lens_v is None else ["piezo"])):
            t.ao_channels.add_ao_voltage_chan(self._ao(k), min_val=-self._range(k), max_val=self._range(k))
        t.timing.cfg_samp_clk_timing(rate, sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=room)
        same_rate(t, rate, "digitizer.input_rate_mhz")
        t.triggers.start_trigger.cfg_dig_edge_start_trig(f"/{self.s['device']}/ai/StartTrigger")
        t.out_stream.output_buf_size = room
        t.out_stream.regen_mode = RegenerationMode.DONT_ALLOW_REGENERATION
        t.write(self._next(room), auto_start=False)
        t.start()
        self._thread = threading.Thread(target=self._feed, args=(t,), name="MEMS mirror", daemon=True)
        self._thread.start()

    def _next(self, count):
        """The samples that follow those that were sent."""
        at = np.arange(self.sent, self.sent + count) % self.round
        swing = mems.ramp(self.sent, count, self.length)
        if self.down is not None:
            swing = swing * (1 - mems.ramp(self.sent - self.down, count, self.length))
        rows = [self.wave[0, at] * swing, self.wave[1, at] * swing]
        if self.lens_v is not None:
            v = self.lens_v[at]
            if self.has_lens and self._new_focus():
                v = v + (self.lens_v[at] - v) * mems.ramp(0, count, count)  # no jump
                self.moves.append((self.sent + count, self.focus))
            rows.append(v)
        self.sent += count
        return np.ascontiguousarray(np.stack(rows))

    def _new_focus(self) -> bool:
        """Has the lens another place to go to? One that it cannot reach with all planes is not taken: it then does not arrive."""
        wanted = float(self.world[WORLD.index("focus")])
        if wanted == self.focus:
            return False
        try:
            lens.check_planes(self.cfg, self.plan, wanted)
        except ValueError:
            return False
        self.focus = wanted
        self.lens_v = lens.samples(self.cfg, self.plan, wanted, self.per_line, self.round // (self.plan.swept_lines * self.plan.layers * self.per_line))
        return True

    def _feed(self, task):
        try:
            while True:
                task.is_task_done()  # raises what went wrong on the board
                self._amplifier_on()
                done = task.out_stream.total_samp_per_chan_generated
                while self.moves and done >= self.moves[0][0]:
                    self._tell(focus_at=self.moves.popleft()[1])
                if self._ending.is_set() and self.down is None:
                    self.down = self.sent
                if self.down is not None and done >= self.down + self.length:
                    return
                while task.out_stream.space_avail >= self.chunk:
                    task.write(self._next(self.chunk), auto_start=False)
                self._ending.wait(self.STEP_S / 4) if self.down is None else threading.Event().wait(self.STEP_S / 4)
        except Exception as error:
            self.trouble = f"The MEMS mirror stopped: {error}"

    @property
    def problem(self):
        return self.trouble

    def moving(self):
        """It swings fully."""
        return self.task is not None and self.task.out_stream.total_samp_per_chan_generated >= self.length

    def rest(self):
        """Between scans the lens follows, too."""
        if self.has_lens and self.connected and self.task is None and self.world is not None:
            wanted = float(self.world[WORLD.index("focus")])
            if wanted != float(self.world[WORLD.index("focus_at")]):
                self._volts(["piezo"], [lens.volts(self.cfg, wanted)])
                self._tell(focus_at=wanted)

    def _end_task(self):
        """The swing gets smaller, then the task ends. After a failure of the task there is nothing left to be played."""
        task = self.task
        if task is None:
            return
        self._ending.set()
        try:
            begun = not self.trouble and task.out_stream.total_samp_per_chan_generated > 0
        except Exception:  # it has failed, and the thread has not seen that yet. The task must be closed all the same: only then the mirror gets 0 V
            begun = False
        if self._thread is not None:
            ahead = float(self.m["ahead_recording_s" if self.calm else "ahead_s"])
            self._thread.join(timeout=ahead + float(self.m["ramp_ms"]) / 1000 + 2 if begun else 0.2)
        self.task = self._thread = None
        try:
            task.close()
        finally:
            if self.has_lens and self.moves:  # on their way when it ended; rest() puts the lens where it was wanted last
                self.moves.clear()
                self._tell(focus_at=float("nan"))

    def stop(self):
        """The light first."""
        do_all(lambda: self.set_shutter(False), self._end_task, self._mirror_at_zero, self._piezo_back, self.rest)
