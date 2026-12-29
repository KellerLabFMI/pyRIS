"""One question while somebody answers it.

Spines and cells: the marks are asked one after the other (`say`): it is one, it is none, one cannot tell. A yes can say at once
which shape a spine has. Then: is one missing? Each missing one is
clicked (`click`), or drawn (`draw`). Only if nothing is missing any more, places without a mark can be learned as places without a spine.

Body parts: each one is asked for. If a place is proposed, it is confirmed; otherwise, or if it is wrong, the right one is clicked. One that cannot
be seen is left out. The points on the edge of a pupil are one question: if they are wrong, the edge is clicked at some places, and an ellipse
goes through them.

Who wants to can put an outline right as well (`put`, `draw`, `shift`, `resize`, `remove`, `as_proposed`): that of the mark that is asked
about, and at the end that of any other one that was confirmed. This is no answer yet: what was corrected still has to be confirmed.

One of several answers for the whole image (quests of a lab itself): `choose`, and the image is done.

A template that is placed on the image (quests of a lab itself): `lay` puts it somewhere, as often as wanted, and a yes says that it lies right.

In a headset (vr.py) many marks are seen at once, and answered in any order: `mark`, `move`, `click`, `finish`.

`back` takes back the last thing that was done, as often as wanted.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import NamedTuple

import numpy as np
from scipy import ndimage

from . import outline, template
from .files import CLICKED, DRAWN, MOVED, NO, NOT_ASKED, RESIZED, UNSURE, YES, Answer, Question

MARK, CLICK, MISSING, DONE = "mark", "click", "missing", "done"
SPINE_UM, SPINE_PX, SPINE_Z_UM = 0.8, 4.0, 3.0  # so far a spine reaches at most from the click; the same if the size of a pixel is not known; in depth
CELL_UM, CELL_PX = 14.0, 28.0  # the diameter of a cell, if the image has none; the same if the size of a pixel is not known
EDGE = 5  # clicks on the edge of a pupil, at least
LEAST, LEAST_SPINE = 12, 4  # pixels: an outline does not get smaller
BRIGHT, RISE = 0.6, 0.02  # of the brightness of a spine above its surroundings: so bright it is up to its edge; so much brighter it may get on the way there
_EDGE_POINT = re.compile(r"pupil_\d+$")
NOWHERE = (np.nan, np.nan)


class Shape(NamedTuple):
    """An outline, or a spine, that is not as it was proposed, or that nothing had proposed."""

    at: tuple  # picture, line, pixel: where it was clicked, or its middle
    mask: np.ndarray  # as Question.marks
    how: int  # what was done to it, added up: CLICKED ...
    whole: np.ndarray | None = None  # before it was made larger or smaller: so it comes back exactly if that is undone
    steps: int = 0  # by which it was made larger


@dataclass
class _State:
    stage: str
    at: int  # number of what is asked about
    said: list  # of each mark or body part
    shapes: dict = field(default_factory=dict)  # {number: Shape} of what was corrected or added. The numbers of added ones follow those of the marks
    chosen: int = -1  # "Is one missing?": number of the one that can be corrected
    places: list = field(default_factory=list)  # pose
    edge: list = field(default_factory=list)  # of the pupil: clicks so far
    spine_shapes: dict = field(default_factory=dict)  # {number: place in SPINE_SHAPES, or UNSURE}
    whole: bool = False
    answer: str = ""  # choice
    placed: tuple = ()  # place: five numbers, see template.py


def on_ellipse(x, y, long, short, angle, n: int) -> np.ndarray:
    """[n x (x, y)] points on it, seen from its middle at equal angles: the first to the right, then clockwise, as in the training of the network
    (tools/deeplabcut/label_pupil.py)."""
    to, turn = np.arange(n) * 2 * np.pi / n, np.radians(angle)
    r = 0.5 * long * short / np.hypot(short * np.cos(to - turn), long * np.sin(to - turn))
    return np.stack([x + r * np.cos(to), y + r * np.sin(to)], 1)


class Play:
    def __init__(self, question: Question, without=(), clock=time.monotonic, ask_shape: bool = False, first=()):
        """without: body parts that are not asked about. ask_shape: a yes says which shape the spine has. first: place: where the template lies at first, if nothing is proposed."""
        self.q, self._clock, self._since = question, clock, clock()
        self.in_vr = False  # something was said in a headset
        n = len(question.places)
        self.choice, self.place = question.like == "choice", question.like == "place"
        self.pose, self._ask_shape = question.like == "pose", ask_shape and question.like == "spines"
        edge = tuple(k for k, part in enumerate(question.parts) if _EDGE_POINT.match(part)) if self.pose else ()
        edge = edge if len(edge) > 2 else ()
        self.asks: list[tuple] = [(k,) for k in range(n) if k not in edge]  # numbers of the marks or body parts that are one question
        if edge:
            self.asks.insert(0, edge)
        if self.one:
            self.asks, n = [(0,)], 1
        self.first = tuple(map(float, question.placed if len(question.placed) else first)) if self.place else ()
        if self.pose:
            self.asks = [ask for ask in self.asks if not all(question.parts[k] in without for k in ask)]
        self._s = _State(MARK, 0, [NOT_ASKED] * n, places=[NOWHERE] * n if self.pose else [], placed=self.first)
        self._before: list[_State] = []
        self._again = ""  # what is done many times in a row, like turning the wheel: it is taken back as one
        self._ask()

    # ------------------------------------------------------------------ what is asked now
    @property
    def one(self) -> bool:
        """One answer ends the image."""
        return self.choice or self.place

    @property
    def stage(self) -> str:
        return self._s.stage

    @property
    def at(self) -> int:
        """Number of the mark or body part that is asked about; of the pupil, the first point on its edge. -1: none."""
        return self.asks[self._s.at][0] if self._s.at < len(self.asks) else -1

    @property
    def asked(self) -> tuple:
        """Numbers of all marks or body parts that are asked about together: more than one only for the edge of the pupil."""
        return self.asks[self._s.at] if self._s.at < len(self.asks) else ()

    @property
    def pupil(self) -> bool:
        """The edge of the pupil is asked about."""
        return self.pose and len(self.asked) > 1

    @property
    def said(self) -> list[int]:
        return self._s.said

    @property
    def numbers(self) -> list[int]:
        """Of the marks, and after them of what was missing and has been added."""
        n = len(self.said)
        return [*range(n), *sorted(k for k in self._s.shapes if k >= n)]

    @property
    def added(self) -> list:
        """[((picture, line, pixel), mask)] of what was missing"""
        return [self._s.shapes[k][:2] for k in self.numbers[len(self.said):]]

    def is_one(self, number: int) -> bool:
        """It was confirmed, or added."""
        return number >= len(self.said) or self.said[number] == YES

    @property
    def corrected(self) -> int:
        """Number of the outline or spine that can be put right now: the one that is asked about, or the one that was clicked last. -1: none."""
        return -1 if self.pose or self.one else self.at if self.stage == MARK else self._s.chosen if self.stage == MISSING else -1

    @property
    def places(self) -> list:
        """pose: (line, pixel) that were confirmed or clicked. NaN: not yet, or it cannot be seen."""
        return self._s.places

    @property
    def edge(self) -> list:
        """pose: (line, pixel) of the clicks on the edge of the pupil so far."""
        return self._s.edge

    def ellipse(self) -> tuple | None:
        """(x, y, long axis, short axis, angle) through these clicks. None: they do not say yet where it is."""
        from ..behaviour.trackers import through  # not above: the programs for the training need only numpy
        return through(np.array(self.edge, float)[:, ::-1]) if len(self.edge) >= EDGE else None

    def outline_of(self, number: int) -> np.ndarray:
        """The mask of a mark or of an added one, as it is now."""
        return self._s.shapes[number].mask if number in self._s.shapes else self.q.marks == number + 1

    def shape_of(self, number: int) -> int:
        """Of a spine: its place in SPINE_SHAPES, UNSURE, or NOT_ASKED."""
        return self._s.spine_shapes.get(number, NOT_ASKED)

    def place_of(self, number: int) -> tuple:
        """Picture, line and pixel of a mark or of an added one, as it is now."""
        return self._s.shapes[number].at if number in self._s.shapes else tuple(map(float, self.q.places[number]))

    def is_changed(self, number: int) -> bool:
        return number in self._s.shapes

    def progress(self) -> tuple[int, int]:
        """(questions answered, all of this image)"""
        n = len(self.asks) + (not self.pose and not self.one)
        return (n if self.stage == DONE else len(self.asks) if self.stage == MISSING else self._s.at), n

    # ------------------------------------------------------------------ what the person does
    def _step(self, again: str = "", **changed) -> None:
        s = self._s
        if not again or again != self._again:
            self._before.append(s)
        self._again = again
        kept = {k: v.copy() if isinstance(v, (list, dict)) else v for k, v in vars(s).items()}
        self._s = _State(**{**kept, **changed})

    def _ask(self) -> None:
        s = self._s
        if s.at >= len(self.asks):
            s.stage = DONE if self.pose or self.one else MISSING
        elif self.pose:
            s.stage = MARK if np.isfinite(self.q.places[list(self.asks[s.at])][:, 1:]).all() else CLICK

    def _next(self) -> None:
        self._s.at += 1
        while not self.pose and self._s.at < len(self.asks) and self._s.said[self._s.at] != NOT_ASKED:  # it was answered in a headset
            self._s.at += 1
        self._s.edge = []
        self._ask()

    def say(self, answer: int, shape: int = UNSURE) -> None:
        """YES, NO or UNSURE to what is asked. Body parts: UNSURE is that it cannot be seen. Is one missing? YES is that nothing is, UNSURE that one
        cannot tell. shape: of a spine, with YES: its place in SPINE_SHAPES, or UNSURE."""
        if self.stage == DONE or self.stage == MISSING and answer == NO:
            return
        if self.choice:
            if answer == UNSURE or answer == YES and self.q.proposed:
                self.choose(self.q.proposed if answer == YES else "")
            return
        if self.place and (answer == NO or answer == YES and not self.placed):
            return
        if self.stage == MISSING:
            self._step(stage=DONE, whole=answer == YES)
            return
        numbers = self.asks[self._s.at]
        found = None
        if self.stage == CLICK and answer != UNSURE:
            found = self.ellipse() if self.pupil and answer == YES else None
            if found is None:
                return
        self._step()
        s = self._s
        if self.pose and answer == NO:
            s.stage = CLICK
            return
        if found is not None:
            points = on_ellipse(*found, len(numbers))[:, ::-1]
        for k, number in enumerate(numbers):
            s.said[number] = answer
            if self.pose:
                s.places[number] = NOWHERE if answer != YES else tuple(map(float, points[k] if found is not None else self.q.places[number][1:]))
        if self._ask_shape and answer == YES:
            s.spine_shapes[self.at] = shape
        self._next()

    def choose(self, answer: str) -> None:
        """choice: this is the answer. Empty: one cannot tell."""
        if self.choice and self.stage != DONE:
            self._step(answer=answer)
            self._s.said[0] = YES if answer else UNSURE
            self._next()

    @property
    def placed(self) -> tuple:
        """place: where the template lies now. Empty: nowhere yet."""
        return self._s.placed

    def lay(self, placed, again: str = "") -> None:
        """place: the template lies there now. again: what is done many times in a row has the same word, and is taken back as one."""
        if self.place and self.stage != DONE and template.is_place(placed):
            self._step(again, placed=tuple(map(float, placed)))

    def click(self, picture: int, y: float, x: float) -> None:
        """In the image: the right place of a body part, a place on the edge of the pupil, or a spine or cell that is missing."""
        if self.stage == DONE or self.one or not self.pose and self.there(picture, y, x) >= 0:
            return
        if not self.pose:
            self._change(len(self.numbers), (picture, y, x), self.grown(picture, y, x), CLICKED)
            return
        self._step()
        s = self._s
        if self.pupil:
            s.stage = CLICK
            s.edge.append((float(y), float(x)))
        else:
            s.said[self.at] = YES
            s.places[self.at] = (float(y), float(x))
            self._next()

    def there(self, picture: int, y: float, x: float) -> int:
        """Number of the mark that was confirmed, or of the one that was added, at this place. -1: none is there, so one may be missing."""
        at = tuple(int(np.clip(round(v), 0, n - 1)) for v, n in zip((picture, y, x), self.q.image.shape))[self.q.like != "spines":]
        return next((k for k in reversed(self.numbers) if self.is_one(k) and self.outline_of(k)[at]), -1)

    def near(self, picture: int, y: float, x: float) -> int:
        """The same for who wants to take hold of it: a spine is small, so the next one that is not far away."""
        ones = [k for k in self.numbers if self.is_one(k)]
        if self.q.like != "spines" or not ones:
            return self.there(picture, y, x)
        away = np.linalg.norm((np.array([self.place_of(k) for k in ones]) - (picture, y, x)) / self.reach(), axis=1)
        return ones[int(away.argmin())] if away.min() <= 2 else -1

    # ------------------------------------------------------------------ what can be put right
    def put(self, picture: int, y: float, x: float) -> None:
        """A click. While a mark is asked about: its outline is drawn anew from there, the spine is there. While one looks for what is missing: another one
        can be corrected from now on, or the same one is drawn anew; where none is, one is added."""
        if self.pose or self.choice or self.stage == MISSING and self.there(picture, y, x) < 0:
            self.click(picture, y, x)
        elif self.stage == MISSING and (number := self.there(picture, y, x)) != self.corrected:
            self._step(chosen=number)
        elif (number := self.corrected) >= 0:
            self._change(number, (picture, y, x), self.grown(picture, y, x, number), CLICKED)

    def draw(self, mask: np.ndarray, picture: int = 0) -> None:
        """An outline by hand: of what is corrected now, or of one that is missing. mask: [line, pixel]. A spine has it in each depth in which it is bright."""
        if self.stage not in (MARK, MISSING) or self.pose or self.choice or not mask.any():
            return
        if self.q.like == "spines":
            deep = self._bright((picture, *(round(v) for v in ndimage.center_of_mass(mask)))).any((1, 2))
            deep[picture] = True
            mask = mask & deep[:, None, None]
        number = self.at if self.stage == MARK else self._drawn_over(mask)
        self._change(number, (picture, *ndimage.center_of_mass(mask)[-2:]), mask, DRAWN)

    def _drawn_over(self, mask: np.ndarray) -> int:
        """Number of the one of which this is a new outline: both have more than a third in common. Or else the next free number: it is another one."""
        for k in self.numbers:
            if self.is_one(k) and 3 * ((old := self.outline_of(k)) & mask).sum() > (old | mask).sum():
                return k
        return len(self.numbers)

    def shift(self, lines: int, pixels: int, number: int = -1, go_on: bool = False) -> None:
        """What is corrected now, or this number, is so much further down and to the right. go_on: it is taken back together with the shift before."""
        number = self.corrected if number < 0 else number
        if number < 0 or not (lines or pixels):
            return
        d, y, x = self.place_of(number)
        h, w = self.q.image.shape[1:]
        y, x = float(np.clip(y + lines, 0, h - 1)), float(np.clip(x + pixels, 0, w - 1))
        by_hand = number in self._s.shapes and self._s.shapes[number].how & (DRAWN | RESIZED)
        mask = self.grown(round(d), y, x, number) if self.q.like == "spines" and not by_hand else shifted(self.outline_of(number), lines, pixels)
        if mask.any():
            self._change(number, (d, y, x), mask, MOVED, f"shift {number}" if go_on else "")

    def resize(self, steps: int) -> None:
        """The outline that is corrected now goes out (or in: below 0) by about one pixel for each step, but not over another one. A spine: in each of its depths."""
        number = self.corrected
        if number < 0:
            return
        shape = self._s.shapes.get(number)
        base, before = (shape.whole, shape.steps) if shape is not None and shape.whole is not None else (self.outline_of(number), 0)
        mask = widened(base, before + steps, 1 / self.q.aspect) & (base | ~self._others(number))
        if mask.sum() >= (LEAST_SPINE if self.q.like == "spines" else LEAST):
            self._change(number, self.place_of(number), mask, RESIZED, f"resize {number}")
            self._s.shapes[number] = self._s.shapes[number]._replace(whole=base, steps=before + steps)

    def remove(self) -> None:
        """What is corrected now is none. The mark that is asked about: the same as the answer no."""
        number, n = self.corrected, len(self.said)
        if number < 0:
            return
        if self.stage == MARK:
            self.say(NO)
            return
        self._step(chosen=-1)
        s = self._s
        s.spine_shapes.pop(number, None)
        if number < n:
            s.shapes.pop(number, None)
            s.said[number] = NO
        else:
            self._forget(number)

    def name_shape(self, shape: int, number: int = -1) -> None:
        """This spine has this shape (its place in SPINE_SHAPES), or UNSURE. Without a number: the one that was clicked last, while one looks for what is missing.
        A mark that has a shape is a spine."""
        number = number if number >= 0 else self.corrected if self.stage == MISSING else -1
        if not self._ask_shape or self.stage == DONE or number not in self.numbers:
            return
        self._step(f"shape {number}")
        if number < len(self.said):
            self._answered(number, YES)
        self._s.spine_shapes[number] = shape

    def as_proposed(self) -> None:
        """The outline or place of the mark, or the place of the template, as it was before anybody corrected it."""
        if self.place:
            if self.first and self.placed != self.first:
                self.lay(self.first)
            return
        if 0 <= self.corrected < len(self.said) and self.is_changed(self.corrected):
            number = self.corrected
            self._step()
            del self._s.shapes[number]

    # ------------------------------------------------------------------ all marks at once, in any order (not for body parts)
    def mark(self, number: int, answer: int) -> None:
        """YES, NO, UNSURE to this mark. One that was added: NO takes it away."""
        if self.stage == DONE or number not in self.numbers or number >= len(self.said) and answer != NO:
            return
        self._step(chosen=-1)
        s = self._s
        if number >= len(s.said):
            self._forget(number)
            return
        self._answered(number, answer)

    def _answered(self, number: int, answer: int) -> None:
        s = self._s
        s.said[number] = answer
        if self._ask_shape and answer == YES:
            s.spine_shapes.setdefault(number, UNSURE)
        else:
            s.spine_shapes.pop(number, None)
        s.at = next((k for k, said in enumerate(s.said) if said == NOT_ASKED), len(self.asks))
        s.stage = MARK if s.at < len(self.asks) else MISSING

    def move(self, number: int, picture: int, y: float, x: float) -> None:
        """This mark is a spine or a cell, and it is there."""
        if self.stage != DONE and number in self.numbers:
            self._change(number, (picture, y, x), self.grown(picture, y, x, number), CLICKED)
            if number < len(self.said):
                self._answered(number, YES)

    def finish(self, whole: bool) -> None:
        """Marks without an answer are left out of the training. whole: nothing is missing."""
        if self.stage != DONE:
            self._step(stage=DONE, whole=whole)

    def _forget(self, number: int) -> None:
        """One that was added. The numbers of those that were added later move up."""
        s = self._s
        for name in ("shapes", "spine_shapes"):
            setattr(s, name, {k - (k > number): shape for k, shape in getattr(s, name).items() if k != number})

    def _change(self, number: int, at: tuple, mask: np.ndarray, how: int, again: str = "") -> None:
        old = self._s.shapes[number].how if number in self._s.shapes else 0
        self._step(again)
        self._s.shapes[number] = Shape(tuple(map(float, at)), mask, how if how in (CLICKED, DRAWN) else old | how)  # drawn anew: nothing is left of it
        if self.stage == MISSING:
            self._s.chosen = number

    def back(self) -> bool:
        """False if there is nothing to take back."""
        self._again = ""
        if not self._before:
            return False
        self._s = self._before.pop()
        return True

    @property
    def can_go_back(self) -> bool:
        return bool(self._before)

    # ------------------------------------------------------------------ masks
    def reach(self) -> np.ndarray:
        """In pixels (depth, line, pixel): so far a spine goes from its middle, at most."""
        q = self.q
        if min(q.um) > 0:
            step = float(np.abs(np.diff(q.z_um)).mean()) if len(q.z_um) > 1 else 0.0
            return np.array([max(1.0, SPINE_Z_UM / step) if step else 1.0, *(SPINE_UM / np.array(q.um))])
        return np.array([1.0, SPINE_PX * np.sqrt(q.aspect), SPINE_PX / np.sqrt(q.aspect)])

    def across(self) -> float:
        """The usual diameter of the cells in this image, in widths of a pixel: that of the marks which the edge of the image does not cut."""
        q = self.q
        sizes = np.bincount(q.marks.ravel())
        sizes[np.concatenate([[0], q.marks[0], q.marks[-1], q.marks[:, 0], q.marks[:, -1]])] = 0
        sizes = sizes[sizes >= LEAST]
        if len(sizes):
            return float(np.median(2 * np.sqrt(sizes / (np.pi * q.aspect))))
        if q.across_px > 0:
            return q.across_px
        return CELL_UM / q.um[1] if min(q.um) > 0 else CELL_PX

    def _others(self, number: int) -> np.ndarray:
        """What belongs to other cells: those that were confirmed or added."""
        s = self._s
        out = np.isin(self.q.marks, [k + 1 for k, said in enumerate(s.said) if said == YES and k != number and k not in s.shapes])
        for k, shape in s.shapes.items():
            if k != number and self.is_one(k):
                out |= shape.mask
        return out

    def grown(self, picture: int, y: float, x: float, number: int = -1) -> np.ndarray:
        """What belongs to a clicked place: a mark there that was not asked about. Or else, for a cell, what is inside of the outline that expands from there
        (outline.py), without what belongs to others; for a spine, what is filled from there (_bright), not further away than reach(). number: what it
        is for, if it is not a new one."""
        q = self.q
        at = tuple(int(np.clip(round(v), 0, n - 1)) for v, n in zip((picture, y, x), q.image.shape))[q.like != "spines":]
        if (not_asked := int(q.marks[at])) > len(q.places):
            return q.marks == not_asked
        return self._cell(at, (y, x), number) if q.like == "cells" else self._bright(at)

    def _cell(self, at: tuple, click: tuple, number: int) -> np.ndarray:
        q = self.q
        found = outline.around(q.image, q.hints / np.float32(127) if q.hints.size else None, click, self.across(), 1 / q.aspect)
        parts, _ = ndimage.label(found & ~self._others(number))
        left = parts == parts[at]
        return left if parts[at] and left.sum() >= LEAST else found  # a click in another cell: the later one counts there

    def _bright(self, at: tuple) -> np.ndarray:
        """It spreads from the brightest place beside the click to all sides, as long as it does not get brighter again: so it ends at its own edge, and in the
        dip before a dendrite or another spine, although that is brighter. On made-up spines of known size it had 0.64 of its area in common with them, in place
        of 0.49 for all that is bright and connected; close to a dendrite 0.55 in place of 0.32."""
        image, reach = np.asarray(self.q.image, np.float32), self.reach()
        around = tuple(slice(max(0, int(c - 2 * r)), int(c + 2 * r) + 2) for c, r in zip(at, reach))
        away = sum(((g + s.start - c) / r) ** 2 for g, s, c, r in zip(np.ogrid[tuple(slice(0, len(range(n)[s])) for s, n in zip(around, image.shape))], around, at, reach))
        smooth = ndimage.gaussian_filter(image, [0, *(np.clip(0.12 * reach[1:], 0.3, 1.5))])[around]
        first = np.unravel_index(np.where(away <= 0.1, smooth, -np.inf).argmax(), smooth.shape)
        ground = float(np.percentile(smooth[away <= 4], 20))
        high = float(smooth[first]) - ground
        bright = (away <= 1) & (smooth >= ground + BRIGHT * high)
        found, beside = np.zeros(smooth.shape, bool), ndimage.generate_binary_structure(3, 1)
        found[first] = more = True
        while np.any(more):
            reached = ndimage.grey_dilation(np.where(found, smooth, -np.inf), footprint=beside)
            more = bright & ~found & (smooth <= reached + RISE * high)
            found |= more
        out = np.zeros(image.shape, bool)
        out[around] = found if found.sum() >= LEAST_SPINE else away <= 0.35  # nothing stands out there: a round one
        return out

    # ------------------------------------------------------------------ the end
    def answer(self, by: str) -> Answer:
        q, s = self.q, self._s
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        took = round(self._clock() - self._since, 1)
        said = np.array(s.said, np.int8)
        if self.pose:
            return Answer(said, places=np.array(s.places, np.float32).reshape(-1, 2), parts=q.parts, by=by, at=now, seconds=took)
        if self.choice:
            return Answer(said, chosen=s.answer, by=by, at=now, seconds=took)
        if self.place:
            return Answer(said, placed=np.array(s.placed if s.said[0] == YES else [], float), by=by, at=now, seconds=took)
        n, last = len(s.said), len(self.numbers)
        marks, left_out = np.zeros(q.marks.shape, np.int32), q.marks > n
        for k in sorted(range(n), key=lambda k: k not in s.shapes):  # where two overlap, what a person has put right counts more
            here = self.outline_of(k)
            if s.said[k] == YES:
                marks[here & (marks == 0)] = k + 1
            elif s.said[k] in (UNSURE, NOT_ASKED):
                left_out |= here | (q.marks == k + 1)
        for k in range(n, last):
            marks[s.shapes[k].mask & (marks == 0)] = k + 1
        if len(q.way):
            from .vr import around_way
            left_out |= around_way(q) == 0  # nobody has seen it
        left_out &= marks == 0
        how, clicks = np.zeros(last, np.int8), np.full((last, 3), np.nan, np.float32)
        for k, shape in s.shapes.items():
            if self.is_one(k):
                how[k] = shape.how
                if shape.how & CLICKED:
                    clicks[k] = shape.at
        shapes = np.array([s.spine_shapes.get(k, NOT_ASKED) for k in range(last)] if self._ask_shape else [], np.int8)
        return Answer(said, marks, left_out, s.whole, np.array([at for at, _ in self.added], np.float32).reshape(-1, 3), how, clicks, spine_shapes=shapes, by=by, seen="vr" if self.in_vr else "", at=now, seconds=took)


def shifted(mask: np.ndarray, lines: int, pixels: int) -> np.ndarray:
    """[line, pixel], or the same in each depth. What goes over the edge of the image is gone."""
    h, w = mask.shape[-2:]
    out = np.zeros_like(mask)
    if abs(lines) < h and abs(pixels) < w:
        out[..., max(0, lines):h + min(0, lines), max(0, pixels):w + min(0, pixels)] = mask[..., max(0, -lines):h + min(0, -lines), max(0, -pixels):w + min(0, -pixels)]
    return out


def widened(mask: np.ndarray, by: float, high: float = 1.0) -> np.ndarray:
    """[line, pixel], or each depth by itself. Its edge is so many pixels further out; below 0: further in. high: height of a line, in widths of a pixel."""
    if not by or not mask.any():
        return mask.copy()
    size, far = (*[1e6] * (mask.ndim - 2), high, 1.0), abs(by) * max(1.0, high) ** 0.5  # the other depths are far away
    if by > 0:
        return ndimage.distance_transform_edt(~mask, size) <= far
    return ndimage.distance_transform_edt(np.pad(mask, 1), size)[(slice(1, -1),) * mask.ndim] > far
