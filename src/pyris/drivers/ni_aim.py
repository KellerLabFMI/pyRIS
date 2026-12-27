"""The analog outputs that aim the stimulation laser and set its power: two galvos of their own, a Pockels cell or AOM, or both.

They are on a second NI board (galvo.device), because the outputs of the imaging scanner's board already have a clock. This one gets the same clock over a
cable or RTSI (galvo.clock_in): a pulse for each line with a resonant mirror, for each pixel with two galvos (scanner.pixel_clock_out). So light and aim are at
a known line, and nothing is timed by the computer.

With laser.gate at ttl the pulses are on the digital line (PulseOutput); the modulator is at its level before the line rises, and goes to no light after the
last pulse of a train. At modulator there is no such line: the modulator itself makes the pulses, in whole lines.

A thread fills the buffer of the board some seconds ahead. If it cannot keep up, if the clock stops, or on Stop, the modulator goes to no light and the galvos
are parked.

Not tried on hardware. CHECK with the laser off or blocked, on an oscilloscope: level and gate of the first pulse, no light between the pulses and after Stop,
also when the resonant mirror is stopped during a pulse; and how long the galvos take for the longest move (galvo.settle_us)."""

import threading
import time

import numpy as np

from ..engine.twophoton import slm
from ..engine.twophoton.beam import modulator_volts, same_beam


class AimOutput:
    AHEAD_S, CHUNK_S = 4.0, 0.5
    STILL_S = 0.3  # without a clock for so long, the outputs are switched off

    def __init__(self, cfg, pulses, per_line=1, keeper=None):
        """keeper: of the holograms (slm.py), if the modulator makes the pulses."""
        self.keeper = keeper
        if keeper is not None:
            self.AHEAD_S, self.CHUNK_S = float(cfg["slm"]["ahead_s"]), slm.CHUNK_S
        self.g, self.d, self.pulses, self.per_line = cfg["galvo"], cfg["laser"], pulses, per_line
        self.aims, self.dims = pulses.galvo_v is not None, self.d["power_control"] == "analog"
        self.total = pulses.lines + 2  # the last ones are dark and parked
        self.task, self.problem, self.sent = None, "", 0
        self._end, self._thread, self._lock = threading.Event(), None, threading.Lock()

    @staticmethod
    def needed(cfg, pulses) -> bool:
        return pulses is not None and not same_beam(cfg) and (pulses.galvo_v is not None or cfg["laser"]["power_control"] == "analog")

    @staticmethod
    def missing(cfg, aims=True) -> list:
        """Settings that nobody has entered."""
        g, d = cfg["galvo"], cfg["laser"]
        want = [("galvo", k, g) for k in ("device", "clock_in", *(("galvo_x", "galvo_y") if aims else ()))]
        want += [("laser", k, d) for k in ("analog_line", "zero_v", "full_v", "mw_at_full")] if d["power_control"] == "analog" else []
        return [f"{name}.{k}" for name, k, s in want if s[k] in (None, "")]

    def lines(self, first, end):
        """Volts of [x, y, modulator], as far as there are any, for these lines."""
        p, rows = self.pulses, []
        lines = np.arange(first, end)
        if self.aims:
            k = np.searchsorted(p.galvo_t, lines, side="right") - 1
            volts = np.vstack([p.galvo_v, [self.g["park_v"]]])  # before the first move: k is -1
            rows += list(np.where((lines < self.total - 1)[:, None], volts[k], self.g["park_v"]).T)
        if self.dims:
            mw = p.level(lines, self.d["gate"] == "modulator")
            rows.append(level_volts(self.d, mw if self.keeper is None else np.where(self.keeper.lit(first, end), mw, 0.0)))
        return np.stack(rows)

    def _channels(self, t):
        names = [self.g["galvo_x"], self.g["galvo_y"]] if self.aims else []
        for n in names:
            limit = float(self.g["limit_v"])
            t.ao_channels.add_ao_voltage_chan(f"{self.g['device']}/{n}", min_val=-limit, max_val=limit)
        if self.dims:
            lo, hi = (float(v) for v in self.d["limit_v"])
            t.ao_channels.add_ao_voltage_chan(f"{self.g['device']}/{self.d['analog_line']}", min_val=lo, max_val=hi)

    def start(self):
        """Armed: everything moves with the clock of the scanner."""
        import nidaqmx
        from nidaqmx.constants import AcquisitionType, RegenerationMode
        self.dark()  # the galvos wait where they are parked
        rate = self.pulses.line_rate_hz
        t = self.task = nidaqmx.Task()
        try:
            self._channels(t)
            t.timing.cfg_samp_clk_timing(rate * self.per_line * 1.05, source=str(self.g["clock_in"]), sample_mode=AcquisitionType.FINITE,
                                         samps_per_chan=self.total * self.per_line)
            room = min(self.total, int(self.AHEAD_S * rate))
            t.out_stream.output_buf_size = room * self.per_line
            t.out_stream.regen_mode = RegenerationMode.DONT_ALLOW_REGENERATION
            self._write(t, 0, room)
            t.start()
        except Exception:
            self.dark()
            raise
        self._thread = threading.Thread(target=self._feed, args=(t, max(1, int(self.CHUNK_S * rate))), name="aim of the laser", daemon=True)
        self._thread.start()

    def _write(self, t, first, end):
        data = np.repeat(self.lines(first, end), self.per_line, axis=1)
        t.write(data if len(data) > 1 else data[0], auto_start=False)
        self.sent = end

    def _feed(self, task, chunk):
        last, moved = 0, time.monotonic()
        try:
            while not self._end.wait(0.05 if self.keeper is None else slm.LOOK_S):
                if task.is_task_done():  # raises what went wrong on the board
                    return
                out = task.out_stream.total_samp_per_chan_generated
                now = time.monotonic()
                if out != last or not out:
                    moved = now
                still, last = now - moved, out
                if self.keeper is not None:
                    self.keeper.played(out // self.per_line)
                if still > self.STILL_S:
                    raise RuntimeError("the clock of the scanner has stopped")
                while self.sent < self.total and task.out_stream.space_avail >= min(chunk, self.total - self.sent) * self.per_line \
                        and (self.keeper is None or self.sent + chunk - out // self.per_line <= self.AHEAD_S * self.pulses.line_rate_hz) and not self._end.is_set():
                    self._write(task, self.sent, min(self.total, self.sent + chunk))
        except Exception as error:
            if not self._end.is_set():
                self.problem = f"The aim and power of the stimulation laser stopped: {error}"
                self.dark()

    def dark(self):
        """No light, galvos parked."""
        import nidaqmx
        with self._lock:
            task, self.task = self.task, None
            if task is not None:
                try:
                    task.close()
                except Exception:  # a task that failed; the outputs are set below in any case
                    pass
            rest = ([float(v) for v in self.g["park_v"]] if self.aims else []) + ([float(self.d["zero_v"])] if self.dims else [])
            with nidaqmx.Task() as t:
                self._channels(t)
                t.write(rest if len(rest) > 1 else rest[0], auto_start=True)

    def stop(self):
        self._end.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
        self.dark()


def level_volts(d, mw):
    """Of the modulator for these powers at the sample. A Pockels cell and an AOM let through a squared sine of their voltage."""
    share = np.asarray(mw, float) / float(d["mw_at_full"])
    if not np.all((share >= 0) & (share <= 1)):  # nor what is not a number
        raise ValueError(f"The modulator gives 0 to {float(d['mw_at_full']):g} mW (laser.mw_at_full).")
    return modulator_volts(d, share, "laser")
