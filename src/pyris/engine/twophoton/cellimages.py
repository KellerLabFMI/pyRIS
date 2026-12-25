"""Images of a two-photon time series in which its cells can be seen: the mean, the brightest moment of each pixel, and the activity. The file is only read.

Not every frame is needed: pieces of a second, evenly spread over the recording, are averaged and moved onto each other, for the animal moves. The activity
of a pixel is how much its brightness goes up and down together with that of the pixels around it: that is a cell, not noise, which every pixel has for itself.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import ndimage

from .zstack import Aligner

PIECES, FRAMES, PIECE_S = 400, 10, 1.0  # at most so many pieces, of at most so many frames spread over so long
FEWEST = 20  # pieces, below which nothing can be said of the activity
MOST_BYTES = 1.2e9  # of all pieces in the memory
SLOW = 41  # pieces: what changes more slowly is bleaching, or the brain that sinks
BESIDE = 3  # pixels around one, with which it is compared
STRIP = 64  # lines at a time: less memory
FLYBACK = 0.025  # of all lines: so many of the first ones show the way back of the y galvo in files that do not say it (Iris)


@dataclass
class Images:
    mean: np.ndarray  # float32 [line, pixel], from the line `top` of the recording on, as all others
    highest: np.ndarray  # of all pieces, for each pixel
    activity: np.ndarray | None  # 0 to 1; None: the recording is too short
    shifts: np.ndarray  # [frame, (lines, pixels)] by which each frame of the recording has to be moved to lie on the images
    frames: int  # that were read
    moved: float  # pixels: 9 of 10 pieces were moved by less
    unclear: float  # share of the pieces whose place could not be told
    pieces: np.ndarray | None = None  # [piece, line, pixel], in line with each other, if they are wanted
    top: int = 0  # first lines of the recording that are left out, see first_line()


def first_line(movie) -> int:
    """Where the image begins. Before it the y galvo is on its way back, which would look like cells that are not there."""
    return 0 if movie.skip or "pyris.flyback_lines" in movie.info else round(FLYBACK * movie.height)


def pieces_of(movie) -> list[np.ndarray]:
    """Numbers of the frames of each piece. Blank ones are left out."""
    long = max(1, round((movie.fps or 40.0) * PIECE_S))
    long = min(long, max(1, min(FRAMES, movie.n // FEWEST), movie.n // PIECES))  # a short recording: more pieces, that are shorter
    many = max(1, min(PIECES, movie.n // long, int(MOST_BYTES / (4 * movie.height * movie.width))))
    starts = np.linspace(0, movie.n - long, many).astype(int) if many > 1 else [0]
    inside = np.unique(np.linspace(0, long - 1, min(long, FRAMES)).round().astype(int))
    frames = [a + inside for a in starts]
    return [f[~movie.blank[f]] for f in frames if not movie.blank[f].all()]


def _onto(pieces: np.ndarray, target: np.ndarray, most: int) -> tuple[np.ndarray, np.ndarray]:
    """([piece, (lines, pixels)] by which each has to be moved to lie on the target, which of them are clear)."""
    aligner = Aligner(np.sqrt(np.clip(target - target.min(), 0, None)), most)
    found = [aligner.find(aligner.waves(np.sqrt(np.clip(p - p.min(), 0, None)))) for p in pieces]
    clear = np.array([f is not None for f in found])
    by = np.array([f or (0, 0) for f in found], float)
    if clear.any():  # the others: as those before and after them
        by = np.stack([np.interp(np.arange(len(by)), np.flatnonzero(clear), v[clear]) for v in by.T], axis=1)
    return np.round(by).astype(int), clear


def read(movie, step=lambda done, of: None, keep: bool = False) -> Images:
    """step() is called before every piece, and may wait. keep: with the pieces, for a search over time."""
    some = pieces_of(movie)
    if not some:
        raise ValueError("Every frame of this recording is blank.")
    top, w = first_line(movie), movie.width
    h = movie.height - top
    pieces = np.empty((len(some), h, w), np.float32)
    for k, frames in enumerate(some):
        step(k, len(some) * 1.25)
        total = np.zeros((h, w), np.int64)
        for image in movie.rows(frames, top, movie.height):
            total += image
        pieces[k] = total / len(frames)
    most = max(4, min(40, min(h, w) // 8))
    first = max(1, len(some) // 40)
    by, clear = _onto(pieces, np.median(pieces[::first], axis=0), most)
    if len(some) > 2 and clear.mean() > 0.5:  # once more, onto the mean of all in line
        by, clear = _onto(pieces, _mean(pieces, by), most)
    if clear.mean() <= 0.5:  # too little to see: as recorded
        by = np.zeros_like(by)
    by = by - np.round(np.median(by, axis=0)).astype(int)
    middles = [f.mean() for f in some]
    shifts = np.stack([np.interp(np.arange(movie.n), middles, v) for v in by.T], axis=1)
    step(len(some), len(some) * 1.25)
    mean = _mean(pieces, by)
    moved = float(np.percentile(np.hypot(*by.T), 90))
    for k, d in enumerate(by):
        pieces[k] = _placed(pieces[k], d, mean)
    highest, activity = pieces.max(0), None
    if len(some) >= FEWEST:
        activity = together(pieces, lambda k: step(len(some) * (1 + k / len(some) / 4), len(some) * 1.25))
    return Images(mean, highest, activity, shifts, sum(map(len, some)), moved, float(1 - clear.mean()), pieces if keep else None, top)


def _placed(image: np.ndarray, by, beside: np.ndarray) -> np.ndarray:
    """Moved by whole (lines, pixels); what comes in from outside is taken from `beside`."""
    y, x = int(by[0]), int(by[1])
    if not (y or x):
        return image
    out, (h, w) = beside.copy(), image.shape
    out[max(0, y):h + min(0, y), max(0, x):w + min(0, x)] = image[max(0, -y):h + min(0, -y), max(0, -x):w + min(0, -x)]
    return out


def _mean(pieces: np.ndarray, by: np.ndarray) -> np.ndarray:
    h, w = pieces.shape[1:]
    total, count = np.zeros((h, w)), np.zeros((h, w))
    for p, (y, x) in zip(pieces, by):
        here = slice(max(0, y), h + min(0, y)), slice(max(0, x), w + min(0, x))
        total[here] += p[max(0, -y):h + min(0, -y), max(0, -x):w + min(0, -x)]
        count[here] += 1
    plain = pieces.mean(0, dtype=np.float64)
    return np.where(count > 0, total / np.maximum(count, 1), plain).astype(np.float32)


def together(pieces: np.ndarray, step=lambda k: None) -> np.ndarray:
    """The correlation of each pixel in time with the mean of those around it, 0 to 1."""
    n, h, w = pieces.shape
    level = pieces.mean((1, 2), dtype=np.float64)
    light = (level.mean() / np.where(level > 0, level, level.mean() or 1)).astype(np.float32)[:, None, None]  # of the whole field
    around = np.outer(*[np.exp(-np.arange(-BESIDE, BESIDE + 1) ** 2 / 4.0)] * 2)
    around[BESIDE, BESIDE] = 0  # not the pixel itself: its own noise would be in both
    around = (around / around.sum()).astype(np.float32)
    out = np.zeros((h, w), np.float32)
    for first in range(0, h, STRIP):
        step(n * first / h)
        last = min(h, first + STRIP)
        top, end = max(0, first - BESIDE), min(h, last + BESIDE)
        part = pieces[:, top:end] * light
        part -= ndimage.uniform_filter1d(part, min(SLOW, n // 2 * 2 - 1), axis=0, mode="nearest")
        own, others, both = (np.zeros(part.shape[1:]) for _ in range(3))
        for p in part:
            beside = ndimage.convolve(p, around, mode="nearest")
            own += p * p
            others += beside * beside
            both += p * beside
        out[first:last] = np.clip(both / np.sqrt(np.maximum(own * others, 1e-12)), 0, 1)[first - top:last - top]
    return out
