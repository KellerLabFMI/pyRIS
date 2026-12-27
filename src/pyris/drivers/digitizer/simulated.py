"""Simulated digitizer: cells in a piece of tissue that is seen through the simulated stage, laser and detectors."""

import time

import numpy as np

from ...engine.registration import simulated_movement
from ...engine.twophoton import gate, slm
from ...engine.twophoton.distortion import bend
from ...engine.twophoton.devices import WORLD, Digitizer
from ...engine.twophoton.head import simulated_head
from ...engine.twophoton.scan import GALVOS, MEMS, RESONANT, piezo_lines

PER_UM3 = 1 / 45_000  # cells in the tissue
BOX = 1200.0  # the tissue repeats itself after this many µm
UM_PER_V = 10.0  # of the simulated piezo, if the rig file does not say it
MARK_UM, MARK_PER_MJ = 8.0, 0.25  # width of a bleached spot, and how much 1 mJ bleaches
LIGHT_LENGTH = 130.0  # µm in which the light is reduced to 1/e
BEADS_PER_UM2, BEAD_BOX = 0.016, 120.0  # on the simulated slide, which repeats itself after this many µm


class SimulatedDigitizer(Digitizer):
    driver, title, simulated = "simulated", "Simulated digitizer", True

    mirrors = (RESONANT, GALVOS, MEMS)

    def open(self):
        self.check_mirrors()
        self._sim_open("digitizer")
        self.label = "simulated tissue"
        rng = np.random.default_rng(7)
        n = int(BOX * BOX * 700 * PER_UM3)
        self.cells = np.column_stack([rng.uniform(0, BOX, n), rng.uniform(0, BOX, n), rng.uniform(0, 700, n)])
        self.size = rng.uniform(5, 8, n)
        self.bright = rng.gamma(4, 0.25, n)
        self.red = rng.random(n) < 0.35
        self.phase, self.rate = rng.uniform(0, 100, n), rng.uniform(0.04, 0.2, n)
        self.noise = [rng.standard_normal((600, 1000)).astype(np.float32) for _ in range(6)]
        self.opsin = rng.random(n) < 0.4  # these answer to the opto laser
        self._seen = {}
        n = int(BEAD_BOX ** 2 * BEADS_PER_UM2)
        self.beads = np.column_stack([rng.uniform(0, BEAD_BOX, n), rng.uniform(0, BEAD_BOX, n), rng.normal(0, 0.4, n)])
        self.bead_light = rng.uniform(0.7, 1.3, n)
        q = rng.uniform(-1, 1, (900, 3))
        q = q[(q ** 2).sum(1) < 1]
        self.in_bead = np.vstack([q, -q]) * float(self.cfg["simulation"]["bead_um"]) / 2
        self.slide_z = None  # depth of the beads: where the stage was when they were first looked at

    def start(self, plan):
        self.plan, self.n = plan, 0
        self.keeper = slm.Keeper(self.pulses, self.world) if self.pulses is not None and self.pulses.patterns else None
        seed = self.cfg["simulation"]["noise"]
        self.per_v = self.cfg["piezo"]["um_per_v"] or UM_PER_V
        self.planes = np.array(plan.planes_um or [v * self.per_v for v in plan.piezo_v])  # µm of each layer below the stage
        moves = plan.depths > 1 and not plan.planes_um
        lines = piezo_lines(plan, self.cfg["piezo"]).reshape(plan.layers, -1) if moves else np.zeros((plan.layers, plan.swept_lines))
        self.tilt = (lines - np.array(plan.piezo_v)[:, None]) * self.per_v if moves else lines
        self.tilt = self.tilt.reshape(plan.layers, -1, plan.line_average).mean(axis=2)  # µm of each line from the depth of its layer
        self.seed = int(np.random.default_rng().integers(2 ** 31)) if seed is None else seed
        self._seen, self._driven = {}, np.zeros(len(self.cells))
        self._dark, self._gone = np.zeros(len(self.cells)), np.zeros(len(self.cells))  # bleached and coming back, and for good
        self.slide = np.ones(plan.shape, np.float32)  # what the opto laser has not bleached of it
        self.speed = float(self.cfg["simulation"]["speed"])
        self.moves = float(self.cfg["simulation"]["moves_px"])
        self.lost = set(self.cfg["simulation"]["lose_frames"])
        self.last = self.cfg["simulation"]["stops_at_frame"]
        self.t0 = time.perf_counter()

    def _due(self):
        return int((time.perf_counter() - self.t0) * self.plan.scan_rate_hz * self.speed)

    def waiting(self):
        return 0 if self.speed > 1 else max(0, self._due() - self.n - 1)

    def read(self, timeout_s):
        if self.last is not None and self.n >= self.last:
            time.sleep(timeout_s)
            return None
        if self.speed <= 1 and self.waiting() > max(2.0, float(self.cfg["digitizer"]["buffer_s"]) * self.plan.scan_rate_hz):  # as the real card
            raise RuntimeError("this computer was too slow: the buffer of the FPGA card is full")
        wait = (self.n + 1) / (self.plan.scan_rate_hz * self.speed) + self.t0 - time.perf_counter()
        if wait > 0:
            time.sleep(min(wait, timeout_s))
            if wait > timeout_s:
                return None
        while self.n in self.lost:
            self.n += 1
        i, self.n = self.n, self.n + 1
        return i, self._frame(i)

    def _look(self, w, layer):
        """Background and the cells in view, for the place where the stage is. Kept until it moves."""
        tx, ty, tz, turn = self.cfg["simulation"]["tissue_at"]
        if self.plan.zoom != 1:
            return self._look_at_beads(w, layer)
        if w["grid"]:
            return self._look_at_grid(w, layer)
        depth = w["z_fine"] + w["z_coarse"] + self.planes[layer] - tz
        key = (round(w["x"], 1), round(w["y"], 1), round(depth, 1), round(w["rotation"], 1))
        if self._seen.get(layer, (None,))[0] == key:
            return self._seen[layer][1:]
        (x0, y0, wide, high), um = self.plan.roi, self.cfg["scan"]["um_per_px"]
        a = np.deg2rad(turn)  # of the tissue around its middle
        mid = np.array([w["x"] - tx, w["y"] - ty]) @ np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]]) + BOX / 2
        d = (self.cells[:, :2] - mid + BOX / 2) % BOX - BOX / 2
        a = np.deg2rad(w["rotation"] - turn)
        d = d @ np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
        dz = self.cells[:, 2] - depth
        fx, fy = self.plan.full
        if self.plan.mirrors == MEMS:
            d = self._bent(d, w["z_fine"] + self.planes[layer])
        px, py = d[:, 0] / um[0] + fx / 2 - x0, d[:, 1] / um[1] + fy / 2 - y0
        tilt = self.tilt[layer]
        dz = dz - tilt[np.clip(py, 0, high - 1).astype(int)]
        near = np.flatnonzero((np.abs(dz) < 2.2 * self.size) & (px > -20) & (px < wide + 20) & (py > -20) & (py < high + 20))
        cells = []
        for c in near:
            rx, ry = self.size[c] / um[0], self.size[c] / um[1]
            xa, xb = int(max(0, px[c] - 2 * rx)), int(min(wide, px[c] + 2 * rx + 1))
            ya, yb = int(max(0, py[c] - 2 * ry)), int(min(high, py[c] + 2 * ry + 1))
            if xb <= xa or yb <= ya:
                continue
            r2 = ((np.arange(xa, xb) - px[c]) / rx) ** 2 + (((np.arange(ya, yb) - py[c]) / ry) ** 2)[:, None]
            cells.append((c, (slice(ya, yb), slice(xa, xb)),
                          (self.bright[c] * np.exp(-r2 ** 2 - (dz[c] / self.size[c]) ** 2)).astype(np.float32)))
        yy = np.linspace(0, 1, high)[:, None]
        base = np.full((high, wide), 0.10 if 0 < depth < 700 else 0.01, np.float32) * (1 + 0.15 * np.sin(5 * yy)).astype(np.float32)
        self._seen[layer] = (key, base, cells, depth)
        return base, cells, depth

    def _seen_um(self, focus):
        """µm from the middle of the field that each pixel of a MEMS mirror sees: [line, pixel, x and y]."""
        (x0, y0, wide, high), (fx, fy), n = self.plan.roi, self.plan.full, self.plan.flyback_lines
        uv = np.stack(np.meshgrid((np.arange(wide) + x0 + 0.5) / fx * 2 - 1, (np.arange(high) + y0 + 0.5 - n) / (fy - n) * 2 - 1), axis=-1)
        return self._on_slide(uv, focus)

    def _on_slide(self, uv, focus):
        (fx, fy), n, um, tilt = self.plan.full, self.plan.flyback_lines, self.cfg["scan"]["um_per_px"], float(self.cfg["simulation"]["mirror_degrees"])
        size = 1 + 0.08 * (focus / 240 - 0.5)  # the lens changes the magnification
        return (bend(uv, tilt) if tilt else uv) * [um[0] * fx / 2 * size, um[1] * (fy - n) / 2 * size]

    def _bent(self, d, focus):
        """Where in the image a MEMS mirror shows what lies so many µm from the middle, as µm of an image that is not bent."""
        (fx, fy), n, um = self.plan.full, self.plan.flyback_lines, self.cfg["scan"]["um_per_px"]
        half = np.array([um[0] * fx / 2, um[1] * (fy - n) / 2])
        uv = np.clip(d / half, -2, 2)
        for _ in range(8):  # the image is bent little, so this comes to rest quickly
            uv = np.clip(uv + (d - self._on_slide(uv, focus)) / half, -2, 2)
        return uv * half + [0, n * um[1] / 2]

    def _look_at_grid(self, w, layer):
        """A slide with a dark grid on a fluorescent layer, laid down a bit turned. It is in focus at every depth."""
        focus = w["z_fine"] + self.planes[layer]
        key = ("grid", round(w["x"], 1), round(w["y"], 1), round(focus, 1))
        if self._seen.get(layer, (None,))[0] != key:
            at, turn, apart = self._seen_um(focus), np.deg2rad(4.0), float(self.cfg["mems"]["grid_um"])
            at = (at + [w["x"], w["y"]]) @ np.array([[np.cos(turn), -np.sin(turn)], [np.sin(turn), np.cos(turn)]]) + [11.0, 6.0]
            line = np.exp(-((np.abs((at / apart + 0.5) % 1 - 0.5) * apart / 3.0) ** 4)).max(axis=-1)
            far = np.stack(np.meshgrid(np.linspace(-1, 1, line.shape[1]), np.linspace(-1, 1, line.shape[0])), axis=-1)
            base = (0.05 + 0.5 * (1 - 0.9 * line) * (1 - 0.3 * (far ** 2).sum(axis=-1))).astype(np.float32)
            self._seen[layer] = (key, base, [], 0.0)
        return self._seen[layer][1:]

    def _look_at_beads(self, w, layer):
        """Beads on a slide, as the small field shows them: each blurred by the PSF of the simulated microscope."""
        depth = w["z_fine"] + w["z_coarse"]
        if self.slide_z is None:
            self.slide_z = depth
        key = ("beads", self.plan.zoom, round(w["x"], 2), round(w["y"], 2), round(depth, 2))
        if self._seen.get(layer, (None,))[0] != key:
            (x0, y0, wide, high), (fx, fy) = self.plan.roi, self.plan.full
            ux, uy = (u / self.plan.zoom for u in self.cfg["scan"]["um_per_px"])
            sx, sy, sz = (v / 2.3548 for v in self.cfg["simulation"]["psf_um"])
            d = (self.beads[:, :2] - [w["x"], w["y"]] + BEAD_BOX / 2) % BEAD_BOX - BEAD_BOX / 2
            base = np.full((high, wide), 0.02, np.float32)
            gx, gy = (np.arange(wide) + x0 - fx / 2) * ux, (np.arange(high) + y0 - fy / 2) * uy
            far = 4 * max(sx, sy) + float(np.abs(self.in_bead).max())
            for (x, y), dz, bright in zip(d, self.beads[:, 2] + self.slide_z - depth, self.bead_light):
                xs, ys = np.flatnonzero(np.abs(gx - x) < far), np.flatnonzero(np.abs(gy - y) < far)
                if not len(xs) or not len(ys) or abs(dz) > 5 * sz:
                    continue
                a, b, c = (np.exp(-((grid[:, None] - at - q) / s) ** 2 / 2) for grid, at, q, s in (
                    (gx[xs], x, self.in_bead[:, 0], sx), (gy[ys], y, self.in_bead[:, 1], sy), (np.zeros(1), dz, self.in_bead[:, 2], sz)))
                base[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1] += (1.5 * bright * (b * c) @ a.T / len(self.in_bead)).astype(np.float32)
            self._seen[layer] = (key, base, [], 0.0)
        return self._seen[layer][1:]

    def _frame(self, i):
        w = dict(zip(WORLD, self.world)) if self.world is not None else {
            **dict.fromkeys(WORLD, 0.0), "power": 30, "gain0": 50, "gain1": 50, "on0": 1, "on1": 1, "shutter": 1, "beam": 1, "nm": 930}
        plan = self.plan
        base, cells, depth = self._look(w, i % plan.layers)
        t = i / plan.scan_rate_hz
        light = 0.0
        if w["shutter"] and w["beam"]:
            power = w["second"] if i % plan.lasers == 1 else w["power"]
            light = (power / 15) ** 2 * np.exp(-2 * max(0.0, depth) / LIGHT_LENGTH / 1.6)
        second = i % plan.lasers == 1
        nm = w["nm"] if not second or self.cfg["simulation"]["fret"] is not None else float(self.cfg["second_laser"]["nm"] or w["nm"])
        lit = blank = None
        if self.keeper is not None:  # as a real board, which gets its lines ahead
            ahead = round(float(self.cfg["slm"]["ahead_s"]) * self.pulses.line_rate_hz)
            self.keeper.played(i * plan.swept_lines)
            self.keeper.lit(i * plan.swept_lines, (i + 1) * plan.swept_lines + ahead)
        if self.pulses is not None and self.pulses.marks:  # a slide is under the objective, not the tissue
            base, cells, light = 0.5 * self._bleached(i), [], light * np.exp(2 * max(0.0, depth) / LIGHT_LENGTH / 1.6)
        if self.pulses is not None:  # cells with an opsin answer; what reaches the PMTs directly is small in the turn-round
            lit = self.pulses.gate(i * plan.swept_lines, (i + 1) * plan.swept_lines)
            if self.keeper is not None:
                lit = self.keeper.lit(i * plan.swept_lines, (i + 1) * plan.swept_lines)
            if self.pulses.visit is not None:
                blank = self.pulses.visit.dark_lines(i * plan.swept_lines, (i + 1) * plan.swept_lines)
            elif gate.gated(self.cfg):  # to the line: the simulated PMTs see nothing meanwhile
                blank = gate.closed(*gate.spans(self.cfg, self.pulses), i * plan.swept_lines, (i + 1) * plan.swept_lines)
            self._driven *= np.exp(-1 / plan.scan_rate_hz / 0.5)
            for n, where in self._hit(i, cells):
                self._driven[n] += 8 * lit.mean() / plan.scan_rate_hz * min(1.0, self.pulses.mean_mw / 2) * self.opsin[n]
        sim = self.cfg["simulation"]
        self._bleach_cells(lit, i, cells, sim)
        there = (1 - self._dark - self._gone) * (np.exp(-t / sim["imaging_bleach_s"]) if sim["imaging_bleach_s"] else 1.0)
        h, v = plan.swept_lines, plan.roi[2]
        out = np.empty((plan.channels, h, v), np.int16)
        for c in range(plan.channels):
            pmt = min(c, 1)
            gain = np.exp((w[f"gain{pmt}"] - 50) / 12) if w[f"on{pmt}"] else 0.0
            tuned = np.exp(-((nm - (930, 1040)[pmt if sim["fret"] is None else 0]) / 70) ** 2)  # of a sensor only the donor is excited
            f = base * np.float32((0.8 if pmt else 1.0) if sim["fret"] is None else self._split(sim["fret"], sim, 1.0, second)[pmt])
            for n, where, shape in cells:
                if sim["fret"] is not None:
                    f[where] += shape * np.float32(self._sensor(n, t, there[n], sim, second)[pmt])
                elif pmt == 0:
                    s = (t * self.rate[n] + self.phase[n]) % 1.0
                    active = 0.45 + 1.6 * np.exp(-s * 9) * (s > 0.02) + self._driven[n]
                    f[where] += shape * np.float32((1.5 if sim["bleach_per_mj"] else active) * there[n])  # what is bleached here is a steady label
                elif self.red[n]:
                    f[where] += 1.3 * shape
            f[:plan.flyback_lines] = f[:plan.flyback_lines][::-1] * 0.6
            f = np.repeat(f, plan.line_average, axis=0) if plan.line_average > 1 else f
            if blank is not None:
                f[blank] = 0
            f *= np.float32(900 * light * gain * tuned)
            if lit is not None and lit.any() and blank is None:
                f[lit] += np.float32(gain * self.pulses.power_mw * ((4, 60)[pmt] if self.pulses.turn_us is None else (0.001, 0.01)[pmt]))
            if self.moves:
                f = np.roll(f, simulated_movement(t, self.moves), (0, 1))
            if self.line_offset != self.cfg["simulation"]["line_offset"]:
                f = self._out_of_line(f)
            chance = np.random.default_rng((self.seed, i, c))  # never the same in two images that are compared: that would make them more alike
            noise = self.noise[chance.integers(6)]
            if self.moves:  # new each time: the same noise at another place would look like a movement
                noise = chance.standard_normal((h, v), np.float32)
            elif noise.shape[0] > h and noise.shape[1] > v:
                y, x = chance.integers(noise.shape[0] - h), chance.integers(noise.shape[1] - v)
                noise = noise[y:y + h, x:x + v]
            else:
                noise = np.resize(noise, (h, v))
            f += noise * np.sqrt(f * np.float32(18 * max(gain, 0.05)) + 25) + np.float32(sim["zero"][pmt])
            np.clip(f, -32768, 32767, out=f)
            out[c] = f
        return out

    def _bleach_cells(self, lit, i, cells, sim) -> None:
        self._dark *= np.exp(-1 / self.plan.scan_rate_hz / sim["recovery_s"])
        if sim["bleach_per_mj"] and lit is not None and (self.pulses.spots or self.pulses.patterns):
            mj = self.pulses.mean_mw * lit.mean() / self.plan.scan_rate_hz
            for n, _ in self._hit(i, cells):
                more = (1 - self._dark[n] - self._gone[n]) * (1 - np.exp(-sim["bleach_per_mj"] * mj))
                self._dark[n] += more * sim["mobile"]
                self._gone[n] += more * (1 - sim["mobile"])

    def _sensor(self, n, t, acceptor, sim, second) -> tuple:
        """(light for the first PMT, for the second one) of a cell with a FRET sensor. acceptor: share of it that is not bleached."""
        s = (t * self.rate[n] + self.phase[n]) % 1.0
        return self._split(sim["fret"] * (1 + 0.5 * np.exp(-s * 5)) * acceptor, sim, acceptor, second)

    @staticmethod
    def _split(e, sim, acceptor, second) -> tuple:
        """e: FRET efficiency; 0 is a donor alone. The second laser excites only the acceptor, the imaging laser a little of it, too."""
        if second:
            return 0.0, acceptor
        return sim["donor"] * (1 - e), sim["donor"] * (e + sim["leak"] * (1 - e)) + sim["direct"] * acceptor

    def _hit(self, i, cells):
        """The cells that the opto laser reaches in this frame: all, or with a scan head those at its spots."""
        p, h = self.pulses, self.plan.swept_lines
        if not p.spots and not p.patterns:
            return [(n, where) for n, where, _ in cells]
        now = np.flatnonzero((p.off > i * h) & (p.on < (i + 1) * h))
        if not len(now):
            return []
        if p.patterns:
            now = [k for k in now if self.keeper.let.get(k)]
        at = [q for k in now for q in slm.simulated_field(self.cfg, p.patterns[p.which[k]].um).tolist()] if p.patterns else [p.spots[k][1:3] for k in now] if p.visit is not None else simulated_head(self.cfg, [p.spots[k][3:5] for k in now]).tolist()
        x0, y0 = self.plan.roi[:2]
        return [(n, (ys, xs)) for n, (ys, xs), _ in cells
                if any(xs.start <= x - x0 < xs.stop and ys.start <= y - y0 < ys.stop for x, y in at)]

    def _bleached(self, i):
        p, h = self.pulses, self.plan.swept_lines
        for k in np.flatnonzero((p.off > i * h) & (p.on < (i + 1) * h)):
            if p.patterns and not self.keeper.let.get(k):
                continue
            x, y = (slm.simulated_field(self.cfg, p.patterns[p.which[k]].um) if p.patterns else simulated_head(self.cfg, p.spots[k][3:5]))[0]
            um, (y_, x_) = self.cfg["scan"]["um_per_px"], np.ogrid[:self.plan.roi[3], :self.plan.roi[2]]
            r2 = (((x_ + self.plan.roi[0] - x) * um[0]) ** 2 + ((y_ + self.plan.roi[1] - y) * um[1]) ** 2) / MARK_UM ** 2
            lines = min(int(p.off[k]), (i + 1) * h) - max(int(p.on[k]), i * h)
            self.slide *= np.exp(-MARK_PER_MJ * p.mean_mw * lines / p.line_rate_hz * np.exp(-r2 / 2)).astype(np.float32)
        return self.slide

    def _out_of_line(self, f):
        """The first pixel comes too early or too late: to one side in one direction, to the other side in the other."""
        by = (self.line_offset - self.cfg["simulation"]["line_offset"]) / float(self.cfg["digitizer"]["samples_per_pixel"])
        w, out = f.shape[1], np.empty_like(f)
        for first, d in ((0, by), (1, -by)):
            x = np.clip(np.arange(w) + d, 0, w - 1)
            i = np.minimum(x.astype(int), w - 2)
            t = (x - i).astype(np.float32)
            out[first::2] = f[first::2, i] * (1 - t) + f[first::2, i + 1] * t
        return out

    def stop(self):
        pass
