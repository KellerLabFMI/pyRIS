"""Dendrites and spines in the images of a z series, with a network that was trained in DeepD3 (Fernholz et al., PLoS Comput. Biol. 2024).

  1. `Network`: a DeepD3 network in an .onnx file (made by tools/deepd3/export_model.py) gives two probabilities for each pixel of a plane:
     dendrite and spine. The planes are brought to the pixels with which it was trained (or left as they are), and given to it in tiles of 128 pixels
     whose darkest and brightest value become -1 and 1, as DeepD3 does it.
  2. `find`: everything in three dimensions and in µm. Dendrites are what is connected and large enough. A spine is a part of the spine
     probability with a peak; two peaks that touch are two spines, divided halfway. Peaks above each other are one spine, also if the network, which
     looks at each depth by itself, saw nothing at a depth between them. Spines without a dendrite nearby are left out.
  3. `centre_lines`: the length of a dendrite with its branches, for the number of spines per µm.

The two-photon image of a spine is several times longer in z than the spine itself, so volumes and lengths are those of the image. They can be
compared between recordings that were made in the same way, not with those from electron microscopy.
"""

from __future__ import annotations

import csv
import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
from scipy import ndimage, sparse
from scipy.sparse import csgraph
from scipy.spatial import cKDTree

from .secondlook import LOW

TILE, STEP = 128, 80  # of a tile, and from one to the next: every pixel is seen away from an edge
MAX_VOXELS = 300e6  # of the resampled stack
AROUND = np.ones((3, 3, 3), bool)  # what touches at a corner is connected
LONG_UM = 4.5  # so far apart in z are two peaks of one spine at most. In the lab's stacks it looks longer (thin dendrites: 8 µm), but its peaks lie nearer


@dataclass(frozen=True)
class Settings:
    """Probabilities from 0 to 1, sizes in µm. DeepD3 itself takes 0.7 and 0.8 for the first two: in stacks of the lab with 2 µm from one depth to
    the next it then missed more than half of the clear spines. spine_peak: a person judged 147 places in 11 such stacks. With 0.4, 91 % of the marks
    were spines and 81 % of the spines had a mark; with 0.6, 89 and 64 %."""

    dendrite: float = 0.5
    spine_peak: float = 0.4  # at the brightest voxel of a spine
    spine_likely: float = 0.6  # in its place, if a second look at each mark comes with the network (secondlook.py)
    spine_edge: float = 0.25  # what still belongs to it
    min_dendrite_um3: float = 5.0
    min_spine_um3: float = 0.03
    max_spine_um3: float = 40.0  # of its image, which is several times longer in z
    max_gap_um: float = 2.0  # from the dendrite to the spine: the neck is often too thin to be seen
    min_length_um: float = 0.4  # from the surface of the dendrite: less is the edge of the dendrite itself
    apart_um: float = 0.7  # two peaks nearer than this in the plane are one spine, if they touch or are within LONG_UM in z


# ---------------------------------------------------------------------- the network
def missing() -> str:
    """Why no network can be used here, or an empty text."""
    try:
        import onnxruntime  # noqa: F401
    except ImportError:
        return "The package onnxruntime is not installed (uv sync --extra find-cells-spines)."
    return ""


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
        inputs, outputs = self.session.get_inputs(), [x.name for x in self.session.get_outputs()]
        if len(inputs) != 1 or len(inputs[0].shape) != 4 or inputs[0].shape[3] not in (1, 3, 5) or len(outputs) != 2:
            raise ValueError(f"{self.path.name} is not a network of DeepD3. Make the file with tools/deepd3/export_model.py.")
        self.input, self.depths = inputs[0].name, inputs[0].shape[3]  # so many at once: the one in question and those beside it
        spine = next((k for k, name in enumerate(outputs) if "spine" in name.lower()), 1)
        self.outputs = [outputs[1 - spine], outputs[spine]]  # dendrites, spines
        self.about = self.session.get_modelmeta().custom_metadata_map

        def numbers(name):
            try:
                return [float(v) for v in (self.about.get(name) or "0").split()]
            except ValueError:
                return [0.0]
        um = numbers("um_per_px")
        self.um_per_px = (um[0], um[-1])  # x, y of its training; 0: it does not say, or takes the images as they were recorded
        self.um_per_z = numbers("um_per_z")[0]  # between its depths, if it has several

    def apart(self, um_per_z: float) -> int:
        """So many depths of a stack are between two of the planes that it gets at once."""
        return max(1, round(self.um_per_z / um_per_z)) if um_per_z else 1

    def planes(self, images: np.ndarray, um_per_z: float = 0.0, step=lambda done, of: None):
        """images [depth, line, pixel], already at the right size of a pixel, um_per_z apart. Gives (dendrite, spine) of each plane as 0 to 255.
        step() is called before every plane, and may wait."""
        n, h, w = images.shape
        apart = self.apart(um_per_z)
        size = [max(TILE, s) for s in (h, w)]
        rows, cols = ([*range(0, s - TILE, STEP), s - TILE] for s in size)
        ramp = np.minimum(np.arange(TILE) + 1, np.arange(TILE)[::-1] + 1).clip(max=(TILE - STEP) // 2).astype(np.float32)
        weight = np.outer(ramp, ramp)
        places = [(y, x) for y in rows for x in cols]
        # of a tile through all depths: a tile with nothing but noise at one depth is not blown up to full contrast
        low, high = images.min(0), images.max(0)
        limits = []
        for y, x in places:
            a, b = float(low[y:y + TILE, x:x + TILE].min()), float(high[y:y + TILE, x:x + TILE].max())
            limits.append((a, max(b - a, 1e-6)))
        total = np.zeros(size, np.float32)
        for y, x in places:
            total[y:y + TILE, x:x + TILE] += weight
        for k in range(n):
            step(k, n)
            plane = np.stack([images[min(max(k + apart * d, 0), n - 1)] for d in range(-(self.depths // 2), self.depths // 2 + 1)], -1)
            if plane.shape[:2] != tuple(size):
                plane = np.pad(plane, ((0, size[0] - h), (0, size[1] - w), (0, 0)), mode="symmetric" if min(h, w) * 2 >= TILE else "edge")
            out = np.zeros((2, *size), np.float32)
            for first in range(0, len(places), 8):
                part = places[first:first + 8]
                tiles = np.stack([(plane[y:y + TILE, x:x + TILE] - a) / span * 2 - 1
                                  for (y, x), (a, span) in zip(part, limits[first:first + 8])]).astype(np.float32)
                got = self.session.run(self.outputs, {self.input: tiles})
                for i, (y, x) in enumerate(part):
                    for c in (0, 1):
                        out[c, y:y + TILE, x:x + TILE] += got[c][i, ..., 0] * weight
            yield tuple(np.round(255 * np.clip(p / total, 0, 1)).astype(np.uint8)[:h, :w] for p in out)


def resampled(images: np.ndarray, size_um, to_um) -> tuple[np.ndarray, tuple]:
    """The planes with pixels of to_um (y, x), and the new size of a voxel (z as it was)."""
    dz, dy, dx = size_um
    h, w = (max(16, int(round(n * d / to))) for n, d, to in zip(images.shape[1:], (dy, dx), to_um))
    if len(images) * h * w > MAX_VOXELS:
        raise ValueError(f"The network needs pixels of {to_um[1]:g} x {to_um[0]:g} µm; for this field that is too much. Choose a region.")
    out = np.empty((len(images), h, w), np.float32)
    blur = [max(0.0, 0.4 * (to / d - 1)) for d, to in zip((dy, dx), to_um)]  # several pixels become one: their mean, not one of them
    y, x = ((np.arange(n) + 0.5) * to / d - 0.5 for n, d, to in zip((h, w), (dy, dx), to_um))
    for k, image in enumerate(images):
        if max(blur) > 0:
            image = ndimage.gaussian_filter(image, blur, mode="nearest")
        out[k] = _linear(_linear(image, y, 0), x, 1)
    return out, (dz, images.shape[1] * dy / h, images.shape[2] * dx / w)


def _linear(a, at, axis):
    """Values between the places along one axis, at the places `at`."""
    at = np.clip(at, 0, a.shape[axis] - 1)
    i = np.minimum(at.astype(int), max(0, a.shape[axis] - 2))
    f = (at - i).astype(np.float32).reshape([-1 if k == axis else 1 for k in range(a.ndim)])
    first = a.take(i, axis)
    return first + (a.take(np.minimum(i + 1, a.shape[axis] - 1), axis) - first) * f


# ---------------------------------------------------------------------- objects
@dataclass
class Spine:
    number: int
    z_um: float  # middle, by the probability; z: depth as the stage counts it, y and x from the corner of the region
    y_um: float
    x_um: float
    volume_um3: float
    length_um: float  # from the surface of the dendrite to its far end
    gap_um: float  # between the two
    planes: int  # depths in which it is seen
    probability: float  # the highest of the network, or of the second look
    brightness: float  # mean of its voxels less the median of the stack
    dendrite: int


@dataclass
class Dendrite:
    number: int
    volume_um3: float
    length_um: float
    spines: int
    spines_per_um: float


@dataclass
class Found:
    dendrites: list = field(default_factory=list)
    spines: list = field(default_factory=list)
    left_out: dict = field(default_factory=dict)  # why: how many
    dendrite_labels: np.ndarray | None = None
    spine_labels: np.ndarray | None = None
    lines: list = field(default_factory=list)  # centre lines, each [point, (z, y, x)] in µm from the first voxel


def _grown(box, by, shape):
    return tuple(slice(max(0, s.start - b), min(n, s.stop + b)) for s, b, n in zip(box, by, shape))


def find(dendrite: np.ndarray, spine: np.ndarray, images: np.ndarray, size_um, z_um, s: Settings = Settings(),
         step=lambda done, of: None, again=None) -> Found:
    """dendrite, spine: probabilities 0 to 255 [depth, line, pixel]; images: the same voxels; z_um: depth of each plane. again: a second look (secondlook.py),
    which says for a voxel how likely it is a spine. Then the network itself only has to be a little sure."""
    size, (least, limit) = np.asarray(size_um, float), (LOW, s.spine_likely) if again else (s.spine_peak, s.spine_peak)
    voxel = float(size.prod())
    out = Found()
    # ---- dendrites. A voxel that is rather a spine belongs to the spine
    step(0, 3)
    mask = (dendrite > 255 * s.dendrite) & ~((spine > dendrite) & (spine > 255 * s.spine_edge))
    labels, n = ndimage.label(mask, AROUND)
    counts = np.bincount(labels.ravel(), minlength=n + 1)
    counts[0] = 0
    good = np.flatnonzero(counts * voxel >= s.min_dendrite_um3)
    good = good[np.argsort(-counts[good], kind="stable")]  # the largest is number 1
    if n > len(good):
        out.left_out["dendrite too small"] = n - len(good)
    new = np.zeros(n + 1, np.int32)
    new[good] = np.arange(1, len(good) + 1)
    labels = new[labels]
    volumes = counts[good] * voxel
    # ---- spines
    step(1, 3)
    parts, m = ndimage.label(spine > 255 * s.spine_edge, AROUND)
    result = np.zeros(spine.shape, np.int32)
    background = float(np.median(images[:, ::4, ::4]))
    pad = np.ceil((s.max_gap_um + size) / size).astype(int)
    window = [max(3, 2 * int(round(a / d)) + 1) for a, d in zip((2 * s.apart_um, s.apart_um, s.apart_um), size)]  # z: the image is longer there
    boxes, tops = ndimage.find_objects(parts), []
    for k, box in enumerate(boxes):
        if k % 200 == 0:
            step(1, 3)
        p = np.where(parts[box] == k + 1, spine[box], 0)
        if p.max() < 255 * least:
            _count(out.left_out, "spine not certain enough")
        else:
            tops.append([k, *(int(i) + b.start for i, b in zip(np.unravel_index(p.argmax(), p.shape), box))])
    groups = _above_each_other(np.array(tops, int).reshape(-1, 4), s.apart_um, size)
    for n, group in enumerate(groups):
        if again or n % 200 == 0:
            step(1 + n / len(groups), 3)
        box = tuple(slice(min(boxes[k][a].start for k in group), max(boxes[k][a].stop for k in group)) for a in range(3))
        here = np.isin(parts[box], group + 1)
        p = np.where(here, spine[box], 0)
        for piece in _divided(here, p, least, s.apart_um, size, window):
            volume = float(piece.sum()) * voxel
            if volume < s.min_spine_um3 or volume > s.max_spine_um3:
                _count(out.left_out, "spine too small" if volume < s.min_spine_um3 else "spine too large")
                continue
            where = ndimage.find_objects(piece.astype(np.uint8))[0]
            inner = tuple(slice(b.start + w.start, b.start + w.stop) for b, w in zip(box, where))
            outer = _grown(inner, pad, spine.shape)
            near = labels[outer]
            own = tuple(slice(i.start - o.start, i.stop - o.start) for i, o in zip(inner, outer))
            piece = piece[where]
            far = np.full(piece.shape, np.inf)
            if near.any():
                distance, at = ndimage.distance_transform_edt(near == 0, sampling=size, return_indices=True)
                far = np.where(piece, distance[own], np.inf)
            i = np.unravel_index(far.argmin(), far.shape)
            half = float(size[1:].mean()) / 2  # distances are between the middles of voxels
            gap = max(0.0, float(far[i]) - 2 * half)
            if not gap <= s.max_gap_um:
                _count(out.left_out, "spine without a dendrite")
                continue
            length = float(far[piece].max()) - half
            if length < s.min_length_um:
                _count(out.left_out, "spine that does not stick out")
                continue
            nearest = tuple(a[own][i] for a in at)
            weight = np.where(piece, p[where], 0).astype(float)
            sure = float(weight.max()) / 255
            if again:
                sure = again(tuple(int(t) + b.start for t, b in zip(np.unravel_index(weight.argmax(), weight.shape), inner)))
                if sure < limit:
                    _count(out.left_out, "spine not certain enough")
                    continue
            middle = [float((weight.sum(tuple(b for b in range(3) if b != a)) * np.arange(weight.shape[a])).sum() / weight.sum()) + inner[a].start
                      for a in range(3)]
            number = len(out.spines) + 1
            result[inner][piece] = number
            out.spines.append(Spine(
                number, float(np.interp(middle[0], np.arange(len(z_um)), z_um)), float((middle[1] + 0.5) * size[1]), float((middle[2] + 0.5) * size[2]), volume,
                length, gap, int(piece.any((1, 2)).sum()), sure,
                float(images[inner][piece].mean()) - background, int(near[nearest])))
    # ---- lengths
    step(2, 3)
    boxes = ndimage.find_objects(labels)
    for number, volume in enumerate(volumes, 1):
        step(2, 3)
        box = _grown(boxes[number - 1], (1, 1, 1), labels.shape)
        lines = centre_lines(labels[box] == number, size)
        start = np.array([b.start for b in box]) * size
        out.lines += [line + start for line in lines]
        length = sum(length_of(line) for line in lines)
        count = sum(x.dendrite == number for x in out.spines)
        out.dendrites.append(Dendrite(number, float(volume), length, count, count / length if length > 0 else 0.0))
    out.dendrite_labels, out.spine_labels = labels, result
    return out


def _count(d, why):
    d[why] = d.get(why, 0) + 1


def _above_each_other(tops, apart_um, size) -> list:
    """tops: [number of a part, depth, line, pixel of its peak]. The numbers in groups: parts whose peaks are above each other show one spine."""
    if not len(tops):
        return []
    at = tops[:, 1:] * size
    pairs = cKDTree(at[:, 1:]).query_pairs(apart_um, output_type="ndarray")
    pairs = pairs[np.abs(at[pairs[:, 0], 0] - at[pairs[:, 1], 0]) <= LONG_UM]
    count, group = csgraph.connected_components(sparse.coo_matrix((np.ones(len(pairs)), pairs.T), (len(at), len(at))), directed=False)
    return np.split(tops[np.argsort(group, kind="stable"), 0], np.cumsum(np.bincount(group, minlength=count))[:-1])


def _divided(here, p, least, apart_um, size, window) -> list:
    """The parts of a connected piece, one for each peak that is high enough."""
    smooth = ndimage.gaussian_filter(p.astype(np.float32), [min(0.7, 0.15 / d) for d in size], mode="constant")
    peaks = here & (p >= 255 * least) & (smooth >= ndimage.maximum_filter(smooth, window, mode="constant") - 1e-3)
    seeds, n = ndimage.label(peaks, AROUND)
    if n < 2:
        return [here]
    middles = np.array(ndimage.center_of_mass(peaks, seeds, range(1, n + 1))) * size
    close = np.hypot(*(middles[:, None, a] - middles[None, :, a] for a in (1, 2)))  # peaks at the same place at several depths are one
    _, group = csgraph.connected_components(sparse.csr_matrix(close < apart_um), directed=False)
    if group.max() == 0:
        return [here]
    at = ndimage.distance_transform_edt(seeds == 0, sampling=size, return_distances=False, return_indices=True)
    nearest = np.concatenate([[-1], group])[seeds[tuple(at)]]
    return [here & (nearest == g) for g in range(group.max() + 1)]


# ---------------------------------------------------------------------- length
def length_of(line: np.ndarray) -> float:
    return float(np.sqrt((np.diff(line, axis=0) ** 2).sum(1)).sum())


def centre_lines(mask: np.ndarray, size_um, grid_um: float = 0.25, shortest_um: float = 4.0) -> list:
    """The middle of a dendrite and of its branches, each [point, (z, y, x)] in µm from the first voxel.

    As in TEASAR (Sato et al. 2000): the way from one end to the other that prefers the middle, then again and again the way to the point
    that is farthest from what is there. Side branches shorter than shortest_um beyond the surface are not counted: they are bumps."""
    from scipy.spatial import cKDTree
    size = np.asarray(size_um, float)
    extent = mask.shape * size
    grid = max(grid_um, float((mask.sum() * size.prod() / 150e3) ** (1 / 3)))  # at most so many points
    shape = np.maximum(1, np.round(extent / grid)).astype(int)
    if min(shape) < 1 or not mask.any():
        return []
    fine = mask.astype(np.float32)
    blur = [max(0.0, 0.4 * (grid / d - 1)) for d in size]
    if max(blur) > 0:
        fine = ndimage.gaussian_filter(fine, blur, mode="constant")
    at = [(np.arange(n) + 0.5) * e / n / d - 0.5 for n, e, d in zip(shape, extent, size)]
    fine = _linear(_linear(fine, at[1], 1), at[2], 2)
    # Only the voxels inside are kept: a dendrite across the image fills little of its box, which has a hundred million of them
    places = np.concatenate([np.argwhere(_linear(fine, at[0][k:k + 8], 0) > 0.4) + (k, 0, 0) for k in range(0, shape[0], 8)])
    if not len(places):
        return []
    grid = extent / shape
    step = np.array([(shape[1] + 2) * (shape[2] + 2), shape[2] + 2, 1])  # with room for the neighbours of those at the edge

    def beside(way):
        """(which one of the voxels lies there, is there one)"""
        to = rows + way @ step
        k = np.minimum(np.searchsorted(rows, to), len(rows) - 1)
        return k, rows[k] == to
    rows = (places + 1) @ step
    a, b, far = [], [], []
    for way in np.argwhere(AROUND) - 1:
        if tuple(way) > (0, 0, 0):
            to, there = beside(way)
            a.append(np.flatnonzero(there))
            b.append(to[there])
            far.append(np.full(int(there.sum()), np.sqrt(((way * grid) ** 2).sum())))
    a, b, far = map(np.concatenate, (a, b, far))
    _, piece = csgraph.connected_components(sparse.csr_matrix((far, (a, b)), (len(places),) * 2), directed=False)
    own = piece == np.bincount(piece).argmax()  # the largest one
    new, kept = np.cumsum(own) - 1, own[a]
    a, b, far, places, rows = new[a[kept]], new[b[kept]], far[kept], places[own], rows[own]
    if not len(a):
        return []
    points = (places + 0.5) * grid
    ways = np.concatenate([np.eye(3, dtype=int), -np.eye(3, dtype=int)])
    outside = np.concatenate([(places + way)[~beside(way)[1]] for way in ways])  # those that touch it: the nearest is one of them
    nearest = outside[cKDTree(outside * grid).query(places * grid)[1]]
    deep = np.sqrt((((places - nearest) * grid) ** 2).sum(1))
    n = len(places)
    plain = sparse.csr_matrix((far, (a, b)), (n, n))
    cost = far * (deep.max() / np.minimum(deep[a], deep[b])) ** 2  # the middle is the cheapest way
    middle = sparse.csr_matrix((cost, (a, b)), (n, n))
    one = csgraph.dijkstra(plain, False, 0).argmax()
    _, before = csgraph.dijkstra(middle, False, one, return_predecessors=True)
    lines, there = [], np.zeros(n, bool)
    for _ in range(100):
        away = csgraph.dijkstra(plain, False, one) if not lines else csgraph.dijkstra(plain, False, np.flatnonzero(there), min_only=True)
        end = int(away.argmax())
        if lines and away[end] < shortest_um + deep[there].max():
            break
        way, k = [end], end
        while before[k] >= 0 and not there[k]:
            k = int(before[k])
            way.append(k)
        there[way] = True
        lines.append(_smooth(points[way], 0.6 / float(grid.mean())))
    return lines


def _smooth(line: np.ndarray, sigma: float) -> np.ndarray:
    """Without the corners of the grid, which would make it longer. The ends stay."""
    if len(line) < 4:
        return line
    n = min(len(line) - 1, int(4 * sigma) + 1)
    whole = np.concatenate([2 * line[0] - line[n:0:-1], line, 2 * line[-1] - line[-2:-n - 2:-1]])
    return ndimage.gaussian_filter1d(whole, sigma, axis=0)[n:n + len(line)]


# ---------------------------------------------------------------------- files
def save_tables(folder: Path, found: Found, about: dict) -> None:
    for name, rows, kind in (("spines", found.spines, Spine), ("dendrites", found.dendrites, Dendrite)):
        with open(folder / f"{name}.csv", "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, list(kind.__dataclass_fields__))
            w.writeheader()
            w.writerows({k: round(v, 4) if isinstance(v, float) else v for k, v in asdict(r).items()} for r in rows)
    (folder / "about.json").write_text(json.dumps(about, indent=1), encoding="utf-8")


def save_tif(path, data: np.ndarray, size_um, wait=lambda: None) -> None:
    """[depth, line, pixel] with its scale, as ImageJ reads it. wait() is called before each depth is written."""
    import tifffile
    dz, dy, dx = size_um

    def depths():
        for image in data:
            wait()
            yield image
    tifffile.imwrite(path, depths(), shape=data.shape, dtype=data.dtype, imagej=True, resolution=(1 / dx, 1 / dy),
                     metadata={"axes": "ZYX", "spacing": dz, "unit": "um"})


