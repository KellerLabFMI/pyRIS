"""The engine of the behaviour camera: the one object that the GUI (or a script) talks to. No Qt in here.

The camera runs all the time. While the start signal is high, or by hand, the images are saved at full size. Beside that, body parts are
followed live in small images, on the processor, as fast as it can. Raw data go first, so there are three processes:

    camera process (camera.py)      camera, start signal -> file with the images -> newest image; copies of the stimulation lines
    tracking process (tracking.py)  newest image -> small image -> points.  Low priority; leaves images out, holds up nothing
    this program                    stack ID, files with the points and with the pulses of the stimulation, names of the files, window

If images wait too long until they are saved all the same, window and tracking do less until the recording has caught up (room.py).

If not every image is saved (save.images: some or none), the points are the raw data. Then the images wait in a line (frames.py) and the tracking leaves
none out: an image leaves the line when its points are in the file here, or the camera process saves the image itself. A recording that begins while
nothing is followed gets all of its images.

The Main computer starts the recordings. The stack ID comes from its file, as with the auxiliary recorder (../auxrec/follower.py). As a page of
another program (gui/behaviour/page.py) the engine takes the stack ID from there, and with simulated devices the start signal too.

Script use:
    eng = BehaviourEngine(load_config("rigs/behaviour-camera/rig.yaml")); eng.wait_ready()
    eng.listen(); ...; eng.stop(); eng.shutdown()
"""

from __future__ import annotations

import collections
import copy
import json
import math
import multiprocessing as mp
import os
import queue
import re
import shutil
import socket
import tempfile
import threading
import time
from pathlib import Path

import numpy as np

from ... import drivers
from .. import journal, savefile, stackid
from ..auxrec.follower import Follower
from ..auxrec.start_signal import name_for
from ..config import check_save_folder, resolve_path, save_session
from ..files import check_folders, file_minutes
from ..hangs import HangWatch
from ..journal import commands
from ..notes import Notes, are_tests
from ..shutdown import Checklist, NotUsed, end_process
from ..startup import StartsUp
from . import settings as defaults
from . import several, video
from .camera import camera_worker
from .clicked import binning_for
from .exposures import SETTLED_S, Exposures, ExposuresWriter
from .eyefile import PointsWriter, PulseWriter, ends, join_points
from .frames import Frame, Frames, Line
from .labels import Labels, Points, part_name
from .room import Room
from .settings import EXAMPLE, SMALLER, SMALLEST, check, format_of, pulse_inputs
from .stamps import StampsWriter, on_computer
from .stimulation import Pulses
from .tracking import tracking_worker
from .training import Training, set_name

SHOWN = 20_000  # images whose points are kept for the display: 2 minutes at 160 per second
DRAWN = 2000  # of these at most, spread over the time that is shown. The file has all of them
FREE = ("on", "max_rate_hz", "clicked")  # settings of the tracking that may also be changed during a recording


class _File:
    """One recording, from the start signal until its files have their names."""

    def __init__(self, told: dict):
        self.number, self.folder, self.base, self.save = told["file"], Path(told["folder"]), told["base"], told["save"]
        self.ends = ends(self.save)
        self.rise, self.zero, self.started, self.by_hand = told["rise"], told["zero"], told["started"], told["by_hand"]
        self.look = None  # for the stack ID, not for a recording by hand
        self.tracked: dict = {}  # what followed the body parts
        self.points: PointsWriter | None = None
        self.columns = None  # of this file: body parts and other values
        self.pieces: list[Path] = []  # more than one if body parts were added during the recording
        self.pulses: list[tuple] = []  # those that are over and not in the file yet: stimulation.Pulses
        self.stim: PulseWriter | None = None
        self.stim_lost = ""
        self.exposures: dict = {}  # about the file with them
        self.stamps: list[tuple] = []  # of the camera: image, time of arrival, ns
        self.unix_ns = told["unix_ns"]  # when the start signal rose, on the calendar of the computer
        self.clock: dict = {}  # about the time stamps of the camera
        self.given: collections.Counter = collections.Counter()  # pulses in the file, of each input
        self.closed = False  # points and pulses that come now are too late
        self.newest_t = 0.0  # of the images with points, also those after this recording
        self.delays: list[float] = []
        self.follow = False  # body parts should have been followed from the beginning
        self.problems: list[str] = []

    @property
    def by_line(self) -> bool:
        """Not every image is saved: they wait in the line for their values."""
        return self.save["images"] != "all"


@commands(but=("wait_ready", "stack_id_state", "stimulation_state", "exposure_state", "clock_state", "stimulation", "tracking_state", "folder", "networks_folder", "new_network", "latest", "values", "current", "check_region",
               "being_written"))
class BehaviourEngine(StartsUp):
    LOOK_S = 5.0  # try again to read the file of the Main computer
    LATE_S = 1.0  # points of the last image may come so late, or three times what the tracking takes for one image. Later ones are told in the window
    PULSES_LATE_S = 0.05
    EXPOSURES_LATE_S = 1.5  # until the recorder has told them, and some images later have shown whether one was lost
    STUCK_S = 5.0  # no points for so long, or for three images: it is said
    OPEN_S = 30.0
    WAITS_S = (1.0, 5.0, 20.0)  # before each try to listen again after the camera process has ended by itself
    GOOD_S = 60.0  # one that went on for so long afterwards gets all these tries again
    MANY_INSTEAD = 0.05  # of the images of a recording were saved for want of values: it is said
    LEAST_IMAGES = 4  # with clicked body parts, for a training
    WIRE_S = 0.005
    EDGES_S = 0.05
    LINE_BYTES = 200  # of an image without its pixels, about: its time and the values
    # no fault of the program or the setup
    NO_FAULT = ("listening was stopped", "the signal was high already when listening started")
    check = staticmethod(check)

    def __init__(self, cfg: dict, host=None):
        """host: what is taken from the program that this is a page of (ephys/host.py, Host). None: a program of its own."""
        self.cfg, self.host = cfg, host
        self.others: tuple = ()  # the engines of the other behaviour cameras on this computer (several.py)
        self.log: list[tuple] = []
        self.recordings: list[dict] = []  # since the start, oldest first
        self.notes = Notes("camera", self._msg)
        self.camera: dict = {}  # what the camera process says about it: camera, trigger, width, height, exposure_range
        self.device_error = ""
        self.starting, self.listening = True, False
        # several times a second. late: the longest time in s, from the arrival of an image until it was saved
        self.now = {"fps": 0.0, "lost": 0, "high": False, "by_hand": False, "images": 0, "bytes": 0, "instead": 0, "waiting": 0, "late": 0.0}
        self.room = Room(self._msg)  # how much the window and the tracking may do now
        self.tracker: dict = {}  # what follows the body parts now: parts, others, name, network, trained_on, pupil_points, clicked, missing
        self.tracking_status = "off"  # off | loading | ready | failed
        self.tracking_error = ""
        self.still: tuple[str, dict] = ("", {})  # what the network found in a still image: its name, {body part: (x, y, likelihood)}
        there = cfg["hardware"]["pulse_in"] != drivers.NONE
        self.pulses = Pulses(i["name"] for i in (pulse_inputs(cfg, drivers.is_simulated(cfg, "pulse_in")) if there else ()))  # of the stimulation
        # Simulated cameras give their pulses themselves
        self._edges_from = f"pyris-simulated-{os.getpid()}-{id(self)}" if drivers.is_simulated(cfg, "behaviour_camera") else name_for(cfg, False)
        channel = str(cfg["exposures"]["channel"]).strip()
        self.exposures = Exposures(self._edges_from, channel, bool(cfg["exposures"]["low"])) if channel else None
        self._exposures_lock = threading.Lock()
        self.signal_lost = ""  # why it is not known whether the Main computer records
        self.pulses_from = self.pulses_error = ""  # what reads their inputs, and why it does not
        self.simulated = drivers.is_simulated(cfg, "trigger_in")
        self.by_program = not self.simulated and cfg["hardware"]["trigger_in"] != drivers.NONE and drivers.named(cfg, "trigger_in").driver == "program"
        self._simulated_main = tempfile.TemporaryDirectory(prefix="pyris-behaviour-") if self.simulated and host is None else None
        self.stack_id_file = Path(self._simulated_main.name) / "current_stackid.json" if self._simulated_main else \
            resolve_path(cfg, cfg["current_stack_id_file"]) if str(cfg["current_stack_id_file"]).strip() else None
        self.tells_ids = host is not None or self.stack_id_file is not None
        self.follower = Follower(self._ask_main)
        self._ending = False
        self._labelled = self._known = 0  # how often the images with clicked body parts have changed; and when the tracking was last told
        self.training = Training(self._msg)
        self.training.use(self._shared_folder(), set_name(cfg))
        self._lock = threading.Lock()  # of the points and the files
        self._files: dict[int, _File] = {}  # not yet complete
        self._current: _File | None = None
        self._begun = 0  # number of the newest recording
        self._early: list[tuple] = []  # points of one that this program does not know yet
        self._zero = 0.0
        self._told_save: dict = {}  # what the camera process saves of the next recording
        self._points: collections.deque = collections.deque(maxlen=SHOWN)  # (t, delay, took, points, others) of the present tracker
        self._follow_from = 0.0  # since then there should be points
        self._images = self._line = self._results = None  # Frames
        self._shown: Frame | None = None
        self._ctx = mp.get_context("spawn")
        self._camera_process = self._tracking_process = None
        self._opened = threading.Event()
        self._halt = threading.Event()  # listening
        self._over = threading.Event()  # the program ends
        self._stopped = False  # by someone, not by a fault
        self._tried, self._came_back = 0, -math.inf  # tries to listen again, and when one worked
        self._main_thread: threading.Thread | None = None
        self._finish: queue.Queue = queue.Queue()
        self._finisher = threading.Thread(target=self._finish_loop, name="finish files", daemon=True)
        self._finisher.start()
        self._opener = threading.Thread(target=self._open, name="open devices", daemon=True)
        self._opener.start()

    # ------------------------------------------------------------------ state
    @property
    def state(self) -> str:
        """starting | idle | live (the camera runs) | recording"""
        if self._current is not None:
            return "recording"
        return "starting" if self.starting else "live" if self.listening else "idle"

    @property
    def ready(self) -> bool:
        return bool(self.camera) and self._images is not None

    @property
    def not_found(self) -> str:
        """Why the camera does not answer. Empty: it does, or it is not known yet."""
        return self.device_error if not self.camera and not self.starting else ""

    def _msg(self, text: str, level: str = "INFO") -> None:
        self.log.append((time.strftime("%H:%M:%S"), level, str(text)))
        journal.message(self, text, level)

    def wait_ready(self, timeout: float = 60) -> None:
        self._opener.join(timeout)
        if self.device_error:
            raise RuntimeError(self.device_error)

    def tracking_state(self) -> tuple[str, str]:
        """(status kind, words) for the window."""
        if self.tracking_status == "failed":
            return "error", self.tracking_error
        if self.tracking_status == "off":
            t = self.cfg["tracking"]
            return ("idle", "Click body parts with +, or choose a network") if t["on"] and t["method"] == "network" and not t["model"] else ("idle", "Off")
        if self.tracking_status == "loading":
            return "busy", "Loading"
        with self._lock:
            newest = list(self._points)[-60:]
        if not self.listening:
            return "ok", "Ready"
        camera, step = self.now["fps"], self.room.step
        if not step.tracking_hz:
            return "warning", "Paused, so that the recording can catch up"
        silent = time.perf_counter() - max(self._follow_from, newest[-1][0] if newest else 0.0)
        rate, took = min(camera or 1.0, float(self.cfg["tracking"]["max_rate_hz"]) or math.inf, step.tracking_hz), newest[-1][2] / 1000 if newest else 0.0
        if silent > max(self.STUCK_S, 3 / rate, 3 * took):
            return "warning", f"No points for {silent:.0f} s: this computer is too busy"
        if len(newest) < 2:
            return "ok", "Ready"
        rate = (len(newest) - 1) / max(newest[-1][0] - newest[0][0], 1e-6)
        of, late = f"All {camera:.0f}" if rate > 0.97 * camera else f"{rate:.0f} of {camera:.0f}", np.median([p[1] for p in newest]) / 1000
        if late > self.LATE_S:
            return "warning", f"{of} images per second, {late:.1f} s after they arrive"
        return "ok", f"{of} images per second, {1000 * late:.0f} ms after they arrive"

    # ------------------------------------------------------------------ the two processes
    def _open(self):
        try:
            self.check(self.cfg)
            if self._camera_process is None or not self._camera_process.is_alive():
                self._end_tracking_before()
                self._opened.clear()
                self._begun = 0
                self._commands, messages, self._new_image = self._ctx.Queue(), self._ctx.Queue(), self._ctx.Semaphore(0)
                cfg = {**copy.deepcopy(self.cfg), "current_stack_id_file": str(self.stack_id_file or ""), "_in_a_page": self.host is not None, "_edges_from": self._edges_from}
                p = self._camera_process = self._ctx.Process(target=camera_worker, args=(cfg, self._commands, messages, self._new_image),
                                                             name="behaviour camera", daemon=True)
                p.start()
                threading.Thread(target=self._hear, args=(p, messages, self._from_camera, self._camera_gone, HangWatch(p, self._camera_hangs)), name="hear camera", daemon=True).start()
            elif not self.camera:
                self._opened.clear()
                self._commands.put(("open",))
            if not self._opened.wait(self.OPEN_S) and not self.camera:
                self.device_error = "The camera does not answer."
                self._msg(self.device_error, "ERROR")
            elif self.camera:
                pixels = self.camera["width"] * self.camera["height"]
                self._images, self._line = Frames(pixels), Line(pixels)
                self._start_tracking()
        except Exception as error:
            self.device_error = str(error) or type(error).__name__
            self._msg(self.device_error, "ERROR")
        finally:
            self.starting = False

    def connect(self) -> None:
        """Try again to open what is missing."""
        if not self.ready and not self.starting:
            self.starting = True
            self._opener = threading.Thread(target=self._open, name="open devices", daemon=True)
            self._opener.start()

    def _end_tracking_before(self) -> None:
        """That of a camera process that has died: it would go on beside the next one, and take time from the recordings."""
        self._images, before, self._tracking_process = None, self._tracking_process, None
        if before is not None and before.is_alive():
            self._tracking_commands.put(("quit",))
            end_process(before, 5)

    def _start_tracking(self) -> None:
        """A process of its own, so that whatever a network does cannot stop the camera."""
        if self._results is not None:
            self._results.close()
        self._results = Frames(self._images.max_pixels)
        self._tracking_commands, messages = self._ctx.Queue(), self._ctx.Queue()
        p = self._tracking_process = self._ctx.Process(
            target=tracking_worker, name="tracking", daemon=True,
            args=(self._images.shared, self._line.shared, self._results.shared, self._new_image, self._tracking_commands, messages))
        p.start()
        threading.Thread(target=self._hear, args=(p, messages, self._from_tracking, self._tracking_gone), name="hear tracking", daemon=True).start()
        self._make_room()
        self._use_tracking()

    def _use_tracking(self) -> None:
        self.tracking_status, self.tracking_error = "loading", ""
        self._known = self._labelled
        settings = {**copy.deepcopy(self.cfg["tracking"]), "labels": (str(self.labels.folder), self._labelled), "cameras": 1 + len(self.others)}
        self._tracking_commands.put(("use", settings, (self.camera["width"], self.camera["height"])))

    def _make_room(self) -> None:
        """The camera process and the tracking keep to the present step."""
        f = self._current
        self.room.keep_tracking = f is not None and f.by_line
        step = self.room.step
        most = max(step.view_hz, step.tracking_hz)
        self._commands.put(("give", 0.8 / most if most else math.inf))  # 0.8: images do not come exactly evenly
        self._tracking_commands.put(("at_a_time", step.at_a_time))
        self._tracking_commands.put(("saved_part", (self.cfg["save"] if f is None else f.save)["region"]))
        self._follow_from = time.perf_counter()

    def _camera_hangs(self) -> None:
        self._msg("The camera process does not answer: it is ended.", "ERROR")

    def _hear(self, process, messages, do, gone, watch: HangWatch | None = None) -> None:
        """All messages of one process, in their order, until it has ended."""
        while True:
            try:
                what, value = messages.get(timeout=0.5)
            except queue.Empty:
                if process.is_alive():
                    continue
                break
            except (EOFError, OSError):
                break
            if watch is not None:
                watch.heard()
            try:
                do(what, value)
            except Exception as error:
                self._msg(f"{type(error).__name__}: {error}", "ERROR")
            if what == "closed":
                break
        if watch is not None:
            watch.close()
        gone(process)

    def _camera_gone(self, process) -> None:
        if self._over.is_set() or process is not self._camera_process:
            return
        again = self.listening and not self._halt.is_set()  # nobody has stopped it
        self._halt.set()
        self.listening, self.camera = False, {}
        self.device_error = "The camera process has ended unexpectedly."
        self._msg(self.device_error, "ERROR")
        self._opened.set()
        with self._lock:
            left, self._current = list(self._files.values()), None
        for f in left:  # what was saved until then is kept, and gets its name
            if f.look is not None:
                f.look.fell.set()
            if not hasattr(f, "told"):
                f.told = {}
                f.problems.append("incomplete: the camera process has ended unexpectedly")
                self._finish.put(f)
        if again:
            threading.Thread(target=self._listen_again, name="listen again", daemon=True).start()

    def _listen_again(self) -> None:
        """The recording has ended there; the next one must not be lost as well."""
        if time.monotonic() - self._came_back > self.GOOD_S:
            self._tried = 0
        while self._tried < len(self.WAITS_S):
            self._tried += 1
            if self._over.wait(self.WAITS_S[self._tried - 1]) or self.listening or self._stopped:
                return
            self.connect()
            self._opener.join()
            if not self.ready:
                continue
            if self._over.is_set() or self.listening or self._stopped:
                return
            try:
                self.listen()
            except (RuntimeError, ValueError) as error:
                self._msg(f"Listening could not begin again: {error}", "WARN")
                continue
            self._came_back = time.monotonic()
            self._msg("Listening again. Look at the last recording: it ended with the camera process.", "WARN")
            return
        self._msg("The camera does not come back: nothing is recorded any more. Look at its cable, then press Connect and Listen.", "ERROR")

    def _tracking_gone(self, process) -> None:
        if self._over.is_set() or process is not self._tracking_process:
            return
        f = self._current
        self.tracking_status = "failed"
        self.tracking_error = "The tracking has ended unexpectedly. " + ("All images are saved from now on." if f is not None and f.by_line else
                                                                         "The recording is not touched by that.")
        self._msg(self.tracking_error, "ERROR")
        self._save_what()

    # ------------------------------------------------------------------ what the camera process says
    def _from_camera(self, what: str, value) -> None:
        if what == "now":
            self.now = value
            around = self.host is not None and self.host.recording()
            waits = "The images of the imaging wait for the disk" if around and self.host.behind() else several.waits(self.others)
            recording = self._current is not None or around or any(o.state == "recording" for o in self.others)
            if self.room.look(recording, time.perf_counter(), value["late"], waits):
                self._make_room()
            if (f := self._current) is not None and self.pulses.names:
                self._save_pulses(f, value["t"])
        elif what == "came":
            for _, t, file, index, stamp in value:
                if stamp is not None and (f := self._files.get(file)) is not None:
                    f.stamps.append((index, t, stamp))
            if self.exposures is not None:
                with self._exposures_lock:
                    self.exposures.arrived(value)
                    self.exposures.look()
                    if not self._files:
                        self.exposures.tidy()
        elif what == "pulses":
            with self._lock:
                over = self.pulses.changed(*value)
                for f in self._files.values():
                    f.pulses += over
        elif what == "pulses_from":
            self.pulses_from, self.pulses_error = value, ""
            self._msg(f"Stimulation: {', '.join(self.pulses.names)} from {value}.")
        elif what == "pulses_lost":
            self._pulses_lost(value)
        elif what == "opened":
            self.camera, self.device_error = value, ""
            self._msg(f"{value['camera']} and {value['trigger']} are connected.")
            self._opened.set()
            if not self.starting:  # later than it was waited for
                self.connect()
        elif what == "not_opened":
            self.device_error = " ".join(value)
            for problem in value:
                self._msg(problem, "ERROR")
            self._opened.set()
        elif what == "live":
            self._zero = value
            with self._lock:
                self.pulses.restart()
            if self.exposures is not None:
                with self._exposures_lock:
                    self.exposures.begin(value)
                    self.exposures.look()
        elif what == "began":
            self._began(value)
        elif what == "fell":
            with self._lock:
                f, self._current = self._files.get(value), None
            if f is not None and f.look is not None:
                f.look.fell.set()
            self._make_room()  # other settings may count now
        elif what == "ended":
            f = self._files[value["file"]]
            f.told = value
            self._finish.put(f)
        elif what == "signal":
            self.signal_lost = value
            if value:
                self._msg(f"The start signal is not known: {value}. " + ("This recording goes on until the signal is known again, or until Stop."
                          if self._current is not None and not self._current.by_hand else "Recordings of the Main computer are missed meanwhile."), "ERROR")
            else:
                self._msg("The start signal is known again.")
        elif what == "missed":
            self.follower.may_have_missed(value)
        elif what == "error":
            self._msg(value, "ERROR")
        elif what == "note":
            self._msg(value, "WARN")
        elif what == "stopped":
            self._halt.set()
            self.signal_lost = ""
            self.listening = False
        elif what == "exposure":
            self.cfg["exposure_ms"] = value

    def _began(self, told: dict) -> None:
        f = _File({**told, "zero": self._zero})
        f.follow = self.tracking_status == "ready"
        if not f.by_hand:
            f.look = self.follower.rise(told["follows"], told["seen"])
            self.notes.sign_in(self.cfg, f.look, "", are_tests(self), role="listener")
        f.stim_lost = self.pulses_error
        with self._lock:
            f.pulses = [p for p in self.pulses.over if p[2] > f.rise]
            self._files[f.number] = self._current = f
            self._begun = f.number
            early, self._early = self._early, []
            for values in early:
                self._put_points(*values)
        if f.by_line != self.room.keep_tracking:
            before = self.room.step.tracking_hz
            self._make_room()
            if self.room.step.tracking_hz > before:  # it has given way until now, and the log says so
                self._msg(f"This recording needs the values of every image, so the tracking goes on. {self.room.step.words} from now on.")
        if self.cfg["save"]["images"] != "all" and not f.by_line and self.tracking_status in ("loading", "failed"):
            self._msg(f"{f.base}: the tracking was not ready, so all images are saved.", "WARN")
        threading.Thread(target=self._check_disk, name="free space", daemon=True).start()

    # ------------------------------------------------------------------ the stimulation
    def _pulses_lost(self, why: str) -> None:
        """Nothing else is touched by that."""
        self.pulses_error = why
        with self._lock:
            self.pulses.high.clear()  # not known any more
            for f in self._files.values():
                f.stim_lost = f.stim_lost or why
        self._msg(f"The pulses of the stimulation are not seen: {why}", "ERROR")

    def _save_pulses(self, f, until: float) -> None:
        """This recording was still running at this time: the pulses that were over by then go into its file."""
        with self._lock:
            over, f.pulses = [p for p in f.pulses if p[2] <= until], [p for p in f.pulses if p[2] > until]
        self._write_pulses(f, over)

    def _write_pulses(self, f, pulses) -> None:
        try:
            for k, on, off in pulses:
                if f.stim is None:
                    f.stim = PulseWriter(f.folder / f"{f.base}{f.ends['stim']}")
                f.stim.write(self.pulses.names[k], on - f.rise, off - f.rise)
                f.given[self.pulses.names[k]] += 1
        except OSError as error:
            if not f.stim_lost:
                self._msg(f"{f.base}: the pulses of the stimulation cannot be written: {error}", "ERROR")
            f.stim_lost = str(error)

    def _end_pulses(self, f, fall: float) -> None:
        """The rest of them. What was still high ends with the recording."""
        with self._lock:
            rest = [*f.pulses, *((k, on, fall) for k, on in self.pulses.high.items())]
        self._write_pulses(f, [(k, on, min(off, fall)) for k, on, off in rest if on < fall])
        if f.stim is not None:
            f.stim.close()
        if f.stim_lost:
            f.problems.append(f"pulses of the stimulation are missing: {f.stim_lost}")

    def stimulation_state(self) -> tuple[str, str]:
        """(status kind, words) for the window. Empty words: this setup has no input for it."""
        if not self.pulses.names:
            return "idle", ""
        if self.pulses_error:
            return "error", f"Stimulation is not seen: {self.pulses_error}"
        if not self.listening:
            return "idle", "Stimulation: not watched"
        high = [self.pulses.names[k] for k in list(self.pulses.high)]
        return ("active", f"{', '.join(high)}: on") if high else ("idle", f"{', '.join(self.pulses.names)}: off")

    def stimulation(self, seconds: float) -> list:
        """stim.rows.Row of each input, in the time of values()."""
        with self._lock:
            newest = self._points[-1][0] if self._points and (self.tracking_status == "ready" or not self.listening) else time.perf_counter()
            return self.pulses.rows(newest, seconds)

    # ------------------------------------------------------------------ what the tracking process says
    def _from_tracking(self, what: str, value) -> None:
        if what == "points":
            self._take(*value)
            return
        if what == "loading":
            self.tracking_status = "loading"
        elif what == "ready":
            with self._lock:
                old, self.tracker = self.tracker, value
                self._keep_points(old, value)
            self.tracking_status, self._follow_from = "ready", time.perf_counter()
            if old != value:
                self._msg(f"Following {', '.join(value['parts'])}" + (f" with {value['name']}" if value["name"] else "") + ".")
            if value["missing"]:
                self._msg(f"Not followed: {', '.join(value['missing'])}. No image in which this was clicked has the size of those from the camera.", "WARN")
        elif what == "off":
            self.tracking_status = "off"
        elif what == "still":
            self.still = value
        elif what == "failed":
            self.tracking_status, self.tracking_error = "failed", value
            self._msg(f"Body parts are not followed: {value}", "ERROR")
        self._save_what()

    @property
    def gives_values(self) -> bool:
        """Something is followed now, so not every image has to be saved. The example network is only there to try the program."""
        t = self.cfg["tracking"]
        example = t["method"] == "network" and str(t["model"]).strip() == EXAMPLE and not t["clicked"]
        return self.tracking_status == "ready" and (not example or drivers.is_simulated(self.cfg, "behaviour_camera"))

    def _saving(self) -> dict:
        """cfg["save"] for the next recording: all images if nothing gives values."""
        return {**copy.deepcopy(self.cfg["save"]), **({} if self.gives_values else {"images": "all"})}

    def _save_what(self) -> None:
        """What the camera process saves from the next recording on."""
        save = self._saving()
        if self.listening and save != self._told_save:
            self._commands.put(("save", save))
        self._told_save = save

    def _keep_points(self, old: dict, new: dict) -> None:
        """If only clicked body parts came or went, the others keep their course in the plots."""
        if old == new:
            return
        same = old and all(old[k] == new[k] for k in ("others", "name", "network", "pupil_points"))
        at = [old["parts"].index(p) if p in old["parts"] else len(old["parts"]) for p in new["parts"]] if same else []
        points = [(t, delay, took, np.vstack([places, [(np.nan, np.nan, 0.0)]])[at], others)
                  for t, delay, took, places, others in self._points if len(places) == len(old["parts"])] if same else []
        self._points.clear()
        self._points.extend(points)

    def _take(self, number, index, saved, t, delay, took, points, others, count) -> None:
        with self._lock:
            self._points.append((t, delay, took, points, others))
            for f in self._files.values():
                f.newest_t = max(f.newest_t, t)
            if number > self._begun:
                self._early.append((number, index, saved, t, delay, points, others, count))
            else:
                self._put_points(number, index, saved, t, delay, points, others, count)

    def _put_points(self, number, index, saved, t, delay, points, others, count) -> None:
        """Into the file of this recording, and the image leaves the line. With the lock."""
        f = self._files.get(number)
        if f is not None and not f.closed:
            try:
                if f.columns != (columns := (self.tracker["parts"], self.tracker["others"])):
                    if f.points is not None:
                        f.points.close()
                    file = f.folder / f"{f.base}{f.ends['points']}"
                    f.pieces.append(file.with_stem(f"{file.stem}_{len(f.pieces) + 1}") if f.pieces else file)
                    f.columns, f.tracked = columns, {**self.tracker, "settings": copy.deepcopy(self.cfg["tracking"])}
                    f.points = PointsWriter(f.pieces[-1], *columns)
                f.points.write(index, saved, 1000 * (t - f.rise), 1000 * (t - f.zero), delay, points, others)
                f.delays.append(delay)
                if count >= 0:
                    self._line.done(count)
            except OSError as error:
                f.closed = True
                f.problems.append(f"the points could not be written: {error}")
                self._msg(f"{f.base}: the points cannot be written: {error}", "ERROR")

    # ------------------------------------------------------------------ the Main computer
    def _ask_main(self):
        if self.host is not None:
            return self.host.leader()
        if self.stack_id_file is None:
            raise RuntimeError("the shared folder of the Main is not known")
        return stackid.read_current(self.stack_id_file)

    def stack_id_state(self) -> tuple[str, str]:
        """(status kind, words) for the window."""
        if self.simulated and self.host is None:
            return "ok", "Simulated Main computer, test stack IDs"
        if not self.tells_ids:
            return "warning", "The shared folder of the Main is not known"
        if self.follower.error:
            return "error", f"The stack ID of the Main computer cannot be read: {self.follower.error}"
        return ("ok", "Takes the stack ID of the Main computer") if self.follower.known else ("idle", "Not read yet")

    def _look_before(self, halt):
        told = False
        while not self.follower.look_before():
            if not told and self.tells_ids:
                told = True
                self._msg(f"The stack ID of the Main computer cannot be read: {self.follower.error}", "ERROR")
            if not self.tells_ids or halt.wait(self.LOOK_S):
                return

    def _play_wire(self, halt, before: bool) -> None:
        """Simulated devices in a page: the start signal of the program around it, in place of the wire."""
        while not halt.is_set():
            if (high := self.host.running()) != before:
                self._commands.put(("signal", high))
                before = high
            time.sleep(self.WIRE_S)

    def _tell_edges(self, halt, before: int) -> None:
        """The start signal of the miniscope's program around it (drivers/trigger_in/program.py). before: changes that were there already."""
        while not halt.is_set():
            edges, before, known = self.host.engine.start_signal(before)
            self._commands.put(("edges", [(t, high, True) for t, high in edges], known))
            halt.wait(self.EDGES_S)

    # ------------------------------------------------------------------ commands
    def listen(self) -> None:
        """Start the camera and watch the signal. ValueError or RuntimeError if that is not possible."""
        if self.listening:
            return
        if not self.ready:
            raise RuntimeError(self.device_error or "The camera is not connected yet.")
        self.check(self.cfg)
        for region in (self.cfg["save"]["region"], self.cfg["tracking"]["region"], self.cfg["tracking"]["pupil"]["pad"]):
            self.check_region(region)
        if self.cfg["save"]["format"] == "avi":
            video.library()
        check_save_folder(self.cfg)
        if problem := check_folders([self.folder()]):
            raise RuntimeError(problem)
        self._check_disk()
        if self.by_program and not hasattr(getattr(self.host, "engine", None), "start_signal"):
            raise RuntimeError("Only the program of a miniscope can start the camera without a wire. Choose another start signal in Settings.")
        if not self.tells_ids:
            self._msg("The shared folder of the Main is not known (Settings, Main and Listeners): recordings will only get temporary names.", "WARN")
        self._stopped = False
        self.follower.restart()
        self._halt = halt = threading.Event()
        self._main_thread = threading.Thread(target=self._look_before, args=(halt,), name="stack ID", daemon=True)
        self._main_thread.start()
        with self._lock:
            self._points.clear()
        self.listening, self._follow_from = True, time.perf_counter()
        if self.simulated and self.host is not None:
            self._commands.put(("signal", high := self.host.running()))
            threading.Thread(target=self._play_wire, args=(halt, high), name="simulated start signal", daemon=True).start()
        if self.by_program:
            edges, n, known = self.host.engine.start_signal()
            high = bool(edges and edges[-1][1])
        self._save_what()
        self._commands.put(("listen", str(self.folder()), self._told_save, self._images.shared, self._line.shared))
        if self.by_program:  # after the command, with which it forgets what was before
            self._commands.put(("edges", [(known, high, False)], known))
            threading.Thread(target=self._tell_edges, args=(halt, n), name="start signal of the miniscope", daemon=True).start()
        self._msg("Listening.")

    def stop(self) -> None:
        """Stop the camera. A running recording ends here and is kept. Returns at once."""
        self._stopped = True
        self._halt.set()
        if self.camera:
            self._commands.put(("stop",))

    def record_by_hand(self, on: bool) -> None:
        """A recording without the start signal, for example for the training of a network. It gets no stack ID. A long one goes on in a new
        file, without a gap (cfg["storage"]). If the signal rises meanwhile, this one ends and that of the signal begins."""
        if on and not self.listening:
            self.listen()
        if self.camera:
            self._commands.put(("by_hand", bool(on), 60 * file_minutes(self.cfg)))

    def make_safe(self) -> None:
        """This program sets no outputs."""

    def check_region(self, region) -> None:
        """ValueError if it is not inside the image of this camera."""
        if region is not None and self.camera and (region[0] + region[2] > self.camera["width"] or region[1] + region[3] > self.camera["height"]):
            raise ValueError("A region is outside the image of this camera. Draw it again.")

    def _cut(self, region):
        """In whole pixels and inside the image."""
        if region is None:
            return None
        w, h = (self.camera["width"], self.camera["height"]) if self.camera else (10**6, 10**6)
        x0, y0 = max(0, round(region[0])), max(0, round(region[1]))
        return [x0, y0, min(w, round(region[0] + region[2])) - x0, min(h, round(region[1] + region[3])) - y0]

    def set_tracking(self, **settings) -> None:
        """Change settings in cfg["tracking"], those of the methods pupil and arena in pupil={...} and arena={...}. During a recording only FREE ones. ValueError or
        RuntimeError, and everything stays as it was, if that is not possible."""
        old = self.cfg["tracking"]
        if "region" in settings:
            settings["region"] = self._cut(settings["region"])
        if "pupil" in settings:
            settings["pupil"] = {**old["pupil"], **settings["pupil"]}
            settings["pupil"]["pad"] = self._cut(settings["pupil"]["pad"])
        if "arena" in settings:
            settings["arena"] = {**old["arena"], **settings["arena"]}
        new = {**old, **settings}
        if self.state == "recording" and any(new[k] != old[k] for k in new if k not in FREE):
            raise RuntimeError("Not during a recording. Only the tracking as a whole can be switched on and off now.")
        self.check({**self.cfg, "tracking": new})
        self.cfg["tracking"] = new
        if new == old and self.tracking_status != "failed" and self._labelled == self._known:
            return
        if self._images is None:
            return
        if self._tracking_process is None or not self._tracking_process.is_alive():
            self._start_tracking()
        else:
            self._use_tracking()

    # ------------------------------------------------------------------ body parts that are clicked in still images
    @property
    def labels(self) -> Labels:
        """The images of this view in which body parts were clicked."""
        return Labels(resolve_path(self.cfg, self.cfg["training"]["labels_folder"]) / set_name(self.cfg))

    def label(self, file: str, points: Points, image: np.ndarray | None = None) -> None:
        """The places of body parts in a still image, instead of those that were known in it; image: only for a new one. A body part that is new
        is followed from now on, also during a recording."""
        before = self.labels.parts()
        self.labels.put(file, points, image)
        self._follow_clicked([*self.cfg["tracking"]["clicked"], *(p for p in map(part_name, points) if p not in before)])

    def unlabel(self, file: str) -> None:
        """This image is not used any more."""
        self.labels.remove(file)
        self._follow_clicked(self.cfg["tracking"]["clicked"])

    def follow_part(self, part: str, on: bool) -> None:
        """Whether a clicked body part is followed. Its places in the images stay."""
        self._follow_clicked([*(p for p in self.cfg["tracking"]["clicked"] if p != part), *([part] if on else [])])

    def rename_part(self, old: str, new: str) -> None:
        """A clicked body part, in all images."""
        self.labels.rename(old, new)
        self._follow_clicked([part_name(new) if p == old else p for p in self.cfg["tracking"]["clicked"]])

    def forget_part(self, part: str) -> None:
        """A clicked body part goes, in all images."""
        self.labels.forget(part)
        self._follow_clicked(self.cfg["tracking"]["clicked"])

    def _follow_clicked(self, parts) -> None:
        """Those of them that are in an image. The images may have changed."""
        there, before = self.labels.parts(), self.cfg["tracking"]["clicked"]
        parts = [p for p in dict.fromkeys(parts) if p in there]
        self._labelled += 1
        self.set_tracking(clicked=parts, on=self.cfg["tracking"]["on"] or not set(parts) <= set(before))

    def look_in(self, name: str, image: np.ndarray) -> None:
        """The network that is used looks for its body parts in a still image, between two images of the camera. The answer is in `still`."""
        if self.tracking_status == "ready" and self.tracker["network"] and image.shape == (self.camera["height"], self.camera["width"]):
            self._tracking_commands.put(("still", name, image))

    # ------------------------------------------------------------------ networks from the computer that trains
    def _shared_folder(self) -> str:
        folder = str(self.cfg["training"]["folder"]).strip()
        return str(resolve_path(self.cfg, folder)) if folder else ""

    def set_training(self, **settings) -> None:
        """Change settings in cfg["training"]. ValueError if they cannot be used."""
        new = {**self.cfg["training"], **settings}
        self.check({**self.cfg, "training": new})
        self.cfg["training"] = new
        self.training.use(self._shared_folder(), set_name(self.cfg))

    def train(self) -> None:
        """All images in which body parts were clicked go to the computer that trains. The network will see them like the one that is used now, or
        if there is none, so small that a processor can follow them."""
        labels, t = self.labels, self.cfg["tracking"]
        points = {file: at for file, at in labels.read().items() if at}
        if len(points) < self.LEAST_IMAGES:
            raise ValueError(f"Click the body parts in at least {self.LEAST_IMAGES} images first. 20 or more are better.")
        height, width = labels.image(list(points)[-1]).shape
        x0, y0, w, h = t["region"] or (0, 0, width, height)
        if not all(x0 <= x < x0 + w and y0 <= y < y0 + h for at in points.values() for x, y in at.values()):
            x0, y0, w, h = 0, 0, width, height  # a body part that was clicked is outside the region
        own = t["method"] == "network" and str(t["model"]).strip() not in ("", EXAMPLE)
        self.training.send(labels, {"binning": int(t["binning"]) if own else binning_for(w, h), "region": None if (w, h) == (width, height) else [x0, y0, w, h],
                                    "size": [width, height], "any_direction": bool(self.cfg["training"]["any_direction"])})

    def being_written(self, path) -> bool:
        """It belongs to a recording that is not complete yet. Nobody else may open it: Windows would not let it get its name."""
        path = Path(path)
        with self._lock:
            return any(path.parent.resolve() == f.folder.resolve() and path.name.startswith(f.base) for f in self._files.values())

    def networks_folder(self) -> Path:
        return defaults.FOLDER

    def new_network(self) -> dict:
        """What is known about the newest network of the computer that trains (training.py), or an empty dict if it is used already."""
        new = self.training.network
        return new if new and Path(str(self.cfg["tracking"]["model"])).name != self.training.name_here(new) else {}

    def fetch_network(self) -> None:
        """The newest network of the computer that trains is copied to this one. When it is there, use_network() can use it."""
        self.training.fetch(self.networks_folder())

    def use_network(self) -> None:
        """The network that was fetched follows the body parts from now on."""
        about, file = self.training.fetched
        self.set_tracking(on=True, method="network", model=str(file), pupil_points=None, binning=about["binning"], region=about["region"])
        self.training.fetched = None

    def set_saving(self, **settings) -> None:
        """Change settings in cfg["save"]. They count from the next recording on. ValueError or RuntimeError, and everything stays as it
        was, if they cannot be used."""
        if "region" in settings:
            settings["region"] = self._cut(settings["region"])
        new = {**self.cfg["save"], **settings}
        self.check({**self.cfg, "save": new})
        if str(new["ending"]).lower() in (str(o.cfg["save"]["ending"]).lower() for o in self.others):
            raise ValueError(f"Another behaviour camera has {new['ending']} in the names of its files already. Choose another word.")
        if new["format"] == "avi":
            video.library()
        other, self.cfg["save"] = new["ending"] != self.cfg["save"]["ending"], new
        self._save_what()
        if self._images is not None and self._tracking_process is not None:
            self._make_room()
        if other:  # another view, with images and a network of its own
            self.set_training()
            self._follow_clicked(self.cfg["tracking"]["clicked"])

    @property
    def file_bytes_per_s(self) -> float:
        """How fast the files grow, about, with the present settings. 0: not known."""
        save, fps = self._saving(), self.now["fps"]
        _, _, width, height = save["region"] or (0, 0, self.camera.get("width", 0), self.camera.get("height", 0))
        if save["images"] == "all":
            return width * height * fps / SMALLER.get(format_of(save), math.inf)
        return self.LINE_BYTES * fps + (width * height / float(save["some_every_s"]) if save["images"] == "some" and fps else 0)

    def set_exposure(self, ms: float) -> None:
        """What the camera has taken is in cfg["exposure_ms"] a moment later."""
        if self.camera:
            self._commands.put(("exposure", float(ms)))

    def folder(self) -> Path:
        return resolve_path(self.cfg, self.cfg["save_folder"])

    def _check_disk(self) -> None:
        folder = self.folder()
        try:
            free = shutil.disk_usage(folder).free
        except OSError as error:
            self._msg(f"The save folder cannot be reached: {error}", "ERROR")
            return
        if free < float(self.cfg["min_free_disk_gb"]) * 1e9:
            self._msg(f"Only {free / 1e9:.1f} GB are free in {folder}.", "ERROR")

    def save_settings(self) -> None:
        save_session(self.cfg)

    # ------------------------------------------------------------------ start and end of the program
    def _startup_steps(self) -> list:
        return [("Camera and start signal", self._start_camera), ("Tracking", self._start_tracker)]

    def _start_camera(self, item) -> str:
        self._await(lambda: not self.starting, self.READY_S, "The camera does not answer.")
        if not self.camera:
            raise RuntimeError(f"Not connected: {self.device_error}")
        return f"{self.camera['camera']}: connected, there are no outputs to set"

    def _start_tracker(self, item) -> str:
        if not self.camera:
            raise NotUsed("Not connected")
        self._await(lambda: self.tracking_status != "loading", self.READY_S, "The tracking does not answer.")
        if self.tracking_status == "failed":
            raise RuntimeError(self.tracking_error)
        if self.tracking_status == "off":
            raise NotUsed(self.tracking_state()[1])
        return f"Follows {', '.join(self.tracker['parts'])}"

    def shutdown(self, checklist: Checklist | None = None) -> Checklist:
        """Every file is closed and named when this returns. Step by step, see ../shutdown.py."""
        c = checklist if checklist is not None else Checklist()
        if not self._ending:
            self._ending = True
            self._end_startup()
            c.work(("Recording", self._end_recording), ("Files", self._end_files), ("Tracking", self._end_tracking), ("Camera", self._end_camera))
            for item in c.failed:
                self._msg(f"Closing, {item.name}: {item.text}", "ERROR")
            for frames in (self._images, self._line, self._results):
                if frames is not None:
                    self._shown = None
                    frames.close()
            if self.exposures is not None:
                self.exposures.close(drivers.is_simulated(self.cfg, "behaviour_camera"))
            if self._simulated_main is not None:
                self._simulated_main.cleanup()
        return c

    def _end_recording(self, item) -> str:
        self._opener.join(timeout=20)
        recording, listening = self.state == "recording", self.listening
        self._before = len(self.recordings), len(self.log)
        self.stop()
        end = time.monotonic() + 30
        while self.listening:
            if time.monotonic() > end:
                raise RuntimeError("Still busy. The last file may be incomplete.")
            time.sleep(0.02)
        return "Stopped" if recording else "Stopped listening" if listening else "None was running"

    def _end_files(self, item) -> str:
        done, told = self._before
        self._finish.put(None)
        self._finisher.join(timeout=60)
        if self._finisher.is_alive():
            raise RuntimeError("The last files could not be completed in time. They keep their temporary name (behaviour_...).")
        new = self.recordings[done:]
        bad = [text for _, _, text in self.log[told:] if "could not be completed" in text]
        bad += [f"{r['base']}: {p}" for r in new for p in r["problems"] if not any(x in p for x in self.NO_FAULT)]
        if bad:
            raise RuntimeError("; ".join(bad))
        return f"Closed: {', '.join(r['base'] for r in new)}" if new else "All closed"

    def _end_tracking(self, item) -> str:
        self._over.set()
        self.training.close()
        if self._tracking_process is None or not self._tracking_process.is_alive():
            raise NotUsed("Not running")
        self._tracking_commands.put(("quit",))
        if not end_process(self._tracking_process, 10):
            return "Ended"  # it holds nothing that could be lost
        return "Stopped"

    def _end_camera(self, item) -> str:
        self._over.set()
        if self._camera_process is None or not self._camera_process.is_alive():
            raise NotUsed("Not connected")
        self._commands.put(("quit",))
        if not end_process(self._camera_process, 20):
            raise RuntimeError("The camera process had to be ended.")
        return "Stopped and closed" if self.camera else "It was not connected"

    # ------------------------------------------------------------------ for the display
    def latest(self) -> Frame | None:
        """The newest image, with its points if they are followed. Then it is one that is a little older than the newest."""
        if (images := self._images) is None or self._ending:
            return self._shown
        new = None
        if self.tracking_status == "ready":
            with self._lock:
                fresh = bool(self._points) and time.perf_counter() - self._points[-1][0] < 1
            if fresh:
                new = self._results.newest(self._shown.count if self._shown is not None and self._shown.points is not None else -1)
                if new is None:
                    return self._shown
        if new is None:
            new = images.newest(self._shown.count if self._shown is not None and self._shown.points is None else -1)
        if new is not None:
            self._shown = new
        return self._shown

    def values(self, seconds: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(time in s, 0 is the newest image; points [images x parts x 3]; others [images x others]) of the last seconds, for the plots."""
        with self._lock:
            points = list(self._points)
            parts, others = len(self.tracker.get("parts", ())), len(self.tracker.get("others", ()))
        if points:
            newest = points[-1][0]
            points = [p for p in points if newest - p[0] <= seconds and len(p[3]) == parts and len(p[4]) == others]
            if len(points) > DRAWN:  # the last one in each part of the time, so that a line does not flicker while it moves on
                points = [points[n] for n in np.flatnonzero(np.diff([p[0] * DRAWN // seconds for p in points], append=np.inf))]
        if not points:
            return np.zeros(0), np.zeros((0, parts, 3)), np.zeros((0, others))
        return (np.array([p[0] for p in points]) - points[-1][0], np.array([p[3] for p in points]),
                np.array([p[4] for p in points], float).reshape(len(points), others))

    def current(self) -> dict | None:
        """Of the running recording: name, stack_id, images, bytes, seconds, by_hand, and saved: all, some or none of the images. instead: so many
        were saved because their values did not come in time."""
        f = self._current
        if f is None:
            return None
        number = f.look.number if f.look is not None else None
        return {"name": f.base if number is None else f"{self.cfg['file_prefix']}{number}", "stack_id": number, "images": self.now["images"], "bytes": self.now["bytes"],
                "seconds": time.perf_counter() - f.rise, "by_hand": f.by_hand, "saved": f.save["images"], "instead": self.now["instead"]}

    # ------------------------------------------------------------------ finishing
    def _finish_loop(self):
        while (f := self._finish.get()) is not None:
            try:
                self._complete(f)
            except Exception as error:
                self._msg(f"{f.base} could not be completed: {type(error).__name__}: {error}", "ERROR")
            finally:
                with self._lock:
                    self._files.pop(f.number, None)

    def _wait_for_points(self, f) -> None:
        """The tracking may still be at work on the last images of this recording. Those that waited in the line have all left it."""
        if f.by_line and f.told:
            return
        with self._lock:
            took = self._points[-1][2] if self._points else 0.0
        end = time.monotonic() + max(self.LATE_S, 3 * took / 1000)
        while self.tracking_status == "ready" and f.newest_t < f.told.get("last_t", math.inf) and time.monotonic() < end:
            time.sleep(0.02)

    def _complete(self, f):
        told, temporary = f.told, f.base
        self._wait_for_points(f)
        if self.pulses.names:
            time.sleep(self.PULSES_LATE_S)  # those of the last moment are on their way
            self._end_pulses(f, told.get("fall") or told.get("last_t") or self.now.get("t", f.rise))
        if self.exposures is not None and told and told["images"]:
            self._save_exposures(f)
        if f.stamps:
            self._save_stamps(f)
        with self._lock:
            f.closed = True
        if f.points is not None:
            try:
                f.points.close()
                if len(f.pieces) > 1:
                    join_points(f.pieces)
            except OSError as error:
                f.problems.append(f"the file with the points could not be completed: {error}")
        f.problems += told.get("problems", [])
        if told.get("lost"):
            f.problems.append(f"{told['lost']} images were lost between the camera and this program")
        if told.get("unsaved"):
            f.problems.append(f"{told['unsaved']} images were not saved")
        if told and not told["images"]:
            f.problems.append("the camera gave no image during the recording")
        number = None
        if f.look is not None:
            f.look.done.wait(2 * self.follower.READ_S + 1)
            number = f.look.number
            if number is None:
                f.problems.append(f"no stack ID: {f.look.why or 'the Main computer did not answer in time'}")
            else:
                self._rename(f, f"{self.cfg['file_prefix']}{number}")
        about = self._about(f, temporary, number)
        try:
            savefile.write_text(f.folder / f"{f.base}{f.ends['about']}", json.dumps(about, indent=1))
        except OSError as error:
            f.problems.append(f"the .json file could not be written: {error}")
        tracking, instead = about["tracking"], told.get("instead", 0)
        size = 0
        for what in f.ends:
            try:
                size += (f.folder / f"{f.base}{f.ends[what]}").stat().st_size
            except OSError:
                pass  # it is not there
        self.recordings.append({"base": f.base, "started": f.started.strftime("%Y-%m-%d %H:%M:%S"), "seconds": about["seconds"],
                                "images": about["images"], "bytes": size, "followed": tracking.get("images", 0), "stack_id": number,
                                "status": "Problem" if f.problems else "Saved", "problems": list(f.problems), "folder": str(f.folder)})
        self.notes.sign_out(self.cfg, number, f.base, [f.folder], f.problems, are_tests(self),
                            mine=rf"[._]{re.escape(f.save['ending'])}([._].*)?", started=about["started"], seconds=about["seconds"])
        self._msg(f"{f.base}: {about['images']} images in {about['seconds']:.1f} s" +
                  (f", body parts followed in {tracking['images']}" if tracking.get("images") else "") +
                  (f", {instead} saved because their values did not come in time" if instead else "") +
                  "".join(f"; {p}" for p in f.problems) + ".", "ERROR" if f.problems else "INFO")
        if f.follow and self.tracking_status == "ready" and about["images"] and not tracking["images"]:
            self._msg(f"{f.base}: this computer was too busy to follow the body parts. The images are saved, and the body parts can be found in them "
                      "afterwards, see docs/behaviour-camera.md.", "WARN")
        elif instead > self.MANY_INSTEAD * about["images"]:
            self._msg(f"{f.base}: the tracking is slower than the camera, so {instead} images were saved for want of their values. A smaller network, a higher "
                      "binning or a highest rate helps.", "WARN")

    def _save_exposures(self, f) -> None:
        """The true times of the images, beside those of their arrival. Whatever happens here, the recording is complete without them."""
        e, last, end = self.exposures, f.told["last_t"], time.monotonic() + self.EXPOSURES_LATE_S
        while self.listening and self.now.get("t", 0.0) < last + SETTLED_S and time.monotonic() < end or not e.known(last) and time.monotonic() < end:
            time.sleep(0.02)
            with self._exposures_lock:
                e.look()
        try:
            with self._exposures_lock:
                match = e.match(f.number, f.rise)
            if match is None:
                f.problems.append(f"no exposure pulses of the camera on {e.channel}" + (f": {e.problem}" if e.problem else "") + ". The images have only their times of arrival")
                return
            writer = ExposuresWriter(f.folder / f"{f.base}{f.ends['exposures']}")
            try:
                writer.write(match, f.rise)
            finally:
                writer.close()
        except Exception as error:
            f.problems.append(f"the exposures of the images could not be saved: {error or type(error).__name__}")
            return
        lost = sum(r.index < 0 for r in match.rows)
        f.exposures = {"channel": e.channel, "certain": match.certain, "times_from": "recorder" if match.by_board else "this program", "without_image": lost,
                       "images_without_pulse": match.without, "exposure_ms": round(match.exposure_ms, 3),
                       "arrival_after_ms": dict(zip(("shortest", "median", "longest"), (round(ms, 2) for ms in match.delay_ms)))}
        if lost > f.told["lost"]:
            f.problems.append(f"{lost} images were exposed but did not arrive")
        if match.without:
            f.problems.append(f"{match.without} images have no exposure pulse on {e.channel}")
        if not match.certain:
            self._msg(f"{f.base}: which exposure belongs to which image is not certain, it may be off by whole images. Listen with the camera only while the auxiliary "
                      "recorder is listening already, and let the camera give its pulses only while it runs.", "WARN")

    def _save_stamps(self, f) -> None:
        clock = self.now.get("clock")
        try:
            images, arrived, stamps = zip(*f.stamps)
            stamps = np.array(stamps, np.int64)
            times = on_computer(stamps, np.array(arrived))
            writer = StampsWriter(f.folder / f"{f.base}{f.ends['camera']}")
            try:
                writer.write(images, stamps, times, f.rise)
            finally:
                writer.close()
        except Exception as error:
            f.problems.append(f"the time stamps of the camera could not be saved: {error or type(error).__name__}")
            return
        f.clock = {"steady": times is not None, "network": clock}
        if times is None:
            f.problems.append("the clock of the camera was set during the recording, so its time stamps do not fit together")
        if clock is not None and not clock["together"]:
            f.problems.append(f"the clock of the camera did not follow the one of the network (PTP: {clock['state']})")

    def clock_state(self) -> tuple[str, str]:
        """(status kind, words) for the window. Empty words: the clock of the camera follows no other."""
        if not self.cfg["genicam"]["ptp"] or self.cfg["hardware"]["behaviour_camera"] == "simulated":
            return "idle", ""
        clock = self.now.get("clock") if self.listening else None
        if clock is None:
            return "idle", "Network clock (PTP): not watched"
        if not clock["together"]:
            return "warning", f"The camera does not follow the network clock (PTP): {clock['state']}"
        if clock["state"] == "Master":
            return "ok", "Network clock (PTP): this camera leads"
        return "ok", "Network clock (PTP): followed" + ("" if clock["offset_ns"] is None else f", {abs(clock['offset_ns']) / 1000:.3g} µs apart")

    def exposure_state(self) -> tuple[str, str]:
        """(status kind, words) for the window. Empty words: the setup does not use the exposure pulses."""
        e = self.exposures
        if e is None:
            return "idle", ""
        if not self.listening:
            return "idle", "Exposure pulses: not watched"
        if e.problem:
            return "warning", f"Exposure pulses are not seen: {e.problem}"
        return ("ok", f"Exposure pulses on {e.channel}: {1 / e.period:.1f} per second") if e.period else ("warning", f"No exposure pulses on {e.channel} yet")

    def _about(self, f, temporary, number) -> dict:
        told, c = f.told, self.cfg
        span = told.get("last_t", 0) - told.get("first_t", 0)
        images = told.get("images", 0)
        fall = told.get("fall") or told.get("last_t") or f.rise
        tracking: dict = {"images": len(f.delays)}
        if f.delays:
            low, high, most = np.percentile(f.delays, 50), np.percentile(f.delays, 95), max(f.delays)
            tracking.update({**f.tracked, "images_per_s": round(len(f.delays) / span, 2) if span > 0 else 0,
                             "delay_ms": {"median": round(low, 1), "95_percent": round(high, 1), "longest": round(most, 1)}})
        return {"program": "pyRIS behaviour camera", "stack_id": number, "started": f.started.isoformat(timespec="milliseconds"),
                "start_unix_ns": f.unix_ns, "started_by": "hand" if f.by_hand else "signal", "recorded_as": temporary, "computer": socket.gethostname().lower(),
                "seconds": round(fall - f.rise, 3), "images": images, "images_in_file": told.get("saved", 0), "image_size": told.get("size"),
                "images_per_s": round((images + told["lost"] - 1) / span, 3) if span > 0 else 0,
                "images_lost": told.get("lost", 0), "images_not_saved": told.get("unsaved", 0), "saved": f.save,
                **({"images_without_values": images - len(f.delays), "images_instead_of_values": told.get("instead", 0)} if f.by_line else {}),
                "exposure_ms": c["exposure_ms"], "genicam": c["genicam"], "camera": {**c["camera"], "found": self.camera.get("camera", ""),
                                                            "size": [self.camera.get("width"), self.camera.get("height")]},
                "start_signal": self.camera.get("trigger", ""), "tracking": tracking, **({"exposures": f.exposures} if f.exposures else {}), **({"camera_clock": f.clock} if f.clock else {}),
                **({"stimulation": {"inputs": self.pulses.names, "read_by": self.pulses_from, "pulses": dict(f.given)}} if self.pulses.names else {}),
                "problems": f.problems}

    def _rename(self, f, name):
        if any((f.folder / f"{name}{end}").exists() for end in f.ends.values()):
            f.problems.append(f"there are files of {name} already, they were not touched")
            return
        done = []
        try:
            for end in (end for what, end in f.ends.items() if what != "about"):  # that one is not written yet
                old, new = f.folder / f"{f.base}{end}", f.folder / f"{name}{end}"
                if old.exists():
                    savefile.replace(old, new)
                    done.append((new, old))
            f.base = name
        except OSError as error:
            f.problems.append(f"could not be renamed to {name}: {error}")
            for new, old in done:  # all files of a recording keep one name
                savefile.replace(new, old)


__all__ = ["BehaviourEngine", "SMALLEST"]
