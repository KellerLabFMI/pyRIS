"""Simulated photon timing unit. It sees the same tissue as the simulated digitizer: the background and a third of the cells have a donor alone, in the others
a part of the molecules is bound to an acceptor (FRET) and has a short lifetime. A setup of its own: its photons are not those of the digitizer."""

import time

import numpy as np

from ...engine.twophoton.flim.device import LifetimeUnit
from ...engine.twophoton.flim.records import encode
from ..digitizer import simulated as digitizer

FREE_NS, BOUND_NS = 2.6, 0.8
BOUND = (0.0, 0.35, 0.7)  # share of the molecules, of every third cell
T0_NS, SIGMA_NS = 2.0, 0.12
PER_COUNT = 8e-3  # photons in one passage of a pixel for each count of the digitizer


def photons(rng, light, bound, plan, raster, first, n, sync_mhz):
    """Photons of n scanned lines from number first on: (number of the laser pulse that made it, time after this pulse in ns). light: photons per pixel, bound:
    share of the molecules with the short lifetime, both [line, pixel] of the frame. Light is made only at the pulses: a pixel gets one or two of them."""
    number = np.arange(first, first + n)
    y = number % plan.swept_lines // plan.line_average
    most = int(np.ceil(raster.pixel_us * sync_mhz))  # pulses that a pixel can get
    amount = light[y] * (most / (raster.pixel_us * sync_mhz))
    total = rng.poisson(amount.sum())
    at = np.searchsorted(np.cumsum(amount, dtype=float), rng.random(total) * amount.sum(), side="right").clip(0, amount.size - 1)
    line, x = np.divmod(at, amount.shape[1])
    column = np.where(number[line] % 2 == 1, raster.width - 1 - x - raster.x0, x + raster.x0)
    begins = (number[line] * raster.line_us + raster.delay_us + column * raster.pixel_us) * sync_mhz
    pulse = np.ceil(begins).astype(np.int64) + rng.integers(0, most, total)
    real = pulse < begins + raster.pixel_us * sync_mhz
    line, x, pulse, total = line[real], x[real], pulse[real], int(real.sum())
    b = bound[y[line], x]
    short = rng.random(total) < b * BOUND_NS / (b * BOUND_NS + (1 - b) * FREE_NS)
    late = T0_NS + rng.normal(0, SIGMA_NS, total) + rng.exponential(1.0, total) * np.where(short, BOUND_NS, FREE_NS)
    return pulse, late


def records(made, late_ns, lines_us, line_bit, sync_mhz, resolution_ps, source=0, frames_us=(), frame_bit=0):
    """What a unit makes of photons (made: number of their laser pulse) and line pulses."""
    pulse = np.asarray(made, np.int64) + np.floor(np.asarray(late_ns) * sync_mhz / 1000).astype(np.int64)
    dtime = (np.asarray(late_ns) % (1000 / sync_mhz) * 1000 / resolution_ps).astype(np.int64)
    marks = [(np.floor(np.asarray(at) * sync_mhz).astype(np.int64), bit) for at, bit in ((lines_us, line_bit), (frames_us, frame_bit)) if len(at)]
    pulse_all = np.concatenate([pulse, *(m for m, _ in marks)])
    what = np.concatenate([np.broadcast_to(source, pulse.shape), *(np.full(len(m), bit) for m, bit in marks)]).astype(np.uint32)
    special = np.concatenate([np.zeros(len(pulse), np.uint32), *(np.ones(len(m), np.uint32) for m, _ in marks)])
    order = np.lexsort((1 - special, pulse_all))  # a marker before the photons of the same pulse
    return pulse_all[order], np.concatenate([dtime, *(np.zeros(len(m), np.int64) for m, _ in marks)])[order], what[order], special[order]


class SimulatedLifetime(LifetimeUnit):
    driver, title, simulated = "simulated", "Simulated photon timing unit", True
    model, serial, resolution_ps = "simulated", "0", 25.0
    look = 0.5  # s; so often it looks at the tissue again

    def open(self):
        self._sim_open("lifetime")
        self.label = f"simulated photon timing unit, {self.resolution_ps:g} ps"
        self.plan = None

    def rates(self):
        used = [n for n in self.used if n is not None]
        return {"sync": round(float(self.d["laser_mhz"]) * 1e6), "inputs": [getattr(self, "_rate", 0) if n in used else 0 for n in range(max(used, default=0) + 1)]}

    def start(self, plan):
        from ...engine.twophoton.flim.records import raster_of
        self.plan, self.done, self.last = plan, 0, 0
        self.raster = raster_of(plan, self.cfg["digitizer"], self.cfg["acquisition"]["line_offset"], self.d)
        self.tissue = digitizer.SimulatedDigitizer(self.cfg, self.world)
        self.tissue.open()
        self.tissue.start(plan)
        self.rng = np.random.default_rng(self.cfg["simulation"]["noise"])
        self._seen, self._looked, self.t0 = {}, 0.0, time.perf_counter()

    def _tissue(self, layer):
        if time.perf_counter() - self._looked > self.look:
            self._seen, self._looked = {}, time.perf_counter()
        if layer not in self._seen:
            i = int((time.perf_counter() - self.t0) * self.plan.scan_rate_hz) // self.plan.layers * self.plan.layers + layer
            frames = self.tissue._frame(i)[:, ::self.plan.line_average]
            bound = np.zeros(self.plan.shape, np.float32)
            for c, where, shape in self.tissue._seen[layer][2]:
                bound[where] = np.where(shape > 0.15, BOUND[c % len(BOUND)], bound[where])
            self._seen[layer] = np.maximum(frames, 0).astype(float) * PER_COUNT, bound
        return self._seen[layer]

    def read(self):
        due = int((time.perf_counter() - self.t0) * self.plan.line_rate_hz)
        due = min(due, self.done + 4 * self.plan.swept_lines)
        parts = []
        while self.done < due:  # to the end of a frame at most
            swept = self.plan.swept_lines
            n = min(due - self.done, swept - self.done % swept)
            light, bound = self._tissue(self.done // swept % self.plan.layers)
            t, late, source = [], [], []
            for k, used in enumerate(self.used):
                if used is not None:
                    a, b = photons(self.rng, light[k], bound, self.plan, self.raster, self.done, n, float(self.d["laser_mhz"]))
                    t.append(a), late.append(b), source.append(np.full(len(a), used))
            self._rate = round(len(t[0]) / n * self.plan.line_rate_hz)
            lines = np.arange(self.done, self.done + n) * self.raster.line_us
            parts.append(records(np.concatenate(t), np.concatenate(late), lines, 1 << int(self.d["line_marker"]) - 1, float(self.d["laser_mhz"]), self.resolution_ps,
                                 np.concatenate(source)))
            self.done += n
        if not parts:
            return np.empty(0, np.uint32)
        pulse, dtime, what, special = (np.concatenate([p[k] for p in parts]) for k in range(4))
        pulse = np.maximum.accumulate(np.maximum(pulse, self.last))
        out = encode(pulse - self.last // 1024 * 1024, dtime, what, special)
        self.last = int(pulse[-1])
        return out

    def stop(self):
        self.plan = None
