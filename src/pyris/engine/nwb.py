"""One NWB file for each recording, made by itself: <save folder>/S1-T350001.nwb, for the setups that have `nwb` in their settings. Those made in the start
window have it.

The recording knows nothing of this: every program writes its raw files as always, because a file that grows for minutes while a program can be killed has
to be readable at any moment, and an HDF5 file is not. Afterwards a process of its own with low priority puts them together (combine.py), compares the
result with them byte for byte, and only then gives it its name. It stops as long as anything is recorded on this computer. The raw files stay.

    ask(350001, base, folders, notes, test=False, say=say)    a program has closed all files of a recording. Returns at once

What is still to be made is in data/nwb, one small file for each recording. So nothing is forgotten when pyRIS is closed or killed: it goes on at the next
start. The program that has the images asks, for all pages of its window and for the Listeners. If something of the recording arrives later, from another
computer for instance, the file is made again with it.
"""

from __future__ import annotations

import json
import multiprocessing as mp
import os
import queue
import shutil
import socket
import threading
import time
from pathlib import Path

from . import checksums, helpers
from .alone import alive
from .config import REPO_ROOT, around_part, beside
from .savefile import write_text

WAITING = REPO_ROOT / "data" / "nwb"  # what is to be made
ENDING = ".nwb"
LOOK_S, QUIET_S = 2.0, 5.0  # how often it is asked what can be made; so long nobody has written anything of the recording
OTHERS_S = 600.0  # so long the others may take to close their files, before one is made without them
LATE_S, AGAIN_S = 86400.0, 600.0  # so long, and so often, it is looked whether something of them has come
UNFINISHED = (".partial", ".done", ".tmp", ".part")


def can(cfg: dict) -> bool:
    """This program can make the files for its setup. A page in the window of another one does not, nor a Listener: it is done where the images are."""
    path = Path(cfg["_path"]) if cfg.get("_path") else None
    page = path is not None and around_part(path) is not None and beside(path) is None
    return "nwb" in cfg and not page and not (cfg.get("rig") or {}).get("machine")


def makes(cfg: dict) -> bool:
    return can(cfg) and bool(cfg["nwb"])


def ask(number: int, base: str, folders, notes, test: bool, say, checksum: str = checksums.USUAL) -> None:
    """All files of a recording are closed. notes: the folder with what the programs say about it (notes.py), or None.
    checksum: its kind (checksums.py)."""
    name = f"{'test_' if test else ''}{base}.json"
    WAITING.mkdir(parents=True, exist_ok=True)
    write_text(WAITING / name, json.dumps({"number": number, "base": base, "folders": [str(f) for f in dict.fromkeys(folders)], "since": time.time(),
                                           "notes": str(notes) if notes else "", "checksum": checksum}, indent=1))
    go_on(say)


def waiting() -> list[Path]:
    """What is to be made, the oldest first."""
    try:
        return sorted(WAITING.glob("*.json"), key=lambda p: (p.stat().st_mtime, p.name))
    except OSError:
        return []


# ------------------------------------------------------------------ in the program
_lock = threading.Lock()
_maker: _Maker | None = None


def go_on(say) -> None:
    """With what is still to be made. Returns at once."""
    global _maker
    with _lock:
        if _maker is None or not _maker.is_alive() or _maker.folder != WAITING:  # the last: in the tests
            if not waiting():
                return
            _maker = _Maker(say)
            _maker.start()
        _maker.say = say


class _Maker(threading.Thread):
    """Looks what can be made, and starts the process that does it. Ends when there is nothing left."""

    def __init__(self, say):
        super().__init__(name="NWB files", daemon=True)
        self.say, self.folder = say, WAITING
        self._seen: dict[str, tuple] = {}  # request: (its files, since when they have been like that)
        self._failed: dict[str, tuple] = {}  # request: the files of which none could be made. At the next start it is tried again
        self._looked: dict[str, float] = {}

    def run(self) -> None:
        global _maker
        while True:
            try:
                left = self._look()
            except Exception as error:  # a full disk, for instance: the recordings do not depend on it
                self.say(f"The NWB files cannot be made now: {type(error).__name__}: {error}", "WARN")
                left = 1
                time.sleep(60)
            with _lock:
                if self.folder != WAITING or not left and not waiting():
                    _maker = None if _maker is self else _maker
                    return
            time.sleep(LOOK_S)

    def _look(self) -> int:
        left = waiting()
        for path in left:
            if helpers.recording() or WAITING != self.folder:
                break
            if (request := _read(path)) and self._ready(path, request):
                self._make(path, request)
        return len(left)

    def _ready(self, path: Path, r: dict) -> bool:
        now, key = time.time(), path.name
        if "made" in r and now - self._looked.get(key, 0.0) < AGAIN_S:
            return False
        self._looked[key] = now
        files = files_now(r)
        if files == r.get("made") or not files:
            if now - r["since"] > LATE_S:
                path.unlink(missing_ok=True)
            return False
        if files == self._failed.get(key):
            return False
        before = self._seen.get(key)
        if before is None or before[0] != files:
            self._seen[key] = files, now
            if "made" in r:  # not only after AGAIN_S
                self._looked.pop(key)
            return False
        return now - before[1] >= QUIET_S and not any(name.endswith(UNFINISHED) for name, *_ in files) \
            and (now - r["since"] > OTHERS_S or not unfinished(r))

    def _make(self, path: Path, r: dict) -> None:
        context, name = mp.get_context("spawn"), r["base"] + ENDING
        says = context.Queue()
        process = context.Process(target=_work, args=(str(path), says), name="NWB file", daemon=True)
        process.start()
        done = None
        while done is None and (process.is_alive() or not says.empty()):
            try:
                kind, text = says.get(timeout=0.5)
            except (queue.Empty, OSError, EOFError):
                continue
            if kind == "log":
                self.say(text)
            else:
                done = kind, text
        process.join(10)
        kind, text = done or ("failed", "its process has ended before")
        if kind == "busy":  # another pyRIS on this computer makes one
            return
        if kind == "failed":
            self._failed[path.name] = self._seen[path.name][0]
            self.say(f"{name} was not made: {text} The raw files are as they were.", "WARN")
        else:
            self.say(text)


# ------------------------------------------------------------------ what there is of a recording
def _read(path: Path) -> dict | None:
    try:
        r = json.loads(path.read_text(encoding="utf-8"))
        return r if r["base"] and isinstance(r["folders"], list) and r["since"] and r["number"] is not None else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _notes_of(r: dict) -> list[dict]:
    from .notes import read
    try:
        return read(r["notes"], r["number"]) if r.get("notes") else []
    except (OSError, ValueError):
        return []


def unfinished(r: dict) -> bool:
    """One of the programs that belong to it still has files open, or has not said anything yet."""
    noted = _notes_of(r)
    there = {n.get("kind") for n in noted}
    return any(not n.get("finished") for n in noted) or any(e.get("kind") not in there for n in noted for e in n.get("expects") or ())


def folders_of(r: dict) -> list[Path]:
    """Where files of it are: those of the program that asked, and those that the others have noted, as this computer reaches them."""
    here, out = socket.gethostname().lower(), [Path(f) for f in r["folders"]]
    for n in _notes_of(r):
        for f in n.get("files") or ():
            if place := f.get("folder") if n.get("computer") == here else f.get("network"):
                out.append(Path(place))
    return [f for f in dict.fromkeys(out) if f.is_dir()]


def files_now(r: dict) -> list[list]:
    """[name, bytes, time] of all its files."""
    from .combine import _is_combined
    from .recorded import files_of
    out = []
    for p in files_of(r["base"], folders_of(r)):
        if not _is_combined(r["base"], p.name):
            try:
                about = p.stat()
            except OSError:
                continue
            out.append([p.name, about.st_size, about.st_mtime])
    return sorted(out)


# ------------------------------------------------------------------ checked by hand, and without the separate files
class Check:
    """Compares a file with its originals once more, and with the separate files beside it, in a process of its own that stops while something is recorded."""

    def __init__(self, file, choice: str, copy=None):
        """copy: of this file, in a backup. It is compared too."""
        self.file, self.compared, self.total, self.problem, self.done = Path(file), [], 0, "", False
        self.copy, self.copy_right = Path(copy) if copy else None, False
        self._was = self._state()
        context = mp.get_context("spawn")
        self._says = context.Queue()
        self._process = context.Process(target=_check, args=(str(file), choice, str(copy or ""), self._says), name="check of an NWB file", daemon=True)
        self._process.start()

    def _state(self) -> list:
        return [(s.st_size, s.st_mtime_ns) for s in (p.stat() for p in (self.file, self.copy) if p is not None)]

    def same_file(self) -> bool:
        """The file and its copy are still those that were checked."""
        try:
            return self._state() == self._was
        except OSError:
            return False

    def look(self) -> list:
        """What was compared since the last look."""
        alive_before, new = self._process.is_alive(), []
        while not self.done:
            try:
                kind, what = self._says.get(timeout=0.01)
            except (queue.Empty, OSError, EOFError):
                break
            if kind == "total":
                self.total = what
            elif kind == "compared":
                new.append(what)
            elif kind == "copy":
                self.copy_right = what
            else:
                self.problem, self.done = what, True
        if not self.done and not alive_before and not new:
            self.problem, self.done = "The check has ended before it was complete.", True
        self.compared += new
        return new

    @property
    def right(self) -> bool:
        return self.done and not self.problem and bool(self.compared) and all(c.right for c in self.compared)

    def stop(self) -> None:
        if self._process.is_alive():
            self._process.kill()
        self._process.join(5)
        self._says.close()


def _check(file: str, choice: str, copy: str, says) -> None:
    from . import combine
    from .compression import _set_low_priority
    _set_low_priority()
    try:
        says.put(("total", combine.how_many(file)))
        lines = []
        for c in combine.examine(file, choice, apart=True):
            lines.append(c)
            says.put(("compared", c))
        if copy:
            kinds = checksums.kinds_of(choice)
            sums = checksums.all_of(file, kinds, combine.wait)
            its = checksums.all_of(copy, kinds, combine.wait)
            same = its == sums
            lines += [f"{'same' if same else 'DIFFERENT'}  {what}  " + "  ".join(f"{checksums.KINDS[k]} {v}" for k, v in s.items())
                      for what, s in ((Path(file).name, sums), (f"backup {copy}", its))]
            says.put(("copy", same))
        combine.write_log(file, ["Checked again", *lines])
        says.put(("done", ""))
    except Exception as error:
        says.put(("done", f"{type(error).__name__}: {error}"))


def separate(check: Check) -> list:
    """The files beside a checked file that are in it as well, byte for byte. Not the _acq.json: it says whose recording it is, and is small."""
    return [c for c in check.compared if c.apart is not None and c.right and not c.name.endswith("_acq.json")]


def why_not_without(check: Check, cfg: dict) -> str:
    """Why the separate files have to stay, or an empty text."""
    import h5py

    from .combine import OURS
    if not cfg.get("nwb"):
        return "This setup keeps its separate files."
    if check.file.suffix.lower() != ENDING or not check.right:
        return "Only after a check in which everything was the same."
    try:
        with h5py.File(check.file, "r") as f:
            complete = bool(f[OURS].attrs.get("complete"))
    except (OSError, KeyError) as error:
        return f"{check.file.name} cannot be read: {error}"
    if not complete or any(p.name.removeprefix("test_") == f"{check.file.stem}.json" for p in waiting()):
        return "Files of another program are still missing in it, or nobody knows whether they are."
    if not separate(check):
        return "There are no separate files beside it."
    if check.copy is None:
        return "Choose the backup of this file first, then check again."
    if same_drive(check.file, check.copy):
        return "The backup has to be on another drive."
    return "" if check.copy_right else "The backup is not the same as this file."


def same_drive(a: Path, b: Path) -> bool:
    try:
        return a.stat().st_dev == b.stat().st_dev
    except OSError:
        return True


def delete_separate(check: Check, cfg: dict) -> tuple[list[str], list[str]]:
    """Deletes what `separate` says: (names, problems). A file that has changed since the check stays, and all stay if the NWB file has,
    or if there is no backup of it on another drive that was compared with it."""
    from .combine import write_log
    if why := why_not_without(check, cfg):
        return [], [why]
    if not check.same_file():
        return [], [f"{check.file.name} or its backup has changed since the check."]
    with open(check.file, "r+b") as f:  # it is on the disk before anything goes
        os.fsync(f.fileno())
    gone, problems = [], []
    for c in separate(check):
        try:
            s = c.apart.stat()
            if (s.st_size, s.st_mtime_ns) != c.apart_was:
                problems.append(f"{c.name} has changed since the check, and stays.")
                continue
            c.apart.unlink()
            gone.append(c.name)
        except OSError as error:
            problems.append(f"{c.name} stays: {error}")
    try:
        write_log(check.file, ["Separate files deleted by the user after this check", *gone, *problems])
    except OSError as error:
        problems.append(f"The log could not be saved: {error}")
    return gone, problems


# ------------------------------------------------------------------ in its own process
def _work(request: str, says) -> None:
    from .compression import _set_low_priority
    _set_low_priority()
    path = Path(request)
    try:
        if not _alone(path.with_name("busy")):
            says.put(("busy", ""))
            return
        try:
            says.put(("made", make(path, lambda text: says.put(("log", text)))))
        finally:
            path.with_name("busy").unlink(missing_ok=True)
    except Exception as error:
        text = str(error) or type(error).__name__
        says.put(("failed", text if text.endswith(".") else f"{text}."))


def _alone(mark: Path) -> bool:
    """One at a time on a computer."""
    for _ in range(2):
        try:
            with open(mark, "x", encoding="ascii") as f:
                f.write(str(os.getpid()))
            return True
        except FileExistsError:
            try:
                other = mark.read_text(encoding="ascii")
                if other.isdecimal() and alive(int(other)) or not other and time.time() - mark.stat().st_mtime < 5:
                    return False
                mark.unlink()  # it was killed
            except OSError:
                return False
    return False


def make(path: Path, say=print) -> str:
    """The file for this request. Returns what can be told about it."""
    import h5py

    from .combine import OURS, TEMP, combine
    from .nwbmovie import beside as unfinished, recover, written_elsewhere
    r, began = _read(path), time.time()
    for movie in [f / name for f in folders_of(r) for name, *_ in files_now(r) if (f / name).is_file() and unfinished(f / name).exists()]:
        if computer := written_elsewhere(movie):
            raise RuntimeError(f"{computer} still records into {movie.name}, or was switched off meanwhile.")
        recover(movie)  # its program was killed while it recorded
    files, folders = files_now(r), folders_of(r)
    if not folders:
        raise RuntimeError(f"none of the folders with {r['base']} can be reached")
    out, base = folders[0], r["base"]
    for left in out.glob(f"{TEMP}{base}-*"):  # of a process that was killed
        shutil.rmtree(left, ignore_errors=True)
    say(f"{base}{ENDING} is being made")
    made = combine(base, folders, out, _notes_of(r), again=(out / f"{base}{ENDING}").exists(), say=lambda text: None, images=True, ending=ENDING,
                   checksum=checksums.known(r.get("checksum")), log=lambda line: say(f"  {line}"))
    with h5py.File(made, "r") as f:
        about = json.loads(f[f"{OURS}/about"][()])
    if about["missing"]:  # it is made again when something of it comes
        write_text(path, json.dumps({**r, "made": files}, indent=1))
    else:
        path.unlink(missing_ok=True)
    text = f"{made.name} is made and holds the same as the raw files ({made.stat().st_size / 1e6:.0f} MB, {time.time() - began:.0f} s)"
    return text + (f". Not in it yet: {'; '.join(about['missing'])}" if about["missing"] else "")
