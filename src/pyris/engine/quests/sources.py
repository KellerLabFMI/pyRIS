"""Where recordings are that questions can be made of.

  <folder>/recordings/<setup>/<name>.json   one small file for each finished recording, written by the pyRIS that made it (`Entries`)

Or the user names a folder with recordings: then those in it are taken, and in the folders in it.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path

from .. import helpers
from ..savefile import write_bytes

FOLDER = "recordings"
DEEP = 3  # folders in each other that are looked through
MOVIES = (".bin", ".avi", ".eye", ".eyer")


@dataclass(frozen=True)
class Source:
    game: str  # that it is good for
    setup: str  # of the behaviour cameras: the view, like rig4-2p-aux_eye
    base: str  # name of the recording
    path: str  # of the movie
    records: str = ""  # folder with its frame list
    um: tuple = (0.0, 0.0)  # height and width of a pixel, 0: not known
    at: str = ""  # when it was recorded


# ------------------------------------------------------------------ the list that all setups share
def _name(words: str) -> str:
    return re.sub(r"[^\w-]+", "-", words).strip("-") or "setup"


def shared(folder, game: str) -> list[Source]:
    """The recordings that can be reached from this computer, the oldest first."""
    out = []
    try:
        setups = [e.path for e in os.scandir(Path(folder) / FOLDER) if e.is_dir()]
    except OSError:
        return out
    for setup in setups:
        for e in os.scandir(setup):
            if e.name.endswith(".json"):
                try:
                    got = json.loads(Path(e.path).read_text(encoding="utf-8"))
                    s = Source(**{k: tuple(v) if k == "um" else v for k, v in got.items() if k in Source.__dataclass_fields__})
                except (OSError, ValueError, TypeError):
                    continue
                if s.game == game and Path(s.path).is_file():
                    out.append(s)
    return sorted(out, key=lambda s: s.at)


class Entries:
    """Enters the recordings of this pyRIS into the list. A thread writes them, and only while nothing is recorded; a folder that does not answer
    holds nobody."""

    def __init__(self, folder, rests=helpers.recording):
        self.folder, self.rests = folder, rests
        self._waiting: deque[Source] = deque()
        self._thread: threading.Thread | None = None

    def add(self, source: Source) -> None:
        if self.folder is None:
            return
        self._waiting.append(source)
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._write, name="list for quests", daemon=True)
            self._thread.start()

    def _write(self) -> None:
        tries = 0
        while self._waiting:
            time.sleep(1.0)
            if self.rests():
                continue
            s = self._waiting[0]
            try:
                write_bytes(Path(self.folder) / FOLDER / _name(s.setup) / f"{_name(s.base)}_{s.game}.json", json.dumps(asdict(s), indent=1).encode())
                self._waiting.popleft()
                tries = 0
            except OSError:
                tries += 1
                if tries > 5:
                    return  # with the next recording it is tried again
                time.sleep(10.0)


# ------------------------------------------------------------------ a folder that somebody has named
def _folders(top: Path) -> list[Path]:
    out, level = [], [top]
    for _ in range(DEEP + 1):
        out += level
        below = []
        for folder in level:
            try:
                below += sorted(Path(e.path) for e in os.scandir(folder) if e.is_dir() and not e.name.startswith("."))
            except OSError:
                continue
        level = below
    return out


def in_folder(folder, game: str) -> list[Source]:
    """The recordings in it that are good for this game."""
    out = []
    top = Path(folder)
    for f in _folders(top):
        setup = _name(top.name if f == top else f.relative_to(top).parts[0])
        try:
            movies = sorted(Path(e.path) for e in os.scandir(f) if e.is_file() and Path(e.name).suffix.lower() in MOVIES)
        except OSError:
            continue
        for movie in movies:
            video = movie.suffix.lower() != ".bin"
            if video != (game == "pose") or not video and is_z_series(movie) != (game == "spines"):
                continue
            out.append(Source(game, setup, movie.stem, str(movie), str(f)))
    return out


def is_z_series(movie: Path) -> bool:
    """By its .ini, without a look at the images: as twophoton/zstack.layout_of decides it."""
    from ..twophoton.binfile import read_ini
    ini = movie.with_suffix(".ini")
    try:
        info = read_ini(ini) if ini.exists() else {}
        kind = info.get("pyris.scan.acquisition")
        return kind != "time" if kind else float(info.get("FPGA.framesperzstep") or 0) > 0
    except (OSError, ValueError):
        return False
