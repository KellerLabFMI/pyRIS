"""Resonant mirror: the voltages of the imaging lasers' modulators, one sample per line, on a second NI board that gets the line pulse of the scanner
(power.clock_in, over a cable or RTSI). See engine/twophoton/beam.py. The outputs of the scanner's own board already have a clock.

A thread gives the voltages to the board power.ahead_s ahead. If it cannot keep up, or the clock stops, the modulators go to no light and the scan ends.

Not tried on hardware. CHECK with an oscilloscope, the laser blocked: dark in the lines of the flyback, the right laser in the right frame, no light after Stop
and when the resonant mirror is stopped during a scan."""

import threading
import time
from collections import deque

import numpy as np

from ..engine.twophoton.beam import lit, modulator_volts, modulators
from ..engine.twophoton.devices import WORLD


class Fed:
    """A task of analog outputs that a thread keeps filled, and the power that it plays. A new power counts from the next samples that are written."""

    STEP_S = 0.05

    def __init__(self, cfg, world, calm, still_s=None):
        """still_s: without a clock for so long it counts as failed. None: the clock is that of the board itself."""
        self.cfg, self.world, self.still_s = cfg, world, still_s
        self.ahead_s = float(cfg["power"]["ahead_recording_s" if calm else "ahead_s"])
        self.sent, self.trouble, self.moves = 0, "", deque()
        self.wanted = self._wanted()
        self._ending, self._thread, self.task = threading.Event(), None, None

    def _wanted(self):
        p = self.cfg["power"]
        if self.world is None:
            return 0.0, 0.0
        first, second = (float(self.world[WORLD.index(k)]) for k in ("power", "second"))
        return (first if 0 <= first <= float(p["max_percent"]) else 0.0), (second if 0 <= second <= 100 else 0.0)  # it was checked before; never more

    def _tell(self, **values):
        if self.world is not None:
            for k, v in values.items():
                self.world[WORLD.index(k)] = float(v)

    def prepare(self, task, rate, first):
        """The buffer, and what is in it before the start. The channels and the clock are set already. rate: samples per second; first(a, b, percents): volts."""
        from nidaqmx.constants import RegenerationMode
        self.task, self.volts = task, first
        self.chunk = max(1, int(self.STEP_S * rate))
        self.room = max(4 * self.chunk, int(self.ahead_s * rate))
        task.out_stream.output_buf_size = self.room
        task.out_stream.regen_mode = RegenerationMode.DONT_ALLOW_REGENERATION
        task.write(self._next(self.room), auto_start=False)
        self._tell(power_at=self.wanted[0], power_live=1)

    def run(self, failed):
        """failed(): called in the thread when it cannot go on; it has to make everything dark."""
        self._thread = threading.Thread(target=self._feed, args=(failed,), name="power of the imaging laser", daemon=True)
        self._thread.start()

    def _next(self, n):
        rows = self.volts(self.sent, self.sent + n, self.wanted[:len(modulators(self.cfg))])
        self.sent += n
        return np.ascontiguousarray(rows if len(rows) > 1 else rows[0])

    def _feed(self, failed):
        last, since = 0, time.monotonic()
        try:
            while not self._ending.wait(self.STEP_S / 4):
                self.task.is_task_done()  # raises what went wrong on the board
                done = self.task.out_stream.total_samp_per_chan_generated
                if done != last or not done:
                    last, since = done, time.monotonic()
                elif self.still_s is not None and time.monotonic() - since > self.still_s:
                    raise RuntimeError("the clock of the scanner has stopped")
                while self.moves and done >= self.moves[0][0]:
                    self._tell(power_at=self.moves.popleft()[1])
                while self.task.out_stream.space_avail >= self.chunk and not self._ending.is_set():
                    now = self._wanted()
                    if now != self.wanted:
                        self.wanted = now
                        self.moves.append((self.sent, now[0]))
                    self.task.write(self._next(self.chunk), auto_start=False)
        except Exception as error:
            if not self._ending.is_set():
                self.trouble = f"The power of the imaging laser could not be switched any more: {error}"
                failed()

    def end(self):
        """The thread only; the task belongs to who has made it."""
        self._ending.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=2)
        self._tell(power_live=0)


def dark(cfg):
    """No light through the modulators of the imaging lasers. Only while no task plays them."""
    import nidaqmx
    for d in modulators(cfg):
        lo, hi = (float(v) for v in d["limit_v"])
        with nidaqmx.Task() as t:
            t.ao_channels.add_ao_voltage_chan(str(d["analog_line"]), min_val=min(lo, 0.0), max_val=hi)
            t.write(float(modulator_volts(d, 0.0)), auto_start=True)


def missing(cfg) -> list:
    """Settings that nobody has entered."""
    out = [f"power.{k}" for k in ("analog_line", "zero_v", "full_v") if cfg["power"][k] in (None, "")]
    if cfg["second_laser"]["present"]:
        out += [f"second_laser.{k}" for k in ("analog_line", "zero_v", "full_v") if cfg["second_laser"][k] in (None, "")]
    if cfg["scan"]["mirrors"] != "galvo_galvo" and not cfg["power"]["clock_in"]:
        out.append("power.clock_in")
    return out


class LightOutput:
    """The modulators alone, one sample per swept line."""

    STILL_S = 0.3  # without a clock for so long the modulators go to no light

    def __init__(self, cfg, world, plan, calm):
        self.cfg, self.plan, self.lit = cfg, plan, lit(plan, cfg)
        self.feeder, self.task = Fed(cfg, world, calm, self.STILL_S), None
        self._lock = threading.Lock()

    def _rows(self, a, b, percents):
        at = np.arange(a, b) % self.lit.shape[1]
        mods = modulators(self.cfg)
        on = [self.lit[k, at] if k < len(self.lit) else np.zeros(len(at)) for k in range(len(mods))]
        return np.stack([modulator_volts(d, row * (p / 100), w) for d, row, p, w in zip(mods, on, percents, ("power", "second_laser"))])

    def start(self):
        """Armed: the first sample goes out with the first line."""
        import nidaqmx
        from nidaqmx.constants import AcquisitionType
        dark(self.cfg)
        t = self.task = nidaqmx.Task()
        try:
            for d in modulators(self.cfg):
                lo, hi = (float(v) for v in d["limit_v"])
                t.ao_channels.add_ao_voltage_chan(str(d["analog_line"]), min_val=min(lo, 0.0), max_val=hi)
            rate = self.plan.line_rate_hz
            t.timing.cfg_samp_clk_timing(rate * 1.05, source=str(self.cfg["power"]["clock_in"]), sample_mode=AcquisitionType.CONTINUOUS,
                                         samps_per_chan=int(self.feeder.ahead_s * rate))
            self.feeder.prepare(t, rate, self._rows)
            t.start()
        except Exception:
            self.stop()
            raise
        self.feeder.run(self._dark)

    @property
    def problem(self):
        return self.feeder.trouble

    def _dark(self):
        with self._lock:
            task, self.task = self.task, None
            if task is not None:
                try:
                    task.close()
                except Exception:  # a task that failed; the outputs are set below in any case
                    pass
            dark(self.cfg)

    def stop(self):
        self.feeder.end()
        self._dark()
