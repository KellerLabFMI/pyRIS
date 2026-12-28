"""New questions from a recording, in a process of its own with a low priority: desk.py starts it, and ends it at once when something is recorded.
Recordings are only read. Each question is written as a whole or not at all, so nothing is lost with the process.

    python -m pyris.engine.quests.making GAME RECORDING --out FOLDER [--setup NAME] [--called NAME] [--number N] [--network FILE ...] [--um Y X]

makes questions by hand, for example the first images that come with pyRIS (--called: the name that they get instead of that of the recording; the
position of the stage is then not written either).
"""

from __future__ import annotations

import argparse
import tempfile
import threading
import zlib
from dataclasses import replace
from pathlib import Path

import numpy as np
from scipy import ndimage

from . import files, sources, upright
from .files import Question
from .sources import Source

EACH = 6  # questions from a recording at a time: there are others
TILE, UM = 128, 0.135  # spines: pixels of an image and their size in µm, as the networks of DeepD3 get them
CELLS_UM, CELLS_PX = 110.0, 200  # cells: width of an image in µm, or in pixels if their size is not known. On the screen it is a square
CLEAREST, OTHERS = 5, 3  # cells that are asked about in an image, at most: the clearest ones, and some of the others by chance. Nobody plays for long who has
#                          to say no most of the time. The rest is shown at the end, and can be clicked
FROM = {"max": "highest", "mean": "mean", "activity": "activity"}  # names of the images: in a question, and in celljob.py
SAMPLES = 900  # of the brightness of a cell over time
AROUND = 2  # depths before and after the one in the middle. The first and the last are only there to look at
SIDE_UM, DEEP_UM = 8.0, 20.0  # around an image, for the views from the side: to each side, and above and below its middle
FINEST = 0.2, 1.0  # µm: smaller pixels and smaller steps in z are joined there
GUESSED = 15  # rounds with a PSF that was guessed from the images
AROUND_SPOT_UM = 2.5
LONG_UM, LEAST_LONG_UM = 44.0, 20.0  # a longer piece of a dendrite, for the headset: so long and wide at most, and at least so long
LONG_TILES, LONG_EACH, LONG_TRIES = 3, 8, 24  # images of TILE along a side of it, at most; pieces of a recording; places from which a dendrite is followed
MARGIN_UM, DEEPER = 3.0, 3  # around it; and depths above and below
BESIDE_UM = 4.0, 3.5  # in z and to the sides: marks so near to it are asked about
SAME_WAY_UM = 1.5  # what lies nearer to one that was followed is the same dendrite
SPOT_UM = 0.45  # radius of the mark at a place where a spine may point straight up or down
AT_EDGE = 4  # pixels: what is nearer to the edge of an image is not asked about
BINNING = 2  # body parts: so many pixels of the camera become one, as for the live tracking
PROPOSED = 0.3  # how sure a network has to be of a body part, so that its place is proposed
DARK = 12  # grey levels between the darkest and the brightest parts of a camera image: with fewer, there was no light, and nothing can be seen
SAME_UM = 250.0  # recordings nearer to each other in x and y may show the same cells: more than the zero of the stage moves from day to day


def _chance(source: Source, *more) -> np.random.Generator:
    """The same recording gives the same images in the same order each time, so the ones that are there already are known by their number."""
    return np.random.default_rng(zlib.crc32(" ".join(map(str, (source.game, source.base, *more))).encode()))


def _first_line(movie) -> int:
    """While the y mirror goes back there is no image. Files of Iris do not say how many lines that takes: as many as in pyRIS are left out."""
    from ..twophoton.settings import TWOPHOTON
    return 0 if "pyris.flyback_lines" in movie.info else TWOPHOTON["scan"]["flyback_lines"]


# ------------------------------------------------------------------ spines
def spines(source: Source, networks: tuple, known: set, step, long: bool = False):
    """long: longer pieces of dendrites, for the headset."""
    from ..playback import open_movie
    from ..twophoton import spines as s3
    from ..twophoton import stacklook, zlayout, zstack
    movie = open_movie(source.path, 0, source.records or None)
    layout = zlayout.layout_of(movie, source.um[::-1])
    if layout is None:
        raise ValueError("it is no z series")
    if min(layout.um_per_px) <= 0:
        raise ValueError("the size of a pixel is not known. Open it in the data viewer and press Size of a pixel")

    def part(words):
        return lambda done, of: step(f"{words}, {100 * done / max(1, of):.0f} %")
    found = stacklook.look([movie], layout, 0, part("Checking the z series"))
    s = zstack.read_stack(movie, layout, 0, None, True, found.without_even() if found.moves else None, found.elsewhere, found.dark, step=part("Reading the images"))
    images, size = s3.resampled(s.images, s.size_um, (UM, UM))
    if min(images.shape[1:]) < TILE or len(images) < 2 * AROUND + 1:
        raise ValueError("it is too small")
    labels, spots, sure = np.zeros(images.shape, np.uint16), np.zeros((0, 3)), np.zeros(0)
    made = "without a network"
    if networks and not s3.missing():
        net = s3.Network(networks[0])
        both = [np.empty(images.shape, np.uint8) for _ in range(2)]
        for k, planes in enumerate(net.planes(images, size[0], part("Looking for spines"))):
            for a, p in zip(both, planes):
                a[k] = p
        got = s3.find(*both, images, size, s.z_um, s3.Settings(spine_peak=s3.LOW))  # also what it doubts, and what a second look turns down: that teaches most
        labels, made = got.spine_labels.astype(np.uint16), Path(networks[0]).name
        z = np.interp([x.z_um for x in got.spines], s.z_um, np.arange(len(s.z_um)))
        spots = np.column_stack([np.rint(z), [x.y_um / size[1] - 0.5 for x in got.spines], [x.x_um / size[2] - 0.5 for x in got.spines]]) if got.spines else spots
        sure = np.array([x.probability for x in got.spines])
    whole, sides = _whole_numbers(images), _Sides(s.images, s.size_um, part("Deconvolving"))
    top = int(np.ceil(_first_line(movie) * s.size_um[1] / size[1]))
    if long:
        step("Following the dendrites")
        for number, (box, way) in enumerate(_long_pieces(s.images, s.size_um, spots * size + np.array(size) / 2, images.shape, size, top), files.LONG):
            if number in known:
                continue
            first, shape = np.array([b.start for b in box]), np.array([b.stop - b.start for b in box])
            at, way = spots - first, way / size - 0.5 - first
            near = np.array([(((way - a) * size / (BESIDE_UM[0], BESIDE_UM[1], BESIDE_UM[1])) ** 2).sum(1).min() < 1 for a in at], bool)
            asked = np.flatnonzero(near & (at[:, 0] >= 1) & (at[:, 0] <= shape[0] - 2) & (at[:, 1:] >= AT_EDGE).all(1) & (at[:, 1:] <= shape[1:] - 1 - AT_EDGE).all(1))
            half = shape * size / 2
            yield Question("spines", source.setup, source.base, whole[box], um=(size[1], size[2]), z_um=np.asarray(s.z_um[box[0]], np.float32),
                           marks=_renumbered(labels[box], asked + 1), places=at[asked].astype(np.float32), sure=sure[asked].astype(np.float32), way=way.astype(np.float32),
                           made=made, name=files.name_for(source.base, number), **sides.around(first * size + half, half, MARGIN_UM, half[0] + 2 * MARGIN_UM))
        return
    for number, (d, y0, x0) in enumerate(_places_for_spines(images, spots, _chance(source), top)):
        if number in known:
            continue
        box = slice(d - AROUND, d + AROUND + 1), slice(y0, y0 + TILE), slice(x0, x0 + TILE)
        at = spots - (d - AROUND, y0, x0)
        asked = np.flatnonzero((at[:, 0] >= 1) & (at[:, 0] <= 2 * AROUND - 1) & (at[:, 1:].min(1, initial=np.inf) >= AT_EDGE)
                               & (at[:, 1:].max(1, initial=0) <= TILE - 1 - AT_EDGE)) if len(at) else np.zeros(0, int)
        asked = asked[np.lexsort((at[asked, 2], at[asked, 1]))]
        marks, there, how_sure = _renumbered(labels[box], asked + 1), at[asked], sure[asked]
        spot = _upright(images, (d, y0, x0), size, at[:, 1:][np.abs(at[:, 0] - AROUND) <= AROUND])
        if spot is not None:
            marks[marks > len(asked)] += 1  # the numbers of those that are not asked about come after it
            marks[_ball(spot, size, marks.shape) & (marks == 0)] = len(asked) + 1
            there, how_sure = np.vstack([there, spot]), np.append(how_sure, np.nan)
        yield Question("spines", source.setup, source.base, whole[box], um=(size[1], size[2]), z_um=np.asarray(s.z_um[box[0]], np.float32),
                       marks=marks, places=there.astype(np.float32), sure=how_sure.astype(np.float32), upright=np.arange(len(there)) >= len(asked), made=made,
                       name=files.name_for(source.base, number), **sides.around([(d + 0.5) * size[0], *((v + TILE / 2) * n for v, n in zip((y0, x0), size[1:]))],
                                                                                [n / 2 * v for n, v in zip((2 * AROUND + 1, TILE, TILE), size)]))


def _long_pieces(images, size_um, spots_um, shape, size, top: int = 0) -> list[tuple]:
    """[(slices of the images with this shape and size of a voxel, way [place, (z, y, x)] in µm from the corner of the stack)]. images: of the stack, with voxels of
    size_um. spots_um: where a network sees spines, for there are dendrites. top: lines that show nothing."""
    from ..twophoton import dendrite
    finder = dendrite.Finder(images, size_um)
    left, plane = finder.light.max(0), finder.size[1:]
    left[:int(np.ceil(top * size[1] / plane[0]))] = 0
    seeds, out = [], []
    for y, x in spots_um[:, 1:]:  # those with the most spines around them first
        seeds.append((-(np.hypot(*(spots_um[:, 1:] - (y, x)).T) < 5).sum(), y, x))
    seeds = [s[1:] for s in sorted(seeds)]
    for _ in range(LONG_TRIES):
        seeds = [s for s in seeds if left[tuple(np.minimum((np.array(s) / plane).astype(int), np.array(left.shape) - 1))]]
        if seeds:
            at = seeds.pop(0)
        else:  # the brightest place that is left
            j, i = np.unravel_index(left.argmax(), left.shape)
            if left[j, i] < 2 * dendrite.CLEAR * finder.noise:
                break
            at = (j + 0.5) * plane[0], (i + 0.5) * plane[1]
        points = finder.whole(*at)
        way = finder.way(points) if len(points) > 1 else np.zeros((0, 3))
        free = np.ones(left.shape, bool)
        free[tuple(np.clip((np.vstack([(0, *at), way])[:, 1:] / plane).astype(int), 0, np.array(left.shape) - 1).T)] = False
        new = way[left[tuple(np.clip((way[:, 1:] / plane).astype(int), 0, np.array(left.shape) - 1).T)] > 0]  # where it lies along another one it is not shown twice
        left[ndimage.distance_transform_edt(free, sampling=plane) < SAME_WAY_UM] = 0
        while len(new) > 1:
            large = np.maximum.accumulate(np.ptp(np.stack([np.maximum.accumulate(new[:, 1:]), np.minimum.accumulate(new[:, 1:])]), axis=0).max(1)) > LONG_UM
            broken = np.hypot(*np.diff(new[:, 1:], axis=0).T) > 2 * dendrite.EVERY / dendrite.IN_Z
            end = min(int(large.argmax()) if large.any() else len(new), int(broken.argmax()) + 1 if broken.any() else len(new))
            piece, new = _in_a_box(new[:end], shape, size, top), new[end:]
            if piece is not None:
                out.append(piece)
        if len(out) >= LONG_EACH:
            break
    return out[:LONG_EACH]


def _in_a_box(way, shape, size, top: int) -> tuple | None:
    """What of it is in an image that is some TILEs high and wide: the training cuts it into these again. None: too little."""
    from ..twophoton.dendrite import length_um
    box = []
    for axis in (1, 2):
        first, n = (top if axis == 1 else 0), shape[axis]
        first = min(first, n - TILE)
        low, high = way[:, axis].min() / size[axis], way[:, axis].max() / size[axis]
        many = int(np.clip(np.ceil((high - low + 2 * MARGIN_UM / size[axis]) / TILE), 1, min(LONG_TILES, (n - first) // TILE)))
        start = int(np.clip(round((low + high - many * TILE) / 2), first, n - many * TILE))
        box.append(slice(start, start + many * TILE))
    inside = np.all([(way[:, k + 1] / size[k + 1] >= b.start + AT_EDGE) & (way[:, k + 1] / size[k + 1] <= b.stop - AT_EDGE) for k, b in enumerate(box)], axis=0)
    parts, n = ndimage.label(inside)
    if not n:
        return None
    way = way[parts == 1 + np.argmax(np.bincount(parts.ravel())[1:])]
    if length_um(way * (0, 1, 1)) < LEAST_LONG_UM:
        return None
    low, high = int(way[:, 0].min() / size[0]) - DEEPER, int(way[:, 0].max() / size[0]) + DEEPER + 1
    return (slice(max(0, low), min(shape[0], high)), *box), way


def _upright(images, corner, size, marks) -> np.ndarray | None:
    """(depth, line, pixel) in the image with this corner (its middle depth, first line and pixel): the best place on a dendrite where a spine may point straight
    up or down. marks: lines and pixels of what a network has marked in it."""
    d, *first = corner
    more = int(np.ceil(upright.MARGIN_UM / size[1]))
    a = [max(0, v - more) for v in first]
    cut = tuple(slice(s, v + TILE + more) for s, v in zip(a, first))
    deep = int(np.ceil(4 / size[0]))  # depths above and below, in which something may cross
    off = np.subtract(first, a)
    found = upright.places(images[(slice(d - AROUND + 1, d + AROUND), *cut)], images[(slice(max(0, d - deep), d + deep + 1), *cut)], size[1], marks + off) - off
    edge = AROUND_SPOT_UM / size[1]  # one has to see the dendrite on both sides
    found = found[(found.min(1, initial=np.inf) >= edge) & (found.max(1, initial=0) <= TILE - 1 - edge)]
    if not len(found):
        return None
    y, x = found[0].astype(int)
    light = images[d - AROUND:d + AROUND + 1, first[0] + y - 1:first[0] + y + 2, first[1] + x - 1:first[1] + x + 2].mean((1, 2))
    return np.array([1 + light[1:-1].argmax(), y, x], float)


def _ball(at, size, shape) -> np.ndarray:
    """What is so near to a place: in its depth, and in the plane."""
    k, y, x = np.ogrid[tuple(slice(0, n) for n in shape)]
    return (k == at[0]) & (np.hypot((y - at[1]) * size[1], (x - at[2]) * size[2]) <= SPOT_UM)


class _Sides:
    """What is around the images, averaged and deconvolved, for the views from the side."""

    def __init__(self, images, size_um, step):
        from ..twophoton import psf_guess, sharpen
        guess, more = psf_guess.guess(images, size_um, step), None
        self.made = f"The PSF could not be found in the images: {guess.why}" if not guess else ""
        if guess and any(sharpen.axes(size_um, guess.fwhm_um)):
            more, rounds = sharpen.sharpen(images, size_um, guess.fwhm_um, GUESSED, step)
            z, y, x = guess.fwhm_um
            self.made = f"PSF found in the images: {z:.1f} µm in z, {x:.1f} µm in x and y; {rounds} rounds"
        elif guess:
            self.made = "The pixels and the steps in z are too large for the PSF"
        by = max(1, int(FINEST[1] / size_um[0] + 1e-6))  # depths that become one
        self.images = np.stack([_whole_numbers(self._joined(a, size_um, by)) for a in (images, more) if a is not None])
        self.size_um = float(by * size_um[0]), *(float(n * d / m) for n, d, m in zip(images.shape[1:], size_um[1:], self.images.shape[2:]))

    @staticmethod
    def _joined(images, size_um, by: int) -> np.ndarray:
        """Not finer than FINEST."""
        n = -(-len(images) // by) * by
        images = np.pad(images, ((0, n - len(images)), (0, 0), (0, 0)), mode="edge").reshape(n // by, by, *images.shape[1:]).mean(1, dtype=np.float32)
        for axis, d in ((1, size_um[1]), (2, size_um[2])):
            m = max(1, round(images.shape[axis] * d / FINEST[0]))
            if m < images.shape[axis]:
                from ..twophoton.spines import _linear
                images = ndimage.gaussian_filter1d(images, 0.4 * (images.shape[axis] / m - 1), axis=axis)
                images = _linear(images, (np.arange(m) + 0.5) * images.shape[axis] / m - 0.5, axis)
        return images

    def around(self, middle_um, half_um, side_um: float = SIDE_UM, deep_um: float = DEEP_UM) -> dict:
        """The fields of the question whose image has this middle and is so large. side_um: more to each side; deep_um: from its middle up and down."""
        reach = deep_um, *(h + side_um for h in half_um[1:])
        first = [max(0, int((m - r) / d)) for m, r, d in zip(middle_um, reach, self.size_um)]
        last = [int(np.ceil((m + r) / d)) for m, r, d in zip(middle_um, reach, self.size_um)]
        return {"sides": self.images[(slice(None), *(slice(a, b) for a, b in zip(first, last)))].copy(), "sides_um": self.size_um, "sides_made": self.made,
                "sides_from": tuple(float(m - h - a * d) for m, h, a, d in zip(middle_um, half_um, first, self.size_um))}


def _places_for_spines(images, spots, chance, top: int = 0) -> list[tuple]:
    """(depth in the middle, first line, first pixel) of images that show each possible spine once, and in between some of places that are bright without
    one: there a network may have missed them. top: lines that show nothing."""
    n, h, w = images.shape
    room = TILE // 2 - 2 * AT_EDGE - 8
    top = min(top, h - TILE)

    def around(d, y, x):
        y, x = (v + chance.integers(-room, room + 1) for v in (y, x))  # not always in the middle
        return int(np.clip(d, AROUND, n - 1 - AROUND)), int(np.clip(round(y - TILE / 2), top, h - TILE)), int(np.clip(round(x - TILE / 2), 0, w - TILE))

    def in_it(tile, at, by=0):
        d, y0, x0 = tile
        return (np.abs(at[:, 0] - d) <= AROUND - 1) & (at[:, 1] >= y0 + by) & (at[:, 1] < y0 + TILE - by) & (at[:, 2] >= x0 + by) & (at[:, 2] < x0 + TILE - by)
    out, left = [], np.array([y >= top for _, y, _ in spots], bool)
    for k in chance.permutation(len(spots)):
        if left[k]:
            tile = around(*spots[k])
            left &= ~in_it(tile, spots, AT_EDGE)
            left[k] = False
            out.append(tile)
    # bright places: of blocks of 32 x 32 pixels, those with the largest differences in them
    blocks = images[AROUND:n - AROUND, :h // 32 * 32, :w // 32 * 32].reshape(n - 2 * AROUND, h // 32, 32, w // 32, 32)
    contrast = np.percentile(blocks[:, :, ::4, :, ::4], 98, (2, 4)) - np.percentile(blocks[:, :, ::4, :, ::4], 50, (2, 4))
    best = np.argsort(-contrast, axis=None)[:max(40, contrast.size // 20)]
    empty = []
    for k in chance.permutation(best):
        d, j, i = np.unravel_index(k, contrast.shape)
        tile = around(d + AROUND, 32 * j + 16, 32 * i + 16)
        if not (len(spots) and in_it(tile, spots).any()) and all(abs(tile[0] - t[0]) > 2 * AROUND or max(abs(tile[1] - t[1]), abs(tile[2] - t[2])) >= TILE for t in empty):
            empty.append(tile)
    if not out:
        return empty
    every = 5  # one of them after so many others
    return [t for k in range(0, len(out), every) for t in (*out[k:k + every], *empty[k // every:k // every + 1])]


def _whole_numbers(images: np.ndarray) -> np.ndarray:
    """As int16, in steps so small that they disappear in the noise: that makes small files."""
    middle = images[len(images) // 2]
    noise = float(np.median(np.abs(np.diff(middle, 2, axis=-1)))) or float(np.std(middle)) / 50 or 1.0
    low, high = np.percentile(images[:, ::4, ::4], (0.1, 100))
    return np.clip(np.rint((images - low) * min(3 / noise, 30000 / max(high - low, 1e-9))), -32000, 32000).astype(np.int16)


def _renumbered(labels: np.ndarray, asked) -> np.ndarray:
    """Numbers from 1 on for the marks that are asked about, in this order; higher ones for all others."""
    present = np.unique(labels[labels > 0])
    new = np.zeros(int(labels.max(initial=0)) + 1, np.uint16)
    new[present] = np.arange(len(present)) + len(asked) + 1
    new[np.asarray(asked, int)] = np.arange(len(asked)) + 1
    return new[labels]


# ------------------------------------------------------------------ cells
def cells(source: Source, networks: tuple, known: set, step, layer: int | None = None):
    """Of one layer: the one with the fewest questions so far. The numbers of its questions begin with 100 times that of the layer."""
    from ..playback import open_movie
    from ..twophoton import celljob
    from ..twophoton import cells as finder
    from ..twophoton.settings import TWOPHOTON
    movie = open_movie(source.path, 0, source.records or None)
    if layer is None:
        layer = min(range(movie.layers), key=lambda k: (sum(n // 100 == k for n in known), k))
    movie = open_movie(source.path, layer, source.records or None)

    def part(words):
        return lambda done, of: step(f"{words}, {100 * done / max(1, of):.0f} %")
    network = networks[0] if networks and not finder.missing() else ""
    # the search of the data viewer, with what only one image shows: there a network can learn the most
    plan = celljob.plan_for(movie, network, {**TWOPHOTON["cells"], "found_by": "one"}, layer, source.um)
    images, labels, sure, by = celljob.at_once(plan, lambda name, done, of: part(celljob.WORDS[name])(done, of))
    size, in_um = celljob.scale_of(movie, source.um)
    um = size if in_um else (0.0, 0.0)
    kinds = tuple(k for k in FROM if FROM[k] in images)
    in_one = finder.picture(images["mean"], images.get("activity"), "sum", images["highest"], images["across"])
    pictures = np.concatenate([_whole_numbers(np.asarray(a, np.float64)[None]) for a in (*(images[FROM[k]] for k in kinds), in_one)])
    hints = np.rint(127 * np.clip(images["hints"], -1, 1)).astype(np.int8) if "hints" in images else np.zeros((0, *labels.shape), np.int8)
    traces, hz = _over_time(movie, labels, images["shifts"], part("Brightness over time")) if labels.any() else (np.zeros((0, 0), np.float16), 0.0)
    sizes = np.bincount(labels.ravel(), minlength=len(sure) + 1)
    middles = np.array(ndimage.center_of_mass(labels > 0, labels, np.arange(1, len(sure) + 1))).reshape(-1, 2)
    # how clear each mark is, 0 to 1: how much of a usual cell the network sees in it. How bright it is beside what is around it says nothing about whether it is one
    likely = images["hints"][2] if "hints" in images else np.concatenate([[0], sure])[labels]
    clear = np.bincount(labels.ravel(), likely.ravel(), len(sizes))[1:] / np.maximum(sizes[1:], np.pi / 4 * np.prod(images["across"]))
    if plan.needs("network") and plan.needs("time"):  # what a network sees nowhere is no cell (by eye: none of 30 such places in recordings of the lab)
        labels = np.where(np.concatenate([[False], by[:, -1] & (by.sum(1) == 1)])[labels], 0, labels)
    for number, (y0, x0, h, w) in enumerate(_tiles(labels.shape, size[1] / size[0], CELLS_UM / um[1] if in_um else CELLS_PX, _chance(source), _first_line(movie))):
        if (number := 100 * layer + number) in known:
            continue
        box = slice(y0, y0 + h), slice(x0, x0 + w)
        inside = np.bincount(labels[box].ravel(), minlength=len(sizes))
        asked = np.array([k for k in np.unique(labels[box]) if k and inside[k] >= 0.8 * sizes[k]], int)
        asked = asked[np.argsort(-clear[asked - 1], kind="stable")]
        asked = np.concatenate([asked[:CLEAREST], _chance(source, number).permutation(asked[CLEAREST:])[:OTHERS]])
        asked = asked[np.lexsort((middles[asked - 1, 1], middles[asked - 1, 0] // 40))]
        places = np.column_stack([np.zeros(len(asked)), middles[asked - 1] - (y0, x0)]) if len(asked) else np.zeros((0, 3))
        yield Question("cells", source.setup, source.base, pictures[:, *box], (*kinds, "sum"), um, movie.aspect, marks=_renumbered(labels[box], asked),
                       places=places.astype(np.float32), sure=sure[asked - 1].astype(np.float32), hints=hints[:, *box],
                       traces=traces[asked - 1] if len(asked) else np.zeros((0, 0), np.float16), trace_hz=hz,
                       made=Path(network).name or "without a network", name=files.name_for(source.base, number))


def _tiles(shape, aspect: float, width: float, chance, top: int = 0) -> list[tuple]:
    """(first line, first pixel, lines, pixels) of images that cover the whole field from line `top` on, in an order by chance."""
    w = int(np.clip(width, 64, shape[1]))
    h = int(np.clip(w * aspect, 48, shape[0] - top))
    ys, xs = (np.linspace(first, n - m, int(np.ceil((n - first) / m - 0.15)) or 1).round().astype(int) for n, m, first in zip(shape, (h, w), (top, 0)))
    out = [(int(y), int(x), h, w) for y in ys for x in xs]
    return [out[k] for k in chance.permutation(len(out))]


def _over_time(movie, labels, shifts, step) -> tuple[np.ndarray, float]:
    """(ΔF/F of each cell [cell, sample], samples per second or 0). The cells are where the animal had moved them to."""
    at = np.unique(np.linspace(0, movie.n - 1, min(SAMPLES, movie.n)).astype(int))
    at = at[~movie.blank[at]]
    where = np.flatnonzero(labels)
    y, x = np.unravel_index(where, labels.shape)
    whose, n = labels.ravel()[where] - 1, int(labels.max())
    many, (h, w) = np.maximum(np.bincount(whose, minlength=n), 1), labels.shape
    out = np.zeros((n, len(at)), np.float32)
    for k, image in enumerate(movie.rows(at, 0, movie.height)):
        if k % 20 == 0:
            step(k, len(at))
        dy, dx = np.rint(shifts[at[k]]).astype(int)  # the frame has to be moved by this much to lie on the images
        out[:, k] = np.bincount(whose, image[np.clip(y - dy, 0, h - 1), np.clip(x - dx, 0, w - 1)], n) / many
    ground = np.percentile(out, 20, axis=1, keepdims=True)
    return ((out - ground) / np.maximum(np.abs(ground), 1e-3)).astype(np.float16), float(movie.fps or 0) * len(at) / max(1, movie.n)


# ------------------------------------------------------------------ body parts
def pose(source: Source, networks: tuple, known: set, step, number: int = EACH, binning: int = BINNING):
    """binning: so many pixels of the camera become one. Of the networks, each one proposes the parts that those before it do not know."""
    import copy

    from ..behaviour import choose, small, trackers
    from ..behaviour.settings import BEHAVIOUR
    step("Looking for images that differ")
    stem = Path(source.path).stem
    images = choose.from_recording(source.path, number, {f"{stem}_{k:06d}.png" for k in known})
    wanted, made = sources.body_parts(), ", ".join(Path(n).name for n in networks) or "without a network"
    finders = None
    images = [(name, np.array(small.small(image, None, binning))) for name, image in images]
    light = [(name, image) for name, image in images if np.ptp(np.percentile(image, (0.5, 99.5))) >= DARK]
    if images and not light:
        raise ValueError("its images are dark")
    for name, image in light:
        found = {}
        if finders is None:
            finders = []
            for network in networks:
                settings = copy.deepcopy(BEHAVIOUR["tracking"])
                settings.update(method="network", model=str(Path(network).resolve()), cores=1, binning=max(1, settings["binning"] // binning))
                finders.append(trackers.load(settings, *image.shape[::-1]))
        for finder in finders:
            found = {**finder.find_still(image), **found}
        found.pop(trackers.PUPIL, None)
        parts = [*found, *(p for p in wanted if p not in found)]
        at = [(0, found[p][1], found[p][0]) if p in found and found[p][2] >= PROPOSED else (np.nan,) * 3 for p in parts]
        yield Question("pose", source.setup, source.base, image[None], parts=tuple(parts), places=np.array(at, np.float32).reshape(-1, 3),
                       sure=np.array([found[p][2] if p in found else np.nan for p in parts], np.float32), made=made,
                       name=files.name_for(source.base, int(name[:-4].rpartition("_")[2])))


MAKE = {"spines": spines, "cells": cells, "pose": pose}


# ------------------------------------------------------------------ the process
def _known(folder, source: Source) -> set[int]:
    """Numbers of the questions that were made of this recording before."""
    whose = files.recording_of(files.name_for(source.base, 0))
    return {int(e.name.rpartition("__")[2]) for e in files.look(folder, source.game).values() if e.recording == whose}


def _place(folder, source: Source) -> tuple[str, tuple]:
    """(name of the place in the brain, position of the stage). Recordings of the same cells get the same name, which is that of the first of them: a
    training never learns from cells with which it is tested afterwards."""
    at = sources.stage_of(source)
    if at:
        seen = {}
        for e in files.look(folder, source.game).values():
            if e.setup == source.setup:
                seen.setdefault(e.recording, e.file)
        for file in seen.values():
            try:
                place, stage_um = files.glance(file, "place", "stage_um")
            except (OSError, ValueError):
                continue
            if len(stage_um) == len(at) and max(abs(a - b) for a, b in zip(stage_um, at)) < SAME_UM:
                return place, at
    return files.recording_of(files.name_for(source.base, 0)), at


def run(source: Source, folder: str, networks: tuple, news, scratch: str | None = None, scales: dict | None = None, long: bool = False, quest=None) -> None:
    """quest: of the lab itself (own.Quest); the desk has looked up that its code is allowed. long: longer pieces of dendrites (spines only). scales: sizes of a pixel as entered or found, for files that do not
    say it (zlayout.um_for). scratch: folder for what is only needed meanwhile. The desk deletes it, also after it has ended this process in the middle."""
    from ..compression import _set_low_priority
    from ..helpers import _end_with_program
    _set_low_priority()
    tempfile.tempdir = scratch
    threading.Thread(target=_end_with_program, daemon=True).start()
    n = 0
    try:
        place, at = _place(folder, source)
        if scales and source.game == "spines" and min(source.um) <= 0:
            from ..playback import open_movie
            from ..twophoton.zlayout import um_for
            source = replace(source, um=um_for(scales, open_movie(source.path, 0, source.records or None))[::-1])

        def step(words):
            news.put(("step", words))
        told = set()

        def warn(words):
            if words not in told:
                told.add(words)
                news.put(("warn", words))
        if quest is not None:
            from . import own, own_making
            made, most = own_making.questions(source, networks, _known(folder, source), step, quest, own.load(quest, allowed=True), warn), own_making.EACH
        else:
            made, most = MAKE[source.game](source, networks, _known(folder, source), step, **({"long": True} if long else {})), EACH
        for q in made:
            q.place, q.stage_um = q.place or place, at
            files.write(folder, q)
            news.put(("made", q.name))
            n += 1
            if n >= most:
                break
        news.put(("done", n))
    except (Exception, MemoryError) as error:  # said on the page, never more
        news.put(("failed", str(error) or repr(error)))


def main(arguments=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("game", choices=files.GAMES)
    p.add_argument("recording", type=Path, help="the movie: .bin, .avi or .eye")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--setup", default="start")
    p.add_argument("--called", default="")
    p.add_argument("--place", default="", help="the same for recordings of the same cells")
    p.add_argument("--number", type=int, default=EACH)
    p.add_argument("--first", type=int, default=0, help="number of the first one, with --called")
    p.add_argument("--network", nargs="*", default=(), help="that proposes the marks. Body parts: several, each one for the parts that those before it do not know")
    p.add_argument("--um", type=float, nargs=2, default=(0.0, 0.0), metavar=("Y", "X"), help="size of a pixel, for files that do not say it")
    p.add_argument("--binning", type=int, default=BINNING, help="body parts: so many pixels of the camera become one")
    p.add_argument("--layer", type=int, default=0, help="cells: of a recording with several, the first is 0")
    a = p.parse_args(arguments)
    source = Source(a.game, a.setup, a.recording.stem, str(a.recording), str(a.recording.parent), tuple(a.um))
    n, more = 0, {"pose": {"number": a.number, "binning": a.binning}, "cells": {"layer": a.layer}}.get(a.game, {})
    for q in MAKE[a.game](source, tuple(a.network), set(), lambda words: print(f"\r{words}   ", end="", flush=True), **more):
        q.place = a.place or a.called or files.recording_of(q.name)
        if a.called:
            q.recording, q.name = a.called, files.name_for(a.called, a.first + n)
        print(f"\r{files.write(a.out, q)}: {len(q.places)} marks", flush=True)
        n += 1
        if n >= a.number:
            break


if __name__ == "__main__":
    main()
