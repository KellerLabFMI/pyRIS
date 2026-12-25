"""One question while somebody answers it.

Spines and cells: the marks are asked one after the other (`say`): it is one, it is none, one cannot tell. Then: is one missing? Each missing one is
clicked (`click`), or drawn (`draw`). Only if nothing is missing any more, places without a mark can be learned as places without a spine.

Body parts: each one is asked for. If a place is proposed, it is confirmed; otherwise, or if it is wrong, the right one is clicked. One that cannot
be seen is left out. The points on the edge of a pupil are one question: if they are wrong, the edge is clicked at some places, and an ellipse
goes through them.

`back` takes back the last thing that was done, as often as wanted.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

import numpy as np
from scipy import ndimage

from .files import NO, NOT_ASKED, UNSURE, YES, Answer, Question

MARK, CLICK, MISSING, DONE = "mark", "click", "missing", "done"
CELL_UM, SPINE_UM = 7.0, 0.8  # so far a cell or a spine reaches at most from the click
CELL_PX, SPINE_PX = 10.0, 4.0  # the same if the size of a pixel is not known
SPINE_Z_UM = 3.0
EDGE = 5  # clicks on the edge of a pupil, at least
_EDGE_POINT = re.compile(r"pupil_\d+$")
NOWHERE = (np.nan, np.nan)


@dataclass
class _State:
    stage: str
    at: int  # number of what is asked about
    said: list  # of each mark or body part
    shapes: dict = field(default_factory=dict)  # {number of a mark: outline that was drawn instead, a mask}
    added: list = field(default_factory=list)  # [((picture, line, pixel), mask)]
    places: list = field(default_factory=list)  # pose
    edge: list = field(default_factory=list)  # of the pupil: clicks so far
    whole: bool = False


def on_ellipse(x, y, long, short, angle, n: int) -> np.ndarray:
    """[n x (x, y)] points on it, seen from its middle at equal angles: the first to the right, then clockwise, as in the training of the network
    (tools/deeplabcut/label_pupil.py)."""
    to, turn = np.arange(n) * 2 * np.pi / n, np.radians(angle)
    r = 0.5 * long * short / np.hypot(short * np.cos(to - turn), long * np.sin(to - turn))
    return np.stack([x + r * np.cos(to), y + r * np.sin(to)], 1)


class Play:
    def __init__(self, question: Question, without=(), clock=time.monotonic):
        """without: body parts that are not asked about."""
        self.q, self._clock, self._since = question, clock, clock()
        n = len(question.places)
        self.pose = question.game == "pose"
        edge = tuple(k for k, part in enumerate(question.parts) if _EDGE_POINT.match(part)) if self.pose else ()
        edge = edge if len(edge) > 2 else ()
        self.asks: list[tuple] = [(k,) for k in range(n) if k not in edge]  # numbers of the marks or body parts that are one question
        if edge:
            self.asks.insert(0, edge)
        if self.pose:
            self.asks = [ask for ask in self.asks if not all(question.parts[k] in without for k in ask)]
        self._s = _State(MARK, 0, [NOT_ASKED] * n, places=[NOWHERE] * n if self.pose else [])
        self._before: list[_State] = []
        self._ask()

    # ------------------------------------------------------------------ what is asked now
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
    def added(self) -> list:
        return self._s.added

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

    def outline_of(self, number: int) -> np.ndarray | None:
        """The mask that was drawn in place of the proposed one."""
        return self._s.shapes.get(number)

    def progress(self) -> tuple[int, int]:
        """(questions answered, all of this image)"""
        n = len(self.asks) + (not self.pose)
        return (n if self.stage == DONE else len(self.asks) if self.stage == MISSING else self._s.at), n

    # ------------------------------------------------------------------ what the person does
    def _step(self, **changed) -> None:
        s = self._s
        self._before.append(s)
        kept = {k: v.copy() if isinstance(v, (list, dict)) else v for k, v in vars(s).items()}
        self._s = _State(**{**kept, **changed})

    def _ask(self) -> None:
        s = self._s
        if s.at >= len(self.asks):
            s.stage = DONE if self.pose else MISSING
        elif self.pose:
            s.stage = MARK if np.isfinite(self.q.places[list(self.asks[s.at])][:, 1:]).all() else CLICK

    def _next(self) -> None:
        self._s.at += 1
        self._s.edge = []
        self._ask()

    def say(self, answer: int) -> None:
        """YES, NO or UNSURE to what is asked. Body parts: UNSURE is that it cannot be seen. Is one missing? YES is that nothing is, UNSURE that one
        cannot tell."""
        if self.stage == DONE or self.stage == MISSING and answer == NO:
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
        self._next()

    def click(self, picture: int, y: float, x: float) -> None:
        """In the image: the right place of a body part, a place on the edge of the pupil, or a spine or cell that is missing."""
        if self.stage == DONE or not self.pose and self._is_there(picture, y, x):
            return
        self._step()
        s = self._s
        if self.pupil:
            s.stage = CLICK
            s.edge.append((float(y), float(x)))
        elif self.pose:
            s.said[self.at] = YES
            s.places[self.at] = (float(y), float(x))
            self._next()
        else:
            s.added.append(((float(picture), float(y), float(x)), self.grown(picture, y, x)))

    def _is_there(self, picture: int, y: float, x: float) -> bool:
        """At this place is a mark that was confirmed, or one that was added: it is not missing."""
        q, s = self.q, self._s
        at = tuple(int(np.clip(round(v), 0, n - 1)) for v, n in zip((picture, y, x), q.image.shape))[q.game != "spines":]
        number = int(q.marks[at]) - 1
        return (0 <= number < len(s.said) and s.said[number] == YES and number not in s.shapes
                or any(s.said[k] == YES and mask[at] for k, mask in s.shapes.items()) or any(mask[at] for _, mask in s.added))

    def draw(self, mask: np.ndarray, picture: int = 0) -> None:
        """An outline by hand: of the mark that is asked about, or of one that is missing. mask: [line, pixel]"""
        if self.stage == DONE or self.pose or not mask.any():
            return
        if self.q.game == "spines":
            whole = np.zeros(self.q.image.shape, bool)
            whole[picture] = mask
            mask = whole
        number = self.at if self.stage == MARK else None
        self._step()
        if number is not None:
            self._s.shapes[number] = mask
            self._s.said[number] = YES
            self._next()
        else:
            y, x = ndimage.center_of_mass(mask)[-2:]
            self._s.added.append(((float(picture), float(y), float(x)), mask))

    def back(self) -> bool:
        """False if there is nothing to take back."""
        if not self._before:
            return False
        self._s = self._before.pop()
        return True

    # ------------------------------------------------------------------ masks
    def reach(self) -> np.ndarray:
        """In pixels (depth, line, pixel): so far a spine or a cell goes from its middle, at most."""
        q = self.q
        spines = q.game == "spines"
        if min(q.um) > 0:
            step = float(np.abs(np.diff(q.z_um)).mean()) if spines and len(q.z_um) > 1 else 0.0
            return np.array([max(1.0, SPINE_Z_UM / step) if step else 1.0, *((SPINE_UM if spines else CELL_UM) / np.array(q.um))])
        r = SPINE_PX if spines else CELL_PX
        return np.array([1.0, r * np.sqrt(q.aspect), r / np.sqrt(q.aspect)])

    def grown(self, picture: int, y: float, x: float) -> np.ndarray:
        """What belongs to a clicked place: a mark there that was not asked about. Or else all that is bright and connected with it, not further away than
        reach(). For the cells it is looked for in the picture that was clicked."""
        q, spines = self.q, self.q.game == "spines"
        image = np.asarray(q.image if spines else q.image[picture][None], np.float32)
        at = tuple(int(np.clip(round(v), 0, n - 1)) for v, n in zip((picture if spines else 0, y, x), image.shape))
        if (number := int(q.marks[at if spines else at[1:]])) > len(q.places):
            return q.marks == number
        reach = self.reach()
        away = sum(((g - c) / r) ** 2 for g, c, r in zip(np.ogrid[tuple(slice(0, n) for n in image.shape)], at, reach))
        smooth = ndimage.gaussian_filter(image, [0, *(np.clip(0.12 * reach[1:], 0.3, 1.5))])
        top = float(smooth[away <= 0.15].max(initial=float(smooth[at])))
        ground = float(np.percentile(smooth[away <= 4], 20))
        bright = (away <= 1) & (smooth >= 0.5 * (top + ground))
        bright[at] = True
        parts, _ = ndimage.label(bright, np.ones((3, 3, 3), bool))
        found = parts == parts[at]
        if not spines:
            found = ndimage.binary_fill_holes(found[0])
        if found.sum() < 4:  # nothing stands out there: a round one
            found = (away <= 0.35) if spines else (away <= 0.35)[0]
        return found

    # ------------------------------------------------------------------ the end
    def answer(self, by: str) -> Answer:
        q, s = self.q, self._s
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        took = round(self._clock() - self._since, 1)
        said = np.array(s.said, np.int8)
        if self.pose:
            return Answer(said, places=np.array(s.places, np.float32).reshape(-1, 2), parts=q.parts, by=by, at=now, seconds=took)
        marks, left_out = np.zeros(q.marks.shape, np.int32), q.marks > len(s.said)
        for k, answer in enumerate(s.said):
            here = s.shapes.get(k, q.marks == k + 1)
            if answer == YES:
                marks[here] = k + 1
            elif answer in (UNSURE, NOT_ASKED):
                left_out |= here
        for k, (_, mask) in enumerate(s.added):
            marks[mask & (marks == 0)] = len(s.said) + k + 1
        left_out &= marks == 0
        return Answer(said, marks, left_out, s.whole, np.array([at for at, _ in s.added], np.float32).reshape(-1, 3), by=by, at=now, seconds=took)
