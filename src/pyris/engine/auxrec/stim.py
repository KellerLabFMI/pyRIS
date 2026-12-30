"""Stimulation from the auxiliary computer: its board waits for the start trigger of the recording and then gives the pulses of all
armed modules by its own clock (drivers/pulse_out/).

A recording of several files has a start trigger for each. The board follows only the first one; the pulses go on through the files. It is
loaded again when the signal was low for longer than the pause between two files, so that no file starts the pulses anew.
This runs in the thread that reads the inputs: a slow disk must not hold it up.

A module can wait for a trigger of its own in place of the start of the recording (engine/triggers/). Then the board plays its pulses whenever the trigger comes.
Several modules can wait at once, each for its own. On one part of the board, the digital lines or the analog outputs, only one of them plays at a time: a trigger
that comes meanwhile is left out and counted.
"""

from __future__ import annotations

import random
import threading
import time
from collections import deque
from pathlib import Path

import numpy as np

from ... import drivers
from .. import enforced
from ..config import save_overrides
from ..function_generator import pulses
from ..sampling import SHORT_US, what_to_know
from ..stim.control import Play, StimControl, write_given
from ..stim.modules import MODULES
from ..stim.precision import COARSE_US, FINE_US, BoardLimits, Need, Precision, in_words
from ..triggers.live import hub
from ..triggers.script import needed
from ..triggers.settings import LINK, SCRIPT, SPEED, TRACE, how_late
from ..triggers.settings import problems as trigger_problems
from ..triggers.settings import words as trigger_words
from ..triggers.watch import Watch
from ..vrcontrol import status
from .pulse_out import LONGEST_ON_CALL_S, is_digital, parts_of, split_line
from .sound_out import split_output

TEST = "by hand"  # name of what is on call for the panel Test outputs
NO_RECORDER_HZ = 100  # of what is shown while the recorder does not listen
LONGEST_S = 4 * 3600.0  # the boards count their samples up to 2 ** 32: 6 h at the 200 kHz of the sound card


class Run:
    """The stimulation of one recording."""

    def __init__(self, rise: int, plays, on_call: dict, settings: dict):
        self.rises = [rise]  # start triggers of its files, in samples of the inputs
        self.plays, self.on_call, self.settings = plays, on_call, settings  # on_call: module -> what each of its triggers starts
        self.scripts: dict[str, str] = {}  # module -> the script that decides
        self.played: int | None = None  # samples of the board, once it is over
        self.ended: int | None = None  # the same for the modules that wait for triggers
        self.fired: dict[str, list[tuple[int, float]]] = {k: [] for k in on_call}  # (sample of the board at which it was told to play, s of the trigger)
        self.free: dict = {}  # part of a board -> sample from which on it does not play any more
        self.vr: list[list] = []  # perturbations of the VR controller, seen at an input: [begin, end or None, volts] in samples of the inputs
        self.files: dict[int, Path] = {}  # start trigger -> path of the file without its ending
        self.saved = False


class AuxStim(StimControl):
    here = "aux"
    finds_triggers = True

    def __init__(self, engine, follows_s: float):
        super().__init__(engine)
        self.follows_s = follows_s  # low for longer: the recording is over
        self.board = None
        self.sound = None  # the sound card
        self.hand_until = 0.0  # time.monotonic() at which the train that was given by hand is over
        self.limits: BoardLimits | None = None  # of the board of the pulses, once it was asked
        self.run: Run | None = None
        self.runs: list[Run] = []  # until their files are written
        self._watches: dict[str, Watch | None] = {}  # module that waits for its trigger -> what finds it, None: made with the next samples
        self.delays_ms: dict[str, deque] = {}  # module -> from the trigger to the call of the board, of the last ones
        self.ball_cm_per_v, self._ball_asked = 0.0, float("-inf")  # calibration of the ball, from the VR controller; 0: none
        self._loaded: tuple = ([], {}, {})  # what the board waits with: pulses, what comes with a trigger, settings of their modules
        self._lock = threading.RLock()  # the window arms, the reading thread follows the signal
        self._draw_again()
        self._forget_signal()

    # ------------------------------------------------------------------ the board
    def rate(self) -> float:
        return float(self.cfg["pulse_out"]["sample_rate_hz"])

    def set_step(self, key, us):
        """For all modules of the board. Kept for the next start; what is armed has to be armed again."""
        with self._lock:
            if us not in self.precision(key).choices:
                raise ValueError(f"Steps of {in_words(us)} cannot be chosen.")
            if self.busy():
                raise RuntimeError("Not while a recording runs.")
            if self.runs:
                raise RuntimeError("The last recording is still being written. Try again in a moment.")
            enforced.allow(self.cfg, {"pulse_out": {"sample_rate_hz": 1e6 / us}})
            for k in list(self.armed):
                self._disarm(k)
            for board in self._boards():  # they were made for the other step
                board.close()
            self.board = self.sound = None
            self.cfg["pulse_out"]["sample_rate_hz"] = 1e6 / us
            save_overrides(self.cfg, {"pulse_out": {"sample_rate_hz": 1e6 / us}})
            self.e._msg(f"The pulses are timed in steps of {in_words(us)}.")

    def ask_board(self, key):
        """Connects to it, if that was not done yet."""
        if self.modules[key].board != "pulse_out" or not self._device() or self.limits is not None:
            return
        with self._lock:
            if self.busy():
                raise RuntimeError("Not while a recording runs.")
            self.limits = self._connect("board").limits()

    def precision(self, key, us=None):
        module, s, now = self.modules[key], self.settings(key), 1e6 / self.rate()
        us = us or now
        rate = 1e6 / us
        sound = module.board == "sound_out"
        start = str(self.cfg[module.board]["start_in"]).strip()
        needs = [Need(f"Start trigger at an input of the {'sound card' if sound else 'board'}", bool(start) or self.simulated,
                      start or ("simulated" if self.simulated else "not entered (Settings, Stimulation)."))]
        needs += [self._sound_rate(rate)] if sound else self._board_needs(key, rate)
        if not sound:
            needs += module.stimulator(s)
        recorder = float(self.cfg["analog_in"]["sample_rate_hz"])
        needs.append(Need(f"To see each of these steps in the recording, {rate:,.0f} samples per second at its inputs", recorder >= rate or None,
                          f"now {recorder:,.0f}. The pulses do not need this, their times are in _estim.csv."))
        block = min(float(self.cfg["analog_in"][k]) for k in ("block_ms", "trigger_block_ms"))
        return Precision(us, tuple(sorted({FINE_US, COARSE_US, now})), after_start="" if self.waits(key) else "less than one step, the trigger starts the board itself",
                         after_event=(f"up to about {2 * block:.0f} ms. " + how_late(self.delays_ms.get(key, ()), self.trigger(key), self.late_values(self.trigger(key)))).rstrip(". ") if self.waits(key) else "", needs=tuple(needs),
                         tip=what_to_know(len(self.cfg["channels"]), rate, getattr(getattr(self.e, "device", None), "limits", None)) if us < SHORT_US else ())

    def _sound_rate(self, rate) -> Need:
        hz = float(self.cfg["sound_out"]["sample_rate_hz"])
        return Need(f"A sound card with a whole multiple of {rate:,.0f} samples per second", hz % rate == 0, f"it is set to {hz:,.0f}.")

    def _board_needs(self, key, rate) -> list[Need]:
        """What the board has to do for the lines of this module, or for the kind of lines that it will have."""
        lines = list(self.lines(key).values())
        used = {line for k in (*self.chosen(), key) if self.modules[k].board == "pulse_out" for line in self.lines(k).values()}
        try:
            digital = [is_digital(line) for line in lines] or [not self.modules[key].forms(self.settings(key))]
            count = {d: sum(is_digital(line) == d for line in used) for d in (True, False)}
        except ValueError as error:
            return [Need("Lines with a clock", False, str(error))]
        out, limits = [], self.limits
        for d in sorted(set(digital), reverse=True):
            what, hz, there = ("digital lines", limits and limits.digital_hz, limits and limits.digital_lines) if d else \
                ("analog outputs", limits and limits.analog_hz, limits and limits.analog_lines)
            words = f"{what.capitalize()} with a clock of their own, {rate:,.0f} samples per second or more"
            if limits is None:
                out.append(Need(words, None, "the board has not been asked yet."))
            elif hz == 0:
                out.append(Need(words, False, f"{limits.name} has none." + (" X Series boards (63xx) have one." if d else "") + (" Its analog outputs may do: enter one as the line, for example "
                                                                           f"{self._device() or 'Dev1'}/ao0." if d and limits.analog_hz >= rate else "")))
            else:
                out.append(Need(words, hz >= rate, f"{limits.name} gives up to {hz:,.0f}." + ("" if hz >= rate else " Choose the longer step.")))
            if limits is not None and hz:
                out.append(Need(f"{count[d]} {what if count[d] != 1 else what[:-1]} at the same time", count[d] <= there, f"the board has {there}."))
            if not d:
                out.append(Need("No other program uses the analog outputs of this board", None, "the VR controller does, if its outputs are on the same board."))
        return out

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
        if file is None or self._watches or not at_once and now < self._ball_asked + 2:
            return
        self._ball_asked = now
        try:
            self.ball_cm_per_v = float(status.read(file, patient=at_once).get("VR_controller.pyris_running_cm_per_V") or 0)
        except (RuntimeError, ValueError):
            self.ball_cm_per_v = 0.0

    def _ball(self, s: dict) -> dict:
        """Without a number of the user, that of the VR controller."""
        if not float(s["cm_per_v"]) and self.cfg["events"]["running"]["gives"] == "position":
            s["cm_per_v"] = self.ball_cm_per_v
        return s

    def trigger(self, key):
        return self._ball(super().trigger(key))

    def traces(self, source="here"):
        return [*self._recorded(source), *hub.channels()]

    def _recorded(self, source) -> list[dict]:
        """The traces of the recorder alone."""
        if source == LINK:
            return self.e.link.channels if self.e.link is not None else []
        return self.cfg["channels"]

    def names(self, t: dict) -> tuple[list[str], list[str]]:
        """For a Watch with this trigger: the traces of its blocks, and what there is beside them."""
        return [c["name"] for c in self._recorded(self._source(t))], [c["name"] for c in hub.channels()]

    def latest(self, names, seconds: float, source: str = "here") -> tuple[np.ndarray, np.ndarray]:
        """(time in s, 0 is now; [samples x names]) of these traces, at the times at which the recorder has samples. While it has none only the other sources are there."""
        hub.want()
        now, recorder = time.perf_counter(), self.e if source != LINK else self.e.link
        t, v = recorder.latest(seconds) if recorder is not None else (np.zeros(0), np.zeros((0, 0)))
        there, known = [c["name"] for c in self._recorded(source)], {}
        if len(t) and v.shape[1] == len(there):
            known = {n: k for k, n in enumerate(there)}
        elif not len(t):
            t = np.arange(-round(seconds * NO_RECORDER_HZ), 1) / NO_RECORDER_HZ
        out, others = np.full((len(t), len(names)), np.nan), [n for n in names if n not in there]
        for k, n in enumerate(names):
            if n in known:
                out[:, k] = v[:, known[n]]
        if others:
            out[:, [k for k, n in enumerate(names) if n not in there]] = hub.at(now + t, others)
        return t, out

    def reads(self, source: str = "here") -> bool:
        """The recorder has samples now: without them no trigger comes."""
        recorder = self.e if source != LINK else self.e.link
        return recorder is not None and len(recorder.latest(0.1)[0]) > 1

    def late_values(self, t: dict) -> list[tuple[str, float]]:
        """(source, s until its values are known here) of what this trigger needs beside the traces."""
        if t["starts"] not in (SCRIPT, TRACE):
            return []
        recorded, live = self.names(t)
        uses = [t["channel"]] if t["starts"] == TRACE else [[*recorded, *live][k] for k in needed(t["script"], [*recorded, *live])]
        found = [f[0] for n in uses if n not in recorded and (f := hub.of(n)) is not None]
        return [(s.title, s.late[0]) for s in dict.fromkeys(found) if s.late]

    def settings(self, key):
        s = super().settings(key)
        if key == "photoconversion":
            self._ball(s)
        if self.modules[key].draws(s):
            s["drawn_with"] = self._drawn_with
        return s

    def _draw_again(self) -> None:
        """Another number for the modules whose pulses are drawn by chance. The settings of a recording have it, so that its trials can be made again."""
        self._drawn_with = random.randrange(1, 100000)

    def problems(self, key):
        out = super().problems(key)
        module, s, waits = self.modules[key], self.settings(key), self.waits(key)
        if waits and not out:
            t = self.trigger(key)
            out = [why] if (why := module.not_with_triggers(s)) else trigger_problems(t, self.cfg, [c["name"] for c in self.traces(self._source(t))])
        if not out:
            out = [f"{line} is on the clock of {other}, a behaviour event that is armed." for line in self.lines(key).values() if (other := self.e.events.clash(line))]
        if not out and module.board == "sound_out":
            out = self._sound_problems(module.sounds(s))
        if not out:
            out = self.precision(key).refused()
        if waits and not out:
            seconds = max(int(p.off.max()) for p in self.one(key)) / self.rate()
            if seconds > LONGEST_ON_CALL_S:
                out.append(f"With a trigger the pulses last {LONGEST_ON_CALL_S:g} s at most, these last {seconds:.1f} s. Shorten them, or start them with the recording.")
        elif not out:
            end = max(int(off.max()) for _, off in self.edges(key).values()) / self.rate()
            if end > LONGEST_S:
                out.append(f"The last pulse ends after {end / 3600:.2f} h; {LONGEST_S / 3600:g} h are possible.")
        return out

    @staticmethod
    def _source(t) -> str:
        """Whose traces: the running signal and what goes with it are always those of this computer."""
        return "here" if t["starts"] in SPEED else t["source"]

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
            if self.hand_until > time.monotonic():
                raise RuntimeError("A train that was given by hand still runs.")
            if self.high is not False:
                raise RuntimeError("The start trigger is not low. Arm between two recordings.")
            self.ask_board(key)
            super().arm(key)

    def disarm(self, key):
        with self._lock:
            super().disarm(key)

    def _load(self, keys):
        with self._lock:
            on_call = {k: self.one(k) for k in sorted(keys) if self.waits(k)}
            plays, settings = self.plays(sorted(set(keys) - set(on_call))), {k: self._in_words(k) for k in keys}
            self._clash(plays, on_call)
            self._loaded = ([], {}, {})
            called = self._called_by_board(on_call)
            try:
                for name, its in self._by_board(plays).items():
                    board = getattr(self, name)
                    if not its and not called[name]:
                        if board is not None:
                            board.end()
                        continue
                    board = self._connect(name)
                    board.load(its, **({"on_call": called[name]} if called[name] else {}))
            except Exception:
                self._watch(())
                raise
            self._loaded = (plays, on_call, settings)
            self._watch(on_call)

    def _clash(self, plays, on_call) -> None:
        """ValueError if a part of the board would have to follow the start of the recording and wait for triggers as well."""
        def names(modules):
            return " and ".join(self.modules[k].name for k in sorted(modules))
        start = [p for p in plays if self.modules[p.module].board == "pulse_out"]
        for name, its in self._called_by_board(on_call)["board"].items():
            for part in parts_of(its):
                if others := {p.module for p in start if is_digital(p.line) == part}:
                    what, other = ("digital lines", "an analog output") if part else ("analog outputs", "a digital line")
                    raise ValueError(f"{names([name])} waits for a trigger and {names(others)} for the start of the recording. The {what} of a board have one clock and "
                                     f"can only do one of the two. Give both a trigger, or move one of them to {other}.")

    def _watch(self, keys, anew: bool = False) -> None:
        """From now on triggers are looked for, for these modules. What finds them is made with the next samples, whose rate is then known; what is there already and
        has the same settings goes on, so that a script does not begin again after each recording."""
        old, self._watches = self._watches, dict.fromkeys(keys)
        for key, w in old.items():
            if w is not None and not anew and key in self._watches and w.t == self.trigger(key):
                self._watches[key] = w
            elif w is not None:
                w.end()
        self.delays_ms = {k: self.delays_ms.get(k, deque(maxlen=200)) for k in keys}

    _KINDS = {"board": "pulse_out", "sound": "sound_out"}

    def _connect(self, name):
        board = getattr(self, name)
        if board is None:
            board, label, _ = drivers.connect(self.cfg, self._KINDS[name])
            setattr(self, name, board)
            board.tell = self.e._msg
            self.e._msg(f"Stimulation: {label} is connected.")
        return board

    def _by_board(self, plays) -> dict:
        return {name: [p for p in plays if self.modules[p.module].board == kind] for name, kind in self._KINDS.items()}

    def _called_by_board(self, on_call: dict) -> dict:
        return {name: {k: its for k, its in on_call.items() if self.modules[k].board == kind} for name, kind in self._KINDS.items()}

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
        boards = [getattr(self, name) for name, its in self._by_board(run.plays).items() if its]
        given = max((b.played() for b in boards), default=0)
        return min(given, self._now(run)) if any(b.problem() for b in boards) else given  # one that failed does not know it well

    def _in_words(self, key) -> str:
        m, own = self.modules[key], key not in MODULES
        starts = trigger_words(self.trigger(key))
        return "; ".join(x for x in ((f"{m.name}: " if own else "") + m.words(self.settings(key)), starts, self.light(key)) if x)

    def abort(self) -> None:
        """No more pulses, at once: all lines low, nothing armed. The recording goes on."""
        with self._lock:
            armed, self.armed = bool(self.armed), set()
            self._watch(())
            self._loaded = ([], {}, {})
            self.hand_until = 0.0
            if not self._boards():
                return
            if self.run is not None and self.run.played is None:
                self.run.played, self.run.ended = self._played(self.run), self._now(self.run)
            self._end()
            if armed:
                self.e._msg("The stimulation was stopped, all its lines are low.", "WARN")

    def test(self, key: str, signal: str, wave: dict | None, seconds: float, form) -> None:
        """One line by hand (hand_tests.py), from the memory of the board, which ends it. form: volts of an analog output, None for a digital line, or forms of a
        sound as in Play."""
        with self._lock:
            if self.armed or self.run is not None:
                raise RuntimeError("Not while the stimulation is armed.")
            if why := self.cannot(key):
                raise RuntimeError(why)
            on, off = pulses(wave, self.rate(), seconds)
            forms = form if isinstance(form, tuple) else () if form is None else ((len(on), "square", float(form)),)
            board = self._connect(next(name for name, kind in self._KINDS.items() if kind == self.modules[key].board))
            try:
                board.load([], on_call={TEST: [Play(key, signal, self.lines(key)[signal], on, off, forms)]})
                board.fire(TEST)
            except Exception:
                board.end()
                raise

    def not_by_hand(self, key):
        if key in self.armed:
            return "The pulses are on: switch them off to give one train by hand."
        if self.armed:
            return "Not while the pulses of another device are on."
        if self.busy():
            return "Not while a recording runs."
        if self.hand_until > time.monotonic():
            return "A train runs."
        if problems := StimControl.problems(self, key):
            return problems[0]
        try:
            seconds = self._seconds(self.train(key))
        except ValueError as error:
            return str(error)
        return f"By hand {LONGEST_ON_CALL_S:g} s at most, this train lasts {seconds:.0f} s." if seconds > LONGEST_ON_CALL_S else ""

    def _seconds(self, plays) -> float:
        return max(int(p.off.max()) for p in plays) / self.rate()

    def by_hand(self, key):
        """One train now. It is in no file but as a trace: when a recording begins meanwhile, it ends."""
        with self._lock:
            if why := self.not_by_hand(key):
                raise RuntimeError(why)
            plays = [p for p in self.train(key) if p.line]
            board = self._connect(next(name for name, kind in self._KINDS.items() if kind == self.modules[key].board))
            try:
                board.load([], on_call={TEST: plays})
                board.fire(TEST)
            except Exception:
                board.end()
                raise
            self.hand_until = time.monotonic() + self._seconds(plays)
            self.trains_given[key] = self.times_given(key) + 1
            self.e._msg(f"{self.modules[key].name}: one train, given by hand.")

    def _end_hand(self) -> None:
        """A recording has only the pulses that its file tells of."""
        if self.hand_until > time.monotonic():
            self.hand_until = 0.0
            self._end()
            self.e._msg("The train that was given by hand was stopped, because a recording began.", "WARN")

    def end_test(self) -> None:
        with self._lock:
            self._end()

    def close(self) -> None:
        with self._lock:
            self.abort()
            boards, self.board, self.sound = self._boards(), None, None
            for board in boards:
                board.close()

    def state(self, key):
        if self.run is not None and key in self.run.settings and key in self.armed:
            if self.run.played is None and key in self._watches:
                w, n = self._watches[key], len(self.run.fired[key])
                out, most = (w.left_out, int(w.t["most"])) if w is not None else (0, 0)
                return "active", f"Waits for its trigger: came {n}{f' of {most}' if most else ''} time{'s' if n != 1 or most else ''}" + (f", {out} left out" if out else "")
            return "active", "Runs with the recording" if self.run.played is None else "Stopped"
        if key in self._watches:
            w = self._watches[key]
            return ("ok", "Armed, waits for its trigger") if w is not None and w.ready else ("busy", "Its trigger is made ready")
        return super().state(key)

    @property
    def looks(self) -> bool:
        """It looks for triggers, so the samples should come quickly."""
        return bool(self._watches)

    @property
    def recording_since(self) -> int | None:
        """The sample with the start trigger of the recording that runs now; None: none runs."""
        run = self.run
        return run.rises[0] if run is not None and self.high else None

    # ------------------------------------------------------------------ the start trigger, in the reading thread
    def _forget_signal(self) -> None:
        self.high: bool | None = None  # None: not watched
        self._pos = self._fell = self._seen = 0
        self._seen_at = 0.0

    def listen(self) -> None:
        with self._lock:
            self._forget_signal()
            keys = list(self._watches)
            self._watch(keys, anew=True)  # the channels may be others now, and the samples are counted anew
            for key in keys:
                if why := self.problems(key):
                    self.abort()
                    self.e._msg(f"{self.modules[key].name}: {why[0]}", "WARN")
                    break

    def feed(self, level: np.ndarray, rate: float, block: np.ndarray | None = None) -> None:
        """The start trigger, high or not, in all samples in turn; block: all inputs, for triggers. Never raises: the recording goes on whatever happens here."""
        if not len(level):
            return
        with self._lock:
            try:
                self._input_rate, self._seen, self._seen_at = rate, self._pos + len(level), time.perf_counter()
                self._follow(level, round(self.follows_s * rate))
                if self._watches and block is not None:
                    self._look(block, rate)
                if block is not None and self.run is not None:
                    self._see_vr(block)
                for b in self._boards():
                    if b.problem():
                        raise RuntimeError(b.problem())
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

    def _look(self, block, rate) -> None:
        """For triggers in this block. What they start is late by the time until the block was read, and a little more."""
        for key, w in list(self._watches.items()):
            if self._source(self.trigger(key)) != LINK:
                if w is None:
                    w = self._watches[key] = self._waiting(key, self.trigger(key), self.cfg["channels"], rate)
                w.feed(block, self._pos, self._since(key))

    def link_begins(self) -> None:
        """The other computer counts its samples from 0 again."""
        with self._lock:
            for key, w in self._watches.items():
                if w is not None and self._source(w.t) == LINK:
                    w.end()
                    self._watches[key] = None

    def feed_link(self, block, first: int, since: int | None) -> None:
        """Samples of the recorder of another computer. In its recording it is the same start trigger."""
        with self._lock:
            for key, w in list(self._watches.items()):
                t = self.trigger(key)
                if self._source(t) == LINK:
                    if w is None:
                        w = self._watches[key] = self._waiting(key, t, self.e.link.channels, self.e.link.rate)
                    w.feed(block, first, since if self._since(key) is not None else None)

    def _waiting(self, key, t, channels, rate) -> Watch:
        name, live = self.modules[key].name, self.names(t)[1]
        return Watch(t, self.cfg, [c["name"] for c in channels], rate, self._lock, lambda sample, seconds: self._give(key, sample, seconds),
                     lambda why: self._no_trigger(key, why), lambda words: self.e._msg(f"The trigger script of {name} says: {words}"), live=live)

    def _since(self, key) -> int | None:
        """The start of the recording in which this module can give something now."""
        run = self.run
        return run.rises[0] if run is not None and run.played is None and key in run.on_call and self.high else None

    def _give(self, key, sample, seconds) -> bool:
        """The trigger of this module came, so many s after the start of the recording. Also in the thread of a script."""
        run = self.run
        if run is None or run.played is not None or key not in run.on_call:
            return False
        t = self._watches[key].t
        since = time.perf_counter() - self._seen_at if t["starts"] == SCRIPT or self._source(t) == LINK else 0.0  # these answer later than in the reading thread
        now = max(0, round(((self._seen - run.rises[0]) / self._input_rate + since) * self.rate()))
        plays, sound = run.on_call[key], self.modules[key].board == "sound_out"
        parts = {"sound"} if sound else parts_of(plays)
        try:
            if any(run.free.get(p, 0) > now for p in parts) or not (self.sound if sound else self.board).fire(key):
                return False
        except Exception as error:
            self._failed(error)
            return False
        run.free.update(dict.fromkeys(parts, now + max(int(p.off[-1]) for p in plays) + 1))
        run.fired[key].append((now, seconds))
        self.trains_given[key] = self.times_given(key) + 1
        self.e.outside.given(self.modules[key].name, now / self.rate())
        self.delays_ms[key].append(1000 * (self.e.link.since(sample) if self._source(t) == LINK else now / self.rate() - seconds))
        if len(run.fired[key]) == int(t["most"]):
            self.e._msg(f"{self.modules[key].name}: its trigger has come as often as it may in this recording, {len(run.fired[key])} time{'s' * (len(run.fired[key]) != 1)}.")
        return True

    def _no_trigger(self, key, why) -> None:
        """A script has ended. What it has started plays on, the other modules are not touched."""
        if key not in self._watches:
            return
        self._watches[key].end()
        self._watches.pop(key)
        self.armed.discard(key)
        self.e._msg(f"The trigger script of {self.modules[key].name}: {why} {self.modules[key].name} is no longer armed.", "ERROR")
        if self.run is None:
            try:
                self._load(set(self.armed))
            except Exception as error:
                self._failed(error)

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
        self._end_hand()
        plays, on_call, settings = ([], {}, {}) if late else self._loaded
        for key in {p.module for p in plays}:
            self.trains_given[key] = self.times_given(key) + 1
        self.run = Run(rise, plays, on_call, settings)
        self.run.scripts = {k: t["script"] for k in on_call if (t := self.trigger(k))["starts"] == SCRIPT}
        self.runs.append(self.run)
        for name, its in self._by_board(plays).items():
            if its:
                getattr(self, name).saw_start()
        if settings:
            self.e._msg("Stimulation runs with this recording: " + ", ".join(self.modules[k].name + (" (waits for its trigger)" if k in on_call else "") for k in settings) + ".")
        for k in on_call:
            if self._watches.get(k) is None or not self._watches[k].ready:
                self.e._msg(f"The trigger of {self.modules[k].name} is not ready yet. What comes before it is, is missed.", "WARN")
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
                run.played, run.ended = self._played(run), self._now(run)
                silent = [(name, its) for name, its in self._by_board(run.plays).items() if its and getattr(self, name).played() == 0]
                for name, its in silent:
                    what = "stimulation" if name == "board" else "sound"
                    self.e._msg(f"The {what} was armed, but its board has not seen the start trigger: no pulses were given.", "ERROR")
                    run.plays = [p for p in run.plays if not any(p is q for q in its)]
            cut = {p.module for p, end in [*((p, run.played) for p in run.plays), *((p, run.ended) for p, _ in self._called(run))] if self.modules[p.module].device
                   and bool(((p.on < end) & (end < p.off)).any())}
            for k in run.on_call:
                if (w := self._watches.get(k)) is not None and (n := w.left_out):
                    self.e._msg(f"{self.modules[k].name}: {n} trigger{'s' * (n != 1)} came too soon after another one and gave nothing.")
            for k in sorted(cut):
                self.e._msg(f"{self.modules[k].name}: the recording ended before the current. It went to 0 at once, without its ramp.", "WARN")
            if run.vr and run.vr[-1][1] is None:
                run.vr[-1][1] = self._pos
            self._end()
            for k in [k for k in self.armed if self.modules[k].once and k in run.settings]:
                self.armed.discard(k)
                self.e._msg(f"{self.modules[k].name} is no longer armed.")
            self._draw_again()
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
        try:
            self._write(run)
        finally:
            self.runs.remove(run)  # not before: until then no other step can be chosen, and whoever asks is told that it is still being written

    def _write(self, run) -> None:
        seen, tick = [], lambda k: round((k - run.rises[0]) / self._input_rate * self.rate())
        if run.vr:
            on, off = (np.array([tick(p[i]) for p in run.vr], np.int64) for i in (0, 1))
            seen = [Play("vr", "perturbation", self.cfg["events"]["mismatch"]["channel"], on, off, tuple((1, "square", p[2]) for p in run.vr))]
        starts = [tick(r) for r in run.rises]
        for rise, first, before in zip(run.rises, starts, [*starts[1:], None]):
            path = run.files[rise]
            for key, text in run.scripts.items():
                path.with_name(f"{path.name}_trigger_{key}.py").write_text(text, encoding="utf-8", newline="")
            write_given(path.with_name(f"{path.name}_estim.csv"), run.plays, self.rate(), first, before, run.played, called=self._called(run), called_end=run.ended, seen=seen)

    @staticmethod
    def _called(run) -> list[tuple[Play, np.ndarray]]:
        """What was given at all triggers, and for each pulse the s of its trigger."""
        out = []
        for key, fired in run.fired.items():
            ticks, seconds = np.array([tick for tick, _ in fired], np.int64)[:, None], np.array([s for _, s in fired], float)
            if len(fired):
                out += [(Play(p.module, p.signal, p.line, (ticks + p.on).ravel(), (ticks + p.off).ravel(), p.forms * len(fired)), np.repeat(seconds, len(p.on)))
                        for p in run.on_call[key]]
        return out
