"""The part that must not wait: reads the board, looks for events, answers them, and writes the files. No Qt in here.

It runs in a process of its own (engine.py), at high priority, so that drawing in the window never holds up the closed loop. It has two speeds:

    read -> detectors -> rules -> output        with every block. While the closed loop is on, a block is a fraction of a millisecond: an event
                                                waits for the end of its block, and that is most of the delay
    what is due                                 trains and protocols begin at their very sample; until then blocks are short, too (_look_ahead)
    what was read since the last time           REST_S at once, because each of these steps takes nearly as long for a few samples as for many;
                                                at once if the start trigger comes that something waits for
         -> triggers of the stimulator
         -> copy for the display, seal test
         -> cut into recordings -> [writer thread] -> disk

If it is late, it reads all that waits at once and catches up (EphysBoard.due): then an answer is late, but no sample is lost.

All decisions about names, stack IDs and what is told to the user are made in the engine; the core only gets commands, and answers with
messages (kind, content):

    about           of a board for electrodes: what it has found and set
    limits          what its output for the command and its inputs can do, if that is known
    ready, failed   the board is open, or why not
    log             (words, level)
    listening       {rate}
    stopped         why, or an empty text
    started, ended  of a file, with its number
    fell            the start trigger of this file is low: (number, does the recording go on in another file)
    event           (kind, name, sample, value, unit)
    unarmed         why the stimulation through electrodes was ended
    given, cut      pulses that began (Given); of which modules and signals the last one ended early, and at which sample
    now             what the window shows, ten times per second
    done            answer to a command that waits for one: (number, value, error)
    closing         bytes that still wait for the disk, a few times per second while it does not listen
"""

from __future__ import annotations

import csv
import dataclasses
import datetime
import gc
import io
import math
import queue
import sys
import threading
import time
import traceback
from collections import deque
from pathlib import Path
from typing import NamedTuple

import numpy as np

from ... import drivers
from ..auxrec.splitter import Splitter
from ..endings import raw_ending
from ..function_generator import TRAIN_S, Blinker, high_ms
from ..stim.control import HEAD
from . import detectors
from .electrical import Failed, Runner
from .images import Images
from .loop import Loop, command_volts
from .oefile import GrowingFile, StreamWriter
from .protocol import command_hz, holding_volts, samples, seal_result
from .settings import COMMAND, TTL, block_of, electrodes, input_of, kind, late_ms, latency_ms, reference, sample_type, uses_lines
from .sync import RandomPulses
from .units import HEAD as UNITS_HEAD, Units

FOLLOWS_S = 1.0  # the signal low for less: next file of the same recording, as in the auxiliary recorder
LOW_S = 0.01  # so long the start trigger is low between two files of a recording that is started here, as that of the imaging
CHANGE_S = 0.25  # with stimulation a file does not end sooner than this after its start trigger: the next one may come, and the current goes on
REST_S = 0.005  # all but the closed loop is done for so many samples at once
NEAR_S = 0.1  # so long before something is due the blocks become short
TELL_S = 0.1
AGES = 4096  # rounds of the closed loop of which the delay is kept, a second or more
MOST = 99  # percent of the rounds are not later than what is told as reached
QUEUE_BYTES = 1e9  # what may wait in memory for the disk: 7 minutes of 32 electrodes and 8 inputs at 30 kHz
SLOW_S = 5.0  # so much waiting is told
PART_BYTES = 1 << 18  # so much is written at once if it is there, 0.1 s of 40 channels at 30 kHz; 16 times as much if more than WAIT_BYTES wait
WAIT_BYTES = 3e7
AGAIN_S = 0.5  # a write that failed is tried again after this
GIVE_UP_S = 60.0  # when the program is closed, a disk that takes nothing for so long is given up
STILL_S = 5.0  # a call that has not come back for so long is told
# What starts something is not done when it comes too late: nobody expects it any more. What ends it, if it was already on the way.
LATE = {"listen": ("stop",), "load": ("abort", "it was ready too late"), "arm": ("abort", "it was ready too late"), "record": ("record", False),
        "seal": ("seal", None, ""), "protocol": ("protocol", None, "", None), "give": (), "impedances": ()}
FLAT_S = 0.5  # a headstage whose electrodes all stay at the same number for so long gives no signal
START_LINE, SYNC_LINE = "line:start", "line:sync"  # what test() takes beside the names of the pulse outputs
TEST_S = 0.1  # a pulse by hand: long enough to be seen
EVENTS_HEAD = "sample,time_s,kind,name,value,unit\n"
GIVEN_HEAD = (*HEAD, "current_ua")  # of _estim.csv
RULES = "Closed loop"  # instead of the module


class Given(NamedTuple):
    """A pulse that was given. on, off: samples since the start of listening, not always whole ones: outputs can have shorter steps than inputs."""
    module: str
    signal: str
    line: str
    on: float
    off: float
    shape: str = "ttl"
    volts: float | None = None
    ua: float | None = None


ENDED = "the recording ended"
DISK = "the disk does not keep up with writing"
MAY_GO_ON = "The stimulator may still give current: switch the XDAQ off."


def _quoted(text) -> str:
    """For a .csv file."""
    return '"' + str(text).replace('"', '""') + '"'


def _lateness(ms) -> dict | None:
    return {"count": len(ms), "late_ms": float(np.median(ms)), "slowest_ms": max(ms)} if ms else None


class _Lines:
    """A text file beside the raw data (events, pulses). It never holds up the raw data: what cannot be written now waits for the next lines, and at
    the end goes into a file beside the raw data."""

    def __init__(self, path: Path, spare: Path, head: str):
        self.path, self.spare, self._head, self._file, self._waits = path, spare, head, None, [head]
        self.write("")

    def write(self, text: str) -> None:
        self._waits.append(text)
        try:
            self._flush()
        except OSError:
            pass

    def _flush(self) -> None:
        if self._file is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._file = GrowingFile(self.path)
        self._file.append("".join(self._waits).encode())
        self._waits = []

    def close(self) -> str:
        """What is wrong with it, or an empty text."""
        try:
            self._flush()
            self._file.close()
            return ""
        except OSError as error:
            rest = "".join(self._waits)
            self.spare.write_text(rest if rest.startswith(self._head) else self._head + rest, encoding="utf-8", newline="\n")
            return f"{self.path.name} could not be written ({error}), the rest of it is beside the raw data"


class _Recording:
    """The files of one recording, while they are written."""

    def __init__(self, base, details, rate, channels, first, about):
        self.base, self.details, self.first, self.rate = Path(base), Path(details), first, rate
        self.how = about["ending"], rate, channels, first, about["source"], about["stream"], about["digital"], about["here"], about["rise"], about["raw"]
        self.more = about["more"]
        self.stream: StreamWriter | None = None
        self.failed, self.missing = "", 0
        self.events = self._lines("events", EVENTS_HEAD)
        self.given: _Lines | None = None
        self.units: dict[str, Units] = {}

    def _lines(self, what, head) -> _Lines:
        name = f"{self.base.name}_{self.how[0]}_{what}.csv"
        return _Lines(self.details / name, self.base.with_name(name), head)

    def data(self, block) -> None:
        if self.stream is None:
            self.base.parent.mkdir(parents=True, exist_ok=True)
            self.stream = StreamWriter(self.base, *self.how, **self.more)
        if self.stream.lines:  # the last column
            self.stream.write(block[:, :-1], block[:, -1].view(np.uint16))
        else:
            self.stream.write(block)


class Writer:
    """Writes in a thread of its own, so that a slow disk does not stop the reading. While the disk is full or its server is gone, the raw data wait in
    memory, in order, and are written once it is possible again. A server needs its time for each call, so what waits is written in larger parts."""

    def __init__(self, tell):
        self.tell = tell
        self._given_bytes = self._written_bytes = 0  # each is changed by one thread only
        self.queue: queue.Queue = queue.Queue()
        self._files: dict[int, _Recording] = {}
        self._closing = threading.Event()
        self._thread = threading.Thread(target=self._run, name="write", daemon=True)
        self._thread.start()

    @property
    def bytes(self) -> int:
        """So many samples wait."""
        return self._given_bytes - self._written_bytes

    def put(self, what, number, *data, size=0) -> None:
        """size: bytes of the samples."""
        self._given_bytes += size
        self.queue.put((what, number, data))

    def _run(self):
        while (item := self.queue.get()) is not None:
            what, number, data = item
            try:
                getattr(self, f"_{what}")(number, *data)
            except Exception as error:  # what is not the raw data
                self.tell("log", (f"The files of a recording are not complete: {error or type(error).__name__}", "ERROR"))

    def _open(self, number, *how):
        self._files[number] = _Recording(*how)

    def _rose(self, number, at):
        """The start trigger came later than the recording began."""
        f = self._files[number]
        f.how = *f.how[:-1], at
        if f.stream is not None:
            f.stream.rose(at)

    def _images(self, number, rise):
        """The images that belong to it have begun."""
        if (stream := self._files[number].stream) is not None:
            try:
                stream.images_began(rise)
            except OSError:  # it is written with the end
                pass

    def _data(self, number, pieces):
        """pieces: samples that follow each other."""
        f = self._files[number]
        while pieces:
            most = PART_BYTES * (1 if self.bytes < WAIT_BYTES else 16)  # to put more together would hold up the closed loop, but the raw data come first
            size = n = 0
            while size < most:
                if n == len(pieces):
                    following = self.queue.queue[0] if self.queue.queue else None  # nobody else takes anything out
                    if following is None or following[:2] != ("data", number):
                        break
                    pieces = [*pieces, *self.queue.get()[2][0]]
                size += pieces[n].nbytes
                n += 1
            self._write(f, pieces[0] if n == 1 else np.concatenate(pieces[:n]))
            pieces = pieces[n:]
            self._written_bytes += size

    def _write(self, f, block):
        told = False
        while not f.failed:
            try:
                f.data(block)
                if told:
                    self.tell("log", ("The raw data are being written again, nothing was lost.", "WARN"))
                return
            except FileExistsError as error:
                f.failed = f"writing failed: {error}"
            except OSError as error:
                if not told:
                    told, since = True, time.monotonic()
                    self.tell("log", (f"The raw data cannot be written now: {error}. They wait in memory until {f.base.parent} can be written again.", "ERROR"))
                if self._closing.wait(AGAIN_S):
                    since = max(since, self._closed)
                    if time.monotonic() - since > GIVE_UP_S:
                        f.failed = f"writing failed: {error}"
                    time.sleep(AGAIN_S)
            except Exception as error:
                f.failed = f"writing failed: {error or type(error).__name__}"
            if f.failed:
                self.tell("log", (f"A recording cannot be written, data are being lost: {f.failed}", "ERROR"))
        f.missing += len(block)

    def _rows(self, number, rows):
        f = self._files[number]
        out = []
        for kind, name, sample, value, unit in rows:
            if kind == "spike" and unit:
                f.units.setdefault(name, Units(f.rate, f.first - 1)).add(unit, sample, value)
            value = f"{int(value) - f.first}" if kind == "rule" else f"{value:.6g}"  # of a rule: the sample of its event
            unit = _quoted(unit) if "," in str(unit) else unit  # why something failed
            out.append(f"{sample - f.first},{sample / f.rate:.6f},{kind},{_quoted(name)},{value},{unit}\n")
        f.events.write("".join(out))

    def _given(self, number, rows, rise):
        """All pulses, as in the files of the other modules of the Stim page: engine/stim/control.py. rows: (number of the pulse, Given)"""
        f = self._files[number]
        out = io.StringIO()
        if f.given is None:
            csv.writer(out).writerow(GIVEN_HEAD)
            f.given = f._lines("estim", out.getvalue())
            out = io.StringIO()
        csv.writer(out).writerows(
            [g.module, g.signal, g.line, k, f"{(g.on - rise) / f.rate:.6f}", f"{(g.off - rise) / f.rate:.6f}",
             math.floor(g.on - rise + 1e-6), math.ceil(g.off - rise - 1e-6), g.shape,  # the samples in which it was
             *("" if v is None else v for v in (g.volts, g.ua))] for k, g in rows)
        f.given.write(out.getvalue())

    def _new_units(self, number, detector):
        self._files[number].units.pop(detector, None)

    def _list_units(self, f, sorted_, end) -> _Lines | None:
        """The numbers of each unit. sorted_: what the core knows of them, by the name of the detector."""
        rows = []
        for name, s in sorted_.items():
            if (units := f.units.get(name)) and s["since"] is not None:
                units.since = max(f.first, s["since"])
                rows += units.rows(name, s["channels"], end, s["means"], s["unit"])
        if not rows:
            return None
        out = io.StringIO()
        csv.writer(out, lineterminator="\n").writerows([UNITS_HEAD, *rows])
        return f._lines("units", out.getvalue())

    def _end(self, number, about):
        f = self._files.pop(number)
        about["samples"], about["missing"] = f.stream.samples if f.stream else 0, f.missing
        problems = [f.failed] if f.failed else []
        if f.stream is not None:
            try:
                f.stream.close(about["fall"], about["images"])
            except OSError as error:
                problems.append(f"a file could not be completed: {error}")
        try:
            units = self._list_units(f, about.pop("units"), f.first + about["samples"])
        except Exception as error:  # they can be computed again
            units = None
            problems.append(f"the numbers of the units could not be written: {type(error).__name__} {error}")
        for lines in (f.events, f.given, units):
            try:
                problems += [words] if lines is not None and (words := lines.close()) else []
            except OSError as error:
                problems.append(f"{lines.path.name} could not be written: {error}")
        about["problems"] += problems
        self.tell("ended", (number, about))

    def close(self):
        """Waits for the disk as long as it takes something."""
        self._closed = time.monotonic()
        self._closing.set()
        self.queue.put(None)
        while self._thread.is_alive():
            self._thread.join(timeout=1.0)
            self.tell("closing", self.bytes)


class Core:
    def __init__(self, cfg: dict, tell, ring=None):
        """tell(kind, content). ring: [samples x channels], of settings.sample_type(), and an int64 array whose first number counts the samples, both shared with the engine."""
        self.cfg, self.tell, self.ring = cfg, tell, ring
        self.device, self.listening = None, False
        self.dtype = np.dtype(sample_type(cfg))
        self.cell = kind(cfg) == "patch"
        self.out = None  # what gives pulses and the start trigger: the board itself, or an NI board beside the one for electrodes
        self.writer = Writer(tell)
        self._number = 0  # of recordings
        self._parts: dict = {}  # Part -> number
        self._wanted = self._early = False  # a recording is started by the program; it is that of the start trigger, which will come
        self._alone = False  # the last recording was one of this program alone
        self._origin = 0  # sample at which the start trigger of its first file has come
        self._divides: tuple | None = None  # number of the file that is followed by another one when it has lasted so many samples
        self._changes, self._low = False, None  # the next file begins in a moment; started_by here: the start trigger is low for it since this sample
        self._rises = None  # sample at which the start trigger of an early recording has come
        self._images: Images | None = None  # started_by here: the start trigger of the imaging that follows, if it comes back on a wire
        self._detectors: list = []
        self._quick: tuple = ([], None, None)  # those that a rule asks for, see _together
        self._others: deque = deque()  # and the others, each alone: [_together, sample up to which it has looked]
        self._unseen: deque = deque()  # (first sample, block): what some of the others have not looked at yet
        self._loop = None
        self._seal = self._protocol = self._starts = self._leader = None
        self._loaded: list = []  # Programs that the stimulator is ready for
        self._sites: list[int] = []  # which of them are armed
        self._runner: Runner | None = None  # of the recording that runs, or the last one
        self._pulses: list[Given] = []  # that ended, and are not in a file yet
        self._planned: list[Given] = []  # of protocols and rules: to come, in the order in which they begin
        self._begun: list[Given] = []  # and those that run
        self._count: dict = {}  # recording, module and signal: pulses in its file
        self._fell: int | None = None  # the start trigger is low since this sample
        self._held = 0.0  # V: the command, once a waveform is over
        self._told = 0.0
        self._due = self._protocol_due = math.inf  # the next start of a train or a protocol, and of the protocol alone
        self._watches = self._soon = False  # for the start trigger, in every block; catch_up() with the next one
        self._switched: list[tuple[int, bool]] = []  # started_by here: from this sample on the start trigger is high, or low
        self._late_ms: deque = deque(maxlen=100)  # so long after their time the last trains and protocols began
        self._answers_ms: deque = deque(maxlen=100)  # and the trains whose time counts from an event: to the first sample with current
        self._order: list[int] | None = None  # of the inputs, if the amplifier has them in another one than the channels
        self._factor: np.ndarray | None = None  # from the present scale to that of the running recording
        self._beyond = 0  # samples that did not fit into that scale
        self._blinkers: dict = {}  # START_LINE or SYNC_LINE, by hand: what sets it up and down
        self._trains: dict = {}  # pulse output, by hand: its wave

    # ------------------------------------------------------------------ commands
    def open(self) -> str:
        import scipy.signal  # noqa: F401  loaded now, because on a busy computer that takes seconds, and Listen should not wait for it
        self.device, label, _ = drivers.connect(self.cfg, kind(self.cfg))
        if self.cell:
            self.out = self.device
        elif uses_lines(self.cfg):
            try:
                self.out, lines, _ = drivers.connect(self.cfg, "lines")
            except Exception as error:
                device, self.device = self.device, None
                device.close()
                raise RuntimeError(f"{drivers.KIND_NAMES['lines']}: {error}") from error
            self.out.device, self.device.lines = self.device, self.out
            label = f"{label}, {lines}"
        return label

    def about(self) -> dict:
        """What a board for electrodes has found and set."""
        return {} if self.cell else {**self.device.about(), "sample_rate_hz": self.device.rate, "can_measure": self.device.can_measure,
                                      "finds_shunts": self.device.finds_shunts}

    def impedances(self) -> tuple[dict, list]:
        """{name of the channel: (ohm, degrees)}, and the shunts: [(name, the other name or GROUND, how much of the voltage of one is also at the other)]"""
        if self.listening:
            raise RuntimeError("Not while listening: the board measures with a signal of its own.")
        self._loaded, self._sites = [], []  # it changes the settings of the headstage
        found, shunts = self.device.impedances(float(self.cfg["electrodes"]["impedance_hz"]))
        names = {c["input"]: c["name"] for c in self.cfg["channels"]}
        return {c["name"]: found[c["input"]] for c in self.cfg["channels"] if c["input"] in found}, [(names[a], names.get(b, b), share) for a, b, share in shunts]

    def test(self, output: str, on: bool, wave: dict | None = None) -> None:
        """An output by hand, to check its wire: START_LINE and SYNC_LINE stay as they are set, a pulse output gives one pulse of TEST_S. With a wave
        (function_generator.py) the lines go up and down until they are switched off, and a pulse output gives a train of TRAIN_S."""
        if self.listening:
            raise RuntimeError("Not while listening.")
        if output in (START_LINE, SYNC_LINE):
            put = self.out.start_line if output == START_LINE else self.out.sync
            if output in self._blinkers:
                self._blinkers.pop(output).end()
            if on and wave:
                self._blinkers[output] = Blinker(put, wave, lambda why: self.tell("log", (f"The function generator has ended: {why}", "ERROR")))
            else:
                put(on)
            return
        if self._trains.pop(output, None) is not None:  # the counters are only stopped together: the others begin again
            self.out.disarm()
            for other, own in self._trains.items():
                self._train(other, own)
        if on and wave:
            self._train(output, wave)
            self._trains[output] = wave
        elif on:
            self.out.arm(output, 0.0, TEST_S, 1, 1.0)
            self.out.fire(output)

    def _train(self, output: str, wave: dict) -> None:
        self.out.arm(output, 0.0, high_ms(wave) / 1000, max(1, round(TRAIN_S * wave["hz"])), wave["hz"])
        self.out.fire(output)

    def _end_blinkers(self) -> None:
        while self._blinkers:
            self._blinkers.popitem()[1].end()

    def tests_off(self) -> None:
        self._trains.clear()
        self._end_blinkers()
        if self.out is not None and not self.listening:
            self.out.disarm()
            self.out.start_line(False)
            if self.out is not self.device:
                self.out.sync(False)

    def arm(self, programs: list) -> bool:
        """These sites get current in the next recordings, and only these. False: load() is needed first."""
        if self._runner is not None and not self._runner.done:
            raise RuntimeError("Not while the stimulation runs.")
        if not all(p in self._loaded for p in programs):
            return False
        self._sites = [self._loaded.index(p) for p in programs]
        return True

    def load(self, programs: list) -> None:
        """Get the stimulator ready for these sites, and arm them. Not while listening."""
        if self.listening:
            raise RuntimeError("Not while listening.")
        self._loaded, self._sites = [], []
        if any(abs(p.rate - self.device.rate) > 1e-6 * p.rate for p in programs):
            raise RuntimeError(f"The board runs at {self.device.rate:g} samples per second, not as set.")
        self.device.load(programs)
        self._loaded, self._sites = list(programs), list(range(len(programs)))

    def abort(self, why: str = "Stop was pressed") -> None:
        """No current any more, at once, and nothing armed. The recording goes on. why: goes after "because"."""
        self._sites = []
        if self._runner is not None and not self._runner.done:
            self._runner.stop(why)
        self._halt()

    def _end_current(self, why: str) -> None:
        """Of the recording that ended. What is armed stays so for the next one."""
        if self._runner is not None and not self._runner.done:
            self._runner.stop(why)
            self._halt()

    def _halt(self) -> None:
        if self._loaded:
            try:
                self.device.halt()
            except Exception as error:
                self.tell("log", (f"{error}. {MAY_GO_ON}", "ERROR"))

    def listen(self, armed: bool = False) -> dict:
        """Start. Returns what the engine needs to read the ring. armed: as the window shows it; what is armed here beyond that gives nothing."""
        self.names = [c["name"] for c in self.cfg["channels"]]
        if not armed:
            self._sites = []
        self.tests_off()
        try:
            self.device.start()
            return self._listen()
        except Exception:  # not half started: the next try begins from the start
            for board in self._boards():
                try:
                    board.stop()
                except Exception:
                    pass
            raise

    def _listen(self) -> dict:
        cfg = self.cfg
        self.rate, self._lost, self._silent = self.device.rate, 0, False
        self._inputs, self._parts = [c["input"] for c in cfg["channels"]], {}
        self._order = self._factor = self.per_bit = None
        self.gains(cfg["channels"])
        trigger = cfg["trigger"]["channel"]
        self.here = cfg["started_by"] == "here"
        self._trigger = self.names.index(trigger) if trigger in self.names else None
        self._ttl = int(m[1]) if (m := TTL.fullmatch(trigger)) else 0
        wired = self._ttl or self._trigger is not None or not self.cell and str(cfg["lines"]["start_in"]).strip()
        self._images = Images(self.rate) if self.here and wired else None
        self._sync = RandomPulses(cfg["sync"]) if not self.cell and cfg["lines"]["sync"] else None
        self._cut = Splitter(0, 0.0, 0, 0, round(FOLLOWS_S * self.rate))
        self._waits, self._rows, self.taken, self._rest_n = [], [], 0, max(1, round(REST_S * self.rate))
        self._ages, self._rounds, self.reached, self._reached_at, self._measured = np.zeros(AGES, np.int64), 0, None, 0.0, 0
        self._start_s: deque = deque(maxlen=100)  # so long the last starts of an output took
        self._next, self._command_free = None, 0  # the rule for which the command is prepared; from this sample on no waveform of a rule runs
        self.pos, self._wanted, self._early, self._alone, self._starts, self._high, self._line = 0, False, False, self.here, None, False, False
        self._origin, self._divides, self._changes, self._low = 0, None, False, None
        self._seal = self._protocol = self._runner = None
        self._pulses, self._planned, self._begun, self._count, self._fell = [], [], [], {}, 0
        self._switched, self._soon = [], False
        self._late_ms.clear()
        self._answers_ms.clear()
        self._blind = self._slow = False  # the line of the start trigger cannot be read any more; the disk is behind
        self._flat = {}  # headstage: [its columns, since how many samples all of them stay at one number]
        for k, c in enumerate([] if self.cell else cfg["channels"]):
            what, headstage, _ = input_of(c)
            if what in ("amp", "eeg"):
                self._flat.setdefault(headstage, [[], 0])[0].append(k)
        if self.ring is not None:
            self.ring[1][0] = 0
        self._build(anew=True)
        self._pace()
        if why := self.hold():
            raise RuntimeError(f"The command cannot be given: {why}")
        self.listening = True
        return {"rate": self.rate, "per_bit": self.per_bit.tolist(), "digital": self.device.digital}

    def settings(self, sections: dict) -> None:
        """New detectors, rules, command and so on. Channels, board and rate need stop and listen."""
        self.cfg.update(sections)
        if self.device is not None:
            self.device.cfg.update({k: v for k, v in sections.items() if not k.startswith("_")})
        if self.listening:
            if {"event_detectors", "closed_loop", "pulse_outputs", "command", "reference"} & set(sections):
                self._build()
                self._pace()
            if "command" in sections and self._seal is None and self._protocol is None:
                self.hold()

    def _pace(self) -> None:
        """How much is read at once."""
        d, on = self.device, bool(self.cfg["closed_loop"]["on"])
        self._look_ahead()
        self._rounds, self.reached, self.start_ms = 0, None, None
        self._slower_ms = 1000 * (d.sends - d.block) / self.rate if on and d.sends > 2 * d.block else 0.0  # Open Ephys: whole packets of USB
        if self._slower_ms and latency_ms(self.cfg) < 1000 * d.sends / self.rate:
            self.tell("log", (f"The board sends {1000 * d.sends / self.rate:.1f} ms at once, as was right when listening started. Stop listening and listen "
                              f"again: only then the closed loop can answer within {latency_ms(self.cfg):g} ms.", "WARN"))

    def _running_parts(self) -> list:
        """The recordings after their start trigger and before its end. A file also has some time before and after."""
        return [p for p in self._parts if p.fall is None and not p.early]

    def _look_ahead(self) -> None:
        """When something is to begin, and how much is read at once until then: little while the closed loop is on, before a start, and as long as something
        waits for the start trigger."""
        s, running = self._starts, self._running_parts()
        comes = running and s is not None and s["wait_s"] is not None and s["since"] <= self._origin  # a recording that has begun after it was set
        self._protocol_due = self._origin + s["wait_s"] * self.rate if comes else math.inf
        self._due = min(self._protocol_due, math.inf if self._runner is None else self._runner.due)
        waits = (s is not None or bool(self._sites)) and not (running if self.here else self._line)
        # a line of the NI board beside the electrodes takes too long to be asked in every block
        self._watches = waits and not self.here and (self._ttl > 0 or self._trigger is not None)
        quick = self.cfg["closed_loop"]["on"] or self._watches or waits and self.here or self._due - self.taken < NEAR_S * self.rate
        self.device.block = block_of(self.cfg, self.rate, bool(quick))

    def _start_on_time(self) -> None:
        """What is due before the next samples are there begins at its very sample, as far as a program can do that."""
        d, until = self.device, time.perf_counter() + 2 * self.device.block / self.rate  # not for ever, if the board does not count on
        while (now := d.now()) < self._due and time.perf_counter() < until:
            pass
        if now < self._due:
            return
        if self._starts is not None and now >= self._protocol_due:
            due = self._protocol_due
            try:
                late = 1000 * (self._begin_protocol() - due) / self.rate
                self._late_ms.append(late)
                if late > late_ms(self.cfg):
                    self._trouble(f"the protocol began late, by {late:.1f} ms")
            except Exception as error:
                self._starts = None
                self.tell("log", (f"The protocol could not be started: {error}", "ERROR"))
        if self._runner is not None:
            try:
                self._runner.begin(now)
            except Exception as error:
                self._not_as_planned(error)
        self._look_ahead()

    def gains(self, channels: list) -> list:
        """The gain of the amplifier was changed. Returns the units for 1 in the file."""
        if self._parts:
            raise RuntimeError("Not during a recording: one file has one gain.")
        self._scale(channels)
        return self.per_bit.tolist()

    def _scale(self, channels: list) -> None:
        """Other units for 1 at an input, or a signal that comes to another input. A file keeps its scale and its channels: during a recording the
        samples are converted; otherwise the scale changes, and what is kept from before is converted."""
        self.cfg["channels"] = self.device.cfg["channels"] = channels
        # simulated devices also run while several inputs are not entered yet: then the place in the list tells them apart
        order = [self._inputs.index(c["input"]) if c["input"] or "" not in self._inputs else k for k, c in enumerate(channels)]
        self._order = None if order == list(range(len(order))) else order
        new = np.array([self.device.per_bit(c) for c in channels])
        old = new if self.per_bit is None else self.per_bit
        same = np.allclose(new, old, rtol=1e-9, atol=0)
        if self._parts:
            self._factor = None if same else new / old
            return
        if not same:
            if self.ring is not None:
                self._converted(self.ring[0], old / new, self.ring[0])
            self._beyond = 0
            self._cut.convert(lambda x: self._converted(x, old / new))
        self.per_bit, self._factor = new, None

    def _converted(self, samples, factor, into=None):
        """samples x factor of each channel, as whole numbers. What does not fit any more is the highest or the lowest."""
        into = samples.copy() if into is None else into
        if samples.dtype.kind == "f":
            into[:] = samples * factor
            return into
        for k in np.flatnonzero(np.abs(factor - 1) > 1e-9):
            v = np.rint(samples[:, k] * factor[k])
            self._beyond += int((np.abs(v) > 32767).sum())
            into[:, k] = np.clip(v, -32768, 32767)
        return into

    def amplifier(self, channels: list, command: dict, words: str) -> tuple | None:
        """The amplifier tells something else: mode, gains, what 1 V at the input for the command gives, or which signal comes where. Returns (units for
        1 in the file, the sample from which on it counts), None while not listening."""
        other = command != self.cfg["command"]
        self.cfg["command"] = self.device.cfg["command"] = command
        if not self.listening:
            self.cfg["channels"] = self.device.cfg["channels"] = channels
            return None
        if other:  # a waveform in the units of the old mode must not go on
            waited, self._starts = ["protocol"] * (self._starts is not None and self._protocol is None), None
            ended = self._end_waveforms() + waited
            if ended:
                self.tell("log", (f"The amplifier was changed, so the {' and the '.join(ended)} ended.", "WARN"))
            try:
                self._build()
            except Exception as error:  # the samples need their new units all the same
                self._trouble(f"the closed loop does not work with the new settings of the amplifier: {error}")
        self._scale(channels)
        self._note([("amplifier", words, self.pos, 0.0, "")])
        return self.per_bit.tolist(), self.pos

    def _rest(self) -> float:
        try:
            return holding_volts(self.cfg)
        except ValueError:
            return 0.0

    def hold(self) -> str:
        """The command goes to its holding value, and what was given ends. Returns why the board cannot do it, empty if it can: the recording does not
        depend on it."""
        if not self.cell:
            return ""
        self._cut_pulses(lambda g: g.line == COMMAND)
        self._next, self._command_free = None, 0
        try:
            self._held = holding_volts(self.cfg)
        except ValueError as error:
            self.tell("log", (f"No command is given: {error}", "WARN"))
            self._held = 0.0
        try:
            self.device.hold(self._held)
        except Exception as error:
            self._trouble(f"the command could not be set to its holding value, look at the amplifier: {error}")
            return str(error) or type(error).__name__
        return ""

    def _play(self, volts, hz: float, again: bool = False) -> int:
        """A waveform for the command, in place of the last one. If it cannot be started, the command goes to its holding value."""
        try:
            at = self.device.play(volts, hz, again)
        except Exception:  # the last one may have stood in the middle of a pulse
            self._seal = self._protocol = None
            self.hold()
            raise
        if self._command_free > self.pos:
            self._cut_pulses(lambda g: g.line == COMMAND, at)
        self._held, self._command_free = float(volts[-1]), 0
        return at

    def _end_waveforms(self) -> list[str]:
        """Seal test and protocol end, the command goes to its holding value. Returns what has ended."""
        ended = ["seal test"] * (self._seal is not None) + ["protocol"] * (self._protocol is not None)
        self._seal = self._protocol = None
        self.hold()
        self._note([(name, "stopped", self.pos, 0.0, "") for name in ended])
        return ended

    def _look_at_command(self) -> None:
        """Does the board still give the waveform? When a protocol is over: is the command where it should be?"""
        gives = self._seal is not None or self._protocol is not None or self._command_free > 0
        if gives and (why := self.device.failed()):
            ended = self._end_waveforms() or ["pulses of the closed loop"]
            self._trouble(f"the {' and the '.join(ended)} ended early, because the board stopped the command: {why}")
        elif self._protocol is not None and self.pos >= self._protocol["end"]:
            self._protocol = None
            try:
                same = holding_volts(self.cfg) == self._held
            except ValueError:
                same = False
            if not same:  # it was changed meanwhile
                self.hold()
        elif self._protocol is not None and self._protocol["with recording"] and self._over():
            self._end_waveforms()
            self.tell("log", (f"The protocol ended, because {ENDED}.", "INFO"))
        elif self.pos >= self._command_free:
            self._command_free = 0

    def _build(self, anew: bool = False) -> None:
        """anew: listening begins, and with it the samples are counted from 0 again."""
        if anew:
            self._unseen.clear()
        else:
            self._look_in_turn(len(self._others))  # one that stays goes on where the samples end
        before = {id_: d for id_, _, d in self._detectors}
        self._detectors = []
        for d in self.cfg["event_detectors"]:
            if d["on"]:
                key = repr((self.rate, sorted(d.items())))  # one that was not changed keeps what it has learned
                columns = [self.names.index(c) for c in detectors.channels_of(d)]
                old = before.get(key)
                new = detectors.make(d, self.rate) if old is None or anew else old
                if anew and hasattr(old, "sorter"):  # the units stay until the user has them learned again; what is usual is learned with each Listen
                    new.sorter = old.sorter
                    new.sorter.begin()
                elif hasattr(new, "sorter") and new is not old:
                    self._new_units(d["name"])
                self._detectors.append((key, (d["name"], d["kind"], columns), new))
        self.counts = {about[0]: 0 for _, about, _ in self._detectors}
        self._reference = [self.names.index(c) for c in reference(self.cfg)]
        answered = {r["detector"] for r in self.cfg["closed_loop"]["rules"] if r["on"]} if self.cfg["closed_loop"]["on"] else ()
        self._quick = self._together([x for x in self._detectors if x[1][0] in answered])
        self._others = deque([self._together([x]), self.taken] for x in self._detectors if x[1][0] not in answered)
        if self.out is not None:
            self.out.disarm()
            self._cut_pulses(lambda g: g.module == RULES and g.line != COMMAND)
        if self._runner is not None:
            self._runner.forget()
        rules, lines = [r for r in self.cfg["closed_loop"]["rules"] if r["on"]], {o["name"] for o in self.cfg["pulse_outputs"]}
        self._currents = {r["name"] for r in rules if r["output"] not in (*lines, COMMAND)}  # the rules that start the current through an electrode
        rules = [{**r, "started_only": r["name"] in self._currents} for r in rules]
        self._rules = {r["name"]: r for r in rules}
        self._volts, self._next = {}, None
        self._hz = command_hz(self.cfg, self.rate) if self.cell else self.rate  # values of the command per second
        for r in rules:
            if r["output"] == COMMAND:
                try:
                    self._volts[r["name"]] = command_volts(self.cfg, r, self._hz)
                except ValueError as error:  # the amplifier was changed since: the rule fails when its event comes
                    self._volts[r["name"]] = error
        for r in rules:
            if r["output"] in lines:
                self.out.arm(r["output"], float(r["delay_ms"]) / 1000, float(r["width_ms"]) / 1000, int(r["pulses"]),
                                float(r["frequency_hz"]))
        old = self._loop
        self._loop = Loop(rules, self.rate, self.fire, latency_ms=latency_ms(self.cfg))
        if old is not None:
            self._loop.done, self._loop.sham, self._loop.failed, self._loop.late = old.done, old.sham, old.failed, old.late

    def _together(self, chosen: list) -> tuple:
        """Detectors that look at the same samples: (them, the columns of the block that they use, which of these the reference is taken off)."""
        used = sorted({c for _, (_, _, columns), _ in chosen for c in columns})
        own = {self.names.index(c) for c in electrodes(self.cfg)}
        return ([(name, kind, [used.index(c) for c in columns], d) for _, (name, kind, columns), d in chosen], np.array(used, int),
                np.array([c in own for c in used], bool))

    def _prepare(self) -> None:
        """What a rule gives next is made ready while nothing has to be answered, so that then it has only to be started."""
        try:
            self.out.ready()
            if self._next is None and self.cell and self._seal is None and self._protocol is None and self.pos >= self._command_free:
                if self._starts is not None:  # one at a time, and this one first
                    self._next, volts, hz = "the protocol", self._starts["volts"], self._starts["hz"]
                else:
                    self._next = next((name for name, volts in self._volts.items() if not isinstance(volts, ValueError)), "")
                    volts, hz = self._volts.get(self._next), self._hz
                if self._next:
                    self.device.prepare(volts, hz)
        except Exception as error:  # neither the recording nor the rules depend on it: an output then takes longer to start
            self.tell("log", (f"The next output could not be prepared: {type(error).__name__} {error}", "WARN"))

    def fire(self, rule: str, event: int | None = None) -> int:
        """Does what a rule does, at once. event: its sample; without one it is now. Returns when it began, without the delay that is set."""
        begun = time.perf_counter()
        at = self._fire(rule, event)
        self._start_s.append(time.perf_counter() - begun)
        return at

    def _fire(self, rule: str, event: int | None) -> int:
        r = self._rules.get(rule)
        if r is None:
            raise RuntimeError("the rule is switched off")
        if rule in self._currents:
            return self._start_current(r["output"], self.device.now() if event is None else event, float(r["delay_ms"]) * self.rate / 1000)
        if r["output"] != COMMAND:
            at = self.out.fire(r["output"])
            at, amount = at if self.out is self.device else self.device.now(), {}
        elif self._seal is not None or self._protocol is not None:
            raise RuntimeError("the command output is in use")
        elif self.device.now() < self._command_free:
            raise RuntimeError("the last pulses are still running")
        elif isinstance(self._volts[rule], ValueError):
            raise RuntimeError(str(self._volts[rule]))
        else:
            at, amount = self._play(self._volts[rule], self._hz), self._amount(float(r["amplitude"]))
            self._next, self._command_free = None, at + self._lasts(self._volts[rule], self._hz)
        delay, width, period = float(r["delay_ms"]) / 1000, float(r["width_ms"]) / 1000, 1 / float(r["frequency_hz"])  # s, as a counter keeps them
        if amount:  # whole steps of the command
            delay, width, period = (round(s * self._hz) / self._hz for s in (delay, width, period))
        self._plan(Given(RULES, rule, r["output"], a, a + width * self.rate, **amount)
                   for a in (at + (delay + k * period) * self.rate for k in range(int(r["pulses"]))))
        return at

    def _start_current(self, site: str, event: int, delay: float) -> int:
        """The trains of this site, counted from the event. With a delay they begin at their very sample (_start_on_time)."""
        if self._runner is None:
            raise RuntimeError("current is given only in a recording, after its start trigger" if self._sites else f"{site} is not armed")
        self._runner.answer(site, event + delay)
        self._runner.begin(self.device.now())
        self._look_ahead()
        return max(event, round(self.device.now() - delay))

    def _lasts(self, volts, hz: float) -> int:
        """Samples of the inputs that a waveform takes."""
        return math.ceil(len(volts) * self.rate / hz - 1e-6)

    def _amount(self, value: float) -> dict:
        """value: in pA or mV, as the amplifier is set now."""
        return {"shape": "square", **({"ua": value / 1e6} if self.cfg["command"]["mode"] == "current" else {"volts": value / 1e3})}

    def _plan(self, pulses) -> None:
        self._planned = sorted([*self._planned, *pulses], key=lambda g: g.on)

    def _cut_pulses(self, which=lambda g: True, at: int | None = None) -> None:
        """These end now, or at this sample, and those to come do not come."""
        at = self.pos if at is None else at
        self._begin_pulses(at)
        self._planned = [g for g in self._planned if not which(g)]
        cut = {(g.module, g.signal) for g in self._begun if which(g)}
        self._begun = [g._replace(off=min(g.off, max(at, g.on + 1))) if which(g) else g for g in self._begun]
        if cut:
            self.tell("cut", (cut, at))

    def _begin_pulses(self, at: int | None = None) -> None:
        """Those of protocols and rules that began before now, or before this sample, for the window. In the file they are once they have ended."""
        n = next((k for k, g in enumerate(self._planned) if g.on >= (self.pos if at is None else at)), len(self._planned))
        if n:
            now, self._planned = self._planned[:n], self._planned[n:]
            self._begun += now
            self.tell("given", now)
        self._pulses += [g for g in self._begun if g.off <= self.pos]
        self._begun = [g for g in self._begun if g.off > self.pos]

    def give(self, rule: str) -> int:
        """By hand."""
        at = self.fire(rule)
        self._note([("by hand", rule, at, 0.0, "")])
        return at

    def mark(self, events: list) -> None:
        """[(time.perf_counter(), kind, text)]: what pyRIS has shown, at the sample that was taken then."""
        for at, kind, text in events:
            sample = self.device.sample_at(at)
            self._rows.append(("marker", text, max(0, self.pos if sample is None else sample), 0.0, kind))

    def learn(self, detector: str) -> None:
        for _, (name, _, _), d in self._detectors:
            if name == detector and hasattr(d, "sorter"):
                d.sorter.learn()
                self._new_units(name)

    def _new_units(self, detector: str) -> None:
        """Unit 1 will be another cell than until now."""
        for number in self._parts.values():
            self.writer.put("new_units", number, detector)

    def spike(self, detector: str, at: int) -> None:
        """Tells the waveform of the spike at this sample, for the window. None: it is not kept any more."""
        for _, (name, _, _), d in self._detectors:
            if name == detector and hasattr(d, "sorter"):
                self.tell("wave", (detector, at, d.sorter.wave(at)))

    def seal(self, volts, mode: str) -> None:
        """Start the seal test with this waveform, or None: end it."""
        if self._protocol is not None:
            raise RuntimeError("A protocol is running.")
        if volts is None:
            if self._seal is not None:
                self._seal = None
                self.hold()
                self._note([("seal test", "end", self.pos, 0.0, "")])
            return
        at = self._play(volts, self.rate, again=True)
        self._seal = {"n": len(volts), "from": at + len(volts), "mode": mode, "blocks": [], "have": 0, "result": None}
        self._note([("seal test", "start", at, 0.0, "")])

    def protocol(self, volts, name: str, wait_s: float | None, pulses: list = (), hz: float | None = None, instead: bool = False) -> bool:
        """Start a protocol now, or wait_s after the next start trigger. None: end it. pulses: (first sample of the inputs, first one after it, pA or
        mV) of each pulse in it. hz: its values per second, if they are more than those of the inputs. instead: of the one that waits; False if that
        has begun, or was ended."""
        since = self.taken
        if instead:
            if self._starts is None:
                return False
            since = self._starts["since"]
        self._next = None  # what is prepared now may be another one
        if volts is None:
            self._starts = None
            if self._protocol is not None:
                self._protocol = None
                self.hold()
                self._note([("protocol", "stopped", self.pos, 0.0, "")])
            return True
        if self._protocol is not None:
            raise RuntimeError("A protocol is running already.")
        self._starts = {"volts": volts, "name": name, "wait_s": wait_s, "pulses": pulses, "hz": hz or self.rate, "since": since}
        if wait_s is None:
            self._begin_protocol()
        return True

    def _begin_protocol(self) -> int:
        """Returns the sample at which the board was right after the start."""
        s, self._starts, self._seal, self._next = self._starts, None, None, None
        at, n = self._play(s["volts"], s["hz"]), self._lasts(s["volts"], s["hz"])
        self._protocol = {"at": at, "end": at + n, "with recording": s["wait_s"] is not None}
        self._plan(Given("patch", "trigger", COMMAND, at + a, at + b, **self._amount(v)) for a, b, v in s["pulses"])
        self._rows.append(("protocol", s["name"], at, float(n), "samples"))
        self.tell("protocol", (at, n))
        return at

    def lead(self, on: bool) -> None:
        """The start trigger of simulated boards while the program around this one records."""
        if self.listening and not self.taken:  # the first samples are older than this, as on a real board: a recording needs a start that can be seen
            self.step()
            self.catch_up()
        self.device.lead.led = on

    def record(self, on: bool, early: bool = False) -> None:
        """Start or end a recording from here. early: it is that of the start trigger, which rises soon and from then on says how long it lasts."""
        if self.here and on != self._wanted:  # the start trigger for the others, at once: the recording counts from the sample at which it has risen
            if self.out is not None:
                try:
                    self.out.start_line(on)
                except Exception as error:
                    if on:
                        raise RuntimeError(f"The start trigger cannot be given: {error}") from error
                    self._trouble(f"the start trigger stays high: {error}")
            self._switched.append((max(1, self.device.now()), on))
        self._wanted, self._early, self._rises, self._soon = on, on and early, None, True
        self._divides = self._low = None
        if self._changes:  # it ends between two files
            self._changes = False
            self.tell("fell", (self._number, False))

    def divide(self, number: int, after_s: float) -> None:
        """The recording that was started here goes on in another file once this one has lasted so long: the stack ID of the next one is there. No sample
        is missing between them, and what runs goes on: stimulation, protocol, closed loop."""
        self._divides = number, round(after_s * self.rate)

    def _change_at(self) -> float:
        """The sample at which the next file is to begin."""
        if self._divides is None or not self._wanted or self._early:
            return math.inf
        number, after = self._divides
        part = next((p for p, k in self._parts.items() if k == number and p.fall is None), None)
        if part is None:
            return math.inf
        images = self._images.of.get(part) if self._images is not None else None  # their next file begins so long after this one of theirs
        return (part.rise if images is None else images[0]) + after

    def _change_files(self) -> None:
        """started_by here: between two files the start trigger is low for a moment, so that those who follow it begin another file, too."""
        if self._low is not None:
            if self.device.now() - self._low < LOW_S * self.rate:
                return
            self._low = None
            try:
                if self.out is not None:
                    self.out.start_line(True)
            except Exception as error:
                self._trouble(f"the start trigger did not rise again, so nobody records along any more: {error}")
            self._switched.append((self.device.now(), True))
        elif self._change_at() <= self.pos:
            self._divides = None
            try:
                if self.out is not None:
                    self.out.start_line(False)
            except Exception as error:
                self._trouble(f"the start trigger cannot be switched, so the recording goes on in this file: {error}")
                return
            self._low, self._changes = self.device.now(), True
            self._switched.append((self._low, False))

    def _cut_files(self, block, level) -> list[tuple]:
        """What belongs to which file, see Splitter.feed. A recording of this program alone goes on in the next file at the very sample: nobody follows it."""
        at = math.inf if self.here else self._change_at()
        first = self.pos - len(block)
        if at >= self.pos:
            return self._cut.feed(block, level)
        k = max(0, at - first)
        out = self._cut.feed(block[:k], level[:k])
        self._cut.cut()
        self._divides, self._changes = None, True
        return out + self._cut.feed(block[k:], level[k:])

    def quiet(self) -> None:
        """Seal test, protocol, stimulation and closed loop end; the command goes to its holding value."""
        self._seal = self._protocol = self._starts = None
        self.abort("all outputs were switched off")
        self.cfg["closed_loop"] = {**self.cfg["closed_loop"], "on": False}
        if self.listening:
            self._build()
            self._pace()
            self.hold()

    # ------------------------------------------------------------------ one round
    def step(self) -> None:
        d = self.device
        everything = d.read()
        if self._order is not None:
            everything = everything[:, self._order]
        if self._factor is not None:
            everything = self._converted(everything, self._factor)
        start, self.taken = self.taken, self.taken + len(everything)
        if self._quick[0]:
            self._rows += self._look(self._quick, everything[:, :len(self.names)], start)
            self._ages[self._rounds % AGES] = d.now() - start  # so late is the answer to the first sample of the block
            self._rounds += 1
        if self._others:
            self._unseen.append((start, everything[:, :len(self.names)]))
            self._look_in_turn(-(-len(self._others) * len(everything) // self._rest_n))
        self._waits.append((everything, (d.current, d.weak) if self._loaded else None))
        if self.taken - self.pos >= self._rest_n or self._soon or self._watches and self._start_trigger(everything, len(everything)).any():
            self._soon = False
            self.catch_up()
        if self._due < self.taken + d.block:
            self._start_on_time()

    def catch_up(self) -> None:
        """All but the closed loop, for what was read since the last time. Also before each command, which then begins where the samples end."""
        waits, self._waits = self._waits, []
        if not waits:
            return
        everything = np.concatenate([w[0] for w in waits]) if len(waits) > 1 else waits[0][0]
        block = everything[:, :len(self.names)]
        start, n = self.pos, len(block)
        self.pos += n
        if self._runner is not None and not self._runner.done:
            self._stimulate(start, *(np.concatenate(marks) for marks in zip(*(w[1] for w in waits))))
        if self.ring is not None:
            data, count = self.ring
            at = start % len(data)
            first = min(n, len(data) - at)
            data[at:at + first], data[:n - first] = block[:first], block[first:]
            count[0] = self.pos
        if (told := self.device.leader()) != self._leader:
            self._leader = told
            self.tell("leader", told)
        if self._sync is not None and (high := self._sync.due(time.monotonic())) is not None:
            try:
                self.out.sync(high)
            except Exception as error:  # the samples come all the same
                self._sync = None
                self._trouble(f"the sync pulse cannot be given any more: {error}")
        self._look_for_signal(block)
        if self.here:
            self._change_files()
        level = self._level(everything, n)
        self._high = bool(level[-1])
        self._fell = None if self._high else start if self._fell is None else self._fell
        if self._seal is not None:
            try:
                self._feed_seal(block, start)
            except Exception as error:
                self._seal = None
                self.hold()
                self.tell("log", (f"The seal test ended: {error}", "ERROR"))
        if self.cell:
            self._look_at_command()
        if self._images is not None:
            line = self._start_trigger(everything, n)
            self._line = bool(line[-1]) if n else self._line
            for part in self._images.feed(line, start, self._parts):
                self.writer.put("images", self._parts[part], self._images.of[part][0])
        self._record(everything, level)
        if self._factor is not None and not self._parts:
            self._scale(self.cfg["channels"])
            self.tell("scale", self.per_bit.tolist())
        if self._beyond:
            for part in self._parts:
                if (words := "since the amplifier was changed, some samples are beyond the range of the file") not in part.problems:
                    part.problems.append(words)
            self._beyond = 0
        if self.device.lost > self._lost:
            lost, self._lost = self.device.lost - self._lost, self.device.lost
            for part in self._parts:
                part.problems.append(f"the board has left out {lost} samples, they are filled with the last ones before them")
            self.tell("log", (f"The board has left out {lost} samples.", "ERROR"))
        if self.device.silent or self._silent:
            self._no_headstage()
        self._rows += [("marker", text, at, 0.0, kind) for at, kind, text in self.device.markers()]
        if self._rows:
            rows, self._rows = self._rows, []
            self._note(rows)
        if self.out is not None and (self.cfg["closed_loop"]["on"] or self._starts is not None):
            self._prepare()
        self._look_ahead()
        now = time.monotonic()
        if now - self._told >= TELL_S:
            self._told = now
            self.tell("now", self._now())

    def _no_headstage(self) -> None:
        """The recordings go on: the digital inputs are still right, and the headstage may come back."""
        if self.device.silent:
            words = "for a time the headstage did not answer: what is in the file for the electrodes was then not measured"
            for part in self._parts:
                if words not in part.problems:
                    part.problems.append(words)
        if self.device.silent != self._silent:
            self._silent = self.device.silent
            self.tell("log", ("The headstage does not answer. Look at its cable.", "ERROR") if self._silent else ("The headstage answers again.", "INFO"))

    def _trouble(self, words: str) -> None:
        """What is wrong, for the user and for the recordings that run. They go on."""
        for part in self._parts:
            if words not in part.problems:
                part.problems.append(words)
        self.tell("log", (f"{words[0].upper()}{words[1:]}.", "ERROR"))

    def _look_for_signal(self, block) -> None:
        """A headstage whose cable is out goes on as a row of equal numbers. A real one has some noise at each electrode."""
        for headstage, f in self._flat.items():
            columns, since = f
            if len(block) > 1 and (block[:, columns[0]] == block[0, columns[0]]).all() and (block[:, columns] == block[0, columns]).all():
                f[1] = since + len(block)
                if since < FLAT_S * self.rate <= f[1]:
                    self._trouble(f"{'headstage ' + headstage if headstage else 'the amplifier'} gives no signal, all its electrodes stay at one number: is its cable in, are the electrodes connected")
            elif since:
                f[1] = 0
                if since >= FLAT_S * self.rate:
                    self.tell("log", (f"{'Headstage ' + headstage if headstage else 'The amplifier'} gives a signal again, after {since / self.rate:.1f} s.", "WARN"))

    def _stimulate(self, start: int, current, weak) -> None:
        """Compare what the stimulator did with what was planned, and switch its triggers."""
        d, r, sites = self.device, self._runner, self._running
        try:
            on, weak = ((bits[:, None] >> sites & 1).astype(bool) for bits in (current, weak))
            programs = r.programs
            given = [Given(p.module, p.electrode, p.line, a, b, "biphasic", None, p.ua)
                     for p, a, b in ((programs[k], a, b) for k, a, b in r.feed(on, weak, start, d.lost > self._lost))]
            while r.late:
                after_event, samples = r.late.pop(0)
                (self._answers_ms if after_event else self._late_ms).append(1000 * samples / self.rate)
            if given:
                self._pulses += given
                self.tell("given", given)
        except Exception as error:
            self._not_as_planned(error)
            return
        if r.done:
            self._halt()  # the stimulator may still count, and would not see the next trigger
        elif self._over():
            self._end_current(ENDED)

    def _over(self) -> bool:
        """The start trigger is low, and no other file of the recording comes."""
        return self._fell is not None and self.pos > self._fell + (0 if self._alone and not self._changes else FOLLOWS_S * self.rate)

    def _not_as_planned(self, error) -> None:
        why = str(error).rstrip(".") or type(error).__name__
        self.abort(why)
        self.tell("unarmed", why)

    def _list_pulses(self) -> None:
        """Into the file of the recording in which they began."""
        self._begin_pulses()
        pulses, self._pulses = self._pulses, []
        rows, comes = {}, self._changes or not self.here and self._fell is not None and self.pos <= self._fell + FOLLOWS_S * self.rate
        for g in pulses:
            part = next((p for p in reversed(self._parts) if p.began <= g.on and (p.end is None or g.on < p.end)), None)
            if part is not None and part.early:  # its time counts from the start trigger, which has not come yet
                self._pulses.append(g)
            elif part is not None:
                key = (part, g.module, g.signal)
                self._count[key] = self._count.get(key, 0) + 1
                rows.setdefault(part, []).append((self._count[key], g))
            elif comes:  # the next file has all samples since the end of the last one
                self._pulses.append(g)
        for part, found in rows.items():
            self.writer.put("given", self._parts[part], found, part.rise)

    def _level(self, block, n) -> np.ndarray:
        """High while something is to be recorded: with the start trigger, or as long as the program wants it (record)."""
        first = self.pos - n
        if self.here:
            line = np.full(n, self._high)
            for at, high in self._switched:
                line[max(0, at - first):] = high
            self._switched = [x for x in self._switched if x[0] >= self.pos]
            return line
        wanted = self._wanted and first > 0  # not from the first sample on: a recording needs a start that can be seen
        line = self._start_trigger(block, n)
        self._line = bool(line[-1]) if n else self._line
        if not wanted:
            return line
        k = int(np.argmax(line)) if line.any() else n
        line = np.concatenate([np.full(k, True), line[k:]])
        if k < n:  # now the start trigger says how long. If this was a recording of its own, it ends, and the one of the trigger gets its own file
            self._wanted, self._divides = False, None
            if self._early:
                self._rises = first + k
            elif k:
                line[k - 1] = False
            else:
                self._cut.cut()
        return line

    def _start_trigger(self, block, n) -> np.ndarray:
        if self._ttl:
            return (block[:, -1].view(np.uint16) >> (self._ttl - 1) & 1).astype(bool)
        if self._trigger is None:
            if not self._blind:
                try:
                    return np.full(n, self.out.start_in())
                except Exception as error:
                    self._blind = True
                    self._trouble(f"the start trigger cannot be read any more: {error}. " + (
                        "The images can only be lined up roughly" if self.here else
                        "The recording goes on until Stop is pressed" if self._line else "Nothing is recorded until Stop and Listen are pressed"))
            return np.full(n, self._line)
        return block[:, self._trigger] * self.per_bit[self._trigger] > float(self.cfg["trigger"]["threshold"])

    def _look_in_turn(self, most: int) -> None:
        """The detectors that no rule asks for: so many of them get the samples since their last turn. With all of them at once, eight tetrodes for
        example, the closed loop would wait."""
        for _ in range(min(most, len(self._others))):
            mine = self._others[0]
            self._others.rotate(-1)
            group, at = mine
            blocks = [b[max(0, at - start):] for start, b in self._unseen if start + len(b) > at]
            if blocks:
                self._rows += self._look(group, np.concatenate(blocks) if len(blocks) > 1 else blocks[0], at)
                mine[1] = self.taken
            if not group[0]:  # it has failed
                self._others.pop()
        seen = min((at for _, at in self._others), default=self.taken)
        while self._unseen and self._unseen[0][0] + len(self._unseen[0][1]) <= seen:
            self._unseen.popleft()

    def _look(self, group, block, start) -> list[tuple]:
        """Detectors, and the rules that ask for them. Returns what happened."""
        looking, used, referred = group
        x = block[:, used] * self.per_bit[used]
        if self._reference and referred.any():
            x -= ((block[:, self._reference] @ self.per_bit[self._reference]) / len(self._reference))[:, None] * referred
        rows, on = [], self.cfg["closed_loop"]["on"]
        for detector in list(looking):
            name, kind, columns, d = detector
            try:
                found = d.feed(x[:, columns], start)
            except Exception as error:  # the recording does not depend on it
                looking.remove(detector)
                self._detectors = [x for x in self._detectors if x[2] is not d]
                self._trouble(f"{name} finds nothing any more: {type(error).__name__} {error}")
                continue
            spikes = kind == "spikes"
            if on and spikes:  # a rule that takes any unit does not wait for the end of the spike
                rows += self._answer(block, name, [(sample, 0) for sample in d.begun])
            for k, (sample, value) in enumerate(found):
                unit = d.found[k][2] if spikes else 0
                self.counts[name] += 1
                rows.append(("spike" if spikes else "event", name, sample, value, unit if spikes else ""))
                if on and (unit or not spikes):
                    rows += self._answer(block, name, [(sample, unit)])
        return rows

    def _answer(self, block, name: str, events: list) -> list[tuple]:
        if not events:
            return []
        levels = {g: block[-1, self.names.index(g)] * self.per_bit[self.names.index(g)] for g in self._loop.gates}
        started = self._changes or bool(self._running_parts())
        return [("rule", rule, at, float(sample), what) for sample, unit in events
                for rule, what, at in self._loop.event(name, sample, unit, levels, bool(self._parts), started)]

    def _note(self, rows) -> None:
        for number in self._parts.values():
            self.writer.put("rows", number, rows)
        for r in rows:
            if r[0] != "spike":
                self.tell("event", r)
        if spikes := [(name, sample, unit) for kind, name, sample, _, unit in rows if kind == "spike"]:
            self.tell("spikes", spikes)

    def _feed_seal(self, block, start) -> None:
        s = self._seal
        skip = max(0, s["from"] - start)
        if skip >= len(block):
            return
        s["blocks"].append(block[skip:])
        s["have"] += len(block) - skip
        periods = max(1, int(self.cfg["seal"]["average"]))
        if s["have"] < periods * s["n"]:
            return
        data = np.concatenate(s["blocks"])
        whole, rest = data[:periods * s["n"]], data[periods * s["n"]:]
        s["blocks"], s["have"] = [rest], len(rest)
        mean = whole.reshape(periods, s["n"], -1).astype(float).mean(axis=0) * self.per_bit
        p = self.cfg["patch"]
        command, vm, im = (mean[:, self.names.index(p[k])] for k in ("readback", "vm", "im"))
        high = np.abs(command - np.median(command)) > np.ptp(command) / 2  # turned so that the pulse is in the middle
        if high.any() and np.ptp(command) > 1e-4:
            middle = np.angle(np.exp(2j * np.pi * np.flatnonzero(high) / s["n"]).mean()) / (2 * np.pi) * s["n"]
            turn = s["n"] // 2 - round(middle)
            command, vm, im = (np.roll(v, turn) for v in (command, vm, im))
        try:
            s["result"] = {**seal_result(s["mode"], command, vm, im, self.rate), "problem": ""}
        except ValueError as error:
            s["result"] = {"problem": str(error), "resistance": None, "series": None}
        s["result"].update(mode=s["mode"], vm_trace=vm.astype(np.float32), im_trace=im.astype(np.float32))

    def _record(self, block, level) -> None:
        r = self.cfg["recorder"]
        self._cut.pre, self._cut.post = (round(float(r[k]) * self.rate) for k in ("pre_s", "post_s"))
        if self._runner is not None and not self._runner.done:
            self._cut.post = max(self._cut.post, round(CHANGE_S * self.rate))
        waiting = self.writer.bytes
        if waiting > QUEUE_BYTES:
            raise RuntimeError(DISK)
        if (slow := waiting > SLOW_S * self.rate * block.shape[1] * block.itemsize) != self._slow:
            self._slow = slow
            self.tell("log", ("The disk is slower than the data: they wait in memory." if slow else "The disk has caught up, no data wait any more.", "WARN"))
        samples = {}  # part: its new ones, in pieces
        for what, part, *data in self._cut_files(block, level):
            if what == "start":
                self._begin(part)
            elif what == "data":
                samples.setdefault(part, []).append(data[0])
            elif what == "fall":
                self._wanted = self._wanted and (self._changes or not part.alone)
                self.tell("fell", (self._parts[part], self._changes))
            else:
                self._save(part, samples.pop(part, []))
                self._look_in_turn(len(self._others))  # what they find up to here belongs to it
                rows, self._rows = self._rows, []
                self._note(rows)
                self._end(part, [])
        for part, pieces in samples.items():
            self._save(part, pieces)
        if self._rises is not None:
            self._take_over(self._rises)
        self._list_pulses()
        longest = float(r["longest_s"])
        if self._wanted and not self._early and longest:
            if any(p.fall is None for p in self._parts) and self.pos >= self._origin + longest * self.rate:
                self.record(False)

    def _save(self, part, pieces) -> None:
        if pieces:
            self.writer.put("data", self._parts[part], pieces, size=sum(p.nbytes for p in pieces))

    def _begin(self, part) -> None:
        self._number += 1
        number = self._parts[part] = self._number
        part.began, part.early = part.rise, self._wanted and self._early
        part.alone = self.here or self._wanted and not self._early
        # the next file of the same recording: what runs goes on. Two that were started here are two, however soon one follows the other
        follows = part.follows and (self._changes if part.alone else not self._alone)
        self._alone, self._changes = part.alone, False
        problems = part.problems = []
        if follows:
            part.runner = self._runner
            if len(self._parts) == 1:  # the one before has ended already: what was given since then is in this one
                part.began = part.first
        else:
            self._origin = part.rise
            self._end_current(ENDED)
            part.runner = self._runner = None
            if self._sites and part.whole and not part.early:
                self._run_sites(part)
            elif self._sites and not part.early:
                problems.append("no stimulation: it can only start with the start trigger")
        self._look_ahead()
        if self._due < self.taken:  # with the start trigger: before the files, which take longer
            self._start_on_time()
        started = datetime.datetime.now()
        if not part.whole:
            problems.append("the start trigger was high already when listening started")
        elif (short := round(float(self.cfg["recorder"]["pre_s"]) * self.rate) - (part.rise - part.first)) > 0:
            problems.append(f"{short} samples fewer before the start than set: listening had only just started")
        base = f"ephys_{started:%Y%m%d_%H%M%S}_{number}"
        channels = [{**c, **self.device.place(c), "per_bit": k} for c, k in zip(self.cfg["channels"], self.per_bit)]
        d = self.device
        ending, raw = self.cfg["file_ending"], raw_ending(self.cfg, ".dat")
        folder = Path(self.cfg["_folder"])
        self.writer.put("open", number, folder / base, Path(self.cfg["_records"]), self.rate, channels, part.first,
                        {"ending": ending, "source": d.source or d.label, "stream": d.stream or ending, "digital": d.digital, "here": self.here,
                         "rise": part.rise, "raw": raw, "more": self._of_person()})
        if self._loop is not None and not follows:
            self._loop.new_recording()
        self.tell("started", (number, {"base": base, "ending": ending, "raw": raw, "started": started, "rise": part.rise, "first": part.first, "follows": follows,
                                       "whole": part.whole, "alone": part.alone, "folder": folder}))

    def _of_person(self) -> dict:
        """What the description of the raw data says more, if they are of a person."""
        if self.dtype.kind != "f":
            return {}
        p = self.cfg["person"]
        return {"dtype": self.dtype, "about": {"reference_electrode": str(p["reference"]).strip(), "ground_electrode": str(p["ground"]).strip()}}

    def _run_sites(self, part) -> None:
        """The stimulation, counted from the start of this recording."""
        def switch(k, on):
            self.device.switch(sites[k], on)
            return self.device.now()

        sites = list(self._sites)
        part.runner = self._runner = Runner([self._loaded[k] for k in sites], part.rise, switch)
        self._running = np.array(sites)
        started = {r["output"] for r in self._rules.values()} if self.cfg["closed_loop"]["on"] else ()
        if idle := [p.name for p in self._runner.programs if p.at_events and p.name not in started]:
            self.tell("log", (f"{', '.join(idle)}: armed, but no rule starts it" + (" while the closed loop is off." if not started else "."), "WARN"))

    def _take_over(self, at) -> None:
        """The start trigger of a recording that has begun before it: from here on everything is as if it had begun with the trigger."""
        self._rises = None
        part = next((p for p in self._parts if p.early), None)
        if part is None:
            return
        part.rise = self._origin = at
        part.early = False
        self.writer.put("rose", self._parts[part], at)
        if self._sites:
            self._run_sites(part)

    def _end(self, part, problems) -> None:
        if part.early:
            part.early = False
            problems = [*problems, "the start trigger did not come" + ", so there was no stimulation" * bool(self._sites)]
        end = self.pos if part.end is None else part.end
        inside = [g for g in self._begun if part.began <= g.on < end]  # they go on after the end of the file
        self._begun = [g for g in self._begun if not part.began <= g.on < end]
        self._pulses += [g._replace(off=end) for g in inside]
        self._list_pulses()
        number, r = self._parts.pop(part), part.runner
        self._count = {k: n for k, n in self._count.items() if k[0] is not part}
        if r is not None and r is self._runner and not r.done and not self._changes and not any(p.runner is r for p in self._parts):
            self._end_current(ENDED)
        about = {"fall": part.fall, "rise": part.rise, "first": part.first, "problems": part.problems + problems, "stimulation": [],
                 "images": self._images.of.pop(part, None) if self._images is not None else None,
                 "units": {name: self._known_units(d, columns) for _, (name, _, columns), d in self._detectors if hasattr(d, "sorter")}}
        if r is not None:
            about["stimulation"] = [{**dataclasses.asdict(p), "pulses_given": given, "pulses_planned": planned}
                                    for p, (given, planned, _) in zip(r.programs, r.state())]
            if r.done:
                about["problems"] += r.problems(late_ms(self.cfg))
        self.writer.put("end", number, about)

    def _known_units(self, d, columns: list[int]) -> dict:
        """What a file needs of the units of a detector."""
        s = d.sorter.view()
        return {"since": s["since"], "means": {u: m.reshape(-1, len(columns)) for u, m in s["means"].items()},
                "channels": ", ".join(self.names[k] for k in columns), "unit": self.cfg["channels"][columns[0]]["units"]}

    def _now(self) -> dict:
        views = []
        for _, (name, kind, _), d in self._detectors:
            v = {"name": name, "kind": kind, "ready": d.ready, "count": self.counts[name], "level": np.asarray(getattr(d, "level", np.nan))}
            if kind == "spikes":
                v["sorting"] = d.sorter.view()
            views.append(v)
        running = [p for p in self._parts if p.fall is None] or list(self._parts) * self._changes
        delays = self._loop.delays_ms
        if (now := time.monotonic()) - self._reached_at >= 1.0 and self._rounds:
            self._reached_at = now
            self.reached = 1000 * float(np.percentile(self._ages[:self._rounds], MOST)) / self.rate
            self.start_ms = 1000 * float(np.median(self._start_s)) if self._start_s else None
            self._measured += 1
        return {"pos": self.pos, "trigger": self._high, "images": None if self._images is None else self._images.high,
                "recording": len(self._parts), "seconds": (self.pos - running[-1].rise) / self.rate if running else 0.0,
                "total_s": (self.pos - self._origin) / self.rate if running else 0.0,  # of all its files
                "detectors": views, "seal": self._seal["result"] if self._seal else None, "sealing": self._seal is not None,
                "stimulation": self._runner.state() if self._runner else [],
                "protocol": self._protocol is not None, "armed": self._starts is not None, "waiting_mb": self.writer.bytes / 1e6,
                "behind_ms": 1000 * (self.device.now() - self.taken) / self.rate,
                "starts": _lateness(self._late_ms), "answers": _lateness(self._answers_ms),
                "loop": {"done": self._loop.done, "sham": self._loop.sham, "failed": self._loop.failed,
                         "delay_ms": float(np.median(delays)) if delays else None, "slowest_ms": max(delays, default=None),
                         "late": self._loop.late, "start_ms": self.start_ms, "board_ms": self._slower_ms, "measured": self._measured,
                         "reached_ms": None if self.reached is None else self.reached + (self.start_ms or 0.0)}}

    # ------------------------------------------------------------------ end
    def stop(self, why: str = "") -> None:
        """The outputs first, then the files. why: of something that went wrong. Then the command to a cell stays at its holding value, because
        listening begins again; otherwise it goes to 0."""
        problem = why
        if self.cell and self.device is not None:
            held, self.device.rest = self.device.rest, self._rest() if why else 0.0
            if not self.listening and held:
                self.device.hold(self.device.rest)
        if self.listening:
            self.listening = False
            try:
                self.catch_up()  # the last samples
            except Exception as error:
                problem = problem or str(error) or type(error).__name__
            stimulates = self._runner is not None and not self._runner.done
            self.abort(why or "listening was stopped")
            for board in self._boards():
                try:
                    board.stop()
                except Exception as error:
                    problem = problem or f"the board could not be stopped: {error}"
                    if stimulates and board is self.device:
                        problem += f". {MAY_GO_ON}"
            self._seal = self._protocol = self._starts = None
            self._cut_pulses()
            for part in list(self._parts):
                self._end(part, [("ended before the start trigger went low: " if part.fall is None else "less than the set time at the end: ")
                                 + (why or "listening was stopped")])
            self.tell("stopped", problem)

    def close(self, again: bool = False) -> None:
        """again: the board is opened again at once, and listening begins again."""
        self._end_blinkers()
        try:
            if not again or self.listening:
                self.stop("the board is opened again" if again else "")
        finally:
            self.writer.close()
            errors = []
            for board in self._boards():
                try:
                    board.close()
                except Exception as error:
                    errors.append(error)
            if errors:
                raise errors[0]

    def _boards(self) -> list:
        """The one with the outputs first."""
        return list(dict.fromkeys(b for b in (self.out, self.device) if b is not None))


def _do(core: Core, name: str, args: tuple, until: float):
    """A command of the engine, which waits for the answer until then (time.monotonic(), one clock for all programs of the computer)."""
    starts = name in LATE and not (name in ("record", "seal", "protocol") and (args[0] is None or args[0] is False))
    if starts and time.monotonic() > until:
        raise RuntimeError("the command came too late, it was not done")
    if name == "listen" and not gc.isenabled() and threading.current_thread() is threading.main_thread():  # a process of its own: engine.first_of_all()
        gc.collect()  # never in a thread of the program with the windows (tests): objects of Qt that are deleted there crash it
        gc.freeze()
    value = getattr(core, name)(*args)
    if starts and time.monotonic() > until:
        if LATE[name]:
            getattr(core, LATE[name][0])(*LATE[name][1:])
        core.tell("log", (f"The board needed too long for a command ({name}), so it was ended again." if LATE[name] else
                          f"The board needed too long for a command ({name}).", "WARN"))
    return value


def _watch(alive: list, over: threading.Event, tell) -> None:
    """Tells where the reading stands still. alive: [when it was last known to go on, or None while it may take long;
    its thread]"""
    told = False
    while not over.wait(STILL_S / 5):
        still = 0.0 if alive[0] is None else time.monotonic() - alive[0]
        tell("alive", still)
        if still > STILL_S and not told:
            told = True
            stack = traceback.extract_stack(sys._current_frames().get(alive[1]))
            where = [f"{Path(f.filename).name}:{f.lineno} {f.name}" for f in stack[-3:]]
            tell("log", (f"The program that reads the board stands still for {still:.0f} s: {', '.join(where)}.", "WARN"))
        elif still < STILL_S / 5 and told:
            told = False
            tell("log", ("The program that reads the board goes on.", "INFO"))


def run(cfg: dict, pipe, ring=None, gone=lambda: False) -> None:
    """The loop of the process. Commands: (number, name of a method of Core, arguments, until when the answer is waited for); 0: nobody waits for
    the answer."""
    out: queue.SimpleQueue = queue.SimpleQueue()

    def send():  # the window may be slow to fetch the messages
        while (message := out.get()) is not None:
            try:
                pipe.send(message)
            except (OSError, ValueError, BrokenPipeError):
                return
    sender = threading.Thread(target=send, name="tell", daemon=True)
    sender.start()
    core, again = Core(cfg, lambda kind, content=None: out.put((kind, content)), ring), False
    alive, over = [None, threading.get_ident()], threading.Event()
    threading.Thread(target=_watch, args=(alive, over, core.tell), name="watch the reading", daemon=True).start()
    try:
        try:
            label = core.open()
            core.tell("about", core.about())
            core.tell("limits", core.device.limits())
            core.tell("ready", label)
        except Exception as error:
            core.tell("failed", str(error) or type(error).__name__)
        while True:
            if not core.listening and core.writer.bytes:
                core.tell("closing", core.writer.bytes)
            while pipe.poll(0 if core.listening else 0.2):
                number, name, args, until = pipe.recv()
                if name == "end":
                    again = bool(args and args[0])
                    return
                alive[0] = None if name == "impedances" else time.monotonic()
                if core.listening:
                    try:
                        core.catch_up()
                    except Exception as error:
                        core.stop(str(error) or type(error).__name__)
                try:
                    if core.device is None:
                        raise RuntimeError("The board is not connected.")
                    value, error = _do(core, name, args, until), ""
                except Exception as problem:
                    value, error = None, str(problem) or type(problem).__name__
                if number:
                    core.tell("done", (number, value, error))
                elif error:
                    core.tell("log", (error, "ERROR"))
            alive[0] = time.monotonic()
            if core.listening:
                try:
                    core.step()
                except Exception as error:
                    core.stop(str(error) or type(error).__name__)
            if gone():
                return
    except (EOFError, OSError):  # the program is gone: outputs off, files closed
        pass
    finally:
        over.set()
        try:
            core.close(again)
            core.tell("closed", "")
        except Exception as error:
            core.tell("closed", str(error) or type(error).__name__)
        out.put(None)
        sender.join(timeout=5)
