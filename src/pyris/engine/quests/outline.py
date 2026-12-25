"""The outline of a cell after one click in it. It expands from the click in all directions, until it comes to the edge of the cell.

Where that is, four things say together, on rays that go out from the click. The outline is the closed line around it that fits best to all of them:

  - what is inside belongs to this cell, what is outside does not: a network has said this about each pixel when it looked for the cells
    (`Question.hints`). It knows many cells, and where one ends although nothing can be seen there
  - inside, the images are brighter than outside. That is all there is without a network
  - it is about as large as the other cells in this image: the less there is to be seen, the more this counts
  - it is even, from one ray to the next.

On public recordings in which people have outlined the cells (Neurofinder), this is closer to their outlines than everything else that was tried, above all
than all pixels that are brighter than a limit. The numbers below were chosen there; most of them can be half or twice as large without a difference.
"""

from __future__ import annotations

import numpy as np
from scipy import ndimage

RAYS, STEP, LONGEST = 48, 0.04, 28  # directions; between two places on a ray, in diameters of a cell; so many places
BESIDE = 3  # places inside and outside of the line that are compared
CELL, POINTS, LIGHT, LIGHT_ALONE = 2.0, 2.0, 0.3, 1.8  # what each of the above counts: likelihood, directions, the images beside them, the images alone
USUAL, SPREAD, BEND = 0.7, 0.28, 0.12  # the usual size, on a scale of the logarithm; one place more or less from one ray to the next
TURNS = 3  # it is looked for again from the middle of what was found


def around(images: np.ndarray, hints: np.ndarray | None, at, across: float, aspect: float) -> np.ndarray:
    """What is inside of the outline: [line, pixel]. images: [picture, line, pixel]; hints: [direction along lines, along pixels, likelihood; line, pixel], each up to about 1. at: line and
    pixel of the click. across: the usual diameter, in pixels. aspect: height of a line, in widths of a pixel."""
    turn = np.arange(RAYS) * 2 * np.pi / RAYS
    sin, cos, far = np.sin(turn)[:, None], np.cos(turn)[:, None], np.arange(LONGEST) * STEP * across
    pictures = [_even(image, at, across, aspect) for image in images]
    size = -USUAL / 2 * (np.log(np.maximum(far, far[1] / 4) / (across / 2)) / SPREAD) ** 2
    middle = np.array(at, float)
    for _ in range(TURNS):
        where = middle[0] + sin * far / aspect, middle[1] + cos * far

        def along(image):
            return ndimage.map_coordinates(image, where, order=1, mode="nearest")
        score = size + (LIGHT if hints is not None else LIGHT_ALONE) * np.mean([np.clip(_drop(along(image)), -1, 1) for image in pictures], 0)
        if hints is not None:
            score = score + CELL * _drop(along(hints[2])) - POINTS * _drop(along(hints[0]) * sin + along(hints[1]) * cos)
        line = far[_best(score)]
        out = np.array([(line ** 3 * sin[:, 0]).sum() / aspect, (line ** 3 * cos[:, 0]).sum()]) * 2 / 3 / (line ** 2).sum()  # to the middle of its area
        new = middle + out
        if np.hypot(out[0] * aspect, out[1]) < 0.5 or np.hypot((new[0] - at[0]) * aspect, new[1] - at[1]) > across / 2:
            break
        middle = new
    return _inside(middle, line, images.shape[1:], aspect)


def _even(image: np.ndarray, at, across: float, aspect: float) -> np.ndarray:
    """A little smoother, and in units of how much it goes up and down around there."""
    a = ndimage.gaussian_filter(np.asarray(image, np.float32), (0.05 * across / aspect, 0.05 * across))
    near = tuple(slice(max(0, round(c - 1.6 * r)), max(0, round(c + 1.6 * r)) + 1) for c, r in zip(at, (across / aspect, across)))
    low, high = np.percentile(a[near], (25, 95))
    return a / max(float(high - low), 1e-6)


def _drop(p: np.ndarray) -> np.ndarray:
    """[ray, place] How much larger it is just inside of each place, with it, than just outside."""
    n = p.shape[1]
    total, k = np.pad(np.cumsum(p, 1), ((0, 0), (1, 0))), np.arange(n)
    first, last, one = np.maximum(k + 1 - BESIDE, 0), np.minimum(k + 1 + BESIDE, n), np.minimum(k + 1, n - 1)
    return (total[:, k + 1] - total[:, first]) / (k + 1 - first) - (total[:, last] - total[:, one]) / np.maximum(last - one, 1)


def _best(score: np.ndarray) -> np.ndarray:
    """The place on each ray: together they have the largest score, less what the bends cost. It is looked for on two and a half turns, one after the other, and
    only the middle one counts: so it is closed."""
    places = np.arange(score.shape[1])
    bend = BEND * (places[:, None] - places) ** 2.0
    bend[np.abs(places[:, None] - places) > 2] = np.inf
    around = np.concatenate([score, score, score[: RAYS // 2]])
    total, came = around[0], []
    for here in around[1:]:
        ways = total - bend  # [to, from]
        came.append(ways.argmax(1))
        total = ways[places, came[-1]] + here
    line = [int(total.argmax())]
    for before in reversed(came):
        line.append(int(before[line[-1]]))
    return np.roll(line[::-1][RAYS // 2:RAYS // 2 + RAYS], RAYS // 2)


def _inside(middle, line: np.ndarray, shape, aspect: float) -> np.ndarray:
    y, x = np.ogrid[:shape[0], :shape[1]]
    y, x = (y - middle[0]) * aspect, x - middle[1]
    turn = np.mod(np.arctan2(y, x), 2 * np.pi) * RAYS / (2 * np.pi)
    before = np.floor(turn).astype(int)
    part = turn - before
    return np.hypot(y, x) <= line[before % RAYS] * (1 - part) + line[(before + 1) % RAYS] * part
