"""The engine of the virtual reality: the one object that the GUI (or a script) talks to. No Qt in here.

    VR controller -> voltage -> [process that draws: display.py] -> projector, and marker outputs -> auxiliary recorder

Nothing is recorded here. The auxiliary recorder records the visual flow signal and the marker outputs, and writes the .vrd file from what runs.py keeps.

Script use:
    eng = VREngine(load_config("rigs/rig4-2p-aux/vr/rig.yaml")); eng.wait_ready()
    eng.cfg["stimulus"] = "gratings"; eng.start(); ...; eng.stop(); eng.shutdown()
"""

from __future__ import annotations

import copy
import multiprocessing as mp
import queue
import threading
import time

from ...drivers import is_simulated
from .. import journal
from ..config import resolve_path, save_session
from ..journal import commands
from ..shutdown import Checklist, NotUsed, end_process, wait_for
from ..startup import StartsUp
from ..vrcontrol.status import file_for
from .display import KINDS, Shared, run
from .replica import Replica
from .runs import Runs
from .settings import CALIBRATION, FOLLOWS, ON_RING, analog_lines, check, digital_lines, flat_of, turned

WORDS = {"vr_screen": "The projector", "vr_position": "The input for the position", "vr_marker": "The marker outputs"}
SENT = ("screen", "position", "stimulus", "tunnel", "tunnel_2d", "lfm", "gratings", "patches", "wall_patches", "sparse_noise", "stripes", "screen_gratings",
        "marker")
SAID = {"wall_patches": "patches on the walls", "sparse_noise": "sparse noise", "tunnel_2d": "2D tunnel", "lfm": "LFM tunnel", "screen_gratings": "gratings on the displays", "stripes": "stripes on the displays"}


@commands(but=("wait_ready", "numbers", "picture", "screens"))
class VREngine(StartsUp):
    def __init__(self, cfg: dict, position=None):
        """position: gives the voltage of the visual flow in place of a driver, when several setups share a board (inputs.SharedInput)."""
        self.cfg = cfg
        self.words = {**WORDS, "vr_screen": "The displays"} if cfg["screen"]["shape"] == "flat" else WORDS
        self.log: list[tuple] = []
        self.labels: dict = {}  # kind: name of the open device
        self.errors: dict = {}  # kind: why it could not be opened
        self.starting = True
        self.showing = ""  # one of settings.STIMULI, or CALIBRATION, while it is on the screen
        self.ended = False
        self._problem = ""  # of the end of the process
        self._closing = False
        self._late_told = 0.0
        self.common = lambda kind: None  # several setups in one window: (seed, start) of the sequence that all show, or RuntimeError
        file = str(cfg["stimulus_file"]).strip()
        # that of a simulation is another one, so that no real recording gets it
        self.runs = Runs(file_for(resolve_path(cfg, file), any(is_simulated(cfg, k) for k in KINDS))) if file else None
        self._runs_told = ""
        ctx = mp.get_context("spawn")
        self._commands, self._events = ctx.Queue(), ctx.Queue()
        self._shared = Shared(ctx)
        self.replica = Replica(ctx, cfg["screen"]["shape"])
        self.tried: dict = {}  # numbers of the screens on which the picture is tried with simulated devices
        self.process = ctx.Process(target=run, args=(copy.deepcopy(cfg), self._commands, self._events, self._shared, self.replica.values, position),
                                   name="pyRIS virtual reality", daemon=True)
        self.process.start()
        self._listener = threading.Thread(target=self._listen, name="virtual reality: events", daemon=True)
        self._listener.start()

    # ------------------------------------------------------------------ state
    @property
    def state(self) -> str:
        """starting | idle | live"""
        return "live" if self.showing else "starting" if self.starting else "idle"

    @property
    def device_error(self) -> str:
        return " ".join(f"{self.words[k]} cannot be used: {e}" for k, e in self.errors.items())

    def _msg(self, text: str, level: str = "INFO") -> None:
        self.log.append((time.strftime("%H:%M:%S"), level, str(text)))
        journal.message(self, text, level)

    def wait_ready(self, timeout: float = 30) -> None:
        wait_for(lambda: not self.starting, timeout)
        if self.starting or self.device_error:
            raise RuntimeError(self.device_error or "The devices do not answer.")

    def numbers(self) -> dict:
        """See display.NUMBERS."""
        return self._shared.get()

    def picture(self, view: str = "projector"):
        """Small, grey values, or None: what goes to the projector or the displays, or what the animal sees (view "animal")."""
        return self.replica.picture(view)

    def screens(self) -> list[dict]:
        """The screens of this computer; the first one has the number 1. See replica.screens."""
        return self.replica.screens()

    def on_screens(self) -> dict:
        """name of the setting: number, of the screens that the picture is on."""
        keys = ("left_monitor", "right_monitor") if self.cfg["screen"]["shape"] == "flat" else ("monitor",)
        return {k: int((self.tried if is_simulated(self.cfg, "vr_screen") else self.cfg["screen"]).get(k) or 0) for k in keys}

    # ------------------------------------------------------------------ commands
    def start(self) -> None:
        """Show the stimulus of the settings. ValueError or RuntimeError if that is not possible."""
        self._ready(self.cfg)
        kind = self.cfg["stimulus"]
        needs_marker = kind not in FOLLOWS or kind in ON_RING and (analog_lines(self.cfg) or digital_lines(self.cfg))
        for needed in ("vr_screen", *(["vr_position"] if kind in FOLLOWS else []), *(["vr_marker"] if needs_marker else [])):
            self._usable(needed)
        common = None if kind in FOLLOWS else self.common(kind)
        if self.runs:
            self.runs.end()
            if kind in ("tunnel_2d", "sparse_noise"):
                self.runs.begin(kind, self.cfg[kind])
        self.showing = kind  # before the process knows: its answer may come at once
        self._commands.put(("show", copy.deepcopy({k: self.cfg[k] for k in SENT}), common))
        self._msg(f"On the screen: {SAID.get(kind, kind)}.")
        if kind not in FOLLOWS and not self.cfg["marker"]["lines"]:
            self._msg("No marker output is entered: the recording will not say which stimulus was shown.", "WARN")
        if kind == "tunnel_2d" and not self.cfg["tunnel_2d"]["reward_line"]:
            self._msg("No output for the reward is entered: the animal gets none at the target.", "WARN")

    def _ready(self, cfg: dict) -> None:
        if self.ended:
            raise RuntimeError("The process that draws has ended. Restart the program.")
        if self.starting:
            raise RuntimeError("The devices are not connected yet.")
        check(cfg)

    def _usable(self, kind: str) -> None:
        if kind in self.errors:
            raise RuntimeError(f"{self.words[kind]} cannot be used: {self.errors[kind]}")

    def calibrate(self) -> None:
        """Show the calibration image, until stop() or start(). It needs only the screen, and the chosen stimulus stays chosen."""
        self._ready(self.cfg)
        cfg = {**self.cfg, "stimulus": CALIBRATION}
        if cfg["screen"]["shape"] == "flat":
            flat_of(cfg)  # it needs the whole place of the displays, the chosen stimulus perhaps not
        self._usable("vr_screen")
        if self.runs:
            self.runs.end()
        self.showing = CALIBRATION
        self._commands.put(("show", copy.deepcopy({k: cfg[k] for k in SENT}), None))
        self._msg("On the screen: the calibration image.")

    def reward(self) -> None:
        """One now, in the 2D tunnel."""
        self._in_2d("reward")
        self._msg("Reward given by hand.")

    def begin_again(self) -> None:
        """The mouse is at the start of the 2D tunnel again, straight ahead."""
        self._in_2d("again")
        self._msg("Back at the start of the tunnel.")

    def set_length(self, length: float) -> None:
        """Of the 2D tunnel; from the next run on if it is on the screen."""
        self.cfg["tunnel_2d"]["length"] = float(length)
        if self.showing == "tunnel_2d":
            self._commands.put(("length", float(length)))
            self._msg(f"Length of the tunnel from the next run on: {length:g}.")

    def _in_2d(self, command: str) -> None:
        if self.showing != "tunnel_2d":
            raise RuntimeError("The 2D tunnel is not on the screen.")
        self._commands.put((command,))

    def stop(self) -> None:
        """Grey on the screen, marker outputs at 0 V."""
        self._commands.put(("blank",))
        if self.runs:
            self.runs.end()
        if self.showing:
            self.showing = ""
            self._msg("Stopped, the screen is grey.")

    def make_safe(self) -> None:
        """stop() has done it."""

    def move_ring(self) -> None:
        """Place and size of the ring, or of the flat displays, from the settings, at once."""
        check(self.cfg)
        self._commands.put(("screen", copy.deepcopy(self.cfg["screen"])))

    def turn(self, how: str) -> None:
        """The picture as it is now: "left" or "right" by 90 degrees, "across" exchanges left and right, "over" top and bottom."""
        self.cfg["screen"].update(turned(self.cfg["screen"], how))
        self.move_ring()

    def move_to(self, numbers: dict) -> None:
        """Another screen of the computer, as on_screens(). With simulated devices only to try it: it is not kept."""
        if self.showing:
            raise RuntimeError("A stimulus is on the screen. Stop it before the picture is moved.")
        if self.starting or self.ended:
            raise RuntimeError("The devices are not connected yet.")
        simulated = is_simulated(self.cfg, "vr_screen")
        if simulated:
            self.tried = dict(numbers)
        else:
            self.cfg["screen"].update(numbers)
        self.starting = True
        self.labels.pop("vr_screen", None)
        self._commands.put(("move", {**copy.deepcopy(self.cfg["screen"]), **numbers}, simulated and any(numbers.values())))

    def connect(self) -> None:
        """Try again to open what is missing."""
        if self.errors and not self.starting and not self.ended:
            self.starting = True
            self._commands.put(("open",))

    def save_settings(self) -> None:
        save_session(self.cfg)

    # ------------------------------------------------------------------ events of the process
    def _listen(self):
        while True:
            self._save_runs()
            try:
                name, *args = self._events.get(timeout=0.5)
            except queue.Empty:
                if self.process.is_alive():
                    continue
                name, args = "ended", ["it was ended from outside or has crashed"]
            except (OSError, EOFError):
                return
            if name == "opened":
                self._opened_devices(*args)
            elif name == "log":
                self._msg(*args)
            elif name == "late":
                self._late()
            elif name == "run":
                self.cfg["tunnel_2d"]["length"] = args[0]["length"]  # the next Show begins with it
                if self.runs:
                    self.runs.add(args[0])
            elif name == "noise":
                self._noise(args[0])
            elif name == "finished":
                self.showing = ""
                if self.runs:
                    self.runs.end()
                self._msg("The sparse noise is over, the screen is grey.")
            elif name == "stopped":
                if self.runs:
                    self.runs.end()
                self.showing = ""
                self._msg(f"The stimulus has stopped: {args[0]}", "ERROR")
            elif name == "ended":
                self.ended, self.starting, self.showing, self._problem = True, False, "", args[0]
                if not self._closing:
                    self._msg(f"The process that draws has ended: {args[0] or 'without a reason'}. Restart the program.", "ERROR")
                return

    def _noise(self, dots) -> None:
        try:
            if self.runs:
                self.runs.frame(dots)
        except OSError as error:
            self._not_kept(str(error))

    def _save_runs(self) -> None:
        if self.runs:
            self.runs.save()
            self._not_kept(self.runs.problem)

    def _not_kept(self, why: str) -> None:
        """Once for each reason: without it the recordings have no .vrd file."""
        if why and why != self._runs_told:
            self._msg(f"What is shown cannot be kept for the .vrd files of the recordings: {why}", "ERROR")
        self._runs_told = why or self._runs_told

    def _late(self):
        """At most one line in 10 s; the number is in the footer."""
        if time.monotonic() - self._late_told > 10:
            self._late_told = time.monotonic()
            self._msg(f"Pictures came late, {self.numbers()['late']:.0f} since the start: the one before stayed on the screen.", "WARN")

    def _opened_devices(self, labels, errors):
        for kind in KINDS:
            if kind in labels and kind not in self.labels:
                self._msg(f"{labels[kind]} is connected.")
            if kind in errors:
                self._msg(f"{self.words[kind]} cannot be used: {errors[kind]}", "ERROR")
        self.labels, self.errors = labels, errors
        self.starting = False

    # ------------------------------------------------------------------ start and end of the program
    def _startup_steps(self) -> list:
        return [(self.words["vr_screen"][4:].capitalize(), lambda item: self._there("vr_screen", "grey")),
                ("Input for the position", lambda item: self._there("vr_position", "connected")),
                ("Marker outputs", lambda item: self._there("vr_marker", "at 0 V"))]

    def _there(self, kind, words) -> str:
        self._await(lambda: not self.starting, self.READY_S, f"{self.words[kind]}: no answer.")
        if kind not in self.labels:
            raise RuntimeError(f"Not connected. {self.errors.get(kind, self._problem)}")
        return f"{self.labels[kind]}: {words}"

    def shutdown(self, checklist: Checklist | None = None) -> Checklist:
        """The screen is black, the outputs are at 0 V and the process has ended when this returns."""
        c = checklist if checklist is not None else Checklist()
        if not self._closing:
            self._end_startup()
            self._closing = True
            c.work(("Screen and marker outputs", self._end_display))
            self.replica.close()
            for item in c.failed:
                self._msg(f"Closing, {item.name}: {item.text}", "ERROR")
        return c

    def _end_display(self, item) -> str:
        if self.ended and self._problem:
            raise RuntimeError(f"The process had ended before: {self._problem}. Check that the marker outputs are at 0 V.")
        if self.ended:
            raise NotUsed("Had ended before")
        self._commands.put(("end",))
        by_itself = end_process(self.process, 20)
        self._listener.join(timeout=5)
        if self.runs:
            self.runs.close()
        if not by_itself:
            raise RuntimeError("The process had to be ended. Check that the marker outputs are at 0 V.")
        if self._problem:
            raise RuntimeError(self._problem)
        return "Closed, marker outputs at 0 V"
