"""The engine of the ephys page: the one object that the GUI (or a script) talks to. No Qt in here.

It records from a cell (or any other signals) on an NI board, and gives current or voltage and light pulses; or it records from electrodes on
the headstages of an Open Ephys board or an XDAQ. It looks for events in the signals while they come in, and answers them (closed loop). What
must not wait is in a process of its own, core.py. This object gives the commands, knows the names and stack IDs, and completes the files.

    board <-> [process: core.py] <- commands, messages -> [this engine] <-> window
                     |-> raw data and events on the disk, under a temporary name
                     |-> shared memory: the last samples, for the window

Recordings are started by another program (started_by: trigger) or here. With the trigger it is a listener like the auxiliary recorder: it gets
"pyRIS start trigger in" and reads the stack ID that the main program has written. Started here it is the main program: it takes the stack ID,
writes it for the listeners, and gives "pyRIS start trigger out".

Files of a recording S1-T350012: S1-T350012_patch.dat, .npy and .oebin in the save folder (oefile.py; for electrodes _EEG or _LFP, as file_ending
says, and the digital inputs), and in the records folder S1-T350012_patch_events.csv with everything that was found and done,
S1-T350012_patch_estim.csv with every pulse that was given, and S1-T350012_patch_ephys.json with all settings. The ending is in every name, so that
patch clamp, EEG and the images of one stack ID can be in the same folders.

What must not cost raw data: nothing beside them does (core.py). If the board of the electrodes stops by itself, it is opened again and listening goes
on; if the process dies, the files are completed here.

Script use:
    eng = EphysEngine(load_config("rigs/rig4-ephys/rig.yaml")); eng.wait_ready()
    eng.listen(); ...; eng.stop(); eng.shutdown()
"""

from __future__ import annotations

import copy
import datetime
import gc
import json
import math
import multiprocessing as mp
import queue
import re
import socket
import sys
import threading
import time
from collections import deque
from multiprocessing import shared_memory
from pathlib import Path

import numpy as np

from ... import drivers
from .. import enforced, journal, savefile, stackid
from ..auxrec.follower import Follower
from ..config import START_OUT, resolve_path, rig_name, save_session
from ..endings import raw_ending
from ..files import SPACE, check_folders, file_minutes, record_folder, records_folder
from ..function_generator import START_HZ, START_MS, TRAIN_S, Limits, problem, words
from ..hangs import HangWatch
from ..journal import commands
from ..manipulator import Manipulator, has_one
from ..notes import Notes
from ..shutdown import Checklist, NotUsed, end_process, wait_for
from ..startup import StartsUp
from ..stim.rows import Row, forms_of, name_of
from . import amplifier, brainvision
from .around import KEPT, PULSES, Around, Came
from .core import DISK, MAY_GO_ON, START_LINE, SYNC_LINE, TEST_S, Given, run
from .drawing import Drawing
from .drive import Drive
from .oefile import endings, repair
from .protocol import command_hz, holding_volts, locate, protocol_volts, pulses, seal_volts, seen
from .series import Series
from .settings import COMMAND, board, check, electrodes, kind, of_person, sample_type, uses_lines
from .host import called, needs, source_of
from .stim import EphysStim
from .units import Numbers, Units
from .view import Band, Held, Samples, usable

SHOWN_S = 60.0  # kept for the display
SWITCH_S = 1e-4  # so long another thread of the process of the board may go on when the one that reads wants to
AROUND_S = 0.02  # at most so long at once for the means around an event, which are made beside everything else
SHOWN_PULSES = 100_000
SHOWN_BYTES = 200e6
REACH_S = 0.25  # the true start of a waveform is looked for so far around the one that the program knows
LIVE = ("person_stimuli", "event_detectors", "closed_loop", "command", "recorder", "storage", "trigger", "seal", "protocol", "reference", "stimulator",
        "file_ending", "tetrode_drive")  # may be changed while listening
ARMED = "Stimulation is armed. Disarm it first."


def _process(cfg, pipe, name, shape, dtype) -> None:
    from ..workers import _high_priority, _keep_awake, _program_gone
    _high_priority()
    first_of_all()
    _keep_awake(True)  # Windows must not put the computer to sleep while a cell is held
    memory = shared_memory.SharedMemory(name=name)
    try:
        run(cfg, pipe, _views(memory, shape, dtype), _program_gone)
    finally:
        memory.close()


def first_of_all() -> None:
    """For a process that has nothing but the board: its first thread, which reads and answers, goes before the others, that write and tell."""
    sys.setswitchinterval(SWITCH_S)
    gc.disable()  # it stops everything for some ms now and then; core.run() does it whenever listening starts
    if sys.platform == "win32":
        try:
            import ctypes
            THREAD_PRIORITY_HIGHEST = 2
            k = ctypes.windll.kernel32
            k.GetCurrentThread.restype = ctypes.c_void_p
            k.SetThreadPriority(ctypes.c_void_p(k.GetCurrentThread()), THREAD_PRIORITY_HIGHEST)
        except Exception:
            pass


def _views(memory, shape, dtype) -> tuple[np.ndarray, np.ndarray]:
    return np.ndarray(shape, dtype, memory.buf, 8), np.ndarray(1, np.int64, memory.buf)


@commands(but=("wait_ready", "leader_state", "folder", "folder_text", "use_folder", "needs", "latest", "stim_rows", "last_protocol", "settle", "signal", "events_to_look_at", "look_around",
               "outputs"))
class EphysEngine(StartsUp):
    PROCESS = True  # False (tests): the core runs in a thread of this process
    # what ending in the middle of a recording, or a start shortly before, does to a file
    NO_FAULT = ("listening was stopped", "listening started", "listening had only just started")
    ANSWER_S = 15.0  # the process answers a command within this
    HANGS_S = 30.0  # so long without a sample while it listens: the driver of the board does not return, see hangs.py
    LISTEN_S = 60.0  # and the start of the board
    LOOK_S = 5.0
    FIRST_S = 5.0  # a recording that this board is to start has begun within this, and the program around it follows within this
    TRIES, OPEN_S = 3, 60.0  # to open the board again after its process has died
    WAITS_S = (1.0, 5.0, 20.0)  # before each try to listen again after the board has stopped by itself
    GOOD_S = 60.0  # a board that went on for so long afterwards gets all these tries again
    STUCK_S = 20.0  # when the program is closed: no sample was written for so long
    DISK_S = 30.0  # the free space is looked at so often during a recording
    IMPEDANCE_S = 120.0  # and the impedances, one electrode after the other, within this
    LEFT = " The command output may still have its last value."

    def __init__(self, cfg: dict, host=None, main=None):
        """host: host.Host, if this is the page ephys of another program. main: gives the engine of the board that starts the recordings of this one, if both
        are open in one window without imaging (gui/mixed_window.py). With real devices they have only a wire and the file with the stack ID in common."""
        self.main, self.told = main, None  # told: the stack IDs of the last recording that was started here, as stackid.read_current gives them
        self.cfg, self.host, self.source = cfg, host, source_of(cfg)
        cfg["closed_loop"]["on"] = False  # each day begins with nothing on, whatever was on when the program was closed
        self.cell = kind(cfg) == "patch"
        if self.cell:
            cfg["command"].update(holding_pa=0.0, holding_mv=0.0)
        self.log: list[tuple] = []
        self.alarms: deque = deque()  # critical warnings that the window has not shown yet
        self.recordings: list[dict] = []  # since the start, oldest first
        self.notes = Notes("ephys", self._msg)
        self.events: list[dict] = []  # newest last, for the window
        self.given: list[Given] = []  # pulses that began since the start of listening, the last ones
        self._longest = 0  # of them, in samples
        self._came: deque[Came] = deque(maxlen=KEPT)  # events, spikes and pulses since the start of listening
        self.found: dict[str, int] = {}  # by each detector, since the start of listening
        self._units: dict[str, Units] = {}  # of each detector that sorts spikes, once its units are known
        self.spike: tuple | None = None  # see look_at_spike
        self._last_on: dict[str, int] = {}  # of the pulses of each line
        self._look_at: tuple | None = None  # what look_around() wants
        self._looked: str | None = None  # what the means are of
        self._around: Around | None = None
        self.label = self.device_error = ""
        self.starting, self.listening, self._ending = True, False, False
        self._core_ends = False  # it was told to: its end is not unexpected
        self._state = threading.Lock()  # for `listening` and _stops: the times that it has ended
        self._again = threading.Lock()  # only one thread lets it begin again; _handled: the stops that it has taken care of
        self._stops = self._handled = self._tried = 0  # _tried: how often it was to begin again since the board was good
        self._came_back = -math.inf  # when it did
        self._armed: dict | None = None  # the protocol that was started last
        self.now: dict = {}  # what the core has told last
        self.current = ""  # base name of the running recording
        if host and (records := host.records()):
            cfg["records_folder"] = str(records)
        self.simulated = cfg["_simulated"] = drivers.is_simulated(cfg, kind(cfg))
        self.rate, self.digital = float(board(cfg)["sample_rate_hz"]), 0
        self._use_scale(np.ones(len(cfg["channels"])))
        self.about: dict = {}  # what a board for electrodes has found and set
        self.limits: tuple = (None, None)  # BoardLimits of the output for the command, InputLimits
        self.impedances: dict = {}  # name of the channel: (ohm, degrees), as measured last
        self.shunts: list = []  # measured with them: (name, the other name or GROUND, how much of the voltage of one is also at the other, 0 to 1)
        self.measuring = False  # impedances
        self._loading = False  # listening stops for a moment, to get the stimulator ready
        self._tests: dict = {}  # outputs that were switched on by hand: until when (time.monotonic())
        self._leader = None  # of the simulated leader
        self._files: dict = {}  # number: what is known about a recording
        self._protocols: list[dict] = []  # since the start of listening
        self._series: Series | None = None  # the recording that was started here, with its stack IDs
        self._changes = False  # its next file begins in a moment
        self._answers: dict = {}
        self._asked = 0
        self._send = threading.Lock()
        self._finish: queue.Queue = queue.Queue()
        self._finisher = threading.Thread(target=self._finish_loop, name="finish files", daemon=True)
        self._finisher.start()
        self.follower = Follower(self._ask_leader)
        self._halt = threading.Event()
        self._over = threading.Event()  # nothing is to be opened again: Stop was pressed, or the program is being closed
        self._disk_at, self._disk_told = 0.0, ""
        self._saves_to = self.folder()
        self._looked_for_old = False
        self._watch: HangWatch | None = None
        self._heard = self._fewer = 0.0  # when the core has told last that it still writes, and that it has less to write than before
        self._waiting = 0
        self.drawing = Drawing(cfg, self._msg)  # what the windows may draw while the closed loop is on
        self.manipulator = Manipulator(cfg, self._msg, quiet=lambda: bool(self._files), alarm=self.alarms.append) if has_one(cfg) else None
        self.drive = None if self.cell else Drive(cfg, self._msg, host)  # the log of tetrodes that are turned by hand
        self._tip: dict | None = None  # where the tip was when the program was closed
        self.stim = EphysStim(self)
        self._pipe = self._core = self._memory = None
        self.reading = threading.Lock()  # held by another thread than that of the window while it reads the memory: reading what is closed ends the whole program
        self.amplifier: amplifier.Amplifier | None = None  # one that tells its settings
        self.amplifier_wrong = ""  # what cannot be used of what it tells
        self._amplified: list[tuple] = []  # since the start of listening: (sample, what it told)
        self._changing = threading.RLock()  # it changes the settings, and so does the window
        self._start_core()
        self.person = None
        if of_person(cfg):
            from ..person.engine import PersonStimuli, has_one as has_stimuli  # with the virtual reality: no other setup needs it
            self.person = PersonStimuli(cfg, self._msg, self._mark, self) if has_stimuli(cfg) else None
        self._led = self.simulated and (main is not None or host is not None and cfg["started_by"] == "trigger")
        if self._led:
            threading.Thread(target=self._follow_host, name="start trigger", daemon=True).start()
        if self.cell and amplifier.has_one(cfg):
            self.amplifier = amplifier.Amplifier(cfg, self._amplifier_said, self._msg)

    # ------------------------------------------------------------------ the process
    def _follow_host(self) -> None:
        """Simulated boards have no wire with the start trigger: they get it here."""
        told = None
        while not self._ending:
            now = self.host.running() if self.host else self.main().runs, self._core
            if now != told and not self.starting and not self.device_error:
                try:
                    self._ask("lead", now[0], wait=False)
                    told = now
                except RuntimeError:  # just closing, or opened again
                    pass
            time.sleep(0.01)

    @property
    def leader_file(self) -> Path | None:
        name = str(self.host and self.host.cfg.get("current_stack_id_file") or self.cfg["current_stack_id_file"] or "").strip()
        return resolve_path(self.cfg, name) if name and not self.simulated else None

    def _start_core(self, again: bool = False) -> None:
        """again: listening begins again after the board has stopped by itself, so the command to a cell goes to its holding value, not to 0."""
        self.starting, self.device_error, self.label = True, "", ""
        self.stim.armed.clear()  # the board forgets what it was ready for
        self._tests.clear()
        self._ready = threading.Event()
        try:
            check(self.cfg)
        except ValueError as error:
            self._failed(str(error))
            return
        cfg = copy.deepcopy({k: v for k, v in self.cfg.items() if not k.startswith("_")})
        cfg.update({k: self.cfg[k] for k in ("_simulate", "_simulated") if k in self.cfg}, _led=self.host is not None or self.main is not None)
        cfg["_folder"], cfg["_records"] = str(self.folder()), str(records_folder(self.cfg))
        if self.cell and again:
            try:
                cfg["_rest"] = holding_volts(self.cfg)
            except ValueError:  # the input for the command is off at the amplifier
                pass
        channels, dtype = len(cfg["channels"]), np.dtype(sample_type(cfg))
        n = int(min(SHOWN_S * float(board(cfg)["sample_rate_hz"]), SHOWN_BYTES / dtype.itemsize / channels))
        self._drop_memory()
        self._memory = shared_memory.SharedMemory(create=True, size=8 + dtype.itemsize * n * channels)
        self._ring, self._at = _views(self._memory, (n, channels), dtype)
        self._at[0] = 0
        self._pipe, other = mp.Pipe()
        if self.PROCESS:
            self._core = mp.get_context("spawn").Process(target=_process, name="pyris-ephys", daemon=True,
                                                         args=(cfg, other, self._memory.name, self._ring.shape, dtype))
        else:
            self._core = threading.Thread(target=run, name="pyris-ephys", daemon=True, args=(cfg, other, (self._ring, self._at)))
        self._core.start()
        if self.PROCESS:
            other.close()  # so that the end of the process is noticed
        self._watch = watch = HangWatch(self._core, self._hangs) if self.PROCESS else None
        threading.Thread(target=self._hear, args=(self._pipe, watch), name="hear the core", daemon=True).start()

    def _drop_memory(self) -> None:
        memory, self._memory = self._memory, None
        if memory is not None:
            with self.reading:
                self._ring = np.zeros((0, len(self.cfg["channels"])), np.int16)
                self._at = np.zeros(1, np.int64)
                try:
                    memory.close()
                    memory.unlink()
                except (OSError, BufferError):
                    pass

    def _ask(self, name: str, *args, wait: bool = True, within: float = ANSWER_S):
        """A command for the core. RuntimeError with its reason if it was not done."""
        if self.starting or self.device_error or self._core is None:
            raise RuntimeError(self.device_error or "The board is not connected yet.")
        answer = queue.Queue()
        with self._send:
            self._asked += 1
            number = self._asked
            if wait:
                self._answers[number] = answer
            try:
                self._pipe.send((number if wait else 0, name, args, time.monotonic() + within if wait else float("inf")))
            except (OSError, ValueError):
                raise RuntimeError("The program that reads the board has ended.") from None
        if not wait:
            return None
        try:
            value, error = answer.get(timeout=within)
        except queue.Empty:
            raise RuntimeError("The program that reads the board does not answer.") from None
        finally:
            self._answers.pop(number, None)
        if error:
            raise RuntimeError(error)
        return value

    def _hangs(self) -> None:
        self._msg("The program that reads the board does not answer: it is ended.", "ERROR")

    def _hear(self, pipe, watch: HangWatch | None = None) -> None:
        closed = None
        while True:
            try:
                kind, content = pipe.recv()
            except (EOFError, OSError):
                break
            if watch is not None and not (kind == "alive" and content > self.HANGS_S and self.listening):
                watch.heard()
            if kind == "closed":
                closed = content
                if not self.PROCESS:
                    break
                continue
            try:
                getattr(self, f"_on_{kind}")(content)
            except Exception as error:
                self._msg(f"{type(error).__name__}: {error}", "ERROR")
        if watch is not None:
            watch.close()
        self._closed = closed
        for answer in list(self._answers.values()):
            answer.put((None, "The program that reads the board has ended."))
        if pipe is self._pipe and closed is None and not self._ending and not self._core_ends:
            armed, listened = bool(self.stim.armed), self.listening
            stop = self._no_longer()
            self.now, self.current = {}, ""
            for number in list(self._files):
                self._died(number)
            self._end_series()
            self._failed("The program that reads the board has ended unexpectedly." + self.LEFT * self.cell
                         + (" It is started again now." if listened else " Switch the external command off at the amplifier, then press Connect."
                            if self.cell else " Press Connect."))
            if armed:
                self._open_again()
            if listened:
                self._listen_again(stop)
            return
        self._ready.set()

    def _open_again(self) -> None:
        """The stimulator goes on by itself with what it was doing. Opening it again ends that."""
        self._msg("Stimulation was armed: the board is opened again now, which ends any current.", "WARN")
        for _ in range(self.TRIES):
            self.connect()
            self._ready.wait(self.OPEN_S)
            if not self.starting and not self.device_error:
                return
            time.sleep(1)
        self._msg(MAY_GO_ON, "ERROR")

    def _died(self, number: int) -> None:
        """The process has ended in the middle of this recording. What it had written is there."""
        f = self._files[number]
        self._on_ended((number, {"fall": None, "problems": ["the program that reads the board ended in the middle of the recording"], "stimulation": [],
                                 "samples": None, "missing": 0}))
        if f["look"] is None:
            return
        f["look"].fell.set()

    def _no_longer(self) -> int:
        """It does not listen any more. Returns the how manieth time that is."""
        with self._state:
            self.listening = False
            self._stops += 1
            self._halt.set()
            return self._stops

    def _listen_again(self, stop: int) -> None:
        """The board has stopped by itself. The recording has ended there; the next one must not be lost as well, and a cell needs its holding value. In a
        thread that may wait."""
        waits = (*[0.0] * self.cell, *self.WAITS_S)
        with self._again:
            if stop <= self._handled:  # it came while another thread was trying already
                return
            if time.monotonic() - self._came_back > self.GOOD_S:
                self._tried = 0
            while self._tried < len(waits):
                self._tried += 1
                if self._over.wait(waits[self._tried - 1]) or self.listening:
                    return
                self._handled = self._stops
                try:
                    with self._changing:
                        if self._over.is_set() or self.listening:
                            return
                        self._end_core(again=True)
                        self._start_core(again=True)
                    self._ready.wait(self.OPEN_S)
                    if self.device_error or self.starting:
                        continue
                    self._start_listening()
                    self._came_back = time.monotonic()
                    self._msg("Listening again. Look at the last recording: it ended when the board stopped."
                              + " The command is at its holding value; what else the cell got has ended." * self.cell, "WARN")
                    return
                except (RuntimeError, ValueError) as error:
                    self._msg(f"Listening could not begin again: {error}", "WARN")
            self._handled = self._stops
            self._msg("The board does not come back: nothing is recorded any more. Look at its cable, then press Connect and Listen."
                      + self.LEFT * self.cell, "ERROR")

    def _failed(self, why: str) -> None:
        self.device_error = why
        self.starting = False
        self._ready.set()
        self._msg(f"The board cannot be used: {why}", "ERROR")

    # ------------------------------------------------------------------ messages of the core
    def _on_ready(self, label):
        self.label, self.starting = label, False
        self._msg(f"Connected: {label}.")  # some are named in the plural
        self._ready.set()

    def _on_about(self, content):
        self.about = content
        self.rate = content.get("sample_rate_hz", self.rate)

    def _on_limits(self, limits):
        self.limits = limits

    def _on_unarmed(self, why):
        """The stimulator did not do what was planned."""
        self.stim.armed.clear()
        self._msg(f"The stimulation was stopped: {why}. Nothing is armed any more.", "ERROR")

    def _on_failed(self, why):
        self._failed(why)

    def _on_log(self, content):
        self._msg(*content)

    def _on_done(self, content):
        number, value, error = content
        if number in self._answers:
            self._answers[number].put((value, error))

    def _on_alive(self, still):
        """Its reading stands still for so long; see _hear."""

    def _on_now(self, content):
        self.now = content
        for v in content["detectors"]:
            if "sorting" in v:
                self._count_units(v["name"], v["sorting"]["since"])
        if self._files and time.monotonic() - self._disk_at > self.DISK_S:
            self._check_disk()
        self._collect(content["pos"])

    def _on_closing(self, waiting):
        """It does not listen any more, and still writes. waiting: bytes"""
        self._heard = time.monotonic()
        if waiting != self._waiting:
            self._waiting, self._fewer = waiting, self._heard

    def _on_scale(self, per_bit):
        """After a recording: the amplifier was changed while it ran."""
        self._use_scale(per_bit)

    def _use_scale(self, per_bit) -> None:
        """The unit of each channel for a number of 1, and with it a new beginning for the live view."""
        self.per_bit = np.array(per_bit)
        self._screen = Samples(self.cfg, self.rate, self.per_bit, self._read)

    def _on_leader(self, told):
        self._leader = told

    def _on_event(self, row):
        kind, name, sample, value, unit = row
        self.events.append({"kind": kind, "name": name, "sample": sample, "s": sample / self.rate, "value": value, "unit": unit})
        if len(self.events) > 2000:
            del self.events[:1000]
        if kind == "event":
            self._happened(Came(name, sample))
        if kind == "rule" and str(unit).startswith("failed"):
            self._msg(f"Rule {name} {unit}.", "WARN")

    def _on_spikes(self, found):
        for name, sample, unit in found:
            self._happened(Came(name, sample, unit))
            if name in self._units:
                self._units[name].add(unit, sample)

    def _on_wave(self, content):
        self.spike = content

    def _on_given(self, began):
        self.given += began
        for g in sorted(began, key=lambda g: g.on):
            name = PULSES + name_of(g.module, g.signal, self.stim.modules)
            self._happened(Came(name, round(g.on), pause=g.on - self._last_on.get(name, -np.inf)))
            self._last_on[name] = g.on
        self._longest = max(self._longest, *(g.off - g.on for g in began))
        if len(self.given) > 2 * SHOWN_PULSES:
            self.given = self.given[-SHOWN_PULSES:]

    def _on_cut(self, content):
        which, at = content
        self.given = [g._replace(off=min(g.off, max(at, g.on + 1))) if (g.module, g.signal) in which else g for g in self.given]

    def _on_protocol(self, content):
        at, samples = content
        self._protocols = [*self._protocols[-19:], {**self._armed, "at": at, "samples": samples, "start": None, "found": False}]
        self._msg(f"Protocol: {samples / self.rate:.1f} s.")

    def _on_started(self, content):
        number, about = content
        f = {**about, "settings": copy.deepcopy({k: v for k, v in self.cfg.items() if not k.startswith("_")}), "look": None, "number": None, "file": None,
             "first_number": None, "why": "", "fall": None, "tip": self.manipulator.where() if self.manipulator else None,
             "drive": self.drive and self.drive.record()}
        if self.drive and self.drive.on and f["drive"] is None:
            self._msg("The depths of the tetrodes are not in the details of this recording: " + (
                f"the log of {self.drive.mouse} is open, but the subject is {self.drive.mouse_of_the_program}." if self.drive.log.begin else
                "no log of a subject is open (tab Depth)."), "WARN")
        if about["alone"]:
            if (s := self._series) is not None:
                f["number"], f["file"] = s.began(number)
                f["first_number"] = s.numbers[0]
                if about["follows"]:
                    self._msg(f"The recording goes on in {self.cfg['file_prefix']}{f['number']}, its file {f['file']}.")
        else:
            f["look"] = self.follower.rise(about["follows"], about["whole"])
            if about["whole"] and not about["follows"] and (names := self.stim.not_armed()):
                self._msg(f"No stimulation in this recording by {', '.join(names)}: chosen, but not armed.", "ERROR")
        self.notes.sign_in(self.cfg, f["number"] if f["look"] is None else f["look"], "", self._numbers()[1], role="main" if f["look"] is None else "listener")
        self.current = about["base"]
        self._files[number], self._changes = f, False  # from here on the window shows it
        self._check_disk()

    def _on_fell(self, content):
        number, self._changes = content
        f = self._files.get(number)  # None: it was complete already when its recording ended
        if f is not None:
            f["fall"] = True  # _on_ended has the sample
            if f["look"] is not None:
                f["look"].fell.set()
        if not self._changes and (f is None or f["alone"]):
            self._end_series()

    def _end_series(self) -> None:
        series, self._series, self._changes = self._series, None, False
        if series is not None:
            series.end()

    def _on_ended(self, content):
        number, about = content
        f = {**self._files.pop(number), **about, "protocols": list(self._protocols), "rate": self.rate, "amplifier": list(self._amplified)}
        if self.manipulator:
            f["tip"] = {"at_start": f["tip"], "at_end": self._tip or self.manipulator.where()}
        if self.drive and self.drive.on:
            f["drive"] = {"at_start": f["drive"], "at_end": self.drive.record()}
        if f["look"] is not None:
            f["look"].fell.set()
        if not self._files and not self._changes:
            self.current = ""
        self._finish.put(f)

    def _on_stopped(self, why):
        stop = self._no_longer()
        self._end_series()
        if not self._loading:
            self.stim.armed.clear()
        self.now = {}
        if why:
            again = DISK not in why
            self._msg(f"Not listening any more: {why}" + ". The command to the cell stays at its holding value. Press Listen as soon as the disk works."
                      * (self.cell and not again), "ERROR")
            if again and not self._ending and not self._core_ends:
                threading.Thread(target=self._listen_again, args=(stop,), name="listen again", daemon=True).start()
        else:
            self._msg("Stopped listening.")

    # ------------------------------------------------------------------ state
    @property
    def writes_to(self) -> tuple | None:
        """(folder of the raw data, beginning of the names of the files) of the recording that runs."""
        f = next(iter(reversed(list(self._files.values()))), None)
        return None if f is None else (f["folder"], f"{f['base']}_{f['ending']}")

    @property
    def state(self) -> str:
        """starting | idle | live (listening) | recording"""
        if self._files or self._changes:
            return "recording"
        return "starting" if self.starting else "live" if self.listening else "idle"

    def _msg(self, text: str, level: str = "INFO") -> None:
        self.log.append((time.strftime("%H:%M:%S"), level, str(text)))
        journal.message(self, text, level)

    def wait_ready(self, timeout: float = 60) -> None:
        self._ready.wait(timeout)
        if self.device_error:
            raise RuntimeError(self.device_error)

    @property
    def not_found(self) -> str:
        """Why the device that takes the data does not answer. Empty: it does, or it is not known yet."""
        return "" if self.starting else self.device_error

    def connect(self) -> None:
        """Try again to open the board."""
        with self._changing:
            if self.device_error and not self.listening and not self._ending:
                self._end_core()
                self._start_core()

    # ------------------------------------------------------------------ an amplifier that tells its settings
    def _amplifier_said(self, told) -> bool:
        """In the thread of the amplifier. False: the board is not ready yet."""
        with self._changing:
            if self.starting:
                return False
            channels, command, wrong = amplifier.fit(self.cfg, told)
            words = amplifier.words(told)
            try:
                if command["mode"] != self.cfg["command"]["mode"]:
                    self._loop_off()
                if not self.device_error and not self._ending:
                    scale = self._ask("amplifier", channels, command, words)
                    if scale is not None:
                        self._use_scale(scale[0])
                        self._amplified.append((scale[1], self._amplifier_about(told)))
            except RuntimeError as error:
                self._msg(f"The settings of the amplifier could not be used: {error}", "ERROR")
                return False
            self.cfg["channels"], self.cfg["command"] = channels, command
            for problem in wrong:
                self._msg(f"{problem}.", "ERROR")
            self.amplifier_wrong = "; ".join(wrong)
            self._msg(f"Amplifier: {words}")
            return True

    def _amplifier_about(self, told) -> dict:
        return {"name": self.amplifier.label if self.amplifier else "", **told._asdict(), "primary": told.primary._asdict(), "secondary": told.secondary._asdict()}

    def _loop_off(self) -> None:
        """Before the mode changes: the amplitude of a rule for the command would change from pA to mV, or the other way round."""
        loop = self.cfg["closed_loop"]
        if loop["on"] and any(r["on"] and r["output"] == COMMAND for r in loop["rules"]):
            loop = {**loop, "on": False}
            self._ask("settings", {"closed_loop": loop})
            self.cfg["closed_loop"] = loop
            self._msg("The closed loop was switched off: a rule gives a command, and the mode of the amplifier was changed.", "WARN")

    def _needs_amplifier(self) -> None:
        """If there is one that tells its settings: RuntimeError unless they are known now."""
        if self.amplifier and self.amplifier.told is None:
            raise RuntimeError(f"The mode and the gains of the amplifier are not known: {self.amplifier.error or 'it has not answered yet'}.")

    def _ask_leader(self):
        if self.host:
            return self.host.leader()
        if self.simulated:
            return self.main().newest if self.main else self._leader
        if self.leader_file is None:
            raise RuntimeError("the shared folder of the Main is not known")
        return stackid.read_current(self.leader_file)

    def leader_state(self) -> tuple[str, str]:
        """(status kind, words) for the window."""
        if self.cfg["started_by"] == "here":
            cfg, test = self._numbers()
            return ("ok", "Main: test stack IDs") if test else ("ok", "Main: takes the stack IDs") if cfg["stack_id_folder"] \
                else ("warning", "No folder with the stack IDs is set")
        if self.host:
            return ("error", f"Its stack ID cannot be read: {self.follower.error}") if self.follower.error \
                else ("ok", "Listener: has the stack ID of this program's recordings")
        if self.simulated:
            return "ok", f"Listener: has the stack ID of {called(self.main().cfg)}" if self.main else "Listener: simulated main program, test stack IDs"
        if self.leader_file is None:
            return "warning", "The shared folder of the Main is not known"
        if self.follower.error:
            return "error", f"Stack ID of the main program cannot be read: {self.follower.error}"
        return ("ok", "Listener: has the stack ID of the main program") if self.follower.known else ("idle", "Not read yet")

    def current_stack_id(self) -> int | None:
        """Of the running recording, as soon as it is known."""
        for f in reversed(list(self._files.values())):
            return f["number"] if f["look"] is None else f["look"].number
        series = self._series if self._changes else None
        return None if series is None else series.number

    def current_name(self) -> str:
        number = self.current_stack_id()
        return self.current if number is None else f"{self.cfg['file_prefix']}{number}"

    def folder_text(self) -> str:
        """The save folder as it is entered: of this kind of source, or if it has none, the one of the program."""
        own = str((self.cfg.get("save_folders") or {}).get(self.source) or "").strip()
        return own or str(self.host.folder(self.source) if self.host else self.cfg["save_folder"])

    def folder(self) -> Path:
        """As entered now."""
        return resolve_path(self.cfg, self.folder_text())

    def use_folder(self) -> None:
        """While it listens: the next recording goes to the folder that is entered now, here or in the program around this one. A recording that
        runs stays where it is. RuntimeError if the folder cannot be used; the recordings then go on going to the one before."""
        with self._changing:
            if not self.listening or self._files or self._changes or self.folder() == self._saves_to:
                return
            folder = self._usable_folder()
            self._ask("settings", {"_folder": str(folder)})
            self._saves_to = folder
            self._check_disk()
            self._msg(f"The next recording goes to {folder}.")

    def _usable_folder(self) -> Path:
        if not str(self.folder_text()).strip():
            raise RuntimeError("Enter a save folder.")
        folder = self.folder()
        if problem := check_folders([folder, records_folder(self.cfg)]):
            raise RuntimeError(problem)
        return folder

    @property
    def current_file(self) -> int:
        """Which file of the running recording this is, from 1. 0: not known."""
        for f in reversed(list(self._files.values())):
            return f["file"] or 0 if f["look"] is None else f["look"].index + 1 if f["look"].number is not None else 0
        return 0

    @property
    def file_minutes(self) -> float:
        """Longest time of a file of a recording that is started here, 0: no limit. An imaging program has one setting for all that it records."""
        return file_minutes(self.host.cfg if self.host and self.host.here == "imaging" else self.cfg)

    @property
    def file_bytes_per_s(self) -> float:
        return needs(self.cfg, 1.0)

    def needs(self, seconds: float) -> list[tuple]:
        """(folder, bytes) that a recording of this length will take, for the program around this one."""
        return [(self._saves_to, needs(self.cfg, seconds))] if self.listening else []

    # ------------------------------------------------------------------ for the window
    def latest(self, seconds: float, points: int = 0, columns: list[int] | None = None, band=(0.0, 0.0)) -> tuple[np.ndarray, np.ndarray, int]:
        """(time in s, 0 is now; [samples x channels] in the units of the channels; number of the last sample). points: at most about so many,
        with the lowest and the highest value of each stretch, so that no action potential is left out. Electrodes: less the reference, and from and to
        the frequencies of `band` (0: no limit). columns: only these channels."""
        end, n = self._newest(seconds)
        if n <= 0:
            return np.zeros(0), np.zeros((0, len(self.per_bit) if columns is None else len(columns))), end
        return self._screen.picture(end, n, points, columns, band, end - self._newest(1e9)[1])

    def hold(self) -> Held | None:
        """What is in the memory now, about the last minute: it stays as it is, to be looked at. None: there is nothing yet."""
        end, n = self._newest(1e9)
        return Held(self._screen, end, n) if n > 1 else None

    def at_the_limit(self, within_s: float = 2.0) -> list[str]:
        """Electrodes, or signals of the amplifier, that were seen at the end of the range of their input: they may be larger than the file says."""
        what = {self.cfg["patch"]["vm"], self.cfg["patch"]["im"]} if self.cell else set(electrodes(self.cfg))
        since = max(0, int(self._at[0]) - round(within_s * self.rate))
        return [c["name"] for c, last in zip(self.cfg["channels"], self._screen.limit) if c["name"] in what and last > since]

    def stim_rows(self, end: int, seconds: float) -> list[Row]:
        """The pulses in the `seconds` before the sample `end`, in s: 0 is that sample, as in latest(). One row for each line."""
        first, rows = end - round(seconds * self.rate), {}
        given = self.given
        for g in reversed(given):
            if g.on < first - self._longest:
                break
            if g.off > first and g.on < end:
                rows.setdefault((g.module, g.signal), []).append(g)
        return [Row(name_of(module, signal, self.stim.modules), *((np.array([getattr(g, k) for g in reversed(gs)]) - end) / self.rate for k in ("on", "off")),
                    forms_of((g.shape, float(g.volts or g.ua or 0)) for g in reversed(gs))) for (module, signal), gs in sorted(rows.items())]

    def signal(self, channel: str, seconds: float) -> np.ndarray:
        """One channel as latest(), every sample."""
        end, n = self._newest(seconds)
        k = self._columns([channel])
        return self._screen.values(end - n, n, k)[:, 0] * self.per_bit[k[0]]

    # ------------------------------------------------------------------ around an event
    def events_to_look_at(self) -> list[str]:
        """What look_around() takes as an event: detectors that are on, and lines that have given pulses since the start of listening."""
        return [d["name"] for d in self.cfg["event_detectors"] if d["on"]] + sorted(dict(self._last_on))

    def look_around(self, event: str, signal: str, spikes: str, before_s: float, after_s: float) -> None:
        """From now on `around` is the mean of this signal around this event, and the spikes of this detector. It begins with what is in the memory."""
        self._look_at = event, signal, spikes, float(before_s), float(after_s)

    def forget_around(self) -> None:
        """Begin the means anew, without what has come so far."""
        self._came.clear()
        self._looked = None

    @property
    def around(self) -> Around | None:
        a, wanted = self._around, self._look_at
        return a if a is not None and wanted and (a.event, a.spikes) == (wanted[0], wanted[2]) else None

    def _happened(self, c: Came) -> None:
        self._came.append(c)
        self.found[c.name] = self.found.get(c.name, 0) + 1
        if self._around is not None:
            self._around.came(c)

    def _count_units(self, detector: str, since: int | None) -> None:
        """since: from which sample on the spikes of this detector have a unit, None: none is known yet. Its numbers begin there."""
        u = self._units.get(detector)
        if since is None:
            self._units.pop(detector, None)
        elif u is None or u.since != since:
            u = Units(self.rate, since)
            for c in list(self._came):  # what was told since then
                if c.name == detector:
                    u.add(c.unit, c.at)
            self._units[detector] = u

    def numbers_of_units(self, detector: str) -> list[Numbers]:
        """Since the units are known, or since the last Listen."""
        u = self._units.get(detector)
        return u.numbers(int(self._at[0])) if u is not None else []

    def look_at_spike(self, detector: str, at: int) -> None:
        """Its waveform comes as `spike`: (detector, at, [samples x channels] in one row, or None if it is not kept any more)."""
        self._ask("spike", detector, at, wait=False)

    def around_spike(self, channel: str, at: int, seconds: float, band) -> tuple[np.ndarray, np.ndarray, bool] | None:
        """(s from the sample `at`, the signal as a detector with this band sees it, whether no more of it will come), so many seconds before and after.
        None: that sample is not in the memory."""
        end, n = self._newest(1e9)
        around, oldest = round(seconds * self.rate), end - n
        if not oldest < at < end:
            return None
        first, last, band = max(oldest, at - around), min(end, at + around), usable(band, self.rate)
        if any(band) and not Band.ready():
            return np.zeros(0), np.zeros(0), False
        t, y, _ = Samples(self.cfg, self.rate, self.per_bit, self._read).picture(last, last - first, 0, self._columns([channel]), band, oldest)
        return t + (last - at) / self.rate, y[:, 0], last == at + around or not self.listening

    def _collect(self, end: int) -> None:
        """end: the samples before it are there, and everything that was found in them was told."""
        if self._look_at is None:
            return
        event, signal, spikes, before_s, after_s = self._look_at
        found = [d for d in self.cfg["event_detectors"] if d["name"] in (event, spikes)]
        of = repr((self._look_at, found, self.cfg.get("reference"), self.cfg["command"]["mode"] if self.cell else ""))
        if of != self._looked:
            self._around, self._looked = Around(event, spikes, before_s, after_s, self.rate), of
            for c in list(self._came):
                self._around.came(c)
        a, column, until = self._around, self._columns([signal]), time.monotonic() + AROUND_S
        while column and time.monotonic() < until and (at := a.next(end)) is not None:
            there = self._in_memory(at - a.before, end)
            a.add(at, self._screen.values(at - a.before, a.n, column)[:, 0] * self.per_bit[column[0]] if there else None, list(self._came))

    def _newest(self, seconds: float) -> tuple[int, int]:
        """(number of the next sample, how many before it can be read)"""
        end = int(self._at[0])
        return end, min(end, round(seconds * self.rate), int(0.95 * len(self._ring)))  # the oldest are being written over

    def _read(self, first: int, n: int, columns: list[int] | None = None) -> np.ndarray:
        size, which = len(self._ring), slice(None) if columns is None else columns
        i = first % size
        if i + n <= size:
            return self._ring[i:i + n, which].copy()
        return np.concatenate([self._ring[i:, which], self._ring[:i + n - size, which]])

    def last_protocol(self) -> dict | None:
        """{"settings", "sweeps": [(t in ms, mV, pA) of each finished sweep that is still in the memory]}"""
        if not self._protocols:
            return None
        p, end = self._protocols[-1], int(self._at[0])
        reach = round(REACH_S * self.rate)
        first = p["at"] if p["start"] is None else p["start"]
        if p["start"] is None and end >= p["at"] + max(p["sweep"], min(reach, len(p["volts"]))) + reach and self._in_memory(p["at"] - reach, end):
            p["start"], p["found"] = self._exact(p, lambda a, n: self._read(a, n)[:, self._column("readback")], 0, end)
            first = p["start"]
        count, n = min(p["sweeps"], max(0, int((end - first) / p["sweep"]))), round(p["sweep"])
        c = [self._column("vm"), self._column("im")]
        out = []
        for k in range(count):
            a = first + round(k * p["sweep"])
            if self._in_memory(a, end):
                part = self._read(a, n)[:, c] * self.per_bit[c]
                out.append((np.arange(len(part)) / self.rate * 1000, part[:, 0], part[:, 1]))
        return {"settings": p["settings"], "command": p["command"], "sweeps": out, "of": p["sweeps"]}

    def _columns(self, names: list[str]) -> list[int]:
        return [k for k, c in enumerate(self.cfg["channels"]) if c["name"] in names]

    def _in_memory(self, first, end) -> bool:
        return first >= 0 and end - first < 0.9 * len(self._ring)

    def _column(self, key: str) -> int:
        """Of the channel that patch.<key> names."""
        return next(i for i, c in enumerate(self.cfg["channels"]) if c["name"] == self.cfg["patch"][key])

    def _exact(self, p: dict, read, begin: int, end: int) -> tuple[int, bool]:
        """(sample at which the waveform really began, True), from the recorded command between begin and end; what the program knew if it
        cannot be seen there, and False."""
        reach = round(REACH_S * self.rate)
        a = max(begin, p["at"] - reach)
        n = min(len(p["volts"]) + 2 * reach, round(10 * self.rate), end - a)
        if n < 2 * reach + min(reach, len(p["volts"])):
            return p["at"], False
        found = locate(p["volts"], read(a, n) * self._volts_per_bit(), reach)
        return (p["at"], False) if found is None else (a + found, True)

    def _volts_per_bit(self) -> float:
        k = self._column("readback")
        c = self.cfg["channels"][k]
        return float(self.per_bit[k]) * float(c["gain"]) / float(c["per_volt"] or 1)

    # ------------------------------------------------------------------ commands
    def listen(self) -> None:
        """Start reading the board. ValueError or RuntimeError if that is not possible."""
        self._over.clear()
        self._tried = 0
        self._start_listening()

    def _start_listening(self) -> None:
        with self._changing:
            self._listen()

    def _listen(self) -> None:
        if self.listening:
            return
        if self.measuring:
            raise RuntimeError("The impedances are being measured.")
        self._needs_amplifier()
        if self.amplifier_wrong:
            raise RuntimeError(f"{self.amplifier_wrong}. Choose it in the program of the amplifier.")
        check(self.cfg)
        if self.device_error:
            raise RuntimeError(self.device_error)
        if (inputs := self.limits[1]) and (why := inputs.problem(len(self.cfg["channels"]), float(board(self.cfg)["sample_rate_hz"]))):
            raise RuntimeError(why)
        folder = self._saves_to = self._usable_folder()  # tried; another one is used after use_folder
        self._check_disk()
        if not self._looked_for_old:
            self._looked_for_old = True
            self._complete_old(folder)
        if not self.simulated and self.cfg["started_by"] == "trigger" and self.leader_file is None and not self.host:
            self._msg("The shared folder of the Main is not known (Settings, Main and Listeners): recordings will only get temporary names.", "WARN")
        self._ask("settings", {**{k: self.cfg[k] for k in LIVE if k in self.cfg}, "_folder": str(folder), "_records": str(records_folder(self.cfg))})
        self.follower.restart()
        self._protocols, self._leader, self.given, self._longest = [], None, [], 0
        self._last_on, self._units, self.spike, self.found = {}, {}, None, {}
        self.forget_around()
        stops = self._stops
        about = self._ask("listen", self._loading or bool(self.stim.armed), within=self.LISTEN_S)
        self._tests.clear()  # it has switched them off first
        self.rate, self.digital = about["rate"], about["digital"]
        self._use_scale(about["per_bit"])
        self._amplified = [(0, self._amplifier_about(self.amplifier.told))] if self.amplifier else []
        if self.main and self.simulated and self.cfg["started_by"] == "trigger":
            self.follower.look_before()  # known at once, nothing is read from a disk: the main board can start as soon as this one listens
        with self._state:
            if self._stops != stops:  # its message was quicker than this thread
                raise RuntimeError("The board stopped again at once. See the log.")
            self.listening, self._halt = True, threading.Event()
        if self.cfg["started_by"] == "trigger":
            threading.Thread(target=self._look_before, args=(self._halt,), name="leader", daemon=True).start()
        self._msg("Listening.")

    def _look_before(self, halt):
        told = False
        while not self.follower.look_before():
            if not told and self.leader_file is not None:
                told = True
                self._msg(f"The stack ID of the main program cannot be read: {self.follower.error}", "ERROR")
            if self.leader_file is None and not self.simulated and not self.host or halt.wait(self.LOOK_S):
                return

    def stop(self) -> None:
        """Stop reading: command to 0 V, light off. A running recording ends here and is kept."""
        self._over.set()
        if self.listening:
            self._ask("stop")

    def record(self) -> None:
        """Record until end_recording. With started_by: here this is how recordings are made; otherwise it is one of this program alone, with a stack ID
        of its own, which nobody follows. It ends early if the start trigger rises: that recording gets files of its own. A long one goes on in another
        file with the next stack ID, see series.py."""
        here = self.cfg["started_by"] == "here"
        self._may_record()
        if names := self.stim.not_armed():
            raise RuntimeError(f"{', '.join(names)} is chosen on the Stimulation page, but not armed. Arm it, or leave it out.")
        self.use_folder()
        (cfg, test), minutes = self._numbers(), self.file_minutes

        def take() -> int:
            return stackid.in_time(lambda: stackid.take_next(cfg, test, {"setup": rig_name(self.cfg)}))

        def tell(numbers) -> None:
            self.told = {"recording": f"{self.cfg['file_prefix']}{numbers[0]}", "stack_ids": list(numbers), "file_min": minutes}
            if here and self.leader_file is not None:
                stackid.in_time(lambda: stackid.write_current(self.leader_file, f"{self.cfg['file_prefix']}{numbers[0]}", rig_name(self.cfg), numbers, minutes))
        number = take()
        try:
            tell([number])
        except Exception as error:
            self._msg(f"The stack ID could not be written for the auxiliary recorder: {error}", "ERROR")
        self._series = Series(number, 60 * minutes, float(self.cfg["recorder"]["longest_s"]), take, tell, lambda *a: self._ask("divide", *a), self._msg)
        try:
            self._ask("record", True)
        except Exception:
            self._end_series()
            raise

    def _numbers(self) -> tuple[dict, bool]:
        """(settings, test) for stackid.take_next"""
        return self.host and self.host.numbers() or (self.cfg, self.simulated)

    def _may_record(self) -> None:
        if not self.listening:
            raise RuntimeError("Press Listen first.")
        if self._files or self._series:
            raise RuntimeError("A recording is running.")

    def start_first(self) -> None:
        """The program around this one is about to record, and this setup is to start: its recording begins now, before the first image. The start
        trigger then takes over: it says how long, and when the next file begins, as if this recording had begun with it. Returns once it runs."""
        if self.alone:  # goes on until the trigger, and the next one begins there
            return
        self._may_record()
        self._ask("record", True, True)
        end = time.monotonic() + self.FIRST_S
        while not self._files:
            if time.monotonic() > end or not self.listening:
                self._ask("record", False, wait=False)
                raise RuntimeError(f"{called(self.cfg)} was to start this recording, but did not begin.")
            time.sleep(0.002)
        threading.Thread(target=self._until_the_trigger, name="start trigger", daemon=True).start()

    def _until_the_trigger(self) -> None:
        """If it never comes, because the program around this one did not start after all, the recording ends."""
        began = time.monotonic()
        while self._files and not self._ending:
            if self.host.recording():
                began = None
            elif began is None or time.monotonic() - began > self.FIRST_S:
                try:
                    self._ask("record", False)
                except RuntimeError:  # the board has stopped
                    pass
                return
            time.sleep(0.05)

    def end_recording(self) -> None:
        """The recording that was started here goes on for post_s."""
        self._ask("record", False)

    @property
    def alone(self) -> bool:
        """A recording runs that was started here."""
        return self._changes or any(f["alone"] and f["fall"] is None for f in list(self._files.values()))

    @property
    def runs(self) -> bool:
        """A recording runs, whoever has started it: for simulated boards that this one is the main one of."""
        return self._changes or any(f["fall"] is None for f in list(self._files.values()))

    @property
    def newest(self) -> dict | None:
        """The stack ID that those boards get, as stackid.read_current: its own, or that of the program that it follows itself."""
        return self.told if self.cfg["started_by"] == "here" or self.alone else self._leader

    def _arm(self, programs: list) -> None:
        """These electrodes get current in the next recordings, and only these. Listening stops for a moment if the board has to be prepared."""
        if self.measuring:
            raise RuntimeError("The impedances are being measured.")
        if self._ask("arm", programs):
            return
        again, self._loading = self.listening, True
        try:
            if again:
                self._ask("stop")
            self._ask("load", programs)
        finally:
            try:
                if again:
                    self.listen()
            finally:
                self._loading = False

    def set_seal(self, on: bool) -> None:
        self._needs_cell()
        if not on:
            if self.now.get("sealing") or self.listening:
                self._ask("seal", None, "")
            return
        self._needs_listening()
        with self._changing:
            self._needs_amplifier()
            volts = seal_volts(self.cfg, self.rate)
            self._ask("settings", {"seal": self.cfg["seal"], "command": self.cfg["command"]})
            self._ask("seal", volts, self.cfg["command"]["mode"])
        self.now = {**self.now, "sealing": True, "seal": None}

    def start_protocol(self) -> None:
        self._needs_cell()
        self._needs_listening()
        if not self.stim.uses("patch"):
            raise RuntimeError("Patch clamp is not used in this experiment. Press it on the page Stimulation.")
        with self._changing:
            self._needs_amplifier()
            p = self.cfg["protocol"]
            if why := self.stim.precision("patch").refused():
                raise RuntimeError(" ".join(why))
            self._give_protocol(self.cfg)
            self._msg(f"Protocol {'starts with the next recording' if p['start'] == 'recording' else 'started'}: {p['shape']}, {self._armed['sweeps']} sweeps.")

    def _give_protocol(self, cfg: dict, instead: bool = False) -> None:
        """instead: of the one that waits for its start. ValueError if it is not possible."""
        p, hz = copy.deepcopy(cfg["protocol"]), command_hz(cfg, self.rate)
        volts, per = protocol_volts(cfg, hz), hz / self.rate
        sweeps = int(p["sweeps"]) * int(p["repeats"])
        # volts and sweep: in samples of the inputs, sweep not always a whole number of them
        armed = {"settings": p, "command": copy.deepcopy(cfg["command"]), "volts": seen(volts, per), "sweeps": sweeps,
                 "sweep": (len(volts) - 1) // sweeps / per, "step_us": 1e6 / hz}
        wait = float(p["start_after_s"]) if p["start"] == "recording" else None
        before, self._armed = self._armed, armed
        try:
            done = self._ask("protocol", volts, f"{p['shape']}, {sweeps} sweeps", wait, [(a / per, b / per, v) for a, b, v in pulses(p, hz)], hz, instead)
        except Exception:
            self._armed = before
            raise
        if not done:  # it has begun already
            self._armed = before

    def stop_protocol(self) -> None:
        if self.listening:
            self._ask("protocol", None, "", None)

    def give(self, rule: str) -> None:
        """Do now what this rule does."""
        self._needs_listening()
        self._ask("give", rule)

    def measure_impedances(self) -> dict:
        """{name of the channel: (ohm, degrees)}, also in `impedances`, and the electrodes that are connected with each other in `shunts`. Takes some seconds;
        not while listening."""
        if self.stim.armed:
            raise RuntimeError(ARMED)
        if self.listening:
            raise RuntimeError("Press Stop first: the board measures with a signal of its own.")
        self.impedances, self.shunts = {}, []
        found, self.shunts = self._ask("impedances", within=self.IMPEDANCE_S)
        self.impedances = found
        self._msg(f"Impedances at {float(self.cfg['electrodes']['impedance_hz']):g} Hz of {len(found)} electrodes measured.")
        if self.shunts:
            more = len(self.shunts) - 5
            self._msg("Shunts: " + ", ".join(f"{a} with {b}" for a, b, _ in self.shunts[:5]) + f" and {more} more" * (more > 0) + ".", "WARN")
        return found

    def start_impedances(self) -> None:
        """The same without waiting. `measuring` is True until it is done; a problem goes to the log."""
        if self.listening:
            raise RuntimeError("Press Stop first: the board measures with a signal of its own.")
        if self.stim.armed:
            raise RuntimeError(ARMED)
        if self.measuring:
            return

        def measure():
            try:
                self.measure_impedances()
            except Exception as error:
                self._msg(f"The impedances could not be measured: {error}", "ERROR")
            finally:
                self.measuring = False
        self.measuring = True
        threading.Thread(target=measure, name="impedances", daemon=True).start()

    def learn(self, detector: str) -> None:
        """Forget the units of the spike sorting and learn them anew."""
        self._ask("learn", detector)

    def _mark(self, events: list) -> None:
        """Of the stimuli for a participant: [(time.perf_counter(), name)]. From their thread."""
        s, streams = self.cfg["person_stimuli"], str(self.cfg["person"]["markers"]).strip()
        if s["stream"] and streams in ("*", s["stream"]):
            return  # they come as a marker stream already
        if self.listening:
            try:
                self._ask("mark", [(at, "Stimulus", name) for at, name in events], wait=False)
            except RuntimeError as error:
                self._msg(f"Stimuli are missing among the events of the recording: {error}", "ERROR")

    def set_loop(self, on: bool) -> None:
        self.apply({"closed_loop": {**self.cfg["closed_loop"], "on": bool(on)}})

    # ------------------------------------------------------------------ outputs by hand, to check the wires
    @property
    def board_ok(self) -> bool:
        return not self.starting and not self.device_error

    @property
    def testing(self) -> bool:
        """Something was switched on by hand, and nothing has switched it off yet."""
        return bool(self._tests)

    def outputs(self) -> list[dict]:
        """What can be switched by hand while the board is not read: key, name, line, kind (trigger: it stays on | pulse: one pulse), and whether it is on.
        The command to a cell and the current of electrodes are not among them, they have tests of their own."""
        cfg, now = self.cfg, time.monotonic()
        lines = [(START_LINE, START_OUT, cfg["patch" if self.cell else "lines"]["start_line"], "trigger")]
        if not self.cell:
            lines.append((SYNC_LINE, "Sync pulse", cfg["lines"]["sync"], "trigger"))
        rows = [r for r in lines if str(r[2]).strip() or r[0] == START_LINE and cfg["started_by"] == "here"]
        rows += [(o["name"], o["name"], f"{o['counter']}, {o['terminal']}", "pulse") for o in cfg["pulse_outputs"]]
        return [{"key": key, "name": name, "line": str(line).strip(), "kind": kind, "on": now < self._tests.get(key, 0.0)} for key, name, line, kind in rows]

    def wave_limits(self, key: str) -> Limits:
        """Of the function generator for one of the outputs(). The lines are set by software, the pulses come from counters."""
        return Limits(max_hz=START_HZ, shortest_ms=START_MS) if key == START_LINE else Limits().by_software() if key == SYNC_LINE else Limits()

    def set_output(self, key: str, on: bool, power_mw: float | None = None, wave: dict | None = None) -> None:
        """power_mw: as other engines have it, here it means nothing. wave: up and down by itself (function_generator.py)."""
        o = next((o for o in self.outputs() if o["key"] == key), None)
        if o is None or not o["line"]:
            raise ValueError(f"{o['name']} has no line." if o else f"No output called {key}.")
        if self.state != "idle":
            raise RuntimeError("Not while the board is read. Press Stop first.")
        if on and wave and (why := problem(wave, self.wave_limits(key))):
            raise ValueError(f"{o['name']}: {why}")
        self._ask("test", key, bool(on), wave if on else None)
        pulse = o["kind"] == "pulse"
        self._tests[key] = (time.monotonic() + (TRAIN_S if wave else TEST_S) if pulse else math.inf) if on else 0.0
        self._msg(f"Test: {o['name']} ({o['line']}) {'off' if not on else words(wave) if wave else 'one pulse' if pulse else 'on'}")

    def tests_off(self) -> None:
        if self._tests and self.state == "idle" and self.board_ok:
            self._ask("tests_off")
        self._tests.clear()

    def set_gain(self, channel: str, gain: float) -> None:
        """As it is set at the amplifier, if that cannot tell it itself."""
        if self.amplifier and channel in (self.cfg["patch"]["vm"], self.cfg["patch"]["im"]):
            raise ValueError("The amplifier tells its gains itself.")
        channels = [{**c, "gain": float(gain)} if c["name"] == channel else c for c in self.cfg["channels"]]
        enforced.allow(self.cfg, {"channels": channels})
        check({**self.cfg, "channels": channels})
        if self.state == "recording":
            raise ValueError("Not during a recording: one file has one gain.")
        self._use_scale(self._ask("gains", channels))
        self.cfg["channels"] = channels

    def make_safe(self) -> None:
        """No seal test, no protocol, no stimulation, no closed loop; the command stays at its holding value, so that a cell is not lost."""
        if self.listening:
            self._ask("quiet")
            self.stim.armed.clear()
            self.cfg["closed_loop"] = {**self.cfg["closed_loop"], "on": False}

    def _needs_cell(self) -> None:
        if not self.cell:
            raise RuntimeError("This setup has no output to a cell.")

    def _needs_listening(self) -> None:
        if not self.listening:
            raise RuntimeError("Press Listen first.")

    def apply(self, sections: dict) -> None:
        """New settings of these sections, whole. ValueError if they cannot be used: then nothing is changed. Sections that are not in LIVE need
        listening to be stopped."""
        with self._changing:
            self._apply(sections)

    def _apply(self, sections: dict) -> None:
        enforced.allow(self.cfg, sections)
        if self.amplifier and self.amplifier.told and {"channels", "command"} & set(sections):  # what it tells stays
            channels, command, _ = amplifier.fit({**self.cfg, **sections}, self.amplifier.told)
            sections = {**sections, **{k: v for k, v in (("channels", channels), ("command", command)) if k in sections}}
        new = {**self.cfg, **copy.deepcopy(sections)}
        check(new)
        rest = [k for k in sections if k not in LIVE and sections[k] != self.cfg[k]]
        renamed = new["file_ending"] != self.cfg["file_ending"]
        if renamed and (self._files or self._series):
            raise ValueError("A recording is running. What is recorded can be changed after it.")
        if rest and self.listening:
            raise ValueError("Stop listening first: the channels and the board cannot be changed meanwhile.")
        if self.stim.armed and (rest or "stimulator" in sections and sections["stimulator"] != self.cfg["stimulator"]):
            raise ValueError(ARMED)
        if self.cell and "command" in sections and sections["command"]["mode"] != self.cfg["command"]["mode"] and \
                (self.now.get("sealing") or self.now.get("protocol")):
            raise ValueError("End the seal test and the protocol before you change the mode.")
        given = self._given_anew(new, set(sections))
        if self.cell and new["command"]["mode"] != self.cfg["command"]["mode"] and "closed_loop" not in sections and self.listening:
            self._loop_off()
        if not rest and not self.device_error and not self.starting:
            self._ask("settings", copy.deepcopy(sections))
            for give in given:
                give()
        self.cfg.update(copy.deepcopy(sections))
        if "person_stimuli" in sections and self.person:
            self.person.update()
        if renamed:
            self.source = source_of(self.cfg)
            self._msg(f"{called(self.cfg)} from now on: the raw data are called {self.cfg['file_prefix']}…_{self.cfg['file_ending']}{raw_ending(self.cfg, '.dat')} and go to "
                      f"{self.folder()}.")
        if {"event_detectors", "reference"} & set(sections):
            self._came.clear()  # what the old ones found
            self.found.clear()
        if rest:
            self._end_core()
            self._start_core()

    def _given_anew(self, new: dict, sections: set) -> list:
        """What the cell gets now, or soon, has the old holding value in it. ValueError if it would go beyond a limit with the new one."""
        if not self.cell or not self.listening or not sections & {"command", "seal"}:
            return []
        if self.now.get("sealing"):
            volts = seal_volts(new, self.rate)
            return [lambda: self._ask("seal", volts, new["command"]["mode"])]
        if "command" in sections and self.now.get("armed") and self._armed:
            cfg = {**new, "protocol": self._armed["settings"]}  # as it was when it was started; what is entered now may be the next one
            protocol_volts(cfg, command_hz(cfg, self.rate))
            return [lambda: self._give_protocol(cfg, instead=True)]
        if "command" in sections and self.now.get("protocol") and holding_volts(new) != holding_volts(self.cfg):
            self._msg("The new holding value counts when the protocol is over.")
        return []

    def settle(self) -> None:
        """Wait until all files are complete. For scripts and tests."""
        self._finish.join()

    def _check_disk(self) -> None:
        self._disk_at = time.monotonic()
        free = SPACE.of(self._saves_to)[1]
        if free is None:
            told = f"The save folder {self._saves_to} cannot be reached. The samples wait in memory."
            if told != self._disk_told:
                self._msg(told, "ERROR")
            self._disk_told = told
        elif free < float(self.cfg["min_free_disk_gb"]) * 1e9:
            told = f"Only {free / 1e9:.0f} GB are free in {self._saves_to}." if free > 2e9 else f"Less than 2 GB are free in {self._saves_to}."
            if told != self._disk_told:
                self._msg(told, "ERROR")
            self._disk_told = told
        else:
            self._disk_told = ""

    def _complete_old(self, folder: Path) -> None:
        """Recordings that were under way when the program or the computer ended: their files can be read after this."""
        for dat in sorted(folder.glob(f"ephys_*{raw_ending(self.cfg, '.dat')}")):
            try:
                if time.time() - dat.stat().st_mtime < 60 or time.time() - dat.stat().st_mtime > 7 * 86400:  # another program may be writing it
                    continue
                times = np.load(dat.with_suffix(".npy"), mmap_mode="r")
                there = len(times)
                del times
                if repair(dat) - there > 1:
                    self._msg(f"{dat.name} was not completed, because the program or the computer had ended. It can be read now. Its stack ID is not known.",
                              "WARN")
            except (OSError, ValueError, KeyError) as error:
                self._msg(f"{dat.name} was not completed, and cannot be: {error}", "WARN")

    def save_settings(self) -> None:
        save_session(self.cfg)

    # ------------------------------------------------------------------ start and end of the program
    def _startup_steps(self) -> list:
        return [("Board", self._start_board), *([("Amplifier", self._start_amplifier)] if self.amplifier else []),
                *([("Micromanipulator", self._start_manipulator)] if self.manipulator else [])]

    def _start_amplifier(self, item) -> str:
        a = self.amplifier
        self._await(lambda: not a.starting or self.device_error, self.READY_S, "The amplifier does not answer.")
        if a.told is None:
            raise RuntimeError(a.error or "Not asked: the board is not connected")
        return f"{a.label}: {amplifier.words(a.told)}"

    def _start_manipulator(self, item) -> str:
        m = self.manipulator
        self._await(lambda: not m.starting, self.READY_S, m.NO_ANSWER)
        if m.error:
            raise RuntimeError(f"Not connected: {m.error}")
        return f"{m.label}: connected, left to the hand control"

    def _start_board(self, item) -> str:
        seconds = self.READY_S if self.cell or self.simulated else drivers.named(self.cfg, "electrodes").opens_s
        self._await(lambda: not self.starting, seconds, "The board does not answer.")
        if self.device_error:
            raise RuntimeError(f"Not connected: {self.device_error}")
        return f"{self.label}: connected" + (", command at 0 V, light off" if self.cell else ", outputs off" if uses_lines(self.cfg) else "")

    def shutdown(self, checklist: Checklist | None = None) -> Checklist:
        """Outputs are off and every file is closed and named when this returns. Step by step, see ../shutdown.py."""
        c = checklist if checklist is not None else Checklist()
        if not self._ending:
            self._ending = True
            self._over.set()
            self._end_startup()
            if self.manipulator:
                self.manipulator.halt()  # at once. Whether it stands still is asked after the outputs, which must not wait for its control box
            c.work(("Outputs and recording", self._end_recording), *([("Micromanipulator", self._end_manipulator)] if self.manipulator else []),
                   ("Files", self._end_files), ("Board", self._end_board),
                   *([("Stimuli for a participant", self._end_person)] if self.person else []),
                   *([("Turns of the tetrodes", lambda item: self.drive.close())] if self.drive and self.drive.used else []))
            for item in c.failed:
                self._msg(f"Closing, {item.name}: {item.text}", "ERROR")
            self._drop_memory()
        return c

    def _end_person(self, item) -> str:
        if problem := self.person.close():
            raise RuntimeError(problem)
        return "Screen and sound closed"

    def _end_manipulator(self, item) -> str:
        self._tip = self.manipulator.where()
        done = self.manipulator.close()
        if not done:
            raise NotUsed("Not connected")
        return done

    def _end_recording(self, item) -> str:
        recording, listening = self.state == "recording", self.listening
        self._before = len(self.recordings), len(self.log)
        if self.device_error:
            raise NotUsed("Not connected")
        if listening:
            self._ask("stop")
        if bad := [t for _, level, t in self.log[self._before[1]:] if level == "ERROR" and "Not listening" in t]:
            raise RuntimeError("; ".join(bad))
        done = "recording stopped" if recording else "stopped listening" if listening else "nothing was running"
        return ("Command at 0 V, light off; " if self.cell else "Outputs off; " if uses_lines(self.cfg) else "") + done

    def _end_files(self, item) -> str:
        done, told = self._before
        self._fewer = time.monotonic()  # the core has still to write the last samples: as long as it takes, if they get fewer
        wait_for(lambda: not self._files or time.monotonic() - self._fewer > self.STUCK_S, 3600)
        self._finish.put(None)
        self._finisher.join(timeout=60)
        if self._finisher.is_alive() or self._files:
            raise RuntimeError("The last file could not be completed in time. It keeps its temporary name (ephys_...).")
        new = self.recordings[done:]
        bad = [text for _, _, text in self.log[told:] if "could not be completed" in text]
        bad += [f"{r['base']}: {p}" for r in new for p in r["problems"] if not any(x in p for x in self.NO_FAULT)]
        if bad:
            raise RuntimeError("; ".join(bad))
        return f"Closed: {', '.join(r['base'] + (' (' + '; '.join(r['problems']) + ')' if r['problems'] else '') for r in new)}" if new \
            else "All closed"

    def _end_board(self, item) -> str:
        used = not self.device_error
        if self.amplifier:
            self.amplifier.close()
        with self._changing:  # it may just be starting again
            problem = self._end_core()
        if problem:
            raise RuntimeError(problem)
        if not used:
            raise NotUsed("Not connected")
        return "Closed" + (", command at 0 V" if self.cell else "")

    def _end_core(self, again: bool = False) -> str:
        """What went wrong, or an empty text. again: as in _start_core."""
        core, self._core = self._core, None
        if core is None:
            return ""
        if self._watch is not None:  # from here on see below
            self._watch.close()
        self._closed = None
        self._core_ends = True
        try:
            with self._send:
                try:
                    self._pipe.send((0, "end", (again,), float("inf")))
                except (OSError, ValueError):
                    pass
            self._heard = time.monotonic()
            wait_for(lambda: not core.is_alive() or time.monotonic() - self._heard > 30, 3600)  # it tells every second that it still writes
            in_time = end_process(core, 0) if self.PROCESS else not core.is_alive()
            for _ in range(20):  # its last message is still on the way
                if self._closed is not None:
                    break
                time.sleep(0.05)
            if not in_time:
                return "The program that reads the board had to be ended." + self.LEFT * self.cell
            return self._closed or ""
        finally:
            self._core_ends = False
            self._pipe.close()

    # ------------------------------------------------------------------ finishing files
    def _finish_loop(self):
        while (f := self._finish.get()) is not None:
            try:
                self._complete(f)
            except Exception as error:
                self._msg(f"{f['base']} could not be completed: {error}", "ERROR")
            finally:
                self._finish.task_done()
        self._finish.task_done()

    def _complete(self, f):
        raw, records, problems = f["folder"], records_folder(self.cfg), f["problems"]
        if f["missing"]:
            problems.append(f"{f['missing']} samples were not saved")
        temporary, number = f["base"], f["number"]
        if (look := f["look"]) is not None:
            look.done.wait(2 * self.follower.READ_S + 1)
            number, f["why"] = look.number, look.why
            f["file"], f["first_number"] = (look.index + 1, look.first) if number is not None else (None, None)
        if number is None:
            problems.append(f"no stack ID: {f['why'] or 'the main program did not answer in time'}")
        s = f["settings"]
        images = {k: None if at is None else at - f["first"] for k, at in zip(("high_at_sample", "low_at_sample"), f.get("images") or ())} or None
        ending, digital = f["ending"], bool(self.digital)
        files = endings(ending, digital, f["raw"])
        if f["samples"] is None:  # the process has died
            f["samples"] = repair(raw / f"{temporary}{files[0]}") if (raw / f"{temporary}{files[0]}").exists() else 0
        protocols = self._protocols_of(f, raw / f"{temporary}{files[0]}") if self.cell else []
        if self.person:
            self.person.finish(f"{temporary}_{ending}")
        base = self._name(raw, records, temporary, f"{self.cfg['file_prefix']}{number}", files, ending, problems) if number is not None else temporary
        where = record_folder(records, base)
        if of_person(s) and f["samples"]:
            try:
                brainvision.write(raw / f"{base}{files[0]}", self._events_file(where, raw, base, ending), f["samples"], f["started"] - datetime.timedelta(seconds=(f["rise"] - f["first"]) / f["rate"]))
            except (OSError, ValueError, KeyError) as error:
                problems.append(f"the files for other programs (.vhdr, .vmrk) could not be written, the raw data are complete: {error}")
        if self.person and (walk := raw / f"{base}_{ending}_walk.csv").is_file() and (problem := self.person.give_time(walk, self._events_file(where, raw, base, ending))):
            problems.append(problem)
        about = {"stack_id": number, "recording": {"file": f["file"], "first_stack_id": f["first_number"]},  # of a long one that goes on in the next file
                 "recorded_as": temporary, "setup": rig_name(self.cfg), "computer": socket.gethostname().lower(),
                 "started": f["started"].isoformat(timespec="milliseconds"), "sample_rate_hz": f["rate"], "samples": f["samples"],
                 "first_sample": f["first"],  # since the start of listening: the times in the .npy and .csv files count from there
                 "start_trigger_at_sample": f["rise"] - f["first"],
                 "start_trigger_low_at_sample": None if f["fall"] is None else f["fall"] - f["first"],
                 **({"start_trigger_of_images": images} if s["started_by"] == "here" else {}),  # which followed. None: not known
                 "problems": problems, "protocols": protocols, **({"stimuli_for_the_person": self.person.about()} if self.person else {}), "stimulation": f["stimulation"], "board": {"name": self.label, **self.about}, "impedances": self.impedances,
                 "shunts": self.shunts if self.about.get("finds_shunts", True) else None,
                 "manipulator": f["tip"], **({"tetrodes": f["drive"]} if f["drive"] else {}), "amplifier": self._amplifier_of(f),
                 "settings": {k: s[k] for k in ("started_by", "patch", "amplifier", "electrodes", "channels", "trigger", "lines", "sync", "recorder", "storage", "command",
                                                "pulse_outputs", "reference", "person", "person_stimuli", "brainflow", "lsl", "brainvision", "event_detectors", "closed_loop", "seal", "stim", "stimulator",
                                                "session_info") if k in s}}
        text = f"{base}_{ending}_ephys.json"
        try:
            where.mkdir(parents=True, exist_ok=True)
            savefile.write_text(where / text, json.dumps(about, indent=1, ensure_ascii=False))
        except OSError as error:
            problems.append(f"the file with the settings could not be written into {where}, it is beside the raw data: {error}")
            savefile.write_text(raw / text, json.dumps(about, indent=1, ensure_ascii=False))
        self.recordings.append({"base": base, "started": f["started"].strftime("%Y-%m-%d %H:%M:%S"), "seconds": f["samples"] / f["rate"],
                                "stack_id": number, "status": "Problem" if problems else "Saved", "problems": list(problems),
                                "folder": str(raw)})
        self.notes.sign_out(self.cfg, number, base, [raw, where], problems, self._numbers()[1], mine=rf"_{re.escape(ending)}([._].*)?|_DI[st]\.npy",
                            started=about["started"], seconds=f["samples"] / f["rate"])
        later = f", the images began {(f['images'][0] - f['rise']) / f['rate']:.2f} s after the start" if images else ""
        self._msg(f"{base}: {f['samples'] / f['rate']:.1f} s saved{later}" + "".join(f"; {p}" for p in problems) + ".",
                  "ERROR" if problems else "INFO")

    @staticmethod
    def _events_file(where: Path, raw: Path, base: str, ending: str) -> Path:
        """The list of events, which is beside the raw data if the folder for the details could not be reached."""
        name = f"{base}_{ending}_events.csv"
        return next((p for f in (where, where.parent, raw) if (p := f / name).is_file()), where / name)

    def _name(self, raw: Path, records: Path, temporary: str, name: str, files: list[str], ending: str, problems: list[str]) -> str:
        """All files of a recording get its stack ID. Returns the name that the raw data have then. They come first, and what fails with the others does
        not keep them from it."""
        to, details = record_folder(records, name), [f"_{ending}_{k}.csv" for k in ("events", "estim", "units", "walk")]
        if any(p.exists() for p in [*(raw / f"{name}{e}" for e in files), *(f / f"{name}{e}" for f in (raw, to) for e in (*details, f"_{ending}_ephys.json"))]):
            problems.append(f"there are files of {name}_{ending} already, they were not touched")
            return temporary
        done = []
        try:
            for e in files:
                if (raw / f"{temporary}{e}").exists():
                    savefile.replace(raw / f"{temporary}{e}", raw / f"{name}{e}")
                    done.append(e)
        except OSError as error:
            problems.append(f"could not be renamed to {name}: {error}")
            for e in done:  # all or none
                try:
                    savefile.replace(raw / f"{name}{e}", raw / f"{temporary}{e}")
                except OSError:
                    pass
            return temporary
        for folder, target in ((raw, raw), (records, to)):
            for e in details:
                try:
                    if (folder / f"{temporary}{e}").exists():
                        target.mkdir(parents=True, exist_ok=True)
                        savefile.replace(folder / f"{temporary}{e}", target / f"{name}{e}")
                except OSError as error:
                    problems.append(f"{temporary}{e} could not be renamed to {name}{e}: {error}")
        return name

    def _amplifier_of(self, f) -> list[dict]:
        """What the amplifier told, and from which sample of the file on it counts."""
        said = [(at - f["first"], what) for at, what in f["amplifier"] if at < f["first"] + f["samples"]]
        before = [x for x in said if x[0] <= 0]
        return [{"at_sample": max(0, at), **what} for at, what in before[-1:] + said[len(before):]]

    def _protocols_of(self, f, dat) -> list[dict]:
        """The protocols that ran during this recording, each with the sample in the file at which it really began: negative if that was before it, in
        the last file or while nothing was recorded."""
        out, first, end, column = [], f["first"], f["first"] + f["samples"], self._column("readback")
        for p in f["protocols"]:
            if p["at"] >= end or p["at"] + p["samples"] <= first:
                continue
            if not p["found"] and p["at"] >= first:
                try:
                    data = np.memmap(dat, "<i2", "r").reshape(-1, len(f["settings"]["channels"]))
                    p["start"], p["found"] = self._exact(p, lambda a, n: data[a - first:a - first + n, column], first, first + len(data))
                    del data
                except (OSError, ValueError, StopIteration):
                    pass
            if not p["found"] and p in self._protocols and self._in_memory(p["at"] - round(REACH_S * self.rate), int(self._at[0])):
                p["start"], p["found"] = self._exact(p, lambda a, n: self._read(a, n)[:, column], 0, int(self._at[0]))  # too close to the end of the file
            at, exact = (p["start"], True) if p["found"] else (p["at"], False)
            out.append({"at_sample": int(at - first), "found_in_the_recorded_command": exact, "samples": p["samples"],
                        "sweeps": p["sweeps"], "samples_per_sweep": int(p["sweep"]) if p["sweep"] == int(p["sweep"]) else p["sweep"],
                        "step_us": p["step_us"], "protocol": p["settings"], "command": p["command"]})
        return out
