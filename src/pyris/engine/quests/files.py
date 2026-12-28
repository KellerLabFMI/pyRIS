"""The files of the Quests, in a folder that all setups share:

  <folder>/<game>/<setup>/<question>.npz            an image with what is proposed in it. Made once, never changed
  <folder>/<game>/<setup>/<question>.<person>.npz   what this person has answered. Answered again, it is replaced

game is spines, cells or pose, or a quest of the lab itself, choice-..., pose-..., cells-... or place-... (own.py). The name of a question is that of the recording, two underscores and a number: so a look at the names in a
folder is enough to know how many images of each recording were answered, and by whom. Answers by "program" are labels to start with, for example what
several searches agree on: people are asked all the same, and what a person says counts more.

The programs that train networks read the same files, so only numpy is needed here. All arrays are [line, pixel], with the picture
(or depth) before them; places are in pixels, the middle of the first one is 0.
"""

from __future__ import annotations

import io
import os
import re
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple
from zipfile import BadZipFile

import numpy as np

from ..savefile import write_bytes

GAMES = ("spines", "cells", "pose")
OWN = ("choice", "pose", "cells", "place")  # what the quests of a lab itself can be like: the first part of their names, see own.py
_OWN = re.compile(rf"({'|'.join(OWN)})-[A-Za-z0-9][\w-]*")
YES, NO, UNSURE, NOT_ASKED = 1, 0, -1, -2
CLICKED, DRAWN, MOVED, RESIZED = 1, 2, 4, 8  # how an outline came about (Answer.how), added up. 0: as it was proposed
END = ".npz"
PROGRAM = "program"  # as the one who answers: no person
IN_VR = "-vr"  # at the end of a name: this person has answered in a headset (vr.py). So both ways can be compared, also for one person and one image
LONG = 1000  # spines: from this number on, a question shows a longer piece of a dendrite. Only for the headset


def like(game: str) -> str:
    """spines, cells, pose, choice or place: how it is played, saved and learned. ValueError: there is no such game."""
    if game in GAMES:
        return game
    if _OWN.fullmatch(game):
        return game.partition("-")[0]
    raise ValueError(f"There is no quest {game}")


def games_in(folder) -> tuple[str, ...]:
    """Those of pyRIS, and those of the lab itself that have questions or networks in this folder."""
    try:
        return *GAMES, *sorted(e.name for e in os.scandir(folder) if _OWN.fullmatch(e.name) and e.is_dir())
    except OSError:
        return GAMES


def _none(*shape, kind=np.float32):
    return field(default_factory=lambda: np.zeros(shape, kind))


@dataclass
class Question:
    """An image and what is asked about in it."""

    game: str
    setup: str
    recording: str  # its name, without its folder
    image: np.ndarray  # [picture, line, pixel]. spines: the depths, one after the other; cells: see kinds; pose: one image of the camera
    kinds: tuple = ()  # what each picture is. cells: max, mean, activity; sum: all three in one (cells.picture)
    um: tuple = (0.0, 0.0)  # height and width of a pixel; 0: not known
    aspect: float = 1.0  # width / height of a pixel on the screen
    z_um: np.ndarray = _none(0)  # spines: the depth of each picture
    # Numbered mask of what is proposed, 0: nothing. cells [line, pixel], spines [depth, line, pixel]. 1 to n belong to `places`; higher ones, at the edge
    # of the image or more than a person likes to answer, are not asked about
    marks: np.ndarray = _none(0, 0, kind=np.uint16)
    places: np.ndarray = _none(0, 3)  # of each mark, or of each body part: picture, line, pixel. NaN: nothing is proposed
    sure: np.ndarray = _none(0)  # how sure the network is of each, 0 to 1
    upright: np.ndarray = _none(0, kind=bool)  # spines: of each mark, whether it is a bright spot on a dendrite (upright.py) and not what a network has found
    parts: tuple = ()  # pose: the body parts
    # spines: what is around the image, more depths and more to each side, for the views from the side (twophoton/sideviews.py). [averaged, deconvolved; depth,
    # line, pixel]; without the second one if it could not be made. Only to look at: no network learns from it
    sides: np.ndarray = _none(0, 0, 0, 0, kind=np.int16)
    sides_um: tuple = ()  # z, y, x of a voxel of it
    sides_from: tuple = ()  # µm in z, y, x from its corner to that of the image
    sides_made: str = ""  # how it was deconvolved, or why not
    # spines, a longer piece of a dendrite: its way through the image, [place, (picture, line, pixel)]. Only what is around it is shown and judged
    way: np.ndarray = _none(0, 3)
    # cells: what a network said about each pixel, [direction to the middle of its cell along lines, along pixels, how likely it belongs to one; line, pixel],
    # 127 is 1. For the outline after a click (outline.py)
    hints: np.ndarray = _none(0, 0, 0, kind=np.int8)
    traces: np.ndarray = _none(0, 0)  # cells: the brightness of each mark over time
    trace_hz: float = 0.0
    made: str = ""  # with what the proposals were made
    place: str = ""  # the same for recordings of the same cells: a network is never tested with what it has learned from
    stage_um: tuple = ()  # where the stage was, x and y
    # quests of a lab itself
    title: str = ""  # another question than the usual one of the quest
    choices: tuple = ()  # choice: other answers than those of the quest
    proposed: str = ""  # choice: what the network says; how sure it is, is in `sure`
    placed: np.ndarray = _none(0)  # place: where the network puts the template (template.py), five numbers. Empty: nothing is proposed
    across_px: float = 0.0  # cells: how large one is about, 0: not known
    name: str = ""

    def __post_init__(self):
        if np.ndim(self.image) != 3 or not np.size(self.image):
            raise ValueError("This is not a question for the Quests.")
        n, kind = len(self.places), self.like
        if len(self.sure) != n and kind not in ("choice", "place"):
            self.sure = np.full(n, np.nan, np.float32)
        if len(self.upright) != n:
            self.upright = np.zeros(n, bool)
        if kind == "pose" and len(self.parts) != n:
            raise ValueError("There is not one place for each body part.")
        if kind in ("spines", "cells") and self.marks.shape != (self.image.shape if kind == "spines" else self.image.shape[1:]):
            self.marks = np.zeros(self.image.shape if kind == "spines" else self.image.shape[1:], np.uint16)

    @property
    def like(self) -> str:
        """How it is played: that of the game, also of a quest of the lab itself."""
        return like(self.game)

    @property
    def own(self) -> bool:
        return self.game not in GAMES

    views = None  # spines: sideviews.Sides, once desk.py or the page has made it. Not written

    def look_from_the_side(self):
        """The views from the side, or None. Takes a few tenths of a second at first."""
        if self.views is None and self.sides.size:
            from ..twophoton import sideviews
            self.views = sideviews.Sides(dict(zip(("averaged", "deconvolved"), self.sides)), self.sides_um)
        return self.views

    def picture(self, kind: str) -> np.ndarray:
        """One of the pictures, or the mean of all if there is none of this kind."""
        return self.image[self.kinds.index(kind)] if kind in self.kinds else self.image.mean(0)


@dataclass
class Answer:
    """What one person says about a question."""

    said: np.ndarray  # of each mark or body part: YES (it is one, it is there), NO, UNSURE, NOT_ASKED
    marks: np.ndarray = _none(0, 0, kind=np.int32)  # numbered mask of all that is there: marks that were confirmed or drawn anew, and what was added
    left_out: np.ndarray = _none(0, 0, kind=bool)  # where the person could not tell: not to be learned
    whole: bool = False  # nothing is missing: where no mark is, there is nothing
    added: np.ndarray = _none(0, 3)  # places that were clicked: picture, line, pixel
    # Of each number in `marks`: what a person did to its outline, and the last click inside of it (picture, line, pixel; NaN: none). The question still has
    # what was proposed. So one can see whether outlines by people make a network better, and try other ways to find an outline after a click
    how: np.ndarray = _none(0, kind=np.int8)
    clicks: np.ndarray = _none(0, 3)
    places: np.ndarray = _none(0, 2)  # pose: line and pixel of each body part. NaN: it cannot be seen
    parts: tuple = ()
    chosen: str = ""  # choice: the answer. Empty: the person could not tell
    placed: np.ndarray = _none(0, kind=np.float64)  # place: where the template lies (template.py), five numbers. Empty: the person could not tell
    # spines: which shape each number in `marks` has: place in shapes.SPINE_SHAPES, UNSURE or NOT_ASKED. Empty in answers from before it was asked
    spine_shapes: np.ndarray = _none(0, kind=np.int8)
    by: str = ""
    seen: str = ""  # how: "vr" in a headset, or else on the screen
    at: str = ""  # when
    seconds: float = 0.0  # it took


# ------------------------------------------------------------------ reading and writing
_SMALL = {np.dtype(np.float64): np.float32, np.dtype(np.int64): np.int32}


def _pack(thing) -> bytes:
    arrays = {}
    for key in thing.__dataclass_fields__:
        value = getattr(thing, key)
        arrays[key] = value.astype(_SMALL.get(value.dtype, value.dtype)) if isinstance(value, np.ndarray) else np.asarray(value)
    out = io.BytesIO()
    np.savez_compressed(out, **arrays)
    return out.getvalue()


_DAMAGED = ValueError, KeyError, TypeError, EOFError, BadZipFile, zlib.error


def _unpack(kind, file):
    file = Path(file)
    try:
        with np.load(io.BytesIO(file.read_bytes()), allow_pickle=False) as f:
            got = {key: f[key] for key in f.files if key in kind.__dataclass_fields__}
        for key in ("kinds", "parts", "choices", "um", "stage_um", "sides_um", "sides_from"):
            if key in got:
                got[key] = tuple(v.item() for v in got[key])
        return kind(**{key: value.item() if isinstance(value, np.ndarray) and value.ndim == 0 else value for key, value in got.items()})
    except _DAMAGED as error:
        raise ValueError(f"{file.name} cannot be read: {error}") from None


def read(file) -> Question:
    file = Path(file)
    q = _unpack(Question, file)
    q.name = file.name.split(".")[0]
    return q


def glance(file, *fields) -> tuple:
    """Some short fields of a question, without reading its images."""
    try:
        with np.load(file, allow_pickle=False) as f:
            return tuple(v.item() if v.ndim == 0 else tuple(v.tolist()) for v in map(f.__getitem__, fields))
    except _DAMAGED as error:
        raise ValueError(f"{Path(file).name} cannot be read: {error}") from None


def read_answer(file) -> Answer:
    return _unpack(Answer, file)


def person_name(words: str) -> str:
    """As it stands in the names of the files: letters, digits, - and _."""
    name = re.sub(r"[^\w-]+", "-", str(words).strip()).strip("-")[:40]
    return name if name and name.lower() != PROGRAM else "somebody"


def name_in_vr(words: str) -> str:
    """The same person with a headset."""
    return person_name(words)[:40 - len(IN_VR)] + IN_VR


def name_for(recording: str, number: int) -> str:
    name = re.sub(r"[^\w-]+", "-", recording).strip("-")[:80]
    return f"{name}__{number:03d}"


def recording_of(name: str) -> str:
    return name.rpartition("__")[0] or name


def write(folder, q: Question) -> Path:
    """Into the shared folder. One that is there already stays as it is: somebody may have answered it."""
    file = Path(folder) / q.game / q.setup / (q.name + END)
    return file if file.exists() else write_bytes(file, _pack(q))


def write_answer(folder, q: Question, a: Answer) -> Path:
    """The question comes first, if it is not there yet, so that whoever finds an answer finds what was asked."""
    file = write(folder, q)
    return write_bytes(file.with_name(f"{q.name}.{PROGRAM if a.by == PROGRAM else person_name(a.by)}{END}"), _pack(a))


# ------------------------------------------------------------------ what there is
class Entry(NamedTuple):
    """A question, as the names of the files tell it."""

    setup: str
    name: str
    folder: str  # in which its file is
    by: frozenset = frozenset()  # the people who have answered it
    started: bool = False  # there are labels by a program

    @property
    def recording(self) -> str:
        return recording_of(self.name)

    @property
    def long(self) -> bool:
        """Spines: it shows a longer piece of a dendrite."""
        number = self.name.rpartition("__")[2]
        return number.isdecimal() and int(number) >= LONG

    @property
    def file(self) -> Path:
        return Path(self.folder) / (self.name + END)

    def answer_of(self, person: str) -> Path:
        return Path(self.folder) / f"{self.name}.{person}{END}"


def look(folder, game: str) -> dict[tuple[str, str], Entry]:
    """All questions of a game in this folder, {(setup, question): Entry}. An empty dict if the folder is not there."""
    out: dict[tuple[str, str], Entry] = {}
    top = Path(folder) / game
    try:
        setups = [e for e in os.scandir(top) if e.is_dir() and e.name != "networks"]
    except OSError:
        return out
    for s in setups:
        asked, by = set(), {}
        for e in os.scandir(s.path):
            name, *rest = e.name.split(".")
            if rest == ["npz"]:
                asked.add(name)
            elif len(rest) == 2 and rest[1] == "npz":
                by.setdefault(name, set()).add(rest[0])
        for name in asked:
            who = by.get(name, set())
            out[s.name, name] = Entry(s.name, name, s.path, frozenset(who - {PROGRAM}), PROGRAM in who)
    return out


def hand_in(kept, folder, rests=lambda: False) -> int:
    """Answers that were kept in a folder of this computer, because the shared one could not be used, go there now. rests(): not at this moment. Gives how
    many images it were."""
    n = 0
    for game in games_in(kept):
        for e in look(kept, game).values():
            if rests():
                return n
            try:
                q, answers = read(e.file), {file: read_answer(file) for file in map(e.answer_of, e.by)}
            except ValueError:  # damaged: it stays where it is
                continue
            q.setup = e.setup
            for file, answer in answers.items():
                write_answer(folder, q, answer)
                file.unlink()
            e.file.unlink()
            n += 1
    return n


def answered(folder, game: str):
    """For a training: (question, [answers, the newest first]) of all that were answered. A program's answer comes only if there is none of a person. A
    file that cannot be read is left out."""
    for e in sorted(look(folder, game).values()):
        answers = []
        for person in e.by or (PROGRAM,) * e.started:
            try:
                answers.append(read_answer(e.answer_of(person)))
            except (OSError, ValueError):
                continue
        if answers:
            try:
                yield read(e.file), sorted(answers, key=lambda a: a.at, reverse=True)
            except (OSError, ValueError):
                continue
