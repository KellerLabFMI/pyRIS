"""Engine: the one object the GUI (or a script) talks to. No Qt in here.

It starts the acquisition processes (two cameras, one board), keeps the laser link,
plans timing and stimulation, and runs live view, recordings and the galvo calibration.
Call poll() regularly (the GUI does it 20 times a second); it handles messages from the
processes and returns them for display.

Script use:
    eng = Engine(load_config()); eng.wait_ready()
    eng.start_recording(duration_s=10); eng.wait_idle(); eng.shutdown()
"""

from __future__ import annotations

import copy
import json
import multiprocessing as mp
import queue
import threading
import time
from collections import deque
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from . import channel_light, focus, journal, ledswitch, lightpath, opto as opto_mod, splitter, stackid
from .board import exposure_inputs, hand_outputs
from .calibration import GalvoCalibration, calibrate, grid_points
from .. import drivers
from .brainmap import BrainMap
from .confocal.control import Confocal, present as confocal_kinds
from .config import (START_OUT, board_simulated, camera_modes, camera_timed, check_save_folder, fits_mode, installed_cameras, leds_apart, on_aux, pixel_bits, plays_opto, resolve_path, rig_name,
                     save_session, save_overrides, top_count, unusual_modes)
from .journal import commands
from .endings import raw_ending, said
from .files import SavedLater, camera_folder, check_disks, file_minutes, recording_folders, recording_names, records_folder
from .function_generator import OWN_RISK, TRAIN_S, Limits, check_sure, limits, problem, words
from .galvo_steps import Steps
from .guard import Guard
from .laser import MissingLaser, NoLaser
from .optics import laser_label
from .notes import Notes
from .nwbmovie import beside, recover, takes_all_room
from .playback import Player, open_movie
from .recorder import InfoWriter, in_nwb
from .stim.control import ImagingStim, write_given
from .shutdown import Checklist, NotUsed, end_process, files_told, wait_for
from .startup import StartsUp
from .timing import (AcqParams, Roi, SensorModel, Schedule, build_schedule, channels_from_config, full_roi,
                     snap_roi, solve)
from .waveforms import ExposureClocked, Generator, OutputLines, calibration_generator, line_bit, pulse_generator, steps_time
from .triggers.quick import Quick
from .server import help_for
from .widfile import WidReader
from .workers import Preview, board_worker, camera_worker


@commands(but=("poll", "read_leader", "latest_frame", "params", "plan", "roi_from_drawing", "expand_opto", "channel_list",
               "channels_by_camera", "still_needs", "finished_files", "outputs", "shutters", "light_state", "wait_ready",
               "wait_idle", "ask_cooling", "aim_known"))
class Engine(StartsUp):
    leds_apart, led_link = False, None  # the board of a Listener switches the LEDs: ledswitch.py
    CLOSING_S = 10  # at the end of the program: for a process to close its device
    QUICK = False  # True: its only camera sends the means of its regions past the window, for triggers

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.ctx = mp.get_context("spawn")
        self.quick = None
        self.status_q = self.ctx.Queue()
        for kind in drivers.kinds(cfg):  # settings of the devices that the rig names; found ones follow when they open
            for i in range(len(cfg["cameras"]) if kind == "camera" else 1):
                drivers.apply(cfg, drivers.expected(cfg, kind), i)
        self.sensor = SensorModel.from_config(cfg)
        self.n_cams = len(cfg["cameras"])
        self.installed = installed_cameras(cfg)  # numbers of the cameras this rig has
        self.has_opto, self.opto_on_aux = plays_opto(cfg), on_aux(cfg)  # by pyRIS; by the auxiliary computer
        # one display slot per camera, and enough for all LEDs multiplexed on one camera
        self.n_slots = max(self.n_cams, len(cfg["leds"]))
        self.state = "starting"  # starting | idle | live | recording | calibrating | testing (one laser pulse)
        self.messages: list[str] = []
        self.log: list[tuple] = []  # (HH:MM:SS, INFO | WARN | ERROR, text)
        self.session: dict = {}  # mouse, experimenter, project ... (Session page), saved with each recording
        self.recordings: list[dict] = []  # recordings of this run of the program
        self.notes = Notes("imaging", self._msg)
        self.cam_info: list[dict | None] = [None] * self.n_cams
        self.cam_error: dict[int, str] = {}  # why an installed camera is not connected
        self.cam_progress = [{} for _ in range(self.n_cams)]
        self.board_error = ""
        self.run_id = 0  # number of the last board run, kept with its job: a message about an earlier run must not touch the present one
        self.board_label = ""
        self.board_static = {}
        self._own_until = {}  # an output with a `risk` that was switched on by hand -> when its time is over
        self._shone = -lightpath.ANSWER_S  # when a light was last switched on by hand: the board answers a moment later
        self.board_ok = False
        self.board_clock = True  # False: the board sets its digital lines by software only, known once it is open
        self.leds_apart = leds_apart(cfg)  # a Listener's board switches the LEDs
        self.led_link = None if not self.leds_apart else ledswitch.NoLink() if board_simulated(cfg) else ledswitch.LedLink(cfg)
        self.job: dict | None = None
        self.alarms: deque = deque()  # critical warnings that the window has not shown yet
        self.channels: list[dict] = []  # channels of the last live view or recording (for the display)
        self.unsaved: set[str] = set()  # suffixes of the channels that the next recording shows but does not save
        self.live_limit: float | None = None  # see limit_live
        self.last_result: dict | None = None
        # reads finished recordings. While one runs only its own finished files, slowly, and only while the
        # cameras and the disk keep up
        self._no_reading_until = 0.0
        self.player = Player(busy=self._playback_waits, gentle=lambda: self.state == "recording",
                             folders=lambda: recording_folders(self.cfg), records=lambda: records_folder(self.cfg))
        self.other_needs = lambda: []  # (folder, bytes) that recordings of other engines will still write
        self.other_light = lambda: ""  # why nothing may shine now: another engine uses the same optical path (lightpath.py)
        self.told = False  # the stack ID of the newest recording is where those who record along read it
        self.before_start = lambda: None  # what has to run before the first image, with the stack ID that read_leader gives
        self.meanwhile = None  # called while a slow file server is asked: looks after the recordings of other engines
        self.opto_plan = opto_mod.OptoPlan()
        self.brain = BrainMap(self)  # the map of the cortex on the images, saved with each recording
        self.stim = ImagingStim(self)  # the modules of the Stim page; opto_plan is that of the module opto
        self.calibration = None
        if self.has_opto:
            try:
                self.calibration = GalvoCalibration.load(resolve_path(cfg, cfg["calibration"]["file"]))
            except Exception as error:
                self._msg(f"The calibration of the opto scan head cannot be read: {error}", "ERROR")

        max_px = self.sensor.width * self.sensor.height
        self.previews = [Preview(None, max_px, create=True) for _ in range(self.n_slots)]
        self._preview_seq = [-1] * self.n_slots
        self.led_sources: dict = {}  # LED number: its current source, for LEDs that name a driver
        self._led_lock = threading.Lock()
        self.led_answers: dict[int, tuple] = {}  # LED number: ("answer" | "failed", words) of its source, the last one
        self.guard = Guard(cfg)  # switches the laser off if this process is gone
        self._open_laser()  # before the board process starts, which reads the laser's settings
        sim = drivers.is_simulated(cfg, "camera") or drivers.is_simulated(cfg, "board")
        self.trigger_queues = [self.ctx.Queue() for _ in range(self.n_cams)] if sim else [None] * self.n_cams
        # two LEDs, laser, galvos, two places per camera (simulated camera that runs at its own rate), any further LEDs
        # (config.light_places), then the frames that each camera has given in this run
        self.static_state = self.ctx.Array("d", [0.0, 0.0, 0.0, *cfg["galvo"]["park_v"]] + [0.0, 0.0] * self.n_cams
                                           + [0.0] * max(0, len(cfg["leds"]) - 2) + [0.0] * self.n_cams, lock=False)
        # board -> camera: which trigger started each exposure (only for wired exposure outputs)
        self.exposure_queues = [self.ctx.Queue() for _ in range(self.n_cams)]
        self.cam_cmd = [self.ctx.Queue() for _ in range(self.n_cams)]
        self.cam_proc = {}  # camera number: process, of the installed cameras
        for i in self.installed:
            self._run_camera(i)
        self._board_heard = self._board_asked = 0.0  # its last message; since when it owes the end of a run, 0: it does not
        self._board_again = 0  # how often its process was started again
        self._run_board_process()

        self.compressors = []
        self._compress_queues = []  # kept: a process that is still starting cannot open a queue that has gone with its job
        self._compression_failed: list[str] = []
        self._ending = False
        self.confocal = Confocal(self) if confocal_kinds(cfg) else None  # spinning disk, pulsed laser and its power; None: this setup has none of them
        self._closed: dict[str, str] = {}  # process that has closed its device: what went wrong, or ""
        self._disk_hold = self.ctx.Value("d", 0.0, lock=False)  # compression leaves the disk alone until this time
        self._check_lines()

    # what is sent to the processes is in the log file. One that has ended can be started again
    def _run_camera(self, i: int) -> None:
        commands = self.ctx.Queue()
        if self.QUICK:
            self.quick = Quick(self.ctx)
        p = self.ctx.Process(target=camera_worker, name=f"pyris-cam{i}", daemon=True,
                             args=(self.cfg, i, commands, self.status_q, self.previews[i].name, self.previews[i].max_pixels,
                                   self.trigger_queues[i], self.static_state, self.exposure_queues[i], self.quick))
        p.start()
        self.cam_proc[i], self.cam_cmd[i] = p, journal.told(self, f"camera {i}", commands)

    def _run_board_process(self) -> None:
        commands = self.ctx.Queue()
        self.board_proc = self.ctx.Process(target=board_worker, name="pyris-board", daemon=True,
                                           args=(self.cfg, commands, self.status_q,
                                                 [q for q in self.trigger_queues if q is not None], self.static_state,
                                                 self.exposure_queues))
        self.board_proc.start()
        self.guard.follow(self.board_proc)
        self.board_cmd = journal.told(self, "board", commands)

    BOARD_AGAIN = 3  # not for ever: a board that ends its process each time is a matter for the user

    def _board_ended(self) -> None:
        """Its process has ended without a word, and an output keeps its last level: a new one opens the board, which switches everything off."""
        self.board_ok, self.board_error = False, "its process ended"
        if self._board_again >= self.BOARD_AGAIN or self._ending:
            self._msg("The board process ended unexpectedly. Check that LEDs and laser are off, then restart the program.", "ERROR")
            return
        self._board_again += 1
        self._msg("The board process ended unexpectedly. The board is opened again, which switches all its lines off. "
                  "Check that LEDs and laser are off.", "ERROR")
        self._run_board_process()

    BOARD_SILENT_S = 15.0  # it says something four times a second while it runs, and answers Stop at once

    def _check_board_answers(self) -> None:
        """A process that hangs keeps its lines as they are, also those of the lights. It is ended, and _board_ended opens the board again."""
        now = time.monotonic()
        if self._board_asked and now - max(self._board_heard, self._board_asked) > self.BOARD_SILENT_S and self.board_proc.is_alive():
            job = self.job or {}
            if not job.get("stop_requested") and any(time.time() - self.cam_progress[c].get("time", 0) < 5 for c in job.get("cams", [])):
                return  # the hardware goes on without it, and frames come
            self._board_asked = 0.0
            self._msg(f"The board has not answered for {self.BOARD_SILENT_S:g} s. Its process is ended.", "ERROR")
            self.board_proc.kill()
            self.board_proc.join(1)
            if self.job is None or self.job.get("stop_requested"):  # else _check_job does it, and stops the run
                self._board_ended()

    def _open_laser(self) -> bool:
        if not self.has_opto:
            self.laser = NoLaser(self.cfg)
            return False
        wired = {k: self.cfg["laser"].get(k) for k in ("power_control", "analog_line")}
        try:
            self.laser, _, device = drivers.connect(self.cfg, "laser")
        except Exception as error:
            self.laser = MissingLaser(self.cfg)
            self.laser.message = f"Laser not connected: {error}"
            self._msg(self.laser.message, "WARN")
            return False
        self.laser = journal.device("opto laser", self.laser)
        drivers.apply(self.cfg, device)
        self.guard.add("laser", self._msg)
        if hasattr(self, "board_proc") and wired != {k: self.cfg["laser"].get(k) for k in wired}:
            self._msg("This laser has another power control than the board was started with: restart the program.",
                      "ERROR")
        return True

    # LED sources answer over USB, which can take long: every call is made in a thread of its own
    def _with_leds(self, leds, do) -> tuple:
        """do(source) for these LEDs, one after the other. Returns the thread and the list that gets the answers,
        which also arrive as messages of "led<number>"."""
        answers = []

        def work():
            with self._led_lock:
                for j in leds:
                    try:
                        answers.append((f"led{j}", "answer", do(self.led_sources[j])))
                    except Exception as error:
                        self.led_sources[j].connected = False
                        answers.append((f"led{j}", "failed", str(error)))
                    self.status_q.put(answers[-1])
        t = threading.Thread(target=work, daemon=True)
        t.start()
        return t, answers

    def _open_leds(self) -> None:
        """Only after the board has opened: from then on its lines are low, and the LEDs stay dark in TTL mode."""
        if self._ending:
            return
        for j, led in enumerate(self.cfg["leds"]):
            if j in self.led_sources:
                continue
            try:
                source = drivers.led_source(self.cfg, j)
            except ValueError as error:
                self._msg(f"{led['name']}: {error}", "ERROR")
                self.led_answers[j] = ("failed", str(error))
                continue
            if source is not None:
                self.led_sources[j] = source

        def start(source):
            source.start()
            return f"{source.label}, {source.words()}"
        todo = [j for j, s in self.led_sources.items() if not s.connected]
        if todo:
            self._with_leds(todo, start)

    def _check_leds(self, chans) -> None:
        """Before a run: the sources of its LEDs still follow the board. One that fails here is told and stops the
        start, once; after that it counts as set by hand."""
        if not self.led_sources:
            return
        late = "The current source of an LED does not answer. Check that it is in TTL mode, then start again."
        if not self._led_lock.acquire(timeout=5):  # still being set, just after the start of the program
            raise RuntimeError(late)
        self._led_lock.release()
        used = sorted({e["led"] for e in chans} & {j for j, s in self.led_sources.items() if s.connected})
        if not used:
            return
        t, answers = self._with_leds(used, lambda s: s.check())
        t.join(5)
        if t.is_alive():
            for j in used:
                self.led_sources[j].connected = False
            raise RuntimeError(late)
        for src, kind, data in answers:
            if kind == "failed":
                raise RuntimeError(f"{self.cfg['leds'][int(src[3:])]['name']}: its current source could not be set: {data}. "
                                   "Set it by hand to TTL mode, then start again.")

    def _check_lines(self) -> None:
        """Line assignments that cannot work are told at the start, not at the first recording."""
        for problem in self._line_problems():
            self._msg(problem, "ERROR")

    def _line_problems(self) -> list[str]:
        try:
            lines = OutputLines.from_config(self.cfg)
        except ValueError as error:
            return [str(error)]
        problems = []
        for i in self.installed:
            if lines.camera_trigger[i] is None and not self.camera_timed:
                problems.append(f"Camera {i} has no trigger line (Settings, Cameras).")
        wired = [t for t in exposure_inputs(self.cfg) if t]
        if len(wired) > len(counters := self.cfg["board"].get("exposure_counters") or []) and not drivers.is_simulated(self.cfg, "board"):
            problems.append(f"The exposure outputs of {len(wired)} cameras are entered, but only {len(counters)} counters for them. Enter one for each camera, "
                            "as many as the board has, or leave the exposure output of the others empty (Settings, Board).")
        serials = [int(self.cfg["cameras"][i].get("serial") or 0) for i in self.installed]
        if len(serials) > 1 and not drivers.is_simulated(self.cfg, "camera") and (
                0 in serials or len(set(serials)) < len(serials)):
            problems.append("Several cameras, and not each has a serial number of its own: the program cannot know which one is which channel. "
                            "Enter them in Settings, Cameras.")
        return problems

    # ------------------------------------------------------------------ status
    def _msg(self, text: str, level: str = "INFO") -> None:
        now = time.strftime('%H:%M:%S')
        self.messages.append(f"{now}  {text}")
        self.log.append((now, level, str(text)))
        journal.message(self, text, level)

    def critical(self, text: str) -> None:
        """Something may be damaged: the window shows it in front of everything until somebody has seen it."""
        self.alarms.append(text)
        self._msg(text, "ERROR")

    def poll(self) -> list[tuple]:
        out = self._read_messages()
        self._check_board_answers()
        if self.state == "starting":
            self._check_start()
        if self.board_ok and self.job is None and not self._ending and not self.board_proc.is_alive():
            self._board_ended()
        self._check_job()
        if self.job is not None and self.job["kind"] == "record":
            self.job["saved_later"].look()
        self._end_own()
        if self.confocal is not None:
            self.confocal.poll()
        return out

    def _end_own(self) -> None:
        """The time of an output with a `risk` is over. A run or make_safe() has switched it off already."""
        if self._own_until and self.state != "idle":
            self._own_until = {}
        for key in [k for k, until in self._own_until.items() if time.monotonic() >= until]:
            self.set_output(key, False)

    def _read_messages(self) -> list[tuple]:
        out = []
        while True:
            try:
                item = self.status_q.get_nowait()
            except queue.Empty:
                break
            out.append(item)
            self._handle(*item)
        return out

    def _check_start(self) -> None:
        """Ready once every device has answered. One that is missing must not keep the others from working."""
        for i, p in self.cam_proc.items():
            if not self.cam_info[i] and i not in self.cam_error and not p.is_alive():
                self._handle(f"cam{i}", "open_failed", "its process ended")
        if not self.board_ok and not self.board_error and not self.board_proc.is_alive():
            self._handle("board", "open_failed", "its process ended")
        if (self.board_ok or self.board_error) and all(self.cam_info[i] or i in self.cam_error
                                                       for i in self.installed):
            self.state = "idle"

    def _require_devices(self, cams) -> None:
        """Refuse a run with words that say which device is missing, before anything is switched on."""
        if not self.board_ok or not self.board_proc.is_alive():
            raise RuntimeError(f"The board is not connected{': ' + self.board_error if self.board_error else ''}. "
                               "Check it on the Devices page.")
        if cams and self.led_link is not None and (problem := self.led_link.not_ready()):
            raise RuntimeError(problem)
        lines = OutputLines.from_config(self.cfg)
        for c in cams:
            name = f"Camera {c} ({self.cfg['cameras'][c]['suffix']})"
            if c not in self.installed:
                raise RuntimeError(f"{name} is not on this rig (Settings, Cameras).")
            if not self.cam_info[c] or not self.cam_proc[c].is_alive():
                raise RuntimeError(f"{name} is not connected{': ' + self.cam_error[c] if c in self.cam_error else ''}."
                                   " Connect it on the Devices page, or record without it (Channels: single channel).")
            if lines.camera_trigger[c] is None and not self.camera_timed:
                raise RuntimeError(f"{name} has no trigger line (Settings, Cameras).")

    def _say_modes(self, i: int) -> None:
        """Only what is not the usual mode of the camera, and what was chosen but this camera does not have."""
        if modes := unusual_modes(self.cfg):
            self._msg(f"Camera {i}: " + ", ".join(f"{what} {mode}" for what, mode in modes.items()))
        has = self.cfg["sensor"].get("modes") or {}
        for what, mode in (self.cfg["sensor"].get("chosen") or {}).items():
            if mode not in ("", None) and not (what in has and fits_mode(has[what], mode)):
                self._msg(f"Camera {i} has no {what} {mode}: it runs " + (f"with {camera_modes(self.cfg)[what]}" if what in has else "as usual")
                          + " (Settings, Cameras).", "WARN")

    def _handle(self, src: str, kind: str, data) -> None:
        if kind == "closed":
            self._closed[src] = data or ""
        elif src.startswith("cam"):
            i = int(src[3:])
            if kind == "open_failed":
                self.cam_error[i] = str(data)
                self._msg(f"Camera {i} ({self.cfg['cameras'][i]['suffix']}) did not open: {data}", "ERROR")
            elif kind == "opened":
                self.cam_info[i] = data
                self.cam_error.pop(i, None)
                drivers.apply(self.cfg, data.get("device", ""), i)
                models = {(self.cam_info[c].get("device"), tuple(self.cam_info[c]["sensor"]))
                          for c in self.installed if self.cam_info[c]}
                if len(models) > 1:
                    self._msg("The cameras are different models. The timing is computed for one sensor only: "
                              "do not record with them together.", "ERROR")
                if i == self.installed[0] and data.get("line_time_s"):
                    self.sensor = SensorModel.from_config(self.cfg, line_time_s=data["line_time_s"])
                    self.sensor.width, self.sensor.height = data["sensor"]
                self._msg(f"Camera {i} ({self.cfg['cameras'][i]['suffix']}): {data['model']}"
                          + (f", exposure output: {data['exposure_output']}" if data.get("exposure_output") else ""))
                self._say_modes(i)
                self._cooling_problem(i)
            elif kind == "cooling":
                self.cam_info[i]["cooling"] = data
                self._cooling_problem(i)
            elif kind == "progress":
                self.cam_progress[i] = {**data, "time": time.time()}
                if data.get("peak", 0) > self.READING_MAX_WAITING:
                    self._no_reading_until = self._disk_hold.value = time.time() + self.READING_HOLD_S
            elif kind in ("part_started", "part_checked", "part_done", "part_wanted", "part_kept"):
                if self.job is not None and self.job["kind"] == "record":
                    getattr(self, "_" + kind)(self.job, i, data)
            elif kind in ("record_done", "calib_done", "live_done"):
                # only the result of this job: a camera still finishing the previous run (live view
                # stopped just before Record) must not end the new one
                want = {"record": "record_done", "calibration": "calib_done", "live": "live_done"}
                if self.job is not None and want.get(self.job["kind"]) == kind and i in self.job.get("armed", ()):
                    self.job.setdefault("results", {})[i] = data
            elif kind == "note":
                self._msg(str(data), "WARN")
            elif kind == "error":
                self._msg(str(data), "ERROR")
                if self.job is not None and i in self.job.get("cams", ()) and self._goes_on_without(i):
                    pass
                elif self.job is not None and i in self.job.get("cams", ()):
                    self.job["error"] = str(data)
                    self.job["armed"].add(i)  # its failure result counts
                    if not self.job.get("stop_requested"):
                        self.stop()  # one camera failed: end the run, files stay valid
                elif self.job is not None and i in self.job.get("shown", ()):
                    self.job["armed"].add(i)  # nothing of it is saved: the recording goes on without its image
        elif src.startswith("led"):
            name = self.cfg["leds"][int(src[3:])]["name"]
            self.led_answers[int(src[3:])] = (kind, data)
            if kind == "failed":
                self._msg(f"{name}: its current source could not be set: {data}. Set it by hand to TTL mode, or connect "
                          "it and press Connect all on the Devices page.", "ERROR")
            elif data:
                self._msg(f"{name}: {data}", "WARN" if "by hand" in data else "INFO")
        elif src == "board":
            self._board_heard = time.monotonic()
            if kind == "error" or kind == "run_done" and data.get("run") == self.run_id:  # a run that did not begin is only told as an error
                self._board_asked = 0.0
            if kind in ("running", "run_done", "progress") and data.get("run") != (self.job or {}).get("run"):
                return  # the end of an earlier run
            if kind == "open_failed":
                self.board_error = str(data)
                self._msg(f"The board did not open: {data}", "ERROR")
            elif kind == "opened":
                self.board_ok, self.board_error = True, ""
                self.board_label, self.board_clock = data["label"], data.get("clock", True)
                drivers.apply(self.cfg, data["device"])
                self._msg(f"Board: {data['label']}")
                self._open_leds()
            elif kind == "static":
                self.board_static = data
            elif kind == "run_done":
                if self.job is not None:
                    self.job["board_done"] = data
                if data.get("error"):
                    self._msg(f"Board stopped with an error: {data['error']}", "ERROR")
            elif kind == "progress":
                if self.job is not None:
                    self.job["exposures_seen"] = data.get("exposures")
            elif kind == "running":
                if self.job is not None:
                    self.job["waiting_board"] = False
                    self.job["running_since"] = time.time()
            elif kind == "error":
                self._msg(f"Board: {data}", "ERROR")
                if self.job is not None and self.job.get("waiting_board"):
                    # the board did not start the run: no trigger will come
                    self.job["error"] = str(data)
                    self.job["board_done"] = {"error": str(data), "ticks": 0, "total": None, "exposures": {}}
                    if not self.job.get("stop_requested"):
                        self.stop()
        elif src == "compression":
            self._msg(data["message"], "INFO" if data.get("ok", True) else "ERROR")
            if not data.get("ok", True):
                self._compression_failed.append(data["message"])

    def _goes_on_without(self, i: int) -> bool:
        """Camera i has failed. While another one records nothing else ends: neither its files, nor the triggers, lights and stimulation, nor what other
        programs record with the start signal. What the camera has saved until then is kept."""
        job = self.job
        if job["kind"] != "record" or not job.get("running_since") or job.get("stop_requested") or camera_timed(self.cfg):
            return False  # camera_timed: the lights follow the camera, so nothing is left to go on
        new = i not in job["failed"]
        job["failed"].add(i)
        rest = [c for c in job["cams"] if c not in job["failed"]]
        if rest and new:
            names = " and ".join(f"camera {c} ({self.cfg['cameras'][c]['suffix']})" for c in rest)
            self._msg(f"The recording goes on with {names}. Camera {i} saves nothing more; its frames until now are kept.", "ERROR")
        return bool(rest)

    def wait_ready(self, timeout_s: float = 60) -> None:
        t = time.time()
        while self.state == "starting":
            self.poll()
            if time.time() - t > timeout_s:
                raise TimeoutError("The cameras or the board did not start: " + "; ".join(self.messages[-3:]))
            time.sleep(0.05)

    def wait_idle(self, timeout_s: float | None = None) -> dict | None:
        t = time.time()
        while self.state not in ("idle",):
            self.poll()
            if timeout_s and time.time() - t > timeout_s:
                raise TimeoutError("Still running.")
            time.sleep(0.05)
        return self.last_result

    def latest_frame(self, i: int):
        got = self.previews[i].get(self._preview_seq[i])
        if got is None:
            return None
        self._preview_seq[i] = got[0]
        return got[1], got[2]

    # ------------------------------------------------------------------ planning
    def params(self) -> AcqParams:
        return AcqParams.from_config(self.cfg)

    NO_OPTO = ("Opto stimulation and galvo calibration are timed by the board's camera triggers. On this setup the camera runs "
               "at its own rate: they are not possible yet.")

    @property
    def camera_timed(self) -> bool:
        """The cameras run at their own rate, without triggers from the board."""
        return camera_timed(self.cfg)

    def plan(self, params: AcqParams | None = None) -> Schedule:
        sched = solve(replace(params or self.params(), board_clock=self.board_clock), self.sensor)
        if self.confocal is not None:
            self.confocal.tell(sched)
        errors, warnings = focus.problems(self.cfg, self.board_clock, [e["camera"] for e in sched.cameras])
        p = params or self.params()
        if divided := splitter.problem(self.cfg, (p.roi or full_roi(self.sensor)).as_list(), p.binning):
            errors.append(divided)
        sched.errors += errors
        sched.warnings += warnings
        return sched

    def roi_from_drawing(self, x0, y0, w, h, binning=None) -> Roi:
        if x0 >= self.sensor.width or y0 >= self.sensor.height:  # of the camera before, whose sensor was larger
            return full_roi(self.sensor)
        return snap_roi(x0, y0, w, h, self.sensor, binning or self.cfg["acquisition"]["binning"])

    def expand_opto(self, schedule: Schedule, duration_s: float | None):
        if not self.stim.uses("opto"):
            return opto_mod.PulseTable.empty(), []
        if self.camera_timed and self.opto_plan.events:
            return opto_mod.PulseTable.empty(), [self.NO_OPTO]
        lc = dict(self.cfg["laser"])
        if self.laser.connected:  # less than in the settings until the first checks of an untested laser are done: known before anything starts
            lc["max_power_mw"] = min(float(lc["max_power_mw"]), self.laser.max_mw)
            lc["why"] = self.laser.first_use.why("percent") if self.laser.first_use else ""
        return opto_mod.expand(self.opto_plan, self.calibration, schedule.sample_rate_hz, self.cfg["galvo"], lc,
                               duration_s=duration_s)

    def channel_list(self, sched: Schedule) -> list[dict]:
        """One entry per recorded channel: channel, camera, led, suffix, trigger and display slot.

        The display slot is the camera's own preview for its first channel; further channels of a
        multiplexed camera use the preview of a camera that is not recording.
        """
        cfg_ch = channels_from_config(self.cfg)
        out = []
        for e in sched.cameras:
            k = e.get("channel", e["camera"])
            c = cfg_ch[k] if k < len(cfg_ch) else None
            suffix = c["suffix"] if c and (c["camera"], c["led"]) == (e["camera"], e["led"]) \
                else self.cfg["cameras"][e["camera"]]["suffix"]
            out.append({"channel": k, "camera": e["camera"], "led": e["led"], "suffix": suffix,
                        "trigger": e["trigger"], "led_name": self.cfg["leds"][e["led"]]["name"]})
        used = {e["camera"] for e in out}
        free = [i for i in range(self.n_slots) if i not in used]
        taken = set()
        for e in out:
            if e["camera"] not in taken:
                e["slot"] = e["camera"]
                taken.add(e["camera"])
            else:
                e["slot"] = free.pop(0) if free else None
        return out

    def channels_by_camera(self, chans: list[dict]) -> dict:
        by = {}
        for e in chans:
            by.setdefault(e["camera"], []).append(e)
        return by

    def _job_common(self, params: AcqParams, sched: Schedule, gen) -> dict:
        roi = (params.roi or full_roi(self.sensor)).as_list()
        job = {"roi": roi, "binning": params.binning, "exposure_s": sched.exposure_s, "mode": "external",
               "fps": sched.fps, "planes": self._planes_shown(gen)}
        if gen.camera_waits:
            n = len(sched.cameras)  # all on one camera (timing._camera_timed_errors)
            least = gen.burst_ticks if gen.follows is not None else sched.exposure_ticks if self.leds_apart else -2
            job.update(mode="internal", camera_fps=sched.fps * n,
                       min_period_s=(least + 2) / sched.sample_rate_hz)
        return job

    def _planes_shown(self, gen) -> tuple | None:
        n = gen.focus.planes if gen.focus is not None else 1
        return (n, min(n, max(1, int(self.cfg["focus"]["shown"]))) - 1) if n > 1 else None

    def show_plane(self, number: int) -> None:
        """The plane of a volume that is on the screen, from 1. All of them are recorded."""
        self.cfg["focus"]["shown"] = int(number)
        if self.job and self.job.get("gen") is not None and (planes := self._planes_shown(self.job["gen"])):
            for c in [*self.job["cams"], *self.job.get("shown", [])]:
                self.cam_cmd[c].put(("plane", planes))

    def _generator(self, sched: Schedule, n_cycles: int | None, table=None, dark=False, **kw):
        """What the board plays. With a camera that runs at its own rate: a pattern for each of its exposures, or, for
        one LED that stays on and no exposure output, on the board's own clock until the camera has all its frames.
        dark: neither cameras nor LEDs, only the start trigger and the stimulation, on the board's own clock."""
        lines = OutputLines.from_config(self.cfg)
        kw["park_v"] = self.cfg["galvo"]["park_v"]
        if dark:
            lines = replace(lines, camera_trigger=[None] * len(lines.camera_trigger), led=[None] * len(lines.led), marker=None, active=None,
                            shutters={n: sh for n, sh in lines.shutters.items() if table is not None and len(table.laser_on) and "laser" in sh["covers"]})
            return Generator(sched, lines, n_cycles, table, **kw)
        if not self.camera_timed:
            return Generator(sched, lines, n_cycles, table, focus=focus.steps(self.cfg), **kw)
        cam = sched.cameras[0]["camera"]
        if self._follows(cam, n_cycles is not None):
            return ExposureClocked(sched, lines, n_cycles, cam, **kw)
        gen = Generator(sched, lines, None, until_stopped=n_cycles is not None, **kw)
        gen.camera_waits = True
        return gen

    def _follows(self, cam: int, recording: bool) -> bool:
        """The board plays a pattern for each exposure of this camera, which runs at its own rate."""
        if self.leds_apart and not board_simulated(self.cfg):
            return False
        return self.board_clock and bool(exposure_inputs(self.cfg)[cam])

    def _start_run(self, gen) -> None:
        """Cameras and board, in the right order. With triggers the cameras must be armed before the first one, otherwise a
        multiplexed camera would start on the wrong LED. A camera that runs at its own rate starts last."""
        self._wait_armed()
        if self.confocal is not None and (self.job["cams"] or self.job.get("shown")):
            try:
                self.confocal.open_light({e["led"] for e in gen.s.cameras})
            except RuntimeError as error:
                self.job["error"] = str(error)
                self.stop()
                raise
        if gen.camera_waits:
            period = self.job.get("period_s")
            if gen.follows is not None and period:
                gen.period_ticks = period * gen.s.sample_rate_hz
            if self.led_link is not None and (self.job["cams"] or self.job.get("shown")):
                self._arm_leds(gen.s, period)
        self._run_board(gen)
        if gen.camera_waits:
            self._wait_for(lambda job: not job["waiting_board"], "The board did not get ready.")
            for c in [*self.job["cams"], *self.job.get("shown", [])]:
                self.cam_cmd[c].put(("go",))

    def _arm_leds(self, sched, period) -> None:
        """The Listener gets the LEDs ready. The camera, which would start them, waits."""
        rate = sched.sample_rate_hz
        shots = sorted(sched.cameras, key=lambda c: c["trigger"])
        parts = sched.led_windows[shots[0]["led"]]  # the same in every frame; in two parts if it goes on into the next cycle
        width, on = sum(b - a for a, b in parts), sum(b - a for a, b in parts) >= sched.cycle_ticks
        delay = (parts[-1][0] - shots[0]["trigger"]) % sched.cycle_ticks
        light = ledswitch.Light(tuple(self.cfg["leds"][c["led"]]["name"] for c in shots), float(period or sched.cycle_s / len(shots)),
                                0.0 if on else delay / rate, 0.0 if on else width / rate)
        try:
            self.led_link.ask(light)
            self._wait_for(lambda job: self.led_link.armed(), "The Aux computer did not get the LEDs ready.")
        except Exception as error:
            if self.job is not None and not self.job.get("stop_requested"):
                self.job["error"] = str(error)
                self.stop()
            raise

    def _watch_leds(self, job) -> None:
        """What the Listener says about the LEDs of this run is told once. It stops nothing: the frames are there, and the light may be right."""
        if self.led_link is None or job.get("stop_requested") or not job.get("running_since"):
            return
        found = ledswitch.problems(self.led_link.report())
        if lost := self.led_link.lost():
            found.append(lost)
        kinds = {k for k in ("wrong", "unseen", "extra", "blind") if self.led_link.report().get(k)} | ({"lost"} if lost else set())
        if kinds - job.setdefault("leds_told", set()):  # once for each kind, not again for every exposure
            job["leds_told"] |= kinds
            self._msg(f"LEDs: {'; '.join(found)}.", "ERROR")
        if lost:
            job["leds_lost"] = lost

    def _power_analog(self):
        lc = self.cfg["laser"]
        if self.has_opto and lc.get("power_control") == "analog":
            return {"v_per_mw": float(lc.get("analog_v_per_mw") or 5.0 / max(1e-9, float(lc["max_power_mw"])))}
        return None

    # ------------------------------------------------------------------ actions
    def _require_idle(self):
        if self.state != "idle":
            raise RuntimeError(f"Busy ({self.state}). Stop first.")

    def _require_light(self):
        """Before anything shines or is recorded. Switching off is never refused."""
        if why := self.other_light():
            raise RuntimeError(why)

    @property
    def light_in_use(self) -> str:
        """What this engine does now that needs the optical path for itself, or an empty text."""
        if self.state not in ("idle", "starting"):
            return self.state
        static = self.board_static or {}
        if any(static.get("leds", ())) or static.get("laser") or time.monotonic() - self._shone < lightpath.ANSWER_S:
            return "a light is switched on by hand"
        return ""

    def _run_board(self, gen) -> None:
        self.run_id += 1
        self.job["run"] = self.run_id
        self.board_cmd.put(("run", gen, self.run_id))
        self._board_asked = time.monotonic()

    def _laser_off(self) -> None:
        """Emission off. The light itself is already off by the board's TTL line; a laser that does not
        answer is told all the same."""
        if self.confocal is not None:
            self.confocal.close_light()
        try:
            self.laser.set_emission(False)
        except Exception as error:
            self._msg(f"The laser did not confirm that its emission is off: {error}. Its TTL line is low; "
                      "check the laser.", "ERROR")

    def _laser_on(self, power_mw: float | None, first_s: float | None = None) -> None:
        """Power (refused above the maximum) and emission; the light waits for the TTL line. With first_s, when the first pulse comes: waits for a laser
        that would not be ready for it."""
        try:
            if power_mw is not None:
                self.laser.set_power(power_mw)
            self.laser.set_emission(True)
            if first_s is not None:
                self.laser.wait_for_light(first_s)
        except Exception:
            self._laser_off()
            raise

    def tests_off(self) -> None:
        """Everything switched by hand goes off, except manual shutters."""
        st = self.board_static or {}
        if any(st.get("leds", ())) or st.get("laser") or st.get("waves") or any((st.get("tests") or {}).values()) \
                or self.laser.status()["emission"]:
            self.make_safe()

    def start_live(self, params: AcqParams | None = None) -> Schedule:
        """Live view with the real timing (board triggers, LEDs) but nothing saved."""
        self._require_idle()
        self._require_light()
        params = params or self.params()
        sched = self.plan(params)
        if not sched.ok:
            raise ValueError("\n".join(sched.errors))
        self._require_devices({e["camera"] for e in sched.cameras})
        if self.confocal is not None:
            self.confocal.require({e["led"] for e in sched.cameras})
        gen = self._generator(sched, None, active_signal=bool(self.cfg["board"].get("acquisition_active_in_live")))
        common = self._job_common(params, sched, gen)
        chans = self.channel_list(sched)
        if any(e["slot"] is None for e in chans):
            raise ValueError("Not enough display slots for these channels.")
        by_cam = self.channels_by_camera(chans)
        self.tests_off()
        self._check_leds(chans)
        self.channels = chans
        self.cam_progress = [{} for _ in range(self.n_cams)]
        self.job = {"kind": "live", "cams": list(by_cam), "schedule": sched, "channels": chans, "armed": set(),
                    "gen": gen, "waiting_board": True}
        for c, es in by_cam.items():
            job = dict(common)
            job["n_outputs"] = len(es)
            job["preview_names"] = [self.previews[e["slot"]].name for e in es]
            self.cam_cmd[c].put(("start", job))
        self.state = "live"
        self._start_run(gen)
        return sched

    def start_recording(self, params: AcqParams | None = None, duration_s: float | None = None,
                        notes: str = "", stack: int | None = None) -> dict:
        """stack: the stack ID that the program which leads this recording has taken."""
        self._require_idle()
        self._require_light()
        params = params or self.params()
        duration_s = float(duration_s if duration_s is not None else self.cfg["acquisition"]["duration_s"])
        sched = self.plan(params)
        if not sched.ok:
            raise ValueError("\n".join(sched.errors))
        # with no channel ticked nothing is saved, and without the live view no camera is triggered and no LED is on; everything else goes on
        dark = {e["suffix"] for e in self.channel_list(sched)} <= self.unsaved and not self.cfg["display"].get("live_during_recording", True)
        self._require_devices(() if dark else {e["camera"] for e in sched.cameras})
        if self.confocal is not None and not dark:
            self.confocal.require({e["led"] for e in sched.cameras})
        n_cycles, planes = int(round(duration_s * sched.fps)), 1 if dark or (steps := focus.steps(self.cfg)) is None else steps.planes
        n_cycles -= n_cycles % planes  # whole volumes
        if n_cycles < 1:
            raise ValueError("The recording is shorter than one frame." if planes == 1 else f"The recording is shorter than one volume of {planes} planes.")
        table, errors = self.expand_opto(sched, duration_s)
        if errors:
            raise ValueError("Stimulation plan:\n" + "\n".join(errors))
        if len(table.laser_on) and not self.laser.connected:
            raise RuntimeError("The stimulation plan needs the laser, but it is not connected.")
        if len(table.laser_on) and self.cfg["acquisition"].get("blank_laser_during_led") \
                and sched.dark_ticks < 0.01 * sched.cycle_ticks:
            raise ValueError("The laser is set to be off while an LED is on (blank_laser_during_led), but in this "
                             "mode an LED is always on: no laser pulse would come out.")
        stim = self.stim.for_recording(n_cycles * sched.cycle_ticks / sched.sample_rate_hz)
        chans = self.channel_list(sched)
        suffixes = [e["suffix"] for e in chans]
        if len(set(suffixes)) < len(suffixes):
            raise ValueError(f"Two channels would write the same file suffix ({', '.join(suffixes)}). "
                             "Give each LED its own 'suffix' in the rig file.")
        if any(e["slot"] is None for e in chans):
            raise ValueError("Not enough display slots for these channels.")
        saved = [e for e in chans if e["suffix"] not in self.unsaved]
        # the timing is the same whatever is saved: every camera and LED of the plan runs
        by_cam, all_by_cam = self.channels_by_camera(saved), {} if dark else self.channels_by_camera(chans)
        cams = list(by_cam)
        roi = (params.roi or full_roi(self.sensor))
        frame_bytes = (roi.width // params.binning) * (roi.height // params.binning) * 2 + 4
        needs = []
        if saved:
            check_save_folder(self.cfg)
            needs.append((resolve_path(self.cfg, self.cfg["save_folder"]), 0))
        needs += [(camera_folder(self.cfg, e["camera"]), frame_bytes * n_cycles) for e in saved]
        needs += self.other_needs()
        err = check_disks(needs, float(self.cfg["min_free_disk_gb"]), also=[records_folder(self.cfg)], meanwhile=self.meanwhile)
        if err:
            raise RuntimeError(err)

        OutputLines.from_config(self.cfg)  # line assignments are checked before anything is switched
        if not dark:
            self._check_leds(chans)
        led = stackid.Led.of(stack, self.read_leader, self._msg, self.meanwhile)
        minutes = led.minutes if led else file_minutes(self.cfg)
        per_file = int(round(minutes * 60 * sched.fps)) if saved else 0
        if per_file > 0:  # a file begins with the first plane
            per_file = max(planes, per_file - per_file % planes)
        per_file = min(n_cycles, per_file) if per_file > 0 else n_cycles
        given = stack is not None
        stack, names = stackid.in_time(lambda: self._new_files(self.cfg, chans, stack), meanwhile=self.meanwhile)
        self.told = led is not None or self._tell_auxiliary(self.cfg, names["base"], [stack], minutes if per_file < n_cycles else 0.0, self.meanwhile)
        gen = self._generator(sched, n_cycles, table, dark=dark,
                              blank_laser_during_led=bool(self.cfg["acquisition"].get("blank_laser_during_led")),
                              power_analog=self._power_analog(), active_signal=True, recording_signal=True,
                              cycles_per_file=per_file,
                              file_gap_s=float(self.cfg["board"].get("recording_trigger_gap_ms", 10)) * 1e-3)
        common = self._job_common(params, sched, gen)
        wired = exposure_inputs(self.cfg) if self.board_clock else [""] * self.n_cams
        if self.leds_apart:  # the frames go to their channels by the rule of the Listener's board
            wired = ["by count"] * self.n_cams
        gen.exposure_log = () if self.leds_apart else tuple(c for c in by_cam if wired[c])
        gen.stim = tuple((line_bit(p.line), p.on, p.off) for p in stim)
        self.before_start()  # nothing is left that could be refused
        self.tests_off()
        run = {"kind": "record", "cams": cams, "armed": set(), "names": names, "stack": stack, "gen": gen,
               "channels": saved, "all_channels": chans, "shown": [c for c in all_by_cam if c not in by_cam],
               "cfg": copy.deepcopy({k: v for k, v in self.cfg.items() if k != "_pending"}),
               "schedule": sched, "params": params, "table": table, "stim": stim, "n_frames": n_cycles, "notes": notes,
               "duration_s": duration_s, "t_start": time.time(), "waiting_board": True,
               "frame_bytes": frame_bytes,
               "session": dict(self.session), "brain": self.brain.record(),
               "led_sources": {self.cfg["leds"][j]["name"]: s.status() for j, s in self.led_sources.items()},
               "confocal": self.confocal.at_start(sched) if self.confocal is not None else None,
               "per_file": per_file, "file_min": minutes, "led": led, "given": given, "n_files": -(-n_cycles // per_file), "parts": [], "reserve": None,
               "saved_later": SavedLater(lambda part: self._save_part(run, part), lambda text: self._msg(text, "WARN")),
               "writing": threading.Lock(), "failed": set(),  # cameras that gave up while the others went on
               # n_files gets smaller if a file goes on because there is no stack ID. numbers: the stack ID for each time that the start signal rises
               "units": 0, "numbers": [], "wanted": None, "telling": threading.Lock()}
        part = self._add_part(run, stack, names)
        specs = self._part_specs(run, part)
        if len(table.laser_on):  # nothing is left that could go wrong before the start: only now the laser may emit
            self._laser_on(table.powers_used[0] if table.powers_used and self._power_analog() is None else None,
                           float(table.laser_on[0]) / sched.sample_rate_hz)
        self.channels, self.job = chans, run
        self._no_reading_until = 0.0
        self.cam_progress = [{} for _ in range(self.n_cams)]
        for c, es in all_by_cam.items():
            job = dict(common)
            job["n_outputs"] = len(es)
            job["preview_names"] = [self.previews[e["slot"]].name for e in es]
            job["preview"] = bool(self.cfg["display"].get("live_during_recording", True))
            job["preview_hz"] = float(np.clip(float(self.cfg["display"].get("live_rate_hz", 10)), 0.5, 30))
            job["preview_limit"] = self.live_limit
            if c in by_cam:  # otherwise only shown, as in the live view, until the recording ends
                job["exposure_log"] = wired[c] if self.leds_apart else bool(wired[c])
                # ExpTime in the .wii is the LED light every row integrates (the exposure setting)
                job["wii_exposure_s"] = sched.light_s
                job["record"] = {"part": specs[c], "frames_per_file": per_file, "n_frames": n_cycles * len(es),
                                 "frames_per_channel": n_cycles, "saved": [k for k, e in enumerate(es) if e in by_cam[c]],
                                 "done_marker": self.compresses}
            self.cam_cmd[c].put(("start", job))
        self.state = "recording"
        self._start_run(gen)
        self._write_planned(self.job, part)
        if self.compresses:
            self._start_compressors(self.job, [e["channel"] for e in saved])
        self._sign_in(self.job, part)
        files = f", in {self.job['n_files']} files" if self.job["n_files"] > 1 else ""
        off = [e["suffix"] for e in chans if e not in saved]
        if saved:
            self._msg(f"Recording {names['base']}: {n_cycles} frames per channel ({', '.join(e['suffix'] for e in saved)}), "
                      f"{duration_s:.1f} s{files}, {sched.mode}" + (f". Not saved: {', '.join(off)}" if off else ""))
        else:
            self._msg(f"{names['base']}: {duration_s:.1f} s without images" + (", cameras and LEDs off" if dark else ", shown but not saved"))
        return {"stack": stack, "names": {k: str(v) for k, v in names.items()}, "frames": n_cycles,
                "files": self.job["n_files"]}

    # ---------------- files of a recording: cameras and board run on, the writers change files
    @property
    def file_bytes_per_s(self) -> float:
        """How fast the file of one channel grows, with the present settings."""
        params = self.params()
        roi = params.roi or full_roi(self.sensor)
        return self.plan(params).fps * ((roi.width // params.binning) * (roi.height // params.binning) * 2 + 4)

    def still_needs(self) -> list[tuple]:
        """(folder, bytes) that the running recording will still write, per channel."""
        job = self.job
        if self.state != "recording" or not job:
            return []
        has_room = sum(p["frames"] for p in job["parts"]) if takes_all_room(job["cfg"]) else 0
        return [(camera_folder(job["cfg"], e["camera"]), job["frame_bytes"]
                 * max(0, job["n_frames"] - max(has_room, int(self.cam_progress[e["camera"]].get("written", 0)))))
                for e in job["channels"]]

    READING_MAX_WAITING = 4  # frames waiting in a camera or for the disk: playback pauses
    READING_HOLD_S = 10.0

    def _new_files(self, cfg, chans, given: int | None = None) -> tuple[int, dict]:
        """The next stack ID and the file names for it. A number whose files already exist (test numbers in a
        folder that has some) is passed over: recorded data is never written over. given: the one that another program has taken."""
        info = {"setup": rig_name(cfg), "experimenter": self.session.get("experimenter", ""), "mouse": self.session.get("subject_id", "")}
        raw_ending(cfg, ".wid")  # one that cannot be used is refused before a number is taken
        while True:
            stack = given if given is not None else stackid.take_next(cfg, self.test_numbers, info)
            names = self._file_names(cfg, stack, chans)
            movies = [names[f"wid{i}"] for i in range(len(chans))]
            if not any(p.exists() for m in movies for p in (m, m.with_suffix(".h5"), m.with_suffix(".wii"))) and not names["json"].exists() \
                    and (given is not None or not any(names["records"].glob(f"{names['base']}_*"))):  # those of the other program are there
                names["folder"].mkdir(parents=True, exist_ok=True)
                names["records"].mkdir(parents=True, exist_ok=True)
                return stack, names
            if given is not None:
                raise RuntimeError(f"There are files of {names['base']} already.")
            self._msg(f"{names['base']} already exists: this stack ID is not used again.", "WARN")

    def _file_names(self, cfg, stack, chans) -> dict:
        return recording_names(cfg, stack, [e["suffix"] for e in chans], [e["camera"] for e in chans])

    @property
    def test_numbers(self) -> bool:
        """Not the lab's stack IDs: simulated devices, or no folder is entered yet."""
        return self.simulated or not self.cfg["stack_id_folder"]

    @property
    def simulated(self) -> bool:
        return any(drivers.is_simulated(self.cfg, k) for k in ("camera", "board"))

    def check_stack_ids(self) -> None:
        """Raises if the folder with the stack IDs cannot be reached."""
        if not self.test_numbers:
            folder = resolve_path(self.cfg, self.cfg["stack_id_folder"])
            if not stackid.in_time(folder.is_dir, meanwhile=self.meanwhile):
                raise RuntimeError(f"The folder with the stack IDs cannot be reached: {folder}{help_for(folder)}")

    def _follower_file(self, cfg) -> Path:
        """Where those who record along read the stack ID."""
        if self.simulated:  # an auxiliary program on a real setup must not see it
            return records_folder(cfg) / f"{Path(cfg['current_stack_id_file']).stem}_test.json"
        return resolve_path(cfg, cfg["current_stack_id_file"])

    @property
    def not_found(self) -> str:
        """Why the device that takes the data does not answer. Empty: it does, or it is not known yet."""
        if self.state == "starting" or any(self.cam_info[i] for i in self.installed):
            return ""
        return next((self.cam_error[i] for i in self.installed if self.cam_error.get(i)), "")

    def read_leader(self) -> dict | None:
        """What a program that records along reads, see stackid.read_current."""
        file = self._follower_file(self.cfg)
        if self.simulated and not file.parent.is_dir():
            return None  # made with the first recording; on a real setup a missing folder is a file server that cannot be reached
        return stackid.read_current(file)

    def _tell_auxiliary(self, cfg, recording, stack_ids, file_min: float, meanwhile=None) -> bool:
        file = self._follower_file(cfg)
        try:
            stackid.in_time(lambda: stackid.write_current(file, recording, rig_name(cfg), stack_ids, file_min),
                            what=f"The folder {file.parent}", meanwhile=meanwhile)
        except (OSError, RuntimeError) as error:  # the recording does not depend on it
            self._msg(f"The stack ID could not be written for the auxiliary program: {error}", "WARN")
            return False
        return True

    def _add_part(self, job, stack, names) -> dict:
        i, first = len(job["parts"]), job["units"] * job["per_file"]
        part = {"index": i, "unit": job["units"], "stack": stack, "names": names, "first": first, "results": {},
                "frames": min(job["per_file"], job["n_frames"] - first), "started": i == 0,
                "saved": False}
        job["parts"].append(part)
        job["units"] += 1
        job["numbers"].append(stack)
        return part

    def _part_specs(self, job, part) -> dict:
        """For each camera: its output files of this part, with what goes into the .wii."""
        sched, params, names = job["schedule"], job["params"], part["names"]
        rate = sched.sample_rate_hz
        out = {}
        for c, es in self.channels_by_camera(job["channels"]).items():
            outputs = []
            for e in es:
                k = e["channel"]
                extra = {
                    "Mode": sched.mode, "Channel_mode": job["cfg"]["acquisition"].get("channel_mode", "separate"),
                    "Channel": e["suffix"],
                    "Binning": params.binning, "Exposure_ms": f"{sched.lit_ticks.get(k, 0) / rate * 1e3:.4f}",
                    "Camera_exposure_ms": f"{sched.exposure_s * 1e3:.4f}",
                    "Illumination": sched.illumination or sched.mode,
                    "Readout_ms": f"{sched.readout_s * 1e3:.4f}", "LED": e["led_name"],
                    "LED_lit_ms": f"{sched.lit_ticks.get(k, 0) / rate * 1e3:.4f}",
                    "Trigger_offset_ms": f"{e['trigger'] / rate * 1e3:.4f}",
                    "Camera_index": c, "Camera": (self.cam_info[c] or {}).get("model", ""),
                    "Multiplexed_with": ";".join(x["suffix"] for x in job["all_channels"] if x["camera"] == c and x is not e),
                    "Frames_planned": part["frames"], "StackID": part["stack"],
                    "Acquisition_active_line": job["cfg"]["board"].get("acquisition_active_line", ""),
                    "Recording_trigger_line": job["cfg"]["board"].get("recording_trigger_line", ""),
                }
                if (bits := pixel_bits(job["cfg"])) != 16:  # only then, so that the usual files stay as they were
                    extra["Bits_per_pixel"] = bits
                if modes := unusual_modes(job["cfg"]):
                    extra["Camera_modes"] = "; ".join(f"{what}: {mode}" for what, mode in modes.items())
                if job["confocal"]:
                    extra.update(self.confocal.for_wii(job["confocal"]))
                if (steps := job["gen"].focus) is not None and steps.moves:
                    extra.update(Focus_planes=steps.planes, Focus_um=";".join(f"{u:g}" for u in steps.um), Focus_V=";".join(f"{v:.4f}" for v in steps.volts),
                                 Focus_settle_ms=f"{steps.settle_s * 1e3:g}")
                extra.update(splitter.for_wii(job["cfg"]))
                if channel_light.applies(job["cfg"]):
                    extra.update({k.capitalize(): v for k, v in channel_light.for_file(job["cfg"], e["suffix"]).items()})
                if job["n_files"] > 1:
                    extra.update(File_of_recording=f"{part['index'] + 1} of {job['n_files']}",
                                 First_StackID=job["parts"][0]["stack"], First_frame_in_recording=part["first"])
                if job["cfg"].get("raw_ending") and names[f"wid{k}"].suffix != ".nwb" and (own := said(names[f"wid{k}"].suffix, ".wid")):
                    extra["Raw_ending"] = own
                outputs.append({"wid": str(names[f"wid{k}"]), "wii": str(names[f"wii{k}"]),
                                "frames_csv": str(names[f"frames{k}"]), "wii_extra": extra, **self._details_spec(job, part, e)})
            out[c] = {"index": part["index"], "unit": part["unit"], "first": part["first"], "outputs": outputs,
                      "lost_file": str(resolve_path(self.cfg, self.cfg["lost_frames_folder"]) / f"{names['base']}_camera{c}.txt")}
        return out

    def _details_spec(self, job, part, e) -> dict:
        """What the camera process needs for the table of each frame (../framelog.py): times in ticks from the first trigger of this file."""
        if not job["cfg"]["storage"]["frame_details"]:
            return {}
        sched = job["schedule"]
        start, timed = part["first"] * sched.cycle_ticks, not job["gen"].camera_waits
        pulses = {"opto": [(on - start, off - start) for on, off, *_ in job["table"].log], **{p.module: [(a - start, b - start) for a, b in zip(p.on, p.off)] for p in job["stim"]}}
        return {"details": {"path": str(part["names"][f"details{e['channel']}"]), "rate": sched.sample_rate_hz, "cycle": sched.cycle_ticks,
                            "trigger": e["trigger"], "exposure": round(sched.exposure_s * sched.sample_rate_hz),
                            "full": top_count(job["cfg"]),
                            "pulses": {k: v for k, v in pulses.items() if v} if timed else {}}}

    LATE_S = 1.0  # so long the frames wait in memory for a stack ID; then the recording goes on in the same file

    def _next_file(self, job) -> None:
        """Get the stack ID of the next file early (60 s, or half a file), in a thread: the file server may be slow.
        A failure is tried again. If there is none when the file is needed, the recording goes on in the present one
        until the next change: it never ends because of a stack ID."""
        at = job["units"] * job["per_file"]  # the frame with which the next file would begin
        if at >= job["n_frames"]:
            return
        r, stopping, wanted = job["reserve"], job.get("stop_requested"), job["wanted"]
        if r and "files" in r and not stopping:
            job["reserve"] = job["wanted"] = None
            part = self._add_part(job, *r["files"])
            self._tell_numbers(job, r["leads"])
            for c, spec in self._part_specs(job, part).items():
                if c not in job["failed"]:
                    self.cam_cmd[c].put(("part", spec))
            return
        if wanted and (stopping or time.time() - wanted > self.LATE_S):
            self._stay_in_file(job)
            return
        if stopping or r is not None and not (r.get("error") and time.time() > r["retry"]):
            return
        seen = max((self.cam_progress[c].get("received", 0) / len(es)
                    for c, es in self.channels_by_camera(job["all_channels"]).items() if c in job["cams"]), default=0)
        if r is None and seen < at - min(60 * job["schedule"].fps, job["per_file"] / 2):
            return
        told, led = bool(r), job["led"]
        r = job["reserve"] = {}

        def get():
            try:
                number = None
                if led and not told:  # that of the main program, if it comes in time
                    number = led.number(len(job["parts"]), min(60, 30 * job["file_min"]) / 2,
                                        lambda: job.get("stop_requested") or job["reserve"] is not r)
                files = self._new_files(job["cfg"], job["all_channels"], number)
                r["leads"] = not led or number is None
                r["files"] = files
            except Exception as error:
                r["retry"] = time.time() + 1
                r["error"] = str(error)
                if not told:
                    self._msg(f"No stack ID for the next file yet: {error}", "WARN")
        threading.Thread(target=get, name="next stack ID", daemon=True).start()

    def _stay_in_file(self, job) -> None:
        """There is no stack ID for the next file: the present one gets its frames too."""
        part, at = job["parts"][-1], job["units"] * job["per_file"]
        part["frames"] += min(job["per_file"], job["n_frames"] - at)
        unit, job["wanted"] = job["units"], None
        job["units"] += 1
        job["n_files"] -= 1
        job["numbers"].append(part["stack"])  # the start signal has its short drop all the same
        for c, spec in self._part_specs(job, part).items():
            if c not in job["failed"]:
                self.cam_cmd[c].put(("part", {"index": part["index"], "unit": unit, "goes_on": True, "outputs": spec["outputs"]}))
        if job.get("stop_requested"):
            return
        self._msg(f"There is no stack ID for the next file. The recording goes on in {part['names']['base']}.", "WARN")
        led = job["led"]
        if led:  # what comes now is the number of a file of the main program that runs already
            job["reserve"] = None
            threading.Thread(target=led.stayed, args=(len(job["parts"]),), name="stack IDs of the main program", daemon=True).start()
        else:
            self._tell_numbers(job)

    def _tell_numbers(self, job, leads=True) -> None:
        """The stack IDs so far, for those who record along. In a thread: the file server may be slow."""
        def tell():
            with job["telling"]:
                try:
                    if self.job is job and leads and (job["led"] is None or job["led"].may_tell()):
                        self._tell_auxiliary(job["cfg"], job["parts"][0]["names"]["base"], list(job["numbers"]), job["file_min"])
                except (OSError, RuntimeError) as error:
                    self._msg(f"The stack ID could not be written for the auxiliary program: {error}", "WARN")
        threading.Thread(target=tell, name="tell the stack IDs", daemon=True).start()

    def _part_wanted(self, job, cam, data) -> None:
        """A camera waits to hear how it goes on. Not of interest if that was sent meanwhile."""
        if data["unit"] == job["units"] and not job["wanted"]:
            job["wanted"] = time.time()

    def _part_kept(self, job, cam, data) -> None:
        """A camera has heard nothing for too long and goes on in its file."""
        last = job["parts"][-1]
        if data["unit"] == job["units"] - 1 and last["unit"] == data["unit"] and not last["started"] and len(job["cams"]) == 1:
            job["parts"].pop()  # the next file was announced too late
            job["numbers"].pop()
            job["units"] -= 1
            self._msg(f"Stack ID {last['stack']} was taken for a next file that was not needed.")
        if data["unit"] == job["units"]:
            self._stay_in_file(job)

    def _part_started(self, job, cam, data) -> None:
        part = job["parts"][data["index"]]
        if part["index"] and not part["started"]:
            part["started"] = True
            job["names"], job["stack"] = part["names"], part["stack"]
            self._write_planned(job, part)
            self._sign_in(job, part)
            self._msg(f"Recording goes on in {part['names']['base']} (file {part['index'] + 1} of {job['n_files']})")
            for k, q in (job.get("compress") or {}).items():
                if not any(e["channel"] == k and e["camera"] in job["failed"] for e in job["channels"]):
                    q.put(str(part["names"][f"wid{k}"]))

    def _sign_in(self, job, part) -> None:
        self.notes.sign_in(job["cfg"], part["stack"], part["names"]["base"], self.test_numbers, role="listener" if job["given"] else "main",
                           file=part["index"] + 1, first_stack_id=job["parts"][0]["stack"])

    def _part_checked(self, job, cam, data) -> None:
        """A camera has gone on to the next file: is the last one good enough to continue?"""
        limit = float(job["cfg"]["storage"].get("max_lost_percent", 1.0))
        part = job["parts"][data["index"]]
        lost = 100 * data["lost"] / (part["frames"] * len(self.channels_by_camera(job["channels"])[cam]))
        if lost > limit:
            self._end_after(job, part, f"camera {cam} lost {data['lost']} frames ({lost:.2g} %, limit {limit:g} %)")

    def _part_done(self, job, cam, data) -> None:
        part = job["parts"][data["index"]]
        part["results"][cam] = data
        if data.get("write_error") and not self._goes_on_without(cam):
            self._end_after(job, part, f"write error: {data['write_error']}")
        by_cam = self.channels_by_camera(job["channels"])
        # complete files are ready at once; what ends with the recording is saved in _finish_recording
        gone = job["failed"] & set(job.get("results", ()))  # they have said all that they will say
        if part["index"] < job["n_files"] - 1 and set(part["results"]) | gone >= set(job["cams"]) and all(
                r["written_per_channel"] == [part["frames"]] * len(by_cam[c]) for c, r in part["results"].items() if c not in gone):
            job["saved_later"].add(part, (part["names"]["records"], part["names"]["folder"]))

    def _end_after(self, job, part, why: str) -> None:
        if job.get("stop_requested") or part["index"] >= job["n_files"] - 1:
            return  # it has ended anyway; the problem is named with the results
        job["ended"] = f"Recording stopped after {part['names']['base']}: {why}"
        self._msg(job["ended"], "ERROR")
        self.stop()

    def finished_files(self) -> list[dict]:
        """Finished files of the running recording, newest first, as find_recordings() lists them."""
        job = self.job
        if job is None or job["kind"] != "record":
            return []
        out = []
        for part in reversed(job["parts"]):
            if part["saved"]:
                n = part["names"]
                out.append({"base": n["base"], "folder": str(n["folder"]), "modified": part["saved"],
                            "meta": str(n["json"]),
                            "channels": {e["suffix"]: str(n[f"wid{e['channel']}"]) for e in self._in_part(job, part)}})
        return out

    def _playback_waits(self) -> bool:
        """True while nothing may be read for playback."""
        if self.state != "recording":
            return self.state == "calibrating"
        job, now = self.job, time.time()
        if job is None or job.get("stop_requested") or now < self._no_reading_until \
                or not any(p["saved"] for p in job["parts"]):
            return True
        return any(now - self.cam_progress[c].get("time", 0) > 1 for c in job["cams"] if c not in job["failed"])

    def _wait_armed(self) -> None:
        self._wait_for(lambda job: job["armed"] >= {*job["cams"], *job.get("shown", ())}, "The cameras did not get ready.")

    def _wait_for(self, ready, problem: str, timeout_s=20) -> None:
        t = time.time()
        while True:
            try:
                src, kind, data = self.status_q.get(timeout=0.1)
            except queue.Empty:
                src = kind = None
            if src is not None:
                if kind == "armed" and src.startswith("cam"):
                    self.job["armed"].add(int(src[3:]))
                    self.job["period_s"] = (data or {}).get("period_s")
                else:
                    self._handle(src, kind, data)
            job = self.job
            if job is None:  # stopped by an error while waiting (live view)
                raise RuntimeError(self.messages[-1] if self.messages else "Stopped.")
            if job.get("error"):
                if not job.get("stop_requested"):
                    self.stop()
                raise RuntimeError(job["error"])
            if ready(job):
                return
            if time.time() - t > timeout_s:
                job["error"] = problem
                self.stop()
                raise TimeoutError(problem)

    @property
    def compresses(self) -> bool:
        """A compressed copy is made while recording. Only of .wid files."""
        return bool(self.cfg["storage"]["online_compression"]) and not self.cfg["storage"].get("record_nwb")

    def _start_compressors(self, job, channels):
        """One low-priority process per channel; it gets the files of the recording one after the other."""
        from .compression import online_queue
        st = self.cfg["storage"]
        job["compress"] = {}
        for c in channels:
            q = job["compress"][c] = self.ctx.Queue()
            p = self.ctx.Process(target=online_queue, daemon=False, name=f"pyris-compress{c}",
                                 args=(q, st["codec"], int(st["level"]), bool(st["delete_raw_after_verify"]),
                                       self.status_q, self._disk_hold))
            p.start()
            q.put(str(job["names"][f"wid{c}"]))
            self.compressors.append(p)
            self._compress_queues.append(q)

    def stop(self) -> None:
        """Stop live view, a recording or a calibration. Files stay valid."""
        self.board_cmd.put(("stop",))
        if self.job is not None:
            for c in [*self.job.get("cams", []), *self.job.get("shown", [])]:
                self.cam_cmd[c].put(("stop",))
            self.job["stop_requested"] = time.time()
        if self.led_link is not None:
            self.led_link.off()
        if self.state == "live":
            self.job = None
            self.state = "idle"
        self._laser_off()

    def _check_job(self) -> None:
        job = self.job
        if job is None:
            return
        results = job.setdefault("results", {})
        if not job.get("board_done") and not job.get("stop_requested") and not self.board_proc.is_alive():
            job["error"] = "the board process ended"
            job["board_done"] = {"error": job["error"], "ticks": 0, "total": None, "exposures": {}}
            self._board_ended()
            self.stop()
        elif job["kind"] == "live" and job.get("board_done"):
            self.stop()  # the board has stopped by itself (error): no more frames
        elif self.camera_timed and (job.get("board_done") or {}).get("error") and not job.get("stop_requested"):
            self.stop()  # the camera would go on in the dark
        for c in job.get("cams", []):
            if c not in results and not self.cam_proc[c].is_alive():
                results[c] = {"error": "the camera process ended", "received": 0, "written": 0, "spots": []}
                self.cam_info[c], self.cam_error[c] = None, "its process ended"
                self._msg(f"Camera {c}: its process ended unexpectedly. Connect all on the Devices page starts it again.", "ERROR")
                if not job.get("stop_requested") and not self._goes_on_without(c):
                    self.stop()
        job = self.job
        if job is None:
            return
        self._check_frames_come(job)
        self._watch_leds(job)
        if job["kind"] == "record" and not job["cams"] and not job.get("board_done") and not job.get("stop_requested"):
            # no camera says when it is over: the board does, or the clock where the board plays until it is stopped
            timed = job["gen"].total_ticks is None
            if job.get("running_since") and not job.get("board_told") and \
                    time.time() - job["running_since"] > job["duration_s"] * (1 if timed else 1.05) + (0 if timed else 10):
                job["board_told"] = True
                self.board_cmd.put(("stop",))
            return
        if job["kind"] == "pulse":
            if job.get("board_done"):
                self.job, self.state = None, "idle"
                self._laser_off()
            return
        if job.get("stop_requested"):
            # a camera that does not answer Stop must not block the program; one that still writes frames to the
            # disk says so all the time
            for c in job.get("cams", []):
                if c not in results and time.time() - max(job["stop_requested"],
                                                          self.cam_progress[c].get("time", 0)) > 15:
                    results[c] = {"error": "the camera did not answer Stop", "received": 0, "written": 0, "spots": []}
                    self._msg(f"Camera {c} did not answer Stop.", "ERROR")
        if job["kind"] == "record":
            self._next_file(job)
            if job.get("board_done") and set(results) < set(job["cams"]):
                # All triggers were sent. A camera that stops receiving frames for 3 s
                # will not get more: finish it (its file is complete up to there).
                now = time.time()
                seen = job.setdefault("seen", {})
                for c in job["cams"]:
                    if c in results:
                        continue
                    got = self.cam_progress[c].get("received", 0)
                    if seen.get(c, (None, 0))[0] != got:
                        seen[c] = (got, now)
                    elif now - seen[c][1] > 3 + 3 * job["schedule"].cycle_s and not job.get(f"stop_sent{c}"):
                        self.cam_cmd[c].put(("stop",))
                        job[f"stop_sent{c}"] = True
            if set(results) >= set(job["cams"]):
                if self.camera_timed and not job.get("board_done") and not job.get("stop_requested") \
                        and not job.get("board_told"):
                    job["board_told"] = True
                    self.board_cmd.put(("stop",))  # it would wait for more exposures, or play for ever
                # the board's own report belongs to the recording; it comes within a moment
                if self.led_link is not None and not job.get("leds_off"):
                    job["leds_off"] = True
                    self.led_link.off()
                if job.get("board_done") and (self.led_link is None or self.led_link.ended()) \
                        or time.time() - job.setdefault("cams_done", time.time()) > 5:
                    self._finish_recording()
        elif job["kind"] == "calibration":
            if set(results) >= set(job["cams"]) or (job.get("error") and job.get("stop_requested")):
                self._finish_calibration()

    def _check_frames_come(self, job) -> None:
        """Say it at once, not at the end, when the board runs but a camera sends nothing."""
        since = job.get("running_since")
        if not since or job.get("board_done") or job.get("stop_requested"):
            return
        limit = 3 + 3 * job["schedule"].cycle_s if job.get("schedule") else 3
        if getattr(job.get("gen"), "follows", None) is not None and job.get("exposures_seen") == 0 \
                and time.time() - since > limit and self.cam_progress[job["gen"].follows].get("received"):
            c = job["gen"].follows
            self._msg(f"Camera {c} ({self.cfg['cameras'][c]['suffix']}) sends frames, but its exposure output does not reach "
                      f"{exposure_inputs(self.cfg)[c]} of the board, so no LED was on. Stopped.", "ERROR")
            job["ended"] = f"Stopped: no exposure signal of camera {c} on {exposure_inputs(self.cfg)[c]}, no LED was on"
            self.stop()
            return
        for c in job.get("cams", []):
            if c not in job.setdefault("silent", set()) and c not in job["results"] \
                    and time.time() - max(since, self.cam_progress[c].get("time", 0)) > limit:
                job["silent"].add(c)
                if self.camera_timed:
                    self._msg(f"Camera {c} ({self.cfg['cameras'][c]['suffix']}) sends no frames, although it runs at its own "
                              "rate. Check its connection.", "ERROR")
                    continue
                self._msg(f"Camera {c} ({self.cfg['cameras'][c]['suffix']}) gets no frames. Is its trigger cable "
                          f"on {self.cfg['board']['camera_trigger_lines'][c]}, and its trigger input on?", "ERROR")

    def _recover_nwb(self, job) -> None:
        """The end of the files that a camera process left open because it was killed."""
        for part in job["parts"]:
            for e in job["channels"]:
                movie = part["names"][f"wid{e['channel']}"]
                if movie.suffix == ".nwb" and beside(movie).exists() and not self.cam_proc[e["camera"]].is_alive():
                    try:
                        recover(movie)
                    except (OSError, KeyError, ValueError, RuntimeError) as error:
                        self._msg(f"{movie.name} could not be closed: {error}", "ERROR")

    def _finish_recording(self) -> None:
        job = self.job
        self._laser_off()
        for c in job["shown"]:
            self.cam_cmd[c].put(("stop",))
        for q in (job.get("compress") or {}).values():
            q.put(None)
        self._recover_nwb(job)
        started = [p for p in job["parts"] if p["started"]]
        for p in job["parts"]:
            if not p["started"]:
                self._msg(f"Stack ID {p['stack']} was taken for a next file that was not needed.")
        if (job["reserve"] or {}).get("files"):
            self._msg(f"Stack ID {job['reserve']['files'][0]} was taken for a next file that was not needed.")
        # what concerns the whole recording is noted with the last file
        problems, exposures = self._run_problems(job)
        failed = None
        for part in started:
            if not part["saved"]:
                try:
                    self._save_part(job, part, problems if part is started[-1] else (), exposures)
                except Exception as error:  # the movies are complete: the program must get back to idle
                    failed = f"{part['names']['base']}: its details could not be saved: {error}"
                    self._msg(failed, "ERROR")
        total = {"stack": job["parts"][0]["stack"], "frames_planned": job["n_frames"], "cameras": {},
                 "channels": {}, "problems": [], "files": [p["names"]["base"] for p in started], "lost_in": {}}
        for part in started:
            summary = part.get("summary") or {}
            tag = f"{part['names']['base']}: " if len(started) > 1 else ""
            total["problems"] += [tag + p for p in summary.get("problems", [])]
            lost = sum(int(r.get("lost", 0)) for r in summary.get("cameras", {}).values())
            if lost:
                total["lost_in"][part["names"]["base"]] = lost
            for name, ch in summary.get("channels", {}).items():
                t = total["channels"].setdefault(name, {**ch, "written": 0, "gaps": 0, "missing": 0})
                for key in ("written", "gaps", "missing"):
                    t[key] += ch[key]
        for c, r in job["results"].items():
            total["cameras"][f"camera{c}"] = {**r, **({"exposure_log": exposures[c]} if c in exposures else {})}
        if started[-1]["saved"] and not started[-1].get("with_run"):
            total["problems"] += problems
        if failed:
            total["problems"].append(failed)
        self.last_result = total
        self.job = None
        self.state = "idle"
        self.stim.recorded()

    def _run_problems(self, job) -> tuple[list, dict]:
        """Problems of the whole recording: (words, exposure report per camera)."""
        problems = [job["ended"]] if job.get("ended") else []
        problems += [f"camera {c}: {r['error']}" for c, r in job["results"].items() if r.get("error")]
        bd = job.get("board_done") or {}
        if bd.get("error"):
            problems.append(f"board: {bd['error']}")
        if self.led_link is not None:
            problems += ledswitch.problems(self.led_link.report()) + ([job["leds_lost"]] if job.get("leds_lost") else [])
        if job.get("disk_problem"):
            problems.append(job["disk_problem"])
        exposures = bd.get("exposures") or {}
        for c, r in job["results"].items():
            el = r.get("exposure_log")
            if el and el.get("placed_without_log"):
                problems.append(f"camera {c}: {el['placed_without_log']} frames placed in arrival order, "
                                "the exposure log did not cover them (exposure output wired?)")
        for c, rep in exposures.items():
            if rep.get("n_missed"):
                first = ", ".join(f"cycle {k} slot {j}" for k, j in rep["missed"][:5])
                problems.append(f"camera {c}: {rep['n_missed']} of {rep['triggers']} triggers started no "
                                f"exposure ({first}{'…' if rep['n_missed'] > 5 else ''})")
            if rep.get("unseen"):
                problems.append(f"camera {c}: the board did not see {rep['unseen']} exposures, whose frames are dark; blank "
                                "frames stand for them. Check the cable of the exposure output")
            if rep.get("extra"):
                problems.append(f"camera {c}: {rep['extra']} pulses on the exposure input that were no exposures")
            planned = job["schedule"].cycle_s / max(1, len(job["schedule"].cameras))
            if rep.get("period_s") and abs(rep["period_s"] / planned - 1) > 0.02:
                problems.append(f"camera {c}: it ran at {1 / rep['period_s']:.2f} frames per second instead of {1 / planned:.2f}")
            if rep.get("unexpected"):
                problems.append(f"camera {c}: {rep['unexpected']} exposures without a trigger")
        return problems, exposures

    @staticmethod
    def _in_part(job, part) -> list[dict]:
        """The channels that have a file in this part: not those of a camera that gave up before it began."""
        return [e for e in job["channels"] if e["camera"] not in job["failed"] or part["names"][f"wid{e['channel']}"].exists()]

    def _left_behind(self, job, part, c) -> dict:
        """What a camera has saved whose process has ended or hangs, so that nobody says it: the frames in its files. Their .wii is written here."""
        sched, params, written = job["schedule"], job["params"], []
        job_of = {"fps": sched.fps, "exposure_s": sched.exposure_s, "wii_exposure_s": sched.light_s, "roi": (params.roi or full_roi(self.sensor)).as_list()}
        for o in self._part_specs(job, part)[c]["outputs"]:
            n = 0
            try:
                if "fiber" in o or in_nwb(o):
                    n = open_movie(o["wid"]).n if Path(o["wid"]).exists() else 0
                else:
                    movie = WidReader(o["wid"])
                    n = len(movie)
                    InfoWriter(job_of, movie.shape, False)(o["wii"], {**o["wii_extra"], "Frames_saved": n})
            except FileNotFoundError:
                pass
            except (OSError, ValueError, KeyError, RuntimeError) as error:
                self._msg(f"{Path(o['wid']).name}: it is not known how many images are in it: {error}", "WARN")
            written.append(n)
        return {"received": 0, "written": sum(written), "gaps": 0, "missing": 0, "written_per_channel": written, "blank_per_channel": [0] * len(written)}

    def _save_part(self, job, part, run_problems=None, exposures=None) -> None:
        """_acq.json and stimulation files of one finished file. run_problems: given for files saved
        after the recording has ended."""
        names, sched, gen, params = part["names"], job["schedule"], job["gen"], job["params"]
        cfg, ended = job["cfg"], run_problems is not None
        summary = {"stack": part["stack"], "frames_planned": part["frames"], "cameras": {}, "channels": {}}
        problems = []
        for c, es in self.channels_by_camera(job["channels"]).items():
            r = dict(part["results"].get(c) or self._left_behind(job, part, c))
            if ended:
                run = job["results"].get(c) or {}
                r.update({k: run[k] for k in ("stopped_early", "error", "exposure_log", "live_view_slowed") if k in run})
                if c in (exposures or {}):
                    r["exposure_log"] = exposures[c]
            summary["cameras"][f"camera{c}"] = r
            for e, w, blank in zip(es, r["written_per_channel"], r["blank_per_channel"]):
                summary["channels"][e["suffix"]] = {"camera": c, "led": e["led_name"], "written": w,
                                                    "gaps": r["gaps"], "missing": r["missing"], "blank": blank}
                if w != part["frames"]:
                    problems.append(f"{e['suffix']}: {w} of {part['frames']} frames saved")
                if blank:
                    problems.append(f"{e['suffix']}: {blank} blank frames where a trigger gave no frame "
                                    "(marked in the frames csv)")
            if r["missing"]:
                problems.append(f"camera {c}: {r['missing']} frames missing in the camera counter")
            if r.get("write_error"):
                problems.append(f"write error: {r['write_error']}")
        problems += run_problems or ()
        summary["problems"] = problems
        part["summary"] = summary
        rate = sched.sample_rate_hz
        start = part["first"] * sched.cycle_ticks  # ticks from the first trigger of the recording to this file
        end = start + part["frames"] * sched.cycle_ticks
        played = (job.get("board_done") or {}).get("ticks") if ended else None  # after Stop not all pulses were given
        with job["writing"]:
            part["given"] = True
            given = self._write_pulses(job, part, end if part["index"] < job["n_files"] - 1 else None, None if played is None else played - gen.preroll)
        if job.get("brain") and job["channels"]:
            self.brain.write(names["brain"], job["brain"])
        started, there = job["t_start"] + start / rate, self._in_part(job, part)
        meta = {
            "rig": rig_name(cfg), "devices": dict(cfg.get("_devices") or {}),
            "simulated": [k for k in drivers.kinds(cfg) if drivers.is_simulated(cfg, k) and (k != "laser" or self.has_opto)],
            "stack_id": part["stack"], "base": names["base"], "notes": job["notes"],
            "session": dict(job.get("session", self.session)), "profile": cfg.get("_profile", ""),
            "started": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(started)),
            "duration_s": job["duration_s"] if job["n_files"] == 1 else round(part["frames"] / sched.fps, 6),
            "frames_per_channel": part["frames"],
            "recording": {  # the files of one recording follow each other without a gap
                "file": part["index"] + 1, "of": job["n_files"], "first_stack_id": job["parts"][0]["stack"],
                "first_frame": part["first"], "start_s": start / rate, "duration_s": job["duration_s"],
                "frames_per_channel": job["n_frames"]},
            "channel_mode": cfg["acquisition"].get("channel_mode", "separate"),
            "channels": [{k: v for k, v in e.items() if k != "slot"} for e in there],
            "files": {e["suffix"]: str(names[f"wid{e['channel']}"]) for e in there},
            "channels_not_recorded": [e["suffix"] for e in job["all_channels"] if e not in there],  # ticked off, or its camera had failed before
            "schedule": sched.to_dict(), "schedule_text": sched.describe(),
            "board": {"label": self.board_label, "sample_rate_hz": rate,
                      "acquisition_active_line": cfg["board"].get("acquisition_active_line", ""),
                      "recording_trigger_line": cfg["board"].get("recording_trigger_line", ""),
                      # low this long before the next file of the recording; up with the first trigger of each
                      "recording_trigger_gap_ticks": gen.file_gap if job["per_file"] < job["n_frames"] else 0,
                      "frames_started_by": cfg["board"].get("frames_started_by", "board"),
                      "leds_by": cfg["board"].get("leds_by", "board"),
                      **({"leds_seen_by_listener": self.led_link.report()} if self.led_link is not None else {}),
                      **self._frame_times(job)},
            "roi_sensor": (params.roi or full_roi(self.sensor)).as_list(), "binning": params.binning,
            "camera_modes": camera_modes(cfg),
            "cameras": [dict(cfg["cameras"][c], info=self.cam_info[c]) for c in job["cams"]],
            "leds": cfg["leds"], "led_sources": job["led_sources"], "laser": self.laser.status(),
            "opto_from": cfg["hardware"]["opto_from"] if self.has_opto or self.opto_on_aux else None,
            "opto_events": len(self.opto_plan.events), "laser_segments": int(len(job["table"].laser_on)),
            "calibration": self.calibration.summary() if self.calibration else None,
            "stim": {"pulses_in_this_file": given, "settings": {p.module: cfg["stim"].get(p.module) for p in job["stim"]},
                     "lines": {p.module: cfg["stim_lines"][p.module] for p in job["stim"]}},
            "result": summary,
        }
        if job["confocal"]:
            meta["confocal"] = {**job["confocal"], "changes": [(round(t - job["t_start"], 2), words) for t, words in self.confocal.changes]}
        if cfg["storage"]["save_details"]:
            with open(names["json"], "w", encoding="utf-8") as f:
                json.dump(meta, f, indent=2, default=str)
        self._msg((f"Saved {names['base']}" if job["channels"] else f"{names['base']} has ended")
                  + (": " + "; ".join(problems) if problems else ": all frames saved" if job["channels"] else ", without images"),
                  "WARN" if problems else "INFO")
        self.recordings.append({
            "base": names["base"], "folder": str(names["folder"]), "started": meta["started"],
            "duration_s": meta["duration_s"], "channels": [e["suffix"] for e in job["channels"]],
            "frames": min((c["written"] for c in summary["channels"].values()), default=0),
            "frames_planned": part["frames"], "mouse": meta["session"].get("subject_id", ""),
            "status": "Problem" if problems else "Saved" if job["channels"] else "No images", "problems": problems})
        self.notes.sign_out(cfg, part["stack"], names["base"], [names["folder"], names["records"], *(camera_folder(cfg, e["camera"]) for e in job["channels"])],
                            problems, self.test_numbers, started=meta["started"], seconds=meta["duration_s"])
        part["with_run"] = ended
        part["saved"] = time.time()

    def _write_pulses(self, job, part, before: int | None, played: int | None = None) -> int:
        """Pulses that begin in this file, with times and frames counted from its first trigger. before: the tick where the next file begins.
        played: the tick where the board stopped; pulses after it were not given."""
        names, gen, rate = part["names"], job["gen"], job["schedule"].sample_rate_hz
        start, channels = part["first"] * job["schedule"].cycle_ticks, [e["suffix"] for e in job["all_channels"]]
        if len(job["table"].laser_on):
            rows = [(on - start, (off if played is None else min(off, played)) - start, *rest) for on, off, *rest in job["table"].log
                    if start <= on and (before is None or on < before) and (played is None or on < played)]
            opto_mod.write_log(SimpleNamespace(log=rows), names["stim"], rate, frame_of=gen.frame_at, frame_names=channels)
            self._save_stimulation(names)
        given = write_given(names["estim"], job["stim"], rate, start, before, played, gen.frame_at, channels)
        if not given:
            names["estim"].unlink(missing_ok=True)  # those that were planned
        return given

    def _write_planned(self, job, part) -> None:
        """If the program crashes, nobody writes which pulses were given while the recording goes on without it (alone.py): so they are written as planned
        when a file begins, all until the end of the recording, and anew when it is saved."""
        if not len(job["table"].laser_on) and not job["stim"]:
            return

        def write():
            try:
                with job["writing"]:
                    if not part.get("given"):
                        self._write_pulses(job, part, None)
            except OSError as error:
                self._msg(f"The planned pulses are not written yet: {error}. They are written at the end of the file.", "WARN")
        threading.Thread(target=write, name="planned pulses", daemon=True).start()

    def _save_stimulation(self, names) -> None:
        """The plan behind the pulses in the stimulation log."""
        self.opto_plan.save(names["opto"])
        if self.calibration:
            self.calibration.save(names["calibration"])

    # ------------------------------------------------------------------ galvo, laser, LEDs
    def outputs(self) -> list[dict]:
        """Every output with a line of its own, for the test panel: key, name, line, kind (light | shutter |
        galvo | trigger) and whether it is on, as the board has confirmed it."""
        lines, st = OutputLines.from_config(self.cfg), self.board_static or {}
        leds, tests = st.get("leds", []), st.get("tests") or {}
        out = [{"key": f"led:{j}", "name": led["name"], "bit": lines.led[j], "kind": "light",
                "on": j < len(leds) and leds[j]} for j, led in enumerate(self.cfg["leds"])]
        if self.has_opto:
            out.append({"key": "laser", "name": laser_label(self.cfg), "bit": lines.laser,
                        "kind": "light", "on": bool(st.get("laser"))})
        out += [{"key": f"shutter:{n}", "name": n, "bit": sh["line"], "kind": "shutter", "on": sh["open"]}
                for n, sh in self.shutters().items()]
        names = {"recording": START_OUT, "active": "Acquisition active", "marker": "Frame marker",
                 **{f"camera:{i}": f"Camera {i} trigger" for i in self.installed}}
        out += [{"key": k, "name": names[k], "bit": b, "kind": "trigger", "on": bool(tests.get(k))}
                for k, b in hand_outputs(lines).items() if k in names]
        out += [{"key": k, "name": name, "bit": b, "kind": "own", "on": bool(tests.get(k))} for k, (name, b) in lines.own.items()]
        for o in out:
            o["line"] = "" if o["bit"] is None else f"port0/line{o['bit']}"
            if o["key"] in lines.own:
                o["risk"] = OWN_RISK
        if self.has_opto:
            out += [{"key": f"galvo:{a}", "name": f"Galvo {a}", "bit": None, "kind": "galvo",
                     "line": self.cfg["board"][f"galvo_{a}"], "on": f"galvo:{a}" in (st.get("waves") or {})} for a in "xy"]
        return out

    def wave_limits(self, key: str) -> Limits:
        """Of the function generator for one of the outputs()."""
        return limits(self.cfg, key, OutputLines.from_config(self.cfg).shutters, self.board_clock)

    def set_output(self, key: str, on: bool, power_mw: float | None = None, wave: dict | None = None, sure: bool = False) -> None:
        """Switch one output by hand (test panel). power_mw: for the laser. sure: both warnings were confirmed, for one with a `risk`. wave: it goes up and down by itself (function_generator.py), else it
        stays on; a galvo without one moves on a slow sine around the calibration centre."""
        o = next((o for o in self.outputs() if o["key"] == key), None)
        if o is None:
            raise ValueError(f"No output called {key}.")
        if not o["line"]:
            raise ValueError(f"{o['name']} has no line.")
        check_sure(o, on, sure)
        kind, _, name = key.partition(":")
        if kind == "galvo" and wave is None:
            wave = {"shape": "sine", "hz": 1.0, "amplitude_v": 1.0}
        if not on:
            wave = None
        elif wave is not None and (why := problem(wave, self.wave_limits(key))):  # before anything is switched
            raise ValueError(f"{o['name']}: {why}")
        waves = {key: wave}
        if o.get("risk"):  # one of them at a time
            others = [k for k in self._own_until if k != key] if on else []
            waves.update(dict.fromkeys(others))
            self.set_static(tests={**dict.fromkeys(others, False), key: bool(on)}, waves=waves)
            self._own_until = {key: time.monotonic() + TRAIN_S} if on else {k: t for k, t in self._own_until.items() if k != key}
            self._msg(f"Test: {o['name']} ({o['line']}) {words(wave) if wave else 'on' if on else 'off'}" + (f", for {TRAIN_S:g} s at most" if on else ""))
            return
        if kind == "led":
            self.set_static(leds={int(name): bool(on)}, waves=waves)
        elif kind == "laser":
            self.set_static(laser=bool(on), power_mw=power_mw, waves=waves)
        elif kind == "shutter" and self.shutters()[name]["mode"] == "manual":
            if wave is None:  # also during a run
                self.set_shutter(name, on)
                return
            self.set_static(shutters={name: True}, waves=waves)
        elif kind == "galvo":
            self.set_static(waves=waves)
        else:
            self.set_static(tests={key: bool(on)}, waves=waves)
        self._msg(f"Test: {o['name']} ({o['line']}) {words(wave) if wave else 'on' if on else 'off'}")

    def set_static(self, leds=None, laser=None, galvo=None, power_mw=None, tests=None, waves=None, shutters=None) -> None:
        """Outputs switched by hand. leds: a list for all, or {LED: on} for some. laser=True also switches the
        emission on, at power_mw if given."""
        self._require_idle()
        shines = bool(laser) or any(leds.values() if isinstance(leds, dict) else leds or ())
        if shines:
            self._require_light()
        self._require_devices(())
        if self.leds_apart and leds is not None and any(leds.values() if isinstance(leds, dict) else leds):
            raise RuntimeError("The LEDs are switched by the Aux computer: they cannot be tested by hand from here. Use Live with one channel.")
        if self.confocal is not None and leds is not None and (on := [j for j, v in (leds.items() if isinstance(leds, dict) else enumerate(leds)) if v]):
            self.confocal.require(on)
        d = {}
        if tests is not None:
            d["tests"] = tests
        if waves is not None:
            d["waves"] = waves
        if shutters is not None:
            d["shutters"] = shutters
        if (laser or galvo is not None or any(w and k.startswith("galvo:") for k, w in (waves or {}).items())) and not self.has_opto:
            raise RuntimeError("The opto stimulation is controlled by the auxiliary computer (Settings, General)." if self.opto_on_aux
                               else "This rig has no opto stimulation (Settings, General).")
        if galvo is not None and not all(abs(float(v)) <= float(self.cfg["galvo"]["limit_v"]) for v in galvo):  # nor what is not a number
            raise ValueError("This place is outside the galvo limits.")
        if laser:
            if not self.laser.connected:
                raise RuntimeError(f"The laser is not connected. {self.laser.message}")
            self._laser_on(power_mw)
            if self._power_analog():
                d["power_v"] = self.laser.power_mw * self._power_analog()["v_per_mw"]
        if leds is not None:
            d["leds"] = leds
        if laser is not None:
            d["laser"] = laser
        if galvo is not None:
            d["galvo"] = galvo
        if shines:
            self._shone = time.monotonic()
        self.board_cmd.put(("static", d))
        if laser is False:
            self._laser_off()

    def laser_pulse(self, sx: float, sy: float, seconds: float, power_mw: float) -> None:
        """One pulse on a sensor pixel, timed by the board."""
        self._require_idle()
        self._require_light()
        self._require_devices(())
        if self.calibration is None:
            raise RuntimeError("No galvo calibration yet.")
        if not self.laser.connected:
            raise RuntimeError(f"The laser is not connected. {self.laser.message}")
        v = self.calibration.pixel_to_volts(sx, sy)
        if not all(abs(x) <= float(self.cfg["galvo"]["limit_v"]) for x in v):  # nor what is not a number
            raise ValueError("This target is outside the galvo limits.")
        gen = pulse_generator(self.cfg, OutputLines.from_config(self.cfg), seconds, v, power_mw, self._power_analog())
        self.tests_off()
        self._laser_on(power_mw, 0.0)
        self.job = {"kind": "pulse", "cams": [], "armed": set(), "waiting_board": True}
        self.state = "testing"
        self._run_board(gen)

    # ------------------------------------------------------------------ shutters and light state
    def shutters(self) -> dict:
        """name -> {"mode", "covers", "open"} for every configured shutter."""
        lines = OutputLines.from_config(self.cfg).shutters
        running = self.state in ("live", "recording", "calibrating")
        static = self.board_static or {}
        manual = static.get("shutters", {})
        on = {f"led:{j}" for j, v in enumerate(static.get("leds", [])) if v}
        if static.get("laser"):
            on.add("laser")
        tests = static.get("tests") or {}
        return {n: {"mode": sh["mode"], "covers": sh["covers"], "line": sh["bit"],
                    "open": (running or bool(on.intersection(sh["covers"])) or tests.get(f"shutter:{n}", False)) if sh["mode"] == "auto"
                    else bool(manual.get(n, False))}
                for n, sh in lines.items()}

    def set_shutter(self, name: str, is_open: bool) -> None:
        """Open or close a manual shutter (also during live view and recording)."""
        sh = OutputLines.from_config(self.cfg).shutters.get(name)
        if sh is None:
            raise ValueError(f"No shutter called {name}.")
        if sh["mode"] != "manual":
            raise ValueError(f"Shutter {name} is automatic: it is open during live view, recording and "
                             "calibration and closed otherwise.")
        self.board_cmd.put(("shutters", {name: bool(is_open)}))
        self._msg(f"Shutter {name} {'opened' if is_open else 'closed'}")

    def light_state(self) -> dict:
        """What is lit and what is acquiring right now, for the light-path display.

        leds[j], laser: off | on (static, for aiming or testing) | pulsed (timed by the board) |
        armed (a stimulation plan will fire during this recording); "blocked" is True when a closed
        shutter covers the source. cameras[i]: idle | live | recording | calibrating.
        It describes the configuration of the current run, not individual pulses or frames: the GUI
        asks for it only when the run starts or stops or a source or shutter is switched.
        """
        n_led = len(self.cfg["leds"])
        shutters = self.shutters()
        blocked = {f"led:{j}": False for j in range(n_led)}
        blocked["laser"] = False
        for sh in shutters.values():
            if not sh["open"]:
                for c in sh["covers"]:
                    blocked[c] = True
        leds = ["off"] * n_led
        laser = "off"
        cams = {i: "idle" for i in self.installed}
        static = self.board_static or {}
        job = self.job
        running = self.state in ("live", "recording", "calibrating") and job is not None
        if running:
            gen = job.get("gen")
            sched = gen.s if gen is not None else job.get("schedule")
            if sched is not None:
                simultaneous = sched.mode == "simultaneous"
                for j, wins in sched.led_windows.items():
                    if j < n_led and wins:
                        leds[j] = "on" if simultaneous and sum(b - a for a, b in wins) >= sched.cycle_ticks else "pulsed"
            kind = {"live": "live", "record": "recording", "calibration": "calibrating"}[job["kind"]]
            for c in job.get("cams", []):
                cams[c] = kind
            for c in job.get("shown", []):
                cams[c] = "live"
            table = getattr(gen, "table", None)
            if gen is not None and table is not None and len(table.laser_on):
                laser = "armed"
            elif getattr(gen, "laser_static_on", False):
                laser = "on"
        else:
            waves = static.get("waves") or {}
            for j, on in enumerate(static.get("leds", [])[:n_led]):
                if on:
                    leds[j] = "pulsed" if f"led:{j}" in waves else "on"
            if static.get("laser"):
                laser = "pulsed" if "laser" in waves else "on"
        return {"state": self.state,
                "leds": [{"status": s, "blocked": blocked[f"led:{j}"]} for j, s in enumerate(leds)],
                "laser": {"status": laser, "blocked": blocked["laser"]},
                "cameras": cams,
                "channels": [dict(c) for c in (self.channels if running else [])],
                "shutters": shutters}

    def aim_pixel(self, sx: float, sy: float, laser: bool = False,
                  power_mw: float | None = None) -> tuple[float, float]:
        if self.calibration is None:
            raise RuntimeError("No galvo calibration yet.")
        v = self.calibration.pixel_to_volts(sx, sy)
        self.set_static(galvo=v, laser=laser, power_mw=power_mw if laser else None)
        return v

    def set_live_during_recording(self, on: bool) -> None:
        """Show new images while recording, or not. The files are the same either way."""
        self.cfg["display"]["live_during_recording"] = bool(on)
        self._tell_cameras("preview", bool(on))

    def limit_live(self, hz: float | None) -> None:
        """The closed loop needs the computer (gui/live_view.py): at most so many images per second for the screen while recording, 0: none."""
        self.live_limit = hz
        self._tell_cameras("preview_limit", hz)

    def _tell_cameras(self, *what) -> None:
        if self.state == "recording" and self.job:
            for c in [*self.job["cams"], *self.job["shown"]]:
                self.cam_cmd[c].put(what)

    def aim_known(self) -> tuple[bool, str]:
        """Can the laser be aimed at a place in the image? With words for the Devices page."""
        cal = self.calibration
        return cal is not None, cal.summary() if cal else "Run Calibration before targeting stimulation."

    # ------------------------------------------------------------------ cooling of the cameras
    def _cooling_problem(self, i: int) -> None:
        problem = (self.cam_info[i].get("cooling") or {}).get("problem")
        if problem:
            self._msg(f"Camera {i} ({self.cfg['cameras'][i]['suffix']}) is not cooled as asked: {problem}", "WARN")

    def ask_cooling(self) -> None:
        """Have the cameras say their temperature. Not while they run: a question can disturb the frames."""
        if self.state == "idle":
            for i in self.installed:
                if self.cam_info[i] and self.cam_info[i].get("cooling"):
                    self.cam_cmd[i].put(("cool", None))

    def set_cooling(self, camera: int, fan_speed: str = "", temperature_c: float | str = "") -> None:
        """Set now and at every start of the program. Empty: left as the camera has it."""
        self._require_idle()
        if not self.cam_info[camera]:
            raise RuntimeError(f"Camera {camera} is not connected.")
        wanted = {"fan_speed": fan_speed, "temperature_c": temperature_c}
        waiting = self.cfg.get("_pending") or {}  # settings that wait for a restart are saved with it
        cameras = copy.deepcopy(waiting.get("cameras") or self.cfg["cameras"])
        cameras[camera].update(wanted)
        save_overrides(self.cfg, {"cameras": cameras})
        if "cameras" in waiting:
            waiting["cameras"] = cameras
        self.cfg["cameras"][camera].update(wanted)
        self.cam_cmd[camera].put(("cool", wanted))

    def make_safe(self, keep_shutters: bool = True) -> None:
        """LEDs and laser off, galvos parked. Manual shutters stay as the user set them unless
        keep_shutters is False (errors and closing the program close them)."""
        self._own_until = {}
        self.board_cmd.put(("safe", keep_shutters))
        self._laser_off()

    # ------------------------------------------------------------------ calibration
    @staticmethod
    def _frame_times(job) -> dict:
        """Where the time of a frame is found."""
        gen = job["gen"]
        if not gen.camera_waits:
            return {"preroll_ticks": gen.preroll,
                    "acquisition_active_ticks": [gen.preroll, gen.preroll + gen.active_end],
                    "frame_tick": "preroll + (first_frame + frame) * cycle_ticks + channel trigger offset"}
        reports = (job.get("board_done") or {}).get("exposures") or {}
        return {"frame_tick": "exposure_tick in the frames csv" if gen.follows is not None
                else "not known: the exposure output of the camera is not wired",
                "camera_period_s": {"planned": job["schedule"].cycle_s / len(job["schedule"].cameras),
                                    "told_by_camera": job.get("period_s"),
                                    "measured": (reports.get(gen.follows) or {}).get("period_s")}}

    def run_calibration(self, camera: int | None = None, center_v=None, half_range_v=None, n=None,
                        exposure_ms=None, power_mw=None) -> dict:
        """Step the galvos over a grid with the laser on a fluorescent target and find the spots."""
        self._require_idle()
        self._require_light()
        if self.camera_timed:
            raise RuntimeError(self.NO_OPTO)
        cc = self.cfg["calibration"]
        camera = int(cc["camera"] if camera is None else camera)
        cams = [i for i in self.installed if self.cam_info[i]]  # the other camera only adds the registration
        self._require_devices({camera, *cams})
        volts = grid_points(center_v or cc["center_v"], half_range_v or cc["half_range_v"], n or cc["grid_points"])
        if not np.all(np.abs(volts) <= float(self.cfg["galvo"]["limit_v"])):
            raise ValueError("The calibration grid goes outside the galvo limits.")
        if not self.laser.connected:
            raise RuntimeError("The laser is not connected.")
        power = float(power_mw if power_mw is not None else cc["laser_power_mw"])
        self.laser.check_power(power)
        params = self.params()
        params = replace(params, mode="simultaneous", simultaneous_led="continuous", enforce="exposure",
                         exposure_s=float(exposure_ms or cc["exposure_ms"]) * 1e-3,
                         channels=tuple((i, int(self.cfg["cameras"][i]["led"])) for i in cams))
        rate = params.sample_rate_hz
        settle = int(round(float(self.cfg["galvo"]["settle_us"]) * 1e-6 * rate)) + int(1e-3 * rate)
        exp = int(round(params.exposure_s * rate))
        base = build_schedule(params, self.sensor, exp, 10 ** 9)
        steps = Steps.of(self.cfg["galvo"], self.cfg["laser"], rate)
        cycle = exp + base.readout_ticks + settle + steps_time(steps, volts) + int(round(self.sensor.frame_overhead_s * rate)) + 1
        sched = build_schedule(params, self.sensor, exp, cycle)
        sched.errors = [e for e in sched.errors if "LED" not in e]
        if not sched.ok:
            raise ValueError("\n".join(sched.errors))
        gen, n_frames = calibration_generator(sched, OutputLines.from_config(self.cfg), volts,
                                              self.cfg["galvo"]["park_v"], settle, power_mw=power,
                                              power_analog=self._power_analog(), steps=steps)
        common = self._job_common(params, sched, gen)
        self.tests_off()
        self._laser_on(power, 0.0)  # every check has passed
        self.cam_progress = [{} for _ in range(self.n_cams)]
        for c in cams:
            job = dict(common)
            job["calib"] = {"n_frames": n_frames}
            self.cam_cmd[c].put(("start", job))
        self.job = {"kind": "calibration", "cams": cams, "armed": set(), "gen": gen, "volts": volts, "camera": camera,
                    "schedule": sched, "waiting_board": True}
        self.state = "calibrating"
        self._wait_armed()
        self._run_board(gen)
        return {"points": len(volts), "seconds": n_frames * sched.cycle_s}

    def set_target_mode(self, on: bool) -> None:
        """Simulator only: show a fluorescent slide instead of a brain."""
        for i in self.installed:
            self.cam_cmd[i].put(("target_mode", bool(on)))

    def _finish_calibration(self) -> None:
        job = self.job
        self._laser_off()
        self.job = None
        self.state = "idle"
        results = job.get("results", {})
        spots = [results.get(c, {}).get("spots", []) for c in range(self.n_cams)]
        n = len(job["volts"])
        missing = [c for c in range(self.n_cams) if (r := results.get(c, {})).get("error") or r.get("missing") or len(spots[c]) != n]
        spots = [[None] * n if c in missing else s for c, s in enumerate(spots)]  # after a lost image the others are not those of their place
        cc = self.cfg["calibration"]
        try:
            if job["camera"] in missing:
                why = str(job.get("error") or "").split("\n")[0].rstrip(".") or ("it was stopped" if job.get("stop_requested") else f"camera {job['camera']} has lost images")
                raise RuntimeError(f"{why}. The calibration before it stays.")
            cal = calibrate(job["volts"], spots, camera=job["camera"], model=cc["model"], min_snr=float(cc["min_snr"]))
        except Exception as error:
            self._msg(f"Calibration failed: {error}", "ERROR")
            self.last_result = {"calibration": None, "error": str(error), "spots": spots, "volts": job["volts"].tolist()}
            return
        self.calibration = cal
        cal.save(resolve_path(self.cfg, cc["file"]))
        self._msg("Calibration saved: " + cal.summary())
        self.last_result = {"calibration": cal, "spots": spots, "volts": job["volts"].tolist()}

    # ------------------------------------------------------------------ shutdown
    def connect_devices(self) -> None:
        """Try again to open what is not connected; the results go to the log."""
        self._require_idle()
        missing = [i for i in self.installed if not self.cam_info[i] or not self.cam_proc[i].is_alive()]
        dead = [i for i in missing if not self.cam_proc[i].is_alive()]
        if dead:  # it may have kept the lock of what the board sends to it: both get a new connection, for which the board starts again
            for q in (self.trigger_queues, self.exposure_queues):
                for i in dead:
                    q[i] = q[i] and self.ctx.Queue()
            self.board_cmd.put(("quit",))
            end_process(self.board_proc, self.CLOSING_S, self._read_messages)
            wait_for(lambda: "board" in self._closed, 1, self._read_messages)
            self._closed.pop("board", None)
            self.board_ok = False
        for i in missing:
            self.cam_error.pop(i, None)
            self.cam_info[i] = None
            if self.cam_proc[i].is_alive():
                self.cam_cmd[i].put(("open",))
            else:
                self._run_camera(i)  # it opens its camera by itself
            self.state = "starting"
        if not self.board_ok:
            self.board_error = ""
            if self.board_proc.is_alive():
                self.board_cmd.put(("open",))
            else:
                self._run_board_process()
            self.state = "starting"
        leds = [j for j, s in self.led_sources.items() if not s.connected]
        if leds and self.board_ok:
            self._open_leds()
        again = self.confocal is not None and self.confocal.reopen()
        if not self.has_opto or self.laser.connected:
            if not leds and not again and self.state == "idle":
                self._msg("All devices already connected.")
            return
        if self._open_laser():
            self._msg(f"Laser connected: {self.laser.status()['label']}")

    def save_snapshot(self, frames: dict) -> list[str]:
        """Save display frames {name: 2-D array} as 16-bit PNG files in records_folder/snapshots.
        These are copies of what is on screen; the recording is not touched."""
        from .files import write_png16
        folder = records_folder(self.cfg) / "snapshots"
        folder.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        saved = []
        for name, frame in frames.items():
            write_png16(folder / f"{stamp}_{name}.png", frame)
            saved.append(f"{stamp}_{name}.png")
        self._msg(f"Snapshot: {', '.join(saved)} in {folder}")
        return saved

    def save_settings(self) -> None:
        save_session(self.cfg)

    # ------------------------------------------------------------------ the check at the start (startup.py)
    def _startup_steps(self) -> list:
        steps = [("Line assignments", self._start_lines), ("Lights, shutters and board", self._start_board)]
        if any(led.get("driver") for led in self.cfg["leds"]):
            steps.append(("LED drivers", self._start_leds))
        if self.has_opto:
            steps.append(("Opto laser", self._start_laser))
        if self.confocal is not None:
            steps += self.confocal.startup_steps()
        return steps + [(f"Camera {i} ({self.cfg['cameras'][i]['suffix']})", lambda item, i=i: self._start_camera(i))
                        for i in self.installed]

    def _start_lines(self, item) -> str:
        problems = self._line_problems()
        if problems:
            raise RuntimeError(" ".join(problems))
        return "Complete"

    def _start_board(self, item) -> str:
        look = "Check that LEDs and laser are off."
        self._await(lambda: self.board_ok or self.board_error, self.READY_S, f"The board does not answer. {look}")
        if self.board_error:
            raise RuntimeError(f"Not connected: {self.board_error}. {look}")
        told, before = len(self.log), self.board_static

        def refused():
            return [text for _, level, text in self.log[told:] if level == "ERROR" and text.startswith("Board: ")]
        self.board_cmd.put(("safe",))
        self._await(lambda: self.board_static is not before or refused() or not self.board_proc.is_alive(), self.ANSWER_S,
                    f"The board did not confirm that its outputs are off. {look}")
        if self.board_static is before:
            raise RuntimeError(f"{'; '.join(refused()) or 'The process of the board has ended'}. {look}")
        return f"{self.board_label}: all lines low, shutters closed" + (", galvo parked" if self.has_opto else "")

    def _start_leds(self, item) -> str:
        leds = {j: led["name"] for j, led in enumerate(self.cfg["leds"]) if led.get("driver")}
        if not self.board_ok:
            raise RuntimeError(f"{', '.join(leds.values())}: not set, because the board is not connected. Check that the output is off.")
        self._await(lambda: all(j in self.led_answers for j in leds), self.READY_S,
                    f"{', '.join(leds.values())}: no answer. Check that it is in TTL mode.")
        failed = [f"{name}: {self.led_answers[j][1]}" for j, name in leds.items() if self.led_answers[j][0] == "failed"]
        if failed:
            raise RuntimeError("; ".join(failed) + ". Set it by hand to TTL mode, or connect it.")
        return "; ".join(f"{name}: {self.led_answers[j][1]}" for j, name in leds.items())

    def _start_laser(self, item) -> str:
        if not self.laser.connected:
            raise RuntimeError(self.laser.message or "Not connected")
        try:
            self.laser.off()
        except Exception as error:
            raise RuntimeError(f"It did not confirm that its emission is off: {error}. Check the laser.") from error
        return f"{self.laser.label}: emission off"

    def _start_camera(self, i: int) -> str:
        self._await(lambda: self.cam_info[i] or i in self.cam_error, self.READY_S,
                    "It does not answer. Check that it is switched on and connected.")
        if i in self.cam_error:
            raise RuntimeError(f"Not connected: {self.cam_error[i]}")
        return str(self.cam_info[i]["model"])

    def shutdown(self, checklist: Checklist | None = None) -> Checklist:
        """Everything off, closed and ended, step by step (shutdown.py). Light first; what takes long comes last."""
        c = checklist if checklist is not None else Checklist()
        if self._ending:
            return c
        self._ending = True  # nothing is opened any more
        self._end_startup()
        steps = [("Recording", self._end_run), ("Lights, shutters and board", self._end_board)]
        if self.confocal is not None:
            steps += self.confocal.shutdown_steps()
        if self.led_link is not None:
            steps.append(("LEDs on the Aux computer", lambda item: self.led_link.close() or "The Aux computer was told that they are not needed any more"))
        if self.has_opto:
            steps.append(("Opto laser", self._end_laser))
        if self.led_sources:
            steps.append(("LED drivers", self._end_leds))
        steps += [(f"Camera {i} ({self.cfg['cameras'][i]['suffix']})", lambda item, i=i: self._end_camera(i))
                  for i in self.installed]
        steps.append(("Data viewer", lambda item: self.player.shutdown() or "Files closed"))
        if self.brain.has_folders:
            steps.append(("Subject folder", lambda item: self.brain.close()))
        if self.compressors:
            steps.append(("Compression", lambda item: self._end_compression(item, c.restart)))
        c.work(*steps, ("Processes and memory", self._end_processes))
        if not c.failed:
            self.guard.close()
        for item in c.failed:
            self._msg(f"Closing, {item.name}: {item.text}", "ERROR")
        return c

    def _end_run(self, item) -> str:
        """Let the cameras write out what they hold and close their files, however long the disk takes. One that does not answer
        is given up in _check_job."""
        saving, told = self.state in ("recording", "calibrating"), len(self.log)
        recording, live = self.state == "recording", self.state == "live"
        if self.state not in ("idle", "starting"):
            self.stop()
        while saving and self.state != "idle":
            self.poll()
            item.text = f"Writing, {sum(p.get('queue', 0) for p in self.cam_progress)} frames wait for the disk"
            time.sleep(0.05)
        if not recording:
            return "Live view stopped" if live else "None was running"
        return files_told(self.last_result, [text for _, level, text in self.log[told:] if level == "ERROR"])

    def _end_board(self, item) -> str:
        """Its process switches everything off, closes the board and says so. The cameras are told to end at the same time."""
        ended_before = not self.board_proc.is_alive()
        self.board_cmd.put(("safe",))
        self.board_cmd.put(("quit",))
        for i in self.installed:
            self.cam_cmd[i].put(("quit",))
        look = "Check that LEDs and laser are off."
        if not self.board_label and self.board_error:  # it never opened
            if not end_process(self.board_proc, self.CLOSING_S, self._read_messages):
                raise RuntimeError(f"Its process did not answer and was ended. {look}")
            raise NotUsed("Not connected, nothing was switched")
        if ended_before:
            raise RuntimeError(f"The process of the board had ended before. {look}")
        self._wait_closed("board", end_process(self.board_proc, self.CLOSING_S, self._read_messages), look)
        return "All lines low, shutters closed" + (", galvo parked" if self.has_opto else "") + ", board closed"

    def _end_laser(self, item) -> str:
        if not self.laser.connected:
            raise NotUsed("Not connected")
        try:
            self.laser.close()
        except Exception as error:
            raise RuntimeError(f"It did not confirm that its emission is off: {error}. Check the laser.") from error
        return "Emission off, connection closed"

    def _end_leds(self, item) -> str:
        names = {j: self.cfg["leds"][j]["name"] for j, s in self.led_sources.items() if s.connected}
        if not names:
            raise NotUsed("Not connected")
        t, answers = self._with_leds(list(names), lambda s: s.stop())
        t.join(5)
        if t.is_alive():
            raise RuntimeError(f"{', '.join(names.values())}: no answer. Check that the output is off.")
        failed = [f"{names[int(src[3:])]}: {data}" for src, kind, data in answers if kind == "failed"]
        if failed:
            raise RuntimeError("; ".join(failed) + ". Check that the output is off.")
        return f"Output off: {', '.join(names.values())}"

    def _end_camera(self, i: int) -> str:
        by_itself = end_process(self.cam_proc[i], self.CLOSING_S, self._read_messages)
        if by_itself and not self.cam_info[i]:
            raise NotUsed("Not connected")
        self._wait_closed(f"cam{i}", by_itself, "If the camera is not found at the next start, switch it off and on.")
        return "Stopped and closed"

    def _wait_closed(self, src: str, by_itself: bool, look: str) -> None:
        """An error if the process, which has ended, did not say that its device is closed."""
        if by_itself:  # its last words can come a moment later
            wait_for(lambda: src in self._closed, 1, self._read_messages)
        problem = self._closed.get(src, "It did not say that it is closed")
        if not by_itself:
            problem = "It did not answer and was ended"
        if problem:
            raise RuntimeError(f"{problem}. {look}")

    def _end_compression(self, item, restart: bool) -> str:
        """The files of the last recordings may still be compressed. The raw file is only deleted after the check."""
        def left():
            self._read_messages()
            return sum(p.is_alive() for p in self.compressors)
        for q in ((self.job or {}).get("compress") or {}).values():  # of a recording that could not be finished
            q.put(None)
        n = left()
        if n and restart:
            raise NotUsed("Goes on in the background")
        while n:
            item.text = f"The files of {n} channel{'s' * (n > 1)} are still being compressed and checked"
            time.sleep(0.1)
            n = left()
        self._read_messages()
        died = sum(p.exitcode != 0 for p in self.compressors)
        failed = self._compression_failed + ([f"{died} ended too early"] if died else [])
        if failed:
            raise RuntimeError("; ".join(failed) + ". The raw files are kept.")
        return "All files compressed and checked"

    def _end_processes(self, item) -> str:
        for pv in self.previews:
            pv.close(unlink=True)
        left = [p.name for p in [*self.cam_proc.values(), self.board_proc] if p.is_alive()]
        if left:
            raise RuntimeError(f"Still running: {', '.join(left)}. End them in the Task Manager before the next start.")
        return "None left behind"
