"""The stimuli for a participant, beside the recording of their EEG: the object that the window and the engine of the electrodes talk to. No Qt in here.

    settings -> [process that shows: show.py] -> screen, headset, sound card
                      | when each trial was really shown
                      v
    here -> mark() of the engine of the electrodes -> events of the recording

It can start with a recording and end it after the last trial."""

from __future__ import annotations

import copy
import multiprocessing as mp
import queue
import threading
import time

from ...drivers import NONE
from ..shutdown import end_process
from ..vr.replica import Replica
from .settings import WORLD_, cautions, check
from .show import KINDS, run
from .way import WayFile, give_time


def has_one(cfg: dict) -> bool:
    """Has this setup a screen, a headset or a sound card for a person?"""
    return any(cfg["hardware"].get(k, NONE) != NONE for k in KINDS)


class PersonStimuli:
    LOOK_S = 0.1

    def __init__(self, cfg: dict, msg, mark, recorder):
        """msg(text, level): log. mark([(when, name)]): into the recording. recorder: the engine whose recordings it goes along with."""
        self.cfg, self._msg, self._mark, self.recorder = cfg, msg, mark, recorder
        self.starting, self.showing, self.ended, self._closing = True, False, False, False
        self.labels: dict = {}
        self.errors: dict = {}
        self.address: dict = {}  # of the page for the headset
        self.words = ("busy", "Starting")  # of the headset
        self.plan: dict = {}  # of what runs, or ran last
        self.start_at = 0.0
        self.shown: list[tuple] = []  # (trial, when, name)
        self.problem = ""
        self._with = None  # the recording that it has started with
        self._was = ""
        self._way = WayFile(self._msg)  # where the person was, beside the recording
        self.marks: list[tuple] = []  # (when, name) of the last events that were put into a recording
        ctx = mp.get_context("spawn")
        self.replica = Replica(ctx, "person")  # draws the virtual reality small, for the window
        self._commands, self._events, self.numbers = ctx.Queue(), ctx.Queue(), ctx.Array("d", 3, lock=False)
        mine = {k: copy.deepcopy(cfg[k]) for k in ("hardware", "person_stimuli", "simulation")}
        mine.update({k: v for k, v in cfg.items() if k.startswith("_") and isinstance(v, (str, bool, int, float))})
        self.process = ctx.Process(target=run, args=(mine, self._commands, self._events, self.numbers, self.replica.values), name="pyRIS stimuli for a participant", daemon=True)
        self.process.start()
        self._thread = threading.Thread(target=self._listen, name="stimuli for a participant", daemon=True)
        self._thread.start()

    # ------------------------------------------------------------------ for the window
    @property
    def settings(self) -> dict:
        return self.cfg["person_stimuli"]

    @property
    def device_error(self) -> str:
        return " ".join(f"{'The screen for the participant' if k == 'person_screen' else 'The sound card'} cannot be used: {e}" for k, e in self.errors.items())

    @property
    def world(self) -> bool:
        """Is it the virtual reality?"""
        return self.settings["show"] == WORLD_

    @property
    def headset(self) -> bool:
        return bool(self.address)

    def now(self) -> float:
        """s since the start of the stimuli."""
        return time.perf_counter() - self.start_at

    def start(self) -> None:
        """ValueError or RuntimeError if that is not possible."""
        if self.ended:
            raise RuntimeError("The program that shows the stimuli has ended. Restart pyRIS.")
        if self.starting:
            raise RuntimeError("The devices are not connected yet.")
        if self.errors:
            raise RuntimeError(self.device_error)
        check(self.settings)
        self.problem, self.shown = "", []
        for text in cautions(self.settings):
            self._msg(text, "WARN")
        self.showing = True
        self._commands.put(("start", copy.deepcopy(self.settings)))

    def stop(self) -> None:
        if not self.ended:
            self._commands.put(("stop",))

    def connect(self) -> None:
        """Try again to open what is missing."""
        if self.errors and not self.starting and not self.ended:
            self.starting = True
            self._commands.put(("open",))

    def update(self) -> None:
        """The settings have changed. What is being shown stays as it is."""
        self._commands.put(("settings", copy.deepcopy(self.settings)))

    def do(self, what: str) -> None:
        """"cable" or "code", for a headset."""
        self._commands.put(("do", what))

    def about(self) -> dict:
        """Of what is shown, or was shown last, for the details of a recording: with its number, the same settings give the same order again."""
        return {"number_of_the_order": self.plan["seed"], "lasts_s": self.plan["lasts_s"]} if self.plan else {}

    def finish(self, name: str) -> None:
        """The recording with this name is complete: its file with the way of the person is closed."""
        self._way.close(name)

    def give_time(self, file, events_file) -> str:
        return give_time(file, events_file, self.marks)

    # ------------------------------------------------------------------ its thread
    def _listen(self) -> None:
        while True:
            try:
                name, *args = self._events.get(timeout=self.LOOK_S)
            except queue.Empty:
                if self.process.is_alive():
                    self._follow()
                    continue
                name, args = "ended", ["it has crashed or was ended from outside"]
            except (OSError, EOFError):
                return
            if name == "shown":
                self.shown += args[0]
                self._put([(at, what) for _, at, what in args[0]])
            elif name == "walked":
                self._way.add(args[0], self.recorder.writes_to)
            elif name == "opened":
                labels, errors, self.address = args
                for k in labels.keys() - self.labels.keys():
                    self._msg(f"{labels[k]} is ready for the stimuli.")
                for e in (e for k, e in errors.items() if self.starting or self.errors.get(k) != e):
                    self._msg(f"Stimuli for a participant: {e}", "ERROR")
                self.labels, self.errors, self.starting = labels, errors, False
            elif name == "started":
                self.plan, self.start_at = args
                what = self.plan["title"] if self.world else f"{self.settings['protocol']}, {self.plan['trials']} trials"
                self._msg(f"Stimuli: {what}, {self.plan['lasts_s'] / 60:.1f} min. Number of the order: {self.plan['seed']}.")
            elif name == "over":
                self._over("All trials were shown." if args[0] else "The stimuli were stopped.", args[0])
            elif name == "failed":
                self.problem = args[0]
                self._msg(f"The stimuli were not shown: {args[0]}", "ERROR")
                self.showing, self._with = False, None
            elif name == "words":
                self.words = tuple(args)
            elif name == "log":
                self._msg(*args)
            elif name == "ended":
                self.ended, self.starting, self.showing = True, False, False
                if not self._closing:
                    self.problem = args[0] or "without a reason"
                    self._msg(f"The program that shows the stimuli has ended: {self.problem}. The recording goes on.", "ERROR")
                return
            self._follow()

    def _put(self, events: list) -> None:
        self.marks = [*self.marks[-50000:], *events]
        self._mark(events)

    def _over(self, words: str, whole: bool) -> None:
        was, self.showing = self.showing, False
        mine, self._with = self._with, None
        if was:
            self._msg("The virtual reality has ended." if self.world else f"{words} {len({k for k, *_ in self.shown})} of {self.plan.get('trials', 0)}.")
        if whole and mine and self.settings["ends_recording"] and self.recorder.state == "recording":
            try:
                self.recorder.end_recording()
            except RuntimeError as error:
                self._msg(f"The recording could not be ended after the stimuli: {error}", "ERROR")

    def _follow(self) -> None:
        """The recording begins or ends."""
        state, was = self.recorder.state, self._was
        self._was = state
        if self._closing or state == was:
            return
        if state == "recording" and self.settings["with_recording"] and not self.showing:
            try:
                self.start()
                self._with = True
            except (ValueError, RuntimeError) as error:
                self.problem = str(error)
                self._msg(f"The recording runs without stimuli: {error}", "ERROR")
        elif was == "recording" and self._with:
            self.stop()

    def close(self) -> str:
        """Returns what went wrong."""
        self._closing = True
        if self.process.is_alive():
            self._commands.put(("end",))
        by_itself = end_process(self.process, 10)
        self._thread.join(timeout=5)
        self._way.close()
        self.replica.close()
        return "" if by_itself else "The program for the stimuli had to be ended."
