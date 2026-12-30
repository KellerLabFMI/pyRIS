"""Primary backup and Check backup on all computers of a setup, started on any of them. No Qt.

Each computer copies its own files (backup.py): nothing is read over the network from a computer that may be recording. They find each other by small files in
the first backup folder, which all of them can reach, or if Lab-Config names none, in the shared folder of the Main (shared.py):

  <backup folder>/.pyris_backup/20261225-185400-<computer>-<n>.json           what is to be done, and for which setups (streams.linked)
                                20261225-185400-<computer>-<n>.<setup>.answer   how far the program for this setup is, with its log
                                20261225-185400-<computer>-<n>.stop             it was stopped

    all_of_it = Together("backup", cfgs, Choice(...)).start()     lines, part, over, result ... as a Job
    listener.look(cfgs)                                           now and then: is something asked of this program? Then listener.job is it

- While something is recorded on a computer, its program neither looks for a request nor answers.
- A program that is not open does its part when it is opened, up to KEEP_DAYS later. Until then the others say that it has not answered.
- User and mouse are looked up by each computer itself, in the file of the stack ID.
"""

from __future__ import annotations

import itertools
import json
import os
import re
import socket
import threading
import time
from pathlib import Path

from . import helpers, shared, streams
from .backup import BOX, Choice, Job, folders, lab_settings
from .calliopy_backup import WAYS, make
from .savefile import read_bytes, write_text

KEEP_DAYS = 7
SILENT_S = 30.0  # after that a program that has not answered is not waited for any more
TELL_S = 1.0  # how often a program says how far it is, and the one that has asked looks
LINES = 3000  # of its log in an answer, the last ones
_numbers = itertools.count(1)


def _box(cfgs) -> Path | None:
    """None: there is no folder that several computers can reach."""
    if lab_settings().get("storage_path"):  # not one that was chosen on this computer: the others do not know it
        found = folders()
        return found[0] / BOX if found else None  # the settings may have changed just now
    place = shared.of(cfgs[0])
    if place is None or place.folder is None:
        return None
    if place.own:
        place.folder.mkdir(parents=True, exist_ok=True)
    return place.folder / BOX


def _now() -> str:
    return time.strftime("%H:%M:%S")


def _read(file: Path) -> dict:
    try:
        data = json.loads(read_bytes(file).decode("utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _plain(name: str) -> str:
    return re.sub(r"[^\w\-]+", "_", name)


def _lines(told) -> list[tuple[str, str, str]]:
    return [tuple(str(x) for x in line) for line in told or () if isinstance(line, list) and len(line) == 3]


def _clear(box: Path) -> None:
    """Requests that nobody follows any more. Only files of this module are in this folder."""
    for e in list(os.scandir(box)):
        if e.name.endswith((".json", ".answer", ".stop", ".tmp")) and time.time() - e.stat().st_mtime > 2 * KEEP_DAYS * 86400:
            Path(e.path).unlink(missing_ok=True)


def job(what: str, cfgs, choice: Choice, whole: bool = True, combined: bool = False, by: str = "pyris") -> Job | Together:
    """For the buttons. by: who copies and checks (WAYS). Simulated programs do not ask real ones."""
    cfgs = list(cfgs)
    if not cfgs[0].get("_simulate") and streams.linked(cfgs):
        return Together(what, cfgs, choice, whole, combined, by)
    return make(by, what, cfgs, choice, whole, combined)


class Together:
    """The job of this computer, and what the others say about theirs. To be read like a Job."""

    def __init__(self, what: str, cfgs, choice: Choice, whole: bool = True, combined: bool = False, by: str = "pyris"):
        self._cfgs = cfgs = list(cfgs)
        self.others = streams.linked(cfgs)
        self.own = make(by, what, cfgs, choice, whole, combined, linked=True)
        self.what, self.lines = what, []
        self.over, self.result = False, ("", "")
        self.id = f"{time.strftime('%Y%m%d-%H%M%S')}-{_plain(socket.gethostname())}-{os.getpid()}-{next(_numbers)}"
        self._asks = {"what": what, "by": by, "to": self.others, "from": [n for n in dict.fromkeys(map(streams.setup_of, cfgs)) if n], "computer": socket.gethostname(),
                      "whole": whole, "combined": combined, "since": choice.since,
                      "stacks": None if choice.stacks is None else [[r.start, r.stop - 1] for r in choice.stacks]}
        self.answers: dict[str, dict] = {}  # name of the setup: what its program has said last
        self._shown: dict[str, int] = {}
        self._own_lines = 0
        self._untold: list[tuple[str, str, str]] = []
        self._end = threading.Event()

    def start(self) -> Together:
        self.own.start()
        threading.Thread(target=self._run, name=f"{self.what} of all", daemon=True).start()
        return self

    def stop(self) -> None:
        self.own.stop()
        self._end.set()

    @property
    def now(self) -> str:
        busy = [name for name, a in self.answers.items() if not a.get("over")]
        return self.own.now or (f"waiting for {', '.join(busy)}" if busy else "waiting for the other computers")

    @property
    def waiting(self) -> bool:
        return self.own.waiting

    @property
    def problems(self) -> list[tuple[str, str, str]]:
        """Lines with an error, of all computers."""
        return self._untold + self.own.problems + [(when, level, f"{name}: {text}") for name, a in self.answers.items()
                                                   for when, level, text in _lines(a.get("problems"))]

    @property
    def part(self) -> float:
        """Of all computers together, each counts the same."""
        parts = [1.0 if self.own.over else self.own.part, *(1.0 if a.get("over") else float(a.get("part") or 0) for a in self.answers.values())]
        return sum(parts) / len(parts)

    # -------------------------------------------------------------- in its thread
    def _run(self) -> None:
        box = None
        try:
            while helpers.recording() and not self._end.wait(0.2):
                pass
            if not self._end.is_set():
                box = self._ask()
        except (OSError, RuntimeError, ValueError) as error:
            self._untold.append((_now(), "ERROR", f"The other computers could not be asked: {error}"))
            self.lines += self._untold
        began = time.monotonic()
        while True:
            self._own()
            if box is not None and not helpers.recording():
                self._listen(box)
            silent = [] if box is None else self._silent()
            answered = all(a.get("over") for a in self.answers.values())
            if self.own.over and self._own_lines == len(self.own.lines) and (
                    self._end.is_set() or answered and (not silent or time.monotonic() - began > SILENT_S)):
                break
            self._end.wait(TELL_S) if not self._end.is_set() else time.sleep(0.05)
        if self._end.is_set() and box is not None:
            try:
                write_text(box / f"{self.id}.stop", "", safe=False)
            except OSError:
                self._add("", [(_now(), "WARN", "The other computers could not be told to stop")])
        for name in silent if not self._end.is_set() else ():
            self._add("", [(_now(), "WARN", f"{name} has not answered. Is pyRIS open there, and does it not record? Its part is done as soon as that is so")])
        self.result, self.over = self._sum(silent), True

    def _ask(self) -> Path | None:
        """Raises OSError if the folder cannot be reached."""
        box = _box(self._cfgs)
        if box is None or not box.parent.is_dir():  # what is wrong with the folder is said by the own job
            self._add("", [(_now(), "WARN", f"Not asked, without a folder that all of them reach: {', '.join(self.others)}")])
            return None
        box.mkdir(exist_ok=True)
        _clear(box)
        write_text(box / f"{self.id}.json", json.dumps(self._asks, indent=1), safe=False)
        self._add("", [(_now(), "INFO", f"Also asked: {', '.join(self.others)}")])
        return box

    def _silent(self) -> list[str]:
        said = {n for a in self.answers.values() for n in a.get("setups") or ()}
        return [n for n in self.others if n not in said]

    def _own(self) -> None:
        new = self.own.lines[self._own_lines:]
        self._own_lines += len(new)
        self._add("", new)

    def _listen(self, box: Path) -> None:
        try:
            files = [e.name for e in os.scandir(box) if e.name.startswith(f"{self.id}.") and e.name.endswith(".answer")]
        except OSError:
            return  # it is asked again
        for file in sorted(files):
            told = _read(box / file)
            if not told:
                continue
            name = str(told.get("name") or file)
            lines, count = _lines(told.get("lines")), int(told.get("count") or 0)
            new = count - self._shown.get(name, 0)
            self.answers[name] = told
            if new > 0:
                self._add(name, lines[-new:])
                self._shown[name] = count

    def _add(self, name: str, lines) -> None:
        for when, level, text in lines:
            self.lines.append((when, level, f"{name}: {text}" if name else text))

    def _sum(self, silent) -> tuple[str, str]:
        results = [("This computer", self.own.result), *((n, tuple(a.get("result") or ("warning", "stopped"))) for n, a in self.answers.items())]
        words = [f"{name}: {said}" for name, (_, said) in results]
        if silent:
            words.append(f"No answer from {', '.join(silent)} yet")
        kinds = [kind for _, (kind, _) in results] + ["warning"] * bool(silent) + ["error"] * bool(self._untold)
        return next((k for k in ("error", "warning", "ok") if k in kinds), "idle"), ". ".join(words)


class Listener:
    """Does what another computer of the setup has asked for. The window calls look() every few seconds."""

    def __init__(self):
        self.job: Job | None = None  # the last one that was asked for
        self.asked_by = ""
        self._thread: threading.Thread | None = None

    def busy(self) -> bool:
        return self.job is not None and not self.job.over

    def look(self, cfgs) -> None:
        """Returns at once: the file server is asked in a thread, and never by two."""
        if self._thread is not None and self._thread.is_alive() or helpers.recording():
            return
        self._thread = threading.Thread(target=self._look, args=(list(cfgs),), name="backup asked for", daemon=True)
        self._thread.start()

    def _look(self, cfgs) -> None:
        name = streams.rig_name(cfgs[0]) if cfgs else ""
        if not name or cfgs[0].get("_simulate"):  # simulated recordings do not belong into the backup unasked
            return
        try:
            box = _box(cfgs)
            asked = [] if box is None else sorted((e.name for e in os.scandir(box) if e.name.endswith(".json")
                                                   and time.time() - e.stat().st_mtime < KEEP_DAYS * 86400))
        except (OSError, ValueError):
            return  # nobody has asked yet, or the server is away
        for file in asked:
            answer = box / f"{file.removesuffix('.json')}.{_plain(name)}.answer"
            if _read(answer).get("over") or (box / file).with_suffix(".stop").exists():
                continue
            asks = _read(box / file)
            if self._for_me(asks, cfgs):
                self._do(asks, cfgs, name, answer, (box / file).with_suffix(".stop"))

    def _for_me(self, asks: dict, cfgs) -> bool:
        own, to, by = {streams.setup_of(c) for c in cfgs}, asks.get("to"), asks.get("from")
        if asks.get("what") not in ("backup", "check") or not isinstance(to, list) or not isinstance(by, list) or own & set(by):
            return False
        return bool(own & set(to) or set(by) & set(streams.linked(cfgs)))  # a link that was chosen in a window is known only here

    def _do(self, asks: dict, cfgs, name: str, answer: Path, stop: Path) -> None:
        try:
            stacks = asks.get("stacks")
            choice = Choice(None if asks.get("since") is None else float(asks["since"]),
                            None if stacks is None else [range(int(a), int(b) + 1) for a, b in stacks])
            by = str(asks.get("by") or "pyris")
            if by not in WAYS:
                raise ValueError(f"{by} is not known here. Is this pyRIS older than the other one?")
            job = make(by, asks["what"], cfgs, choice, bool(asks.get("whole", True)), bool(asks.get("combined")), linked=True)
        except (TypeError, ValueError) as error:
            self._tell(answer, name, cfgs, None, ("error", f"This cannot be done here: {error}"))
            return
        self.asked_by = f"{', '.join(map(str, asks['from']))} ({asks.get('computer')})"
        self.job = job.start()
        waited = False
        while not job.over:
            time.sleep(TELL_S)
            if helpers.recording():
                if not waited and job.waiting:  # once, then nothing until the recording has ended
                    waited = self._tell(answer, name, cfgs, job)
                continue
            waited = False
            if stop.exists():
                job.stop()
            self._tell(answer, name, cfgs, job)
        while not self._tell(answer, name, cfgs, job):  # that it is over has to arrive
            time.sleep(5)
            while helpers.recording():
                time.sleep(TELL_S)
            if stop.exists():
                return

    def _tell(self, answer: Path, name: str, cfgs, job: Job | None, result=("", "")) -> bool:
        over = job is None or job.over  # asked first: then all lines are there
        why = [(_now(), "ERROR", result[1])] if job is None and result[1] else []  # it has to be seen in the log over there too
        lines = why if job is None else list(job.lines)
        told = {"name": name, "computer": socket.gethostname(), "setups": sorted({streams.setup_of(c) for c in cfgs} - {""}),
                "over": over, "result": list(job.result if job is not None else result), "part": 0 if job is None else job.part,
                "waiting": job is not None and job.waiting, "count": len(lines), "lines": lines[-LINES:],
                "problems": why if job is None else job.problems[-LINES:]}
        try:
            write_text(answer, json.dumps(told), safe=False)
            return True
        except OSError:
            return False
