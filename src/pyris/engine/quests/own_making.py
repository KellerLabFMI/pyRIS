"""New questions for a quest that a lab has described itself (own.py), in the process of making.py.

The images come from a folder: single images (all of one folder count as one recording), videos, widefield recordings (.wid: the mean image of each), or whatever the lab's own code reads (`images` in quest.py).
What is proposed comes from the network that was trained with the answers, or from the lab's own code (`propose`). They are only read.
"""

from __future__ import annotations

import fnmatch
import os
import zlib
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import numpy as np

from ..behaviour.labels import part_name
from . import files, sources
from .files import Question
from .own import CAMERAS, WIDEFIELD, Quest, short
from .sources import WIDE, Source

STILLS, VIDEOS, FILMS = (".png", ".jpg", ".jpeg", ".tif", ".tiff"), sources.VIDEOS, (".mp4", ".mov", ".mkv")  # FILMS: only some of their images can be read without all
EACH = 24  # questions at a time: nothing has to be searched in a whole recording first
LARGEST = 1024  # pixels of the larger side: larger images are made smaller, by whole numbers
BINNING = 2  # points in a video of the behaviour camera: as for the live tracking (making.BINNING)
FRAMES = 100  # of a widefield recording for its mean image, at equal distances
PAGES = 20  # of a file with several images, at equal distances
LOOKS = 60  # images of a film that are compared, to take some that differ
OF_A_FILM = 12  # that are taken of it
PROPOSED = 0.3  # how sure a network has to be of a point


# ------------------------------------------------------------------ where the images are
def recordings(folder, q: Quest, rests=lambda: False) -> list[Source]:
    """What questions can be made of: each video, each folder with single images, or each file for the lab's own code. FileNotFoundError: there is no such folder.
    rests: as for sources.shared()."""
    top = Path(folder)
    if not top.is_dir():
        raise FileNotFoundError(f"The folder with the images cannot be reached: {folder}")
    out, by_code = [], "images" in q.does
    setup = sources._name(short("-".join(filter(None, (top.parent.name, top.name)))))  # both: many folders are called "images"
    for f in sources._folders(top):
        inside = "-".join(f.relative_to(top).parts)
        stills = False
        try:
            changed = str(f.stat().st_mtime)  # as `at`: with new images it counts as another source, so it is looked through again
            entries = sorted((e.name, e.path, str(e.stat().st_mtime)) for e in os.scandir(f) if e.is_file() and not e.name.startswith("."))
        except OSError:
            continue
        if rests():
            raise InterruptedError
        for name, path, at in entries:
            end = Path(name).suffix.lower()
            base = short("-".join(filter(None, (inside, name if by_code else Path(name).stem))))
            if by_code:
                if fnmatch.fnmatch(name.lower(), q.files.lower()):
                    out.append(Source(q.game, setup, base, path, at=at))
            elif end == WIDE:  # those in a folder within the chosen one belong together, as single images do
                out.append(Source(q.game, setup, base, path, str(f), at=at, place=inside))
            elif end in VIDEOS + FILMS:
                out.append(Source(q.game, setup, base, path, str(f), at=at))
            stills |= end in STILLS
        if stills and not by_code:
            out.append(Source(q.game, setup, short(inside or top.name), str(f), str(top), at=changed))
    return out


def of_quest(shared, q: Quest, rests=lambda: False) -> list[Source]:
    if q.images.lower() == CAMERAS:
        return [replace(s, game=q.game) for s in sources.shared(shared, "pose", rests)]
    if q.images.lower() == WIDEFIELD:
        return [replace(s, game=q.game) for s in sources.shared(shared, sources.WIDEFIELD, rests)]
    return recordings(q.images, q, rests)


# ------------------------------------------------------------------ the images
def grey(a) -> np.ndarray:
    """[line, pixel]. ValueError: it is no image."""
    a = np.asarray(a)
    if a.ndim == 3 and a.shape[0] in (3, 4) and a.shape[-1] > 4:  # one colour after the other, as some programs write a TIFF
        a = np.moveaxis(a, 0, -1)
    if a.ndim == 3 and a.shape[-1] in (1, 2, 3, 4):
        a = a[..., 0] if a.shape[-1] < 3 else a[..., :3] @ np.array([0.299, 0.587, 0.114])
    if a.ndim != 2 or min(a.shape) < 8 or a.dtype.kind not in "uifb":
        raise ValueError(f"{a.dtype} {a.shape} is not an image")
    return np.nan_to_num(a.astype(np.float32)) if a.dtype.kind in "fb" or a.itemsize > 2 else a


def pages(path, most: int = PAGES) -> Iterator[tuple[int, np.ndarray]]:
    """(number, image) of a file with one image or several. most: only so many of them, at equal distances; 0: all."""
    path = Path(path)
    if path.suffix.lower() in (".tif", ".tiff"):
        import tifffile
        with tifffile.TiffFile(path) as tif:
            n = len(tif.pages)
            for k in np.unique(np.linspace(0, n - 1, min(n, most or n)).round().astype(int)).tolist():
                yield k, tif.pages[k].asarray()
    else:
        import imagecodecs
        yield 0, imagecodecs.imread(str(path))


def mean_of(path, step=lambda done, of: None) -> np.ndarray:
    """The mean image of a widefield recording: vessels and expression are seen better than in one frame."""
    from ..playback import open_movie
    return mean_of_movie(open_movie(path), step)


def mean_of_movie(movie, step=lambda done, of: None) -> np.ndarray:
    there = np.flatnonzero(~movie.blank[:movie.n]) if len(movie.blank) else np.arange(movie.n)
    if not len(there):
        raise ValueError("It has no frames with an image")
    some, total = np.unique(there[np.linspace(0, len(there) - 1, min(FRAMES, len(there))).round().astype(int)]), None
    for k, i in enumerate(some.tolist()):
        step(k, len(some))
        a = np.asarray(movie.frame(i), np.float32)
        total = a.copy() if total is None else total + a
    mean = total / len(some)
    if movie.stamp and mean.shape[0] > 1:  # there the camera has written the time
        mean[0, :movie.stamp] = mean[1, :movie.stamp]
    return mean


def _number(words: str) -> int:
    """Of an image, by its name: it stays the same when other images come into the folder."""
    return zlib.crc32(words.encode()) % 10 ** 9


def _film(path, most: int = 0) -> Iterator[tuple[int, np.ndarray]]:
    """(number, image) of a film; with `most`, only so many at equal distances."""
    from ..behaviour.video import library
    av = library()
    with av.open(str(path)) as film:
        stream = film.streams.video[0]
        rate = float(stream.average_rate or 30)
        if not most:
            for k, frame in enumerate(film.decode(stream)):
                yield k, frame.to_ndarray(format="gray")
            return
        seconds = float(film.duration or 0) / av.time_base
        seen = set()
        for t in np.linspace(0, seconds, most, endpoint=False):
            film.seek(int(t * av.time_base))  # to the last whole image before it
            for frame in film.decode(stream):
                if frame.time is None or frame.time >= t - 0.5 / rate:
                    k = round((frame.time or 0.0) * rate)
                    if k not in seen:
                        seen.add(k)
                        yield k, frame.to_ndarray(format="gray")
                    break


def files_in(folder) -> list[Path]:
    """All images and videos in a folder and those in it."""
    return [p for f in sources._folders(Path(folder)) for p in sorted(f.iterdir()) if p.suffix.lower() in STILLS + FILMS + VIDEOS and not p.name.startswith(".") and p.is_file()]


def images_of(path: Path, every: int = 1, say=print) -> Iterator[tuple[int, np.ndarray]]:
    """(number, image) of all images in a file; of a file with several only every so many. say: told if it cannot be read, or not to its end."""
    try:
        yield from _images_of(path, every)
    except Exception as error:
        say(f"{path.name} cannot be read: {error}")


def _images_of(path: Path, every: int) -> Iterator[tuple[int, np.ndarray]]:
    end = path.suffix.lower()
    if end in STILLS:
        yield from ((k, grey(image)) for k, image in pages(path, 0) if k % every == 0)
    elif end in FILMS:
        yield from ((k, image) for k, image in _film(path) if k % every == 0)
    elif end in VIDEOS:
        from ..behaviour.video import read_images
        images = read_images(path)[1]
        yield from ((k, np.asarray(images[k])) for k in range(0, len(images), every))


def _pictures(source: Source, known: set, code, step, warn) -> Iterator[tuple[int, str, object]]:
    """(number, name of the place, image or what the lab's code gives for one)"""
    path = Path(source.path)
    if code is not None and hasattr(code, "images"):
        for k, one in enumerate(code.images(path)):
            if k not in known:
                yield k, "", one
    elif path.suffix.lower() == WIDE:
        if 0 not in known:
            step("Reading the recording")
            yield 0, "", mean_of(path)
    elif source.image:  # the pyRIS that recorded it has made it (sources.Entries)
        if 0 not in known:
            yield 0, "", np.load(path, allow_pickle=False)
    elif path.is_dir():
        # by itself each image is a place of its own; those in a folder within the chosen one belong together, and a network is never tested with what it has learned from
        alone = source.records == source.path
        there = sorted(e.name for e in os.scandir(path) if e.is_file() and Path(e.name).suffix.lower() in STILLS and not e.name.startswith("."))
        for i in np.random.default_rng(zlib.crc32(source.base.encode())).permutation(len(there)).tolist():
            name = there[i]
            if Path(name).suffix.lower() not in (".tif", ".tiff") and _number(name) in known:
                continue
            try:
                for k, image in pages(path / name):
                    number = _number(f"{name} {k}" if k else name)
                    if number not in known:
                        yield number, Path(name).stem if alone else "", grey(image)
            except Exception as error:  # one damaged file does not hold up the others
                warn(f"{name} cannot be read: {error}")
    else:
        from ..behaviour import choose
        step("Looking for images that differ")
        if path.suffix.lower() in FILMS:
            looked = [(k, image) for k, image in _film(path, LOOKS) if k not in known]
            for i in choose.different([image for _, image in looked], OF_A_FILM):
                yield *looked[i][:1], "", looked[i][1]
        else:
            for name, image in choose.from_recording(path, OF_A_FILM, {f"{path.stem}_{k:06d}.png" for k in known}):
                yield int(name[:-4].rpartition("_")[2]), "", image


def in_bytes(a: np.ndarray) -> np.ndarray:
    if a.dtype == np.uint8:
        return a
    low, high = np.percentile(a, (0.1, 99.9))
    return np.rint(255 * np.clip((np.asarray(a, np.float32) - low) / max(float(high - low), 1e-9), 0, 1)).astype(np.uint8)


def small_enough(a: np.ndarray, least: int = 1) -> tuple[np.ndarray, int]:
    """(not larger than LARGEST, how many pixels became one along each side)"""
    by = max(least, int(np.ceil(max(a.shape) / LARGEST)))
    return smaller(a, by), by


def smaller(a: np.ndarray, by: int) -> np.ndarray:
    """by x by pixels made one."""
    if by < 2:
        return a
    h, w = (n // by * by for n in a.shape)
    return np.asarray(a[:h, :w], np.float32).reshape(h // by, by, w // by, by).mean((1, 3))


# ------------------------------------------------------------------ what is proposed
class _Proposals:
    """By the lab's code, or by the network, or none."""

    def __init__(self, q: Quest, networks: tuple, code, warn):
        self.q, self.warn, self.network = q, warn, networks[0] if networks else None
        self.code = code if code is not None and hasattr(code, "propose") else None
        self.made = "quest.py" if self.code else Path(self.network).name if self.network else "without a network"
        self._net = None

    def _loaded(self):
        if self._net is None:
            if self.q.kind == "choice":
                from .choice import Network
                self._net = Network(self.network, 2)
            elif self.q.kind == "place":
                from .placing import Network
                self._net = Network(self.network, 2)
            elif self.q.kind == "pose":
                from ..behaviour.model import PoseModel
                self._net = PoseModel(str(Path(self.network).resolve()), 1)
            else:
                from ..twophoton import cells
                self._net = cells.Network(self.network, 2)
        return self._net

    def _by_code(self, image):
        return self.code.propose(image.copy(), self.network)  # what it does to the image does not get into the question

    def choice(self, image, choices) -> dict:
        if self.code:
            got = self._by_code(image)
            if got and str(got[0]) not in choices:
                self.warn(f"propose() says {got[0]!r}, which is none of the answers: {', '.join(choices)}")
        else:
            got = self._loaded()(image) if self.network else None
        if not got or str(got[0]) not in choices:
            return {}
        return {"proposed": str(got[0]), "sure": np.array([got[1]], np.float32)}

    def place(self, image) -> dict:
        """Not if the network is not sure: whoever answers begins with the place on the image before then, which is mostly nearer."""
        from . import template
        if self.code:
            got, sure = self._by_code(image), np.nan
            if got is not None and not template.is_place(got):
                raise ValueError(f"propose() gave {got!r}, not the five numbers for a place of the template")
        elif self.network:
            found = self._loaded()(image)
            got, sure = found.placed if found.good else None, found.off
        else:
            got = None
        return {} if got is None else {"placed": np.asarray(got, float), "sure": np.array([sure], np.float32)}

    def pose(self, image) -> dict:
        found = {}
        if self.code:
            found = {part_name(p): tuple(map(float, v)) for p, v in (self._by_code(image) or {}).items()}
            if unknown := found.keys() - set(self.q.points):
                self.warn(f"propose() gives {', '.join(sorted(unknown))}, which the quest does not ask for: {', '.join(self.q.points)}")
        elif self.network:
            net = self._loaded()
            found = {p: (y, x, sure) for p, (x, y, sure) in zip(net.parts, net.find(image).tolist())}
        there = [found[p] if p in found and found[p][2] >= PROPOSED else None for p in self.q.points]
        return {"parts": self.q.points, "places": np.array([(0, *f[:2]) if f else (np.nan,) * 3 for f in there], np.float32),
                "sure": np.array([f[2] if f else np.nan for f in there], np.float32)}

    def cells(self, image, across: float) -> dict:
        from scipy import ndimage

        from .making import AT_EDGE, _renumbered
        labels, sure, hints = np.zeros(image.shape, np.uint16), None, None
        if self.code:
            got = self._by_code(image)
            if got is not None:
                labels = np.asarray(got)
                if labels.shape != image.shape or labels.dtype.kind not in "ui":
                    raise ValueError(f"propose() gave {labels.dtype} {labels.shape}, not whole numbers for an image of {image.shape}")
                kept, labels = np.unique(np.maximum(labels, 0), return_inverse=True)  # 1, 2, 3 ... whatever numbers the code has given
                if len(kept) > 2 ** 16:
                    raise ValueError(f"propose() gave {len(kept)} outlines in one image")
                labels = (labels.reshape(image.shape) + (kept[0] > 0)).astype(np.uint16)
        elif self.network:
            from ..twophoton import cells
            net, s = self._loaded(), cells.Settings(diameter=across, guess=cells.GUESS_PX, picture="mean")
            if not across:
                s = cells.sized(cells.find(image, None, (1.0, 1.0), net, replace(s, diameter=s.guess)).labels, (1.0, 1.0), s)
            raw = cells.ask(image, None, (1.0, 1.0), net, s)
            found = cells.cells_in(raw, image.shape, (1.0, 1.0), s)
            labels, sure = found.labels.astype(np.uint16), found.certain
            hints = np.rint(127 * np.clip(cells.hints(raw, image.shape), -1, 1)).astype(np.int8)
        there = np.unique(labels[labels > 0]).astype(int)
        if len(there) == 0:
            return {} if hints is None else {"hints": hints}
        middles = np.array(ndimage.center_of_mass(labels > 0, labels, there)).reshape(-1, 2)
        inside = ((middles >= AT_EDGE) & (middles <= np.array(image.shape) - 1 - AT_EDGE)).all(1)
        chance = np.random.default_rng(zlib.crc32(image.tobytes()))
        likely = np.ones(len(there)) if sure is None else np.asarray(sure)[there - 1]
        some = np.flatnonzero(inside)
        some = some[np.argsort(-likely[some], kind="stable")]
        from .making import CLEAREST, OTHERS
        some = np.concatenate([some[:CLEAREST], chance.permutation(some[CLEAREST:])[:OTHERS]])  # as for the cells: nobody likes to say no all the time
        some = some[np.lexsort((middles[some, 1], middles[some, 0] // 40))]
        out = {"marks": _renumbered(labels, there[some]), "places": np.column_stack([np.zeros(len(some)), middles[some]]).astype(np.float32),
               "sure": likely[some].astype(np.float32) if sure is not None else np.full(len(some), np.nan, np.float32)}
        return out if hints is None else {**out, "hints": hints}


# ------------------------------------------------------------------ the questions
def questions(source: Source, networks: tuple, known: set, step, q: Quest, code=None, warn=print) -> Iterator[Question]:
    """code: of the lab, as own.load() gives it. warn: told what somebody should put right."""
    from .making import _whole_numbers
    proposals, n = _Proposals(q, networks, code, warn), 0
    from_camera = Path(source.path).suffix.lower() in VIDEOS
    for number, place, one in _pictures(source, known, code, step, warn):
        more = one if isinstance(one, dict) else {"image": one}
        if more.get("image") is None:
            raise ValueError('images() gave a dict without "image"')
        image = grey(more["image"])
        image, by = small_enough(image if q.kind == "cells" else in_bytes(image), BINNING if from_camera and q.kind == "pose" else 1)
        about = {"title": str(more.get("question") or "")}
        n += 1
        step(f"Image {n}")
        if q.kind == "cells":
            across = q.size_px / by
            image, about["across_px"] = _whole_numbers(np.asarray(image, np.float64)[None])[0], across
            about |= {"kinds": ("mean",), **proposals.cells(image, across)}
        else:
            image = np.rint(image).astype(np.uint8)
            if q.kind == "place":
                about["um"] = (q.px_um * by,) * 2
            if q.kind in ("pose", "place"):
                about |= getattr(proposals, q.kind)(image)
            else:
                about["choices"] = tuple(map(str, more.get("choices") or ()))
                about |= proposals.choice(image, about["choices"] or q.choices)
        place = source.place or place and f"{source.base}/{place}"
        yield Question(q.game, source.setup, source.base, image[None], made=proposals.made, place=place,
                       name=files.name_for(source.base, number), **about)
