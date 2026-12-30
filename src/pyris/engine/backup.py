"""Backup of recordings by pyRIS alone, and the check of it, after primary_backup and check_backup of the lab's MATLAB code. No Qt.

The usual way is Calliopy with the ExpLog (calliopy_backup.py). This is for who has only pyRIS.

  <backup folder>/<user>/<mouse>/S1-T350012_ch525.wid     all files of a recording beside each other, those of other computers too

    job = Job("backup", [cfg], Choice(since=...))   or "check". start(); lines, part, waiting and over say how far it is; stop()

- It is a thread of its own. While something is recorded on this computer, in any pyRIS, it neither reads nor writes.
- The recordings are only read. A file is copied under another name (.part) and compared with the original before it gets its own.
- Nothing in the backup is written over or deleted. A file of the same name with something else in it is reported.
- Only a combined file (S1-T350012.h5 or .nwb) is made again when more of the recording arrives, so there the newer one takes the place of the
  older one, but never a smaller one. A .nwb is always copied: the separate files may be deleted on this computer once it was checked, and then it is the only
  copy here. A .h5 is not in use yet: COMBINED_IN_USE.

The MATLAB code looked up user and animal in the experiment database. Here the file of the stack ID says them, which all computers can read
(stackid.py), else the files of the recording. Whether data should have been deleted is not checked: only that database knows it.
A mouse that the backup has under another user stays there: Job._owners.
The files that other computers have of the same recordings: backup_links.py.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import checksums, endings, helpers, journal, streams, users
from .config import REPO_ROOT, private_file, read_yaml, resolve_path
from .data_paths import own_folders
from .files import subject_of
from .savefile import replace, write_bytes
from .server import help_for
from .stackid import PER_FOLDER, in_time

OWN_STORAGE = REPO_ROOT / "data" / "backup_storage.json"  # {storage_path}: chosen when a backup was started
NO_STORAGE = "No storage path is entered (storage_path in lab.yaml of Lab-Config)"
COMBINED = (".h5", ".nwb")
CHECK_LOG = "_check.log"  # of a .nwb. It grows with each check
COMBINED_IN_USE = False  # one .h5 for everything with the same stack ID. The window shows the choice, but locked, until that format is in use
NO_USER, NO_MOUSE = "no_user", "no_mouse_ID"
BOX = ".pyris_backup"  # in the first backup folder: see backup_links.py. No user can have this name (_folder_name)
UNFINISHED = (".part", ".partial", ".tmp")
CHUNK = 4 << 20
SAMPLE = 64 << 10  # of the beginning, the middle and the end
BIN_PER_LVD = 5  # an .lvd file is much smaller than the images of the same recording. In the MATLAB code too
SAME_TIME_S = 2.0  # some file servers keep the time of a file only to 2 s


class Stopped(Exception):
    pass


# ------------------------------------------------------------------ where to, and what
def lab_settings() -> dict:
    """What holds for all setups: rigs/lab.yaml, and over it the file of the same name in the lab's private settings (Lab-Config)."""
    return {**read_yaml(users.LAB_FILE), **read_yaml(private_file(users.LAB_FILE))}


def folders() -> list[Path]:
    """Where recordings are copied to: storage_path of Lab-Config, one or several, else what was chosen on this computer. Empty: nothing can be copied."""
    text = lab_settings().get("storage_path") or _json(OWN_STORAGE).get("storage_path") or []
    paths = [Path(str(t).strip()) for t in ([text] if isinstance(text, str) else text) if str(t or "").strip()]
    if wrong := [str(p) for p in paths if not p.is_absolute()]:
        raise ValueError(f"storage_path has to be a whole path, not {wrong[0]}")
    return paths


def choose_storage(folder, cfgs) -> None:
    """For this computer, as long as Lab-Config has no storage_path. ValueError: it cannot be used."""
    folder = Path(str(folder).strip())
    if not folder.is_absolute() or not in_time(folder.is_dir, what=f"The folder {folder}"):
        raise ValueError(f"This folder cannot be reached: {folder}")
    for save, _ in (place for cfg in cfgs for place in own_folders(cfg)):
        if folder.resolve().is_relative_to(Path(save).resolve()):
            raise ValueError(f"The recordings are saved in this folder: {save}. Choose one on another drive or on a server")
    OWN_STORAGE.parent.mkdir(parents=True, exist_ok=True)
    write_bytes(OWN_STORAGE, json.dumps({"storage_path": str(folder)}).encode())


def stack_ids(text: str) -> list[range]:
    """'350012, 350020-350031' (350020:350031 as in MATLAB is understood too)."""
    out = []
    for word in re.split(r"[,;\s]+", re.sub(r"\s*[-:–]\s*(?=\d)", "-", text.strip())):
        if not word:
            continue
        m = re.fullmatch(r"(\d{1,9})(?:-(\d{1,9}))?", word)
        if not m or m[2] and int(m[2]) < int(m[1]):
            raise ValueError(f"{word} is no stack ID. Enter for example 350012, 350020-350031")
        out.append(range(int(m[1]), int(m[2] or m[1]) + 1))
    if not out:
        raise ValueError("Enter stack IDs, for example 350012, 350020-350031")
    return out


@dataclass
class Choice:
    """Which recordings: those made since then (seconds since 1970), or those with these stack IDs. Neither: all."""
    since: float | None = None
    stacks: list[range] | None = None

    def has(self, stack: int) -> bool:
        return self.stacks is None or any(stack in r for r in self.stacks)


@dataclass
class Found:
    """A recording on this computer."""
    base: str
    stack: int
    files: dict[str, os.stat_result] = field(default_factory=dict)  # path: as it was found. Without the combined file
    combined: dict[str, os.stat_result] = field(default_factory=dict)
    made: float = 0.0  # when its data were written last
    details: float = 0.0  # the same for what is beside them
    user: str = ""
    mouse: str = ""

    at: Path | None = None  # the folder of its mouse, if the backup has one already (_owners)

    @property
    def newest(self) -> float:
        return max(self.made, self.details)

    @property
    def place(self) -> Path:
        return self.at or Path(_folder_name(self.user) or NO_USER, _folder_name(self.mouse) or NO_MOUSE)


def _folder_name(text: str) -> str:
    text = re.sub(r"[^\w.\- ]+", "_", str(text or "")).strip(" .")
    return f"_{text}" if text and users.check_name(text[:40]) else text


def _name(prefix: str):
    """Of a file of a recording: 1 the recording, 2 its stack ID. With another prefix too: a laboratory may have changed it, and its older recordings must not be
    passed over. No more than 7 digits then: 8 are a date."""
    return re.compile(rf"((?:{re.escape(prefix)}(?=\d+[._])|(?=[A-Za-z0-9])[A-Za-z0-9-]{{0,29}}[A-Za-z-](?=\d{{1,7}}[._]))(\d+))(?=[._])")


def _json(path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _who(r: Found, id_folders) -> None:
    """User and mouse. First from the file of the stack ID: with it the files from all computers come to the same place."""
    said = [_json(f / str(r.stack // PER_FOLDER) / f"{r.stack}.json") for f in id_folders]
    for path in r.files:
        if path.endswith("_acq.json"):
            s = _json(path).get("session") or {}
            said.append({"experimenter": s.get("experimenter"), "mouse": subject_of(s)})
        elif path.endswith("_rois.json"):
            said.append({"mouse": _json(path).get("mouse")})
    r.user = next((str(s["experimenter"]) for s in said if s.get("experimenter")), "")
    r.mouse = next((str(s["mouse"]) for s in said if s.get("mouse")), "")


def _mice(roots) -> dict[str, dict[str, Path]]:
    """{mouse: {user: <user>/<mouse>}} of the folders that the backup has, names in small letters."""
    out: dict = {}
    for root in roots:
        for user in sorted(_entries(root), key=lambda e: e.name):
            if user.name in (NO_USER, BOX) or not user.is_dir():
                continue
            for mouse in _entries(user.path):
                if mouse.name != NO_MOUSE and mouse.is_dir():
                    out.setdefault(mouse.name.lower(), {}).setdefault(user.name.lower(), Path(user.name, mouse.name))
    return out


def _reachable(folder: Path) -> Path:
    if not folder.is_dir():
        raise RuntimeError(f"The folder with the stack IDs cannot be reached, which says of which user and subject a recording is: {folder}{help_for(folder)}")
    return folder


def _collect(cfgs, choice: Choice, look=lambda: None) -> dict[str, Found]:
    """The chosen recordings by name, without user and mouse. Only the save folders are read."""
    out: dict[str, Found] = {}
    for cfg in cfgs:
        name = _name(cfg["file_prefix"])
        for folder, holds in own_folders(cfg):
            details = holds == "details"
            inside = [e.path for e in _entries(folder) if e.name.isdecimal() and e.is_dir()] if details else ()
            for f in (folder, *inside):
                _look_in(f, name, choice, out, details, look)
    return {base: r for base, r in out.items() if choice.since is None or (r.made or r.details) >= choice.since}


def find(cfgs, choice: Choice, look=lambda: None) -> list[Found]:
    """The chosen recordings in the save folders of these programs, by stack ID. look() is called in between."""
    cfgs, ids = list(cfgs), []
    found = _collect(cfgs, choice, look)
    for cfg in cfgs:
        for key in ("stack_id_folder", "test_stack_id_folder"):
            if str(cfg.get(key) or "").strip():
                folder = resolve_path(cfg, cfg[key])
                ids.append(_reachable(folder) if key == "stack_id_folder" else folder)
        if not str(cfg.get("stack_id_folder") or "").strip():  # another program gives the numbers
            ids += [_reachable(folder) if real else folder for folder, real in streams.id_folders(cfg)]
    for r in found.values():
        look()
        _who(r, dict.fromkeys(ids))
    return sorted(found.values(), key=lambda r: r.stack)


def _entries(folder) -> list:
    try:
        return list(os.scandir(folder))
    except FileNotFoundError:
        return []  # nothing was recorded there yet


def _is_combined(name: str, base: str) -> bool:
    return name in [base + end for end in COMBINED]


def _look_in(folder, name, choice, out, details, look) -> None:
    for e in _entries(folder):
        m = name.match(e.name)
        if not m or e.name.endswith(UNFINISHED) or not choice.has(int(m[2])) or not e.is_file():
            continue
        look()
        try:
            stat = os.stat(e.path)  # not e.stat(): on Windows it may be out of date for a file that was written until just now
        except OSError:
            continue  # gone meanwhile, as a raw file that was compressed
        r = out.setdefault(m[1], Found(m[1], int(m[2])))
        (r.combined if _is_combined(e.name, m[1]) else r.files)[e.path] = stat
        if details:
            r.details = max(r.details, stat.st_mtime)
        else:
            r.made = max(r.made, stat.st_mtime)


def size_words(n: float) -> str:
    return f"{n / 1e9:,.1f} GB" if n >= 1e8 else f"{n / 1e6:,.1f} MB" if n >= 1e5 else f"{n / 1e3:,.1f} kB"


def _count(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


# ------------------------------------------------------------------ what is backed up, for the question before closing
DONE_FILE = REPO_ROOT / "data" / "backed_up.json"  # {recording: time of its newest file in its last backup, seconds since 1970}
ASK_DAYS = 7
_noting = threading.Lock()


def note_done(newest: dict[str, float]) -> None:
    """newest: {recording: time of its newest file, as it was found for the backup}. Not the time of the backup: the clock of Windows goes in steps of 16 ms,
    and that of a file server may go ahead, so a file that was copied could look newer than its backup."""
    with _noting:
        old = {b: t for b, t in _json(DONE_FILE).items() if isinstance(t, (int, float)) and time.time() - t < 10 * ASK_DAYS * 86400}
        write_bytes(DONE_FILE, json.dumps({**old, **newest}, indent=0).encode())


def not_done(cfgs) -> list[int]:
    """Stack IDs of the recordings of the last days that no backup on this computer has finished, or that were changed since. Not those of simulated devices."""
    cfgs = [c for c in cfgs if c.get("file_prefix") and not c.get("_simulate")]
    if not cfgs:
        return []
    done = _json(DONE_FILE)
    return sorted({r.stack for r in _collect(cfgs, Choice(since=time.time() - ASK_DAYS * 86400)).values() if r.newest > done.get(r.base, 0)})


# ------------------------------------------------------------------ the work
class Job:
    """what: backup or check. whole: compare all of each file, by its checksum (BLAKE2b, as in compression.py); else size, and for a check
    also the time and a sample. cfgs: settings of the programs in the window. combined: also the combined files.
    linked: other computers have files of these recordings too."""

    def __init__(self, what: str, cfgs, choice: Choice, whole: bool = True, combined: bool = False, linked: bool = False):
        if combined and not COMBINED_IN_USE:
            raise ValueError("Combined files are not in use yet.")
        self.what, self.cfgs, self.choice, self.whole, self.combined = what, list(cfgs), choice, whole, combined
        self.linked = linked
        self.lines: list[tuple[str, str, str]] = []  # time, INFO, OK, WARN or ERROR, words
        self.problems: list[tuple[str, str, str]] = []  # those with an error, without the sums at the end
        self.now = ""  # what it does
        self.waiting = False  # for the end of a recording
        self.over = False
        self.result: tuple[str, str] = ("", "")  # status kind and words, once it is over
        self.done: list[str] = []  # recordings whose files are all in the backup
        self._newest: dict[str, float] = {}  # of all that were found
        self._done = self._all = 0
        self._end = threading.Event()

    def start(self) -> Job:
        threading.Thread(target=self.run, name=self.what, daemon=True).start()
        return self

    def stop(self) -> None:
        self._end.set()

    @property
    def part(self) -> float:
        return min(1.0, self._done / self._all) if self._all else 0.0

    def run(self) -> None:
        try:
            self._wait()
            self.result = self._backup() if self.what == "backup" else self._check()
        except Stopped:
            self._say("Stopped. What was copied completely stays; the next backup goes on from there." if self.what == "backup" else "Stopped.", "WARN")
            self.result = "warning", "Stopped before the end"
        except Exception as error:
            self._problem(str(error) or type(error).__name__)
            self.result = "error", str(error) or type(error).__name__
        try:
            self._note()
        except OSError as error:
            self._say(f"It could not be noted which recordings are backed up, so pyRIS may ask for them again: {error}", "WARN")
        self.now, self.over = "", True

    def _note(self) -> None:
        if self.what == "backup" and self.done:
            note_done({b: self._newest[b] for b in self.done})

    def _say(self, text: str, level: str = "INFO") -> None:
        self.lines.append((time.strftime("%H:%M:%S"), level, text))
        journal.write("INFO" if level == "OK" else level, f"{self.what.capitalize()}: {text}")

    def _problem(self, text: str) -> None:
        self._say(text, "ERROR")
        self.problems.append(self.lines[-1])

    def _wait(self) -> None:
        """Called before each piece that is read or written. A recording comes first."""
        if helpers.recording() and not self._end.is_set():
            self.waiting = True
            self._say("Waiting: something is being recorded on this computer")
            while helpers.recording() and not self._end.wait(0.2):
                pass
            self.waiting = False
            if not self._end.is_set():
                self._say("The recording has ended, going on")
        if self._end.is_set():
            raise Stopped

    # -------------------------------------------------------------- both
    def _begin(self) -> tuple[list[Path], list[Found]]:
        self.now = "Looking for the recordings"
        self._wait()
        self._kinds = checksums.kinds_of(checksums.chosen(self.cfgs[0]) if self.cfgs else None)
        roots = folders()
        if not roots:
            raise RuntimeError(f"{NO_STORAGE}. Nothing was {'copied' if self.what == 'backup' else 'checked'}.")
        for root in roots:
            if not in_time(root.is_dir, what=f"The backup folder {root}"):  # never made here: the server may be away
                raise RuntimeError(f"The backup folder cannot be reached: {root}{help_for(root)}")
            self._say(f"Backup folder: {root}")
        found = find(self.cfgs, self.choice, self._wait)
        self._newest = {r.base: r.newest for r in found}
        self._say(f"{_count(len(found), 'recording')} on this computer, {_count(sum(len(r.files) for r in found), 'file')}, "
                  f"{size_words(sum(s.st_size for r in found for s in r.files.values()))}")
        if left := sum(not self._takes(p) for r in found for p in r.combined):
            self._say(f"{_count(left, 'combined .h5 file')} left out: that format is not in use yet", "WARN")
        self._owners(roots, found)
        for r in found:
            missing = [w for w, there in (("user", r.user or r.at), ("subject ID", r.mouse)) if not there]
            if missing:
                self._say(f"{r.base}: no {' and no '.join(missing)} was saved with it. Its folder is {r.place}", "WARN")
        return roots, found

    def _owners(self, roots, found) -> None:
        """The mouse may belong to somebody else than the user who recorded: its files go where the backup has that mouse already."""
        mice = _mice(roots) if any(r.mouse for r in found) else {}
        told = set()
        for r in found:
            own = r.place
            has = mice.get(own.name.lower(), {}) if r.mouse else {}
            if not has:
                continue
            if r.user and own.parent.name.lower() in has:
                r.at = has[own.parent.name.lower()]
            elif len(has) == 1:
                (r.at,) = has.values()
                if (own, r.at) not in told:
                    told.add((own, r.at))
                    self._say(f"{r.mouse} is a subject of {r.at.parent.name} in the backup: files recorded by {r.user or 'an unknown user'} go to {r.at.as_posix()}")
            elif own not in told:
                told.add(own)
                self._say(f"{r.mouse} is in the backup under {', '.join(p.parent.name for p in has.values())}, but not under {r.user or 'a known user'}. "
                          f"Its files go to {own.as_posix()}", "WARN")

    def _files(self, r: Found) -> list[tuple[Path, os.stat_result, bool]]:
        """(file, as it was found, is it the combined one)"""
        return [*((Path(p), s, False) for p, s in sorted(r.files.items())),
                *((Path(p), s, True) for p, s in sorted(r.combined.items()) if self._takes(p))]

    def _takes(self, combined: str) -> bool:
        return self.combined or combined.endswith(".nwb")

    def _checksum(self, path: Path) -> dict[str, str]:
        h = checksums.Several(self._kinds)
        with open(path, "rb") as f:
            while True:
                self._wait()
                data = f.read(CHUNK)
                if not data:
                    return h.sums()
                h.update(data)
                self._done += len(data)

    def _sample(self, path: Path, size: int) -> list[bytes]:
        self._wait()
        with open(path, "rb") as f:
            out = []
            for at in (0, max(0, size // 2 - SAMPLE // 2), max(0, size - SAMPLE)):
                f.seek(at)
                out.append(f.read(SAMPLE))
        return out

    def _unlike(self, file: Path, stat, copy: Path, other, whole: bool) -> str:
        """How a copy differs from the original, or an empty text."""
        if stat.st_size != other.st_size:
            return f"another size: {stat.st_size:,} bytes here, {other.st_size:,} in the backup"
        if whole:
            return "" if self._checksum(file) == self._checksum(copy) else "other content, by the checksum"
        return "" if self._sample(file, stat.st_size) == self._sample(copy, stat.st_size) else "other content"

    # -------------------------------------------------------------- backup
    def _backup(self) -> tuple[str, str]:
        roots, found = self._begin()
        if not found:
            return "idle", "No recordings to back up"
        todo = {}  # (backup folder, file): there already
        for root in roots:
            need = 0
            for r in found:
                for file, stat, _ in self._files(r):
                    self._wait()
                    there = todo[root, file] = (root / r.place / file.name).exists()
                    need += 0 if there else stat.st_size
            free = shutil.disk_usage(root).free
            reserve = max((float(c.get("min_free_disk_gb") or 0) for c in self.cfgs), default=0.0) * 1e9
            self._say(f"To copy to {root}: {size_words(need)}, {size_words(free)} free")
            if need and free - need < reserve:
                raise RuntimeError(f"Not enough space in {root}: {size_words(free)} free, {size_words(need)} to copy, and {size_words(reserve)} have to stay free. "
                                   "Nothing was copied.")
            self._all += need * (2 if self.whole else 1)
        table, copied, there, bad, moved = [], 0, 0, 0, 0
        for r in found:
            counts = [0, 0, 0]  # copied, there already, not in the backup
            for root in roots:
                for file, stat, combined in self._files(r):
                    self.now = file.name
                    self._wait()
                    try:
                        done = self._bring(file, stat, root / r.place / file.name, combined)
                    except OSError as error:
                        if not in_time(root.is_dir, what=f"The backup folder {root}"):
                            raise RuntimeError(f"The backup folder cannot be reached any more: {root}{help_for(root)}") from error
                        self._problem(f"{file.name}: not copied. {error}")
                        done = 2
                    counts[done] += 1
                    moved += stat.st_size if done == 0 else 0
            copied, there, bad = copied + counts[0], there + counts[1], bad + counts[2]
            table.append((r, counts))
            if not counts[2] and any(counts):  # with nothing but a file that is left out it is not backed up
                self.done.append(r.base)
        self._say("Summary: recording, user/mouse, files copied, there already, with a problem")
        for r, (a, b, c) in table:
            self._say(f"{r.base}   {r.place.as_posix()}   {a}   {b}   {c}", "ERROR" if c else "OK")
        words = f"{_count(copied, 'file')} copied ({size_words(moved)}), {there:,} there already"
        self._say(words + (f", {bad:,} with a problem" if bad else ""), "ERROR" if bad else "OK")
        return ("error", f"{_count(bad, 'file')} not backed up, see the log. {words}") if bad else ("ok", words)

    def _bring(self, file: Path, stat, to: Path, combined: bool) -> int:
        """0: copied, 1: it was there already, 2: it is not in the backup."""
        old = None
        if to.exists():
            old = to.stat()
            same_time = abs(old.st_mtime - stat.st_mtime) <= SAME_TIME_S
            if old.st_size == stat.st_size and same_time or not (why := self._unlike(file, stat, to, old, whole=False)):
                return 1
            more = stat.st_mtime > old.st_mtime and stat.st_size >= old.st_size if combined else \
                file.name.endswith(CHECK_LOG) and stat.st_size > old.st_size and file.read_bytes().startswith(to.read_bytes())
            if not more:
                self._problem(f"{file.name}: the backup has a file of this name with {why}. It was not replaced: {to}")
                return 2
        to.parent.mkdir(parents=True, exist_ok=True)
        new = to.with_name(f"{to.name}.{socket.gethostname()}.part")
        began, before = time.monotonic(), self._done
        try:
            h = checksums.Several(self._kinds)
            with open(file, "rb") as f, open(new, "wb") as g:
                while True:
                    self._wait()
                    data = f.read(CHUNK)
                    if not data:
                        break
                    if self.whole:
                        h.update(data)
                    g.write(data)
                    self._done += len(data)
                g.flush()
                os.fsync(g.fileno())
            took = time.monotonic() - began
            now = os.stat(file)
            if (now.st_size, now.st_mtime_ns) != (stat.st_size, stat.st_mtime_ns):
                self._problem(f"{file.name}: it was written to meanwhile. Back it up again when that has ended.")
                return 2
            if new.stat().st_size != stat.st_size or self.whole and self._checksum(new) != h.sums():
                self._problem(f"{file.name}: the copy is not the same as the original and was deleted. Try again.")
                return 2
            os.utime(new, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            if old is not None:
                replace(new, to)
            elif to.exists():  # another computer was faster
                self._problem(f"{file.name}: another computer has written it meanwhile. Run the backup again to compare them.")
                return 2
            else:
                os.rename(new, to)
        finally:
            try:
                new.unlink(missing_ok=True)
            except OSError:
                pass  # the server is away. The next backup writes over it
            self._done = before + stat.st_size * (2 if self.whole else 1)
        self._say(f"{file.name}   {to.parent.name}   {size_words(stat.st_size)}, {stat.st_size / 1e6 / max(took, 1e-3):,.0f} MB/s"
                  + (", compared" if self.whole else "") + (", in place of an older one" if old is not None else ""), "OK")
        return 0

    # -------------------------------------------------------------- check
    def _check(self) -> tuple[str, str]:
        roots, found = self._begin()
        self.now = "Looking through the backup"
        names = {_name(c["file_prefix"]) for c in self.cfgs}
        wanted = {r.base for r in found}
        backup = {root: self._look_through(root, names, wanted) for root in roots}
        only_there: dict[str, dict[str, set]] = {}  # base: name: backup folders
        here = {r.base: {f.name for f, *_ in self._files(r)} for r in found}
        for root, files in backup.items():
            for name, (base, _) in files.items():
                if name not in here.get(base, ()):
                    only_there.setdefault(base, {}).setdefault(name, set()).add(root)
        if not found and not only_there:
            return "idle", "No recordings to check"
        if self.whole:
            self._all = 2 * len(roots) * sum(s.st_size for r in found for _, s, _ in self._files(r))
        good, in_one = 0, set()  # in_one: recordings whose .nwb is here and in the backup
        for r in found:
            wrong = 0
            for root in roots:
                for file, stat, combined in self._files(r):
                    self.now = file.name
                    before = self._done
                    for problem in self._problems(r, root, file, stat, backup[root].get(file.name, (r.base, []))[1]):
                        wrong += 1
                        self._problem(f"{r.base}   {'combined file ' if combined else ''}{file.name}: {problem}")
                    if self.whole:
                        self._done = before + 2 * stat.st_size
            good += not wrong
            if not wrong and f"{r.base}.nwb" in here[r.base]:
                in_one.add(r.base)
            if not wrong:
                self._say(f"{r.base}   {r.place.as_posix()}   {_count(len(here[r.base]), 'file')}, all in the backup", "OK")
        small = self._too_small(backup, names)
        once = 0
        for base, files in sorted(only_there.items()):
            lone = [n for n, where in files.items() if len(where) < 2]
            if self.linked:
                self._say(f"{base}   {_count(len(files), 'file')} in the backup from another computer of this setup, or no longer on this one")
                continue
            if base in in_one:  # the separate files were deleted here after a check of the .nwb
                self._say(f"{base}   {_count(len(files), 'file')} no longer on this computer, but its .nwb is, and it is in the backup")
                continue
            once += bool(lone)
            self._say(f"{base}   {_count(len(files), 'file')} no longer on this computer"
                      + (f", {len(lone):,} of them with a single copy left" if lone else ", with a copy in each of several backup folders"),
                      "WARN" if lone else "INFO")
        bad = len(found) - good
        words = f"{good:,} of {_count(len(found), 'recording')} completely in the backup" if found else "None of them is on this computer"
        if once:
            words += f". {_count(once, 'recording')} with files that have a single copy left"
        self._say(words, "ERROR" if bad or small else "WARN" if once else "OK")
        if small:
            words = f"{_count(small, 'recording')} with too few images for their length, see the log. {words}"
        if bad:
            words = f"{_count(bad, 'recording')} with problems, see the log. {words}"
        return ("error", words) if bad or small else ("warning" if once else "ok", words)

    def _problems(self, r: Found, root: Path, file: Path, stat, copies: list):
        if not copies:
            yield f"missing in {root}"
            return
        right = root / r.place / file.name
        if len(copies) > 1:
            yield f"{len(copies)} times in the backup: {', '.join(str(p) for p, _ in copies)}"
        if right not in [p for p, _ in copies]:
            yield f"in the wrong folder: {copies[0][0].parent.relative_to(root).as_posix()}, not {r.place.as_posix()}"
        for path, other in copies:
            try:
                why = self._unlike(file, stat, path, other, self.whole)
            except OSError as error:
                why = f"cannot be read: {error}"
            if not why and abs(other.st_mtime - stat.st_mtime) > SAME_TIME_S:
                why = "another time of the last change, but the same content" + ("" if self.whole else " in the parts that were compared")
            if why:
                yield f"{why}: {path}"

    def _too_small(self, backup: dict, names) -> int:
        """R of the MATLAB code: images that ended too early. The .bin of a recording is compared with its .lvd, which ran along on the auxiliary
        computer, so this looks into the backup, where both are. Told only if other recordings of the same mouse and day are as they should be."""
        # TODO: of the same experiment, as in the MATLAB code, once the ExpLog says that (issue 354)
        told = set()
        for files in backup.values():
            for folder in sorted({path.parent for _, copies in files.values() for path, _ in copies}):
                self._wait()
                mine = {base for base, copies in files.values() if any(path.parent == folder for path, _ in copies)}
                sizes: dict[str, dict[str, os.stat_result]] = {}  # recording: .bin and .lvd, of several channels the first
                there = sorted(_entries(folder), key=lambda e: e.name)
                beside = {e.name for e in there}
                for e in there:
                    m = next((m for n in names if (m := n.match(e.name))), None)
                    end = endings.format_of(e.path, beside) if m else ""  # a setup may have an ending of its own for them
                    if m and end in (".bin", ".lvd"):
                        try:
                            sizes.setdefault(m[1], {}).setdefault(end, os.stat(e.path))
                        except OSError:
                            pass
                days: dict = {}
                for base, s in sizes.items():
                    if len(s) == 2 and s[".lvd"].st_size:
                        days.setdefault(time.strftime("%Y-%m-%d", time.localtime(s[".lvd"].st_mtime)), {})[base] = s[".bin"].st_size / s[".lvd"].st_size
                for ratios in days.values():
                    if max(ratios.values()) <= BIN_PER_LVD:
                        continue  # all alike: so it was meant, for example a very small field
                    for base, ratio in ratios.items():
                        if ratio <= BIN_PER_LVD and base in mine and base not in told:
                            told.add(base)
                            self._problem(f"{base}   its .bin is only {ratio:.1f} times as large as its .lvd, in other recordings of this subject and day up to "
                                          f"{max(ratios.values()):,.0f} times. Were the images recorded to the end?")
        return len(told)

    def _look_through(self, root: Path, names, wanted) -> dict[str, tuple[str, list]]:
        """{file name: (recording, [(path, stat)])} of the recordings that are looked for, in the folders of all users and mice."""
        out: dict = {}
        for user in _entries(root):
            if not user.is_dir():
                continue
            for mouse in _entries(user.path):
                if not mouse.is_dir():
                    continue
                self._wait()
                for e in _entries(mouse.path):
                    m = next((m for n in names if (m := n.match(e.name))), None)
                    if not m or e.name.endswith(UNFINISHED) or not e.is_file():
                        continue
                    if m[1] not in wanted and not (self.choice.stacks and self.choice.has(int(m[2]))):
                        continue
                    if _is_combined(e.name, m[1]) and not self._takes(e.name):
                        continue
                    try:
                        out.setdefault(e.name, (m[1], []))[1].append((Path(e.path), os.stat(e.path)))
                    except OSError:
                        pass
        return out
