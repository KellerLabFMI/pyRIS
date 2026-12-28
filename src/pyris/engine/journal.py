"""The log file of the program, and what appears on the command line that it was started from: with --debug the same lines, else only
one in short words for each thing that is done, with the part of the setup that does it.

In the log file: what is pressed and changed in the windows (gui/actions.py), each command to an engine with its result or error, what is sent to
the devices, the messages of the engines, and how quickly the program runs (pace.py). Not frames, and not what the windows only ask for to show it.

A line is only put into a queue here. The file and the command line each have a thread that writes, so a slow disk, or a command
line that stands still because text is marked in it, holds up nobody. A queue that is full loses lines and says how many.
Before start() (tests, scripts) nothing is noted.
"""

from __future__ import annotations

import atexit
import dataclasses
import faulthandler
import functools
import os
import platform
import queue
import re
import sys
import threading
import time
from pathlib import Path

from .alone import alive
from .config import REPO_ROOT, rig_name
from .words import in_words

FOLDER = REPO_ROOT / "logs"
FILE_MB = 20  # then the next file
KEPT_MB, KEPT_DAYS = 500, 90  # of all files; older ones are deleted at the start
AGAIN_S = 0.5  # the same command again within this time (a slider): only the last one is written
_NAME = re.compile(r"pyris_\d{8}_\d{6}_\d+((_\d+)?\.log|\.crash)")

crashes: list = []  # (log file, file with where it was or None) of each pyRIS that was found not to have closed: see report.py
_file = None  # that is written now
_writers: list[_Writer] = []
_inside = threading.local()


# ------------------------------------------------------------------ writing
class _Writer(threading.Thread):
    """write(text) and close() are called in this thread only."""

    def __init__(self, name, write, close=lambda: None, short: bool = False):
        super().__init__(name=name, daemon=True)
        self._write, self._close, self.short = write, close, short
        self.queue: queue.Queue = queue.Queue(maxsize=10000)
        self.lost = 0

    def put(self, item) -> None:
        try:
            self.queue.put_nowait(item)
        except queue.Full:
            self.lost += 1

    def run(self) -> None:
        written: dict = {}  # key: when it was last written
        waiting: dict = {}  # key: (line, how many were left out for it)
        while True:
            try:
                item = self.queue.get(timeout=AGAIN_S if waiting else None)
            except queue.Empty:
                item = ()
            now = time.monotonic()
            if item and item[1] is not None and now - written.get(item[1], -AGAIN_S) < AGAIN_S:
                left_out = waiting[item[1]][1] + 1 if item[1] in waiting else 0
                waiting.pop(item[1], None)  # to the end: the order of the lines stays
                waiting[item[1]] = (item[0], left_out)
                continue
            lines = [line + (f"  ({n} before it left out)" if n and not self.short else "") for line, n in waiting.values()]
            written.update(dict.fromkeys(waiting, now))
            waiting.clear()
            if item:
                lines.append(item[0])
                if item[1] is not None:
                    written[item[1]] = now
            if self.lost:
                lost, self.lost = self.lost, 0
                lines.append(f"{_clock()}  WARN     {lost} lines are missing here: they came faster than they could be written")
            try:
                self._write("".join(line + "\n" for line in lines))
            except Exception:
                pass  # a full disk or a closed command line: the program goes on without it
            if item is None:
                try:
                    self._close()
                except Exception:
                    pass
                return


class _File:
    def __init__(self, folder: Path):
        self.folder, self.start, self.part = folder, time.strftime("pyris_%Y%m%d_%H%M%S_") + str(os.getpid()), 1
        self._open()

    def _open(self) -> None:
        path = self.folder / (self.start + (f"_{self.part}" if self.part > 1 else "") + ".log")
        self.path, self.file = path, open(path, "a", encoding="utf-8")

    def write(self, text: str) -> None:
        self.file.write(text)
        self.file.flush()  # it has to be there after a crash
        if self.file.tell() > FILE_MB * 1e6:
            full, self.part = self.file, self.part + 1
            self._open()  # if that fails the lines go on in the full one
            full.close()

    def close(self) -> None:
        self.file.close()


def _on_command_line(text: str) -> None:
    out = sys.stdout
    code = getattr(out, "encoding", None) or "utf-8"
    out.write(text.encode(code, "replace").decode(code))  # the code page of Windows does not have every letter
    out.flush()


def is_log(name: str) -> bool:
    """A log file of pyRIS, or the file with where a crash was."""
    return _NAME.fullmatch(name) is not None


def program_of(name: str) -> int:
    """The number of the process that wrote this log file."""
    return int(name.split(".")[0].split("_")[3])


def _delete_old(folder: Path) -> None:
    files = []
    for path in folder.iterdir():
        if _NAME.fullmatch(path.name):
            try:
                files.append((path.stat().st_mtime, path.stat().st_size, path))
            except OSError:
                pass
    total = 0
    for changed, size, path in sorted(files, reverse=True):
        total += size
        if total > KEPT_MB * 1e6 or time.time() - changed > KEPT_DAYS * 86400:
            try:
                path.unlink()
            except OSError:
                pass  # another pyRIS is writing it


def start(debug: bool = False, folder: Path | None = None) -> Path | None:
    """Gives the log file; None if it cannot be written, which must not keep anybody from recording."""
    global _file
    stop()
    folder, path, why = Path(folder or FOLDER), None, ""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        _delete_old(folder)
        file = _File(folder)
        path, _file = file.path, file
        _writers.append(_Writer("log file", file.write, file.close))
        before = _ended_without_a_word(folder)
        _trace_crashes(path.with_suffix(".running"))
    except OSError as error:
        why, before = str(error), []
    if sys.stdout is not None:  # None: started without a command line
        _writers.append(_Writer("log on the command line", _on_command_line, short=not debug))
    for w in _writers:
        w.start()
    atexit.register(stop)
    write("INFO", f"pyRIS started, Python {platform.python_version()}, {platform.platform()}")
    write("INFO", f"Log file: {path}") if path else write("WARN", f"There is no log file: {why}")
    for text in before:
        write("WARN", text)
    return path


# A crash inside Qt or a driver ends the program at once, without an error of Python. Then Python itself writes where every thread was into the file
# "<log>.running", which is there as long as the program runs: one that is found at the next start tells that it did not close.
_running = None  # that file
AFTER = "switched_off.txt"  # what guard.py did after the end of such a program


def note_after(lines: list[str]) -> None:
    """By another process, when the program is gone: for the log of the next start."""
    try:
        with open(FOLDER / AFTER, "a", encoding="utf-8") as f:
            f.writelines(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {line}\n" for line in lines)
    except OSError:
        pass


def _trace_crashes(path: Path) -> None:
    global _running
    _running = open(path, "w", encoding="utf-8")
    if "pytest" not in sys.modules:  # the tests have one of their own
        faulthandler.enable(_running)


def ended_by(trace: str) -> None:
    """An error ends the program. It is kept like a crash, so that the next start tells it and offers to report it: now the devices come first."""
    global _running
    file, _running = _running, None
    if file is None:
        return
    if "pytest" not in sys.modules:
        faulthandler.disable()
    try:
        with file:
            file.write(trace)
    except OSError:
        pass


def _no_crash() -> None:
    global _running
    file, _running = _running, None
    if file is None:
        return
    if "pytest" not in sys.modules:
        faulthandler.disable()
    file.close()
    try:
        os.unlink(file.name)
    except OSError:
        pass  # found, and told, at the next start


def _ended_without_a_word(folder: Path) -> list[str]:
    """What to say about each pyRIS that did not close, once."""
    out = []
    for file in sorted(folder.glob("pyris_*.running")):
        pid = file.stem.rpartition("_")[2]
        if not pid.isdecimal() or alive(int(pid)):
            continue
        trace = None
        text = f"pyRIS ended without closing before: a crash, the Task Manager or a power cut. What it did is in {file.stem}.log"
        try:
            if file.stat().st_size:
                trace = file.with_suffix(".crash")
                file.replace(trace)
                text += f", and where it was in {trace.name}"
            else:
                file.unlink()
        except OSError:
            continue
        out.append(text)
        log = max(folder.glob(f"{file.stem}*.log"), key=lambda p: p.stat().st_mtime, default=None)
        crashes.append((log, trace))
    try:
        out += (folder / AFTER).read_text(encoding="utf-8").splitlines()
        (folder / AFTER).unlink()
    except OSError:
        pass  # there is none
    return out


def stop() -> None:
    """Writes what is still waiting."""
    atexit.unregister(stop)
    _no_crash()
    ending = _writers[:]
    _writers.clear()
    for w in ending:
        try:
            w.queue.put(None, timeout=1)
        except queue.Full:
            continue
    for w in ending:
        w.join(timeout=2)


def log_file() -> Path | None:
    """That this program writes."""
    return _file.path if _file is not None and _writers else None


def running() -> bool:
    return bool(_writers)


def _clock() -> str:
    now = time.time()
    return time.strftime("%H:%M:%S", time.localtime(now)) + f".{int(now % 1 * 1000):03d}"


def write(kind: str, text: str, key=None) -> None:
    """key: lines with the same one that come in quick succession are left out, except the last.
    On the command line without --debug there are only SHORT and the messages, and SHORT is only there."""
    if _writers:
        clock, text = _clock(), str(text).rstrip()
        for w in _writers:
            if not w.short and kind != "SHORT":
                w.put((f"{clock}  {kind:<7}  " + text.replace("\n", "\n" + " " * 23), key))
            elif w.short and kind in ("SHORT", "INFO", "WARN", "ERROR"):
                w.put((f"{clock[:8]}  " + {"WARN": "Warning: ", "ERROR": "ERROR: "}.get(kind, "") + text, key))


# ------------------------------------------------------------------ what is written
def brief(value, longest: int = 300) -> str:
    """A value in one line. Images and tables only with their size: this has to be quick."""
    try:
        text = _brief(value, 0)
    except Exception:
        text = type(value).__name__
    return text if len(text) <= longest else text[:longest] + "…"


def _brief(v, depth: int) -> str:
    if isinstance(v, float):
        return f"{v:.6g}"
    if isinstance(v, (str, Path)):
        text = str(v)
        return repr(text if len(text) <= 200 else text[:200] + "…")
    if v is None or isinstance(v, (bool, int)):
        return repr(v)
    if hasattr(v, "shape") and hasattr(v, "dtype"):
        return f"{v:.6g}" if v.shape == () and v.dtype.kind == "f" else str(v) if v.shape == () else \
            f"<{' x '.join(map(str, v.shape))} {v.dtype}>"
    is_data = dataclasses.is_dataclass(v) and not isinstance(v, type)
    if depth >= 3 or not (is_data or isinstance(v, (dict, list, tuple))):
        return getattr(v, "__name__", None) or type(v).__name__
    if is_data:
        fields = dataclasses.fields(v)[:20]
        return f"{type(v).__name__}({', '.join(f'{f.name}={_brief(getattr(v, f.name), depth + 1)}' for f in fields)})"
    more = ", …" if len(v) > 20 else ""
    if isinstance(v, dict):
        return "{" + ", ".join(f"{k}: {_brief(x, depth + 1)}" for k, x in list(v.items())[:20]) + more + "}"
    return "[" + ", ".join(_brief(x, depth + 1) for x in v[:20]) + more + "]"


def _arguments(args, kw) -> str:
    return ", ".join([brief(a) for a in args] + [f"{k}={brief(v)}" for k, v in kw.items()])


def _of(engine) -> str:
    """Which setup, if the window has several (rigs/<setup>/A, B, ...)."""
    name = rig_name(getattr(engine, "cfg", None) or {})
    return f"[{name.split()[-1]}] " if " " in name else ""


def message(engine, text: str, level: str) -> None:
    write(level, _of(engine) + str(text))


def commands(but: tuple = (), name: str = ""):
    """For a class whose public methods are what the windows can have done: each call is written, with its result or error.
    but: methods that only give an answer or are called all the time. Calls from inside another one are not written."""
    def of_class(cls):
        missing = [m for m in but if not callable(getattr(cls, m, None))]
        assert not missing, f"{cls.__name__} has no {missing}"
        for method, f in list(vars(cls).items()):
            if not method.startswith("_") and callable(f) and not isinstance(f, (type, staticmethod, classmethod)):
                setattr(cls, method, _written(f, name, quiet=method in but))
        return cls
    return of_class


def _written(f, owner: str, quiet: bool):
    title = f"{owner}.{f.__name__}" if owner else f.__name__
    names = f.__code__.co_varnames[1:f.__code__.co_argcount]

    @functools.wraps(f)
    def call(self, *args, **kw):
        if not _writers or getattr(_inside, "command", False):
            return f(self, *args, **kw)
        _inside.command = True
        try:
            if quiet:
                return f(self, *args, **kw)
            thread = threading.current_thread()
            who = _of(getattr(self, "e", self)) + ("" if thread is threading.main_thread() else f"({thread.name}) ")
            write("COMMAND", f"{who}{title}({_arguments(args, kw)})", (who, title, "call"))
            began = time.perf_counter()
            try:
                result = f(self, *args, **kw)
            except BaseException as error:
                write("REFUSED", f"{who}{title}: {error or type(error).__name__}")
                write("SHORT", f"{_of(getattr(self, 'e', self))}{in_words(title, args, kw, names, always=True)}: "
                               f"refused. {error or type(error).__name__}")
                raise
            took = time.perf_counter() - began
            write("DONE", f"{who}{title}" + (f": {brief(result, 150)}" if result is not None else "")
                  + (f"  ({took * 1000:.0f} ms)" if took < 1 else f"  ({took:.1f} s)"), (who, title, "done"))
            words = in_words(title, args, kw, names)
            if words:
                write("SHORT", _of(getattr(self, "e", self)) + words, (who, title))
            return result
        finally:
            _inside.command = False
    return call


# ------------------------------------------------------------------ devices
class _Told:
    """The queue to a process that has a device: writes what is sent."""

    def __init__(self, engine, name: str, to, but):
        self._engine, self._name, self._to, self._but = _of(engine), name, to, but

    def put(self, command, *args, **kw) -> None:
        self._to.put(command, *args, **kw)
        if command[0] not in self._but:
            write("DEVICE", f"{self._engine}{self._name}: {command[0]}({_arguments(command[1:], {})})", (self._name, command[0]))

    def __getattr__(self, name):
        return getattr(self._to, name)


def told(engine, name: str, to, but: tuple = ()):
    return _Told(engine, name, to, but)


class _Device:
    """A driver whose calls are written. Only for the moment of a command, see Link."""

    ASKED = ("position", "read", "follow", "status", "arrived", "read_mw", "check", "read_power", "read_emission", "wait_for_light")

    def __init__(self, name, driver):
        object.__setattr__(self, "_told", (name, driver))

    def __getattr__(self, method):
        name, driver = self._told
        f = getattr(driver, method)
        if not callable(f) or method in self.ASKED:
            return f

        def call(*args, **kw):
            write("DEVICE", f"{name}: {method}({_arguments(args, kw)})", (name, method, args[0] if args and type(args[0]) is int else None))
            return f(*args, **kw)
        return call

    def __setattr__(self, name, value):
        setattr(self._told[1], name, value)


def device(name: str, driver):
    return _Device(name, driver) if _writers and driver is not None else driver
