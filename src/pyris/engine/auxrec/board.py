"""The program of the window's side of core.py: the board of the inputs as an object like a driver (device.py), read by the process, and the messages about the files."""

from __future__ import annotations

import copy
import itertools
import multiprocessing as mp
import queue
import threading
import time
from multiprocessing import shared_memory

import numpy as np

from ... import drivers
from ..hangs import HangWatch
from ..shutdown import end_process, wait_for
from . import core
from .device import input_problem

SHARED_S, SHARED_BYTES = 30.0, 2e8  # of samples that wait here for the window's program, the smaller of the two
ANSWER_S = 30.0
OPEN_S = 90.0  # an unknown board: all are tried
GONE = "The program that reads the board has ended"
ONE_PROGRAM = ("labjack", "mcc")  # drivers whose board can be opened by one program only
BESIDE = ("valves", "pulse_out", "sound_out")  # what the window's program may have on the same board


class Behind(RuntimeError):
    """The window's program stood still for so long that samples were written over. The files have them."""


class Stopped(RuntimeError):
    """No more samples come, and nothing is wrong."""


def apart(cfg: dict) -> bool:
    """Can the board be read by a process of its own? Not if the valves are at the same one and it can be opened only once."""
    if drivers.is_simulated(cfg, "analog_in"):
        return True
    mine = drivers.possible(cfg, "analog_in") & set(ONE_PROGRAM)
    return not any(mine & drivers.possible(cfg, kind) for kind in BESIDE if kind in cfg["hardware"])


class Board:
    def __init__(self, cfg: dict, say, room, process: bool = True, lights=None, hosted: bool = False):
        """say(text, level): for the log. room(): (s, bytes, s), see Core.start. process: False: in a thread of this program. lights: Lights in a thread, True in a process."""
        self._live, self._say, self._room, self.in_process, self._lights, self.hosted = cfg, say, room, process, lights, hosted
        self.cfg = cfg  # as the board has it
        self.connected = False
        self.label, self.limits, self.inputs, self.simulated = "", None, (), drivers.is_simulated(cfg, "analog_in")
        self.rate = float(cfg["analog_in"]["sample_rate_hz"])
        self.block = 1
        self.dark = ""  # why the lights were found off
        self.on_process, self.on_gone = lambda process: None, lambda: None  # a new one was started; it has ended by itself
        self.files: queue.Queue = queue.Queue()  # messages about the files of this listening
        self.process = self._pipe = self._core = self._memory = None
        self._numbers, self._waiting, self._sending = itertools.count(1), {}, threading.Lock()
        self._ending, self._why = False, ""
        self._changing = threading.RLock()

    # ------------------------------------------------------------------ the process
    @property
    def gone(self) -> bool:
        return self.process is None or not self.process.is_alive()

    @property
    def real(self):
        """What a test or the window looks at: the driver itself if it is in this program."""
        return self if self.in_process or self._core is None else self._core.device

    def begin(self) -> None:
        with self._changing:
            if not self.gone or self._ending:
                return
            ctx = mp.get_context("spawn")
            self._head = ctx.RawArray("q", core.HEAD)
            self._head[core.LED] = -1
            self._bell = ctx.Semaphore(0)
            self._pipe, theirs = mp.Pipe()
            self.connected, self._why = False, ""
            if self.in_process:
                self.process = ctx.Process(target=core.process, name="pyris-recorder", daemon=True,
                                           args=(copy.deepcopy(self._live), theirs, self._head, self._bell, bool(self._lights), self.hosted))
            else:
                self.process = threading.Thread(target=core.run, name="pyris-recorder", daemon=True, args=(copy.deepcopy(self._live), theirs, self._head, self._bell, self._lights, self.hosted,
                                                                                                          lambda c: setattr(self, "_core", c)))
            self.process.start()
            watch = None
            if self.in_process:
                theirs.close()  # so that the end of the process is noticed
                watch = HangWatch(self.process, lambda: self._say("The program that reads the board does not answer: it is ended.", "ERROR"))
                self.on_process(self.process)
            threading.Thread(target=self._hear, args=(self._pipe, watch, self.process), name="hear the recorder", daemon=True).start()

    def _hear(self, pipe, watch, process) -> None:
        while True:
            try:
                kind, *content = pipe.recv()
            except (EOFError, OSError):
                break
            if watch is not None:
                watch.heard()
            if kind == "done":
                number, value, error = content
                if asked := self._waiting.pop(number, None):
                    asked.put((value, error))
            elif kind == "log":
                self._say(*content)
            elif kind == "ended":
                self._why = content[0]
            elif kind == "dark":
                self.dark = content[0]
            elif kind != "alive":
                self.files.put((kind, *content))
        if watch is not None:
            watch.close()
        self.connected = False
        if not self._ending:
            process.join(5)
            self._say(f"{GONE}. It is started again.", "ERROR")
            self.on_gone()
        self._why = self._why or GONE
        self.files.put(("over", GONE))
        for number in list(self._waiting):
            if asked := self._waiting.pop(number, None):
                asked.put((None, (False, f"{GONE}.")))

    def ask(self, name: str, *args, within: float = ANSWER_S):
        """Have the process do it. Its answer, or its error."""
        if self.gone:
            raise RuntimeError(f"{GONE}.")
        number, answer = next(self._numbers), queue.SimpleQueue()
        self._waiting[number] = answer
        self._send(number, name, args)
        try:
            value, error = answer.get(timeout=within)
        except queue.Empty:
            self._waiting.pop(number, None)
            raise RuntimeError("The board does not answer.") from None
        if error:
            raise (ValueError if error[0] else RuntimeError)(error[1])
        return value

    def tell(self, name: str, *args) -> None:
        """Nobody waits for an answer. If the process has gone, that is noticed elsewhere."""
        try:
            self._send(0, name, args)
        except RuntimeError:
            pass

    def _send(self, number, name, args) -> None:
        try:
            with self._sending:
                self._pipe.send((number, name, args))
        except (OSError, ValueError, AttributeError):
            self._waiting.pop(number, None)
            raise RuntimeError(f"{GONE}.") from None

    def end(self, seconds: float = 30) -> None:
        """Outputs off, files closed, process ended."""
        self._ending = True
        if not self.gone:
            self.tell("finish")
            if self.in_process:
                by_itself = end_process(self.process, seconds)
            else:
                self.process.join(seconds)
                by_itself = not self.process.is_alive()
            if not by_itself:
                raise RuntimeError("The program that reads the board had to be ended.")
        self._drop_memory()

    # ------------------------------------------------------------------ as a driver
    def _take(self, about: dict) -> None:
        self.label, self.limits, self.inputs = about["label"], about["limits"], about["inputs"]
        self.rate, self.block, self.simulated, self.connected = about["rate"], about["block"], about["simulated"], True

    def open(self) -> str:
        self.begin()
        self._take(self.ask("open", copy.deepcopy(self._live), within=OPEN_S))
        self.cfg = copy.deepcopy({k: v for k, v in self._live.items() if not k.startswith("_")})
        return self.label

    def reopen(self) -> None:
        if self.gone or not self.connected:
            self.open()
        else:
            self._take(self.ask("reopen", within=OPEN_S))

    def use(self, sections: dict) -> None:
        self.ask("use", sections)
        self.cfg.update(copy.deepcopy(sections))

    def input_problem(self, name: str) -> str:
        return input_problem(name, self.inputs, self.label, self.cfg["analog_in"]["terminal"])

    def leader(self) -> dict | None:
        return self.ask("leader")

    def quick(self, on: bool) -> None:
        """Blocks as short as a trigger needs them."""
        self._head[core.BLOCK] = int(on)

    @property
    def led(self):
        return None if (now := self._head[core.LED]) < 0 else bool(now)

    @led.setter
    def led(self, on) -> None:
        self._head[core.LED] = -1 if on is None else int(on)

    def start(self, folder) -> None:
        self._drop_memory()
        self.files = queue.Queue()
        channels, block = len(self._live["channels"]), max(1, self.block)
        rows = max(4 * block, int(min(SHARED_S * self.rate, SHARED_BYTES / 8 / channels)))
        self._memory = shared_memory.SharedMemory(create=True, size=8 * rows * channels)
        self._ring = np.ndarray((rows, channels), np.float64, self._memory.buf)
        self._at, self._why = 0, None
        self._head[core.WRITTEN] = self._head[core.ENDED] = 0
        plain = copy.deepcopy({k: v for k, v in self._live.items() if not k.startswith("_") or k == "_start_signal"})
        self._take(self.ask("start", plain, str(folder), self._memory.name, rows, self._room()))

    def _drop_memory(self) -> None:
        self._ring, memory, self._memory = None, self._memory, None
        if memory is not None:
            try:
                memory.close()
                memory.unlink()
            except (OSError, BufferError):
                pass

    def read(self) -> np.ndarray:
        """The next samples, at most a block of them. Behind: some were written over."""
        head, ring = self._head, self._ring
        while not (n := head[core.WRITTEN] - self._at):
            if head[core.ENDED]:
                wait_for(lambda: self._why is not None, 2)  # its message comes a moment later
                raise RuntimeError(self._why) if self._why else Stopped("listening was stopped")
            if not self._bell.acquire(timeout=1.0) and self.gone:
                raise RuntimeError(GONE)
        n, size, i = min(n, self.block), len(ring), self._at % len(ring)
        out = ring[i:i + n].copy() if i + n <= size else np.concatenate([ring[i:], ring[:i + n - size]])
        if head[core.WRITTEN] + self.block - self._at > size:
            raise Behind("pyRIS stood still for too long")
        self._at += n
        return out

    def rest(self) -> bool:
        """Stop, but only between two recordings. False: one runs, and it goes on."""
        return self.ask("rest")

    def stop(self) -> None:
        if not self.gone:
            self.ask("stop")


class FarLights:
    """The lights of the photometry (../photometry/lights.py), which the process has: the same commands and values."""

    SECTIONS = ("lights", "photometry", "modulation", "hardware")

    def __init__(self, cfg: dict, board: Board):
        from ..photometry.lights import Lights
        self.cfg, self._board, self._own = cfg, board, Lights(cfg)  # _own: only for what the settings say
        self.label, self.error, self.is_on, self.late, self._limits = "", "not connected yet", False, [], {}
        self.simulated = self._own.simulated
        self._lock = threading.RLock()

    def entries(self) -> list[dict]:
        return self._own.entries()

    @property
    def ready(self) -> bool:
        return not self.error and not self._board.gone

    def _do(self, name: str, within: float = ANSWER_S):
        with self._lock:
            sections = copy.deepcopy({k: self.cfg[k] for k in self.SECTIONS})
            out, now = self._board.ask("light", name, sections, within=within)
            self.label, self.error, self.is_on, self.late, self._limits = (now[k] for k in ("label", "error", "is_on", "late", "limits"))
            return out

    def open(self) -> str:
        self._board.begin()
        try:
            return self._do("open", OPEN_S)
        except Exception as error:
            self.error = str(error)
            raise

    def limit(self, name: str) -> float | None:
        return self._limits[name] if self.ready and name in self._limits else self._own.limit(name)

    def on(self) -> dict:
        self._board.dark = ""
        try:
            return self._do("on")
        except Exception:
            self._ask_state()
            raise

    def _ask_state(self) -> None:
        try:
            self._do("check")
        except Exception:  # it is not as it should be, so they count as on
            self.is_on = True

    def check(self) -> None:
        """The process looks by itself, several times per second."""
        if self.is_on and self._board.dark:
            raise RuntimeError(self._board.dark)

    def off(self) -> None:
        if self._board.gone:
            if self.is_on:
                self.without_process()
            return
        self._do("off")

    def close(self) -> None:
        self.off()
        if not self._board.gone:
            self._do("close")
        self.error = "not connected"

    def without_process(self) -> None:
        """It has ended without switching them off: they are opened and closed here, which leaves them dark."""
        from ..photometry.lights import Lights
        end, lights = time.monotonic() + 10, Lights(self.cfg)
        while True:
            try:
                lights.open()
                lights.close()
                break
            except Exception as error:  # the board can be taken for a moment by what is left of the process
                if time.monotonic() > end:
                    raise RuntimeError(f"The lights may still be on, switch them off by hand. {error}") from None
                time.sleep(0.2)
        self.is_on, self.error = False, "not connected"
