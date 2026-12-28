"""How bright the pictures of a question are drawn, so that what is asked about can be judged without touching the contrast.

Every picture gets a black and a white of its own, and is then put onto one scale on which 0 is black and WHITE is white. So a mean and an activity
share one strip for the contrast; a spine is not dark because its dendrite is bright, and a cell not plain white because its neighbours are dim. Only what
is drawn changes, never the images of the question.
"""

from __future__ import annotations

import numpy as np

from .play import MARK, Play

WHITE, TOP = 24000, 32767  # on the common scale. What is brighter than white comes ever closer to TOP: whoever wants to see it raises the white limit
DARKEST, BRIGHTEST = 1.0, 99.8  # percentiles of a picture
TIMES = {"spines": 4.0, "cells": 1.6}  # white is so many times as bright as what is asked about, so that a dendrite beside it is no white block
SHOWN = {"spines": 0.5, "cells": 0.7}  # and with a gamma what is asked about is so bright, from black to white
LEAST = 0.25  # of the range of the whole picture: or a mark on nothing would show large noise, which looks like something
OWN = 4  # pixels around the place of a spine: if it is itself the brightest of all, its brightest pixel is white, so that one sees its shape
LOOK_FOR = 0.7  # gamma while one looks for what is missing: dim ones are seen beside bright ones
BURNT, UNBURNT = 0.9, 99.0  # a camera image: what is nearly as bright as its brightest place (a lit plate, a reflection) is left out, and this percentile
#                             of the rest is white
MIDDLE = 0.35  # half of its pixels are at least so bright, from black to white, with a gamma
COUNTS = 20  # it has at least so many grey levels from black to white: or the noise of a dark one would look like snow
SIDE_WHITE = 99.3  # percentile that is white in the views from the side: the dendrite and its spines are bright, what is around them is dark
VESSELS = 1.0, 99.5  # percentiles: black and white in the picture of the blood vessels
GAMMA = {"spines": 0.5, "cells": 0.5, "pose": 0.4, "choice": 0.4, "place": 0.4}  # not lower


def _bright(play: Play, k: int) -> tuple[float, float]:
    """How bright what is asked about is in picture k, and its brightest pixel; a spine, in the depths that are shown. As it was proposed: the brightness
    does not change while somebody puts it right."""
    q, at = play.q, play.at
    if q.like == "spines":
        d, y, x = (int(np.clip(round(float(v)), 0, n - 1)) for v, n in zip(q.places[at], q.image.shape))

        def around(r):
            return q.image[max(0, d - 1):d + 2, max(0, y - r):y + r + 1, max(0, x - r):x + r + 1]
        return float(around(1).mean((1, 2)).max()), float(around(OWN).max())
    inside = q.image[k][q.marks == at + 1]
    return (float(np.percentile(inside, 98)), float(inside.max())) if len(inside) else (-np.inf, -np.inf)


def _gamma(share: float, wanted: float, game: str) -> float:
    """With which `share` of the way from black to white is drawn as `wanted`."""
    return float(np.clip(np.log(wanted) / np.log(np.clip(share, 1e-3, 0.999)), GAMMA[game], 1.0))


def depth_limits(images: np.ndarray) -> np.ndarray:
    """[depth, (value that is black, value that is white)]: they are one image, so one black and one white for all."""
    ends = np.tile(np.percentile(images, (DARKEST, BRIGHTEST)), (len(images), 1))
    ends[:, 1] = np.maximum(ends[:, 1], ends[:, 0] + 1e-6)
    return ends


def limits(play: Play) -> tuple[np.ndarray, float]:
    """([picture, (value that is black, value that is white)], gamma)"""
    q = play.q
    if q.like == "spines":
        ends = depth_limits(q.image)
    else:
        ends = np.array([np.percentile(picture, (DARKEST, BRIGHTEST)) for picture in q.image])
    ends[:, 1] = np.maximum(ends[:, 1], ends[:, 0] + 1e-6)
    if play.pose or play.one:
        black, white = ends[0]
        rest = q.image[0][q.image[0] < BURNT * float(q.image[0].max())]
        if len(rest):
            white = np.clip(np.percentile(rest, UNBURNT), black, white)
        white = ends[0, 1] = max(white, black + COUNTS)
        return ends, _gamma((np.median(q.image[0]) - black) / (white - black), MIDDLE, q.like)
    if play.stage != MARK:
        return ends, LOOK_FOR
    black, span = ends[:, 0], ends[:, 1] - ends[:, 0]
    bright, own = np.array([_bright(play, k) for k in range(len(ends))]).T - black
    white = np.clip(TIMES[q.like] * bright, LEAST * span, np.maximum(span, own))
    return np.stack([black, black + white], 1), _gamma(float((bright / white).min()), SHOWN[q.like], q.like)


def vessels(image: np.ndarray) -> np.ndarray:
    """[line, pixel] what differs from its near surroundings, in units of how much that is there: so hazy blood vessels are as clear as sharp ones, and it does
    not matter how the light falls on the brain."""
    from ..twophoton.register import prepare
    return prepare(np.asarray(image, np.float32)[None])[0]


def of_vessels(image: np.ndarray) -> np.ndarray:
    """[line, pixel] the same on the common scale."""
    fine = vessels(image)
    low, high = np.percentile(fine, VESSELS)
    return on_scale(fine[None], np.array([[low, max(high, low + 1e-6)]]))[0]


def side_limits(above: np.ndarray, flat: bool, near: np.ndarray, depths: int) -> tuple[np.ndarray, np.ndarray]:
    """For the views from the side: (value that is black, value that is white) of all three, by the one from above, and the same for each depth of the question,
    by what is `near` the place. flat: the background was taken away, so nothing is 0."""
    black, white = np.nanpercentile(above, (DARKEST, SIDE_WHITE))
    black = 0.0 if flat else float(black)
    low, high = np.percentile(near, (DARKEST, SIDE_WHITE))
    return np.array([[black, max(white, black + 1e-6)]]), np.tile((low, max(high, low + 1e-6)), (depths, 1))


def on_scale(images: np.ndarray, ends: np.ndarray) -> np.ndarray:
    """ends: as from `limits`."""
    steps = images.dtype.kind in "iu"
    images = np.nan_to_num(np.asarray(images, np.float32))
    if steps:  # whole numbers lie apart on the new scale. Spread evenly between them, or the histogram would be a comb
        images = images + np.random.default_rng(0).random(images.shape, np.float32) - 0.5
    black, white = (ends[:, k].astype(np.float32)[:, None, None] for k in (0, 1))
    share = (images - black) / (white - black)
    over = np.maximum(share - 1, 0)
    return np.maximum(WHITE * np.minimum(share, 1) + (TOP - WHITE) * over / (1 + over), -4000).astype(np.int16)
