"""Quests that a lab has described itself, each in a folder of its own in the folder that all setups share:

  <folder>/own/<game>/quest.yaml    what is asked, and where the images are. The form in pyRIS writes it; it can be changed by hand as well
  <folder>/own/<game>/quest.py      only if the lab wants code of its own: from which files the images come, what is proposed, how the network is trained

The name of the game says which kind it is: choice-<name> (one of several answers for the whole image), pose-<name> (points, as in Say cheese) or cells-<name>
(outlines, as in "Ring any cells?"). So its questions, answers and networks lie beside those of the other games, and whoever reads them needs no list.

Code runs with the rights of the user. It is never loaded into the program that records, only into the process that makes questions (making.py) and into the
one that trains (tools/quests/trainer.py), which both end as soon as something is recorded. And only if somebody has allowed exactly this code on this
computer (`allow`): code that was changed asks again. What is run is what was read and compared, not the file once more.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
import threading
import time
import types
import zlib
from dataclasses import dataclass, replace
from pathlib import Path

import yaml

from .. import helpers
from ..behaviour.labels import part_name
from ..config import REPO_ROOT
from ..savefile import write_bytes
from . import files
from .own_template import PARTS, code_template

FOLDER, ABOUT, CODE = "own", "quest.yaml", "quest.py"
ALLOWED = REPO_ROOT / "data" / "quest_code.json"  # on this computer: {sha256 of the code: {game, at}}
KINDS = {"choice": "Choose an answer", "pose": "Place points", "cells": "Outline objects"}
MOST_CHOICES, MOST_POINTS = 9, 32  # the keys 1 to 9
CAMERAS = "behaviour cameras"  # as `images`: the videos of all setups, as in Say cheese
MAY_DO = PARTS  # functions that pyRIS calls, if quest.py has them


@dataclass(frozen=True)
class Quest:
    game: str
    title: str
    question: str = ""
    help: str = ""
    choices: tuple = ()  # choice
    points: tuple = ()  # pose
    object: str = "object"  # cells: what one is called
    size_px: float = 0.0  # cells: how large one is about, in pixels of the image. 0: not known
    images: str = ""  # a folder, or CAMERAS
    files: str = "*"  # which files in it, if the code has images()
    code: bytes = b""  # of quest.py

    @property
    def kind(self) -> str:
        return files.like(self.game)

    @property
    def does(self) -> frozenset:
        """What its own code does."""
        return functions(self.code) if self.code else frozenset()

    @property
    def about(self) -> str:
        what = {"choice": ", ".join(self.choices), "pose": ", ".join(p.replace("_", " ") for p in self.points), "cells": f"The outline of each {self.object}"}[self.kind]
        return what if len(what) <= 70 else what[:67].rstrip(", ") + " ..."


# ------------------------------------------------------------------ reading and writing
def folder_of(shared, game: str) -> Path:
    return Path(shared) / FOLDER / game


def _texts(value) -> tuple:
    if value is None:
        return ()
    if not isinstance(value, (list, tuple)):
        raise ValueError("choices and points are lists, one entry in each line, with a - before it")
    # YAML takes yes and no without quotation marks for true and false
    return tuple(t for v in value if (t := ("yes" if v else "no") if isinstance(v, bool) else str(v).strip()))


def checked(q: Quest) -> Quest:
    """As it can be used. ValueError: why it cannot."""
    if files.like(q.game) == q.game:
        raise ValueError(f"The name of the folder has to begin with {', '.join(f'{k}-' for k in KINDS)}")
    q = replace(q, title=q.title.strip(), question=q.question.strip(), help=q.help.strip(), images=q.images.strip().strip('"'), object=q.object.strip() or "object",
                files=q.files.strip() or "*")
    if not q.title:
        raise ValueError("The quest needs a name")
    if q.kind == "choice":
        if not 2 <= len(q.choices) <= MOST_CHOICES:
            raise ValueError(f"Between 2 and {MOST_CHOICES} answers are needed")
        if len({c.lower() for c in q.choices}) < len(q.choices):
            raise ValueError("Two answers are the same")
    if q.kind == "pose":
        q = replace(q, points=tuple(part_name(p) for p in q.points))
        if not 1 <= len(q.points) <= MOST_POINTS:
            raise ValueError(f"Between 1 and {MOST_POINTS} points are needed")
        if len(set(q.points)) < len(q.points):
            raise ValueError("Two points have the same name")
    if not 0 <= q.size_px <= 10_000:
        raise ValueError("The size of an object is a number of pixels")
    if not q.images:
        raise ValueError("Where are the images? Choose a folder")
    return q


def from_text(game: str, text: str, code: bytes = b"") -> Quest:
    """ValueError: what is wrong with it."""
    try:
        got = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise ValueError(f"{ABOUT} cannot be read: {' '.join(str(error).split())}") from None
    if not isinstance(got, dict):
        raise ValueError(f"{ABOUT} is empty")
    if unknown := set(got) - set(Quest.__dataclass_fields__) | set(got) & {"game", "code"}:
        raise ValueError(f"{ABOUT}: {', '.join(sorted(map(str, unknown)))} is not known")
    try:
        size = float(got.get("size_px") or 0)
    except (TypeError, ValueError):
        raise ValueError("size_px is a number of pixels") from None
    texts = {k: str(got[k]) for k in ("title", "question", "help", "object", "images", "files") if got.get(k) is not None}
    q = checked(Quest(game, **{"title": "", **texts}, choices=_texts(got.get("choices")), points=_texts(got.get("points")), size_px=size, code=code))
    if code:
        functions(code)
    return q


def as_text(q: Quest) -> str:
    """quest.yaml, with words for whoever changes it by hand."""
    def line(key, value):
        return yaml.safe_dump({key: value}, allow_unicode=True, sort_keys=False, width=1000).rstrip()
    out = [f"# A quest of pyRIS ({KINDS[q.kind]}): docs/quests.md, \"Quests of your own\".",
           f"# The folder of this file is its name in pyRIS ({q.game}). Its first part says what kind of quest it is, so leave it as it is.", "",
           line("title", q.title), "", "# What is asked, and what helps to answer it. Empty: pyRIS words it", line("question", q.question), line("help", q.help), ""]
    if q.kind == "choice":
        out += [f"# The answers, 2 to {MOST_CHOICES}. An answer that is taken out is not learned any more", line("choices", list(q.choices)), ""]
    if q.kind == "pose":
        out += ["# The points that are asked for in each image", line("points", list(q.points)), ""]
    if q.kind == "cells":
        out += ["# What one of them is called, and how large it is about, in pixels of the image. 0: not known", line("object", q.object), line("size_px", q.size_px), ""]
    out += [f"# A folder with images (.png, .jpg, .tif) or videos, three levels deep; or: {CAMERAS}", line("images", q.images), "",
            f"# Only if {CODE} has the function images(): which files it gets, for example \"*.npy\"", line("files", q.files), ""]
    return "\n".join(out)


def read(shared, game: str) -> Quest:
    """ValueError: what is wrong with it. OSError: it is not there."""
    folder = folder_of(shared, game)
    text = (folder / ABOUT).read_text(encoding="utf-8-sig")
    try:
        code = (folder / CODE).read_bytes()
    except FileNotFoundError:
        code = b""
    return from_text(game, text, code)


def all_of(shared) -> tuple[dict[str, Quest], dict[str, str]]:
    """({game: Quest}, {folder: what is wrong with it}). OSError: the shared folder does not answer."""
    good, bad = {}, {}
    top = Path(shared) / FOLDER
    if not top.is_dir():
        Path(shared).stat()  # whether it is away, or only has no such quests
        return good, bad
    for folder in sorted(p for p in top.iterdir() if p.is_dir()):
        try:
            good[folder.name] = read(shared, folder.name)
        except FileNotFoundError:
            bad[folder.name] = f"{ABOUT} is missing"
        except ValueError as error:
            bad[folder.name] = str(error)
    return good, bad


def new_game(kind: str, title: str, taken=()) -> str:
    """The name of its folder."""
    name = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:30].strip("-") or "quest"
    taken, n = {t.lower() for t in taken}, 1
    game = f"{kind}-{name}"
    while game in taken:
        n += 1
        game = f"{kind}-{name}-{n}"
    return game


def write(shared, q: Quest, new: bool, code=()) -> Quest:
    """code: functions for which it gets a quest.py from the template, if there is none. new: one that is there already is not replaced. Gives the quest as it is there then."""
    q = checked(q)
    folder = folder_of(shared, q.game)
    if new and folder.exists():
        raise ValueError(f"There is a quest {q.game} already")
    if code and not (folder / CODE).exists():
        write_bytes(folder / CODE, code_template(q.kind, q.title, code, *q.points[:1]).encode())
    write_bytes(folder / ABOUT, as_text(q).encode())  # it comes last: from then on it is a quest
    return read(shared, q.game)


# ------------------------------------------------------------------ code of its own
def functions(code: bytes) -> frozenset:
    """Which of the functions that pyRIS calls it has. Nothing of it is run for that. ValueError: it is no Python."""
    try:
        tree = ast.parse(code, CODE)
    except (SyntaxError, ValueError) as error:
        raise ValueError(f"{CODE} cannot be read: {error}") from None
    return frozenset(n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in MAY_DO)


def _allowed() -> dict:
    try:
        got = json.loads(ALLOWED.read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def is_allowed(q: Quest) -> bool:
    """Its code may run on this computer, or it has none."""
    return not q.code or hashlib.sha256(q.code).hexdigest() in _allowed()


def allow(q: Quest) -> None:
    write_bytes(ALLOWED, json.dumps({**_allowed(), hashlib.sha256(q.code).hexdigest(): {"game": q.game, "at": time.strftime("%Y-%m-%d %H:%M:%S")}}, indent=1).encode())


def load(q: Quest, allowed: bool = False) -> types.ModuleType | None:
    """Runs its code. Only in a process of its own, never in that of a window. None: it has none. allowed: that was looked up
    just before, for exactly this quest."""
    if not q.code:
        return None
    if not allowed and not is_allowed(q):
        raise PermissionError(f"The code of {q.title} was not allowed on this computer")
    module = types.ModuleType("quest")
    module.__file__ = CODE
    exec(compile(q.code, CODE, "exec"), module.__dict__)
    return module


# ------------------------------------------------------------------ for the page
class Shelf:
    """The quests of the lab, as they were found the last time. A thread looks and writes: a server that does not answer holds no window. Never while something
    is recorded."""

    def __init__(self, folder, rests=helpers.recording):
        self.folder, self.rests = folder, rests
        self.quests: dict[str, Quest] = {}
        self.wrong: dict[str, str] = {}
        self.error = ""  # why the last quest could not be written
        self.saved: Quest | None = None  # the last one that was written
        self.times = 0  # that something was found or written
        self._again = False
        self._thread: threading.Thread | None = None

    @property
    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _start(self, do) -> bool:
        if self.folder is None or self.busy or self.rests():
            return False
        self._thread = threading.Thread(target=do, name="own quests", daemon=True)
        self._thread.start()
        return True

    def look(self) -> None:
        """Returns at once. While it looks already, it does so once more afterwards: what is new may be where it has been."""
        self._again = self.busy
        self._start(self._look)

    def save(self, q: Quest, new: bool, code=()) -> bool:
        """Returns at once: then `saved` or `error` says what became of it. False: not at this moment."""
        self.saved, self.error = None, ""
        return self._start(lambda: self._save(q, new, code))

    def _look(self) -> None:
        while True:
            self._again = False
            try:
                found = all_of(self.folder)
            except OSError:  # those that were found before stay; the page says it as soon as one is chosen
                return
            if found != (self.quests, self.wrong):
                self.quests, self.wrong = found
                self.times += 1
            if not self._again or self.rests():
                return

    def _save(self, q: Quest, new: bool, code) -> None:
        try:
            Path(self.folder).mkdir(parents=True, exist_ok=True)
            self.saved = write(self.folder, q, new, code)
        except (OSError, ValueError) as error:
            self.error = str(error)
            return
        self._look()


def short(words: str) -> str:
    """As the name of a recording: two long ones that only differ at their end stay different."""
    return words if len(words) <= 70 else f"{words[:60]}-{zlib.crc32(words.encode()):08x}"
