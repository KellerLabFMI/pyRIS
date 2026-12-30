"""A recording goes on to its planned end although the program with the window has gone (a crash, or ended by force).

Camera, board and scan have processes of their own. Each asks its Alone once a second whether the program is still there. If it is not, live images end at once,
and a recording runs on: each process that takes part keeps a small file up to date in FOLDER, the one that has the light opens a small window with a button that
stops the recording (gui/alone_panel.py, named by main.py), and all end by themselves after the last frame. What only the window can do (move the stage of a z series, take
the stack ID of a next file) does not happen any more: a z series ends, and a recording in several files goes on in its present file.

While a recording runs on, guard.py leaves laser and PMTs on, and a pyRIS that is started waits.
"""

from __future__ import annotations

import json
import multiprocessing as mp
import os
import subprocess
import sys
import time
from pathlib import Path

from . import accounts, own_process

FOLDER = accounts.common() / "pyris_alone"
WINDOW = own_process.WINDOW  # environment: the module that shows it, set by main.py; without it no window opens
LOOK_S = 1.0
STALE_S = 60.0  # a file that nobody has touched for so long is of a process that has gone, whatever has its number now
QUIET_S = 10.0  # nobody else notices that no image comes any more


def alive(pid: int) -> bool:
    if sys.platform == "win32":  # os.kill would end it
        import ctypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = kernel.OpenProcess(0x1000, False, pid)  # to ask for its state
        if not handle:
            return ctypes.get_last_error() == 5  # it is there, and belongs to another Windows account
        code = ctypes.c_ulong()
        kernel.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code))
        kernel.CloseHandle(ctypes.c_void_p(handle))
        return code.value == 259  # still running
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass
    return True


class Alone:
    """Of one process that takes part in recordings."""

    def __init__(self, name: str, light: bool = False, shows: bool | None = None):
        """light: it drives light, shutter or scanner, so lasers stay on as long as it records alone. shows: it opens the small window; None: if it has the light."""
        self.name, self.light, self.shows, self.gone = name, light, light if shows is None else shows, False
        self._parent, self._looked, self._file, self._window = mp.parent_process(), time.monotonic(), None, None
        self._made = time.time() - 5  # the clock of the disk may be a little behind

    def look(self) -> bool:
        """The program has gone. Costs nothing between two looks."""
        now = time.monotonic()
        if now - self._looked >= LOOK_S:
            self._looked = now
            self.gone = self.gone or self._parent is not None and not self._parent.is_alive()
            if self._file is not None:
                try:
                    os.utime(self._file)
                except OSError:
                    pass
            if self._window is not None and self._window.poll() is not None:
                code, self._window = self._window.returncode, None
                if code:
                    self._no_window(f"it ended with the code {code}")
        return self.gone

    @staticmethod
    def _no_window(why) -> None:
        from . import journal
        journal.note_after([f"A recording went on without its window, and so without a button to stop it: {why}"])

    def goes_on(self, seconds_left: float | None = None) -> None:
        """This process records on. Called as often as one likes."""
        if self._file is not None:
            return
        self._file = FOLDER / f"{self._parent.pid}_{os.getpid()}.json"
        try:
            FOLDER.mkdir(exist_ok=True)
            self._file.write_text(json.dumps({"name": self.name, "light": self.light,
                                              "ends": None if seconds_left is None else time.time() + seconds_left}), encoding="utf-8")
            if self.shows and os.environ.get(WINDOW):
                self._window = subprocess.Popen(own_process.command(os.environ[WINDOW], self._parent.pid), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as error:  # it records all the same
            self._no_window(error)

    @property
    def stop_asked(self) -> bool:
        if not self.gone:
            return False
        try:
            return _stop_file(self._parent.pid).stat().st_mtime > self._made  # not one that was left behind for an earlier program with this number
        except OSError:
            return False

    def end(self) -> None:
        if self._file is not None:
            try:
                self._file.unlink(missing_ok=True)
            except OSError:  # another program looks into it; it counts as old after a while
                pass


def _stop_file(program: int) -> Path:
    return FOLDER / f"{program}.stop"


def running(program: int | None = None) -> dict[int, list[dict]]:
    """Program that has gone (its process number): the processes that still record for it."""
    out: dict[int, list[dict]] = {}
    for file in FOLDER.glob("*_*.json"):
        of, _, pid = file.stem.partition("_")
        try:
            if program in (None, int(of)):
                if alive(int(pid)) and time.time() - file.stat().st_mtime < STALE_S:
                    out.setdefault(int(of), []).append({"pid": int(pid), **json.loads(file.read_text(encoding="utf-8"))})
                else:
                    file.unlink()
        except (OSError, ValueError):
            pass  # it is being written, or has just been deleted
    return out


def stop(program: int) -> None:
    """The recording ends now, its files are closed as after Stop."""
    FOLDER.mkdir(exist_ok=True)
    _stop_file(program).touch()


def tidy(program: int) -> None:
    """After the last process has ended."""
    try:
        _stop_file(program).unlink(missing_ok=True)
    except OSError:
        pass  # somebody has pressed Stop in another Windows account
