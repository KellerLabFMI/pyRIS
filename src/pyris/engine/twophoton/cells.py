"""The cells in the images of a two-photon time series, with a network that was trained in Cellpose (Stringer et al., Nat. Methods 2021).

  1. `picture`: the mean of the recording, the image of its activity, and the sum of these two and the brightest moment of each pixel (cellimages.py), one
     after the other. In the sum each is in units of how bright and how varied it is around there: so a dim cell stands out as much as a bright one. That is
     for a network that has learned from such images (tools/cellpose/training.py). The brightest moment by itself shows hardly any cell that mean and activity
     do not show. A network that was trained to see all three at once, each in a channel of its own, missed a third of the cells on two setups of the lab.
  2. `Network`: a Cellpose network in an .onnx file (made by tools/cellpose/export_model.py). For each pixel it gives a direction, which leads to the middle
     of the cell, and how likely it is that the pixel belongs to a cell. The image is brought to the size at which the network knows cells (30 pixels
     across, mostly), and given to it in tiles.
  3. `divided`: every pixel follows the directions. Those that end at the same place are one cell. A cell whose shape does not fit the directions is left out.
     If the edge of the image cuts it, its shape is not known: then they have to lead to one point, inside or outside of the image, and a second search has
     to find it.
  4. `agreed`: the cells of all images, each of them once. The search over time (cellactivity.py) is one more. `dark`: those in which nothing of the indicator
     can be seen are left out.

    found = find(mean, activity, (um_y, um_x), Network(path), highest=highest)        found.labels: 0 is no cell, 1 to n are the cells

The method, its tiles and its limits are those of Cellpose (https://github.com/MouseLand/cellpose, Copyright 2020 Howard Hughes Medical Institute, BSD 3-clause
licence); the code was written anew, without PyTorch. The networks that come with Cellpose were trained with images under CC-BY-NC.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
from scipy import ndimage, sparse, special

STEPS = 200  # that a pixel goes along the directions
OVERLAP = 0.1  # of the tiles, at least
FACTOR = 5.0  # by which the directions of a network are longer than 1
UNKNOWN_PICTURE = "each"  # for a network that does not say with what it was trained: in the sum it finds hardly more cells, but more that are none
TO_ONE_POINT = 0.5  # of Settings.misfit, for what the edge of the image cuts. Such finds are then right about as often as the others
ALIKE = 0.4  # two searches found the same cell if their outlines have so much in common, of all that is in either
ON_IT = 0.5  # share of the smaller of two outlines that lies on the other one: from here on only one of them is a cell
PICTURES = {"both": "Mean and activity in one", "all": "Mean, then activity, then all in one", "each": "Mean, then activity", "mean": "Mean", "activity": "Activity", "max": "Maximum",
            "sum": "Mean, activity and maximum in one"}
SERIES = {"each": ("mean", "activity"), "all": ("mean", "activity", "sum")}  # one image after the other
FOUND_BY = {"first": "One of the images, or two searches", "two": "Two searches", "one": "Any search"}  # which cells count, see together()
AS_LARGE = 0.7  # of the area of a round cell: what the mean does not show counts from here on. Smaller things are boutons and pieces of dendrites
WIDE = 2.0  # cells: the light of the maximum is made even over so far
AROUND = 1.54, 1.16  # cells: for the sum, each image is made even over so many lines and pixels
CUT = 1, 99.8  # of 100 pixels: those that are darker or brighter weigh no more in the sum
BESIDE = 0.08, 0.75  # cells: from where to where what is around a cell is looked at, see dark()
FOR_THE_EYE = {"even_0.5": 0.5, "even_1.5": 1.5}  # cells: a person chooses between these, and the brightest moment as it is
GUESS_PX, FITS = 28.0, (0.87, 1.15)  # the size of a cell, if that of a pixel is not known; a guess that fits so well is kept


@dataclass(frozen=True)
class Settings:
    diameter: float = 12.0  # of a cell, in the unit of the size of a pixel (µm). 0: found out, see sized()
    guess: float = 12.0  # for that
    likely: float = 0.5  # 0 to 1: a pixel from here on belongs to a cell
    misfit: float = 0.4  # the most by which the directions may differ from those of the shape. 0: not looked at
    smallest: float = 0.2  # of the area of a round cell of that diameter
    picture: str = ""  # what the network sees, see PICTURES. Empty: what is written in its file, or else UNKNOWN_PICTURE
    over_time: bool = True  # also look for pixels that are active together: cellactivity.py
    found_by: str = "first"  # see FOUND_BY


@dataclass
class Found:
    labels: np.ndarray  # [line, pixel], int32
    certain: np.ndarray = field(default_factory=lambda: np.zeros(0))  # for each cell: the mean of how likely its pixels are
    left_out: dict = field(default_factory=dict)  # why: how many
    by: np.ndarray = field(default_factory=lambda: np.zeros((0, 0), bool))  # [cell, search]: which of several searches found it, see agreed()
    search: str = ""  # the image, if it was one of several
    cut: np.ndarray = field(default_factory=lambda: np.zeros(0, bool))  # for each cell: the edge of the image cuts it, and only its directions speak for it

    @property
    def count(self) -> int:
        return len(self.certain)


# ---------------------------------------------------------------------- the image
def normalised(a: np.ndarray) -> np.ndarray:
    """1 of 100 pixels is darker than 0, and 1 of 100 brighter than 1."""
    a = np.asarray(a, np.float32)
    low, high = np.percentile(a, (1, 99))
    return (a - low) / (high - low) if high - low > 1e-6 * max(1.0, abs(high)) else np.zeros_like(a)


def picture(mean: np.ndarray, activity: np.ndarray | None = None, which: str = "both", highest: np.ndarray | None = None, across: tuple = (0.0, 0.0)) -> np.ndarray:
    """What the network sees, and what it has to be trained with. A cell that is silent is in the mean only, one that is dim at rest in the activity and in the
    brightest moment of each pixel. across: lines and pixels of a cell."""
    if which == "max" and highest is not None:
        return normalised(evened(highest, across))
    if which == "sum" and highest is not None:
        some = [lifted(mean, across), lifted(highest, across), *([] if activity is None else [activity])]
        return normalised(_cut(sum(map(_cut, some))))
    if which in ("mean", "max") or activity is None:
        return normalised(mean)
    return normalised(activity) if which == "activity" else normalised(normalised(mean) + normalised(activity))


def evened(a: np.ndarray, across: tuple) -> np.ndarray:
    """In units of the mean brightness around each pixel."""
    a = np.asarray(a, np.float32)
    a = a - min(0.0, float(a.min()))
    around = ndimage.gaussian_filter(a, [WIDE * k for k in across])
    return a / np.maximum(around, 1e-3 * around.max() + 1e-6)


def lifted(a: np.ndarray, across: tuple) -> np.ndarray:
    """How far each pixel is above the mean brightness around it, in units of how much the brightness varies there."""
    a, wide = np.asarray(a, np.float64), [w * k for w, k in zip(AROUND, across)]
    middle = ndimage.gaussian_filter(a, wide)
    spread = np.sqrt(np.maximum(ndimage.gaussian_filter(a * a, wide) - middle ** 2, 0))
    return ((a - middle) / np.maximum(spread, 1e-3 * np.median(spread) + 1e-9)).astype(np.float32)


def _cut(a: np.ndarray) -> np.ndarray:
    """0 to 1."""
    a = np.asarray(a, np.float32)
    low, high = np.percentile(a, CUT)
    return np.clip((a - low) / max(high - low, 1e-9), 0, 1)


def in_bytes(picture: np.ndarray) -> np.ndarray:
    """For the screen: 0 to 255 from black to white."""
    return np.round(255 * np.clip(picture, 0, 1)).astype(np.uint8)


def for_the_eye(highest: np.ndarray, mean: np.ndarray, across, wide: float) -> np.ndarray:
    """The brightest moment of each pixel, 0 to 1, in units of how bright it is around there. So a dim cell is easier to see, above all where little light arrives.
    The pixels themselves are not smoothed. across: lines and pixels of a cell. wide: the sigma of the Gaussian that says what is around, in cells."""
    a = np.asarray(highest, np.float32) - np.percentile(mean, 0.5)
    around = ndimage.gaussian_filter(a, [wide * k for k in across])
    return _cut(a / np.maximum(around, max(0.25 * float(np.median(around)), 1e-6)))  # where hardly any light is, the noise stays dark


def pictures_of(which: str, activity, highest) -> tuple:
    """The images that are searched one after the other: those of them that there are."""
    return tuple(k for k in SERIES.get(which, (which,)) if {"activity": activity, "max": highest, "sum": highest}.get(k, True) is not None)


def _scaled(a: np.ndarray, by: tuple) -> np.ndarray:
    """Made larger or smaller by these factors for lines and pixels."""
    from .spines import resampled
    return resampled(a[None], (1.0, 1.0, 1.0), tuple(1 / k for k in by))[0][0]


# ---------------------------------------------------------------------- the network
class Network:
    def __init__(self, path, threads: int = 0):
        """threads: 0: half of the processor."""
        import onnxruntime
        self.path = Path(path)
        onnxruntime.set_default_logger_severity(3)
        o = onnxruntime.SessionOptions()
        o.intra_op_num_threads, o.log_severity_level = threads or max(1, (os.cpu_count() or 2) // 2), 3
        o.add_session_config_entry("session.intra_op.allow_spinning", "0")  # waiting threads leave the processor to others
        self.session = onnxruntime.InferenceSession(str(self.path), o, providers=["CPUExecutionProvider"])
        inputs, outputs = self.session.get_inputs(), self.session.get_outputs()
        about = self.session.get_modelmeta().custom_metadata_map
        shape = inputs[0].shape
        if "cellpose" not in about or len(inputs) != 1 or len(shape) != 4 or not all(isinstance(n, int) for n in shape[1:]):
            raise ValueError(f"{self.path.name} is not a network of Cellpose. Make the file with tools/cellpose/export_model.py.")
        self.input, self.output = inputs[0].name, outputs[0].name
        self.channels, self.tile = shape[1], shape[2]
        self.half = inputs[0].type == "tensor(float16)"
        self.diameter = float(about.get("diameter") or 30)  # of a cell in pixels, as it knows them
        self.picture = about.get("picture") or ""  # with which it was trained, or is best with, see PICTURES
        self.licence = about.get("licence") or ""

    def __call__(self, image: np.ndarray, step=lambda done, of: None) -> np.ndarray:
        """image: with cells of self.diameter. Gives [3, line, pixel]: direction along lines and pixels, and how likely it is a cell (before the logistic
        function). step() is called before every tile."""
        t, (h, w) = self.tile, image.shape
        size = [max(t, n) for n in (h, w)]
        top, left = ((n - m) // 2 for n, m in zip(size, (h, w)))
        whole = np.zeros(size, np.float32)
        whole[top:top + h, left:left + w] = image
        rows, cols = (np.linspace(0, n - t, 1 if n == t else int(np.ceil((1 + 2 * OVERLAP) * n / t))).astype(int) for n in size)
        middle = np.abs(np.arange(t) - (t - 1) / 2)
        ramp = 1 / (1 + np.exp((middle - (t / 2 - 20)) / 7.5))  # the edges of a tile count less
        weight = np.outer(ramp, ramp).astype(np.float32)
        total, out = np.zeros(size, np.float32), np.zeros((3, *size), np.float32)
        places = [(y, x) for y in rows for x in cols]
        for k, (y, x) in enumerate(places):
            tile = np.zeros((1, self.channels, t, t), np.float16 if self.half else np.float32)
            tile[0, 0] = whole[y:y + t, x:x + t]
            step(k, len(places))
            got = self.session.run([self.output], {self.input: tile})[0]
            out[:, y:y + t, x:x + t] += got[0, -3:].astype(np.float32) * weight
            total[y:y + t, x:x + t] += weight
        return (out / total)[:, top:top + h, left:left + w]


def missing() -> str:
    """Why no network can be used here, or an empty text."""
    from . import spines
    return spines.missing()


# ---------------------------------------------------------------------- from directions to cells
def _ends(flow: np.ndarray, inside: np.ndarray) -> np.ndarray:
    """[(line, pixel), pixel of a cell]: where each of them gets to."""
    h, w = inside.shape
    field_ = np.where(inside, flow / FACTOR, 0).reshape(2, -1).astype(np.float32)
    at = np.array(np.nonzero(inside), np.float32)
    for _ in range(STEPS):
        y0, x0 = np.minimum(at[0].astype(np.int32), h - 2), np.minimum(at[1].astype(np.int32), w - 2)
        fy, fx = at[0] - y0, at[1] - x0
        k = y0 * w + x0
        for axis, n in ((0, h), (1, w)):
            f = field_[axis]
            step = (1 - fy) * ((1 - fx) * f[k] + fx * f[k + 1]) + fy * ((1 - fx) * f[k + w] + fx * f[k + w + 1])
            at[axis] = np.clip(at[axis] + step, 0, n - 1)
    return at


def _gathered(ends: np.ndarray, inside: np.ndarray) -> np.ndarray:
    """Pixels that end near each other have the same number."""
    edge = 5
    at = np.round(ends).astype(int) + edge
    many = np.zeros([n + 2 * edge for n in inside.shape], np.int32)
    np.add.at(many, tuple(at), 1)
    peaks = np.argwhere((many == ndimage.maximum_filter(many, 5)) & (many > 10))
    peaks = peaks[np.argsort(many[tuple(peaks.T)], kind="stable")]  # where two meet, the larger one takes it
    number, seed = np.zeros(many.shape, np.int32), np.zeros((2 * edge + 1,) * 2, bool)
    seed[edge, edge] = True
    for k, (y, x) in enumerate(peaks, 1):
        here = slice(y - edge, y + edge + 1), slice(x - edge, x + edge + 1)
        number[here][ndimage.binary_dilation(seed, np.ones((3, 3), bool), edge, many[here] > 2)] = k
    out = np.zeros(inside.shape, np.int32)
    out[inside] = number[tuple(at)]
    return out


def directions(labels: np.ndarray) -> np.ndarray:
    """[(line, pixel), line, pixel]: those that a network would have to give for these cells, of length 1. As in Cellpose: heat spreads from the middle of each
    cell, and the directions go where it is warmer."""
    padded = np.pad(labels, 1)
    w = padded.shape[1]
    flat = padded.ravel()
    pixels = np.flatnonzero(flat)
    out = np.zeros((2, *labels.shape), np.float32)
    if not len(pixels):
        return out
    number = np.full(flat.size, -1)
    number[pixels] = np.arange(len(pixels))
    rows, cols = [], []
    for way in (0, 1, -1, w, -w, w + 1, w - 1, 1 - w, -1 - w):
        same = flat[pixels + way] == flat[pixels]
        rows.append(np.flatnonzero(same))
        cols.append(number[pixels[same] + way])
    rows, cols = np.concatenate(rows), np.concatenate(cols)
    spread = sparse.csr_matrix((np.full(len(rows), 1 / 9), (rows, cols)), (len(pixels),) * 2)
    order = np.argsort(flat[pixels], kind="stable")
    starts = np.flatnonzero(np.diff(flat[pixels][order], prepend=-1))
    source, most = np.zeros(len(pixels)), 1
    for own in np.split(order, starts[1:]):
        y, x = np.divmod(pixels[own], w)
        source[own[((y - y.mean()) ** 2 + (x - x.mean()) ** 2).argmin()]] = 1
        most = max(most, int(np.ptp(y) + np.ptp(x) + 2))
    heat = np.zeros(len(pixels))
    for _ in range(2 * most):
        heat = spread @ (heat + source)
    all_ = np.zeros(flat.size)
    all_[pixels] = heat
    way = np.stack([all_[pixels + w] - all_[pixels - w], all_[pixels + 1] - all_[pixels - 1]])
    y, x = np.divmod(pixels, w)
    out[:, y - 1, x - 1] = way / (np.hypot(*way) + 1e-60)
    return out


def _to_one_point(at: np.ndarray, flow: np.ndarray) -> float:
    """By how much these directions differ from those that all lead to one point, wherever it lies. For a cell that the edge of the image cuts: its middle may be
    outside, and a network that has learned from pieces of images points there. at, flow: [(line, pixel), pixel of the cell]"""
    aside = (flow ** 2).sum(0) * np.eye(2)[..., None] - flow[:, None] * flow  # from the straight line through each pixel, along its direction
    middle, whole = at.mean(1), aside.sum(2)
    point = middle + np.linalg.solve(whole + 1e-3 * (np.trace(whole) + 1) * np.eye(2), np.einsum("ijk,jk->i", aside, at - middle[:, None]))  # nearest to all lines
    way = point[:, None] - at
    return float(((way / (np.hypot(*way) + 1e-9) - flow) ** 2).sum(0).mean())


def divided(raw: np.ndarray, s: Settings = Settings()) -> tuple[np.ndarray, dict, np.ndarray]:
    """(numbers of the cells, what was left out, the numbers of those that only their directions speak for, see _to_one_point) from what a network gives."""
    likely = float(np.clip(s.likely, 1e-6, 1 - 1e-6))
    inside, left = raw[2] > np.log(likely / (1 - likely)), {}
    cut = np.zeros(0, int)
    if min(inside.shape) < 2 or not inside.any():
        return np.zeros(inside.shape, np.int32), left, cut
    labels = _gathered(_ends(raw[:2], inside), inside)
    if s.misfit > 0 and labels.any():
        flow = raw[:2] / FACTOR
        off = ((directions(labels) - flow) ** 2).sum(0)
        many = np.bincount(labels.ravel())
        numbers = np.arange(len(many))
        bad = np.bincount(labels.ravel(), off.ravel()) / np.maximum(many, 1) > s.misfit
        bad[0] = False
        cut = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
        cut = cut[bad[cut]]
        for k in cut:
            at = np.nonzero(labels == k)
            bad[k] = _to_one_point(np.array(at), flow[:, *at]) > s.misfit * TO_ONE_POINT
        cut = cut[~bad[cut]]
        if bad.any():
            left["shape does not fit"] = int(bad.sum())
        labels = np.where(bad, 0, numbers)[labels].astype(np.int32)
    return labels, left, cut


def tidied(labels: np.ndarray, smallest: float = 0) -> tuple[np.ndarray, int]:
    """(each cell in one piece, without holes, numbered from 1 without gaps; how many were too small). smallest: pixels."""
    out, n, small = np.zeros(labels.shape, np.int32), 0, 0
    for k, box in enumerate(ndimage.find_objects(labels), 1):
        if box is None:
            continue
        parts, many = ndimage.label(labels[box] == k)
        if many > 1:
            parts = parts == np.bincount(parts.ravel())[1:].argmax() + 1
        cell = ndimage.binary_fill_holes(parts)
        cell &= (labels[box] == k) | (labels[box] == 0)  # one cell within another stays
        if cell.sum() < max(1.0, smallest):
            small += 1
            continue
        n += 1
        out[box][cell] = n
    return out, small


def scale(network: Network, um_per_px, s: Settings) -> tuple:
    """By how much lines and pixels are made larger for this network."""
    return tuple(float(d) * network.diameter / s.diameter for d in um_per_px)


def searches(network: Network, s: Settings, activity: np.ndarray | None, highest: np.ndarray | None) -> tuple:
    """The names of the images that this network looks at."""
    return pictures_of(s.picture or network.picture or UNKNOWN_PICTURE, activity, highest)


def ask(mean: np.ndarray, activity: np.ndarray | None, um_per_px, network: Network, s: Settings = Settings(), step=lambda done, of: None,
        highest: np.ndarray | None = None) -> np.ndarray:
    """What the network gives for these images, at its own size of a pixel: the slow part. Several images: one after the other."""
    which = s.picture or network.picture or UNKNOWN_PICTURE
    some, across = searches(network, s, activity, highest), [s.diameter / d for d in um_per_px]
    out = [network(_scaled(picture(mean, activity, one, highest, across), scale(network, um_per_px, s)), lambda k, n, i=i: step(i * n + k, len(some) * n))
           for i, one in enumerate(some)]
    return np.stack(out) if which in SERIES else out[0]


def hints(raw: np.ndarray, shape) -> np.ndarray:
    """[direction to the middle of its cell along lines, along pixels, how likely it belongs to one; line, pixel] of the recording, from what ask() gave: the
    mean of the images that were searched. Each is 1 at most, or a little more."""
    raw = raw.reshape(-1, *raw.shape[-3:])
    out = np.concatenate([raw[:, :2] / FACTOR, special.expit(raw[:, 2:])], 1).mean(0)
    return out[:, *_nearest(shape, out.shape[1:])]


def _nearest(shape, small) -> tuple:
    """The pixels of a smaller or larger image that lie on those of one with this shape."""
    return np.ix_(*(np.minimum((np.arange(n) + 0.5) * m / n, m - 1).astype(int) for n, m in zip(shape, small)))


def across(labels: np.ndarray, um_per_px, fewest: int = 8) -> float:
    """The diameter of most cells, in the unit of the size of a pixel; 0: there are too few to say it."""
    sizes = np.bincount(labels.ravel())[1:]
    sizes = sizes[sizes > 0]
    return float(np.median(2 * np.sqrt(sizes * um_per_px[0] * um_per_px[1] / np.pi))) if len(sizes) >= fewest else 0.0


def sized(labels: np.ndarray, um_per_px, s: Settings) -> Settings:
    """With the diameter that most of these cells have, which were found with the guess."""
    d = across(labels, um_per_px) or s.guess
    return replace(s, diameter=s.guess if FITS[0] < d / s.guess < FITS[1] else float(np.clip(d, s.guess / 2, s.guess * 2)))


def cells_in(raw: np.ndarray, shape, um_per_px, s: Settings = Settings(), names=(), images=()) -> Found:
    """The cells, in the pixels of the recording, from what ask() gave. names: of the images, see searches(). images: see together()."""
    found = searched(raw, shape, um_per_px, s, names)
    return found[0] if len(found) == 1 else together(found, um_per_px, s, images)


def searched(raw: np.ndarray, shape, um_per_px, s: Settings = Settings(), names=()) -> list[Found]:
    """The same for each image that was searched."""
    if raw.ndim == 4:
        return [replace(searched(one, shape, um_per_px, s)[0], search=str(name)) for one, name in zip(raw, names or [""] * len(raw), strict=True)]
    labels, left, cut = divided(raw, s)
    at = _nearest(shape, labels.shape)
    labels = labels[at]
    out, small = tidied(labels, smallest_of(um_per_px, s))
    if small:
        left["too small"] = small
    numbers, first = (a[1:] for a in np.unique(np.append(0, out), return_index=True))
    certain = np.asarray(ndimage.mean(special.expit(raw[2][at]), out, numbers)) if len(numbers) else np.zeros(0)
    return [Found(out, certain, left, cut=np.isin(labels.ravel()[first - 1], cut))]


def smallest_of(um_per_px, s: Settings) -> float:
    """Pixels that a cell has at least."""
    return s.smallest * np.pi / 4 * s.diameter ** 2 / (um_per_px[0] * um_per_px[1])


def only(found: Found, kept: np.ndarray, why: str = "") -> Found:
    """These of the cells, numbered anew. why: what the others are called in left_out."""
    left = {**found.left_out, why: int((~kept).sum())} if why and not kept.all() else found.left_out
    by, cut = (a[kept] if len(a) else a for a in (found.by, found.cut))
    return Found(np.concatenate([[0], np.where(kept, np.cumsum(kept), 0)])[found.labels].astype(np.int32), found.certain[kept], left, by, found.search, cut)


def clearer(found: Found, least: float) -> Found:
    """Only the cells that are so certain."""
    return only(found, found.certain >= least)


def together(found: list[Found], um_per_px, s: Settings, images=()) -> Found:
    """The cells that count, of all searches. Looked at by eye on two setups, without knowing which search it was: what only the mean image showed was a cell in
    34 of 35 places that could be told, only the activity (or the maximum) in 20 of 27, only the search over time in none of 30, two searches in 42 of 43. On
    recordings marked by people, small things that only the activity shows are none. What the edge of the image cuts and only one image shows was a cell in none
    of 4 places (and 11 of 25 on those recordings), if its shape does not speak for it. images: those of the recording, to leave out what is dark."""
    alone = {}
    if s.found_by == "first":
        large = smallest_of(um_per_px, replace(s, smallest=AS_LARGE))
        alone = {k: large if k else 0 for k, f in enumerate(found) if k == 0 or f.search in ("activity", "sum")}
    out = agreed(found, smallest_of(um_per_px, s), 1 if s.found_by == "one" else 2, alone)
    if s.found_by == "one" or not len(images):
        return out
    return only(out, ~dark(out.labels, images, [s.diameter / d for d in um_per_px]), "darker than what is around it")


def dark(labels: np.ndarray, images, across) -> np.ndarray:
    """[cell]: whether it is darker than what is around it, in every one of the images. Then it is a vessel, or a cell without the indicator, and its trace would
    be that of its surroundings. across: lines and pixels of a cell."""
    out, wide = [], [max(2, round(BESIDE[1] * n)) for n in across]
    for k, box in enumerate(ndimage.find_objects(labels), 1):
        near = tuple(slice(max(0, s.start - w), s.stop + w) for s, w in zip(box, wide))
        cell = labels[near] == k
        far = ndimage.distance_transform_edt(~cell, [1 / n for n in across])
        beside = (far > BESIDE[0]) & (far < BESIDE[1])
        free = beside & (labels[near] == 0)
        beside = free if free.sum() > cell.sum() / 4 else beside  # hardly anything but other cells around it
        out.append(beside.any() and all(a[near][cell].mean() < np.median(a[near][beside]) for a in images))
    return np.array(out, bool)


def agreed(found: list[Found], smallest: float = 0, least: int = 1, alone: dict | None = None) -> Found:
    """The cells of several searches in the same recording, each of them once: first those on which most searches agree. An outline holds the pixels that most
    of the searches which found the cell gave it; half of them are enough with the one that is most like the others. certain: the share of the searches that
    found it. least: so many have to find it, if there are as many. alone: {number of a search that needs no other one: from so many pixels on}, but not for
    what Found.cut says."""
    shape, left = found[0].labels.shape, {}
    for f in found:
        for why, n in f.left_out.items():
            left[why] = left.get(why, 0) + n
    first = np.cumsum([0, *(f.count for f in found)])
    at = [np.flatnonzero(f.labels) for f in found]
    if not first[-1]:
        return Found(np.zeros(shape, np.int32), np.zeros(0), left, np.zeros((0, len(found)), bool))
    each = sparse.csr_matrix((np.ones(sum(map(len, at)), np.float32), (np.concatenate([f.labels.ravel()[k] - 1 + n for f, k, n in zip(found, at, first)]), np.concatenate(at))),
                             (first[-1], int(np.prod(shape))))
    size = np.asarray(each.sum(1)).ravel()
    both = (each @ each.T).toarray()
    share, on_it = both / (size[:, None] + size - both), both / np.minimum(size[:, None], size)
    # for each cell, the one most like it in every search
    best = np.stack([a + share[:, a:b].argmax(1) if b > a else np.full(first[-1], -1) for a, b in zip(first[:-1], first[1:])], axis=1)
    alike = np.where(best >= 0, np.take_along_axis(share, np.maximum(best, 0), 1), 0)
    alike[alike < ALIKE] = 0
    cut = np.concatenate([f.cut if len(f.cut) else np.zeros(f.count, bool) for f in found])
    out, by, waiting, too_few = np.zeros(int(np.prod(shape)), np.int32), [], np.ones(first[-1], bool), 0
    for k in np.lexsort((-np.concatenate([f.certain for f in found]), -alike.sum(1))):
        if not waiting[k]:
            continue
        waiting[on_it[k] > ON_IT] = False
        enough = not cut[k] and any(alike[k][i] > 0 and size[k] >= pixels for i, pixels in (alone or {}).items())
        if (alike[k] > 0).sum() < min(least, len(found)) and not enough:
            too_few += 1
            continue
        those = [k, *(i for i in best[k][alike[k] > 0] if i != k)]
        pixels, many = np.unique(np.concatenate([each.indices[each.indptr[i]:each.indptr[i + 1]] for i in [k, *2 * those]]), return_counts=True)
        pixels = pixels[many > len(those)]  # each counts twice, and k once more
        free = pixels[out[pixels] == 0]
        if len(free) > max(ON_IT * len(pixels), smallest):
            by.append(alike[k] > 0)
            out[free] = len(by)
    if too_few:
        left["found by too few searches"] = too_few
    labels, _small = tidied(out.reshape(shape))
    by = np.array(by, bool).reshape(len(by), len(found))
    return Found(labels, by.mean(1), left, by)


def find(mean: np.ndarray, activity: np.ndarray | None, um_per_px, network: Network, s: Settings = Settings(), step=lambda done, of: None,
         highest: np.ndarray | None = None) -> Found:
    """mean, activity: [line, pixel]; um_per_px: (y, x). If the size of a pixel is not known: 1 for x, for y how much higher than wide it is, and the diameter
    in pixels."""
    if min(um_per_px) <= 0 or (s.diameter or s.guess) <= 0:
        raise ValueError("The size of a pixel and the diameter of a cell are needed.")
    if not s.diameter:  # a first look at the mean image
        s = sized(find(mean, None, um_per_px, network, replace(s, diameter=s.guess, picture="mean"), step).labels, um_per_px, s)
    return cells_in(ask(mean, activity, um_per_px, network, s, step, highest), np.shape(mean), um_per_px, s, searches(network, s, activity, highest),
                    [np.asarray(a) for a in (mean, activity, highest) if a is not None])


# ---------------------------------------------------------------------- outlines
def outline(cell: np.ndarray, within: float = 0.75) -> list[tuple[float, float]]:
    """(x, y) of the corners of a polygon around the pixels of a cell in one piece. It leaves out corners as long as it stays so many pixels near the edge."""
    padded = np.pad(cell, 1).astype(np.int8)
    follows: dict[tuple, list] = {}
    # along the edges of the pixels, the cell on the right hand
    for dy, dx, a, b in ((-1, 0, (0, 0), (0, 1)), (0, 1, (0, 1), (1, 1)), (1, 0, (1, 1), (1, 0)), (0, -1, (1, 0), (0, 0))):
        for y, x in np.argwhere((padded == 1) & (np.roll(padded, (-dy, -dx), (0, 1)) == 0)):
            follows.setdefault((y + a[0], x + a[1]), []).append((y + b[0], x + b[1]))
    if not follows:
        return []
    start = at = min(follows)  # at the top: on the outer edge
    line, way = [at], (0, 1)
    while True:
        nexts = follows[at]
        # where two pixels touch at a corner: to the right, so that the cell is not left
        turn = {(way[1], -way[0]): 0, way: 1, (-way[1], way[0]): 2}
        nexts.sort(key=lambda p: turn.get((p[0] - at[0], p[1] - at[1]), 3))
        to = nexts.pop(0)
        way, at = (to[0] - at[0], to[1] - at[1]), to
        if at == start:
            break
        line.append(at)
    points = np.array(line, float)[:, ::-1] - 1
    far = int(((points - points[0]) ** 2).sum(1).argmax())
    kept = np.concatenate([_fewer(points[:far + 1], within)[:-1], _fewer(np.concatenate([points[far:], points[:1]]), within)[:-1]])
    return [tuple(p) for p in kept.tolist()]


def _fewer(points: np.ndarray, within: float) -> np.ndarray:
    """A line with fewer points (Douglas and Peucker 1973)."""
    keep = np.zeros(len(points), bool)
    keep[[0, -1]] = True
    todo = [(0, len(points) - 1)]
    while todo:
        a, b = todo.pop()
        if b - a < 2:
            continue
        way, off = points[b] - points[a], points[a + 1:b] - points[a]
        length = np.hypot(*way)
        t = np.clip(off @ way / max(length ** 2, 1e-12), 0, 1)
        away = np.hypot(*(off - t[:, None] * way).T)
        k = int(away.argmax())
        if away[k] > within:
            keep[a + 1 + k] = True
            todo += [(a, a + 1 + k), (a + 1 + k, b)]
    return points[keep]
