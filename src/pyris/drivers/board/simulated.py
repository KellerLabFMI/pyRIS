"""Plays the same Generator as a real board in real time, and tells the simulated cameras what light each
frame saw."""

from __future__ import annotations

import time

import numpy as np

from ...engine.board import Board
from ...engine.config import light_places
from ...engine.waveforms import Generator


class SimulatedBoard(Board):
    driver, title, simulated = "simulated", "Simulated board", True
    label = "simulated board"

    def __init__(self, cfg: dict, trigger_queues=None, static_state=None, exposure_queues=None):
        super().__init__(cfg, exposure_queues)
        self.trigger_queues = trigger_queues or []
        self.static_state = static_state
        # triggers the simulated cameras ignore, to test the exposure log: {camera: [trigger numbers]}
        sim = (cfg.get("simulation") or {}).get("missed_triggers") or {}
        self.fibers = bool((cfg.get("simulation") or {}).get("fibers"))  # the simulated camera sees fibers
        self.sim_absent = "board" in ((cfg.get("simulation") or {}).get("not_connected") or [])
        self.clocked = bool((cfg.get("simulation") or {}).get("board_clock", True))
        self.sim_missed = {int(k): set(int(x) for x in v) for k, v in sim.items()}

    def _hw_open(self):
        if self.sim_absent:
            raise RuntimeError("simulated: not connected")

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
            for at, on in zip(light_places(self.cfg), leds):
                self.static_state[at] = float(on)
            self.static_state[2] = float(laser)
            self.static_state[3] = float(galvo[0])
            self.static_state[4] = float(galvo[1])

    def _light(self, gen: Generator, camera: int, tick: int, samples=None) -> dict:
        """What the camera sees in the frame that starts at this tick. samples: (digital, analog) if not those of gen."""
        s = gen.s
        n = s.exposure_ticks + s.readout_ticks
        do, ao = samples or gen.chunk(tick, n)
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
        light = {"led": leds, "laser": min(1.0, frac), "galvo": g, "tick": int(tick)}
        if gen.focus is not None:
            f = self.cfg["focus"]
            light["focus_um"] = float((self.focus_row(gen, tick, n) - float(f["zero_v"])).mean() * float(f["um_per_v"]))
        if self.fibers:
            light["pulse"] = self._pulse_before(gen, tick)
        return light

    def _pulse_before(self, gen, tick):
        """(galvo x, galvo y, mW) of a laser pulse in the dark gap before the frame that starts at this tick, or None."""
        gap = gen.s.cycle_ticks - gen.s.exposure_ticks - gen.s.readout_ticks
        if gap <= 0 or self.lines.laser is None or not len(gen.table.power_t):
            return None
        do, ao = gen.chunk(tick - gap, gap)
        on = np.flatnonzero((do >> self.lines.laser) & 1)
        if not len(on):
            return None
        at = np.searchsorted(gen.table.power_t, tick - gap + on[0] - gen.preroll, side="right") - 1
        return float(ao[0][on[0]]), float(ao[1][on[0]]), float(gen.table.power_mw[max(0, at)])

    def _hw_play(self, gen: Generator) -> None:
        if not self.clocked:
            self._play_by_software(gen, lambda word: self._hw_static(word, self.park))
            return
        chunk = max(1, int(self.rate * float(self.cfg["board"]["chunk_s"]) / 4))
        def shine(tick):
            """The simulated camera times itself: it sees the light that is on now."""
            do, ao = gen.chunk(tick, 1)
            self._hw_static(int(do[0]), (ao[0][0], ao[1][0]))
        if gen.camera_waits:
            shine(gen.preroll)
        t_start = time.perf_counter()
        self.playing.set()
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
            if gen.camera_waits and pos > gen.preroll:
                shine(pos)
            self.ticks_done = pos
            wait = t_start + pos / self.rate - time.perf_counter()
            if wait > 0:
                time.sleep(wait)

    def _hw_follow(self, gen) -> None:
        """The simulated camera writes into static_state when its first exposure starts, and its frame period
        (SimulatedCamera.start). simulation.missed_triggers: exposures whose edge does not arrive here."""
        if not self.clocked:
            raise RuntimeError("this board has no clock for its digital lines: it cannot switch an LED with the frames.")
        cam, n, s = gen.follows, gen.burst_ticks, gen.s
        self._hw_static(gen.waiting_word(), self.park)
        self._stop.wait(gen.lines.shutter_preroll_s())
        at = 5 + 2 * cam
        self.playing.set()
        t_start = time.perf_counter()
        dark = np.full(s.exposure_ticks + s.readout_ticks, gen.auto_shutter_word, dtype=np.uint32)
        still = np.tile(np.reshape(self.park, (2, 1)), len(dark))
        k = 0  # exposure of the camera
        while not self._stop.is_set():
            t_first, period = self.static_state[at], self.static_state[at + 1]
            now = time.perf_counter()
            while t_first and t_first + k * period <= now:
                tick = round((t_first + k * period - t_start) * self.rate)
                do, before = dark, self._follower.bursts
                if k not in self.sim_missed.get(cam, ()):
                    self._follow(gen, [tick], self._played(gen, now, t_start))
                    if self._follower.bursts > before and (gen.n_bursts is None or before < gen.n_bursts):
                        do = gen.burst(before)[:len(dark)]
                        do = np.concatenate([do, np.full(len(dark) - len(do), do[-1])])
                self.trigger_queues[cam].put({**self._light(gen, cam, tick, (do, still)), "exposure": k})
                k += 1
            played = self._played(gen, now, t_start)
            self._follow(gen, [], played)
            if gen.n_bursts is not None and played >= gen.n_bursts:
                break
            self._stop.wait(0.002)

    def _played(self, gen, now, t_start) -> int:
        """Bursts played to their end."""
        f = self._follower
        return f.bursts - (f._last is not None and (now - t_start) * self.rate < f._last + gen.burst_ticks)
