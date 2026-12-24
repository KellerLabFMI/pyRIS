"""Stimulation from the auxiliary computer: its board waits for the start trigger of the recording and then gives the pulses of all
armed modules by its own clock (drivers/pulse_out/).

A recording of several files has a start trigger for each. The board follows only the first one; the pulses go on through the files. It is
loaded again when the signal was low for longer than the pause between two files, so that no file starts the pulses anew.
This runs in the thread that reads the inputs: a slow disk must not hold it up.
"""

from __future__ import annotations

import threading
import time
from bisect import bisect_right
from pathlib import Path

import numpy as np

from ... import drivers
from ..stim.control import Play, StimControl, write_given
from ..stim.modules import MODULES
from ..stim.photoconversion import Events
from ..vrcontrol import status
from .pulse_out import split_line
from .sound_out import split_output

LONGEST_S = 1800.0  # all samples are in the memory of the driver


class Run:
    """The stimulation of one recording."""

    def __init__(self, rise: int, plays, settings: dict):
        self.rises = [rise]  # start triggers of its files, in samples of the inputs
        self.plays, self.settings = plays, settings
        self.played: int | None = None  # samples of the board, once it is over
        self.events = False  # plays is one stimulus, given again and again
        self.fired: list[tuple[int, float]] = []  # light at events: (sample of the board at which it was told to play, s of the event)
        self.vr: list[list] = []  # perturbations of the VR controller, seen at an input: [begin, end or None, volts] in samples of the inputs
        self.files: dict[int, Path] = {}  # start trigger -> path of the file without its ending
        self.saved = False


class AuxStim(StimControl):
    here = "aux"

    def __init__(self, engine, follows_s: float):
        super().__init__(engine)
        self.follows_s = follows_s  # low for longer: the recording is over
        self.board = None
        self.sound = None  # the sound card
        self.run: Run | None = None
        self.runs: list[Run] = []  # until their files are written
        self._on_events = ""  # the module whose stimulus is loaded and waits for events
        self._finder: Events | None = None
        self.ball_cm_per_v, self._ball_asked = 0.0, float("-inf")  # calibration of the ball, from the VR controller; 0: none
        self._loaded: tuple = ([], {})  # what the board waits with: pulses, settings of their modules
        self._lock = threading.RLock()  # the window arms, the reading thread follows the signal
        self._forget_signal()

    # ------------------------------------------------------------------ the board
    def rate(self) -> float:
        return float(self.cfg["pulse_out"]["sample_rate_hz"])

    def _device(self, kind: str = "pulse_out") -> str:
        """The board with the start trigger; empty: not entered."""
        return str(self.cfg[kind]["start_in"]).strip().strip("/").split("/")[0]

    @property
    def simulated(self) -> bool:
        return drivers.is_simulated(self.cfg, "pulse_out")

    def cannot(self, key):
        kind = self.modules[key].board
        if drivers.is_simulated(self.cfg, kind):
            return "" if self.e.simulated else "Its board is only simulated, the recorder's is not (Settings, Stimulation)."
        return "" if self._device(kind) else "The input of the start trigger is not set (Settings, Stimulation)."

    def line_problem(self, key, signal, line):
        kind = self.modules[key].board
        try:
            device, _ = split_output(line) if kind == "sound_out" else split_line(line)
        except ValueError as error:
            return str(error)
        own = self._device(kind)
        if kind == "sound_out" and device.lower() == self._device().lower():
            return f"{device} gives the pulses of the other modules. Sound needs a board of its own."
        return f"{line} is not on {own}, the board with the start trigger." if own and device.lower() != own.lower() else ""

    def busy(self) -> bool:
        return self.run is not None or self.e.state == "recording"

    def look_around(self, at_once: bool = False) -> None:
        """What one volt of the running signal means, as the VR controller says for its present gain. While a module waits for events it stays as it
        was. Reads a small file, so never in the thread that reads the inputs."""
        file, now = getattr(self.e, "vr_file", None), time.monotonic()
        if file is None or self._on_events or not at_once and now < self._ball_asked + 2:
            return
        self._ball_asked = now
        try:
            self.ball_cm_per_v = float(status.read(file).get("VR_controller.pyris_running_cm_per_V") or 0)
        except (RuntimeError, ValueError):
            self.ball_cm_per_v = 0.0

    def settings(self, key):
        s = super().settings(key)
        if key == "photoconversion" and not float(s["cm_per_v"]) and self.cfg["events"]["running"]["gives"] == "position":
            s["cm_per_v"] = self.ball_cm_per_v
        return s

    def problems(self, key):
        out = super().problems(key)
        module, s = self.modules[key], self.settings(key)
        if not out and module.on_events(s):
            return module.event_problems(s, self.cfg)
        if not out and module.board == "sound_out":
            out = self._sound_problems(module.sounds(s))
        if not out:
            end = max(int(off.max()) for _, off in self.edges(key).values()) / self.rate()
            if end > LONGEST_S:
                out.append(f"The last pulse ends after {end / 60:.1f} min; {LONGEST_S / 60:g} min are possible.")
        return out

    def _sound_problems(self, sounds) -> list[str]:
        card, out = self.cfg["sound_out"], []
        rate, highest = float(card["sample_rate_hz"]), float(card["highest_v"])
        if rate / self.rate() != round(rate / self.rate()) or rate < self.rate():
            out.append(f"The sound card needs a whole multiple of {self.rate():g} samples per second (Settings, Stimulation).")
        if any(v > highest for _, v in sounds):
            out.append(f"More than {highest:g} V, the highest for this speaker (sound_out.highest_v).")
        if any(2.5 * hz > rate for hz, _ in sounds):
            out.append(f"A tone is too high for {rate:g} samples per second.")
        return out

    # ------------------------------------------------------------------ arming
    def arm(self, key):
        self.look_around(at_once=True)
        with self._lock:
            if not self.e.listening:
                raise RuntimeError("Listen first: the pulses follow the start trigger, which is not watched now.")
            if self.high is not False:
                raise RuntimeError("The start trigger is not low. Arm between two recordings.")
            super().arm(key)

    def disarm(self, key):
        with self._lock:
            super().disarm(key)

    def _load(self, keys):
        with self._lock:
            waits = [k for k in keys if self.modules[k].on_events(self.settings(k))]
            if waits and len(keys) > 1:
                raise ValueError(f"The board can wait for the events of {self.modules[waits[0]].name} or play other pulses, not both. "
                                 "Arm it alone, or give its light at fixed times.")
            plays, settings = self._one(waits[0]) if waits else self.plays(sorted(keys)), {k: self._in_words(k) for k in keys}
            self._loaded, self._on_events, self._finder = ([], {}), "", None
            for name, its in self._by_board(plays).items():
                board = getattr(self, name)
                if not its:
                    if board is not None:
                        board.end()
                    continue
                if board is None:
                    board, label, _ = drivers.connect(self.cfg, self._KINDS[name])
                    setattr(self, name, board)
                    self.e._msg(f"Stimulation: {label} is connected.")
                board.load(its, **({"at_once": True} if waits else {}))
            if not plays:
                return
            self._loaded, self._on_events = (plays, settings), waits[0] if waits else ""

    _KINDS = {"board": "pulse_out", "sound": "sound_out"}

    def _by_board(self, plays) -> dict:
        return {name: [p for p in plays if self.modules[p.module].board == kind] for name, kind in self._KINDS.items()}

    def _boards(self) -> list:
        return [b for b in (self.board, self.sound) if b is not None]

    def _end(self) -> None:
        """Both, also if one of them fails."""
        failed = []
        for b in self._boards():
            try:
                b.end()
            except Exception as error:
                failed.append(error)
        if failed:
            raise failed[0]

    def _played(self, run) -> int:
        """Samples of pulse_out since the start trigger."""
        if run.events:
            return self._now(run)
        return max((getattr(self, name).played() for name, its in self._by_board(run.plays).items() if its), default=0)

    def _one(self, key) -> list[Play]:
        """The stimulus of one event."""
        module, s, lines = self.modules[key], self.settings(key), self.lines(key)
        forms = module.forms(s, self.rate())
        return [Play(key, signal, lines[signal], on, off, forms.get(signal, ())) for signal, (on, off) in module.one(s, self.rate()).items() if signal in lines]

    def _in_words(self, key) -> str:
        m, own = self.modules[key], key not in MODULES
        return (f"{m.name}: " if own else "") + m.words(self.settings(key))

    def abort(self) -> None:
        """No more pulses, at once: all lines low, nothing armed. The recording goes on."""
        with self._lock:
            armed, self.armed = bool(self.armed), set()
            self._on_events, self._finder = "", None
            self._loaded = ([], {})
            if not self._boards():
                return
            if self.run is not None and self.run.played is None:
                self.run.played = self._played(self.run)
            self._end()
            if armed:
                self.e._msg("The stimulation was stopped, all its lines are low.", "WARN")

    def close(self) -> None:
        with self._lock:
            self.abort()
            boards, self.board, self.sound = self._boards(), None, None
            for board in boards:
                board.close()

    def state(self, key):
        if self.run is not None and key in self.run.settings and key in self.armed:
            if self.run.played is None and key == self._on_events:
                return "active", f"Waits for events, {len(self.run.fired)} of {int(self.settings(key)['number'])} stimuli given"
            return "active", "Runs with the recording" if self.run.played is None else "Stopped"
        return super().state(key)

    # ------------------------------------------------------------------ the start trigger, in the reading thread
    def _forget_signal(self) -> None:
        self.high: bool | None = None  # None: not watched
        self._pos = self._fell = 0

    def listen(self) -> None:
        with self._lock:
            self._forget_signal()
            self._finder = None  # the channels may be others now
            waits = self._on_events
            if waits and (why := self.problems(waits)):
                self.abort()
                self.e._msg(f"{self.modules[waits].name}: {why[0]}", "WARN")

    def feed(self, level: np.ndarray, rate: float, block: np.ndarray | None = None) -> None:
        """The start trigger, high or not, in all samples in turn; block: all inputs, for light at events. Never raises: the recording goes on whatever happens here."""
        if not len(level):
            return
        with self._lock:
            try:
                self._input_rate = rate
                self._follow(level, round(self.follows_s * rate))
                if self._on_events and block is not None:
                    self._at_events(block, rate)
                if block is not None and self.run is not None:
                    self._see_vr(block)
                if self.sound is not None and self.sound.problem():
                    raise RuntimeError(self.sound.problem())
            except Exception as error:
                self._failed(error)
            self._pos += len(level)

    def _follow(self, level, gap):
        before = np.concatenate([[bool(self.high)], level[:-1]])
        for i in np.flatnonzero(level != before):
            at = self._pos + int(i)
            if not level[i]:
                self._fell = at
            elif self.run is not None and at - self._fell <= gap:
                self.run.rises.append(at)
            else:
                late = self.run is not None  # it is still loaded with the pulses of the recording before
                self._over()
                self._begin(at, late=late, whole=self.high is not None)
        self.high = bool(level[-1])
        if self.run is not None and not self.high and self._pos + len(level) - self._fell > gap:
            self._over()

    def _now(self, run) -> int:
        """Samples of the board since the start trigger, by the inputs that were read until now."""
        return max(0, round((self._pos - run.rises[0]) / self._input_rate * self.rate()))

    def _at_events(self, block, rate):
        """Light for the events in this block. It is late by the time until the block was read (analog_in.block_ms) and a little more."""
        s, run = self.settings(self._on_events), self.run
        if self._finder is None:
            self._finder = Events(s, self.cfg, rate)
        for i in self._finder.feed(block).tolist():
            if run is None or run.played is not None or self._on_events not in run.settings or not self.high or self._pos + i < run.rises[0]:
                continue
            event = (self._pos + i - run.rises[0]) / rate
            now = round((self._pos + len(block) - run.rises[0]) / rate * self.rate())
            if event < float(s["start_delay_s"]) or len(run.fired) >= int(s["number"]) or \
                    run.fired and now - run.fired[-1][0] < float(s["gap_s"]) * self.rate():
                continue
            self.board.fire()
            run.fired.append((now, event))
            if len(run.fired) == int(s["number"]):
                self.e._msg(f"{self.modules[self._on_events].name}: all {len(run.fired)} stimuli of this recording are given.")

    def _see_vr(self, block):
        """The perturbations of the VR controller are shown with the stimulation. They are only read here."""
        channel, names = str(self.cfg["events"]["mismatch"]["channel"]).strip(), [c["name"] for c in self.cfg["channels"]]
        if channel not in names:
            return
        seen, first = self.run.vr, max(0, self.run.rises[0] - self._pos)
        v = block[first:, names.index(channel)]
        high = v > float(self.cfg["events"]["mismatch"]["from_v"])
        before = np.concatenate([[bool(seen) and seen[-1][1] is None], high[:-1]])
        for i in np.flatnonzero(high != before):
            at = self._pos + first + int(i)
            if high[i]:
                seen.append([at, None, round(float(np.median(v[i:i + 20])), 1)])
            else:
                seen[-1][1] = at

    def _begin(self, rise, late, whole):
        plays, settings = ([], {}) if late else self._loaded
        self.run = Run(rise, plays, settings)
        self.runs.append(self.run)
        self.run.events = bool(plays and self._on_events)
        if plays:
            if not self.run.events:
                for name, its in self._by_board(plays).items():
                    if its:
                        getattr(self, name).saw_start()
            self.e._msg(f"Stimulation runs with this recording: {', '.join(self.modules[k].name for k in settings)}.")
        missing = [self.modules[k].name for k in self.chosen() if k not in settings]
        if missing and whole:
            self.e._msg(f"No stimulation in this recording by {', '.join(missing)}: chosen, but " + (
                "the recording began too soon after the one before." if late else "not armed."), "ERROR")

    def _over(self):
        run, self.run = self.run, None
        if run is None:
            return
        try:
            if run.played is None:
                run.played = self._played(run)
                silent = [(name, its) for name, its in self._by_board(run.plays).items() if its and not run.events and getattr(self, name).played() == 0]
                for name, its in silent:
                    what = "stimulation" if name == "board" else "sound"
                    self.e._msg(f"The {what} was armed, but its board has not seen the start trigger: no pulses were given.", "ERROR")
                    run.plays = [p for p in run.plays if not any(p is q for q in its)]
            if run.vr and run.vr[-1][1] is None:
                run.vr[-1][1] = self._pos
            self._end()
            for k in [k for k in self.armed if self.modules[k].once and k in run.settings]:
                self.armed.discard(k)
                self.e._msg(f"{self.modules[k].name} is no longer armed.")
            if self.armed:
                self._load(set(self.armed))
        finally:
            try:
                self._save(run)
            except OSError as error:
                self.e._msg(f"The times of the stimulation could not be written: {error}", "ERROR")

    def _failed(self, error):
        self.e._msg(f"Stimulation: {error or type(error).__name__}. Nothing is armed any more.", "ERROR")
        try:
            self.abort()
        except Exception as again:
            self.e._msg(f"Its lines may be high: {again}. Switch the stimulator off.", "ERROR")

    def ended(self) -> None:
        """Listening has stopped: no pulses without a recording."""
        with self._lock:
            try:
                self.abort()
                self._over()
            except Exception as error:
                self._failed(error)
            self._forget_signal()

    # ------------------------------------------------------------------ what was given
    def of_file(self, rise: int) -> Run | None:
        """The stimulation of the file with this start trigger."""
        with self._lock:
            return next((r for r in self.runs if rise in r.rises), None)

    def file_saved(self, rise: int, path: Path, rate: float) -> None:
        with self._lock:
            run = self.of_file(rise)
            if run is not None:
                run.files[rise] = path
                self._input_rate = rate
                self._save(run)

    def _save(self, run) -> None:
        """Once the pulses are over and all files have their names."""
        if run.saved or run is self.run or len(run.files) < len(run.rises):
            return
        run.saved = True
        self.runs.remove(run)
        plays, event_of = (self._all(run), lambda on: run.fired[bisect_right(told, on) - 1][1]) if run.events else (run.plays, None)
        told = [tick for tick, _ in run.fired]
        seen, tick = [], lambda k: round((k - run.rises[0]) / self._input_rate * self.rate())
        if run.vr:
            on, off = (np.array([tick(p[i]) for p in run.vr], np.int64) for i in (0, 1))
            seen = [Play("vr", "perturbation", self.cfg["events"]["mismatch"]["channel"], on, off, tuple((1, "square", p[2]) for p in run.vr))]
        starts = [tick(r) for r in run.rises]
        for rise, first, before in zip(run.rises, starts, [*starts[1:], None]):
            path = run.files[rise]
            write_given(path.with_name(f"{path.name}_estim.csv"), plays, self.rate(), first, before, run.played, event_of=event_of, seen=seen)

    @staticmethod
    def _all(run) -> list[Play]:
        """The stimuli of all events."""
        ticks = np.array([tick for tick, _ in run.fired], np.int64)[:, None]
        return [Play(p.module, p.signal, p.line, (ticks + p.on).ravel(), (ticks + p.off).ravel(), p.forms * len(ticks)) for p in run.plays]
