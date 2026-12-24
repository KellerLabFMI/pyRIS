"""The engine of the eye tracker: the one object that the GUI (or a script) talks to. No Qt in here.

The camera runs all the time. While the shutter signal is high the images are saved, with the pupil and the whisker pad
in each. Whatever starts the recordings gives that signal; the stack ID comes from the file of the leader, as with the
auxiliary recorder (../auxrec/follower.py).

    camera -> [reader] -> queue --> [writer: tracker.py, eyefile.py] -> [finisher: name, .json]
    shutter signal -> [watcher] --^

An image belongs to a recording if it arrived after the signal rose and before it fell. The writer waits until the watcher
has looked at the signal after the image arrived, so a busy computer changes nothing about that.

Script use:
    eng = EyeTrackerEngine(load_config("rigs/rig4-eye/rig.yaml")); eng.wait_ready()
    eng.listen(); ...; eng.stop(); eng.shutdown()
"""

from __future__ import annotations

import collections
import ctypes
import datetime
import json
import queue
import shutil
import socket
import sys
import threading
import time
from pathlib import Path

import numpy as np

from ... import drivers
from .. import savefile, stackid
from ..auxrec.follower import Follower
from ..config import check_save_folder, resolve_path, save_session
from ..shutdown import Checklist, NotUsed
from .eyefile import SUFFIX, EyeWriter, TraceWriter
from .settings import SMALLEST, check
from .tracker import Pad, PadTracker, Pupil, PupilTracker, crop

FOLLOWS_S = 1.0  # the signal low for less: next file of the same recording of the leader
SHOWN = 6000  # images whose values are kept for the display


def _short_sleeps(on: bool) -> None:
    """Windows before 2018 otherwise sleeps for 16 ms, longer than the gap between two files."""
    if sys.platform == "win32":
        winmm = ctypes.WinDLL("winmm")
        (winmm.timeBeginPeriod if on else winmm.timeEndPeriod)(1)


class _File:
    """One recording on its way to the disk."""

    def __init__(self, rise: float, look):
        self.rise, self.look = rise, look
        self.fall: float | None = None
        self.images: EyeWriter | None = None
        self.trace: TraceWriter | None = None
        self.base = ""
        self.started = datetime.datetime.now()
        self.problems: list[str] = []
        self.failed = False
        self.first = self.last = None  # numbers of the camera
        self.count = self.lost = self.found = self.unsaved = 0
        self.check_at = -1e9
        self.first_t = self.last_t = 0.0

    def writers(self):
        return [w for w in (self.images, self.trace) if w is not None]


class EyeTrackerEngine:
    QUEUE_S = 20.0  # of images may wait for the tracker and the disk
    LOOK_S = 5.0  # try again to read the leader's file
    POLL_S = 0.002
    MISSED_S = 0.009  # not looked at the signal for so long: the gap of 10 ms between two files may have been missed
    SILENT_S = 5.0  # no image for so long is an error
    NO_FAULT = ("listening was stopped", "the signal was high already when listening started")

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.log: list[tuple] = []
        self.recordings: list[dict] = []  # since the start, oldest first
        self.camera = self.trigger = None
        self.camera_label = self.trigger_label = self.device_error = ""
        self.exposure_range = None
        self.starting = True
        self.listening = False
        self.high = False
        self.fps = 0.0
        self.lost = 0  # images since listening started
        self._ending = False
        self._file: _File | None = None
        self._lock = threading.Lock()
        self._halt = threading.Event()
        self._threads: list[threading.Thread] = []
        self._shown = None  # (image, Pupil, Pad)
        self._values = collections.deque(maxlen=SHOWN)
        self._changes: collections.deque = collections.deque()  # (time, high) of the signal, oldest first
        self._looked = 0.0  # the signal is known up to this time
        self._settings_changed = True
        self._new_reference = True
        self._tracker_error = ""
        self.simulated = drivers.is_simulated(cfg, "trigger_in")
        self.leader_file = None if self.simulated or not str(cfg["current_stack_id_file"]).strip() \
            else resolve_path(cfg, cfg["current_stack_id_file"])
        self.follower = Follower(self._ask_leader)
        self._finish: queue.Queue = queue.Queue()
        self._finisher = threading.Thread(target=self._finish_loop, name="finish files", daemon=True)
        self._finisher.start()
        self._opener = threading.Thread(target=self._open, name="open devices", daemon=True)
        self._opener.start()

    # ------------------------------------------------------------------ state
    @property
    def state(self) -> str:
        """starting | idle | live (the camera runs) | recording"""
        if self._file is not None:
            return "recording"
        return "starting" if self.starting else "live" if self.listening else "idle"

    @property
    def ready(self) -> bool:
        return self.camera is not None and self.trigger is not None

    def _msg(self, text: str, level: str = "INFO") -> None:
        self.log.append((time.strftime("%H:%M:%S"), level, str(text)))

    def wait_ready(self, timeout: float = 30) -> None:
        self._opener.join(timeout)
        if self.device_error:
            raise RuntimeError(self.device_error)

    def _open(self):
        problems = []
        try:
            check(self.cfg)
            if self.trigger is None:
                try:
                    self.trigger, self.trigger_label, _ = drivers.connect(self.cfg, "trigger_in")
                    self._msg(f"{self.trigger_label} is connected.")
                except Exception as error:
                    problems.append(f"The shutter signal cannot be read: {error or type(error).__name__}")
            if self.camera is None:
                try:
                    camera, self.camera_label, _ = drivers.connect(self.cfg, "eye_camera",
                                                                   trigger=self.trigger if self.simulated else None)
                    self.exposure_range = camera.exposure_range()
                    self.camera = camera
                    self._msg(f"{self.camera_label} is connected.")
                except Exception as error:
                    problems.append(f"The camera cannot be used: {error or type(error).__name__}")
        except Exception as error:
            problems.append(str(error) or type(error).__name__)
        finally:
            self.device_error = " ".join(problems)
            for p in problems:
                self._msg(p, "ERROR")
            self.starting = False

    def connect(self) -> None:
        """Try again to open what is missing."""
        if not self.ready and not self.starting:
            self.starting = True
            self._opener = threading.Thread(target=self._open, name="open devices", daemon=True)
            self._opener.start()

    # ------------------------------------------------------------------ the leader
    def _ask_leader(self):
        if self.simulated:
            return self.trigger.leader()
        if self.leader_file is None:
            raise RuntimeError("no file with the stack ID is set")
        return stackid.read_current(self.leader_file)

    def leader_state(self) -> tuple[str, str]:
        """(status kind, words) for the window."""
        if self.simulated:
            return "ok", "Simulated leader, test stack IDs"
        if self.leader_file is None:
            return "warning", "No file with the stack ID is set"
        if self.follower.error:
            return "error", f"Stack ID of the leader cannot be read: {self.follower.error}"
        return ("ok", "Follows the leader's stack ID") if self.follower.known else ("idle", "Not read yet")

    def _look_before(self, halt):
        told = False
        while not self.follower.look_before():
            if not told and self.leader_file is not None:
                told = True
                self._msg(f"The stack ID of the leader cannot be read: {self.follower.error}", "ERROR")
            if self.leader_file is None and not self.simulated or halt.wait(self.LOOK_S):
                return

    # ------------------------------------------------------------------ commands
    def listen(self) -> None:
        """Start the camera and watch the signal. ValueError or RuntimeError if that is not possible."""
        if self.listening:
            return
        if not self.ready:
            raise RuntimeError(self.device_error or "The devices are not connected yet.")
        for t in self._threads:
            t.join(timeout=5)
        check(self.cfg)
        self._check_regions()
        check_save_folder(self.cfg)
        try:
            self.folder().mkdir(parents=True, exist_ok=True)
            probe = self.folder() / f"eye_test_{socket.gethostname()}.tmp"
            probe.write_bytes(b"")
            probe.unlink()
        except OSError as error:
            raise RuntimeError(f"The save folder cannot be written: {error}") from None
        self._check_disk()
        if not self.simulated and self.leader_file is None:
            self._msg("No file with the stack ID is set: recordings will only get temporary names.", "WARN")
        self._changes.clear()
        self._values.clear()
        self.lost, self.fps, self.high = 0, 0.0, False
        self._settings_changed = True
        self._tracker_error = ""
        self._zero = time.perf_counter()  # of the clock in the files
        self.trigger.start()
        self.follower.restart()
        self.camera.start()
        self._halt = halt = threading.Event()
        images: queue.Queue = queue.Queue()
        self._looked = 0.0
        self.listening = True
        self._threads = [threading.Thread(target=self._look_before, args=(halt,), name="leader", daemon=True),
                         threading.Thread(target=self._watch_loop, args=(halt,), name="watch signal", daemon=True),
                         threading.Thread(target=self._read_loop, args=(halt, images), name="read camera", daemon=True),
                         threading.Thread(target=self._write_loop, args=(halt, images), name="write", daemon=True)]
        for t in self._threads:
            t.start()
        self._msg("Listening.")

    def stop(self) -> None:
        """Stop the camera. A running recording ends here and is kept. Returns at once."""
        self._halt.set()

    def make_safe(self) -> None:
        """This program sets no outputs."""

    def _check_regions(self) -> None:
        for key, region in self.cfg["regions"].items():
            if region is not None:
                w = min(region[0] + region[2], self.camera.width) - region[0]
                h = min(region[1] + region[3], self.camera.height) - region[1]
                if min(w, h) < SMALLEST[key]:
                    raise ValueError(f"A region ({key}) is outside the image of this camera. Draw it again.")

    def set_region(self, key: str, region) -> None:
        """[x, y, width, height] in pixels of the camera image, cut to it, or None. Not during a recording."""
        if self.state == "recording":
            raise RuntimeError("The regions cannot be changed during a recording.")
        if region is not None:
            w, h = (self.camera.width, self.camera.height) if self.camera is not None else (10**6, 10**6)
            x0, y0 = max(0, round(region[0])), max(0, round(region[1]))
            x1, y1 = min(w, round(region[0] + region[2])), min(h, round(region[1] + region[3]))
            if min(x1 - x0, y1 - y0) < SMALLEST[key]:
                raise ValueError(f"The region has to be at least {SMALLEST[key]} pixels wide and high.")
            region = [x0, y0, x1 - x0, y1 - y0]
        self.cfg["regions"][key] = region
        if key == "pad":
            self._new_reference = True
        self._settings_changed = True

    def settings_changed(self) -> None:
        """After a change of cfg["tracker"]."""
        check(self.cfg)
        self._settings_changed = True

    def take_reference(self) -> None:
        """The next image is what the position of the whisker pad is measured against."""
        if self.state == "recording":
            raise RuntimeError("The reference cannot be changed during a recording.")
        self._new_reference = True

    def set_exposure(self, ms: float) -> float:
        now = self.camera.set_exposure(ms)
        self.cfg["exposure_ms"] = now
        return now

    def folder(self) -> Path:
        return resolve_path(self.cfg, self.cfg["save_folder"])

    def _check_disk(self) -> None:
        try:
            free = shutil.disk_usage(self.folder()).free
        except OSError as error:
            self._msg(f"The save folder cannot be reached: {error}", "ERROR")
            return
        if free < float(self.cfg["min_free_disk_gb"]) * 1e9:
            self._msg(f"Only {free / 1e9:.1f} GB are free in {self.folder()}.", "ERROR")

    def save_settings(self) -> None:
        save_session(self.cfg)

    def shutdown(self, checklist: Checklist | None = None) -> Checklist:
        """Every file is closed and named when this returns. Step by step, see ../shutdown.py."""
        c = checklist if checklist is not None else Checklist()
        if not self._ending:
            self._ending = True
            c.work(("Recording", self._end_recording), ("Files", self._end_files), ("Camera", self._end_camera),
                   ("Shutter signal", self._end_trigger))
            for item in c.failed:
                self._msg(f"Closing, {item.name}: {item.text}", "ERROR")
        return c

    def _end_recording(self, item) -> str:
        self._opener.join(timeout=20)
        recording, listening = self.state == "recording", self.listening
        self._before = len(self.recordings), len(self.log)
        self.stop()
        for t in self._threads:
            t.join(timeout=30)
        left = [t.name for t in self._threads if t.is_alive()]
        if left:
            raise RuntimeError(f"Still busy: {', '.join(left)}. The last file may be incomplete.")
        return "Stopped" if recording else "Stopped listening" if listening else "None was running"

    def _end_files(self, item) -> str:
        done, told = self._before
        self._finish.put(None)
        self._finisher.join(timeout=60)
        if self._finisher.is_alive():
            raise RuntimeError("The last files could not be completed in time. They keep their temporary name (eye_...).")
        new = self.recordings[done:]
        bad = [text for _, _, text in self.log[told:] if "could not be completed" in text]
        bad += [f"{r['base']}: {p}" for r in new for p in r["problems"] if not any(x in p for x in self.NO_FAULT)]
        if bad:
            raise RuntimeError("; ".join(bad))
        return f"Closed: {', '.join(r['base'] for r in new)}" if new else "All closed"

    def _end_camera(self, item) -> str:
        if self._opener.is_alive():
            raise RuntimeError("The camera does not answer.")
        if self.camera is None:
            raise NotUsed("Not connected")
        self.camera.close()
        return "Stopped and closed"

    def _end_trigger(self, item) -> str:
        if self.trigger is None:
            raise NotUsed("Not connected")
        self.trigger.close()
        return "Closed"

    # ------------------------------------------------------------------ the signal
    def _watch_loop(self, halt):
        before, high = None, None
        _short_sleeps(True)
        try:
            while not halt.is_set():
                now = time.perf_counter()
                level = self.trigger.read()
                if high and level and before is not None and now - before > self.MISSED_S:
                    self.follower.may_have_missed("a short gap of the signal may have been missed, because the computer was busy")
                if level != high:
                    self._changes.append((now, level, high is not None))
                    high = self.high = level
                self._looked = before = now
                time.sleep(self.POLL_S)  # not halt.wait: on Windows that takes 16 ms
        except Exception as error:
            self._msg(f"Not listening any more: the shutter signal cannot be read: {error or type(error).__name__}", "ERROR")
            halt.set()
        finally:
            self._looked = float("inf")  # nothing more will come
            _short_sleeps(False)

    # ------------------------------------------------------------------ the camera
    def _read_loop(self, halt, images):
        reason, last = "", time.perf_counter()
        try:
            while not halt.is_set():
                got = self.camera.read()
                now = time.perf_counter()
                if got is None:
                    if now - last > self.SILENT_S:
                        raise RuntimeError(f"no image for {self.SILENT_S:g} s")
                    continue
                last = now
                images.put(got)
                if images.qsize() > self.QUEUE_S * max(self.fps, 10.0):
                    raise RuntimeError("the computer does not keep up with the images")
        except Exception as error:
            reason = str(error) or type(error).__name__
        finally:
            try:
                self.camera.stop()
            except Exception as error:
                reason = reason or f"the camera could not be stopped: {error}"
            halt.set()
            images.put(reason)  # what was read before is still saved
            if reason:
                self._msg(f"Not listening any more, the camera: {reason}", "ERROR")

    # ------------------------------------------------------------------ writing
    def _write_loop(self, halt, images):
        pupils, pads = None, PadTracker()
        number_before, times = None, collections.deque(maxlen=60)
        reason = ""
        try:
            while True:
                try:
                    got = images.get(timeout=0.2)
                except queue.Empty:
                    self._follow_signal(time.perf_counter() - 0.5)  # an image from before that would be here
                    continue
                if isinstance(got, str):
                    reason = got
                    break
                image, number, t = got
                while self._looked < t:
                    time.sleep(0.0005)
                self._follow_signal(t)
                if self._settings_changed:
                    self._settings_changed = False
                    pupils, pads = self._trackers(pads)
                if self._new_reference:
                    self._new_reference = False
                    pads.set_reference(image)
                missing = 0 if number_before is None else number - number_before - 1
                number_before = number
                if missing:
                    self.lost += missing
                    pads.forget_last()
                pupil, pad = self._track(pupils, pads, image)
                if self._file is not None:
                    self._save(self._file, image, number, t, missing, pupil, pad)
                times.append(t)
                if len(times) > 1:
                    self.fps = (len(times) - 1) / max(times[-1] - times[0], 1e-6)
                with self._lock:
                    self._shown = image, pupil, pad
                    self._values.append((t, pupil.x, pupil.y, pupil.diameter, pad.x, pad.y, pad.motion))
            self._follow_signal(float("inf"))
            if self._file is not None:
                self._file.problems.append(f"ended before the signal went low: {reason or 'listening was stopped'}")
                self._end()
        except Exception as error:  # not expected: nothing is saved from here on, so it has to be seen
            self._msg(f"Recording has failed: {type(error).__name__}: {error}", "ERROR")
            halt.set()
            if self._file is not None:
                self._file.problems.append(f"incomplete: {error}")
                self._end()
        finally:
            self.listening = False

    def _trackers(self, pads):
        t, regions = self.cfg["tracker"], self.cfg["regions"]
        new = PadTracker(regions["pad"], t["max_pad_shift"])
        if new.region == pads.region:
            new.reference = pads.reference
        return PupilTracker(regions["pupil"], t["min_diameter"], t["max_diameter"], t["min_contrast"], t["min_quality"]), new

    def _track(self, pupils, pads, image) -> tuple[Pupil, Pad]:
        """The images are saved also if this fails."""
        try:
            return pupils.find(image), pads.find(image)
        except Exception as error:
            if not self._tracker_error:
                self._tracker_error = f"{type(error).__name__}: {error}"
                self._msg(f"The pupil and the whisker pad cannot be followed: {self._tracker_error}", "ERROR")
            return Pupil(), Pad()

    def _follow_signal(self, until: float) -> None:
        """Begin and end recordings for the changes of the signal up to this time."""
        while self._changes and self._changes[0][0] <= until:
            t, high, seen = self._changes.popleft()
            if high:
                self._begin(t, seen)
            elif self._file is not None:
                self._file.fall = self._fell = t
                self._end()

    _fell = None

    def _begin(self, t, whole):
        follows = self._fell is not None and t - self._fell <= FOLLOWS_S
        f = _File(t, self.follower.rise(follows, whole))
        if not whole:
            f.problems.append("the signal was high already when listening started")
        self._check_disk()
        kind, rest = SUFFIX[self.cfg["eye"]]
        name, n = f"eye_{f.started:%Y%m%d_%H%M%S}", 0
        while f.trace is None and not f.failed:
            n += 1
            f.base = name if n == 1 else f"{name}_{n}"
            if self._taken(f.base):
                continue
            try:
                f.images = EyeWriter(self.folder() / f"{f.base}.{kind}")
                f.trace = TraceWriter(self.folder() / f"{f.base}{rest}.csv")
            except OSError as error:
                self._failed(f, error)
        self._file = f

    def _paths(self, base) -> list[Path]:
        kind, rest = SUFFIX[self.cfg["eye"]]
        return [self.folder() / f"{base}{end}" for end in (f".{kind}", f"{rest}.csv", f"{rest}.json")]

    def _taken(self, base) -> bool:
        return any(p.exists() for p in self._paths(base))

    def _failed(self, f, error):
        f.failed = True
        f.problems.append(f"writing failed: {error}")
        self._msg(f"{f.base} cannot be written, data are being lost: {error}", "ERROR")

    def _save(self, f, image, number, t, missing, pupil, pad):
        if f.first is None:
            f.first, f.first_t = number, t
        else:
            f.lost += missing
        f.last_t = t
        f.count += 1
        f.found += pupil.found
        if f.failed:
            f.unsaved += 1
            return
        ms, clock = 1000 * (t - f.rise), 1000 * (t - self._zero)
        s = self.cfg["save"]
        with_image = s["images"] == "all" or t - f.check_at >= float(s["check_every_s"])
        try:
            if with_image:
                part, x0, y0 = crop(image, self.cfg["regions"]["image"])
                f.images.write(part, ms, clock, pupil, pad, (x0, y0))
                f.check_at = t
            f.trace.write(number - f.first, ms, clock, pupil, pad, with_image)
        except OSError as error:
            self._failed(f, error)
            f.unsaved += 1

    def _end(self):
        f, self._file = self._file, None
        f.look.fell.set()
        self._finish.put(f)

    # ------------------------------------------------------------------ for the display
    def latest(self):
        """(image, Pupil, Pad) or None."""
        with self._lock:
            return self._shown

    def values(self, seconds: float) -> np.ndarray:
        """[images x (s, x, y, diameter, pad x, pad y, movement)] of the last seconds; 0 s is the newest image."""
        with self._lock:
            if not self._values:
                return np.zeros((0, 7))
            newest = self._values[-1][0]
            out = []
            for v in reversed(self._values):
                if newest - v[0] > seconds:
                    break
                out.append(v)
        out = np.array(out[::-1])
        out[:, 0] -= newest
        return out

    def current(self) -> tuple[str, int, float, float] | None:
        """(name, images saved, part of them with a pupil, seconds) of the running recording."""
        f = self._file
        if f is None:
            return None
        base = f.base if f.look.number is None else f"{self.cfg['file_prefix']}{f.look.number}"
        return base, f.count - f.unsaved, f.found / f.count if f.count else 0.0, time.perf_counter() - f.rise

    # ------------------------------------------------------------------ finishing
    def _finish_loop(self):
        while (f := self._finish.get()) is not None:
            try:
                self._complete(f)
            except Exception as error:
                self._msg(f"{f.base} could not be completed: {error}", "ERROR")

    def _complete(self, f):
        temporary = f.base
        for w in f.writers():
            try:
                w.close()
            except OSError as error:
                f.problems.append(f"the file could not be completed: {error}")
        if f.lost:
            f.problems.append(f"{f.lost} images were lost between the camera and this program")
        if f.unsaved:
            f.problems.append(f"{f.unsaved} images were not saved")
        if not f.count:
            f.problems.append("the camera gave no image while the signal was high")
        f.look.done.wait(2 * self.follower.READ_S + 1)
        number = f.look.number
        if number is None:
            f.problems.append(f"no stack ID: {f.look.why or 'the leader did not answer in time'}")
        else:
            self._rename(f, f"{self.cfg['file_prefix']}{number}")
        span = f.last_t - f.first_t
        fps = (f.count + f.lost - 1) / span if span > 0 else 0.0
        c, seconds = self.cfg, (f.fall if f.fall is not None else f.last_t or f.rise) - f.rise
        about = {"eye": c["eye"], "stack_id": number, "started": f.started.isoformat(timespec="milliseconds"),
                 "recorded_as": temporary, "computer": socket.gethostname().lower(), "seconds": round(seconds, 3),
                 "images": f.count, "images_per_s": round(fps, 3), "images_lost": f.lost, "images_not_saved": f.unsaved,
                 "images_with_pupil": f.found, "images_in_eye_file": f.images.images if f.images else 0,
                 "saved_images": c["save"], "exposure_ms": c["exposure_ms"],
                 "camera": {**c["camera"], "found": self.camera_label, "size": [self.camera.width, self.camera.height]},
                 "regions": c["regions"], "tracker": c["tracker"], "shutter_signal": self.trigger_label,
                 "tracker_error": self._tracker_error, "problems": f.problems}
        try:
            savefile.write_text(self._paths(f.base)[2], json.dumps(about, indent=1))
        except OSError as error:
            f.problems.append(f"the .json file could not be written: {error}")
        self.recordings.append({"base": f.base, "started": f.started.strftime("%H:%M:%S"), "seconds": seconds, "images": f.count,
                                "found": f.found / f.count if f.count else 0.0, "stack_id": number, "problems": list(f.problems)})
        self._msg(f"{f.base}: {f.count} images in {seconds:.1f} s" + "".join(f"; {p}" for p in f.problems) + ".",
                  "ERROR" if f.problems else "INFO")

    def _rename(self, f, name):
        if self._taken(name):
            f.problems.append(f"there are files of {name} already, they were not touched")
            return
        done = []
        try:
            for old, new in zip(self._paths(f.base)[:2], self._paths(name)):
                if old.exists():
                    savefile.replace(old, new)
                    done.append((new, old))
            f.base = name
        except OSError as error:
            f.problems.append(f"could not be renamed to {name}: {error}")
            for new, old in done:  # all files of a recording keep one name
                savefile.replace(new, old)
