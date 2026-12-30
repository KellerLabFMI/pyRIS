"""NI X-series boards (e.g. PCIe-6321/6343 via nidaqmx):
  - analog output task (galvo x, galvo y[, laser power]) with a continuous sample clock
  - digital output task on one hardware-timed port (port0), clocked by the AO sample
    clock, so every TTL and galvo sample share one clock
    (a rig without opto stimulation has no galvos: the digital task then runs on its own clock
    and the analog outputs are not touched)
  - no regeneration: the samples are streamed in chunks from the Generator while the
    board plays them (buffer of a few seconds), so any recording length works
  - any underflow is an error: outputs are made safe and the run is reported as failed
  - optional: one counter per camera counts the rising edges of the camera's exposure output
    (board.camera_exposure_in), sampled on the same clock, so every exposure gets a board tick
    and is matched to the trigger that started it (exposure_log.py)
  - with a camera that runs at its own rate (board.frames_started_by: camera) the digital task is clocked by a counter
    instead: each rising edge of the camera's exposure output makes it give as many ticks as a frame's LED pattern has
    samples (NiBoard._hw_follow). The same way as the monitor flicker of the two-photon engine
  - boards that set their digital lines only by software (USB-6001, USB-6009): with a camera that runs at its own rate, one
    LED that stays on and the start signal. Only the lines that are entered are then outputs, the others are not touched
"""

from __future__ import annotations

import time

import numpy as np

from ...engine.board import Board, exposure_inputs
from ...engine.config import START_OUT, camera_timed, leds_apart, plays_opto
from ...engine.device import Wire
from ...engine.exposure_log import edge_ticks
from ...engine.waveforms import Generator


def _exposure_needed(cfg: dict) -> bool:
    """One light can stay on during the whole recording: then nothing has to follow the camera."""
    return camera_timed(cfg) and not leds_apart(cfg) and cfg["acquisition"]["channel_mode"] == "multiplexed"


def _own_light(cfg: dict) -> bool:
    """A miniscope starts its frames itself and has its own light: the board only gives signals to others."""
    return (cfg.get("rig") or {}).get("engine") == "miniscope"


class NiBoard(Board):
    """Not yet run on the rig. Points to check there are marked CHECK."""

    driver, title = "ni", "NI board"
    note = ("pyRIS sets all lines of port0 of this board as outputs, also those it does not use: nothing that sends a signal may be plugged "
            "into port0. On a board without a clock for its digital lines (USB-6001, USB-6009) only the lines entered here are outputs.")
    wiring = (
        Wire("board.device", "Name in NI MAX", "board"),
        Wire("board.frames_started_by", "Each frame is started by", "choice", start=True, applies=lambda cfg: not _own_light(cfg),
             options=(("board", "the board, on the camera's trigger input"), ("camera", "the camera itself, at its own rate"))),
        Wire("board.camera_trigger_lines.*", "Trigger input of the camera", "do_timed", applies=lambda cfg: not camera_timed(cfg)),
        Wire("board.camera_exposure_in.*", "Exposure output of the camera", "terminal", needed=_exposure_needed, applies=lambda cfg: not _own_light(cfg),
             hint="A PFI input of this board. It switches the LEDs of a camera that runs at its own rate, and finds lost frames"),
        Wire("leds.*.do_line", "TTL input of the light", "do_timed", applies=lambda cfg: not leds_apart(cfg) and not _own_light(cfg)),
        Wire("shutters.*.line", "TTL input of the shutter", "do_timed"),
        Wire("board.laser_line", "TTL input of the opto laser", "do_timed", applies=plays_opto),
        Wire("board.galvo_x", "Galvo x", "ao", applies=plays_opto),
        Wire("board.galvo_y", "Galvo y", "ao", applies=plays_opto),
        Wire("board.recording_trigger_line", START_OUT, "do_timed", needed=False, hint="High during a recording: the auxiliary recorder follows it"),
        Wire("board.acquisition_active_line", "Acquisition active", "do_timed", needed=False, hint="High while frames are taken in a recording"),
        Wire("board.frame_marker_line", "Any camera exposing", "do_timed", needed=False),
    )
    label = "NI board"

    def __init__(self, cfg: dict, exposure_queues=None, **_):
        super().__init__(cfg, exposure_queues)
        self.nidaqmx = None
        self.dev = str(cfg["board"]["device"])
        lp = cfg["laser"]
        self.opto = plays_opto(cfg)
        self.power_line = lp.get("analog_line") if self.opto and lp.get("power_control") == "analog" else None
        self.focus_line = cfg["focus"]["analog_line"]

    def _ao_names(self):
        b, lines = self.cfg["board"], []
        if self.opto:
            lines = [b["galvo_x"], b["galvo_y"], *([self.power_line] if self.power_line else [])]
        return [f"{self.dev}/{x}" for x in (*lines, *([self.focus_line] if self.focus_line else []))]  # the focus is always the last

    def _hw_open(self):
        import nidaqmx
        import nidaqmx.system
        self.nidaqmx = nidaqmx
        try:
            product = nidaqmx.system.Device(self.dev).product_type
        except Exception:
            # NI MAX gave the board another name. Only a board of the defined model is taken instead: the outputs
            # of any other board may belong to another program.
            names = [d.name for d in nidaqmx.system.System.local().devices
                     if self.match and self.match.lower() in d.product_type.lower()]
            if len(names) != 1:
                raise
            self.dev = names[0]
            product = nidaqmx.system.Device(self.dev).product_type
        self.check_identity(product)
        try:  # CHECK on the rig: asked from every board at its start
            fastest = float(nidaqmx.system.Device(self.dev).do_max_rate)
        except Exception:
            fastest = 0.0  # boards such as USB-6001 or USB-6211 set their digital lines only by software
        if fastest < self.rate:
            if not camera_timed(self.cfg) or self.opto or self.lines.marker is not None:
                raise RuntimeError(f"NI {product} ({self.dev}) cannot play digital lines from a hardware clock at "
                                   f"{self.rate / 1000:g} kHz, which the triggers and LEDs need. X series boards can, "
                                   "for example USB-6343 or PCIe-6321.")
            self.clocked = False
        self.pulled_up = any(model in product for model in ("6008", "6009"))  # their lines are open collector outputs unless told otherwise
        self.label = f"NI {product} ({self.dev})" + ("" if self.clocked else ", lines set by software: one LED that stays on")

    def _hw_close(self):
        pass

    def _by_software(self):
        """A task with the lines that are entered, and no others. Its write() takes one value for each."""
        from nidaqmx.constants import DigitalDriveType, LineGrouping
        do = self.nidaqmx.Task("pyris_lines")
        try:
            for bit in sorted(self.lines.used()):
                channel = do.do_channels.add_do_chan(f"{self.dev}/port0/line{bit}", line_grouping=LineGrouping.CHAN_PER_LINE)
                if self.pulled_up:  # otherwise only its resistor of 4.7 kOhm gives the high level, too little for some LED drivers
                    channel.do_output_drive_type = DigitalDriveType.ACTIVE_DRIVE
        except Exception:
            do.close()
            raise
        return do

    def _put(self, do, word: int) -> None:
        values = [bool(word >> bit & 1) for bit in sorted(self.lines.used())]
        do.write(values if len(values) > 1 else values[0], auto_start=True)

    def _hw_static(self, word, galvo):
        if not self.clocked:
            if self.lines.used():
                with self._by_software() as do:
                    self._put(do, word)
            return
        nidaqmx = self.nidaqmx
        from nidaqmx.constants import LineGrouping

        def digital():
            with nidaqmx.Task() as do:
                do.do_channels.add_do_chan(f"{self.dev}/port0", line_grouping=LineGrouping.CHAN_FOR_ALL_LINES)
                do.write(int(word), auto_start=True)

        def analog():
            names = self._ao_names()
            if not names:
                return
            with nidaqmx.Task() as ao:
                for name in names:
                    ao.ao_channels.add_ao_voltage_chan(name, min_val=-10.0, max_val=10.0)
                # galvos, and the laser power command (if analog): 0 V unless the laser is on by hand
                volts = [float(galvo[0]), float(galvo[1]), *([self.static["power_v"]] if self.power_line else [])] if self.opto else []
                if self.focus_line:
                    volts.append(float(self.focus_row(None, 0, 1)[0]))
                ao.write(volts if len(volts) > 1 else volts[0], auto_start=True)
        # light off first, whatever happens with the analog outputs; light on only once the galvos are there
        first, then = (analog, digital) if self.static["laser"] else (digital, analog)
        first()
        then()

    def _hw_galvos(self):
        """The board measures its own analog outputs (internal channels of X and M series). Asked only if a largest step is entered, when the
        board opens and after a run that was stopped. CHECK on the rig."""
        b = self.cfg["board"]
        try:
            with self.nidaqmx.Task() as ai:
                for name in (b["galvo_x"], b["galvo_y"]):
                    ai.ai_channels.add_ai_voltage_chan(f"{self.dev}/_{name}_vs_aognd", min_val=-10.0, max_val=10.0)
                x, y = ai.read()
                return float(x), float(y)
        except Exception:  # a board without them, or its inputs are in use: the last known place holds
            return None

    def _hw_play(self, gen: Generator) -> None:
        if not self.clocked:
            with self._by_software() as do:
                self._play_by_software(gen, lambda word: self._put(do, word))
            return
        nidaqmx = self.nidaqmx
        from nidaqmx.constants import AcquisitionType, LineGrouping, RegenerationMode
        from nidaqmx.stream_writers import AnalogMultiChannelWriter, DigitalSingleChannelWriter

        b = self.cfg["board"]
        chunk = int(self.rate * float(b["chunk_s"]))
        buf = max(3 * chunk, int(self.rate * float(getattr(gen, "buffer_s", None) or b["buffer_s"])))
        total = gen.total_ticks
        ao_names = self._ao_names()
        do = nidaqmx.Task("pyris_do")
        ao = nidaqmx.Task("pyris_ao") if ao_names else None
        # one task owns the sample clock and is started last; everything else runs on that clock.
        # CHECK on a rig without opto: digital output on its own clock, and counters on do/SampleClock
        master = ao or do
        clock = f"/{self.dev}/{'ao' if ao else 'do'}/SampleClock"
        # exposure outputs: one buffered edge counter per wired camera, sampled on the same clock, so
        # sample i of a counter is board tick i (CHECK on the rig: first sample at tick 0 or 1)
        counters = {}
        ctr_names = list(b.get("exposure_counters") or ["ctr0", "ctr1", "ctr2", "ctr3"])
        try:
            from nidaqmx.constants import Edge
            for i, cam in enumerate(sorted(self._matchers)):
                t = nidaqmx.Task(f"pyris_exp{cam}")
                counters[cam] = [t, 0, 0]  # task, samples read, last count
                ch = t.ci_channels.add_ci_count_edges_chan(f"{self.dev}/{ctr_names[i]}", edge=Edge.RISING,
                                                           initial_count=0)
                ch.ci_count_edges_term = f"/{self.dev}/{exposure_inputs(self.cfg)[cam]}"
                t.timing.cfg_samp_clk_timing(self.rate, source=clock,
                                             sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=buf)
        except Exception:
            for t in (ao, do, *[st[0] for st in counters.values()]):
                if t is not None:
                    t.close()
            raise

        def read_counters():
            for cam, st in counters.items():
                t = st[0]
                n = t.in_stream.avail_samp_per_chan
                if n <= 0:
                    continue
                counts = np.asarray(t.read(number_of_samples_per_channel=n), dtype=np.int64)
                ticks, st[2] = edge_ticks(counts, st[1], st[2])
                st[1] += len(counts)
                self._exp_edges(cam, ticks)
        try:
            aw = None
            if ao is not None:
                for name in ao_names:
                    ao.ao_channels.add_ao_voltage_chan(name, min_val=-10.0, max_val=10.0)
                ao.timing.cfg_samp_clk_timing(self.rate, sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=buf)
                ao.out_stream.regen_mode = RegenerationMode.DONT_ALLOW_REGENERATION
                ao.out_stream.output_buf_size = buf
                aw = AnalogMultiChannelWriter(ao.out_stream, auto_start=False)
            # CHECK: port0 width on the rig's board (8 lines on 6321, 32 on 6343)
            do.do_channels.add_do_chan(f"{self.dev}/port0", line_grouping=LineGrouping.CHAN_FOR_ALL_LINES)
            do.timing.cfg_samp_clk_timing(self.rate, **({"source": clock} if ao is not None else {}),
                                          sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=buf)
            do.out_stream.regen_mode = RegenerationMode.DONT_ALLOW_REGENERATION
            do.out_stream.output_buf_size = buf
            dw = DigitalSingleChannelWriter(do.out_stream, auto_start=False)

            pos = 0

            def write(n):
                nonlocal pos
                d, a = gen.chunk(pos, n)
                dw.write_many_sample_port_uint32(np.ascontiguousarray(d, dtype=np.uint32), timeout=10.0)
                if aw is not None:
                    rows = len(ao_names) - bool(self.focus_line)
                    a = a[:rows]  # the function generator also gives a power, which not every rig has
                    if len(a) < rows:  # a run without the laser: its power command stays 0 V
                        a = np.vstack([a, np.zeros((rows - len(a), n))])
                    if self.focus_line:
                        a = np.vstack([a, self.focus_row(gen, pos, n)])
                    aw.write_many_sample(np.ascontiguousarray(a, dtype=np.float64), timeout=10.0)
                pos += n

            write(buf)  # pre-fill; the tail of a finite run is safe samples (all low, parked)
            for t, _, _ in counters.values():
                t.start()  # waits for the sample clock
            if ao is not None:
                do.start()  # waits for the AO sample clock
            master.start()
            self.playing.set()
            while not self._stop.is_set():
                generated = master.out_stream.total_samp_per_chan_generated
                self.ticks_done = min(generated, total) if total is not None else generated
                read_counters()
                if total is not None and generated >= total:
                    break
                space = master.out_stream.space_avail
                if space >= chunk:
                    write(chunk)
                else:
                    time.sleep(chunk / self.rate / 4)
            time.sleep(0.01)
            read_counters()  # the last exposures
        finally:
            for task in (ao, do, *[st[0] for st in counters.values()]):
                if task is None:
                    continue
                try:
                    task.stop()
                except Exception:
                    pass
                task.close()

    def _hw_follow(self, gen) -> None:
        """No software is between an exposure and its light: the counter starts by itself at each edge of the exposure
        output, and the digital task takes its next samples from the buffer at the counter's ticks. This loop only
        fills the buffer and looks at what has happened.

        CHECK on the rig with an oscilloscope: the first sample one tick after the edge (ExposureClocked.FIRST), and
        that the lines keep their state between the bursts and when the task starts."""
        if not self.clocked:
            raise RuntimeError("this board has no clock for its digital lines: it cannot switch an LED with the frames.")
        nidaqmx = self.nidaqmx
        from nidaqmx.constants import AcquisitionType, Edge, LineGrouping, RegenerationMode
        from nidaqmx.stream_writers import DigitalSingleChannelWriter

        b = self.cfg["board"]
        exposure = f"/{self.dev}/{exposure_inputs(self.cfg)[gen.follows]}"
        ctr_names = list(b.get("exposure_counters") or [])
        if len(ctr_names) < 2:
            raise RuntimeError("Two counters are needed to follow a camera (board.exposure_counters).")
        n, tick = gen.burst_ticks, 1.0 / self.rate
        per_chunk = max(1, int(float(b["chunk_s"]) * self.rate / gen.period_ticks))
        buf = n * max(4 * per_chunk, int(float(b["buffer_s"]) * self.rate / gen.period_ticks))
        self._hw_static(gen.waiting_word(), self.park)
        self._stop.wait(gen.lines.shutter_preroll_s())
        tasks = []

        def task(name):
            tasks.append(nidaqmx.Task(name))
            return tasks[-1]
        try:
            # the time of each exposure: its edge takes the count of the board's own 100 kHz clock
            times = task("pyris_exposures")
            ch = times.ci_channels.add_ci_count_edges_chan(f"{self.dev}/{ctr_names[1]}", edge=Edge.RISING, initial_count=0)
            ch.ci_count_edges_term = f"/{self.dev}/100kHzTimebase"
            times.timing.cfg_samp_clk_timing(1000.0, source=exposure, sample_mode=AcquisitionType.CONTINUOUS,
                                             samps_per_chan=10000)
            # the clock of the LED patterns: n ticks for each edge
            clock = task("pyris_burst")
            ch = clock.co_channels.add_co_pulse_chan_time(f"{self.dev}/{ctr_names[0]}", initial_delay=tick,
                                                          low_time=tick / 2, high_time=tick / 2)
            ch.co_enable_initial_delay_on_retrigger = True
            clock.timing.cfg_implicit_timing(sample_mode=AcquisitionType.FINITE, samps_per_chan=n)
            clock.triggers.start_trigger.cfg_dig_edge_start_trig(exposure)
            clock.triggers.start_trigger.retriggerable = True

            do = task("pyris_do")
            do.do_channels.add_do_chan(f"{self.dev}/port0", line_grouping=LineGrouping.CHAN_FOR_ALL_LINES)
            do.timing.cfg_samp_clk_timing(self.rate, source=f"/{self.dev}/{ctr_names[0].capitalize()}InternalOutput",
                                          sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=buf)
            do.out_stream.regen_mode = RegenerationMode.DONT_ALLOW_REGENERATION
            do.out_stream.output_buf_size = buf
            dw = DigitalSingleChannelWriter(do.out_stream, auto_start=False)

            written = 0

            def write(k):
                nonlocal written
                dw.write_many_sample_port_uint32(np.ascontiguousarray(gen.bursts(written, k), dtype=np.uint32), timeout=10.0)
                written += k

            write(buf // n)
            do.start()
            times.start()
            clock.start()  # last: the first exposure finds the lines ready
            self.playing.set()
            behind = 0
            while not self._stop.is_set():
                got = times.in_stream.avail_samp_per_chan
                counts = times.read(number_of_samples_per_channel=got) if got else []
                played = int(do.out_stream.total_samp_per_chan_generated)
                self._follow(gen, [round(c * self.rate / 1e5) for c in counts], played // n)
                if gen.total_ticks is not None and played >= gen.total_ticks:
                    break
                # as many patterns as exposures, or the channels would no longer be known
                behind = behind + 1 if self._follower.bursts != -(-played // n) else 0
                if behind > 50:
                    raise RuntimeError(f"{self._follower.bursts} exposures came in, but {-(-played // n)} LED patterns were "
                                       "played: the counters do not agree about the exposure output")
                if do.out_stream.space_avail >= per_chunk * n:
                    write(per_chunk)
                else:
                    self._stop.wait(0.01)
        finally:
            for t in reversed(tasks):
                try:
                    t.stop()
                except Exception:
                    pass
                t.close()
