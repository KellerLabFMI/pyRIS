"""Pictures of a stack from any side, calculated without a graphics card: they also work over remote desktop and on old servers.

A `Scene` is made once, with everything brought to cubes of the same size. The volume is shown as the brightest point along each line of sight:
its points are kept in the order of their brightness, so that each brighter one simply overwrites the darker ones. Surfaces are points with a
direction, drawn from the back to the front, brighter where they face the viewer.

The focus of a two-photon microscope is some ten times as long as it is wide, and smears everything out in z by that much. So there can be a second scene of
the same stack, in which z is shorter (`Z_DRAWN`): there a dendrite looks as round as it is. Only the picture is shorter. Places in µm are always real ones.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy import ndimage

from .spines import _linear

MOST = 2_000_000  # points of the volume that are drawn: the brightest ones
LONGEST = 320  # cubes along the longest side
SURFACES = ("dendrites", "spines")
Z_DRAWN = 0.108  # of its length, without the spread. Chosen by eye on z series of the lab; the shape of a focus that is 6 to 8 µm long, by the optics, too


@dataclass(eq=False)  # equal only if it is the same one: arrays cannot be compared like numbers
class Scene:
    cube_um: float
    extent_um: np.ndarray  # z, y, x, as they are drawn
    points: np.ndarray  # [point, (x, y, z)] in cubes from the middle, darkest first
    values: np.ndarray  # uint8 of each
    surfaces: dict = field(default_factory=dict)  # name: (points, directions, number of the spine or dendrite)
    z_drawn: float = 1.0  # part of its length with which z is drawn
    folder: object = None  # from which it was loaded
    short: Scene | None = None  # the same stack without the spread in z
    solid: object = None  # solid.Solid, once dendrites and spines were found

    @property
    def side(self) -> int:
        """Of the pictures, in pixels of one cube: whatever is turned stays inside."""
        return int(np.ceil(np.sqrt((self.extent_um ** 2).sum()) / self.cube_um)) + 4

    @property
    def deep_um(self) -> float:
        """From the first depth to the last one, really."""
        return float(self.extent_um[0]) / self.z_drawn

    def seen(self, short: bool) -> Scene:
        return self.short if short and self.short is not None else self


def drawn(size_um, z_drawn: float) -> tuple:
    return size_um[0] * z_drawn, *size_um[1:]


def cube_of(shape, size_um, z_drawn: float = 1.0) -> float:
    """Finer without the spread: a stack that is thinner has fewer cubes."""
    extent = np.array(shape) * drawn(size_um, z_drawn)
    return float(max(min(size_um), extent.max() / LONGEST) if z_drawn == 1 else max(min(size_um[1:]), extent.max() / (2 * LONGEST)))


def _cubes(volume: np.ndarray, size_um, cube: float) -> np.ndarray:
    size = np.asarray(size_um, float)
    out = volume.astype(np.float32)
    blur = [max(0.0, 0.4 * (cube / d - 1)) for d in size]
    if max(blur) > 0:
        out = ndimage.gaussian_filter(out, blur, mode="nearest")
    for axis in np.argsort(-size)[::-1]:  # what becomes smaller first
        n = max(1, int(round(out.shape[axis] * size[axis] / cube)))
        out = _linear(out, (np.arange(n) + 0.5) * out.shape[axis] / n - 0.5, axis)
    return out


def _from_middle(places: np.ndarray, shape) -> np.ndarray:
    return (places[:, ::-1] - (np.array(shape[::-1]) - 1) / 2).astype(np.float32)


def make_scene(images: np.ndarray, size_um, z_drawn: float = 1.0, cube_um: float = 0.0, limits: tuple | None = None) -> Scene:
    """cube_um: 0 for the usual one. limits: what is black and what is the brightest; None: by the images."""
    cube, size_um = cube_um or cube_of(images.shape, size_um, z_drawn), drawn(size_um, z_drawn)
    a = _cubes(images, size_um, cube)
    low, high = limits or np.percentile(a[:, ::2, ::2], (1, 99.95))
    a = np.clip((a - low) / max(high - low, 1e-6) * 255, 0, 255).astype(np.uint8)
    counts = np.bincount(a.ravel(), minlength=256)
    more = np.cumsum(counts[::-1])[::-1]  # points at least so bright
    least = max(1, int(np.argmax(more <= MOST)) if (more <= MOST).any() else 255)
    places = np.argwhere(a >= least)
    values = a[a >= least]
    order = np.argsort(values, kind="stable")
    return Scene(cube, np.array(images.shape) * size_um, _from_middle(places, a.shape)[order], values[order], z_drawn=z_drawn)


def surface(labels: np.ndarray, size_um, cube: float):
    """(points, directions, numbers) of the outside of everything with a number. size_um: as it is drawn."""
    solid = _cubes(labels > 0, size_um, cube)
    solid = ndimage.gaussian_filter(solid, 0.7, mode="constant")
    inside = solid > 0.35
    edge = inside & ~ndimage.binary_erosion(inside)
    places = np.argwhere(edge)
    if not len(places):
        return np.zeros((0, 3), np.float32), np.zeros((0, 3), np.float32), np.zeros(0, np.int32)
    wide = np.pad(ndimage.gaussian_filter(solid, 0.8, mode="constant"), 1)
    at = places + 1
    direction = np.stack([wide[tuple((at - step).T)] - wide[tuple((at + step).T)] for step in np.eye(3, dtype=int)[::-1]], 1)
    direction /= np.maximum(np.linalg.norm(direction, axis=1, keepdims=True), 1e-6)
    # the number of the nearest voxel that has one: the smooth surface lies a little outside
    own = np.clip(np.round((places + 0.5) * np.array(labels.shape) / solid.shape - 0.5).astype(int), 0, np.array(labels.shape) - 1)
    numbers = labels[tuple(own.T)]
    if (numbers == 0).any():
        reach = 2 * np.ceil(cube / np.asarray(size_um)).astype(int) + 1
        numbers = np.where(numbers > 0, numbers, ndimage.maximum_filter(labels, reach)[tuple(own.T)])
    return _from_middle(places, solid.shape), direction.astype(np.float32), numbers.astype(np.int32)


def turned(sideways: float, over: float) -> np.ndarray:
    """Rotation (3 x 3) for (x, y, z): 0, 0 is the view from above, as in the images. In degrees."""
    a, b = np.deg2rad((sideways, over))
    around_y = np.array([[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]])
    around_x = np.array([[1, 0, 0], [0, np.cos(b), -np.sin(b)], [0, np.sin(b), np.cos(b)]])
    return around_x @ around_y


def around(degrees: float) -> np.ndarray:
    """Rotation about z, to be done before turned()."""
    a = np.deg2rad(degrees)
    return np.array([[np.cos(a), np.sin(a), 0], [-np.sin(a), np.cos(a), 0], [0, 0, 1]])


def draw(scene: Scene, turn: np.ndarray, colors: dict, volume: bool = True, low: float = 0.0, high: float = 1.0, chosen: int = 0,
         chosen_color=(255, 255, 255), table: np.ndarray | None = None) -> np.ndarray:
    """uint8 [side, side, 3]. colors: "volume" and those surfaces that are shown: (r, g, b). chosen: number of a spine. table: [256, 3], the colours of
    the volume from dark to bright, in place of colors["volume"], low and high.
    A larger z is deeper, away from the viewer."""
    side = scene.side
    out = np.zeros((side * side, 3), np.uint8)
    turn = np.asarray(turn, np.float32)

    def places(points):
        at = points @ turn[:2].T + (side - 1) / 2
        return (at[:, 1] + 0.5).astype(np.int32) * side + (at[:, 0] + 0.5).astype(np.int32)
    if volume and len(scene.points):
        gray = np.zeros(side * side, np.uint8)
        gray[places(scene.points)] = scene.values
        g = gray.reshape(side, side)
        g = np.maximum(g, ndimage.median_filter(g, 3))  # turned cubes leave single dark pixels between them
        if table is None:
            table = np.clip((np.arange(256) / 255 - low) / max(high - low, 1e-3), 0, 1)[:, None] * np.array(colors["volume"])
        out = table.astype(np.uint8)[g.ravel()]
    shown = [(k, scene.surfaces[k]) for k in SURFACES if k in colors and k in scene.surfaces and len(scene.surfaces[k][0])]
    if shown:
        points = np.concatenate([s[0] for _, s in shown])
        facing = np.concatenate([s[1] for _, s in shown]) @ turn.T
        color = np.concatenate([np.where((s[2] == chosen)[:, None], chosen_color, colors[k]) if k == "spines" and chosen
                                else np.broadcast_to(colors[k], (len(s[0]), 3)) for k, s in shown]).astype(np.float32)
        order = np.argsort(-(points @ turn[2]))  # the farthest first
        light = 0.3 + 0.7 * np.clip(facing @ np.array([-0.35, -0.35, -0.87], np.float32), 0, 1)
        rgb = (color * light[:, None]).astype(np.uint8)[order]
        at = places(points)[order]
        out[np.stack([at, at + 1, at + side, at + side + 1], 1).ravel()] = np.repeat(rgb, 4, 0)
    return out.reshape(side, side, 3)


def spine_at(scene: Scene, turn: np.ndarray, x: float, y: float, near: float = 3.0) -> int:
    """Number of the spine that is seen at this pixel of the picture, 0: none."""
    if "spines" not in scene.surfaces or not len(scene.surfaces["spines"][0]):
        return 0
    points, _, numbers = scene.surfaces["spines"]
    at = points @ np.asarray(turn, np.float32).T + (scene.side - 1) / 2
    far = np.hypot(at[:, 0] - x, at[:, 1] - y)
    hit = np.flatnonzero(far <= max(near, float(far.min()) if far.min() < near else 0))
    return int(numbers[hit[at[hit, 2].argmin()]]) if len(hit) else 0


def place_of(scene: Scene, z_um: float, y_um: float, x_um: float) -> np.ndarray:
    """(x, y, z) in cubes from the middle, for a place in µm from the corner."""
    return (np.array([x_um, y_um, z_um * scene.z_drawn]) - scene.extent_um[::-1] / 2) / scene.cube_um


def from_above(scene: Scene, x: float, y: float) -> tuple:
    """(y, x) in µm from the corner, for a place in cubes from the middle of the view from above."""
    return y * scene.cube_um + scene.extent_um[1] / 2, x * scene.cube_um + scene.extent_um[2] / 2