"""The camera process: reads every image and saves it while the start signal is high. Nothing else may hold this up.

    camera -> [reader] -> queue --> [writer: file] -> newest image in shared memory, for the network and the window
    start signal -> [watcher] --^
    copies of the stimulation lines -> [pulses] -> engine

An image belongs to a recording if it arrived after the signal rose and before it fell. The writer waits until the watcher has looked at the
signal after the image arrived, so a busy computer changes nothing about that. Each image is saved first and only then given away, and none is
while others wait. How long images waited is told to the engine, which then lets window and network do less (room.py).

If not every image is saved (save.images: some or none), each one goes into a waiting line (frames.py, Line), first in, first out:

    [writer] -> line -> tracking -> engine: values in the file -> the image leaves the line
                  |---> it has waited too long, or its place is needed: saved here

So of every image there are the values or the image itself, also if the tracking is too slow, fails or ends. When an image leaves the line, its time is
written, and which one it is in the file with the images, if it is there. A recording is complete when all of its images have left the line.

What happens is told to the engine (engine.py), which knows the stack IDs, saves the points and gives the files their names. If the program with
the engine and the window crashes, a recording goes on until its signal falls. Then its files keep the names that they have here.
"""

from __future__ import annotations

import collections
import ctypes
import datetime
import queue
import sys
import threading
import time
from functools import partial
from pathlib import Path
from typing import NamedTuple

import numpy as np

from ... import drivers
from ..growing import Insist
from ..hangs import tell_alive
from ..workers import _high_priority, _keep_awake, _program_gone
from . import video
from .eyefile import EyeWriter, TimesWriter, ends
from .frames import Frames, Line
from .settings import pulse_inputs

FOLLOWS_S = 1.0  # the signal low for less: next file of the same recording of the Main computer
SIGNAL, HAND = "signal", "hand"  # what a file was started by


def _short_sleeps(on: bool) -> None:
    """Windows before 2018 otherwise sleeps for 16 ms, longer than the gap between two files."""
    if sys.platform == "win32":
        winmm = ctypes.WinDLL("winmm")
        (winmm.timeBeginPeriod if on else winmm.timeEndPeriod)(1)


class _File:
    def __init__(self, number: int, rise: float, level: str, save: dict):
        self.number, self.rise, self.level = number, rise, level
        self.fall: float | None = None
        self.save = save  # cfg["save"] when it began: what is changed later counts from the next one on
        self.files: dict[str, Path] = {}
        self.images: EyeWriter | video.AviWriter | None = None
        self.times: TimesWriter | None = None  # if not every image is saved
        self.count = self.lost = self.unsaved = 0
        self.waiting = 0  # in the line
        self.instead = 0  # saved because their values did not come in time
        self.first_t = self.last_t = 0.0
        self.due_t = -float("inf")  # the first image from then on is one of the few
        self.problems: list[str] = []
        self.failed = False
        self.size = None  # (width, height) of the saved images

    @property
    def bytes(self) -> int:
        return sum(file.bytes for file in (self.images, self.times) if file is not None)

    def cut(self, image: np.ndarray) -> np.ndarray:
        """The part of it that is saved."""
        x, y, w, h = self.save["region"] or (0, 0, *image.shape[::-1])
        self.size = w, h
        return image[y:y + h, x:x + w]


class _Waiting(NamedTuple):
    """An image in the line."""
    file: _File
    count: int  # in the line
    index: int  # in the recording
    t: float  # when it arrived
    due: bool  # one of the few that are saved in any case


class Recorder:
    """Works in three threads, and one more for the stimulation. send((what, value)) tells the engine:

    ("live", zero of the clock), ("came", images: number, time, file, index, time stamp of the camera of each), ("began", {...}), ("fell", file), ("ended", {...}), ("now", {...}), ("missed", why),
    ("signal", why it is not known, or an empty text), ("error", text), ("note", text), ("stopped", why), ("pulses_from", what they come from), ("pulses", (time, states)), ("pulses_lost", why)"""

    WAITING_BYTES = 1e9  # of images that wait for the disk. What comes then is not saved, so that the memory does not fill up; the recording goes on
    POLL_S = 0.002
    MISSED_S = 0.009  # not looked at the signal for so long: the gap of 10 ms between two files may have been missed
    SILENT_S = 5.0  # no image for so long is an error
    UNHEARD_S = 2.0  # the start signal cannot be known for so long: it is said
    TOLD_S = 0.2
    LAST_S = 10.0  # after Stop, a disk that takes nothing for so long is given up

    def __init__(self, camera, trigger, send, give=lambda *_, **__: None, pulse_in=None, line: Line | None = None):
        """give(image, number, t, file, index, saved, waits=): the newest image, after it was saved. index, saved: which one it is of this recording and
        in its file, from 0, else -1. waits: it is in the line. pulse_in(): the open device.PulseIn; None: no pulses are followed. line: for recordings
        that do not keep every image."""
        self.camera, self.trigger, self.send, self.give, self.pulse_in, self.line = camera, trigger, send, give, pulse_in, line
        self.tell_images = False  # also those without a time stamp of the camera, for their exposures (exposures.py)
        self.by_hand = False  # a recording without the signal
        self.longest_s = 0.0  # it goes on in a new file after this time. 0: never
        self.alone = False  # the program with the window has gone
        self.give_every_s = 0.0  # at least so long between two images that are given away. inf: none
        self.fps, self.lost, self.high = 0.0, 0, False
        self._threads: list[threading.Thread] = []
        self._pulses: threading.Thread | None = None  # not one of them: nobody waits for it
        self._halt = threading.Event()
        self._numbers = 0
        self._file: _File | None = None
        self._over: collections.deque[_File] = collections.deque()  # their signal fell, and images of them may still wait. Oldest first
        self._waiting: collections.deque[_Waiting] = collections.deque()  # oldest first
        self._fell: float | None = None  # when the signal of the last recording did
        self._insist = Insist(lambda text: self.send(("note", text)), self._nobody_waits, "The images of the behaviour camera", give_up_s=self.LAST_S)

    def _nobody_waits(self) -> bool:
        """For the disk to come back: listening was stopped, or the program with the window has gone."""
        return self._halt.is_set() or self.alone

    @property
    def listening(self) -> bool:
        return any(t.is_alive() for t in self._threads)

    @property
    def goes_on(self) -> bool:
        """A recording of the start signal is being saved, or its next file may follow. Not one by hand: only the window can end that."""
        f, fell = self._file, self._fell
        return f is not None and f.level == SIGNAL and not f.failed or fell is not None and time.perf_counter() - fell < FOLLOWS_S

    def listen(self, folder: Path, save: dict) -> None:
        """save: cfg["save"]"""
        self.folder = Path(folder)
        self.use(save)
        self.fps, self.lost, self.high, self.by_hand = 0.0, 0, False, False
        self._changes: collections.deque = collections.deque()  # (time, SIGNAL | HAND | "", was it seen before), oldest first
        self._looked = 0.0  # the signal is known up to this time
        self._file = self._fell = None
        self._came: list[tuple] = []
        self._zero = time.perf_counter()  # of the clock in the files
        self._halt = halt = threading.Event()
        images: queue.Queue = queue.Queue()
        self._taken = self._done = 0  # images that the reader has put into the queue, and that the writer has taken out of it
        self.trigger.start()
        self.camera.start()
        self.send(("live", self._zero))
        self._threads = [threading.Thread(target=work, args=args, name=name, daemon=True) for work, args, name in (
            (self._watch_timed if self.trigger.timed else self._watch, (halt,), "watch signal"), (self._read, (halt, images), "read camera"), (self._write, (halt, images), "write"))]
        for t in self._threads:
            t.start()
        if self.pulse_in is not None and not (self._pulses and self._pulses.is_alive()):
            self._pulses = threading.Thread(target=self._follow_pulses, args=(halt,), name="watch stimulation", daemon=True)
            self._pulses.start()

    def use(self, save: dict) -> None:
        """Another cfg["save"], from the next recording on."""
        if save["format"] == "avi":
            video.library()  # loaded now, not when the first image waits for it
        self.save = save

    def stop(self) -> None:
        """A running recording ends here and is kept. Returns at once."""
        self._halt.set()

    def join(self, seconds: float = 30) -> None:
        for t in self._threads:
            t.join(seconds)
        if self._pulses is not None:
            self._pulses.join(2)

    # ------------------------------------------------------------------ the signal
    def _watch(self, halt):
        before, why = None, None
        _short_sleeps(True)
        try:
            while not halt.is_set():
                now = time.perf_counter()
                high = self.trigger.read()
                if high:
                    self.by_hand = False  # the signal goes before
                    if self.high and before is not None and now - before > self.MISSED_S:
                        self.send(("missed", "a short gap of the signal may have been missed, because the computer was busy"))
                level = SIGNAL if high else HAND if self.by_hand else ""
                if level != why:
                    self._changes.append((now, level, why is not None))
                    why = level
                self.high = high
                self._looked = before = now
                time.sleep(self.POLL_S)  # not halt.wait: on Windows that takes 16 ms
        except Exception as error:
            self.send(("error", f"Not listening any more: the start signal cannot be read: {error or type(error).__name__}"))
            halt.set()
        finally:
            self._looked = float("inf")  # nothing more will come
            _short_sleeps(False)

    def _watch_timed(self, halt):
        """For a start signal whose changes come a little later, with their times. The writer waits until the signal is known at the time of an image."""
        why, newest, high = None, 0.0, False  # newest: time of the last change
        unheard, told = None, False
        _short_sleeps(True)

        def change(t, level, seen):
            nonlocal why, newest
            if level != why:
                newest = max(newest, t)
                self._changes.append((newest, level, seen))
                why = level

        try:
            while not halt.is_set():
                now = time.perf_counter()
                changes, known, problem, gap = self.trigger.look()
                if gap and self.high:
                    self.send(("missed", "changes of the signal may have been missed, because the auxiliary recorder was not heard for a while"))
                for t, high, seen in changes:
                    self.by_hand = self.by_hand and not high  # the signal goes before
                    change(t, SIGNAL if high else HAND if self.by_hand else "", seen)
                self.by_hand = self.by_hand and not high
                # while it is not known it stays as it was: nothing ends a recording but the signal
                change(known, SIGNAL if high else HAND if self.by_hand else "", True)
                self.high = high
                self._looked = max(self._looked, known)
                unheard = (unheard or now) if problem else None
                if told != (late := unheard is not None and now - unheard > self.UNHEARD_S):
                    told = late
                    self.send(("signal", problem))
                time.sleep(self.POLL_S)
        except Exception as error:
            self.send(("error", f"Not listening any more: the start signal cannot be read: {error or type(error).__name__}"))
            halt.set()
        finally:
            self._looked = float("inf")  # nothing more will come
            _short_sleeps(False)

    # ------------------------------------------------------------------ the stimulation
    def _follow_pulses(self, halt):
        """Whatever happens here, the recording goes on."""
        device = None
        try:
            device = self.pulse_in()
            device.start()
            self.send(("pulses_from", device.label))
            while not halt.is_set():
                states, now = device.read(), time.perf_counter()
                if states:
                    self.send(("pulses", (now, states)))
                time.sleep(self.POLL_S)
        except Exception as error:
            self.send(("pulses_lost", str(error) or type(error).__name__))
        finally:
            try:
                if device is not None:
                    device.stop()
            except Exception as error:
                self.send(("pulses_lost", str(error) or type(error).__name__))

    # ------------------------------------------------------------------ the camera
    def _read(self, halt, images):
        reason, last = "", time.perf_counter()
        try:
            while not halt.is_set():
                got = self.camera.read()
                stamp = self.camera.stamp
                now = time.perf_counter()
                if got is None:
                    if now - last > self.SILENT_S:
                        raise RuntimeError(f"no image for {self.SILENT_S:g} s")
                    continue
                last = now
                if (self._taken - self._done) * got[0].nbytes > self.WAITING_BYTES:
                    got = (None, *got[1:])
                else:
                    self._taken += 1
                images.put((*got, stamp))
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
                self.send(("error", f"Not listening any more, the camera: {reason}"))

    # ------------------------------------------------------------------ writing
    def _write(self, halt, images):
        before, times, told = None, collections.deque(maxlen=60), 0.0
        late, given = 0.0, -1e9
        held = 0  # images that came while the signal was not known yet: they do not wait for the disk
        reason = ""
        try:
            while True:
                self._settle()
                try:
                    got = images.get(timeout=0.2)
                except queue.Empty:
                    self._follow_signal(time.perf_counter() - 0.5)  # an image from before that would be here
                    continue
                if isinstance(got, str):
                    reason = got
                    break
                image, number, t, stamp = got  # image None: there was no memory for it
                self._done += image is not None
                since, held = t, max(0, held - 1)
                if self._looked < t:
                    while self._looked < t:
                        time.sleep(0.0005)
                    if self.trigger.timed:
                        since, held = time.perf_counter(), images.qsize()
                self._follow_signal(t)
                missing = 0 if before is None else max(0, number - before - 1)
                before = number
                self.lost += missing
                f = self._file
                saved = self._save(f, image, number, t, missing) if f is not None else -1
                late = max(late, time.perf_counter() - max(since, t))
                if self.tell_images or stamp is not None and f:
                    self._came.append((number, t, f.number if f else 0, f.count - 1 if f else -1, stamp))
                if image is not None and images.qsize() <= held and t - given >= self.give_every_s:
                    given = t
                    self.give(image, number, t, f.number if f else 0, f.count - 1 if f else -1, saved, waits=f is not None and f.save["images"] != "all")
                times.append(t)
                if t - told > self.TOLD_S:
                    told = t
                    self.fps = (len(times) - 1) / max(times[-1] - times[0], 1e-6)
                    self.send(("now", {"t": t, "fps": self.fps, "lost": self.lost, "high": self.high, "by_hand": self.by_hand,
                                       "images": f.count if f else 0, "bytes": f.bytes if f else 0, "instead": f.instead if f else 0,
                                       "waiting": images.qsize(), "late": late, "clock": self.camera.clock}))
                    late = 0.0
                    self._tell_came()
            self._follow_signal(float("inf"))
            if self._file is not None:
                self._file.problems.append(f"ended before the signal went low: {reason or 'listening was stopped'}")
                self._end(None)
            while self._over:  # the values of the last images are on their way
                time.sleep(0.005)
                self._settle()
        except Exception as error:  # not expected: nothing is saved from here on, so it has to be seen
            self.send(("error", f"Recording has failed: {type(error).__name__}: {error}"))
            reason = reason or str(error)
            halt.set()
            self._waiting.clear()
            for f in (*self._over, *([self._file] if self._file is not None else [])):
                f.problems.append(f"incomplete: {error}")
                f.waiting = 0
            if self._file is not None:
                self._end(None)
            self._settle()
        finally:
            self.send(("stopped", reason))

    def _follow_signal(self, until: float) -> None:
        """Begin and end recordings for the changes of the signal up to this time."""
        while self._changes and self._changes[0][0] <= until:
            t, level, seen = self._changes.popleft()
            if self._file is not None:
                self._end(t)
            if level:
                self._begin(t, level, seen)
        f = self._file
        if f is not None and f.level == HAND and 0 < self.longest_s <= until - f.rise < float("inf"):
            self._end(until)
            self._begin(until, HAND, True)

    def _begin(self, t, level, seen):
        self._numbers += 1
        f = self._file = _File(self._numbers, t, level, self.save)
        endings = ends(f.save)
        if level == SIGNAL and not seen:
            f.problems.append("the signal was high already when listening started")
        started, n = datetime.datetime.now(), 0
        while f.images is None and f.times is None and not f.failed:
            n += 1
            base = f"behaviour_{started:%Y%m%d_%H%M%S}" + (f"_{n}" if n > 1 else "")
            f.files = files = {what: self.folder / f"{base}{end}" for what, end in endings.items()}
            if any(file.exists() for file in files.values()):
                continue
            try:
                if f.save["images"] != "all":
                    f.times = self._insist(partial(TimesWriter, files["times"]), self.folder)  # that for images is made when there is one
                elif f.save["format"] == "avi":
                    f.images = self._insist(partial(video.AviWriter, files["images"], files["times"], self.fps, f.save["quality"]), self.folder)
                else:
                    f.images = self._insist(partial(EyeWriter, files["images"]), self.folder)
            except FileExistsError:
                continue
            except OSError as error:
                self._failed(f, base, error)
        f.base = base
        self.send(("began", {"file": f.number, "folder": str(self.folder), "base": base, "save": f.save, "rise": t, "seen": seen, "by_hand": level == HAND,
                             "unix_ns": time.time_ns() - int(1e9 * (time.perf_counter() - t)), "follows": self._fell is not None and t - self._fell <= FOLLOWS_S, "started": started}))

    def _failed(self, f, base, error):
        f.failed = True
        f.problems.append(f"writing failed: {error}")
        self.send(("error", f"{base} cannot be written, images are being lost: {error}"))

    def _save(self, f, image, number, t, missing) -> int:
        """Which one it is in the file, -1: it is not in it, or it waits in the line."""
        if f.count:
            f.lost += missing
        else:
            f.first_t = t
        f.last_t = t
        f.count += 1
        if image is None:
            if not f.failed and not f.unsaved:
                self.send(("error", f"{f.base}: images are being lost, writing them to the disk is too slow."))
            f.unsaved += 1
            return -1
        part = f.cut(image)
        if f.save["images"] == "all":
            return self._store(f, part, f.count - 1, t)
        due = f.save["images"] == "some" and t >= f.due_t
        if due:
            f.due_t = t + float(f.save["some_every_s"])
        count = self.line.put(image, number, t, f.number, f.count - 1, waits=True)  # its place is free: _settle() has run since the last one
        self._waiting.append(_Waiting(f, count, f.count - 1, t, due))
        f.waiting += 1
        return -1

    def _store(self, f, image, index, t) -> int:
        """Into the file with the images. Which one it is there, -1: that was not possible."""
        if not f.failed:
            try:
                if f.images is None:
                    f.images = self._insist(partial(EyeWriter, f.files["images"]), self.folder)
                self._insist(partial(f.images.write, image, *self._ms(f, t), index), self.folder)
                return f.images.images - 1
            except (OSError, RuntimeError) as error:  # RuntimeError: of the video
                self._failed(f, f.base, error)
        f.unsaved += 1
        return -1

    def _ms(self, f, t) -> tuple[float, float]:
        """Since the start signal rose, and on the clock of the files."""
        return 1000 * (t - f.rise), 1000 * (t - self._zero)

    def _settle(self) -> None:
        """Images leave the line, oldest first, and recordings that are over are completed."""
        while self._waiting:
            f, count, index, t, due = self._waiting[0]
            followed = self.line.is_done(count)
            if not followed and not self.line.must_go(count, t):
                break
            saved = self._store(f, f.cut(self.line.image(count)), index, t) if due or not followed else -1
            f.instead += saved >= 0 and not followed
            if not f.failed:
                try:
                    self._insist(partial(f.times.write, saved, index, *self._ms(f, t)), self.folder)
                except OSError as error:
                    self._failed(f, f.base, error)
            f.waiting -= 1
            self._waiting.popleft()
        while self._over and not self._over[0].waiting:
            self._complete(self._over.popleft())

    def _tell_came(self):
        if self._came:
            self.send(("came", self._came))
            self._came = []

    def _end(self, fall):
        """Its signal fell. It is complete when none of its images waits any more."""
        f = self._file
        self._tell_came()
        if f.level == SIGNAL:
            self._fell = fall
        self._file, f.fall = None, fall
        self._over.append(f)
        self.send(("fell", f.number))
        self._settle()

    def _complete(self, f):
        for file in (f.images, f.times):
            try:
                if file is not None:
                    file.close() if f.failed else self._insist(file.close, self.folder)
            except OSError as error:
                f.problems.append(f"the file could not be completed: {error}")
        self.send(("ended", {"file": f.number, "fall": f.fall, "images": f.count, "saved": f.images.images if f.images else 0, "instead": f.instead, "lost": f.lost,
                             "unsaved": f.unsaved, "size": f.size, "first_t": f.first_t, "last_t": f.last_t, "problems": f.problems}))


def camera_worker(cfg: dict, commands, messages, new_image) -> None:
    """commands: ("open",), ("listen", folder, cfg["save"], Frames.shared, Line.shared), ("save", cfg["save"]), ("stop",),
              ("by_hand", on, seconds of the longest file, 0: no limit), ("exposure", ms), ("give", at least so many seconds between two images),
              ("signal", on) for a simulated start signal, ("edges", changes, known) for that of the program around it, ("quit",)
    messages: those of Recorder, ("alive", None) every second, ("opened", {...}), ("not_opened", [why]), ("exposure", ms), ("closed", problem)"""
    _high_priority()
    camera = trigger = pulses = recorder = frames = line = None
    alone = False  # the program with the window has gone

    def send(message):
        if not alone:
            messages.put(message)

    def pulse_in():
        """Tried again with every listen command, if it could not be opened."""
        nonlocal pulses
        if pulses is None:
            pulses, _, _ = drivers.connect(cfg, "pulse_in")
        return pulses

    def open_devices():
        nonlocal camera, trigger, recorder
        problems = []
        for kind, words in (("trigger_in", "The start signal cannot be read"), ("behaviour_camera", "The camera cannot be used")):
            if (trigger if kind == "trigger_in" else camera) is not None:
                continue
            try:
                device, _, _ = drivers.connect(cfg, kind)
            except Exception as error:
                problems.append(f"{words}: {error or type(error).__name__}")
                continue
            if kind == "trigger_in":
                trigger = device
            else:
                camera = device
        if problems:
            send(("not_opened", problems))
            return
        there = cfg["hardware"]["pulse_in"] != drivers.NONE and pulse_inputs(cfg, drivers.is_simulated(cfg, "pulse_in"))
        recorder = Recorder(camera, trigger, send, pulse_in=pulse_in if there else None)
        recorder.tell_images = bool(str(cfg["exposures"]["channel"]).strip())
        send(("opened", {"camera": camera.label, "trigger": trigger.label, "width": int(camera.width), "height": int(camera.height),
                         "exposure_range": camera.exposure_range()}))

    tell_alive(lambda: send(("alive", None)))
    open_devices()
    while True:
        try:
            command, *values = commands.get(timeout=1)
        except queue.Empty:
            if alone := alone or _program_gone():
                if getattr(trigger, "wire", None):
                    trigger.wire = False  # simulated: it came from the program
                if recorder is None or not recorder.goes_on:
                    break
                recorder.alone, recorder.give_every_s = True, float("inf")  # nobody looks at the images any more
            continue
        try:
            if command == "quit":
                break
            if command == "open" and recorder is None:
                open_devices()
            elif recorder is None:
                continue
            elif command == "listen" and not recorder.listening:
                if frames is None:
                    frames, line = Frames(*values[2], new_image), Line(*values[3], new_image)
                    recorder.give, recorder.line = frames.put, line
                _keep_awake(True)
                recorder.listen(values[0], values[1])
            elif command == "stop":
                recorder.stop()
                _keep_awake(False)
            elif command == "save":
                recorder.use(values[0])
            elif command == "by_hand":
                if values[0]:
                    recorder.longest_s = values[1]
                recorder.by_hand = values[0]
            elif command == "signal":
                trigger.wire = bool(values[0])
            elif command == "edges":
                trigger.tell(*values)
            elif command == "exposure":
                send(("exposure", camera.set_exposure(values[0])))
            elif command == "give":
                recorder.give_every_s = values[0]
        except Exception as error:
            send(("error", f"The camera process: {error or type(error).__name__}"))
            if command == "listen":
                send(("stopped", str(error)))
    problem = ""
    try:
        if recorder is not None:
            recorder.stop()
            recorder.join()
        for device in (camera, trigger, pulses):
            if device is not None:
                device.close()
    except Exception as error:
        problem = str(error) or type(error).__name__
    for memory in (frames, line):
        if memory is not None:
            memory.close()
    if _program_gone():
        messages.cancel_join_thread()  # nobody reads the messages any more
    else:
        send(("closed", problem))
