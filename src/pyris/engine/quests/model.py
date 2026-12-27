"""Spine by me: what is around a mark as solid shapes, dendrites and spines, beside the same place as a hologram (gui/quests/round.py).

The spines are the marks of the question, as they are now. The dendrites are followed through the images from their brightest places (twophoton/dendrite.py): no network
has said what they are, so an axon that is bright enough is drawn too. Everything is as thick in z as it is wide, and lies in the middle of its light: the focus is
too long to see more.
"""

from __future__ import annotations

import numpy as np
from scipy import ndimage

from ..twophoton import dendrite, solid
from ..twophoton.render import Z_DRAWN
from ..twophoton.sideviews import GRID, ROUND, Sides

CLEAR = 6.0  # times the noise: so bright a dendrite is somewhere
TRIES, MOST = 16, 8  # brightest places from which one is followed; dendrites and axons
SHORTEST_UM = 4.0  # what cannot be followed so far is none
NEAR_UM = 3.0, 0.9  # in z and to the sides: what lies so near to one that was followed belongs to it
AROUND_UM = 1.2  # around the ways that were followed and the places that were tried: no other one begins there
MORE_UM = 4.0  # of the images, beyond what is shown: a dendrite does not end at its edge, and the light of one just above or below is seen
STANDS_OUT = 5.0  # times the noise: so much brighter it is than what lies a µm beside it
FINE_UM = 0.12  # sigma, against the noise, before the width is measured
WIDEST_UM, THINNEST_UM = 0.9, 0.15  # radius
EVEN_UM = 0.8  # sigma along a dendrite: its width changes slowly
EVERY = 0.12  # µm between two balls


class Model:
    """The dendrites around one mark, in about a second. Then a picture for the marks as they are takes some milliseconds."""

    def __init__(self, views: Sides, at_um, reach_um=None, way=None):
        """reach_um: how far around the place in z, y, x, else as far as the 3D view shows. way: [place, (z, y, x)] in µm from the corner of the views, if the dendrite is known: then it is the only one."""
        self.views, self.at_um, self.size = views, np.array(at_um, float), np.array(views.size_um)
        light = views.light(list(views.images)[-1], True)
        reach = np.array((ROUND[0], ROUND[1], ROUND[1]) if reach_um is None else reach_um) + MORE_UM
        low = np.clip(((self.at_um - reach) / self.size).astype(int), 0, np.array(light.shape) - 2)
        high = np.clip(np.ceil((self.at_um + reach) / self.size).astype(int), low + 2, light.shape)
        light, self.first_um = light[tuple(slice(a, b) for a, b in zip(low, high))], low * self.size
        self.smooth = ndimage.gaussian_filter(light, [0, *(FINE_UM / self.size[1:])])
        if way is None:
            turn = views.turn(self.at_um)
            own = turn.back(turn.half[0], turn.half[1] + turn.line[turn.half[0]] / GRID)  # where the dendrite of the mark is
            self.ways = _ways(dendrite.Finder(light, self.size), np.array(own) - self.first_um[1:], self.at_um[1:] - self.first_um[1:])
        else:
            self.ways = [dendrite.evenly(np.asarray(way, float) - self.first_um)]
        some = self.smooth[:, ::2, ::2]
        self.noise = 1.48 * float(np.median(np.abs(some - np.median(some))))
        pieces = [piece for way in self.ways for piece in self._seen(way)]
        self.ways, self.widths = [way for way, _ in pieces], [radius for _, radius in pieces]

    def _seen(self, way) -> list[tuple]:
        """[(way, radius at each place)] of the parts that stand out from what is beside them: it was followed through the dark as well. The radius is where half of the light is
        left, to both sides."""
        along = np.gradient(ndimage.gaussian_filter1d(way[:, 1:], 2, axis=0, mode="nearest"), axis=0)
        to_side = np.column_stack([-along[:, 1], along[:, 0]]) / np.maximum(np.hypot(*along.T), 1e-6)[:, None]
        far = np.arange(-1.2, 1.21, 0.1)
        y, x = (way[:, 1 + k, None] + to_side[:, k, None] * far for k in (0, 1))
        z = np.broadcast_to(way[:, :1], y.shape)
        light = ndimage.map_coordinates(self.smooth, [z / self.size[0] - 0.5, y / self.size[1] - 0.5, x / self.size[2] - 0.5], order=1, mode="nearest")
        light = ndimage.gaussian_filter1d(light, EVEN_UM / dendrite.EVERY / 2, axis=0, mode="nearest")
        middle = len(far) // 2
        top = middle - 4 + light[:, middle - 4:middle + 5].argmax(1)  # the way goes through larger voxels: the middle may lie beside it
        rows = np.arange(len(way))
        beside = np.minimum(light[:, :4].mean(1), light[:, -4:].mean(1))
        stands_out = ndimage.gaussian_filter1d(light[rows, top] - beside, EVEN_UM / dendrite.EVERY, mode="nearest") > STANDS_OUT * self.noise
        dim = light - beside[:, None] < 0.5 * (light[rows, top] - beside)[:, None]
        n = np.arange(len(far))
        right = np.where(dim & (n > top[:, None]), n, len(far)).min(1) - top
        left = top - np.where(dim & (n < top[:, None]), n, -1).max(1)
        radius = np.clip((right + left - 1) / 2 * 0.1, THINNEST_UM, WIDEST_UM)
        way = way.copy()
        way[:, 1:] += ndimage.gaussian_filter1d(to_side * far[top][:, None], EVEN_UM / dendrite.EVERY, axis=0, mode="nearest")
        radius = ndimage.gaussian_filter1d(ndimage.median_filter(radius, 9, mode="nearest"), EVEN_UM / dendrite.EVERY, mode="nearest")
        parts, n = ndimage.label(stands_out)
        return [(way[p], radius[p]) for p, in ndimage.find_objects(parts) if dendrite.length_um(way[p] * (0, 1, 1)) >= SHORTEST_UM / 2]

    def _reach(self) -> tuple[np.ndarray, np.ndarray]:
        """z, y, x in µm of the corner of what is shown, and how large it is."""
        low, high = self.views.reach(self.at_um)
        return low * self.size, (high - low) * self.size

    def place(self, at_um, short: bool) -> np.ndarray:
        """x, y, z in µm from the middle of what is shown, for a place in the views."""
        corner, extent = self._reach()
        return ((np.asarray(at_um) - corner - extent / 2) * (Z_DRAWN if short else 1, 1, 1))[::-1]

    def solid(self, short: bool, spines) -> solid.Solid:
        """What is around the mark, as large as the scene of `Sides.scene` that belongs to it. short: z is drawn short. spines: as for `balls`."""
        balls, numbers = self.balls(spines)
        near = np.hypot(*(balls[:, 1:3] - self.at_um[1:]).T) < ROUND[1]
        near &= np.abs(balls[:, 0] - self.at_um[0]) < ROUND[0] + MORE_UM
        corner, extent = self._reach()
        drawn = np.array((Z_DRAWN if short else 1, 1, 1))
        places = ((balls[near, :3] - corner - extent / 2) * drawn)[:, ::-1]
        return solid.Solid(extent * drawn, np.column_stack([places, balls[near, 3]]).astype(np.float32), numbers[near].astype(np.int32), np.zeros((2, 2), np.uint8))

    def balls(self, spines) -> tuple[np.ndarray, np.ndarray]:
        """([ball, (z, y, x, radius)] in µm from the corner of the views, number of the dendrite, or minus that of the spine). spines: [(number, mask [depth, line, pixel], µm of a voxel,
        µm from the corner of the views to that of the mask)]"""
        balls, numbers = [np.zeros((0, 4))], [np.zeros(0, int)]
        for k, (way, radius) in enumerate(zip(self.ways, self.widths)):
            n = max(2, int(len(way) * dendrite.EVERY / EVERY))
            t, own = np.linspace(0, len(way) - 1, n), np.arange(len(way))
            balls.append(np.column_stack([np.interp(t, own, v) for v in (*(way + self.first_um).T, radius)]))
            numbers.append(np.full(n, k + 1))
        for number, mask, um, first in spines:
            where = ndimage.find_objects(mask.astype(np.uint8))
            if where:
                more = tuple(slice(max(0, s.start - 1), s.stop + 1) for s in where[0])
                some, _ = solid.balls_of(mask[more].astype(np.int32), um, solid.SMOOTH_SPINE_UM)
                some[:, :3] += np.array([s.start for s in more]) * um + first
                balls.append(some)
                numbers.append(np.full(len(some), -number))
        return np.concatenate(balls), np.concatenate(numbers)


def _ways(finder, first, middle) -> list[np.ndarray]:
    """[place, (z, y, x)] in µm of each dendrite. first: y, x in µm of a place on the one that comes first, then those from the brightest places. middle: of what is shown."""
    size = finder.size[1:]
    y, x = ((np.arange(n) + 0.5) * d for n, d in zip(finder.light.shape[1:], size))
    left, out = finder.light.max(0) * (np.hypot(y[:, None] - middle[0], x - middle[1]) < ROUND[1] - 1), []
    for k in range(TRIES):
        j, i = np.unravel_index(left.argmax(), left.shape)
        if k and left[j, i] < CLEAR * finder.noise or len(out) == MOST:
            break
        at = np.array(first, float) if k == 0 else np.array([y[j], x[i]])
        points = finder.whole(*at)
        way = finder.way(points) if len(points) > 1 else np.zeros((0, 3))
        free = np.ones(left.shape, bool)
        there = (np.vstack([at, way[:, 1:]]) / size).astype(int)
        free[tuple(np.clip(there, 0, np.array(left.shape) - 1).T)] = False
        left[ndimage.distance_transform_edt(free, sampling=size) < AROUND_UM] = 0
        if out and len(way):  # where it lies along another one it is not drawn twice
            far = (((way[:, None] - np.concatenate(out)) / (NEAR_UM[0], NEAR_UM[1], NEAR_UM[1])) ** 2).sum(2).min(1) >= 1
            parts, n = ndimage.label(far)
            pieces = [way[max(0, p.start - 3):p.stop + 3] for p, in ndimage.find_objects(parts)]
        else:
            pieces = [way]
        out += [p for p in pieces if dendrite.length_um(p * (0, 1, 1)) >= SHORTEST_UM]
    return out
