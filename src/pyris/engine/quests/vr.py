"""Spine by me in a VR headset: a dendrite, or what is around the marks of an image, in the hands of the player, with all marks at once. The page for the headset and
the connection are those of the hologram (twophoton/headset.py); here is what is shown there, and what is done with the marks.

What comes from the headset are places as parts of the stack that it shows. They become places in the image of the question, and `Play` does the rest as if somebody had
clicked there: so the answer is the same as one from the screen, and is learned in the same way. It only says that it was given in a headset.

A headset cannot show more than there is in the recording. The focus is long in z, so a spine that points straight up is as uncertain there as on the screen.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
from scipy import ndimage

from ..twophoton import dendrite
from ..twophoton.render import Z_DRAWN, Scene, make_scene, turned
from . import look
from .files import NO, NOT_ASKED, UNSURE, YES, Question
from .model import Model
from .play import DONE, Play
from .shapes import SPINE_SHAPES

AROUND_UM = 5.0  # to each side of a longer dendrite: only this is shown, and only there a spine can be missing
MORE_UM, DEEP_UM = 3.0, 12.0  # around the image of a question: to each side; and from its middle up and down
CUBE_UM, MOST = 0.12, 12_000_000  # of the scene. With more cubes they are larger
SPAN = 2.0  # the brightest value that is sent, in units of what is white at first: so far the contrast can be turned down
TILT = -40.0  # degrees
SOFT_UM = 0.36  # so wide is the edge of a solid shape in its points: they lie apart, and it looks smooth only if they get brighter slowly
SOLID = 0.45, 0.95  # limits of its contrast: the headset draws a surface at a tenth of the way from the first to the second one, so in the middle of that edge
OUTSIDE = 1.0  # depths: so far above or below the image a place still counts as in its last depth


@dataclass(frozen=True)
class Piece:
    """What the headset shows of a question, and where it lies in its image."""

    scene: Scene
    corner_um: np.ndarray  # z, y, x of its corner, from that of the image
    extent_um: np.ndarray  # z, y, x, as it really is
    voxel_um: np.ndarray  # z, y, x, of the image

    def part(self, place) -> tuple:
        """x, y, z as parts of what is shown, for a place in the image (depth, line, pixel)."""
        return tuple(float(v) for v in (((np.asarray(place, float) + 0.5) * self.voxel_um - self.corner_um) / self.extent_um)[::-1])

    def place(self, part) -> tuple:
        """The other way round."""
        return tuple(float(v) for v in (np.asarray(part, float)[::-1] * self.extent_um + self.corner_um) / self.voxel_um - 0.5)


def voxel_um(q: Question) -> np.ndarray:
    z = np.asarray(q.z_um, float)
    return np.array([float(np.ptp(z)) / max(1, len(z) - 1) or 1.0, *q.um])


def around_way(q: Question) -> np.ndarray:
    """[picture, line, pixel] of a longer dendrite: 1 where it is shown, 0 far away from it."""
    size = voxel_um(q)
    return dendrite.near([(q.way + 0.5) * size], AROUND_UM, q.image.shape, size)


def can_show(q: Question) -> bool:
    return q.game == "spines" and min(q.um) > 0 and len(q.z_um) == len(q.image)


def piece(q: Question, name: str = "deconvolved", flat: bool = True, short: bool = True) -> Piece:
    """name, flat, short: as in the switches of the page: averaged or deconvolved, without the background, z without the spread. Takes about a second for a long one."""
    views, voxel = q.look_from_the_side(), voxel_um(q)
    if views is None:
        light, size, first = np.asarray(q.image, np.float32), voxel, np.zeros(3)
        flat = False
    else:
        light, size, first = views.light(name if name in views.images else "averaged", flat), np.array(views.size_um), np.array(q.sides_from, float)
    extent = np.array(q.image.shape) * voxel
    if len(q.way):
        low, high = first * 0, np.array(light.shape)
    else:
        reach = np.array([max(extent[0] / 2, DEEP_UM), *(extent[1:] / 2 + MORE_UM)])
        low = np.clip(np.floor((first + extent / 2 - reach) / size), 0, None).astype(int)
        high = np.minimum(np.ceil((first + extent / 2 + reach) / size).astype(int), light.shape)
    box = light[tuple(slice(int(a), int(b)) for a, b in zip(low, high))]
    corner = low * size - first
    (black, white), = look.side_limits(box.max(0), flat, box, 1)[0]
    if len(q.way):
        near = dendrite.near([(q.way + 0.5) * voxel - corner], AROUND_UM, box.shape, size)
        box = black + near * (box - black)
    drawn = Z_DRAWN if short else 1.0
    box, size = _finer(box, size, drawn)
    real = np.array(box.shape) * size
    cube = max(CUBE_UM, float(real.prod() * drawn / MOST) ** (1 / 3))
    return Piece(make_scene(box, tuple(size), drawn, cube, (black, black + SPAN * (white - black))), corner, real, voxel)


def can_be_solid(q: Question) -> bool:
    return can_show(q) and len(q.sides) > 0


class Rebuilt:
    """The dendrites of an image and the spines on them as solid shapes, in the same box as its piece. The dendrites are followed once, in about a second."""

    def __init__(self, q: Question):
        views, voxel, self.first_um = q.look_from_the_side(), voxel_um(q), np.array(q.sides_from, float)
        extent = np.array(q.image.shape) * voxel
        self.model = Model(views, self.first_um + extent / 2, extent / 2, (q.way + 0.5) * voxel + self.first_um if len(q.way) else None)

    def scenes(self, shown: Piece, spines) -> tuple[Scene, Scene]:
        """Dendrites, spines. spines: from `spines_of`."""
        balls, numbers = self.model.balls(spines)
        like = shown.scene
        drawn = np.array((like.z_drawn, 1, 1))
        balls = np.column_stack([(balls[:, :3] - self.first_um - shown.corner_um) * drawn, balls[:, 3]])
        return _filled(balls[numbers > 0], like), _filled(balls[numbers < 0], like)


def spines_of(play: Play) -> list:
    """The marks that are not said to be none, as `Model.balls` takes them."""
    q = play.q
    return [(k + 1, play.outline_of(k), tuple(voxel_um(q)), q.sides_from) for k in standing(play)]


def standing(play: Play) -> list[int]:
    return [k for k in play.numbers if k >= len(play.said) or play.said[k] != NO]


def _filled(balls: np.ndarray, like: Scene) -> Scene:
    """balls: [ball, (z, y, x, radius)] in µm as they are drawn, from the corner of the scene. Brightest inside, half as bright at the surface."""
    n = np.maximum(1, np.rint(like.extent_um / like.cube_um)).astype(int)
    cube, out = like.extent_um / n, np.zeros(n, np.uint8)
    for z, y, x, r in balls:
        low = np.maximum(0, np.ceil((np.array((z, y, x)) - r - SOFT_UM / 2) / cube - 0.5)).astype(int)
        high = np.minimum(n, np.floor((np.array((z, y, x)) + r + SOFT_UM / 2) / cube - 0.5).astype(int) + 1)
        if (high <= low).any():
            continue
        dz, dy, dx = (((np.arange(a, b) + 0.5) * c - v) ** 2 for a, b, c, v in zip(low, high, cube, (z, y, x)))
        far = np.sqrt(dz[:, None, None] + dy[:, None] + dx)
        part = out[tuple(slice(a, b) for a, b in zip(low, high))]
        np.maximum(part, (np.clip((r - far) / SOFT_UM + 0.5, 0, 1) * 255).astype(np.uint8), out=part)
    places = np.argwhere(out)
    values = out[tuple(places.T)]
    order = np.argsort(values, kind="stable")
    return replace(like, points=(places[order, ::-1] - (n[::-1] - 1) / 2).astype(np.float32), values=values[order])


def _finer(box: np.ndarray, size: np.ndarray, drawn: float) -> tuple[np.ndarray, np.ndarray]:
    """More depths, on smooth curves through those that there are. The headset draws straight lines between them, and a dendrite that is seen from aside would have stripes."""
    more = int(np.ceil(size[0] * drawn / (CUBE_UM / 2)))
    if more < 2 or len(box) < 4:
        return box, size
    n = len(box) * more
    curve = ndimage.spline_filter1d(np.nan_to_num(np.asarray(box, np.float32)), 3, axis=0, output=np.float32, mode="nearest")
    at = np.clip((np.arange(n) + 0.5) / more - 0.5, 0, len(box) - 1)
    below = np.floor(at).astype(int)
    t = (at - below)[:, None, None].astype(np.float32)
    weights = (1 - t) ** 3 / 6, (3 * t ** 3 - 6 * t ** 2 + 4) / 6, (-3 * t ** 3 + 3 * t ** 2 + 3 * t + 1) / 6, t ** 3 / 6
    out = sum(w * curve[np.clip(below + k, 0, len(box) - 1)] for k, w in zip((-1, 0, 1, 2), weights))
    return out, size / (more, 1, 1)


def seen_from(q: Question) -> np.ndarray:
    """3 x 3: at first from above and in front, with the dendrite from left to right."""
    angle, views = 0.0, q.look_from_the_side()
    if len(q.way):
        y, x = ((q.way[-1] - q.way[0]) * voxel_um(q))[1:]
        angle = np.arctan2(y, x) if x >= 0 else np.arctan2(-y, -x)
    elif views is not None and len(q.places):
        angle = views.turn(tuple((q.places[0] + 0.5) * voxel_um(q) + q.sides_from)).angle
    c, s = np.cos(angle), np.sin(angle)
    return turned(0, TILT) @ np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]])


def bounds(q: Question, shown: Piece) -> tuple[tuple, tuple]:
    """x, y, z as parts of what is shown: between these two corners marks can be set."""
    n = np.array(q.image.shape)
    low, high = shown.part((-0.5 - OUTSIDE, -0.5, -0.5)), shown.part((n[0] - 0.5 + OUTSIDE, n[1] - 0.5, n[2] - 0.5))
    return tuple(max(0.0, v) for v in low), tuple(min(1.0, v) for v in high)


def ones(play: Play, shown: Piece) -> tuple:
    """(number, (x, y, z), answer, whether it was added, its shape or below 0) of each mark."""
    n = len(play.said)
    return tuple((k, shown.part(play.place_of(k)), int(play.said[k]) if k < n else YES, k >= n, play.shape_of(k)) for k in play.numbers)


def counts(play: Play) -> str:
    said, added = [int(v) for v in play.said], len(play.added)
    out = [f"{said.count(YES) + added} spine{'s' * (said.count(YES) + added != 1)}", f"{said.count(NO)} not", f"{said.count(UNSURE)} not clear", f"{said.count(NOT_ASKED)} open"]
    return ", ".join(out)


def do(play: Play, shown: Piece, edit: dict) -> str:
    """One thing that was done in the headset (headset.edits_in). Gives "done" or "skip" if this was the last one of this image, else an empty text."""
    what = edit["what"]
    if what == "skip" or play.stage == DONE:
        return "skip" if what == "skip" else ""
    play.in_vr = True
    if what == "said":
        play.mark(edit["mark"], edit["answer"])
    elif what == "kind":
        if edit["kind"] < len(SPINE_SHAPES):
            play.name_shape(edit["kind"], edit["mark"])
    elif what in ("add", "move"):
        d, y, x = shown.place(edit["at"])
        n, h, w = play.q.image.shape
        if -0.5 - OUTSIDE <= d <= n - 0.5 + OUTSIDE and -0.5 <= y <= h - 0.5 and -0.5 <= x <= w - 0.5:
            d = int(np.clip(round(d), 0, n - 1))
            if what == "add":
                play.click(d, y, x)
            else:
                play.move(edit["mark"], d, y, x)
    elif what == "back":
        play.back()
    elif what == "done":
        play.finish(edit["whole"])
        return "done"
    return ""
