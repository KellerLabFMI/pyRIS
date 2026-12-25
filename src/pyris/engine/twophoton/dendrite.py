"""Some dendrites of a z series, each chosen by a few clicks along it: their ways through the images, and what lies around them.

A click is a place in the view from above. There the brightest depth is taken, for that is what one sees. Between two clicks the way goes where it is
bright, through all depths: so it does not change over to another dendrite that crosses above or below.
"""

from __future__ import annotations

import numpy as np
from scipy import ndimage, sparse
from scipy.sparse import csgraph

from .sideviews import background

GRID = 0.6  # µm: a voxel to the sides, in which the way is looked for
MOST = 400_000  # voxels between two clicks: if they are far apart, the voxels are larger
SNAP = 1.0  # µm around a click in which the brightest place is taken
BESIDE = 6.0  # µm: so far to the side of the straight line, and a third of its length, the way may go
IN_Z = 0.3  # a µm in z counts so much of one to the side: the focus is long, so the depth is not known better
DARK = 0.05  # to go a µm in the dark costs 1 / DARK times as much as in the light of the dendrite
EVERY = 0.25  # µm between two places of the way
SMOOTH = 0.75  # µm, sigma along it
DEEPER = 4.0  # µm more above and below than to the sides: the focus smears a dendrite and its spines out so far
SOFT = 0.6  # µm at the edge in which the light goes down
STEPS = [(z, y, x) for z in (-1, 0, 1) for y in (-1, 0, 1) for x in (-1, 0, 1) if (z, y, x) > (0, 0, 0)]


class Finder:
    """images [depth, line, pixel], averaged or sharpened. Takes a few tenths of a second."""

    def __init__(self, images: np.ndarray, size_um):
        size = np.array(size_um, float)
        by = np.maximum(1, (GRID / size[1:] + 1e-6).astype(int))
        d, h, w = len(images), *(max(1, n // b) for n, b in zip(images.shape[1:], by))
        small = images[:, :h * by[0], :w * by[1]].reshape(d, h, by[0], w, by[1]).mean((2, 4), dtype=np.float32)
        self.size = size * (1, *by)
        self.light = np.maximum(ndimage.gaussian_filter(small - background(small, self.size[1:]), (0.5, 0.5, 0.5)), 0)

    def place(self, y_um: float, x_um: float) -> tuple:
        """z, y, x in µm from the corner of the images, of the brightest voxel at a click."""
        d, h, w = self.light.shape
        (a, b), (c, e) = ((max(0, int((v - SNAP) / s)), min(n, int((v + SNAP) / s) + 1)) for v, s, n in zip((y_um, x_um), self.size[1:], (h, w)))
        if a >= b or c >= e:
            raise ValueError("This place is outside the images.")
        k, j, i = np.unravel_index(self.light[:, a:b, c:e].argmax(), (d, b - a, e - c))
        return tuple(float(v) for v in (np.array([k, a + j, c + i]) + 0.5) * self.size)

    def way(self, places) -> np.ndarray:
        """[place, (z, y, x)] in µm, through all of them in this order."""
        parts = [self._between(np.array(a), np.array(b)) for a, b in zip(places, places[1:])]
        if not parts:
            return np.array(places, float).reshape(-1, 3)
        way = np.concatenate([parts[0], *(p[1:] for p in parts[1:])])
        way = _evenly(way)
        smooth = ndimage.gaussian_filter1d(way, SMOOTH / EVERY, axis=0, mode="nearest")
        smooth[[0, -1]] = way[[0, -1]]
        return smooth

    def _between(self, a, b) -> np.ndarray:
        beside = BESIDE + np.hypot(*(b - a)[1:]) / 3
        low = np.maximum(0, ((np.minimum(a, b) - (1e9, beside, beside)) / self.size).astype(int))
        high = np.minimum(self.light.shape, ((np.maximum(a, b) + (1e9, beside, beside)) / self.size).astype(int) + 1)
        box, size = self.light[tuple(slice(*v) for v in zip(low, high))], self.size.copy()
        by = max(1, int(np.ceil(np.sqrt(box.size / MOST))))
        if by > 1:  # larger voxels, and the brightest one counts: a thin dendrite stays
            pad = [(0, 0), *((0, -n % by) for n in box.shape[1:])]
            box = np.pad(box, pad)
            box = box.reshape(len(box), box.shape[1] // by, by, box.shape[2] // by, by).max((2, 4))
            size = size * (1, by, by)
        start, end = (tuple(np.clip(((v - low * self.size) / size).astype(int), 0, np.array(box.shape) - 1)) for v in (a, b))
        ends = max(1e-6, min(box[start], box[end]))  # as bright as the dimmer end is bright enough: a brighter dendrite beside it does not draw the way over
        cost = 1 / (DARK + np.clip(box / ends, 0, 1))
        number = np.arange(box.size).reshape(box.shape)
        rows, columns, long = [], [], []
        for step in STEPS:
            here = tuple(slice(max(0, -s), n - max(0, s)) for s, n in zip(step, box.shape))
            there = tuple(slice(max(0, s), n - max(0, -s)) for s, n in zip(step, box.shape))
            um = np.sqrt((((IN_Z, 1, 1) * size * step) ** 2).sum())
            rows.append(number[here].ravel()), columns.append(number[there].ravel()), long.append((um / 2 * (cost[here] + cost[there])).ravel())
        graph = sparse.csr_matrix((np.concatenate(long), (np.concatenate(rows), np.concatenate(columns))), shape=(box.size, box.size))
        _, came = csgraph.dijkstra(graph, directed=False, indices=int(number[start]), return_predecessors=True)
        at = [int(number[end])]
        while at[-1] != number[start] and at[-1] >= 0:
            at.append(int(came[at[-1]]))
        way = (np.stack(np.unravel_index([k for k in at[::-1] if k >= 0], box.shape), 1) + 0.5) * size + low * self.size
        return np.concatenate([a[None], way[1:-1], b[None]])


def _evenly(way: np.ndarray) -> np.ndarray:
    gone = np.concatenate([[0], np.cumsum(np.sqrt(((np.diff(way, axis=0) * (IN_Z, 1, 1)) ** 2).sum(1)))])
    keep = np.concatenate([[True], np.diff(gone) > 0])
    n = max(2, int(np.ceil(gone[-1] / EVERY)) + 1)
    return np.stack([np.interp(np.linspace(0, gone[-1], n), gone[keep], v[keep]) for v in way.T], 1)


def length_um(way) -> float:
    """In the plane and in z, as it lies."""
    return float(np.sqrt((np.diff(np.asarray(way, float).reshape(-1, 3), axis=0) ** 2).sum(1)).sum())


def box_around(ways, around_um: float, shape, size_um) -> tuple:
    """Slices of the images: all that `near` can be more than 0 in."""
    way, reach = np.concatenate([np.asarray(w, float) for w in ways]), np.array([around_um + DEEPER, around_um, around_um])
    low = np.maximum(0, np.floor((way.min(0) - reach) / size_um).astype(int))
    high = np.minimum(shape, np.ceil((way.max(0) + reach) / size_um).astype(int))
    return tuple(slice(int(a), int(max(a + 1, b))) for a, b in zip(low, high))


def near(ways, around_um: float, shape, size_um) -> np.ndarray:
    """1 around the ways, 0 where all are far. From the corner of these images."""
    k = around_um / (around_um + DEEPER)  # what is deeper counts as nearer
    size, seeds = np.array(size_um, float) * (k, 1, 1), np.ones(shape, bool)
    at = np.floor(np.concatenate([_evenly(np.asarray(w, float)) for w in ways]) / size_um).astype(int)
    seeds[tuple(np.clip(at, 0, np.array(shape) - 1).T)] = False
    far = ndimage.distance_transform_edt(seeds, sampling=size)
    return np.clip((around_um - far) / SOFT, 0, 1).astype(np.float32)
