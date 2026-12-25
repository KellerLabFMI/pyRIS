"""Images of a two-photon time series in which its cells can be seen: the mean, the brightest moment of each pixel, and the activity. The file is only read.

The frames of each second are averaged, and these pieces are moved onto each other, for the animal moves. The activity of a pixel is how much its brightness
goes up and down together with that of the pixels around it: that is a cell, not noise, which every pixel has for itself. Every frame counts, unless the
recording is very large: with 10 of the 60 frames of each second, 1 of 10 cells of the lab's recordings was not found any more.
"""

from __future__ import annotations

import math
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import numpy as np
from scipy import ndimage

from ..helpers import cores
from .zstack import Aligner

PIECE_S, PIECES = 1.0, 300  # a piece is so long, but shorter, if there were fewer than so many of them
FRAMES, FEWEST = 10, 20  # at least so many in a piece; pieces, below which nothing can be said of the activity
MOST_BYTES, MOST_READ = 1.2e9, 15e9  # of all pieces in the memory: then there are gaps between them; of the file: then frames in between are left out
RATE = 60.0  # frames per second of all layers together, if the file does not say it (Iris)
SLOW = 41  # pieces: what changes more slowly is bleaching, or the brain that sinks
BESIDE = 3  # pixels around one, with which it is compared
STRIP = 64  # lines at a time: less memory
FLYBACK = 0.025  # of all lines: so many of the first ones show the way back of the y galvo in files that do not say it (Iris)
FOLLOW_S = 1 / 8  # frames of at most so long are looked at together to say where the animal is: it moves on while they are taken
EXACT, CLEAR = 0.25, 0.95  # pixels each way, to which the noise may put it elsewhere; share of the places that have to be clear. A dim recording needs more frames for that
TRIED = 100  # places in the recording, at which this is found out
FAR = 6.0  # pixels beside where a piece of a second was: from there on a place has to stand out clearly more to be taken
SHARP = 500  # places in the recording, for a mean image that shows what the frames can be laid on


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


def _rate(movie) -> float:
    """Frames per second of this layer."""
    return movie.fps or RATE / getattr(movie, "layers", 1)


def pieces_of(movie) -> list[np.ndarray]:
    """Numbers of the frames of each piece. Blank ones are left out."""
    size = movie.height * movie.width
    long = max(1, round(_rate(movie) * PIECE_S))
    long = min(long, max(1, min(FRAMES, movie.n // FEWEST), movie.n // PIECES))
    many = max(1, min(movie.n // long, int(MOST_BYTES / (4 * size))))
    starts = np.linspace(0, movie.n - long, many).astype(int) if many > 1 else [0]
    inside = np.unique(np.linspace(0, long - 1, max(1, min(long, int(MOST_READ / (2 * size * many))))).round().astype(int))
    frames = [a + inside for a in starts]
    return [f[~movie.blank[f]] for f in frames if not movie.blank[f].all()]


def _even(image: np.ndarray) -> np.ndarray:
    """With bright and dim places more alike, so that a few bright cells do not decide alone."""
    return np.sqrt(np.clip(image - image.min(), 0, None))


def _most(h: int, w: int) -> int:
    """Pixels each way, by which the animal is expected to move."""
    return max(4, min(40, min(h, w) // 8))


def _onto(pieces: np.ndarray, target: np.ndarray, most: int) -> tuple[np.ndarray, np.ndarray]:
    """([piece, (lines, pixels)] by which each has to be moved to lie on the target, which of them are clear)."""
    aligner = Aligner(_even(target), most)
    with ThreadPoolExecutor(cores()) as pool:
        found = list(pool.map(lambda p: aligner.find(aligner.waves(_even(p))), pieces))
    clear = np.array([f is not None for f in found])
    by = np.array([f or (0, 0) for f in found], float)
    if clear.any():  # the others: as those before and after them
        by = np.stack([np.interp(np.arange(len(by)), np.flatnonzero(clear), v[clear]) for v in by.T], axis=1)
    return np.round(by).astype(int), clear


def follow(movie, mean: np.ndarray, shifts: np.ndarray, top: int = 0, every: int = 1, step=lambda done, of: None) -> np.ndarray:
    """[frame, (lines, pixels)], whole numbers: the shifts of the pieces (Images.shifts), made finer, for the animal also moves within a second. mean, top: see
    Images. every: only every so many-th frame has to be exact; those in between lie between them. It uses all cores. step() is called before every few
    frames, and may wait."""
    long = _long(movie, mean, shifts, top, lambda: step(0, 1))
    if every > long:  # with the frames before and after each one that is wanted
        middles = np.arange(0, movie.n, every)
        starts = np.clip(middles - (long - 1) // 2, 0, max(0, movie.n - long))
    else:
        starts = np.arange(0, movie.n, long)
        middles = np.minimum(starts + (long - 1) / 2, movie.n - 1)
    some = starts[np.unique(np.linspace(0, len(starts) - 1, min(len(starts), SHARP)).astype(int))]
    of = len(some) + len(starts)
    # what the animal moves within a second blurs that mean: first a sharper one
    found, sharp = _places(movie, some, long, mean, shifts, top, lambda k: step(k, of), True)
    if np.isfinite(found[:, 0]).mean() > 0.5:
        found, _ = _places(movie, starts, long, sharp, shifts, top, lambda k: step(len(some) + k, of))
    known, out = np.isfinite(found[:, 0]), shifts.astype(float)
    if known.mean() > 0.5:  # otherwise there is too little to see
        at = np.arange(movie.n)
        for axis, fine in enumerate(found.T):
            beside = np.where(known, fine - np.interp(middles, at, shifts[:, axis]), 0)  # not known: where the piece of a second was
            out[:, axis] += np.interp(at, middles, beside)
    return np.round(out).astype(int)


def _long(movie, mean: np.ndarray, shifts: np.ndarray, top: int, step) -> int:
    """So many frames have to be looked at together to say where the animal is; one is the best, if there is enough light. Three groups in a row tell it: what
    is left of their places when an even movement is taken out is noise."""
    most, long = max(1, min(round(_rate(movie) * FOLLOW_S), movie.n // 3)), 1
    while long < most:
        starts = np.unique(np.linspace(0, movie.n - 3 * long, TRIED).astype(int))
        one, two, three = (_places(movie, starts + k * long, long, mean, shifts, top, lambda _: step())[0] for k in range(3))
        off = one - 2 * two + three
        clear = np.isfinite(off[:, 0])
        if clear.mean() >= CLEAR:
            noise = 1.4826 * float(np.median(np.abs(off[clear]))) / 6 ** 0.5
            return min(most, long * max(1, math.ceil((noise / EXACT) ** 2)))
        long *= 2
    return most


def _places(movie, starts, long: int, target: np.ndarray, shifts: np.ndarray, top: int, step, total: bool = False) -> tuple:
    """([place, (lines, pixels)] by which the mean of the `long` frames from each start on has to be moved to lie on the target, NaN if that is not clear; the
    mean of all of them in line, if it is wanted)"""
    (h, w), many, waiting, found = target.shape, cores(), deque(), []
    aligner, sums = Aligner(_even(target), _most(h, w)), np.zeros((2, h, w))

    def place(image: np.ndarray, by: np.ndarray) -> tuple:
        near = 1 / (1 + ((aligner.ys[:, None] - by[0]) ** 2 + (aligner.xs - by[1]) ** 2) / FAR ** 2)
        return aligner.top(aligner.likeness(aligner.waves(_even(image))), fine=True, favour=near) or (np.nan, np.nan)

    with ThreadPoolExecutor(many) as pool:
        for k, a in enumerate(starts):
            step(k)
            frames = np.arange(a, min(a + long, movie.n))
            frames = frames[~movie.blank[frames]]
            image = np.zeros((h, w), np.float32)
            for lines in movie.rows(frames, top, movie.height):
                image += lines
            image /= max(1, len(frames))
            waiting.append((pool.submit(place, image, shifts[a:a + long].mean(0)) if len(frames) else None, image if total else None))
            while waiting and (len(waiting) > 4 * many or k == len(starts) - 1):
                one, image = waiting.popleft()
                found.append((np.nan, np.nan) if one is None else one.result())
                if total and np.isfinite(found[-1][0]):
                    y, x = np.rint(found[-1]).astype(int)
                    here = slice(max(0, y), h + min(0, y)), slice(max(0, x), w + min(0, x))
                    sums[0][here] += image[max(0, -y):h + min(0, -y), max(0, -x):w + min(0, -x)]
                    sums[1][here] += 1
    return np.array(found), np.where(sums[1] > 0, sums[0] / np.maximum(sums[1], 1), target).astype(np.float32) if total else None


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
        total = np.zeros((h, w), np.int64 if len(frames) > 2 ** 15 else np.int32)
        for image in movie.rows(frames, top, movie.height):
            total += image
        pieces[k] = total / len(frames)
    most, first = _most(h, w), max(1, len(some) // 40)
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
    _put_in_line(pieces, by)
    highest, activity = pieces.max(0), None
    if len(some) >= FEWEST:
        activity = together(pieces, lambda k: step(len(some) * (1 + k / len(some) / 4), len(some) * 1.25))
    return Images(mean, highest, activity, shifts, sum(map(len, some)), moved, float(1 - clear.mean()), pieces if keep else None, top)


def _put_in_line(pieces: np.ndarray, by: np.ndarray) -> None:
    """Each piece is moved by its whole (lines, pixels). What comes in from outside is as in the pieces before and after it that show this place: with the mean
    there, the edge would go up and down as the animal moves, for the brain bleaches, and that would look like activity."""
    h, w = pieces.shape[1:]
    for p, (y, x) in zip(pieces, by):
        if y or x:
            p[max(0, y):h + min(0, y), max(0, x):w + min(0, x)] = p[max(0, -y):h + min(0, -y), max(0, -x):w + min(0, -x)].copy()
    edges = (h, by[:, 0], pieces), (w, by[:, 1], pieces.swapaxes(1, 2))
    for size, those, lines in (*edges, *edges):  # twice, for the corners
        for i in (*range(max(0, those.max())), *range(size + min(0, those.min()), size)):
            shown = (i >= those) & (i < size + those)
            seen, empty = np.flatnonzero(shown), np.flatnonzero(~shown)  # it is shown in half of them at least: the middle of all places is 0
            after = np.searchsorted(seen, empty)
            a, b = seen[np.maximum(after - 1, 0)], seen[np.minimum(after, len(seen) - 1)]
            part = ((empty - a) / np.maximum(b - a, 1)).clip(0, 1).astype(np.float32)[:, None]
            lines[empty, i] = (1 - part) * lines[a, i] + part * lines[b, i]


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
    near = np.exp(-np.arange(-BESIDE, BESIDE + 1) ** 2 / 4.0)
    out = np.zeros((h, w), np.float32)
    for first in range(0, h, STRIP):
        step(n * first / h)
        last = min(h, first + STRIP)
        top, end = max(0, first - BESIDE), min(h, last + BESIDE)
        part = pieces[:, top:end] * light
        part -= ndimage.uniform_filter1d(part, min(SLOW, n // 2 * 2 - 1), axis=0, mode="nearest")
        own, others, both = (np.zeros(part.shape[1:]) for _ in range(3))
        for p in part:
            beside = ndimage.correlate1d(ndimage.correlate1d(p, near, 0, mode="constant"), near, 1, mode="constant") - p  # not the pixel itself: its own noise would be in both
            own += p * p
            others += beside * beside
            both += p * beside
        out[first:last] = np.clip(both / np.sqrt(np.maximum(own * others, 1e-12)), 0, 1)[first - top:last - top]
    return out
