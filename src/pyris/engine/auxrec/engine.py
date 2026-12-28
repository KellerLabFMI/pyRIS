"""The engine of the auxiliary recorder: the one object that the GUI (or a script) talks to. No Qt in here.

It listens to all channels all the time and records while the shutter signal is high, with some time before and after it.
Whatever starts the recordings gives that signal; this program does not know more about it than the signal and, in
follower mode, the file with the stack ID (follower.py).

    board -> [reader] -> queue -> [writer: splitter.py, .lvd] -> [finisher: name, .ach]

A recording is written under a temporary name (aux_<date>_<time>) and gets its stack ID when it is complete. Without a
number it keeps that name. Nothing is ever written over.

Script use:
    eng = AuxRecEngine(load_config("rigs/rig4-2p-aux/rig.yaml")); eng.wait_ready()
    eng.listen(); ...; eng.stop(); eng.shutdown()
"""

from __future__ import annotations

import datetime
import queue
import shutil
import socket
import threading
import time
from functools import partial
from pathlib import Path

import numpy as np

from ... import drivers
from .. import journal, savefile, stackid
from ..config import check_save_folder, resolve_path, save_session
from ..events.control import BehaviourEvents
from ..endings import raw_ending, said
from ..files import check_folders
from ..growing import Insist
from ..journal import commands
from ..licks.control import LickTraining
from ..notes import Notes, are_tests
from ..resources import share_of_memory
from ..shutdown import Checklist, NotUsed
from ..startup import StartsUp
from ..triggers.link import Giver, Others, Taker
from ..triggers.sources import place_of
from ..vr import runs
from ..vrcontrol import status
from .device import input_problem
from .edges import TRIGGER, EdgeTeller, place
from .follower import Follower
from .hand_tests import HandTests
from .lvdfile import LvdWriter, write_ach
from .outside import Outside
from .settings import check, saves
from .start_signal import Teller, name_for
from .splitter import Splitter
from .stim import AuxStim

FOLLOWS_S = 1.0  # the signal low for less: next file of the same recording (pyRIS makes a gap of 10 ms)
SHOWN_S = 60.0  # kept for the display
SHOWN_HZ = 2000.0  # and at most about so many values per second: drawing must not hold up the reading


class _NoRoom(Exception):
    """The disk takes nothing, and the memory for what waits is nearly full."""


class _File:
    """One recording on its way to the disk."""

    def __init__(self, part, rate, cfg):
        self.part, self.rate = part, rate
        # as they are now: they may be others by the time the file is completed
        self.trigger = dict(cfg["trigger"])
        columns = [k for k, c in enumerate(cfg["channels"]) if saves(cfg, c)]
        self.channels = [dict(cfg["channels"][k]) for k in columns]
        self.left_out = [c["name"] for c in cfg["channels"] if not saves(cfg, c)]
        self.columns = columns if self.left_out else None  # None: all, nothing has to be picked
        self.writer: LvdWriter | None = None
        self.look = None
        self.problems: list[str] = []
        self.failed = False  # writing: the rest is not tried any more
        self.missing = 0  # samples that could not be written
        self.base = ""
        self.training = self.events = None  # licks/control.py and events/control.py, Journal
        self.vr: dict | str = {}  # lines of the VR controller at the start, or why there are none
        self.vr_look: threading.Thread | None = None
        self.started = datetime.datetime.now()
        self.raw = raw_ending(cfg, ".lvd")


def _claim(file: Path) -> bool:
    """Make the file if it is new. A second recorder that saves in the same folder may finish at the same moment."""
    try:
        file.open("x").close()
    except FileExistsError:
        return False
    except OSError:
        pass  # renaming then says what is wrong
    return True


@commands(but=("wait_ready", "read_leader", "leader_state", "link_state", "folder", "latest", "input_problem", "current_name", "current_stack_id",
               "outputs", "wave_limits"))
class AuxRecEngine(StartsUp):
    QUEUE_S, QUEUE_BYTES = 30.0, 5e8  # blocks that may wait for the disk, the larger of the two; the driver holds analog_in.buffer_s more
    LAST_S = 20.0  # when listening has ended, a disk that takes nothing for so long is given up
    WAITS_S = (1.0, 5.0, 20.0)  # before each try to listen again after the board has stopped by itself
    GOOD_S = 60.0  # a board that went on for so long afterwards gets all these tries again
    # what closing in the middle of a recording, or a start shortly before, does to a file
    NO_FAULT = ("listening was stopped", "listening started", "listening had only just started")
    LOOK_S = 5.0  # try again to read the main program's file
    check = staticmethod(check)  # what makes settings unusable

    def __init__(self, cfg: dict, host=None):
        """host: what is taken from the program that this is a page of (ephys/host.py, Host). None: a program of its own."""
        self.cfg, self.host = cfg, host
        self.links: dict = {}  # for the driver of the board, see drivers.connect
        self.log: list[tuple] = []
        self.recordings: list[dict] = []  # since the start, oldest first
        self.notes = Notes("auxiliary", self._msg)
        self.device = None
        self.label = ""
        self.device_error = ""
        self._ending = False
        self.starting = True
        self.listening = False
        self.saved_s = 0.0  # of the running recording
        self.current = ""  # its name
        self._files: dict = {}  # Part -> _File, of the writer thread
        self._recording = 0
        self._saves_to = self.folder()
        self._lock = threading.Lock()
        self._ring = np.zeros((0, len(cfg["channels"])))
        self._shown_rate = 1.0
        self._at = 0  # samples since the start of listening
        self._halt = threading.Event()
        self._over = threading.Event()  # listening was ended by someone, not by a fault
        self._tried, self._came_back = 0, -float("inf")  # tries to listen again, and when one worked
        self._told: set[str] = set()  # what has failed beside the recording since listening began
        self._changing = threading.RLock()  # listening begins or ends
        self._threads: list[threading.Thread] = []
        self._finish: queue.Queue = queue.Queue()
        self._at_end = Insist(lambda text: self._msg(text, "WARN"), lambda: True, "The files of the last recording", "It is tried again", self.LAST_S)
        self._finisher = threading.Thread(target=self._finish_loop, name="finish files", daemon=True)
        self._finisher.start()
        self.simulated = drivers.is_simulated(cfg, "analog_in")
        self.leader_file = None if self.simulated or not str(cfg["current_stack_id_file"]).strip() \
            else resolve_path(cfg, cfg["current_stack_id_file"])
        self.follower = Follower(self.read_leader)
        self.stim = AuxStim(self, FOLLOWS_S)  # the modules of the Stim page
        self.training = LickTraining(self)  # the Training page
        self.events = BehaviourEvents(self)  # on that page as well
        self.by_hand = HandTests(self)  # the panel Test outputs
        self.outside = Outside(self)  # another program such as Bonsai, and a board with a clock of its own
        self.giver: Giver | None = None  # of the data of this program, to other computers; both are made with the board
        self.others: Others | None = None  # what other computers record
        vr = str(cfg["vr_controller_file"]).strip()
        self.vr_file = status.file_for(resolve_path(cfg, vr), self.simulated) if vr else None
        shown = str(cfg["vr_stimulus_file"]).strip()
        self.vr_shown = status.file_for(resolve_path(cfg, shown), self.simulated) if shown else None
        self._opener = threading.Thread(target=self._open, name="open board", daemon=True)
        self._opener.start()

    # ------------------------------------------------------------------ state
    @property
    def state(self) -> str:
        """starting | idle | live (listening) | recording"""
        if self._recording:
            return "recording"
        return "starting" if self.starting else "live" if self.listening else "idle"

    def _msg(self, text: str, level: str = "INFO") -> None:
        self.log.append((time.strftime("%H:%M:%S"), level, str(text)))
        journal.message(self, text, level)

    def wait_ready(self, timeout: float = 30) -> None:
        self._opener.join(timeout)
        if self.device_error:
            raise RuntimeError(self.device_error)

    def _open(self):
        try:
            self.check(self.cfg, self.simulated)
            self.device, self.label, _ = drivers.connect(self.cfg, "analog_in", **self.links)
            self.device_error = ""
            self._msg(f"{self.label} is connected.")
        except Exception as error:
            self.device_error = str(error) or type(error).__name__
            self._msg(f"The board cannot be used: {self.device_error}", "ERROR")
        finally:
            self._open_links()
            self.starting = False

    def _open_links(self) -> None:
        """Data to and from other computers, if that is wanted. Without them everything else works."""
        t = self.cfg["traces"]
        try:
            if t["give"] and self.giver is None:
                self.giver = Giver(int(t["port"]), self._msg, place_of(self.cfg))
            if str(t["from"]).strip() and self.others is None:
                self.others = Others(t["from"], int(t["port"]), self._link_begins, self._link_block, self._msg)
        except (OSError, ValueError) as error:
            self._msg(f"The data cannot be shared with other computers: {error}", "ERROR")
        threading.Thread(target=self.outside.open, name="open what is outside", daemon=True).start()  # a board that does not answer takes seconds

    @property
    def link(self) -> Taker | None:
        """The auxiliary recorder of another computer."""
        return self.others.recorder if self.others is not None else None

    def link_state(self) -> tuple[str, str]:
        """(status kind, words) for the settings."""
        if self.others is not None and self.others.takers:
            return self.others.state()
        if self.giver is not None:
            return self.giver.state()
        return "idle", "Only what this program records is used."

    def _link_begins(self) -> None:
        self.stim.link_begins()
        self.events.link_begins()

    def _link_block(self, block, first: int, since: int | None) -> None:
        """In the thread of the connection."""
        self.stim.feed_link(block, first, since)
        self.events.feed_link(block, first, since)

    def connect(self) -> None:
        """Try again to open the board."""
        if self._incomplete() and not self.starting:
            self.starting = True
            self._opener = threading.Thread(target=self._open, name="open board", daemon=True)
            self._opener.start()

    @property
    def not_found(self) -> str:
        """Why the device that takes the data does not answer. Empty: it does, or it is not known yet."""
        return self.device_error if self.device is None and not self.starting else ""

    def _incomplete(self) -> bool:
        return self.device is None

    # ------------------------------------------------------------------ the main program
    def read_leader(self) -> dict | None:
        """The stack ID that the main program tells, also for the page ephys of this program."""
        if self.host is not None:
            return self.host.leader()
        if self.simulated:
            return self.device.leader()
        if self.leader_file is None:
            raise RuntimeError("the shared folder of the Main is not known")
        return stackid.read_current(self.leader_file)

    def leader_state(self) -> tuple[str, str]:
        """(status kind, words) for the window."""
        if self.host is not None:
            return ("error", f"The stack ID cannot be read: {self.follower.error}") if self.follower.error else ("ok", "Listener: has the stack ID of this program's recordings")
        if self.simulated:
            return "ok", "Listener: simulated main program, test stack IDs"
        if self.leader_file is None:
            return "warning", "The shared folder of the Main is not known"
        if self.follower.error:
            return "error", f"Stack ID of the main program cannot be read: {self.follower.error}"
        return ("ok", "Listener: has the stack ID of the main program") if self.follower.known else ("idle", "Not read yet")

    def _look_before(self, halt):
        told = False
        while not self.follower.look_before():
            if not told and (self.leader_file is not None or self.host is not None):
                told = True
                self._msg(f"The stack ID of the main program cannot be read: {self.follower.error}", "ERROR")
            if self.leader_file is None and not self.simulated and self.host is None or halt.wait(self.LOOK_S):
                return

    # ------------------------------------------------------------------ commands
    def listen(self) -> None:
        """Start listening. ValueError or RuntimeError if that is not possible."""
        with self._changing:
            self._over.clear()
            self._tried = 0
            self._listen()

    def _listen(self) -> None:
        if self.listening or self._recording:
            return
        if self.device is None:
            raise RuntimeError(self.device_error or "The board is not connected yet.")
        for t in self._threads:
            t.join(timeout=5)
        self.check(self.cfg, self.simulated)
        self.tests_off()  # nothing that was switched on by hand goes on into a recording
        check_save_folder(self.cfg)
        folder = self.folder()
        if problem := check_folders([folder]):
            raise RuntimeError(problem)
        self._saves_to = folder
        self._check_disk()
        if not self.simulated and self.leader_file is None and self.host is None:
            self._msg("The shared folder of the Main is not known (Settings, Main and Listeners): recordings will only get temporary names.", "WARN")
        self.device.start()
        try:
            rate = self.device.rate
            self.follower.restart()
            if self.giver is not None:
                self.giver.begin(self.cfg["channels"], rate)
            self.stim.listen()
            self.training.listen()
            self.events.listen()
            self.outside.listen(rate)
            with self._lock:
                self._bin = max(1, round(2 * rate / SHOWN_HZ))
                self._shown_rate = 2 * rate / self._bin if self._bin > 1 else rate
                self._rest = np.zeros((0, len(self.cfg["channels"])))
                self._ring = np.full((max(1, round(self._shown_rate * SHOWN_S)), len(self.cfg["channels"])), np.nan)
                self._at = 0
            self._told.clear()
            self._halt = halt = threading.Event()
            self._block = self.device.block  # as it is written; read() can give smaller ones
            blocks: queue.Queue = queue.Queue(maxsize=max(10, round(self.QUEUE_S * rate / self._block), self._room(rate)))
            self.listening = True
            self._threads = [threading.Thread(target=self._look_before, args=(halt,), name="leader", daemon=True),
                             threading.Thread(target=self._read_loop, args=(halt, blocks), name="read board", daemon=True),
                             threading.Thread(target=self._write_loop, args=(blocks, rate), name="write", daemon=True)]
            for t in self._threads:
                t.start()
        except Exception:  # nobody reads the board
            self._halt.set()
            self.listening = False
            self.device.stop()
            raise
        self._msg("Listening.")

    def _room(self, rate: float) -> int:
        """Blocks that the memory has room for."""
        return int(min(self.QUEUE_BYTES, share_of_memory()) / (8 * self._block * len(self.cfg["channels"])))

    def _listen_again(self) -> None:
        """The board has stopped by itself. The recording has ended there; the next one must not be lost as well. In a thread that may wait."""
        if time.monotonic() - self._came_back > self.GOOD_S:
            self._tried = 0
        while self._tried < len(self.WAITS_S):
            self._tried += 1
            if self._over.wait(self.WAITS_S[self._tried - 1]):
                return
            with self._changing:
                if self._over.is_set() or self.listening:
                    return
                try:
                    if self._tried > 1:  # it may have been without its cable
                        self.device.close()
                        self.device.open()
                    self._listen()
                except Exception as error:
                    self._msg(f"Listening could not begin again: {error}", "WARN")
                    continue
                self._came_back = time.monotonic()
                self._told_again()
                return
        self._msg("The board does not come back: nothing is recorded any more. Look at its cable, then press Listen.", "ERROR")

    def _told_again(self) -> None:
        self._msg("Listening again. Look at the last recording: it ended when the board stopped, as did stimulation and training.", "WARN")

    def stop(self) -> None:
        """Stop listening. A running recording ends here and is kept. Returns at once."""
        self._over.set()
        self._halt.set()

    def use_channels(self, channels: list, trigger: dict) -> None:
        """Take these channels and this trigger from now on. Listening is interrupted for a moment, unless only `show` differs.
        ValueError or RuntimeError, and everything stays as it was, if that is not possible."""
        new = {"channels": channels, "trigger": trigger}
        self.check({**self.cfg, **new}, self.simulated)

        def but_shown(cfg):
            return dict(cfg["trigger"]), [{**{k: v for k, v in c.items() if k != "show"}, "save": saves({**self.cfg, **cfg}, c)} for c in cfg["channels"]]
        old = {k: self.cfg[k] for k in new}
        if but_shown(new) == but_shown(old):
            self.cfg.update(new)
            return
        if self._recording:
            raise RuntimeError("Not during a recording. Only Show can be changed now.")
        for c in channels:
            if problem := self.input_problem(str(c["input"])):
                raise ValueError(f"{c['name']}: {problem}")
        if problem := self.rate_problem(len(channels)):
            raise ValueError(problem)
        listened = self.listening
        self.stop()
        for t in self._threads:
            t.join(timeout=10)
        if any(t.is_alive() for t in self._threads):
            raise RuntimeError("Listening could not be stopped. The channels are as before.")
        self._sample(new)
        if not listened:
            return
        try:
            self.listen()
        except Exception as error:
            self._sample(old)
            try:
                self.listen()
            except Exception as again:
                raise RuntimeError(f"Not listening any more: {again} The channels are as before.") from error
            raise RuntimeError(f"These channels cannot be used: {error} The channels are as before.") from error

    def input_problem(self, name: str) -> str:
        """Why the board has no such input, or an empty text. Without a board only the form of the name is looked at."""
        return self.device.input_problem(name) if self.device is not None else input_problem(name)

    @property
    def limits(self):
        """What the connected board can do at its inputs (sampling.InputLimits), or None."""
        return getattr(self.device, "limits", None)

    def rate_problem(self, channels: int, hz: float | None = None) -> str:
        """Why the board cannot read so many channels at this rate (none given: that of the settings), or an empty text."""
        return self.limits.problem(channels, hz or float(self.cfg["analog_in"]["sample_rate_hz"])) if self.limits else ""

    def _sample(self, sections: dict) -> None:
        self.cfg.update(sections)
        if self.device is not None:
            self.device.use(sections)

    def make_safe(self) -> None:
        """The only outputs are the lines of the stimulation, and the valves of the training and the behaviour events."""
        try:
            self.stim.abort()
        finally:
            try:
                self.events.stop()
            finally:
                self.training.stop()

    # ---- outputs by hand (hand_tests.py)
    @property
    def board_ok(self) -> bool:
        return self.device is not None

    def outputs(self) -> list[dict]:
        return self.by_hand.outputs()

    def wave_limits(self, key: str):
        return self.by_hand.limits(key)

    def set_output(self, key: str, on: bool, power_mw: float | None = None, wave: dict | None = None, sure: bool = False) -> None:
        """power_mw: as other engines have it, here it means nothing. sure: both warnings were confirmed."""
        self.by_hand.set(key, on, wave, sure)

    def tests_off(self) -> None:
        self.by_hand.off()

    def folder(self) -> Path:
        """As entered now. While it listens, the recordings go to the one that was checked at the start of it, _saves_to."""
        return resolve_path(self.cfg, self.cfg["save_folder"])

    def _check_disk(self) -> None:
        try:
            free = shutil.disk_usage(self._saves_to).free
        except OSError as error:
            self._msg(f"The save folder cannot be reached: {error}", "ERROR")
            return
        if free < float(self.cfg["min_free_disk_gb"]) * 1e9:
            self._msg(f"Only {free / 1e9:.1f} GB are free in {self._saves_to}.", "ERROR")

    def save_settings(self) -> None:
        save_session(self.cfg)

    def _startup_steps(self) -> list:
        return [("Board", self._start_board)]

    def _start_board(self, item) -> str:
        self._await(lambda: not self.starting, self.READY_S, "The board does not answer.")
        if self.device is None:
            raise RuntimeError(f"Not connected: {self.device_error}")
        return f"{self.label}: connected. Stimulation lines are touched only when they are armed"

    def shutdown(self, checklist: Checklist | None = None) -> Checklist:
        """Every file is closed and named when this returns. Step by step, see ../shutdown.py."""
        c = checklist if checklist is not None else Checklist()
        if not self._ending:
            self._ending = True
            self._end_startup()
            c.work(*self._shutdown_steps())
            for item in c.failed:
                self._msg(f"Closing, {item.name}: {item.text}", "ERROR")
        return c

    def _shutdown_steps(self) -> list:
        return [("Recording", self._end_recording), ("Files", self._end_files), ("Board", self._end_board)]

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
            raise RuntimeError("The last file could not be completed in time. It keeps its temporary name (aux_...).")
        new = self.recordings[done:]
        bad = [text for _, _, text in self.log[told:] if "could not be completed" in text]
        bad += [f"{r['base']}: {p}" for r in new for p in r["problems"] if not any(x in p for x in self.NO_FAULT)]
        if bad:
            raise RuntimeError("; ".join(bad))
        return f"Closed: {', '.join(r['base'] + (' (' + '; '.join(r['problems']) + ')' if r['problems'] else '') for r in new)}" if new \
            else "All closed"

    def _end_board(self, item) -> str:
        if self._opener.is_alive():
            raise RuntimeError("The board does not answer.")
        for other in (self.others, self.giver):
            if other is not None:
                other.close()
        self.outside.close()
        valves = ""
        for part in (self.events, self.training):
            try:
                part.close()
            except Exception as error:
                valves = f"The valves may be open: {error}. Close the water and the air by hand."
        try:
            self.stim.close()
        except Exception as error:
            raise RuntimeError(f"Stimulation lines may be high: {error}. Switch the stimulator off. {valves}".strip()) from error
        if valves:
            raise RuntimeError(valves)
        if self.device is None:
            raise NotUsed("Not connected")
        self.device.close()
        return "Stopped and closed"

    # ------------------------------------------------------------------ reading
    def _tell_signal(self):
        """For the other programs on this computer, start_signal.py. Whatever happens there, the recording goes on. None: nothing is told."""
        if not (name := name_for(self.cfg, self.simulated)):
            return None
        try:
            tells = Teller(name)
            tells.begin(self.device.rate, self.device.block / self.device.rate)
            return tells
        except Exception as error:
            self._msg(f"The start signal is not told to the behaviour camera: {error}", "WARN")
            return None

    def _tell_edges(self, trigger: str):
        """(what tells other programs on this computer when the digital channels changed, edges.py; which columns these are). (None, []): nothing is told."""
        if not (teller := name_for(self.cfg, self.simulated)):
            return None, []
        digital = [k for k, c in enumerate(self.cfg["channels"]) if c["name"] == trigger or "analog" not in str(c.get("key", ""))]
        try:
            tells = EdgeTeller([place(teller, TRIGGER if (name := self.cfg["channels"][k]["name"]) == trigger else name) for k in digital])
            tells.begin(self.device.rate, self.device.block / self.device.rate)
            return tells, digital
        except Exception as error:
            self._msg(f"Pulses of a behaviour camera are not told to its program: {error}", "WARN")
            return None, []

    def _read_loop(self, halt, blocks):
        reason = ""
        trigger = self.cfg["trigger"]
        k = [c["name"] for c in self.cfg["channels"]].index(trigger["channel"])
        tells = self._tell_signal()
        edges, digital = self._tell_edges(trigger["channel"])
        quick = max(1, min(self._block, round(self.device.rate * float(self.cfg["analog_in"]["trigger_block_ms"]) / 1000)))
        parts, first = [], 0  # of the next block for the disk; samples since the start of listening

        def pass_on():
            block = parts[0] if len(parts) == 1 else np.concatenate(parts)
            parts.clear()
            blocks.put(block, timeout=5)
            self._beside("The live traces", self._show, block)
        try:
            while not halt.is_set():
                if self.host is not None and self.simulated:
                    self.device.led = self.host.running()  # in place of the wire
                self.device.block = quick if self.stim.looks or self.events.looks or self.giver is not None and self.giver.asked or self.outside.looks else self._block
                block = self.device.read()
                high = block[:, k] > float(trigger["threshold_v"])
                if tells is not None:
                    try:
                        tells.feed(high)
                    except Exception as error:
                        tells = None
                        self._msg(f"The start signal is not told to the behaviour camera any more: {error}", "WARN")
                self.stim.feed(high, self.device.rate, block)  # before the disk, which may be slow
                if edges is not None:
                    try:
                        edges.feed(block[:, digital] > float(trigger["threshold_v"]))
                    except Exception as error:
                        edges = None
                        self._msg(f"Pulses of a behaviour camera are not told to its program any more: {error}", "WARN")
                since = self.stim.recording_since
                self.events.feed(block, self.device.rate, since)
                if self.giver is not None:
                    self._beside("Sharing the data with other computers", self.giver.give, block, first, since)
                self._beside("What comes from outside", self.outside.feed, block, self.device.rate, since)
                first += len(block)
                self.training.feed(block)
                parts.append(block)
                if sum(map(len, parts)) >= self._block:
                    pass_on()
        except queue.Full:
            reason = "The disk does not keep up with writing"
        except Exception as error:
            reason = str(error) or type(error).__name__
        finally:
            for told in (tells, edges):
                if told is not None:
                    told.end()
            if parts and not reason.startswith("The disk"):
                try:
                    pass_on()
                except queue.Full:
                    reason = reason or "The disk does not keep up with writing"
            self.device.block = self._block
            try:
                self.device.stop()
            except Exception as error:
                reason = reason or f"The board could not be stopped: {error}"
            halt.set()
            self.stim.ended()
            self.events.ended()
            self.training.ended()
            self.outside.ended()
            blocks.put(reason)  # what was read before is still written
            if reason:
                self._msg(f"Not listening any more: {reason}", "ERROR")

    def _beside(self, what: str, do, *args) -> None:
        """What is not the recording never ends it."""
        try:
            do(*args)
        except Exception as error:
            if what not in self._told:
                self._told.add(what)
                self._msg(f"{what}: {type(error).__name__}: {error}. The recording is not affected.", "ERROR")

    def _show(self, block):
        """At a high rate only the lowest and the highest value of each short time is kept, so that no pulse is missed."""
        if self._bin > 1:
            block = np.concatenate([self._rest, block])
            whole = len(block) // self._bin * self._bin
            self._rest = block[whole:].copy()
            bins = block[:whole].reshape(-1, self._bin, block.shape[1])
            block = np.stack([bins.min(axis=1), bins.max(axis=1)], axis=1).reshape(-1, block.shape[1])
        n = len(self._ring)
        block = block[-n:]
        with self._lock:
            i = (self._at + np.arange(len(block))) % n
            self._ring[i] = block
            self._at += len(block)

    def latest(self, seconds: float) -> tuple[np.ndarray, np.ndarray]:
        """(time in s, 0 is now; volts [samples x channels]): a copy for the display."""
        with self._lock:
            n = min(len(self._ring), self._at, round(seconds * self._shown_rate))
            if n <= 0:
                return np.zeros(0), np.zeros((0, len(self.cfg["channels"])))
            v = self._ring[(self._at - n + np.arange(n)) % len(self._ring)]
        return (np.arange(n) - n + 1) / self._shown_rate, v

    @property
    def rate(self) -> float:
        return self.device.rate if self.device is not None else float(self.cfg["analog_in"]["sample_rate_hz"])

    # ------------------------------------------------------------------ writing
    def _write_loop(self, blocks, rate):
        r, trigger = self.cfg["recorder"], self.cfg["trigger"]
        names = [c["name"] for c in self.cfg["channels"]]
        insist = Insist(lambda text: self._msg(text, "WARN"), self._halt.is_set, "The samples", give_up_s=self.LAST_S)

        def again(do):
            """Until it works, as long as there is room for what comes in meanwhile."""
            def once():
                try:
                    return do()
                except FileExistsError:
                    raise
                except OSError as error:
                    if blocks.qsize() > 0.9 * blocks.maxsize:
                        raise _NoRoom(str(error)) from error
                    raise
            return insist(once, self._saves_to)
        self._again = again
        why = ""
        cut = Splitter(names.index(trigger["channel"]), float(trigger["threshold_v"]), 0, 0, round(FOLLOWS_S * rate))
        try:
            while not isinstance(block := blocks.get(), str):
                cut.pre, cut.post = (round(float(r[k]) * rate) for k in ("pre_s", "post_s"))
                for what, part, *data in cut.feed(block):
                    if what == "start":
                        self._begin(part, rate)
                    elif what == "data":
                        self._write(self._files[part], data[0])
                    elif what == "fall":
                        self._files[part].look.fell.set()
                    else:
                        self._end(part)
            why = block
            for part in list(self._files):
                f = self._files[part]
                because = block or "listening was stopped"
                if part.fall is None:
                    f.problems.append(f"ended before the signal went low: {because}")
                else:
                    f.problems.append(f"less than the set time after the signal: {because}")
                self._end(part)
        except Exception as error:  # not expected
            why = f"{type(error).__name__}: {error}"
            self._msg(f"Recording has failed: {type(error).__name__}: {error}", "ERROR")
            self._halt.set()
            for part in list(self._files):
                self._files[part].problems.append(f"incomplete: {error}")
                self._end(part)
            while not isinstance(blocks.get(), str):  # the reader must not wait for room in the queue
                pass
        finally:
            self.listening = False
            if why and not why.startswith("The disk") and not self._over.is_set():
                threading.Thread(target=self._listen_again, name="listen again", daemon=True).start()

    def _begin(self, part, rate):
        f = self._files[part] = _File(part, rate, self.cfg)
        f.training, f.events = self.training.journal, self.events.journal
        self._recording += 1
        f.look = self.follower.rise(part.follows, part.whole)
        self.notes.sign_in(self.cfg, f.look, "", are_tests(self), role="listener")

        def look():
            f.vr = self._ask_vr()
        f.vr_look = threading.Thread(target=look, name="VR controller", daemon=True)  # the samples must not wait for it
        f.vr_look.start()
        if not part.whole:
            f.problems.append("the signal was high already when listening started")
        elif (short := round(float(self.cfg["recorder"]["pre_s"]) * rate) - (part.rise - part.first)) > 0:
            f.problems.append(f"{short} samples fewer before the signal than set: listening had only just started")
        threading.Thread(target=self._check_disk, name="free space", daemon=True).start()  # only a message: the samples must not wait for it
        name = f"aux_{f.started:%Y%m%d_%H%M%S}"
        n = 1
        while f.writer is None and not f.failed:
            f.base = name if n == 1 else f"{name}_{n}"
            n += 1
            if (self._saves_to / f"{f.base}.ach").exists():
                continue
            try:
                f.writer = self._again(partial(LvdWriter, self._saves_to / f"{f.base}{f.raw}", rate, len(f.channels), f.started,
                                               float(self.cfg["analog_in"]["range_v"])))
            except FileExistsError:
                continue
            except (OSError, _NoRoom) as error:
                self._failed(f, error)
        self.current, self.saved_s = f.base, 0.0
        if f.writer is not None:
            self.outside.begin(part, self._saves_to / f.base, rate)

    def _failed(self, f, error):
        f.failed = True
        f.problems.append(f"writing failed: {error}")
        self._msg(f"{f.base} cannot be written, data are being lost: {error}", "ERROR")

    def _write(self, f, data):
        if not f.failed:
            try:
                self._again(partial(f.writer.write, data if f.columns is None else data[:, f.columns]))
            except (OSError, _NoRoom) as error:
                self._failed(f, error)
        if f.failed:
            f.missing += len(data)
        elif f.base == self.current:
            self.saved_s = f.writer.samples / f.rate

    def current_stack_id(self) -> int | None:
        """Of the running recording, as soon as it is known."""
        f = next((f for f in list(self._files.values()) if f.base == self.current), None)
        return f.look.number if f is not None and f.look is not None else None

    def current_name(self) -> str:
        """Of the running recording: with its stack ID as soon as that is known."""
        number = self.current_stack_id()
        return self.current if number is None else f"{self.cfg['file_prefix']}{number}"

    def _end(self, part):
        f = self._files.pop(part)
        f.look.fell.set()
        self.outside.end(part)
        self._finish.put(f)
        self._recording -= 1

    # ------------------------------------------------------------------ finishing
    def _finish_loop(self):
        while (f := self._finish.get()) is not None:
            try:
                self._complete(f)
            except Exception as error:
                self._save_pulses(f, self._saves_to if f.writer is None else f.writer.path.parent)  # they were given all the same
                self._msg("; ".join([f"{f.base} could not be completed: {error}", *f.problems]), "ERROR")

    def _ask_vr(self) -> dict | str:
        """The settings of the VR controller for the .ach file, or why they are missing."""
        if self.vr_file is None:
            return {}
        try:
            return status.read(self.vr_file)
        except Exception as error:
            return str(error) or type(error).__name__

    def _vr_lines(self, f) -> tuple[dict, dict]:
        """(lines of the VR controller, what was different at the start). What is odd goes to the log and is no problem of the
        recording: its signals are complete, and changing a setting may be intended."""
        end = self._ask_vr()  # first: the next setting may come soon
        f.vr_look.join(timeout=5)
        start = f.vr
        why = next((v for v in (end, start) if isinstance(v, str)), "")
        if why:
            self._msg(f"{f.base}: settings of the VR controller may be missing: {why}.", "WARN")
        start, end = ({} if isinstance(v, str) else v for v in (start, end))
        if start and end:
            changed = {k: start.get(k, "") for k in {**start, **end} if start.get(k) != end.get(k)}
            if changed:
                self._msg(f"{f.base}: settings of the VR controller were changed during the recording: {', '.join(changed)}.")
            return end, {f"at_start.{k}": v for k, v in changed.items()}
        if (start or end) and not why:
            self._msg(f"{f.base}: the VR controller was {'closed' if start else 'opened'} during the recording.", "WARN")
        return start or end, {"vr_controller": "read at the start only" if start else "read at the end only"} if start or end else {}

    def _describe(self, f, folder: Path) -> dict:
        """For engines that record something of their own: more lines for the .ach file of a recording that is on the disk.
        What is wrong with it goes into f.problems."""
        return {}

    def _write_vrd(self, f, folder: Path) -> None:
        """What the virtual reality showed during the recording, if it was the 2D tunnel or the sparse noise."""
        if self.vr_shown is None or f.writer is None:
            return
        began = f.started.timestamp()
        ended = time.time() if f.part.fall is None else began + (f.part.fall - f.part.rise) / f.rate
        try:
            for file in runs.save_vrd(self.vr_shown, folder / f.base, began, ended, {"hostname": socket.gethostname().lower(), "file": f"{f.base}.vrd"}):
                self._msg(f"{file.name}: what the virtual reality showed.")
        except Exception as error:
            f.problems.append(f"the .vrd file of the virtual reality could not be written: {error}")

    def _save_pulses(self, f, folder: Path) -> None:
        try:
            self.stim.file_saved(f.part.rise, folder / f.base, f.rate)
        except OSError as error:
            f.problems.append(f"the times of the stimulation could not be written: {error}")

    def _complete(self, f):
        again = self._at_end
        vr, vr_start = self._vr_lines(f)
        folder, temporary, samples = self._saves_to, f.base, 0
        if f.writer is not None:
            folder, samples = f.writer.path.parent, f.writer.samples
            try:
                again(f.writer.close)
            except OSError as error:
                f.problems.append(f"the file could not be completed: {error}")
        if f.missing:
            f.problems.append(f"{f.missing} samples were not saved")
        f.look.done.wait(2 * self.follower.READ_S + 1)
        number = f.look.number
        if number is None:
            f.problems.append(f"no stack ID: {f.look.why or 'the main program did not answer in time'}")
        elif f.writer is not None:
            name = f"{self.cfg['file_prefix']}{number}"
            if (folder / f"{name}{f.raw}").exists() or not _claim(folder / f"{name}.ach"):
                f.problems.append(f"there are files of {name} already, they were not touched")
            else:
                try:
                    again(partial(savefile.replace, f.writer.path, folder / f"{name}{f.raw}"))
                    f.base = name
                except OSError as error:
                    (folder / f"{name}.ach").unlink(missing_ok=True)
                    f.problems.append(f"could not be renamed to {name}: {error}")
        self._write_vrd(f, folder)
        f.problems += self.outside.complete(f.part, folder / f.base)
        trigger, stim = f.trigger, self.stim.of_file(f.part.rise)
        if f.writer is not None and f.training is not None:
            try:
                rule = self.training.save_part(f.training, folder / f.base, f.part.first, f.part.first + samples + f.missing, f.part.rise, f.rate)
            except OSError as error:
                rule = ""
                f.problems.append(f"the events of the training could not be written: {error}")
            trained = {"training": rule} if rule else {}
            try:
                if rule := self.events.save_part(f.events, folder / f.base, f.part.first, f.part.first + samples + f.missing, f.part.rise, f.rate):
                    trained["behaviour_events"] = rule
            except OSError as error:
                f.problems.append(f"the behaviour events could not be written: {error}")
        else:
            trained = {}
        if f.writer is not None:
            try:
                more = self._describe(f, folder)
            except Exception as error:
                more = {}
                f.problems.append(f"it is saved, but could not be worked on: {error}")
            try:
                again(partial(write_ach, folder / f"{f.base}.ach", {**self.cfg, "channels": f.channels}, f.rate, number, socket.gethostname().lower(), {
                    "trigger_channel": trigger["channel"], "trigger_threshold": trigger["threshold_v"],
                    "samples": samples, "samples_before_trigger": f.part.rise - f.part.first,
                    "samples_trigger_high": "" if f.part.fall is None else f.part.fall - f.part.rise,
                    "started": f.started.isoformat(timespec="milliseconds"), "recorded_as": temporary,
                    "problems": "; ".join(f.problems),
                    **({"raw_ending": own} if (own := said(f.raw, ".lvd")) else {}),
                    **({"channels_not_saved": ", ".join(f.left_out)} if f.left_out else {}), **more, **trained, **vr_start,
                    **{f"stim.{k}": words for k, words in (stim.settings if stim else {}).items()}}, vr))
            except OSError as error:
                f.problems.append(f"the .ach file could not be written: {error}")
        self._save_pulses(f, folder)
        self.recordings.append({"base": f.base, "started": f.started.strftime("%Y-%m-%d %H:%M:%S"), "seconds": samples / f.rate,
                                "stack_id": number, "status": "Problem" if f.problems else "Saved",
                                "problems": list(f.problems), "folder": str(folder)})
        self.notes.sign_out(self.cfg, number, f.base, [folder], f.problems, are_tests(self),
                            started=f.started.isoformat(timespec="milliseconds"), seconds=samples / f.rate)
        self._msg(f"{f.base}: {samples / f.rate:.1f} s saved" + "".join(f"; {p}" for p in f.problems) + ".",
                  "ERROR" if f.problems else "INFO")
