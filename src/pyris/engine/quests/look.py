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
SPOT = {"spines": 2.0, "cells": 1.2}  # white is so many times as bright as what is asked about: a spine is grey, a cell nearly white
LEAST = 0.25  # of the range of the whole picture: or a mark on nothing would show large noise, which looks like something
LOOK_FOR = 0.7  # gamma while one looks for what is missing: dim ones are seen beside bright ones
BURNT, UNBURNT = 0.9, 98.0  # a camera image: what is nearly as bright as its brightest place (a lit plate, a reflection) is left out, and this percentile
#                             of the rest is white
MIDDLE = 0.35  # half of its pixels are at least so bright, from black to white, with a gamma
GAMMA = 0.5, 1.0  # from here to here


def _bright(play: Play, k: int) -> float:
    """How bright what is asked about is in picture k."""
    q, at = play.q, play.at
    if q.game == "spines":
        d, y, x = (int(np.clip(round(float(v)), 0, n - 1)) for v, n in zip(q.places[at], q.image.shape))
        return float(q.image[d, max(0, y - 1):y + 2, max(0, x - 1):x + 2].mean())
    mask = play.outline_of(at)
    inside = q.image[k][q.marks == at + 1 if mask is None else mask]
    return float(np.percentile(inside, 98)) if len(inside) else -np.inf


def limits(play: Play) -> tuple[np.ndarray, float]:
    """([picture, (value that is black, value that is white)], gamma)"""
    q = play.q
    if q.game == "spines":  # its depths are one image: one black and one white for all
        ends = np.tile(np.percentile(q.image, (DARKEST, BRIGHTEST)), (len(q.image), 1))
    else:
        ends = np.array([np.percentile(picture, (DARKEST, BRIGHTEST)) for picture in q.image])
    ends[:, 1] = np.maximum(ends[:, 1], ends[:, 0] + 1e-6)
    if play.pose:
        black, white = ends[0]
        rest = q.image[0][q.image[0] < BURNT * float(q.image[0].max())]
        if len(rest):
            white = ends[0, 1] = np.clip(np.percentile(rest, UNBURNT), black + 0.02 * (white - black), white)
        half = np.clip((np.median(q.image[0]) - black) / (white - black), 1e-3, 0.999)
        return ends, float(np.clip(np.log(MIDDLE) / np.log(half), *GAMMA))
    if play.stage != MARK:
        return ends, LOOK_FOR
    span = ends[:, 1] - ends[:, 0]
    wanted = np.array([SPOT[q.game] * (_bright(play, k) - black) for k, black in enumerate(ends[:, 0])])
    return np.stack([ends[:, 0], ends[:, 0] + np.clip(wanted, LEAST * span, span)], 1), 1.0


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
