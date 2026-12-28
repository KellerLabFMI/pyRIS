"""The board: master clock for camera triggers, LED TTLs, laser TTL and galvo voltages.

With a camera that runs at its own rate (board.frames_started_by: camera) the LED patterns are still played by the
board's sample clock, but each frame's pattern is started by the camera's exposure output (_hw_follow).

This is the part that every board driver (drivers/board/) shares: a driver only adds the _hw_ methods.
"""

from __future__ import annotations

import threading
import time

import numpy as np

from .config import exposure_inputs, plays_opto
from .device import Driver
from .exposure_log import ExposureFollower, ExposureMatcher
from .function_generator import HandWaves, limits, offset_of, problem
from .galvo_steps import Steps
from .waveforms import Generator, OutputLines

LOOK_S = 0.002  # so often a board without a clock is given what has changed


def hand_outputs(lines: OutputLines) -> dict:
    """Outputs that can be switched by hand besides LEDs, laser and manual shutters: key -> line."""
    out = {f"camera:{i}": b for i, b in enumerate(lines.camera_trigger)}
    out.update(recording=lines.recording, active=lines.active, marker=lines.marker)
    out.update({f"shutter:{n}": lines.shutters[n]["bit"] for n in lines.auto_shutters()})
    out.update({key: bit for key, (_, bit) in lines.own.items()})
    return {k: b for k, b in out.items() if b is not None}


class Board(Driver):
    def __init__(self, cfg: dict, exposure_queues=None):
        self.cfg = cfg
        self.exposure_queues = list(exposure_queues or [])
        self.exposure_report = {}
        self._matchers = {}
        self._follower = None  # in runs that follow a camera
        self.playing = threading.Event()  # set by the driver when the run plays, or waits for the first exposure
        self.lines = OutputLines.from_config(cfg)
        self.rate = float(cfg["board"]["sample_rate_hz"])
        self.park = tuple(float(v) for v in cfg["galvo"]["park_v"])
        self.limit = float(cfg["galvo"]["limit_v"])
        self.steps = Steps.of(cfg["galvo"], cfg["laser"], self.rate) if plays_opto(cfg) else None  # None: every way in one step
        self.at = None  # volts that the mirrors were given last; None: not known yet
        self.ticks_done = 0
        self.total = None
        self.running = False
        self.sweeping = False  # the run that plays is the function generator (part of the outputs set by hand)
        self.on_sweep_error = None  # called with the error if it ends by itself
        self.error = None
        self._stop = threading.Event()
        self._thread = None
        self.static = self._all_off(self._closed_shutters())
        self._gen = None

    def _all_off(self, shutters: dict) -> dict:
        return {"leds": [False] * len(self.lines.led), "laser": False, "galvo": self.park, "power_v": 0.0,
                "waves": {}, "tests": {}, "shutters": shutters}

    def _closed_shutters(self) -> dict:
        return {n: False for n, sh in self.lines.shutters.items() if sh["mode"] == "manual"}

    clocked = True  # False: its digital lines are set by software only (known after open)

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
        if self.sweeping:
            self.stop()
        if self._thread is not None:
            self._thread.join(timeout=2)  # the last run may still be switching its outputs off
        if self.running:
            raise RuntimeError("The board is already running.")
        gen.manual_shutter_word = self.lines.shutter_word([n for n, o in self.static["shutters"].items() if o])
        if self.steps is not None:
            first = self.park  # of a run that follows a camera
            if gen.follows is None:
                gen.limit_steps(self.steps)
                first = tuple(float(v) for v in gen.chunk(0, 1)[1][:2, 0])
            if self.at is None or self.steps.count(self.at, first) > 1:  # from where they were aimed by hand
                self._move(self._static_word() & ~self._laser_bit, first)
        self._play(gen, on_done)

    @property
    def _laser_bit(self) -> int:
        return 0 if self.lines.laser is None else 1 << self.lines.laser

    def _move(self, word: int, galvo) -> None:
        """Untimed outputs. A way longer than the largest step is made in several, in the dark; the laser's line follows when they are done."""
        galvo = tuple(float(v) for v in galvo)
        if self.steps is not None:
            if self.at is None:
                self.at = self._hw_galvos()
            way = self.steps.path(self.at, galvo) if self.at is not None else [galvo]
            if len(way) > 1:
                dark = word & ~self._laser_bit
                self._hw_static(dark, self.at)
                time.sleep(self.steps.dark / self.rate)
                for place in way:
                    self._hw_static(dark, place)
                    self.at = place
                    time.sleep(self.steps.settle / self.rate)
        self._hw_static(word, galvo)
        self.at = galvo

    def _find_mirrors(self, gen) -> None:
        """Where a run has left the mirrors: as measured if it was ended early, else as in its last sample."""
        if self.steps is None or gen.follows is not None or not self.clocked:
            return
        ended = gen.total_ticks is not None and self.ticks_done >= gen.total_ticks
        found = None if ended else self._hw_galvos()
        if found is None and self.ticks_done > 0:
            found = tuple(float(v) for v in gen.chunk(int(self.ticks_done) - 1, 1)[1][:2, 0])
        self.at = found or self.at

    def _play(self, gen, on_done=None) -> None:
        self.ticks_done = 0
        self.total = gen.total_ticks
        self.error = None
        self._stop.clear()
        self.playing.clear()
        self.running = True
        self._gen = gen
        self._exp_start(gen)

        def target():
            try:
                (self._hw_play if gen.follows is None else self._hw_follow)(gen)
            except Exception as error:  # report, then make safe
                self.error = f"{type(error).__name__}: {error}"
            finally:
                try:
                    self._exp_end(gen)
                except Exception as error:
                    self.error = (self.error or "") + f" / exposure log: {error}"
                self._gen = None
                try:
                    self._find_mirrors(gen)
                except Exception as error:
                    self.error = (self.error or "") + f" / position of the mirrors: {error}"
                try:
                    # a normal end keeps the manual shutters as the user set them; an error closes them
                    self.make_safe(keep_shutters=self.error is None)
                except Exception as error:
                    self.error = (self.error or "") + f" / make_safe failed: {error}"
                self.sweeping = False
                self.running = False  # only now: a new run must not meet the outputs of this one
                if on_done:
                    on_done(self.error)

        self._thread = threading.Thread(target=target, name="board", daemon=True)
        self._thread.start()

    def wait_playing(self, gen: Generator, timeout_s: float = 10.0) -> None:
        """Until a camera that runs at its own rate may start: the LEDs and shutters are ready for its first exposure."""
        end = time.monotonic() + timeout_s
        while not self.playing.wait(0.01):
            if not self.running or time.monotonic() > end:
                raise RuntimeError(self.error or "The outputs did not start.")
        if gen.follows is None:
            self._stop.wait(gen.preroll / self.rate + 0.01)

    # --- following a camera ---------------------------------------------------
    @property
    def exposures_seen(self) -> int | None:
        """Exposures that came in during a run that follows a camera, else None."""
        return self._follower.bursts if self._follower is not None else None

    def _follow(self, gen, edges, played: int) -> None:
        """For the drivers: new exposure edges (ticks) and the number of bursts played to their end."""
        f = self._follower
        f.edges(edges)
        if len(f.extra) > max(5, 0.2 * f.bursts):
            raise RuntimeError("the camera exposes faster than planned, or its exposure output is noisy: the LEDs cannot "
                               "follow it")
        self.ticks_done = played * gen.burst_ticks
        self._tell_exposures(gen, played)

    def _tell_exposures(self, gen, played: int, last: bool = False) -> None:
        told = self._follower.played(played if gen.n_bursts is None else min(played, gen.n_bursts), last)
        if told and gen.follows in (getattr(gen, "exposure_log", ()) or ()):
            self.exposure_queues[gen.follows].put(("exp", told))
        self._told += len(told)

    def _follow_end(self, gen) -> None:
        f, cam = self._follower, gen.follows
        self._tell_exposures(gen, self.ticks_done // gen.burst_ticks, last=True)
        period = f.measured_period
        self.exposure_report[cam] = {"exposures": self._told, "unseen": f.unseen, "extra": len(f.extra),
                                     "period_s": period / self.rate if period else None}
        if cam in (getattr(gen, "exposure_log", ()) or ()):
            self.exposure_queues[cam].put(("end", {"exposures": self._told, "cycles": self._told // f.n_out}))

    # --- exposure log ---------------------------------------------------------
    def _exp_start(self, gen: Generator) -> None:
        """Matchers for the cameras whose exposure output is wired, for runs that ask for it."""
        self._matchers = {}
        self._follower = None
        self.exposure_report = {}
        if gen.follows is not None:
            self._follower, self._told = ExposureFollower(len(gen.starts), gen.period_ticks, gen.burst_ticks), 0
            return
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
        if self._follower is not None:
            self._follow_end(gen)
            return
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

    def set_static(self, leds=None, laser=None, galvo=None, power_v=None, tests=None, waves=None, shutters=None) -> None:
        """Untimed outputs, for aiming and testing. Refused while a run is playing. tests: {key: on} of
        hand_outputs(); shutters: {name: open} of manual ones; power_v: laser power command, only where the power is an analog output.
        waves: {output: wave (function_generator.py) or None}; outputs not named keep theirs. A wave ends when its line is switched off.
        A galvo ("galvo:x", "galvo:y") moves as soon as it has one, and aiming the galvos (galvo) ends that."""
        if self.running and not self.sweeping:
            raise RuntimeError("Stop the acquisition first.")
        # all is checked before anything changes: what was refused must not come with the next command
        if galvo is not None:
            galvo = float(galvo[0]), float(galvo[1])
            if not all(abs(v) <= self.limit for v in galvo):  # nor what is not a number
                raise ValueError(f"Galvo position {galvo[0]:.3f}, {galvo[1]:.3f} V is outside ±{self.limit} V.")
        for key in tests or {}:
            if key not in hand_outputs(self.lines):
                raise ValueError(f"No output called {key}.")
        self._check_shutters(shutters or {})
        power_v = float(power_v or 0.0)
        now = {}
        for key, wave in (waves or {}).items():
            if not key.startswith("galvo:") and self._bit(key) is None:
                raise ValueError(f"No output called {key}.")
            if wave is not None:
                most = limits(self.cfg, key, self.lines.shutters, self.clocked)
                if why := problem(wave, most):
                    raise ValueError(why)
                wave = {**wave, "offset_v": float(offset_of(wave, most))} if most.limit_v else dict(wave)
            now[key] = wave
        self.static["waves"] = {k: w for k, w in {**self.static["waves"], **now}.items() if w is not None}
        if isinstance(leds, dict):  # some of them; the others stay
            for j, on in leds.items():
                self.static["leds"][j] = bool(on)
        elif leds is not None:
            self.static["leds"] = [bool(x) for x in leds]
        if laser is not None:
            self.static["laser"] = bool(laser)
        if galvo is not None:
            self.static["galvo"] = galvo
            self.static["waves"] = {k: w for k, w in self.static["waves"].items() if not k.startswith("galvo:")}
        self.static["tests"].update({key: bool(on) for key, on in (tests or {}).items()})
        self.static["shutters"].update({name: bool(on) for name, on in (shutters or {}).items()})
        self._end_waves()
        if laser is not None or not self.static["laser"]:
            self.static["power_v"] = power_v if self.static["laser"] else 0.0
        self._apply_static()

    def _apply_static(self) -> None:
        """Put self.static on the outputs. A function generator that is playing is stopped and started again with
        the change, so that a light switched off is off at once and not after the samples already written."""
        static = self.static
        if self.sweeping:
            self.stop()  # switches everything off
            self.static = static
        word = self._static_word()
        axes = {k[-1]: w for k, w in static["waves"].items() if k.startswith("galvo:")}
        lines = {self._bit(k): w for k, w in static["waves"].items() if not k.startswith("galvo:")}
        if not axes and not lines:
            self._move(word, static["galvo"])
            return
        for bit in lines:
            word &= ~(1 << bit)
        volts = static["galvo"]
        if axes:  # an axis that is not tested waits at the centre
            volts = tuple(axes[a]["offset_v"] if a in axes else float(v) for a, v in zip("xy", self.cfg["calibration"]["center_v"]))
        self._move(word, volts)
        self.sweeping = True
        self._play(HandWaves(self.rate, word, volts, lines, axes, static["power_v"]), self._sweep_ended)

    def _bit(self, key: str) -> int | None:
        """The line of an output that is switched by hand."""
        kind, _, name = key.partition(":")
        if kind == "led" and name.isdigit():
            return self.lines.led[int(name)] if int(name) < len(self.lines.led) else None
        if kind == "laser":
            return self.lines.laser
        if kind == "shutter":
            return (self.lines.shutters.get(name) or {}).get("bit")
        return hand_outputs(self.lines).get(key)

    def _on(self, key: str) -> bool:
        kind, _, name = key.partition(":")
        if kind == "led":
            return self.static["leds"][int(name)]
        if kind == "laser":
            return self.static["laser"]
        return bool(self.static["shutters"].get(name) if kind == "shutter" and name in self.static["shutters"] else self.static["tests"].get(key))

    def _sweep_ended(self, error) -> None:
        if error and self.on_sweep_error:
            self.on_sweep_error(error)

    def set_shutters(self, states: dict) -> None:
        """Open (True) or close manual shutters. While a run plays, the change reaches the outputs
        with the next chunk of samples written to the board (within board.buffer_s)."""
        self._check_shutters(states)
        self.static["shutters"].update({name: bool(on) for name, on in states.items()})
        self._end_waves()
        if self.running and not self.sweeping and self._gen is not None:
            self._gen.manual_shutter_word = self.lines.shutter_word(
                [n for n, o in self.static["shutters"].items() if o])
        else:
            self._apply_static()

    def _check_shutters(self, names) -> None:
        for name in names:
            sh = self.lines.shutters.get(name)
            if sh is None:
                raise ValueError(f"No shutter called {name}.")
            if sh["mode"] != "manual":
                raise ValueError(f"Shutter {name} opens automatically during acquisition.")

    def _end_waves(self) -> None:
        """What was switched off is steady when it is switched on again, also from another page."""
        self.static["waves"] = {k: w for k, w in self.static["waves"].items() if k.startswith("galvo:") or self._on(k)}

    def set_hand(self, galvo, laser: bool) -> None:
        """Aim and light by hand while a run plays (fiber photometry, live view): with the next samples written."""
        x, y = float(galvo[0]), float(galvo[1])
        if not (abs(x) <= self.limit and abs(y) <= self.limit):
            raise ValueError(f"Galvo position {x:.3f}, {y:.3f} V is outside ±{self.limit} V.")
        gen = self._gen
        if gen is None or self.sweeping:
            raise RuntimeError("Nothing is running.")
        if len(gen.table.laser_on):
            raise RuntimeError("The stimulation of this run moves the galvos.")
        gen.by_hand = (x, y, bool(laser))

    def block_laser(self) -> None:
        """No laser light for the rest of the run that plays; everything else goes on."""
        if self._gen is not None:
            self._gen.laser_blocked = True

    def make_safe(self, keep_shutters: bool = False) -> None:
        """All TTLs low (LEDs and laser off, shutters closed unless kept), galvos parked."""
        waves = self.static.get("waves", {})  # a shutter that opened and closed by itself is not one that the user left open
        shutters = {n: on and f"shutter:{n}" not in waves for n, on in self.static.get("shutters", {}).items()} if keep_shutters else self._closed_shutters()
        self.static = self._all_off(shutters)
        self._move(self._static_word(), self.park)

    def focus_row(self, gen, start: int, n: int) -> np.ndarray:
        """Volts for the output of the focus: at 0 µm whenever a run does not say otherwise."""
        v = gen.focus_v(start, n) if gen is not None and gen.focus is not None else None
        return np.full(n, float(self.cfg["focus"]["zero_v"])) if v is None else v

    def _static_word(self) -> int:
        word = 0
        for i, on in enumerate(self.static["leds"]):
            if on and self.lines.led[i] is not None:
                word |= 1 << self.lines.led[i]
        if self.static["laser"] and self.lines.laser is not None:
            word |= 1 << self.lines.laser
        word |= self.lines.shutter_word([n for n, o in self.static.get("shutters", {}).items() if o])
        for key, bit in hand_outputs(self.lines).items():
            if self.static["tests"].get(key):
                word |= 1 << bit
        # an automatic shutter also opens for a source switched on by hand (aiming, LED test)
        on = {f"led:{j}" for j, v in enumerate(self.static["leds"]) if v}
        if self.static["laser"]:
            on.add("laser")
        word |= self.lines.shutter_word([n for n, sh in self.lines.shutters.items()
                                         if sh["mode"] == "auto" and on.intersection(sh["covers"])])
        return word

    # --- boards without a clock for their digital lines ----------------------------
    def _play_by_software(self, gen: Generator, put) -> None:
        """For the drivers, with one LED that stays on (or none) and a camera that runs at its own rate: put(word) whenever a line changes. The
        times are those of the computer. No frame depends on them: the LED is on before the camera starts and goes off when it has all its frames.
        A change may come late, but none is left out and none is shorter than planned: the start signal drops before every file."""
        s = gen.s
        if getattr(gen, "of_tests", False):
            pass  # slow waves for a look at a wire: see function_generator.limits
        elif gen.follows is not None or gen.stim or len(gen.table.laser_on) or any(b is not None for b in self.lines.camera_trigger) or \
                gen.leds_enabled and any(self.lines.led[j] is not None and sum(b - a for a, b in w) < s.cycle_ticks for j, w in s.led_windows.items()):
            raise RuntimeError("this board has no clock for its digital lines: it can only keep one LED on.")
        total, pos, word = gen.total_ticks, 0, None
        begin = time.perf_counter()
        planned = written = 0.0  # when the last change was due, and when it came
        while not self._stop.is_set():
            n = int((time.perf_counter() - begin) * self.rate) + 1 - pos
            n = min(n, int(self.rate)) if total is None else min(n, int(self.rate), total - pos)
            if n > 0:
                do, _ = gen.chunk(pos, n)
                for i in np.flatnonzero(np.diff(do.astype(np.int64), prepend=-1 if word is None else word)):
                    due = (pos + int(i)) / self.rate
                    if word is not None:
                        self._stop.wait(max(0.0, written + due - planned - (time.perf_counter() - begin)))
                    if self._stop.is_set():
                        return
                    word = int(do[i])
                    put(word)
                    planned, written = due, time.perf_counter() - begin
                pos += n
                self.ticks_done = pos
                if pos > gen.preroll:
                    self.playing.set()
            if total is not None and pos >= total:
                return
            self._stop.wait(LOOK_S)

    # --- hardware -------------------------------------------------------
    label = "board"

    def _hw_open(self): ...

    def _hw_close(self): ...

    def _hw_static(self, word: int, galvo) -> None: ...

    def _hw_galvos(self) -> tuple[float, float] | None:
        """Volts that are on the outputs of the mirrors now, if the board can measure them."""

    def _hw_play(self, gen: Generator) -> None:
        """Play gen from its first sample on the board's own clock. Sets self.playing once it runs."""

    def _hw_follow(self, gen) -> None:
        """Play one burst of gen (ExposureClocked) for each edge of the exposure output of camera gen.follows, and call
        self._follow() with what happened. Sets self.playing when the lines wait for the first exposure."""
