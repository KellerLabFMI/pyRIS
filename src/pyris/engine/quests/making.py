"""New questions from a recording, in a process of its own with a low priority: desk.py starts it, and ends it at once when something is recorded.
Recordings are only read. Each question is written as a whole or not at all, so nothing is lost with the process.

    python -m pyris.engine.quests.making GAME RECORDING --out FOLDER [--setup NAME] [--called NAME] [--number N] [--network FILE] [--um Y X]

makes questions by hand, for example the first images that come with pyRIS (--called: the name that they get instead of that of the recording).
"""

from __future__ import annotations

import argparse
import threading
import zlib
from pathlib import Path

import numpy as np

from . import files
from .files import Question
from .sources import Source

EACH = 6  # questions from a recording at a time: there are others
TILE, UM = 128, 0.135  # spines: pixels of an image and their size in µm, as the networks of DeepD3 get them
AROUND = 2  # depths before and after the one in the middle. The first and the last are only there to look at
LOW = 0.3  # how sure a network has to be of a spine to ask about it: the ones that it doubts teach the most
AT_EDGE = 4  # pixels: what is nearer to the edge of an image is not asked about


def _chance(source: Source) -> np.random.Generator:
    """The same recording gives the same images in the same order each time, so the ones that are there already are known by their number."""
    return np.random.default_rng(zlib.crc32(f"{source.game} {source.base}".encode()))


# ------------------------------------------------------------------ spines
def spines(source: Source, network: str, known: set, step):
    from ..playback import open_movie
    from ..twophoton import spines as s3
    from ..twophoton import stackcheck, zstack
    movie = open_movie(source.path, 0, source.records or None)
    layout = zstack.layout_of(movie, source.um[::-1])
    if layout is None:
        raise ValueError("it is no z series")
    if min(layout.um_per_px) <= 0:
        raise ValueError("the size of a pixel is not known. Open it in the data viewer, 3D, and enter it there")

    def part(words):
        return lambda done, of: step(f"{words}, {100 * done / max(1, of):.0f} %")
    found = stackcheck.look([movie], layout, 0, part("Checking the z series"))
    s = zstack.read_stack(movie, layout, 0, None, True, found.without_even() if found.moves else None, found.elsewhere, found.dark, step=part("Reading the images"))
    images, size = s3.resampled(s.images, s.size_um, (UM, UM))
    if min(images.shape[1:]) < TILE or len(images) < 2 * AROUND + 1:
        raise ValueError("it is too small")
    labels, spots, sure = np.zeros(images.shape, np.uint16), np.zeros((0, 3)), np.zeros(0)
    made = "without a network"
    if network and not s3.missing():
        net = s3.Network(network)
        both = [np.empty(images.shape, np.uint8) for _ in range(2)]
        for k, planes in enumerate(net.planes(images, part("Looking for spines"))):
            for a, p in zip(both, planes):
                a[k] = p
        got = s3.find(*both, images, size, s.z_um, s3.Settings(spine_peak=LOW))
        labels, made = got.spine_labels.astype(np.uint16), Path(network).name
        z = np.interp([x.z_um for x in got.spines], s.z_um, np.arange(len(s.z_um)))
        spots = np.column_stack([np.rint(z), [x.y_um / size[1] - 0.5 for x in got.spines], [x.x_um / size[2] - 0.5 for x in got.spines]]) if got.spines else spots
        sure = np.array([x.probability for x in got.spines])
    whole = _whole_numbers(images)
    for number, (d, y0, x0) in enumerate(_places_for_spines(images, spots, _chance(source))):
        if number in known:
            continue
        box = slice(d - AROUND, d + AROUND + 1), slice(y0, y0 + TILE), slice(x0, x0 + TILE)
        at = spots - (d - AROUND, y0, x0)
        asked = np.flatnonzero((at[:, 0] >= 1) & (at[:, 0] <= 2 * AROUND - 1) & (at[:, 1:].min(1, initial=np.inf) >= AT_EDGE)
                               & (at[:, 1:].max(1, initial=0) <= TILE - 1 - AT_EDGE)) if len(at) else np.zeros(0, int)
        asked = asked[np.lexsort((at[asked, 2], at[asked, 1]))]
        yield Question("spines", source.setup, source.base, whole[box], um=(size[1], size[2]), z_um=np.asarray(s.z_um[box[0]], np.float32),
                       marks=_renumbered(labels[box], asked + 1), places=at[asked].astype(np.float32), sure=sure[asked].astype(np.float32), made=made,
                       name=files.name_for(source.base, number))


def _places_for_spines(images, spots, chance) -> list[tuple]:
    """(depth in the middle, first line, first pixel) of images that show each possible spine once, and in between some of places that are bright without
    one: there a network may have missed them."""
    n, h, w = images.shape
    room = TILE // 2 - 2 * AT_EDGE - 8

    def around(d, y, x):
        y, x = (v + chance.integers(-room, room + 1) for v in (y, x))  # not always in the middle
        return int(np.clip(d, AROUND, n - 1 - AROUND)), int(np.clip(round(y - TILE / 2), 0, h - TILE)), int(np.clip(round(x - TILE / 2), 0, w - TILE))

    def in_it(tile, at, by=0):
        d, y0, x0 = tile
        return (np.abs(at[:, 0] - d) <= AROUND - 1) & (at[:, 1] >= y0 + by) & (at[:, 1] < y0 + TILE - by) & (at[:, 2] >= x0 + by) & (at[:, 2] < x0 + TILE - by)
    out, left = [], np.ones(len(spots), bool)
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
    noise = float(np.median(np.abs(np.diff(middle, 2, axis=-1)))) or 1.0
    low = float(np.percentile(images[:, ::4, ::4], 0.1))
    return np.clip(np.rint((images - low) * (6 / noise)), -32000, 32000).astype(np.int16)


def _renumbered(labels: np.ndarray, asked) -> np.ndarray:
    """Numbers from 1 on for the marks that are asked about, in this order; higher ones for all others."""
    present = np.unique(labels[labels > 0])
    new = np.zeros(int(labels.max(initial=0)) + 1, np.uint16)
    new[present] = np.arange(len(present)) + len(asked) + 1
    new[np.asarray(asked, int)] = np.arange(len(asked)) + 1
    return new[labels]


# ------------------------------------------------------------------ body parts
def pose(source: Source, network: str, known: set, step):
    import copy

    from ..behaviour import choose, trackers
    from ..behaviour.settings import BEHAVIOUR
    step("Looking for images that differ")
    stem = Path(source.path).stem
    images = choose.from_recording(source.path, EACH, {f"{stem}_{k:06d}.png" for k in known})
    tracker = None
    for name, image in images:
        found = {}
        if network:
            if tracker is None:
                settings = copy.deepcopy(BEHAVIOUR["tracking"])
                settings.update(method="network", model=str(Path(network).resolve()), cores=1)
                tracker = trackers.load(settings, *image.shape[::-1])
            found = tracker.find_still(image)
        parts = [p for p in found if p != trackers.PUPIL]
        at = [(0, found[p][1], found[p][0]) if found[p][2] >= 0.3 else (np.nan,) * 3 for p in parts]
        yield Question("pose", source.setup, source.base, image[None], parts=tuple(parts), places=np.array(at, np.float32).reshape(-1, 3),
                       sure=np.array([found[p][2] for p in parts], np.float32), made=Path(network).name if network else "without a network",
                       name=files.name_for(source.base, int(name[:-4].rpartition("_")[2])))


MAKE = {"spines": spines, "pose": pose}


# ------------------------------------------------------------------ the process
def _known(folder, source: Source) -> set[int]:
    """Numbers of the questions that were made of this recording before."""
    whose = files.recording_of(files.name_for(source.base, 0))
    return {int(e.name.rpartition("__")[2]) for e in files.look(folder, source.game).values() if e.recording == whose}


def run(source: Source, folder: str, network: str, news) -> None:
    from ..compression import _set_low_priority
    from ..helpers import _end_with_program
    _set_low_priority()
    threading.Thread(target=_end_with_program, daemon=True).start()
    n = 0
    try:
        for q in MAKE[source.game](source, network, _known(folder, source), lambda words: news.put(("step", words))):
            files.write(folder, q)
            news.put(("made", q.name))
            n += 1
            if n >= EACH:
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
    p.add_argument("--number", type=int, default=EACH)
    p.add_argument("--network", default="")
    p.add_argument("--um", type=float, nargs=2, default=(0.0, 0.0), metavar=("Y", "X"))
    a = p.parse_args(arguments)
    source = Source(a.game, a.setup, a.recording.stem, str(a.recording), str(a.recording.parent), tuple(a.um))
    n = 0
    for q in MAKE[a.game](source, a.network, set(), lambda words: print(f"\r{words}   ", end="", flush=True)):
        if a.called:
            q.recording, q.name = a.called, files.name_for(a.called, n)
        print(f"\r{files.write(a.out, q)}: {len(q.places)} marks", flush=True)
        n += 1
        if n >= a.number:
            break


if __name__ == "__main__":
    main()
