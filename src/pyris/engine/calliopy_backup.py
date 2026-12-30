"""Primary backup and Check backup by Calliopy, the usual way in the lab. No Qt.

pyRIS only calls it, in a process of its own, and shows its log. Calliopy decides how files are copied, compared and named. What it gets:

    calliopy.backup.primary_backup(data_paths, stacks, destinations, *, files, exp_log, who, whole, log, progress) -> {stack ID: is all of it in every destination?}
    calliopy.backup.check_backup(...)                                                                          the same

  data_paths      the file with all folders of recorded data, data/recorded_data.json: data_paths.py. Read the programs with "here": true
  stacks          list of stack IDs that this computer has files of
  destinations    list of folders, storage_path of Lab-Config: <destination>/<user>/<mouse>/<file>. Empty if Lab-Config has none: Calliopy knows where to
  files           {stack ID: paths of all its files on this computer}, with the details from the other folder (_stim.csv, _estim.csv, _rois.json ...). All of them belong
                  into the backup: a recording is only complete with every one
  exp_log         a connection for calliopy.explog: only the stack IDs that are in it are copied, to the user and mouse that it says. None: without the ExpLog
  who             without the ExpLog: {stack ID: (user, mouse)}, as pyRIS knows them, for a mouse of another user already with that one
  whole           compare whole files by a checksum
  log             log(level, text), level INFO, OK, WARN or ERROR. progress(part): 0 to 1

A failure is an exception, or an ERROR line for a single file. As long as something is recorded on this computer, the process stands still.
Where things are comes from Lab-Config (rigs/lab.yaml in the lab's private settings, lab_config.py): enforce_calliopy, storage_path, explog, calliopy_python.

Who makes the backup:

  enforce_calliopy: true          only Calliopy. If it or its functions are missing, nothing is copied, and pyRIS says so
  else, Calliopy has them         Calliopy, if the user or backup_by does not say otherwise
  else                            pyRIS itself (backup.py), into storage_path, until Calliopy has them
"""

from __future__ import annotations

import json
import os
import queue
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import data_paths, helpers, own_process
from .backup import Job, Stopped, _count, find, folders, lab_settings
from .config import private_folder, private_source, shared_lab
from .server import help_for
from .stackid import in_time

WAYS = {"explog": "Calliopy with ExpLog", "calliopy": "Calliopy without ExpLog", "pyris": "pyRIS alone"}
CALL = Path(__file__).with_name("calliopy_call.py")
LOOK_S = 60.0
ONLY_CALLIOPY = "Lab-Config allows the backup only by Calliopy (enforce_calliopy)"
NO_EXPLOG = "Lab-Config does not say where the ExpLog is"
NO_PYTHON = "No Python with Calliopy was found: enter calliopy_python in lab.yaml of Lab-Config"
LEVELS = ("INFO", "OK", "WARN", "ERROR")


def enforced() -> bool:
    """Lab-Config allows no other way than Calliopy. Anything but a plain no counts as yes."""
    return str(lab_settings().get("enforce_calliopy") or "false").strip().lower() not in ("false", "no", "off", "0")


def usual() -> str:
    """The way that Lab-Config names, else Calliopy with the ExpLog."""
    by = str(lab_settings().get("backup_by") or "explog")
    if by not in WAYS:
        raise ValueError(f"backup_by in lab.yaml: {by!r} is not one of {', '.join(WAYS)}.")
    return "explog" if by == "pyris" and enforced() else by


def really(by: str, why: str) -> str:
    """Who does it, if `by` was chosen and missing(by) says why: pyRIS itself in place of a Calliopy that cannot do it, unless Lab-Config enforces it."""
    return "pyris" if why and why != NO_EXPLOG and not enforced() else by


def python() -> str:
    """The Python that has Calliopy: as Lab-Config says, else that of the environment in the folder of Lab-Config, else the one of pyRIS. Empty: a
    packed pyRIS has none of its own."""
    if own := str(lab_settings().get("calliopy_python") or "").strip():
        return own
    env = (private_folder() if shared_lab() else private_source()).parent / ".venv"
    return next((str(p) for p in (env / "Scripts" / "python.exe", env / "bin" / "python") if p.is_file()), "" if own_process.packed() else sys.executable)


def make(by: str, what: str, cfgs, choice, whole: bool = True, combined: bool = False, linked: bool = False) -> Job:
    """ValueError if Lab-Config does not allow this way."""
    if by == "pyris" and enforced():
        raise ValueError(ONLY_CALLIOPY)
    return Job(what, cfgs, choice, whole, combined, linked) if by == "pyris" else CalliopyJob(by, what, cfgs, choice, whole, linked)


def missing(by: str) -> str:
    """Why this way cannot be used on this computer, or an empty text. It starts a process and can take seconds: not in the thread of the window."""
    if by == "pyris":
        return ""
    if not python():
        return NO_PYTHON
    call = Call({"what": "look"})
    try:
        end, there = time.monotonic() + LOOK_S, None
        while there is None:
            said = call.next(0.2)
            if said is None or time.monotonic() > end:
                return f"Calliopy could not be started with {python()}"
            if "error" in said:
                return f"Calliopy cannot be used: {said['error']}"
            there = said.get("look")
    finally:
        call.end()
    if not there["calliopy"]:
        return "Calliopy is not installed on this computer"
    if not there["function"]:
        return "This Calliopy has no primary_backup and check_backup yet (calliopy.backup)"
    if by == "explog" and not there["config"] and not str(lab_settings().get("explog") or "").strip():
        return NO_EXPLOG
    return ""


class Call:
    """calliopy_call.py in its own process."""

    def __init__(self, asks: dict):
        self._said: queue.Queue = queue.Queue()
        self._pid, self._still = 0, False
        quiet = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS} if sys.platform == "win32" else {}
        try:
            self._process = subprocess.Popen([python(), "-P", "-u", str(CALL)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                             encoding="utf-8", errors="replace", **quiet)
        except OSError as error:
            raise RuntimeError(f"Calliopy could not be started with {python()}: {error}") from error
        self.last_words: list[str] = []
        threading.Thread(target=self._errors, daemon=True).start()
        threading.Thread(target=self._read, daemon=True).start()
        try:
            self._process.stdin.write(json.dumps(asks) + "\n")
            self._process.stdin.flush()
        except OSError:
            pass  # it has ended: next() says so

    def _read(self) -> None:
        for line in self._process.stdout:
            try:
                said = json.loads(line)
            except ValueError:
                continue
            self._pid = said.get("pid", self._pid)
            self._said.put(said)
        self._said.put(None)

    def _errors(self) -> None:
        for line in self._process.stderr:
            self.last_words = [*self.last_words[-4:], line.strip()]

    def next(self, seconds: float) -> dict | None:
        """What it says next, empty if it says nothing for so long. None: it has ended."""
        try:
            said = self._said.get(timeout=seconds)
        except queue.Empty:
            return {}
        if said is None:
            self._said.put(None)
        return said

    def stand_still(self, on: bool) -> None:
        """All of it at once, whatever Calliopy is doing."""
        if on == self._still or not self._pid:
            return
        self._still = on
        if sys.platform != "win32":
            try:
                os.kill(self._pid, signal.SIGSTOP if on else signal.SIGCONT)
            except ProcessLookupError:
                pass
            return
        import ctypes
        kernel, nt = ctypes.WinDLL("kernel32"), ctypes.WinDLL("ntdll")
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = kernel.OpenProcess(0x0800, False, self._pid)  # PROCESS_SUSPEND_RESUME. Not the process that was started: in an environment that is only a launcher
        if handle:
            (nt.NtSuspendProcess if on else nt.NtResumeProcess)(ctypes.c_void_p(handle))
            kernel.CloseHandle(ctypes.c_void_p(handle))

    def end(self) -> None:
        self.stand_still(False)
        try:
            self._process.stdin.close()  # the real process ends by this, also behind a launcher
        except OSError:
            pass
        try:
            self._process.wait(3)
        except subprocess.TimeoutExpired:
            self._process.kill()


class CalliopyJob(Job):
    def __init__(self, by: str, what: str, cfgs, choice, whole: bool = True, linked: bool = False):
        if by not in WAYS or by == "pyris":
            raise ValueError(f"{by!r} is no way to call Calliopy.")
        super().__init__(what, cfgs, choice, whole, linked=linked)
        self.by, self._part = by, 0.0

    @property
    def part(self) -> float:
        return self._part

    def _backup(self) -> tuple[str, str]:
        return self._call()

    _check = _backup

    def _call(self) -> tuple[str, str]:
        if any(c.get("_simulate") for c in self.cfgs):
            raise RuntimeError("Recordings of simulated devices are not given to Calliopy.")
        self.now = "Looking for the recordings"
        if why := missing(self.by):
            raise RuntimeError(f"{why}. Nothing was {'copied' if self.what == 'backup' else 'checked'}.")
        roots = folders()
        for root in roots:
            if not in_time(root.is_dir, what=f"The backup folder {root}"):
                raise RuntimeError(f"The backup folder cannot be reached: {root}{help_for(root)}")
            self._say(f"Backup folder: {root}")
        data_paths.write(data_paths.entries(self.cfgs))
        found = find(self.cfgs, self.choice, self._wait)
        self._newest = {r.base: r.newest for r in found}
        self._say(f"{_count(len(found), 'recording')} on this computer, given to {WAYS[self.by]}")
        if not found:
            return "idle", f"No recordings to {'back up' if self.what == 'backup' else 'check'}"
        who, files = {}, {}
        for r in found:
            files.setdefault(r.stack, []).extend(str(path) for path, *_ in self._files(r))
        if self.by == "calliopy":  # the ExpLog knows it better
            self._owners(roots, found)
            who = {r.stack: r.place.parts for r in found}
        return self._follow(found, Call({
            "what": self.what, "with_explog": self.by == "explog", "explog_file": str(lab_settings().get("explog") or "").strip(), "data_paths": str(data_paths.FILE),
            "stacks": sorted({r.stack for r in found}), "destinations": [str(r) for r in roots],
            "files": files, "who": who, "whole": self.whole}))

    def _follow(self, found, call: Call) -> tuple[str, str]:
        done, error = None, ""
        self.now = "Calliopy works"
        try:
            while True:
                if helpers.recording():
                    call.stand_still(True)
                    self._wait()
                    call.stand_still(False)
                elif self._end.is_set():
                    raise Stopped
                said = call.next(0.1)
                if said is None:
                    break
                if "log" in said:
                    level, text = said["log"]
                    level = level.upper() if level.upper() in LEVELS else "INFO"
                    self._problem(text) if level == "ERROR" else self._say(text, level)
                if "part" in said:
                    self._part = min(1.0, max(0.0, said["part"]))
                if "error" in said:
                    error = said["error"]
                if "done" in said:
                    done = {int(k) for k, good in said["done"].items() if good}
        finally:
            call.end()
        if error or done is None:
            raise RuntimeError(f"Calliopy ended with an error: {error or ' '.join(call.last_words) or 'it said nothing'}")
        self._part = 1.0
        self.done = [r.base for r in found if r.stack in done]
        words = f"{len(self.done):,} of {_count(len(found), 'recording')} completely in the backup"
        if left := [r.base for r in found if r.stack not in done]:
            self._say(f"Not completely in the backup: {', '.join(left[:50])}" + (f" and {len(left) - 50:,} more" if len(left) > 50 else ""), "WARN")
        if self.problems:
            return "error", f"{_count(len(self.problems), 'error')}, see the log. {words}"
        return ("warning" if left else "ok"), words
