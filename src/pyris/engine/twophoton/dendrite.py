"""Some dendrites of a z series, each chosen by one click on it or by a line drawn over it: their ways through the images, and what lies around them.

A click is a place in the view from above. There the brightest depth is taken, for that is what one sees. From there the dendrite is followed to both ends:
straight on where others cross or branch off. Its way is kept as a few points, which can be moved: between two of them it goes where it is bright, through
all depths, so it does not change over to another dendrite that crosses above or below.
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
AHEAD = (6.0, 3.0)  # µm to look ahead when a dendrite is followed: near its end only the shorter one finds something
FAINT = 0.45  # it ends where what comes next has less than this part of its light so far
BEND = 0.75  # cosine of the sharpest bend
POINTS = 12.0  # µm between the points that are kept of a way
CORRIDOR = 1.8  # µm to each side of a drawn line in which its dendrite is looked for
CLEAR = 3.0  # times the noise: what is darker is not followed
BRIGHT = 2.5  # or more than this many times its light: another one
LONGEST = 400  # steps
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
        light = ndimage.gaussian_filter(small - background(small, self.size[1:]), (0.5, 0.5, 0.5))
        some = light.ravel()[::7]
        self.noise = 1.48 * float(np.median(np.abs(some - np.median(some))))
        self.light = np.maximum(light, 0)

    def place(self, *at) -> tuple:
        """z, y, x in µm from the corner of the images, of the brightest voxel at a click (y, x). A place that has its depth already stays as it is."""
        if len(at) == 3:
            return tuple(float(v) for v in at)
        (y_um, x_um), (d, h, w) = at, self.light.shape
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

    def whole(self, y_um: float, x_um: float) -> list:
        """Points (z, y, x) along the whole dendrite at a click."""
        start = np.array(self.place(y_um, x_um))
        for part in (1, 0.6, 0.36):  # a spine or a swelling is brighter than its dendrite
            light = part * self._at(start)
            first = self._on(start, None, [light]) if light > CLEAR * self.noise else None
            if first is not None:
                break
        else:
            return [tuple(start)]
        halves = []
        for way in (first, self._on(start, start - first[-1], [self._at(p) for p in first[1:]])):
            half = [start]
            while way is not None and len(halves) + len(half) < LONGEST:
                half.extend(way[1:])
                seen = np.array(halves[0] + half if halves else half)
                if len(seen) > 40 and (np.abs(seen[:-20] - half[-1]) < (3, 1, 1)).all(1).any():
                    break  # back where it was
                way = self._on(half[-1], half[-1] - half[max(0, len(half) - 9)], [self._at(p) for p in half[-60:]])
            halves.append(half)
        return self.points(_evenly(np.array(halves[1][::-1] + halves[0][1:])))

    def along(self, line) -> list:
        """Points along the dendrite over which a line of (y, x) was drawn."""
        line = np.array(line, float)
        a, b = (np.array(self.place(*line[k])) for k in (0, -1))
        return self.points(_evenly(self._between(a, b, line)))

    @staticmethod
    def points(way) -> list:
        n = max(2, int(round(length_um(way * (0, 1, 1)) / POINTS)) + 1)
        return [tuple(float(v) for v in way[k]) for k in np.unique(np.linspace(0, len(way) - 1, n).round().astype(int))]

    def _at(self, place) -> float:
        k = np.clip((np.asarray(place) / self.size).astype(int), 0, np.array(self.light.shape) - 1)
        return float(self.light[tuple(k)])

    def _on(self, start, onward, lights):
        """The next piece of a dendrite [place, (z, y, x)], or None where it ends. onward: where it came from points here, or None."""
        bright = max(1e-6, float(np.median(lights)))
        for ahead in AHEAD:
            low = np.maximum(0, ((start - (1e9, ahead, ahead)) / self.size).astype(int))
            high = np.minimum(self.light.shape, ((start + (1e9, ahead, ahead)) / self.size).astype(int) + 2)
            box = self.light[tuple(slice(*v) for v in zip(low, high))]
            first = tuple(np.clip((start / self.size).astype(int) - low, 0, np.array(box.shape) - 1))
            cost = 1 / (DARK + np.clip(box / bright, 0, 1))
            far, came = _reach(cost, self.size, first)
            to = [((np.arange(n) + a + 0.5) * s - v) for n, a, s, v in zip(box.shape, low, self.size, start)]
            across = np.hypot(to[1][:, None], to[2])
            ring = np.abs(across - ahead + self.size[1]) < self.size[1:].max()
            if onward is not None and np.hypot(*onward[1:]) > 0:
                straight = (to[1][:, None] * onward[1] + to[2] * onward[2]) / np.maximum(across, 1e-6) / np.hypot(*onward[1:])
            else:
                straight = np.ones_like(across)
            ring &= straight > BEND
            if not ring.any():
                continue  # the edge of the images
            each = far.reshape(box.shape)[:, ring] * (1.6 - 0.6 * straight[ring])
            k, n = np.unravel_index(each.argmin(), each.shape)
            y, x = (v[n] for v in np.nonzero(ring))
            way = _back(came, np.ravel_multi_index((k, y, x), box.shape), box.shape)
            light = box[tuple(way.T)] / bright
            if np.clip(light, 0, 1)[1:].mean() < FAINT or not FAINT < np.median(light[-3:]) < BRIGHT:
                continue
            way = (way + low + 0.5) * self.size
            return np.concatenate([start[None], way[1:]])
        return None

    def _between(self, a, b, line=None) -> np.ndarray:
        """line: only beside these places (y, x)."""
        beside = BESIDE + np.hypot(*(b - a)[1:]) / 3
        lowest, highest = np.minimum(a, b), np.maximum(a, b)
        if line is not None:
            lowest, highest = np.minimum(lowest, (0, *line.min(0))), np.maximum(highest, (0, *line.max(0)))
        low = np.maximum(0, ((lowest - (1e9, beside, beside)) / self.size).astype(int))
        high = np.minimum(self.light.shape, ((highest + (1e9, beside, beside)) / self.size).astype(int) + 1)
        box, size = self.light[tuple(slice(*v) for v in zip(low, high))], self.size.copy()
        if line is not None:
            free = np.ones(box.shape[1:], bool)
            at = (_evenly(np.column_stack([np.zeros(len(line)), line]))[:, 1:] / size[1:] - low[1:]).astype(int)
            free[tuple(np.clip(at, 0, np.array(free.shape) - 1).T)] = False
            box = np.where(ndimage.distance_transform_edt(free, sampling=size[1:]) <= CORRIDOR, box, -1e9)
        by = max(1, int(np.ceil(np.sqrt(box.size / MOST))))
        if by > 1:  # larger voxels, and the brightest one counts: a thin dendrite stays
            pad = [(0, 0), *((0, -n % by) for n in box.shape[1:])]
            box = np.pad(box, pad)
            box = box.reshape(len(box), box.shape[1] // by, by, box.shape[2] // by, by).max((2, 4))
            size = size * (1, by, by)
        start, end = (tuple(np.clip(((v - low * self.size) / size).astype(int), 0, np.array(box.shape) - 1)) for v in (a, b))
        ends = max(1e-6, min(box[start], box[end]))  # as bright as the dimmer end is bright enough: a brighter dendrite beside it does not draw the way over
        cost = np.where(box > -1e8, 1 / (DARK + np.clip(box / ends, 0, 1)), 100 / DARK)
        _, came = _reach(cost, size, start)
        way = (_back(came, np.ravel_multi_index(end, box.shape), box.shape) + 0.5) * size + low * self.size
        return np.concatenate([a[None], way[1:-1], b[None]])


def _reach(cost, size, start) -> tuple:
    """What it costs from start to each voxel, and from which one it is reached."""
    number = np.arange(cost.size).reshape(cost.shape)
    rows, columns, long = [], [], []
    for step in STEPS:
        here = tuple(slice(max(0, -s), n - max(0, s)) for s, n in zip(step, cost.shape))
        there = tuple(slice(max(0, s), n - max(0, -s)) for s, n in zip(step, cost.shape))
        um = np.sqrt((((IN_Z, 1, 1) * size * step) ** 2).sum())
        rows.append(number[here].ravel()), columns.append(number[there].ravel()), long.append((um / 2 * (cost[here] + cost[there])).ravel())
    graph = sparse.csr_matrix((np.concatenate(long), (np.concatenate(rows), np.concatenate(columns))), shape=(cost.size, cost.size))
    return csgraph.dijkstra(graph, directed=False, indices=int(number[start]), return_predecessors=True)


def _back(came, end, shape) -> np.ndarray:
    """[place, (z, y, x)] in voxels from the start to this one."""
    at = [int(end)]
    while came[at[-1]] >= 0:
        at.append(int(came[at[-1]]))
    return np.stack(np.unravel_index(at[::-1], shape), 1)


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
