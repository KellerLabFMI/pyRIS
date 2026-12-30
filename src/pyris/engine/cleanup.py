"""What builds up in the pyRIS folder: how much there is of each kind, and deleting what nobody needs. No Qt.

Nothing is deleted before somebody presses *Clean up now* (gui/clean_up.py), and then only two kinds of files, both made by pyRIS for itself, and both known by the names that pyRIS gives them:

  log files     of earlier starts (journal.py)
  left behind   folders for temporary files (helpers.scratch) of a program that has ended: a job that was killed, or a crash

Everything else is only counted, also what is not known here: recordings, their details, measurements, places, labels, networks, users and settings. So a new
kind of data is safe without a line in this file.

A minute after the start of the program the size is looked up once, in a thread, and the program says so if it is too much. Nothing is counted or deleted while
anything is recorded on this computer.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from . import alone, helpers, journal
from .config import REPO_ROOT

MUCH_GB = 10  # in the pyRIS folder: then the program says so
START_S = 60.0  # after the start of the program, which has the disk for itself until then
_SCRATCH = re.compile(r"pyris_(?:3d|cells|scale|quests)_(\d+)_[a-z0-9_]{8}")
MOVIES = (".wid", ".bin", ".h5", ".tif", ".tiff", ".avi", ".mkv", ".mp4", ".dat", ".lvd", ".ach", ".nwb")

# (words, folders in the pyRIS folder, what it is). A folder with a line of its own is not counted in the line of the folder around it
KINDS = (
    ("Log files", ("logs",), "What was done since each start of pyRIS. Those of earlier starts are not needed"),
    ("Details of recordings, snapshots, 3D reconstructions", ("data/records",), "Belongs to your recordings"),
    ("PSF measurements", ("data/psf",), "Your measurements"),
    ("Laser power logs", ("data/laser_power",), "Your measurements of the power at the sample, and their log"),
    ("Places of the subjects", ("data/mice", "data/mice_test", "data/mice_dummy_server", "data/placed_templates"), "Reference images, saved locations, and where templates of ROIs were put"),
    ("Answers and labels", ("data/quest_answers", "data/quests_dummy_server", "data/behaviour_labels"), "Of Quests and of the behaviour camera"),
    ("Users and their profiles", ("users", "data/users_dummy_server"), "Also what was deleted or replaced, to be put back by hand"),
    ("Networks", ("models",), "For cells, spines, body parts and the grid over the cortex"),
    ("Settings and calibrations", ("rigs", "devices", "data/lab-config", "data/shared", "data/viewer"), "Of the setups, and the copy of lab-config"),
    ("Template head", ("data/heads",), "For the brain in 3D of human recordings. Can be loaded again"),
    ("The program", (".venv", ".git", ".github", "src", "tests", "tools", "docs", "quests", "roi_templates"), "With Python, its packages and its history in git"),
    ("Recordings and other files", ("data", ""), "Movies whose save folder is in the pyRIS folder, and all that has no line here"),
)
PROGRAM, MOVIES_IN = KINDS[-2][0], KINDS[-1][0]


@dataclass
class Part:
    name: str
    about: str
    folder: Path
    size: int = 0
    files: int = 0
    movies: int = 0  # bytes of these


@dataclass
class Found:
    parts: list[Part]
    leftovers: list[tuple[Path, int]]  # that can be deleted now: log files and folders, with their bytes

    @property
    def size(self) -> int:
        return sum(p.size for p in self.parts)

    @property
    def movies(self) -> int:
        return sum(p.movies for p in self.parts if p.name == MOVIES_IN)

    @property
    def can_go(self) -> int:
        return sum(size for _, size in self.leftovers)

    def problem(self) -> str:
        """What the user should change, or ""."""
        if self.movies > 0.1e9:
            return f"{size_words(self.movies)} of recordings are in the pyRIS folder. Choose a save folder on another drive; what is there has to be moved by hand."
        if self.size > MUCH_GB * 1e9:
            most = max((p for p in self.parts if p.name != PROGRAM), key=lambda p: p.size)
            return f"The pyRIS folder has {size_words(self.size)}, most of it: {most.name} ({size_words(most.size)})."
        return ""


def size_words(size: float) -> str:
    return f"{size / 1e9:.1f} GB" if size >= 1e9 else f"{size / 1e6:.0f} MB" if size >= 1e6 else f"{size / 1e3:.0f} kB" if size else "0"


_asked, _goes_on = -1.0, False


def _recording() -> bool:
    """On this computer, also one that goes on after a crash of its program. Asked for each file, so the second is looked up only once a second."""
    global _asked, _goes_on
    if time.monotonic() - _asked > 1:
        _asked, _goes_on = time.monotonic(), bool(alone.running())
    return _goes_on or helpers.recording()


def _walk(folder, stop, leave=()):
    """(path, size) of all files in it, without following links. InterruptedError when stop() is true."""
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return
    for e in entries:
        if stop():
            raise InterruptedError
        try:
            if e.is_symlink() or e.is_junction():
                continue
            if e.is_dir(follow_symlinks=False):
                if e.path not in leave:
                    yield from _walk(e.path, stop, leave)
            else:
                yield e.path, e.stat(follow_symlinks=False).st_size
        except OSError:
            continue  # gone meanwhile, or of somebody else


def look(root: Path = REPO_ROOT, stop=_recording) -> Found:
    """How much of each kind there is. Takes seconds: not in the thread of a window. InterruptedError if a recording begins."""
    places = {str(root / f) if f else str(root) for _, folders, _ in KINDS for f in folders}
    parts = []
    for name, folders, about in KINDS:
        part = Part(name, about, next((root / f for f in folders if (root / f).is_dir()), root / folders[0]))
        for f in folders:
            top = str(root / f) if f else str(root)
            for path, size in _walk(top, stop, places - {top}):
                part.size += size
                part.files += 1
                if path.lower().endswith(MOVIES):
                    part.movies += size
        parts.append(part)
    return Found(parts, _old_logs(root / "logs") + left_behind(stop))


# ------------------------------------------------------------------ what can go
def _old_logs(folder: Path) -> list[tuple[Path, int]]:
    """[(log file, bytes)] of programs that have ended."""
    wanted = {p for pair in journal.crashes for p in pair}  # may still be reported
    out = []
    try:
        files = list(folder.iterdir())
    except OSError:
        return []
    for path in files:
        try:
            if not journal.is_log(path.name) or path in wanted or path.is_symlink() or alone.alive(journal.program_of(path.name)):
                continue
            out.append((path, path.stat().st_size))
        except OSError:
            continue
    return out


def left_behind(stop=_recording) -> list[tuple[Path, int]]:
    """[(folder for temporary files, bytes)] of programs that have ended."""
    temp, out = Path(tempfile.gettempdir()), []
    try:
        folders = [p for p in temp.iterdir() if _SCRATCH.fullmatch(p.name) and p.is_dir() and not p.is_symlink() and not p.is_junction()]
    except OSError:
        return []
    for folder in folders:
        try:
            if alone.alive(int(_SCRATCH.fullmatch(folder.name)[1])):
                continue
        except OSError:
            continue
        out.append((folder, sum(size for _, size in _walk(folder, stop))))
    return out


def delete(what: list[tuple[Path, int]], stop=_recording) -> int:
    """Only of what look() and left_behind() gave. Returns the bytes that are free now; it ends when a recording begins."""
    freed = 0
    for path, size in what:
        if stop():
            break
        try:
            if _SCRATCH.fullmatch(path.name) and path.is_dir():
                shutil.rmtree(path)
            elif journal.is_log(path.name):
                path.unlink()
            else:
                continue
        except OSError:
            continue  # in use
        freed += size
    return freed


# ------------------------------------------------------------------ after the start of the program
def tell(say, root: Path = REPO_ROOT) -> None:
    """say(text, level), if there is too much in the folder. Deletes nothing."""
    found = look(root)
    if found.size > MUCH_GB * 1e9:
        say(f"{found.problem()} See Settings, Clean up.", "WARN")


def start(say, wait_s: float = START_S) -> threading.Thread:
    def run():
        time.sleep(wait_s)
        while True:
            while _recording():
                time.sleep(10)
            try:
                return tell(say)
            except InterruptedError:  # a recording began: once more after it
                continue
            except Exception as error:  # never a reason to disturb anybody
                return journal.write("WARN", f"Clean up: {type(error).__name__}: {error}")
    thread = threading.Thread(target=run, name="clean up", daemon=True)
    thread.start()
    return thread
