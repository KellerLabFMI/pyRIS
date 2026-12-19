"""The board: master clock for camera triggers, LED TTLs, laser TTL and galvo voltages.

NiBoard (NI X-series, e.g. PCIe-6321/6343 via nidaqmx):
  - analog output task (galvo x, galvo y[, laser power]) with a continuous sample clock
  - digital output task on one hardware-timed port (port0), clocked by the AO sample
    clock, so every TTL and galvo sample share one clock
  - no regeneration: the samples are streamed in chunks from the Generator while the
    board plays them (buffer of a few seconds), so any recording length works
  - any underflow is an error: outputs are made safe and the run is reported as failed
  - optional: one counter per camera counts the rising edges of the camera's exposure output
    (board.camera_exposure_in), sampled on the same clock, so every exposure gets a board tick
    and is matched to the trigger that started it (exposure_log.py)
SimulatedBoard plays the same Generator in real time and tells the simulated cameras
what light each frame saw.
"""

from __future__ import annotations

import threading
import time

import numpy as np

from .exposure_log import ExposureMatcher, edge_ticks
from .waveforms import Generator, OutputLines


def exposure_inputs(cfg: dict) -> list[str]:
    """Counter input terminal of each camera's exposure output ('' = not wired)."""
    ins = list(cfg["board"].get("camera_exposure_in") or [])
    return [str(ins[i]).strip() if i < len(ins) and ins[i] else "" for i in range(len(cfg["cameras"]))]


class Board:
    def __init__(self, cfg: dict, exposure_queues=None):
        self.cfg = cfg
        self.exposure_queues = list(exposure_queues or [])
        self.exposure_report = {}
        self._matchers = {}
        self.lines = OutputLines.from_config(cfg)
        self.rate = float(cfg["board"]["sample_rate_hz"])
        self.park = tuple(float(v) for v in cfg["galvo"]["park_v"])
        self.limit = float(cfg["galvo"]["limit_v"])
        self.ticks_done = 0
        self.total = None
        self.running = False
        self.error = None
        self._stop = threading.Event()
        self._thread = None
        self.static = {"leds": [False] * len(self.lines.led), "laser": False, "galvo": self.park,
                       "shutters": self._closed_shutters()}
        self._gen = None

    def _closed_shutters(self) -> dict:
        return {n: False for n, sh in self.lines.shutters.items() if sh["mode"] == "manual"}

    # --- common -----------------------------------------------------------
    def open(self) -> str:
        self._hw_open()
        self.make_safe()
        return self.label

    def close(self) -> None:
        try:
            self.stop()
            self.make_safe()
        finally:
            self._hw_close()

    def run(self, gen: Generator, on_done=None) -> None:
        if self.running:
            raise RuntimeError("The board is already running.")
        self.ticks_done = 0
        self.total = gen.total_ticks
        self.error = None
        self._stop.clear()
        self.running = True
        gen.manual_shutter_word = self.lines.shutter_word([n for n, o in self.static["shutters"].items() if o])
        self._gen = gen
        self._exp_start(gen)

        def target():
            try:
                self._hw_play(gen)
            except Exception as error:  # report, then make safe
                self.error = f"{type(error).__name__}: {error}"
            finally:
                try:
                    self._exp_end(gen)
                except Exception as error:
                    self.error = (self.error or "") + f" / exposure log: {error}"
                self.running = False
                self._gen = None
                try:
                    # a normal end keeps the manual shutters as the user set them; an error closes them
                    self.make_safe(keep_shutters=self.error is None)
                except Exception as error:
                    self.error = (self.error or "") + f" / make_safe failed: {error}"
                if on_done:
                    on_done(self.error)

        self._thread = threading.Thread(target=target, name="board", daemon=True)
        self._thread.start()

    # --- exposure log ---------------------------------------------------------
    def _exp_start(self, gen: Generator) -> None:
        """Matchers for the cameras whose exposure output is wired, for runs that ask for it."""
        self._matchers = {}
        self.exposure_report = {}
        wanted = getattr(gen, "exposure_log", ()) or ()
        ins = exposure_inputs(self.cfg)
        tol = int(round(float(self.cfg["board"].get("exposure_match_us", 500)) * 1e-6 * self.rate))
        delay = int(round(float(self.cfg["sensor"].get("trigger_delay_us", 0)) * 1e-6 * self.rate))
        for cam in wanted:
            if cam < len(ins) and ins[cam] and cam < len(self.exposure_queues) and self.exposure_queues[cam]:
                self._matchers[cam] = ExposureMatcher(gen, cam, tol, delay)

    def _exp_edges(self, cam: int, ticks) -> None:
        m = self._matchers.get(cam)
        if m is None or not len(ticks):
            return
        pairs = m.match(ticks)
        if pairs:
            self.exposure_queues[cam].put(("exp", pairs))

    def _exp_end(self, gen: Generator) -> None:
        done = self.ticks_done
        for cam, m in self._matchers.items():
            o_max = int(m.offsets.max()) if len(m.offsets) else 0
            cycles = max(0, (done - gen.preroll - o_max + gen.s.cycle_ticks - 1) // gen.s.cycle_ticks)
            if gen.n_cycles is not None:
                cycles = min(cycles, gen.n_cycles)
            sent = cycles * len(m.offsets)
            missed = m.missed(sent)
            self.exposure_report[cam] = {"exposures": m.matched, "triggers": sent, "missed": missed[:200],
                                         "n_missed": len(missed), "unexpected": len(m.unexpected)}
            self.exposure_queues[cam].put(("end", {"exposures": m.matched, "cycles": int(cycles)}))
        self._matchers = {}

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    def set_static(self, leds=None, laser=None, galvo=None) -> None:
        """Untimed outputs, for aiming and testing. Refused while a run is playing."""
        if self.running:
            raise RuntimeError("Stop the acquisition first.")
        if leds is not None:
            self.static["leds"] = [bool(x) for x in leds]
        if laser is not None:
            self.static["laser"] = bool(laser)
        if galvo is not None:
            x, y = float(galvo[0]), float(galvo[1])
            if abs(x) > self.limit or abs(y) > self.limit:
                raise ValueError(f"Galvo position {x:.3f}, {y:.3f} V is outside ±{self.limit} V.")
            self.static["galvo"] = (x, y)
        self._hw_static(self._static_word(), self.static["galvo"])

    def set_shutters(self, states: dict) -> None:
        """Open (True) or close manual shutters. While a run plays, the change reaches the outputs
        with the next chunk of samples written to the board (within board.buffer_s)."""
        for name, on in states.items():
            sh = self.lines.shutters.get(name)
            if sh is None:
                raise ValueError(f"No shutter called {name}.")
            if sh["mode"] != "manual":
                raise ValueError(f"Shutter {name} opens automatically during acquisition.")
            self.static["shutters"][name] = bool(on)
        if self.running and self._gen is not None:
            self._gen.manual_shutter_word = self.lines.shutter_word(
                [n for n, o in self.static["shutters"].items() if o])
        else:
            self._hw_static(self._static_word(), self.static["galvo"])

    def make_safe(self, keep_shutters: bool = False) -> None:
        """All TTLs low (LEDs and laser off, shutters closed unless kept), galvos parked."""
        shutters = dict(self.static.get("shutters", {})) if keep_shutters else self._closed_shutters()
        self.static = {"leds": [False] * len(self.lines.led), "laser": False, "galvo": self.park,
                       "shutters": shutters}
        self._hw_static(self._static_word(), self.park)

    def _static_word(self) -> int:
        word = 0
        for i, on in enumerate(self.static["leds"]):
            if on and self.lines.led[i] is not None:
                word |= 1 << self.lines.led[i]
        if self.static["laser"] and self.lines.laser is not None:
            word |= 1 << self.lines.laser
        word |= self.lines.shutter_word([n for n, o in self.static.get("shutters", {}).items() if o])
        # an automatic shutter also opens for a source switched on by hand (aiming, LED test)
        on = {f"led:{j}" for j, v in enumerate(self.static["leds"]) if v}
        if self.static["laser"]:
            on.add("laser")
        word |= self.lines.shutter_word([n for n, sh in self.lines.shutters.items()
                                         if sh["mode"] == "auto" and on.intersection(sh["covers"])])
        return word

    # --- hardware -------------------------------------------------------
    label = "board"

    def _hw_open(self): ...

    def _hw_close(self): ...

    def _hw_static(self, word: int, galvo) -> None: ...

    def _hw_play(self, gen: Generator) -> None: ...


class SimulatedBoard(Board):
    label = "simulated board"

    def __init__(self, cfg: dict, trigger_queues=None, static_state=None, exposure_queues=None):
        super().__init__(cfg, exposure_queues)
        self.trigger_queues = trigger_queues or []
        self.static_state = static_state
        # triggers the simulated cameras ignore, to test the exposure log: {camera: [trigger numbers]}
        sim = (cfg.get("simulation") or {}).get("missed_triggers") or {}
        self.sim_missed = {int(k): set(int(x) for x in v) for k, v in sim.items()}

    def _hw_static(self, word, galvo):
        if self.static_state is not None:
            leds = [(word >> b) & 1 if b is not None else 0 for b in self.lines.led]
            laser = (word >> self.lines.laser) & 1 if self.lines.laser is not None else 0
            for sh in self.lines.shutters.values():
                if sh["bit"] is None or (word >> sh["bit"]) & 1:
                    continue
                for c in sh["covers"]:
                    if c == "laser":
                        laser = 0
                    elif int(c.split(":")[1]) < len(leds):
                        leds[int(c.split(":")[1])] = 0
            self.static_state[0] = float(leds[0]) if leds else 0.0
            self.static_state[1] = float(leds[1]) if len(leds) > 1 else 0.0
            self.static_state[2] = float(laser)
            self.static_state[3] = float(galvo[0])
            self.static_state[4] = float(galvo[1])

    def _light(self, gen: Generator, camera: int, tick: int) -> dict:
        s = gen.s
        n = s.exposure_ticks + s.readout_ticks
        do, ao = gen.chunk(tick, n)
        leds = []
        for b in self.lines.led:
            leds.append(float(((do >> b) & 1).mean()) * n / max(1, s.exposure_ticks) if b is not None else 0.0)
        leds = [min(1.0, v) for v in leds]
        laser_on = ((do >> self.lines.laser) & 1).astype(bool) if self.lines.laser is not None else np.zeros(n, bool)
        for sh in self.lines.shutters.values():  # a closed shutter blocks the light it covers
            if sh["bit"] is None:
                continue
            is_open = ((do >> sh["bit"]) & 1).astype(bool)
            for c in sh["covers"]:
                if c == "laser":
                    laser_on &= is_open
                else:
                    j = int(c.split(":")[1])
                    if j < len(leds):
                        leds[j] *= float(is_open.mean())
        frac = float(laser_on.mean()) * n / max(1, s.exposure_ticks)
        if laser_on.any():
            g = (float(ao[0][laser_on].mean()), float(ao[1][laser_on].mean()))
        else:
            g = (float(ao[0][0]), float(ao[1][0]))
        return {"led": leds, "laser": min(1.0, frac), "galvo": g, "tick": int(tick)}

    def _hw_play(self, gen: Generator) -> None:
        chunk = max(1, int(self.rate * float(self.cfg["board"]["chunk_s"]) / 4))
        t_start = time.perf_counter()
        pos = 0
        total = gen.total_ticks
        trig_bits = {c["camera"]: self.lines.camera_trigger[c["camera"]] for c in gen.s.cameras}
        prev = {c: False for c in trig_bits}
        n_trig = {c: 0 for c in trig_bits}
        delay = int(round(float(self.cfg["sensor"].get("trigger_delay_us", 0)) * 1e-6 * self.rate))
        while not self._stop.is_set():
            n = chunk if total is None else min(chunk, total - pos)
            if n <= 0:
                break
            do, _ = gen.chunk(pos, n)
            for cam, bit in trig_bits.items():
                if bit is None:
                    continue
                hi = ((do >> bit) & 1).astype(bool)
                rising = np.flatnonzero(hi & ~np.concatenate(([prev[cam]], hi[:-1])))
                prev[cam] = bool(hi[-1])
                edges = []
                for r in rising:
                    k = n_trig[cam]
                    n_trig[cam] += 1
                    if k in self.sim_missed.get(cam, ()):
                        continue  # the camera ignores this trigger: no frame, no exposure edge
                    if cam < len(self.trigger_queues):
                        self.trigger_queues[cam].put(self._light(gen, cam, pos + int(r)))
                    edges.append(pos + int(r) + delay + 1)  # counted at the next sample clock
                self._exp_edges(cam, edges)
            pos += n
            self.ticks_done = pos
            wait = t_start + pos / self.rate - time.perf_counter()
            if wait > 0:
                time.sleep(wait)


class NiBoard(Board):
    """Not yet run on the rig. Points to check there are marked CHECK."""

    label = "NI board"

    def __init__(self, cfg: dict, exposure_queues=None, **_):
        super().__init__(cfg, exposure_queues)
        self.nidaqmx = None
        self.dev = str(cfg["board"]["device"])
        lp = cfg["laser"]
        self.power_line = lp.get("analog_line") if lp.get("power_control") == "analog" else None

    def _ao_names(self):
        b = self.cfg["board"]
        names = [f"{self.dev}/{b['galvo_x']}", f"{self.dev}/{b['galvo_y']}"]
        if self.power_line:
            names.append(f"{self.dev}/{self.power_line}")
        return names

    def _hw_open(self):
        import nidaqmx
        import nidaqmx.system
        self.nidaqmx = nidaqmx
        device = nidaqmx.system.Device(self.dev)
        self.label = f"NI {device.product_type} ({self.dev})"

    def _hw_close(self):
        pass

    def _hw_static(self, word, galvo):
        nidaqmx = self.nidaqmx
        with nidaqmx.Task() as ao:
            names = self._ao_names()
            for name in names:
                ao.ao_channels.add_ao_voltage_chan(name, min_val=-10.0, max_val=10.0)
            # galvos, and the laser power command (if analog) at 0 V whenever no run is playing
            ao.write([float(galvo[0]), float(galvo[1])] + [0.0] * (len(names) - 2), auto_start=True)
        from nidaqmx.constants import LineGrouping
        with nidaqmx.Task() as do:
            do.do_channels.add_do_chan(f"{self.dev}/port0", line_grouping=LineGrouping.CHAN_FOR_ALL_LINES)
            do.write(int(word), auto_start=True)

    def _hw_play(self, gen: Generator) -> None:
        nidaqmx = self.nidaqmx
        from nidaqmx.constants import AcquisitionType, LineGrouping, RegenerationMode
        from nidaqmx.stream_writers import AnalogMultiChannelWriter, DigitalSingleChannelWriter

        b = self.cfg["board"]
        buf = int(self.rate * float(b["buffer_s"]))
        chunk = int(self.rate * float(b["chunk_s"]))
        total = gen.total_ticks
        ao = nidaqmx.Task("wfacq_ao")
        do = nidaqmx.Task("wfacq_do")
        # exposure outputs: one buffered edge counter per wired camera, sampled on the AO clock, so
        # sample i of a counter is board tick i (CHECK on the rig: first sample at tick 0 or 1)
        counters = {}
        ctr_names = list(b.get("exposure_counters") or ["ctr0", "ctr1", "ctr2", "ctr3"])
        try:
            from nidaqmx.constants import Edge
            for i, cam in enumerate(sorted(self._matchers)):
                t = nidaqmx.Task(f"wfacq_exp{cam}")
                ch = t.ci_channels.add_ci_count_edges_chan(f"{self.dev}/{ctr_names[i]}", edge=Edge.RISING,
                                                           initial_count=0)
                ch.ci_count_edges_term = f"/{self.dev}/{exposure_inputs(self.cfg)[cam]}"
                t.timing.cfg_samp_clk_timing(self.rate, source=f"/{self.dev}/ao/SampleClock",
                                             sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=buf)
                counters[cam] = [t, 0, 0]  # task, samples read, last count
        except Exception:
            for t, _, _ in counters.values():
                t.close()
            ao.close()
            do.close()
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
            for name in self._ao_names():
                ao.ao_channels.add_ao_voltage_chan(name, min_val=-10.0, max_val=10.0)
            ao.timing.cfg_samp_clk_timing(self.rate, sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=buf)
            ao.out_stream.regen_mode = RegenerationMode.DONT_ALLOW_REGENERATION
            ao.out_stream.output_buf_size = buf
            # CHECK: port0 width on the rig's board (8 lines on 6321, 32 on 6343)
            do.do_channels.add_do_chan(f"{self.dev}/port0", line_grouping=LineGrouping.CHAN_FOR_ALL_LINES)
            do.timing.cfg_samp_clk_timing(self.rate, source=f"/{self.dev}/ao/SampleClock",
                                          sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=buf)
            do.out_stream.regen_mode = RegenerationMode.DONT_ALLOW_REGENERATION
            do.out_stream.output_buf_size = buf
            aw = AnalogMultiChannelWriter(ao.out_stream, auto_start=False)
            dw = DigitalSingleChannelWriter(do.out_stream, auto_start=False)

            pos = 0

            def write(n):
                nonlocal pos
                d, a = gen.chunk(pos, n)
                dw.write_many_sample_port_uint32(np.ascontiguousarray(d, dtype=np.uint32), timeout=10.0)
                aw.write_many_sample(np.ascontiguousarray(a, dtype=np.float64), timeout=10.0)
                pos += n

            write(buf)  # pre-fill; the tail of a finite run is safe samples (all low, parked)
            for t, _, _ in counters.values():
                t.start()  # waits for the AO sample clock
            do.start()  # waits for the AO sample clock
            ao.start()
            while not self._stop.is_set():
                generated = ao.out_stream.total_samp_per_chan_generated
                self.ticks_done = min(generated, total) if total is not None else generated
                read_counters()
                if total is not None and generated >= total:
                    break
                space = ao.out_stream.space_avail
                if space >= chunk:
                    write(chunk)
                else:
                    time.sleep(chunk / self.rate / 4)
            time.sleep(0.01)
            read_counters()  # the last exposures
        finally:
            for task in (ao, do, *[st[0] for st in counters.values()]):
                try:
                    task.stop()
                except Exception:
                    pass
                task.close()


def create_board(cfg: dict, trigger_queues=None, static_state=None, exposure_queues=None) -> Board:
    if cfg["hardware"]["board"] == "ni":
        return NiBoard(cfg, exposure_queues=exposure_queues)
    return SimulatedBoard(cfg, trigger_queues=trigger_queues, static_state=static_state,
                          exposure_queues=exposure_queues)
