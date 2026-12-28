"""Where recordings are that questions can be made of.

  <folder>/recordings/<setup>/<name>.json   one small file for each finished recording, written by the pyRIS that made it (`Entries`)
  <folder>/recordings/<setup>/<name>.npy    of a widefield recording also one image, the mean of some of its frames: little changes during a recording, and so its
                                            file is not needed any more, wherever it goes

Or the user names a folder with recordings: then those in it are taken, and in the folders in it.
"""

from __future__ import annotations

import functools
import json
import os
import re
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from .. import helpers
from ..behaviour.labels import part_name
from ..config import REPO_ROOT, private_file, read_yaml
from ..endings import format_of
from ..formats import is_recorded
from ..savefile import write_bytes
from ..users import LAB_FILE

FOLDER = "recordings"
KEPT = REPO_ROOT / "data" / "quest_answers"  # on this computer: answers for which the shared folder could not be used
DEEP = 3  # folders in each other that are looked through
MOST = 200  # recordings of a setup, the newest ones: a list of years is not read again and again
VIDEOS = (".avi", ".eye", ".eyer")
WIDEFIELD, WIDE = "widefield", ".wid"  # no game of pyRIS: for quests of a lab itself (own.WIDEFIELD)


@dataclass(frozen=True)
class Source:
    game: str  # that it is good for
    setup: str  # of the behaviour cameras: the view, like rig4-2p-aux_eye
    base: str  # name of the recording
    path: str  # of the movie
    records: str = ""  # folder with its frame list
    um: tuple = (0.0, 0.0)  # height and width of a pixel, 0: not known
    at: str = ""  # when it was recorded
    place: str = ""  # the mouse, if it is known: recordings of the same one belong together
    image: str = ""  # widefield: name of the image beside the entry


def _lab(key: str):
    """For all setups of the lab."""
    return {**read_yaml(LAB_FILE), **read_yaml(private_file(LAB_FILE))}.get(key)


def body_parts() -> list[str]:
    """That are asked about beside those that the network finds: the same for all setups, because one network learns from all of them."""
    return [part_name(p) for p in _lab("quest_parts") or ()]


def shared_folder() -> tuple[Path | None, bool]:
    """(the folder that all setups share, whether it is only a dummy), as for the users (users.py). None: none is entered."""
    text = str(_lab("quest_folder") or "").strip()
    if not text:
        return None, False
    path = Path(text)
    return (path, False) if path.is_absolute() else (REPO_ROOT / path, True)


# ------------------------------------------------------------------ the list that all setups share
def _name(words: str) -> str:
    return re.sub(r"[^\w-]+", "-", words).strip("-") or "setup"


@functools.lru_cache(maxsize=10_000)
def _entry(file: str) -> Source | None:
    """Written once and never changed, so read once. None: it is no entry."""
    try:
        got = json.loads(Path(file).read_text(encoding="utf-8"))
        return Source(**{k: tuple(v) if k == "um" else v for k, v in got.items() if k in Source.__dataclass_fields__})
    except (ValueError, TypeError, AttributeError):
        return None


def shared(folder, game: str, rests=lambda: False) -> list[Source]:
    """The newest recordings of each setup, as far as they can be reached from this computer; the oldest first. rests: this computer has something more
    important to do. Then it is given up (InterruptedError)."""
    out = []
    try:
        setups = [e.path for e in os.scandir(Path(folder) / FOLDER) if e.is_dir()]
    except OSError:
        return out
    for setup in setups:
        for _, file in sorted((e.stat().st_mtime, e.path) for e in os.scandir(setup) if e.name.endswith(f"_{game}.json"))[-MOST:]:
            if rests():
                raise InterruptedError
            try:
                s = _entry(file)
            except OSError:
                continue
            if s is not None and s.image:
                s = replace(s, path=str(Path(file).with_name(Path(s.image).name)))
            if s is not None and s.game == game and Path(s.path).is_file():
                out.append(s)
    return sorted(out, key=lambda s: s.at)


class Entries:
    """Enters the finished recordings of this pyRIS into the list. A thread writes them, and only while nothing is recorded; a folder that does not
    answer holds nobody."""
    WAIT_S, AGAIN_S, TRIES = 2.0, 10.0, 5
    PAUSE_S = 0.02  # after each frame that is read of a widefield recording

    def __init__(self, folder=None, rests=helpers.recording):
        """folder: None: the one that is entered in rigs/lab.yaml, looked up in the thread."""
        self.folder, self.rests = folder, rests
        self._waiting: deque[tuple] = deque()  # (setup, folder, name of the recording, when, mouse)
        self._thread: threading.Thread | None = None

    def add(self, setup: str, folder: str, base: str, mouse: str = "") -> None:
        self._waiting.append((setup, folder, base, time.strftime("%Y-%m-%d %H:%M:%S"), mouse))
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._write, name="list for quests", daemon=True)
            self._thread.start()

    def _write(self) -> None:
        tries = 0
        while self._waiting and tries < self.TRIES:  # after that it is tried again with the next recording
            time.sleep(self.AGAIN_S if tries else self.WAIT_S)
            if self.rests():
                continue
            setup, folder, base, at, mouse = self._waiting[0]
            try:
                if self.folder is None:
                    self.folder = shared_folder()[0]
                    if self.folder is None:
                        return
                for s in made_by(folder, base):
                    s = replace(s, setup=_name(setup), at=at)
                    file = Path(self.folder) / FOLDER / s.setup / f"{_name(s.base)}_{s.game}.json"
                    if s.game == WIDEFIELD:
                        s = replace(s, image=f"{file.stem}.npy", place=mouse)
                        write_bytes(file.with_name(s.image), self._image(s))
                    write_bytes(file, json.dumps(asdict(s), indent=1).encode())
                self._waiting.popleft()
                tries = 0
            except InterruptedError:  # something is recorded: later, from the beginning
                continue
            except OSError:
                tries += 1
                self._waiting.rotate(-1)  # if only this recording is not there any more, it does not hold up the others
            except Exception:  # one of its files is damaged, and stays so
                self._waiting.popleft()
                tries = 0


    def _image(self, source: Source) -> bytes:
        """The mean image, as a file of numpy. It is read slowly, and given up as soon as something is recorded."""
        import io

        import numpy as np

        from .own_making import in_bytes, mean_of, small_enough

        def step(_done, _of):
            if self.rests():
                raise InterruptedError
            time.sleep(self.PAUSE_S)
        out = io.BytesIO()
        np.save(out, np.rint(small_enough(in_bytes(mean_of(source.path, step)))[0]).astype(np.uint8))
        return out.getvalue()


def made_by(folder, base: str) -> list[Source]:
    """The movies of one recording, each with the game that it is good for."""
    movies = [Path(e.path) for e in os.scandir(folder) if e.is_file() and e.name.startswith(base) and e.name[len(base):][:1] in "._"]
    out = [Source(game, "", m.stem, str(m), str(folder)) for m in sorted(movies) if (game := game_of(m))]
    wide = [s for s in out if s.game == WIDEFIELD][:1]  # all channels show the same brain
    return [s for s in out if s.game != WIDEFIELD] + wide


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


def in_folder(folder, game: str, rests=lambda: False) -> list[Source]:
    """The recordings in it that are good for this game. Each folder in it counts as a setup. rests: as for shared()."""
    out = []
    top = Path(folder)
    for f in _folders(top):
        setup = _name(top.name if f == top else f.relative_to(top).parts[0])
        try:
            movies = sorted(Path(e.path) for e in os.scandir(f) if e.is_file())
        except OSError:
            continue
        for m in movies:
            if rests():
                raise InterruptedError
            if game_of(m) == game:
                out.append(Source(game, setup, m.stem, str(m), str(f)))
    return out


# ------------------------------------------------------------------ what a file says about itself
def _info(movie: Path) -> dict:
    from ..twophoton.binfile import read_ini
    ini = movie.with_suffix(".ini")
    if movie.suffix == ".nwb":
        from ..nwbmovie import settings_of
        return settings_of(movie)[0]
    try:
        return read_ini(ini) if ini.exists() else {}
    except (OSError, ValueError):
        return {}


def game_of(movie: Path) -> str:
    """For which game it is good, without a look at its images. Empty: for none."""
    end = format_of(movie).lower()
    if end in VIDEOS:
        return "pose"
    if end == WIDE:
        return WIDEFIELD
    if is_recorded(movie):
        from ..nwbmovie import settings_of
        info, two = settings_of(movie)
        return "" if not two else "spines" if is_z_series(info) else "cells"
    return "" if end != ".bin" else "spines" if is_z_series(_info(movie)) else "cells"


def is_z_series(info: dict) -> bool:
    """As twophoton/zlayout.layout_of decides it."""
    kind = info.get("pyris.scan.acquisition")
    try:
        return kind != "time" if kind else float(info.get("FPGA.framesperzstep") or 0) > 0
    except ValueError:
        return False


def stage_of(source: Source) -> tuple:
    """x and y of the stage in µm during a two-photon recording; empty: not known. Not z: its zero differs from day to day by far more."""
    info = _info(Path(source.path)) if source.game in ("spines", "cells") else {}
    for key in ("pyris.stage_{}_um", "stage.{}.get"):  # the second one: Iris
        try:
            return tuple(float(info[key.format(a)]) for a in "xy")
        except (KeyError, ValueError):
            continue
    return ()
