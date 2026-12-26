"""Any z series as a hologram: all channels together, seen from any side, cut open, see-through or solid (gui/twophoton/hologram_window.py).

The volumes are those of render.py: points in cubes of the same size. Each is put to its pixel for every picture, without a graphics card. Of the points at one
pixel, the largest of one whole number decides, in which the more important thing comes first: how bright a point is, or how near.
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
from scipy import ndimage

from .reconstruct import load_scene
from .render import Scene, turned

WAYS = ("brightest", "through", "solid")
FAR = 2.5  # from the eye to the middle of the stack, in lengths of its diagonal
FADE = 0.55  # what is farthest away loses this part of its light: it tells the front from the back
EYES = 3.0  # degrees between the two eyes
PART = 250_000  # points at a time
CLOUDY_UM = 6.0  # through so much of full light, a cloud lets a third of what is behind it pass
DARK, BRIGHT = 0.7, 0.001  # parts of a stack that are dark, and as bright as can be
_pool = ThreadPoolExecutor(max(1, min(4, (os.cpu_count() or 2) - 1)), thread_name_prefix="hologram")


@dataclass(frozen=True)
class Look:
    way: str = "brightest"
    low: float = 0.0  # darker points are left out
    high: float = 1.0  # what is so bright is shown with full light
    depths: tuple = (0.0, 1.0)  # that are shown, as parts of the stack from above
    cut: tuple | None = None  # (x, y, z, how far): points before this plane are left out; from the middle, in cubes
    glasses: bool = False  # for red-cyan glasses


def side_of(scenes) -> int:
    """Of the picture in pixels. The nearest corner of the stack has one pixel for a cube, everything else less: so there are no gaps."""
    return max(s.side for s in scenes)


def reach(scenes) -> float:
    """From the middle to a corner, in cubes."""
    return max(float(np.sqrt((s.extent_um ** 2).sum())) / s.cube_um / 2 for s in scenes)


def _seen(points, turn, side: int, far: float, half: float):
    """(pixel, nearness from 0 to 1) of each point. A larger z is farther away."""
    at = points @ turn.T
    size = (far - half) / (far + at[:, 2])
    middle = (side - 1) / 2 + 0.5
    x, y = at[:, 0] * size + middle, at[:, 1] * size + middle
    return y.astype(np.int32) * side + x.astype(np.int32), np.clip(0.5 - at[:, 2] / (2 * half), 0, 1)


def _parts(scene: Scene, look: Look):
    """The points that are left, a part at a time. Those of a scene are in the order of their brightness."""
    first = int(np.searchsorted(scene.values, max(1, round(look.low * 255))))
    half = scene.extent_um[0] / scene.cube_um / 2
    top, bottom = (-half + 2 * half * v for v in look.depths)
    for a in range(first, len(scene.points), PART):
        points, values = scene.points[a:a + PART], scene.values[a:a + PART]
        keep = None
        if look.depths != (0.0, 1.0):
            keep = (points[:, 2] >= top - 0.5) & (points[:, 2] <= bottom + 0.5)
        if look.cut is not None:
            behind = points @ np.array(look.cut[:3], np.float32) >= look.cut[3]
            keep = behind if keep is None else keep & behind
        yield (points, values) if keep is None else (points[keep], values[keep])


def _light(scene: Scene, turn, look: Look, side: int, far: float, half: float):
    """[side, side] each: light from 0 to 1, depth in the stack from 0 to 255, and nearness from 0 to 1 (solid only)."""
    deep = scene.extent_um[0] / scene.cube_um / 2
    gain = 1 / max(look.high - look.low, 1e-3) / 255
    n = side * side

    def one(part):
        points, values = part
        at, near = _seen(points, turn, side, far, half)
        z = np.clip((points[:, 2] / deep + 1) * 127.5, 0, 255)
        light = np.clip((values.astype(np.float32) - look.low * 255) * gain, 0, 1)
        if look.way == "through":
            light *= 1 - FADE * (1 - near)
            return np.bincount(at, light, n).astype(np.float32), np.bincount(at, light * z, n).astype(np.float32)
        if look.way == "solid":
            code = (near * 65535).astype(np.uint32) << 16 | (light * 255).astype(np.uint32) << 8 | z.astype(np.uint32)
        else:
            code = (light * (1 - FADE * (1 - near)) * 65535).astype(np.uint32) << 8 | z.astype(np.uint32)
        best = np.zeros(n, np.uint32)
        np.maximum.at(best, at, code)
        return best
    done = _pool.map(one, _parts(scene, look))
    if look.way == "through":
        light, z = np.zeros(n, np.float32), np.zeros(n, np.float32)
        for a, b in done:
            light += a
            z += b
        z = (z / np.maximum(light, 1e-6)).reshape(side, side)
        light = ndimage.gaussian_filter(light.reshape(side, side), 0.6)  # the rows of cubes would be seen as stripes
        real = float(np.linalg.norm(turn[2] / (1, 1, scene.z_drawn)))  # µm along the line of sight for one that is drawn
        return 1 - np.exp(-light * scene.cube_um * real / CLOUDY_UM), z, None
    best = np.zeros(n, np.uint32)
    for a in done:
        np.maximum(best, a, out=best)
    best = best.reshape(side, side)
    best = np.where(best > 0, best, ndimage.median_filter(best, 3))  # single pixels that no point has met
    z = (best & 255).astype(np.float32)
    if look.way == "brightest":
        return (best >> 8).astype(np.float32) / 65535, z, None
    near = (best >> 16).astype(np.float32) / 65535
    return _lit(near, ((best >> 8) & 255).astype(np.float32) / 255, half), z, near


def _lit(near: np.ndarray, own: np.ndarray, half: float) -> np.ndarray:
    """A surface under a lamp at the upper left: brighter where it faces the lamp, and where the images are."""
    there = near > 0
    weight = ndimage.gaussian_filter(there.astype(np.float32), 1.2)
    height = ndimage.gaussian_filter(near * there, 1.2) / np.maximum(weight, 1e-3) * 2 * half  # in cubes, towards the viewer
    down, right = np.gradient(height)
    facing = (0.4 * right + 0.4 * down + 0.82) / np.sqrt(1 + right ** 2 + down ** 2)
    return there * np.minimum(1, 1.35 * (1 - 0.7 * FADE * (1 - near)) * (0.6 + 0.4 * own) * (0.25 + 0.75 * np.clip(facing, 0, 1)))


def with_limits(look: Look, scenes, limits) -> list[Look]:
    """One for each scene. limits: (low, high) of each, None: those of the look."""
    return [look] * len(scenes) if limits is None else [replace(look, low=low, high=high) for low, high in limits]


def draw(scenes, turn, look: Look, colors, by_depth=None, limits=None) -> np.ndarray:
    """uint8 [side, side, 3]. colors: for each scene (r, g, b), or [256, 3] from no light to full light, None: it is not shown. by_depth: 256 colours from
    the top of the stack to its bottom, in place of them; how bright they are still follows colors. limits: see with_limits."""
    if not scenes:
        return np.zeros((8, 8, 3), np.uint8)
    side, half = side_of(scenes), reach(scenes)
    far = FAR * 2 * half
    turn, looks = np.asarray(turn, np.float32), with_limits(look, scenes, limits)

    def eye(turn):
        out, front = np.zeros((side, side, 3), np.float32), None
        for scene, look, color in zip(scenes, looks, colors, strict=True):
            if color is None:
                continue
            light, z, near = _light(scene, turn, look, side, far, half)
            shown = _shown(light, np.asarray(color, np.float32))
            if by_depth is not None:
                shown = shown.max(axis=2, keepdims=True) / 255 * np.asarray(by_depth, np.float32)[z.astype(np.uint8)]
            if near is None:
                out += shown
                continue
            before = near > 0 if front is None else near > front  # what is solid hides the other channel behind it
            out = np.where(before[..., None], shown, out)
            front = near if front is None else np.maximum(front, near)
        return np.minimum(out, 255)
    if not look.glasses:
        return eye(turn).astype(np.uint8)
    left, right = (eye(turned(by, 0).astype(np.float32) @ turn).max(axis=2) for by in (EYES / 2, -EYES / 2))
    return np.stack([left, right, right], 2).astype(np.uint8)


def _shown(light: np.ndarray, color: np.ndarray) -> np.ndarray:
    if color.ndim == 1:
        return light[..., None] * color
    return color[np.rint(light * 255).astype(np.uint8)] * (light > 0)[..., None]  # where nothing is, it stays black


def pixel_um(scenes) -> float:
    """Of the picture, in the middle of the stack."""
    return scenes[0].cube_um * 2 * FAR / (2 * FAR - 1)


def edges(scenes, turn) -> list[tuple]:
    """The twelve edges of the stack in the picture: (x, y, x, y, nearness of its middle)."""
    side, half, turn = side_of(scenes), reach(scenes), np.asarray(turn, float)
    far, box = FAR * 2 * half, scenes[0].extent_um[::-1] / scenes[0].cube_um / 2
    corners = np.array([[(k >> a & 1) * 2 - 1 for a in range(3)] for k in range(8)]) * box
    at = corners @ turn.T
    size = (far - half) / (far + at[:, 2])
    xy = at[:, :2] * size[:, None] + side / 2
    return [(*xy[a], *xy[b], float(0.5 - (at[a, 2] + at[b, 2]) / (4 * half))) for a in range(8) for b in range(a + 1, 8) if bin(a ^ b).count("1") == 1]


def clearer(scene: Scene) -> Scene:
    """Its light from the darker part of the stack to the brightest cells: so the same settings suit bright and dim channels."""
    cubes = float(np.prod(scene.extent_um)) / scene.cube_um ** 3
    k = len(scene.values)
    low = int(scene.values[max(0, min(k - 1, int(k - (1 - DARK) * cubes)))]) if k else 0
    high = int(scene.values[max(0, int(k - BRIGHT * cubes) - 1)]) if k else 255
    values = np.clip((scene.values.astype(np.float32) - low) * (255 / max(high - low, 8)), 0, 255).astype(np.uint8)
    first = int(np.searchsorted(values, 1))
    return Scene(scene.cube_um, scene.extent_um, scene.points[first:], values[first:], z_drawn=scene.z_drawn, short=scene.short and clearer(scene.short))


def load(folders) -> tuple[Scene, ...]:
    """What the calculation of each channel (reconstruct.py) has left in its folder."""
    return tuple(clearer(load_scene(Path(f), False)) for f in folders)


def cut_from_front(scenes, turn, part: float) -> tuple | None:
    """The plane that faces the viewer and has gone through this part of the stack, for Look.cut."""
    if part <= 0:
        return None
    way = np.asarray(turn, float)[2]
    half = max(float((np.abs(way[::-1]) * s.extent_um).sum()) / s.cube_um / 2 for s in scenes)
    return *(float(v) for v in way), float((2 * part - 1) * half)


def place_at(scenes, turn, look: Look, x: float, y: float, near: float = 2.5, limits=None) -> np.ndarray | None:
    """(z, y, x) in µm from the corner of the stack, of what is seen at this pixel of the picture. None: nothing."""
    side, half = side_of(scenes), reach(scenes)
    far, turn, best, found = FAR * 2 * half, np.asarray(turn, np.float32), -1.0, None
    for scene, look in zip(scenes, with_limits(look, scenes, limits), strict=True):
        for points, values in _parts(scene, look):
            at, nearness = _seen(points, turn, side, far, half)
            beside = np.hypot(at % side - x, at // side - y)
            hit = np.flatnonzero(beside <= near)
            if len(hit):
                worth = nearness[hit] if look.way == "solid" else values[hit] / 255 * (1 - FADE * (1 - nearness[hit]))
                worth = worth - 0.01 * beside[hit]  # of those that are alike the one right under the mouse
                k = int(worth.argmax())
                if worth[k] > best:
                    best, found = float(worth[k]), points[hit[k], ::-1] * scene.cube_um + scene.extent_um / 2
    return None if found is None else np.clip(found, 0, scenes[0].extent_um) / (scenes[0].z_drawn, 1, 1)
