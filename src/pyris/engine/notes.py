"""Who has recorded what under a stack ID: one small file from each program when it begins a recording, and one when its files are closed.

  <folder>/350/350012/<setup>_<kind>_in.json     which program, on which computer, and which others the setup expects
  <folder>/350/350012/<setup>_<kind>_out.json    the same, its files with their sizes and checksums, and problems

The folder is the same for all setups (notes_folder in rigs/lab.yaml), so that somebody who puts the files of several computers together, see
combine.py, knows what there has to be. Without a second file the program has not finished: it was killed, or it is still at work.

    notes = Notes("imaging", say)
    notes.sign_in(cfg, 350012, base, test=False)
    notes.sign_out(cfg, 350012, base, folders, problems, test=False)

Both return at once. A thread does the rest: it keeps each note on this computer until it is in the folder, however long the file server is away. Files
are read for their checksums only while nothing is recorded on this computer. Nothing here changes a file of a recording.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import socket
import threading
import time
from collections import deque
from pathlib import Path

from . import checksums, helpers, nwb
from .config import REPO_ROOT, private_file, read_yaml, resolve_path, rig_name
from .endings import format_of
from .linked import from_outside
from .savefile import write_bytes, write_text
from .server import help_for
from .stackid import PER_FOLDER
from .users import LAB_FILE

LOCAL = REPO_ROOT / "data" / "recording_notes"  # waiting/: not in the folder yet. test/: of stack IDs that are not the lab's
# Which files of a recording are whose. Two programs can write a list of pulses: if both save into the same folder, both name it
MINE = {"imaging": r"_[^_.]+\.(wid|wii|bin|ini|h5|nwb)|(_[^_.]+)_\d+\.nwb|\.tif|_acq\.json|(_[^_.]+)?_frame(s|log)\.csv|_ref_.+\.png|_rois\.json|_e?stim\.csv|_opto\.yaml"
                   r"|_galvo_calibration\.yaml",
        "auxiliary": r"\.lvd|\.ach|_photometry\.csv|_e?stim\.csv|_opto\.yaml"}
EXPECTED = {"auxrec": "auxiliary", "ephys": "ephys", "behaviour": "camera"}  # the entries in rig.yaml for the setups that belong to this one


def shared_folder() -> tuple[Path | None, bool]:
    """(the folder that all setups share, whether it is only a dummy), as for the users (users.py). None: none is entered."""
    text = str({**read_yaml(LAB_FILE), **read_yaml(private_file(LAB_FILE))}.get("notes_folder") or "").strip()
    if not text:
        return None, False
    path = Path(text)
    return (path, False) if path.is_absolute() else (REPO_ROOT / path, True)


def _beside_numbers(cfg: dict) -> str:
    """For a setup that was made in the start window, and as long as no folder is entered: beside the file with the running stack ID, which all its computers
    share (shared.py). So its Main knows what the Listeners have recorded."""
    name = str(cfg.get("current_stack_id_file") or "")
    return str(resolve_path(cfg, name).with_name("recording_notes")) if name and (cfg.get("rig") or {}).get("made_in_pyris") else ""


def folder_of(top, number: int) -> Path:
    """Where the notes about a stack ID are."""
    return Path(top) / str(number // PER_FOLDER) / str(number)


def read(top, number: int) -> list[dict]:
    """All notes about a stack ID, one for each program: both of it in one, with "finished". A file that cannot be understood raises ValueError."""
    folder, out = folder_of(top, number), {}
    if not folder.is_dir():
        return []
    for path in sorted(folder.glob("*_*.json")):  # ..._in.json comes before ..._out.json
        source, _, which = path.stem.rpartition("_")
        try:
            note = json.loads(path.read_text(encoding="utf-8"))
            if which in ("in", "out"):
                out[source] = {**out.get(source, {}), **note, "finished": which == "out"}
        except (ValueError, TypeError) as error:
            raise ValueError(f"{path} cannot be understood: {error}") from None
    return list(out.values())


def are_tests(engine) -> bool:
    """Whether the stack IDs that a listener gets are not the lab's: those of the program around it, otherwise it has simulated devices itself."""
    around = getattr(getattr(engine, "host", None), "engine", None)
    return bool(getattr(around, "test_numbers", engine.simulated))


class _Later(Exception):
    """Something is recorded."""


class Notes:
    AGAIN_S, LOOK_S = 60.0, 1.0  # how often the file server is tried again; how often it is asked whether the recording is over
    NUMBER_S = 60.0  # a listener gets the stack ID a moment after the recording has begun

    def __init__(self, kind: str, say=lambda text, level="INFO": None, rests=helpers.recording):
        """kind: imaging, auxiliary, ephys, camera. rests: something is recorded, so no file is read."""
        self.kind, self.say, self.rests, self.local = kind, say, rests, LOCAL
        self._new: deque[dict] = deque()
        self._lock, self._wake, self._thread = threading.Lock(), threading.Event(), None
        self._told = False  # that the folder cannot be reached
        self._told_disk = False  # that the disk of this computer takes no note
        nwb.go_on(say)  # with what was left when pyRIS was closed

    # ------------------------------------------------------------------ for the engines
    def sign_in(self, cfg: dict, number, base: str, test: bool, **about) -> None:
        """number: the stack ID, or an object with done and number (follow.py) that will know it. test: it is not one of the lab's. about: more for the note."""
        others = [{"kind": kind, "setup": name} for key, kind in EXPECTED.items() for name in (cfg.get(key) or {})] if self.kind == "imaging" else []
        self._add(cfg, number, base, test, "in", {"signed_in": _now(), "expects": others, **about})

    def sign_out(self, cfg: dict, number, base: str, folders, problems, test: bool, mine: str = "", **about) -> None:
        """All files are closed. mine: how their names go on after the name of the recording. Empty: as usual for this kind."""
        self._add(cfg, number, base, test, "out", {"signed_out": _now(), "problems": list(problems), **about},
                  {"folders": [str(f) for f in dict.fromkeys(folders)], "mine": mine or MINE[self.kind]})

    def _add(self, *args) -> None:
        """Never raises: the recording does not depend on it."""
        try:
            self._put(*args)
        except Exception as error:
            self.say(f"There is no note about this recording: {type(error).__name__}: {error}", "WARN")

    def _put(self, cfg, number, base, test, which, about, files=None) -> None:
        source = re.sub(r"[^\w-]+", "-", f"{rig_name(cfg)}_{self.kind}")
        self._new.append({"number": number, "base": base, "test": bool(test), "which": which, "source": source, "files": files, "since": time.monotonic(),
                          "beside": _beside_numbers(cfg), "nwb": which == "out" and nwb.makes(cfg), "checksum": checksums.chosen(cfg),
                          "note": {"recording": base, "setup": rig_name(cfg), "kind": self.kind, "computer": socket.gethostname().lower(), **about}})
        with self._lock:
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="notes about recordings", daemon=True)
                self._thread.start()
        self._wake.set()

    @property
    def waiting(self) -> bool:
        """Something is not in the folder yet."""
        return self._thread is not None

    # ------------------------------------------------------------------ thread
    def _run(self) -> None:
        while True:
            self._wake.clear()
            try:
                pause = self._work()
            except Exception as error:  # a full disk, for instance: the recordings do not depend on it
                self.say(f"The notes about recordings could not be written: {type(error).__name__}: {error}", "WARN")
                pause = self.AGAIN_S
            with self._lock:
                if pause is None and not self._new:
                    self._thread = None
                    return
            self._wake.wait(pause or 0)

    def _work(self) -> float | None:
        """Does what can be done now. Returns how long to wait before the next try, None: all is done."""
        pauses = []
        for _ in range(len(self._new)):  # first all of it onto the disk of this computer
            job = self._new.popleft()
            look = job["number"]
            if hasattr(look, "done"):
                if not look.done.is_set() and time.monotonic() - job["since"] < self.NUMBER_S:
                    self._new.append(job)
                    pauses.append(self.LOOK_S)
                    continue
                job["number"] = look.number
            if job["number"] is None:  # it has no stack ID, so it belongs to nothing
                continue
            job["note"]["stack_id"] = job["number"]
            try:
                write_text(self._waiting(job), json.dumps({k: v for k, v in job.items() if k != "since"}, indent=1))
            except OSError as error:  # a full disk, for instance: the note is kept, and the others are sent
                self._new.append(job)
                pauses.append(self.AGAIN_S)
                if not self._told_disk:
                    self._told_disk = True
                    self.say(f"The notes about recordings could not be written. They are tried again: {type(error).__name__}: {error}", "WARN")
                continue
            self._told_disk = False
            if job["nwb"]:
                nwb.ask(job["number"], job["base"], job["files"]["folders"], self._top(job), job["test"], self.say, job["checksum"])
        folder, no_number = self.local / "waiting", len(pauses)
        for path in sorted(folder.glob("*.json"), key=lambda p: p.name) if folder.is_dir() else ():
            if len(self._new) > no_number:  # a recording has just begun
                return 0
            try:
                text = path.read_text(encoding="utf-8")
            except FileNotFoundError:  # another window of this kind on this computer has just sent it
                continue
            except ValueError:
                text = ""
            try:
                job = json.loads(text)
                top = self._top(job)
            except (ValueError, KeyError):
                path.replace(path.with_suffix(".damaged"))
                continue
            if job["note"].get("kind") != self.kind:  # another program on this computer sends it
                continue
            if top is None:
                path.unlink(missing_ok=True)
                continue
            if job["files"] is not None:
                try:
                    job["note"]["files"] = self._files(job["base"], **job["files"], checksum=checksums.known(job.get("checksum")))
                except _Later:
                    pauses.append(self.LOOK_S)
                    continue
                job["files"] = None
                write_text(path, json.dumps(job, indent=1))
            try:
                if not top.is_dir():  # never made here: the file server is away, or the folder is another one
                    raise FileNotFoundError(f"there is no folder {top}")
                write_bytes(folder_of(top, job["number"]) / f"{job['source']}_{job['which']}.json", json.dumps(job["note"], indent=1).encode())
            except OSError as error:
                if not self._told:
                    self._told = True
                    self.say(f"The folder for the notes about recordings cannot be reached. They wait on this computer: {error}{help_for(top)}", "WARN")
                return self.AGAIN_S
            self._told = False
            path.unlink(missing_ok=True)
        return min(pauses, default=None)

    def _waiting(self, job) -> Path:
        path = self.local / "waiting" / f"{job['number']}_{job['source']}_{job['which']}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def _top(self, job: dict) -> Path | None:
        if job["test"]:
            top, own = self.local / "test", True
        else:
            top, own = shared_folder()
            if own and job.get("beside"):
                top = Path(job["beside"])
        if top is not None and own:
            top.mkdir(parents=True, exist_ok=True)
        return top

    def _files(self, base: str, folders, mine: str, checksum: str) -> list[dict]:
        def between():
            if self.rests():
                raise _Later
        between()
        ours, out = re.compile(re.escape(base) + f"(?:{mine})", re.IGNORECASE), []
        for folder in map(Path, folders):
            try:
                there = {e.name for e in os.scandir(folder)}
                names = sorted(n for n in there if n.startswith(base) and (ours.fullmatch(n) or ours.fullmatch(os.path.splitext(n)[0] + format_of(folder / n, there))))
            except OSError:
                continue
            outside = from_outside(folder) if names else ""
            for path in (folder / n for n in names):
                about = {"name": path.name, "folder": str(folder), "network": outside}
                try:
                    before = path.stat()
                    about.update(bytes=before.st_size, modified=before.st_mtime, **checksums.all_of(path, checksums.kinds_of(checksum), between))
                    after = path.stat()
                    if (after.st_size, after.st_mtime) != (before.st_size, before.st_mtime):
                        raise _Later  # something is still written
                except FileNotFoundError:  # compressed meanwhile, and the raw file deleted
                    continue
                except OSError as error:
                    about["error"] = str(error)
                out.append(about)
        return out


def _now() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="milliseconds")
