"""Quests that a lab has described itself, each in a folder of its own in the folder that all setups share:

  <folder>/own/<game>/quest.yaml    what is asked, and where the images are. The form in pyRIS writes it; it can be changed by hand as well
  <folder>/own/<game>/template.json only for "Place a template": the ROIs that are placed (template.py), written once by the form
  <folder>/own/<game>/quest.py      only if the lab wants code of its own: from which files the images come, what is proposed, how the network is trained

The name of the game says which kind it is: choice-<name> (one of several answers for the whole image), pose-<name> (points, as in Say cheese), cells-<name>
(outlines, as in "Ring any cells?") or place-<name> (a set of ROIs that is moved, turned and made larger as a whole). So its questions, answers and networks lie beside those of the other games, and whoever reads them needs no list.

A quest can also come with the private settings of the lab (lab-config, config.private_folder): there <private>/quests/<game>/quest.yaml says the same, and for "Place a
template" `template` names a file with the ROIs, seen from the private folder. The first pyRIS that finds it copies it into the shared folder (`bring`). From then on
that copy counts, because the answers belong to it.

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
from ..config import REPO_ROOT, private_folder
from ..savefile import write_bytes
from . import files, template
from .own_template import PARTS, code_template

FOLDER, ABOUT, CODE, TEMPLATE = "own", "quest.yaml", "quest.py", "template.json"
ALLOWED = REPO_ROOT / "data" / "quest_code.json"  # on this computer: {sha256 of the code: {game, at}}
KINDS = {"choice": "Choose an answer", "pose": "Place points", "cells": "Outline objects", "place": "Place a template"}
MOST_CHOICES, MOST_POINTS = 9, 32  # the keys 1 to 9
CAMERAS = "behaviour cameras"  # as `images`: the videos of all setups, as in Say cheese
WIDEFIELD = "widefield recordings"  # the same: one image of each widefield recording of all setups
BROUGHT = "quests"  # folder in the private settings of the lab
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
    px_um: float = 0.0  # place: how large a pixel of the images is on the brain, so that the template begins at its real size. 0: not known
    even: bool = False  # place: both sides of the template are the same. Only asked where the template itself is not (parcel.py)
    images: str = ""  # a folder, CAMERAS or WIDEFIELD
    files: str = "*"  # which files in it, if the code has images()
    code: bytes = b""  # of quest.py
    template: bytes = b""  # place: of template.json. Empty on a computer that only trains: it never gets there (parcel.py)

    @property
    def kind(self) -> str:
        return files.like(self.game)

    @property
    def does(self) -> frozenset:
        """What its own code does."""
        return functions(self.code) if self.code else frozenset()

    @property
    def rois(self) -> template.Template | None:
        return template.from_bytes(self.template) if self.template else None

    @property
    def both_sides(self) -> bool:
        return self.rois.even if self.template else self.even

    @property
    def about(self) -> str:
        what = {"choice": ", ".join(self.choices), "pose": ", ".join(p.replace("_", " ") for p in self.points), "cells": f"The outline of each {self.object}",
                "place": f"Where {len(self.rois.names):,} ROIs lie" if self.template else "Where a template lies"}[self.kind]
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
    if not 0 <= q.px_um <= 10_000:
        raise ValueError("The size of a pixel is a number of µm")
    if not q.images:
        raise ValueError("Where are the images? Choose a folder")
    return q


def from_text(game: str, text: str, code: bytes = b"", rois: bytes = b"") -> Quest:
    """ValueError: what is wrong with it."""
    try:
        got = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise ValueError(f"{ABOUT} cannot be read: {' '.join(str(error).split())}") from None
    if not isinstance(got, dict):
        raise ValueError(f"{ABOUT} is empty")
    if unknown := set(got) - set(Quest.__dataclass_fields__) | set(got) & {"game", "code", "template"}:
        raise ValueError(f"{ABOUT}: {', '.join(sorted(map(str, unknown)))} is not known")
    try:
        size, px = (float(got.get(k) or 0) for k in ("size_px", "px_um"))
    except (TypeError, ValueError):
        raise ValueError("size_px is a number of pixels, and px_um one of µm") from None
    texts = {k: str(got[k]) for k in ("title", "question", "help", "object", "images", "files") if got.get(k) is not None}
    q = checked(Quest(game, **{"title": "", **texts}, choices=_texts(got.get("choices")), points=_texts(got.get("points")), size_px=size, px_um=px, even=got.get("even") is True, code=code, template=rois))
    if code:
        functions(code)
    if rois:
        template.from_bytes(rois)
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
    if q.kind == "place":
        out += ["# How many µm a pixel of the images is, so that the template begins at its real size. 0: not known", line("px_um", q.px_um), ""]
        if q.even:
            out += ["# Both sides of the template are the same", line("even", True), ""]
    out += [f"# A folder with images (.png, .jpg, .tif) or videos, or widefield recordings (.wid), three levels deep; or: {CAMERAS}; or: {WIDEFIELD}", line("images", q.images), "",
            f"# Only if {CODE} has the function images(): which files it gets, for example \"*.npy\"", line("files", q.files), ""]
    return "\n".join(out)


def read(shared, game: str) -> Quest:
    """ValueError: what is wrong with it. OSError: it is not there."""
    folder, more = folder_of(shared, game), []
    text = (folder / ABOUT).read_text(encoding="utf-8-sig")
    for name in (CODE, TEMPLATE):
        try:
            more.append((folder / name).read_bytes())
        except FileNotFoundError:
            more.append(b"")
    return from_text(game, text, *more)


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


def bring(shared, private=None) -> dict[str, str]:
    """Copies the quests that come with the private settings into the shared folder, if they are not there yet. {folder: what is wrong with it}"""
    private, bad = Path(private or private_folder()), {}
    try:
        there = sorted(p for p in (private / BROUGHT).iterdir() if p.is_dir())
    except OSError:  # there are none
        return bad
    for folder in there:
        if folder_of(shared, folder.name).exists():
            continue
        try:
            write(shared, _brought(private, folder), new=True)
        except FileNotFoundError as error:
            bad[folder.name] = f"{Path(error.filename or ABOUT).name} is missing in the private settings"
        except ValueError as error:
            bad[folder.name] = str(error)
    return bad


def _brought(private: Path, folder: Path) -> Quest:
    text, code = (folder / ABOUT).read_text(encoding="utf-8-sig"), folder / CODE
    try:
        got = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise ValueError(f"{ABOUT} cannot be read: {' '.join(str(error).split())}") from None
    rois = b""
    if isinstance(got, dict) and "template" in got:
        file = (private / str(got.pop("template"))).resolve()
        if not file.is_relative_to(private.resolve()):
            raise ValueError("template names a file outside of the private settings")
        rois = template.to_bytes(template.read(file))
        text = yaml.safe_dump(got, allow_unicode=True)
    return from_text(folder.name, text, code.read_bytes() if code.exists() else b"", rois)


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
    if q.template and not (folder / TEMPLATE).exists():  # it stays as it is: the answers so far belong to it
        write_bytes(folder / TEMPLATE, q.template)
    if (code or new and q.code) and not (folder / CODE).exists():
        write_bytes(folder / CODE, q.code or code_template(q.kind, q.title, code, *q.points[:1]).encode())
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

    def __init__(self, folder, rests=helpers.recording, private=None):
        """private: folder with the private settings, None: that of this computer."""
        self.folder, self.rests, self.private = folder, rests, private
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
                Path(self.folder).stat()  # not made here: a server that is away for a moment would look like a new folder
                bad = bring(self.folder, self.private)
                good, wrong = all_of(self.folder)
                found = good, {**bad, **wrong}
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
