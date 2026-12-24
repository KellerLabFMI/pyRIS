"""The visual flow of several setups whose inputs are on one board. A board gives its analog inputs to one program only, and each setup is drawn
in a process of its own. So one more process reads the inputs, all of a board at once, and those that draw take the newest value from memory:

    board -> [process that reads: read()] -> memory -> [process that draws setup A], [B], ...

It does nothing else. If it ends, it is started again. If its values get old, the stimuli that move with them stop with a message.

Inputs belongs to the window with the setups; SharedInput is what each engine gets in place of the driver (drivers/vr_position/).
"""

from __future__ import annotations

import copy
import multiprocessing as mp
import queue
import threading
import time

from ... import drivers
from ..shutdown import end_process
from .device import PositionInput

SLOTS = 16  # inputs
TEXT = 300  # bytes of a message
EVERY_S = 0.001  # from one reading to the next: a picture then has a value that is hardly older than one it reads itself
OLD_S = 0.3  # so old a value is not used any more
AGAIN_S = 1.0  # try again to open a board


def board_of(line: str) -> str:
    return line.strip("/").split("/")[0].lower()


class _Memory:
    """Written by the process that reads. One value is written at once, so no lock is needed that could hold up a picture."""

    def __init__(self, ctx):
        self.volts, self.at = ctx.Array("d", SLOTS, lock=False), ctx.Array("d", SLOTS, lock=False)
        self.words = ctx.Array("c", SLOTS * TEXT, lock=False)  # name of the open board, or why it cannot be read

    def say(self, slot: int, text: str) -> None:
        self.words[slot * TEXT:(slot + 1) * TEXT] = text.encode("utf-8")[:TEXT - 1].ljust(TEXT, b"\0")

    def said(self, slot: int) -> str:
        return self.words[slot * TEXT:(slot + 1) * TEXT].split(b"\0")[0].decode("utf-8", "replace")


class SharedInput(PositionInput):
    """One input, read by the other process."""

    WAIT_S = 15.0
    title = "Input that another process reads"

    def __init__(self, memory: _Memory, slot: int, line: str):
        self.memory, self.slot, self.line, self.label = memory, slot, line, self.title

    def _fresh(self) -> bool:
        return time.perf_counter() - self.memory.at[self.slot] < OLD_S

    def open(self) -> str:
        end = time.perf_counter() + self.WAIT_S
        while not self._fresh():
            said = self.memory.said(self.slot)
            if said.startswith("!") or time.perf_counter() > end:
                raise RuntimeError(said[1:] or "the process that reads the board does not answer.")
            time.sleep(0.02)
        said = self.memory.said(self.slot)
        self.label = said if self.line in said else f"{said} ({self.line})"
        return self.label

    def read(self) -> float:
        if not self._fresh():
            said = self.memory.said(self.slot)
            raise RuntimeError(f"no new values from {self.line}" + (f": {said[1:]}" if said.startswith("!") else "."))
        return self.memory.volts[self.slot]


def read(commands, memory: _Memory) -> None:
    """The whole life of the process. commands: {board: (settings, [(slot, line, terminal)])}, or None at the end."""
    parent = mp.parent_process()
    boards: dict = {}  # name: [settings, lines, open driver or None, when to try again]
    try:
        while parent is None or parent.is_alive():
            try:
                wanted = commands.get_nowait()
                if wanted is None:
                    return
                for name, (cfg, lines) in wanted.items():
                    if name not in boards or boards[name][1] != lines:
                        _close(boards.pop(name, None))
                        boards[name] = [cfg, lines, None, 0.0]
            except queue.Empty:
                pass
            for board in boards.values():
                _read_board(board, memory)
            time.sleep(EVERY_S)
    except KeyboardInterrupt:
        pass
    finally:
        for board in boards.values():
            _close(board)


def _read_board(board: list, memory: _Memory) -> None:
    cfg, lines, device, again = board
    if device is None and time.perf_counter() < again:
        return
    try:
        if device is None:
            device, label, _ = drivers.connect(cfg, "vr_position", lines=[(line, terminal) for _, line, terminal in lines])
            board[2] = device
            for slot, _, _ in lines:
                memory.say(slot, label)
        values = device.read_all()
        now = time.perf_counter()
        for (slot, _, _), v in zip(lines, values, strict=True):
            memory.volts[slot] = v
            memory.at[slot] = now
    except Exception as error:
        for slot, _, _ in lines:
            memory.say(slot, "!" + (str(error) or type(error).__name__))
        _close(board)
        board[2], board[3] = None, time.perf_counter() + AGAIN_S


def _close(board: list | None) -> None:
    if board is not None and board[2] is not None:
        try:
            board[2].close()
        except Exception:
            pass  # it is opened again, or the program ends


class Inputs:
    """The process that reads, and which inputs."""

    LOOK_S = 0.5

    def __init__(self):
        self._ctx = mp.get_context("spawn")
        self._memory = _Memory(self._ctx)
        self._slots: dict = {}  # line: slot
        self._boards: dict = {}  # name: (settings, [(slot, line, terminal)])
        self._lock = threading.Lock()
        self._end = threading.Event()
        self.process = None
        self._watcher = threading.Thread(target=self._watch, name="inputs of the visual flow", daemon=True)

    def add(self, cfg: dict) -> SharedInput | None:
        """The input of this setup. None: it is simulated or not entered, and the engine opens its own."""
        line = str(cfg["position"]["input"]).strip("/")
        if drivers.is_simulated(cfg, "vr_position") or not line:
            return None
        with self._lock:
            key = line.lower()
            if key not in self._slots:
                if len(self._slots) == SLOTS:
                    raise RuntimeError(f"No more than {SLOTS} inputs can be read.")
                slot = self._slots[key] = len(self._slots)
                own, lines = self._boards.get(board_of(line), (copy.deepcopy({k: v for k, v in cfg.items() if not k.startswith("_")}), []))
                self._boards[board_of(line)] = own, [*lines, (slot, line, str(cfg["position"]["terminal"]))]
                if self.process is None:
                    self._start()
                    self._watcher.start()
                else:
                    self._commands.put(dict(self._boards))
            return SharedInput(self._memory, self._slots[key], line)

    def _start(self) -> None:
        self._commands = self._ctx.Queue()
        self._commands.put(dict(self._boards))
        self.process = self._ctx.Process(target=read, args=(self._commands, self._memory), name="pyRIS inputs of the visual flow", daemon=True)
        self.process.start()

    def _watch(self) -> None:
        while not self._end.wait(self.LOOK_S):
            with self._lock:
                if not self.process.is_alive() and not self._end.is_set():
                    self._start()

    def close(self) -> None:
        self._end.set()
        with self._lock:
            process, self.process = self.process, None
        if process is not None:
            self._commands.put(None)
            end_process(process, 10)
