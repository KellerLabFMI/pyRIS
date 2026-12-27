"""Dendrites and spines as solid shapes above a flat grey picture of the images, drawn without a graphics card.

The focus of a two-photon microscope is some ten times as long as it is wide, so what was found is far too thick in z. The depth of its middle is known well,
though. So here everything is as thick in z as it is wide, and lies at its real depth: balls along the middle of each dendrite and spine, close enough to each
other to look like one smooth shape. They are drawn as finely as the screen shows them, also when it is zoomed.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace

import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree

from .render import Scene

SMOOTH_UM = 0.8  # neighbours along a dendrite share their depth and thickness
SMOOTH_SPINE_UM = 0.4
FINE_UM = 0.14  # pixels in which the middle is looked for, at most
THINNEST_UM = 0.18  # radius
BELOW = 0.03  # the flat picture lies so much of the width of the stack below its last depth
LIGHT = np.array([-0.40, -0.52, -0.75], np.float32)  # from above on the left, towards the viewer
CLOSE = 0.25  # of their radius: of balls that are nearer to each other than this one is enough
MOST = 18_000_000  # points of balls in one picture
AT_ONCE = 500_000  # of them
SOFT_UM, SOFT = 0.36, 3.0  # so wide is the edge of a shape in the points of a scene, or so many of them: they lie apart, and it looks smooth only if they get brighter slowly
LIMITS = 0.45, 0.95  # of the contrast of such points: the headset draws a surface at a tenth of the way from the first to the second one, so in the middle of that edge
GREY = np.repeat(np.arange(256)[:, None], 3, 1)


@dataclass
class Solid:
    extent_um: np.ndarray  # z, y, x
    balls: np.ndarray  # [ball, (x, y, z, radius)] in µm from the middle
    numbers: np.ndarray  # of the dendrite; of a spine: minus its number
    flat: np.ndarray  # uint8 [line, pixel]: the brightest value of all depths

    @property
    def floor_um(self) -> float:
        return float(self.extent_um[0] / 2 + BELOW * max(self.extent_um[1:]))


def balls_of(labels: np.ndarray, size_um, smooth_um: float = SMOOTH_UM, threads: int = 1) -> tuple[np.ndarray, np.ndarray]:
    """([ball, (z, y, x, radius)] in µm from the corner, number of each) for everything in labels that has a number."""
    dz, dy, dx = (float(v) for v in size_um)
    inside = labels > 0
    if not inside.any():
        return np.zeros((0, 4), np.float32), np.zeros(0, np.int32)
    # middle of each run of voxels along z
    up = np.pad(inside, ((1, 1), (0, 0), (0, 0)))
    first, last = np.argwhere(np.moveaxis(up[1:] & ~up[:-1], 0, 2)), np.argwhere(np.moveaxis(up[:-1] & ~up[1:], 0, 2))  # by (line, pixel), so they belong together
    middle = (first[:, 2] + last[:, 2] - 1) / 2
    depth = np.full(labels.shape, np.nan, np.float32)
    k = np.floor(middle).astype(int)
    k = np.where(inside[k, first[:, 0], first[:, 1]], k, first[:, 2])
    depth[k, first[:, 0], first[:, 1]] = middle
    more = [max(1, int(np.ceil(d / FINE_UM))) for d in (dy, dx)]

    def of_depth(z):
        rows, columns = np.flatnonzero(inside[z].any(1)), np.flatnonzero(inside[z].any(0))
        y0, x0 = max(0, rows[0] - 2), max(0, columns[0] - 2)
        cut = slice(y0, rows[-1] + 3), slice(x0, columns[-1] + 3)
        fine = ndimage.zoom(inside[z][cut].astype(np.float32), more, order=1, grid_mode=True, mode="nearest")
        fine = ndimage.gaussian_filter(fine, [0.5 * m for m in more]) > 0.5
        if not fine.any():
            return None
        far = ndimage.distance_transform_edt(np.pad(fine, 1), sampling=(dy / more[0], dx / more[1]))[1:-1, 1:-1]
        ridge = np.argwhere(fine & (far >= ndimage.maximum_filter(far, 3) - 0.25 * dx / more[1]) & (far > 0))
        own = ridge // more + (y0, x0)
        z_here, number = depth[z][tuple(own.T)], labels[z][tuple(own.T)]
        good = np.isfinite(z_here) & (number > 0)
        ridge, z_here = ridge[good], z_here[good]
        return np.column_stack([(z_here + 0.5) * dz, (ridge[:, 0] + 0.5) * dy / more[0] + y0 * dy, (ridge[:, 1] + 0.5) * dx / more[1] + x0 * dx,
                                    np.maximum(far[tuple(ridge.T)], THINNEST_UM)]), number[good]
    with ThreadPoolExecutor(threads) as pool:
        got = [one for one in pool.map(of_depth, np.unique(k)) if one is not None]
    if not got:
        return np.zeros((0, 4), np.float32), np.zeros(0, np.int32)
    balls, numbers = np.concatenate([a for a, _ in got]).astype(np.float32), np.concatenate([b for _, b in got]).astype(np.int32)
    # neighbours in the plane, but only those at about the same depth and with the same number
    at = np.column_stack([balls[:, 0] / 4, balls[:, 1:3], numbers * 100.0])
    pairs = cKDTree(at).query_pairs(smooth_um, output_type="ndarray")
    total, count = balls.astype(np.float64), np.ones(len(balls))
    for a, b in (pairs.T, pairs.T[::-1]):
        for c in range(4):
            total[:, c] += np.bincount(a, balls[b, c], len(balls))
        count += np.bincount(a, minlength=len(balls))
    smooth = total / count[:, None]
    return np.column_stack([smooth[:, 0], balls[:, 1:3], smooth[:, 3]]).astype(np.float32), numbers


def flat_picture(images: np.ndarray, size_um) -> np.ndarray:
    a = images.max(0).astype(np.float32)
    fine = min(size_um[1:])
    a = ndimage.zoom(a, [d / fine for d in size_um[1:]], order=1, grid_mode=True, mode="nearest")
    low, high = np.percentile(a, (2, 99.7))
    return (np.clip((a - low) / max(high - low, 1e-6), 0, 1) * 255).astype(np.uint8)


def make(dendrites: np.ndarray, spines: np.ndarray, size_um, flat: np.ndarray, threads: int = 1) -> Solid:
    extent = np.array(dendrites.shape) * size_um
    (a, na), (b, nb) = balls_of(dendrites, size_um, SMOOTH_UM, threads), balls_of(spines, size_um, SMOOTH_SPINE_UM, threads)
    balls = np.concatenate([a, b])
    places = balls[:, 2::-1] - extent[::-1] / 2
    return Solid(extent, np.column_stack([places, balls[:, 3]]).astype(np.float32), np.concatenate([na, -nb]), flat)


def scenes(solid: Solid, like: Scene) -> tuple[Scene, Scene]:
    """Dendrites and spines as points in the box of this scene of the same stack, for the headset."""
    at = solid.balls[:, 2::-1] * (like.z_drawn, 1, 1) + like.extent_um / 2
    balls = np.column_stack([at, solid.balls[:, 3]])
    return filled(balls[solid.numbers > 0], like), filled(balls[solid.numbers < 0], like)


def filled(balls: np.ndarray, like: Scene) -> Scene:
    """balls: [ball, (z, y, x, radius)] in µm as they are drawn, from the corner of the scene. Brightest inside, half as bright at the surface."""
    n = np.maximum(1, np.rint(like.extent_um / like.cube_um)).astype(int)
    cube, out = like.extent_um / n, np.zeros(n, np.uint8)
    soft = max(SOFT_UM, SOFT * like.cube_um)
    balls = np.asarray(balls, float).reshape(-1, 4)
    balls = balls[np.argsort(-balls[:, 3], kind="stable")]  # of those that are nearer to each other than half a point the largest is enough
    balls = balls[np.sort(np.unique(np.floor(balls[:, :3] / cube * 2).astype(int), axis=0, return_index=True)[1])]
    for *at, r in balls:
        low = np.maximum(0, np.ceil((np.array(at) - r - soft / 2) / cube - 0.5)).astype(int)
        high = np.minimum(n, np.floor((np.array(at) + r + soft / 2) / cube - 0.5).astype(int) + 1)
        if (high <= low).any():
            continue
        dz, dy, dx = (((np.arange(a, b) + 0.5) * c - v) ** 2 for a, b, c, v in zip(low, high, cube, at))
        far = np.sqrt(dz[:, None, None] + dy[:, None] + dx)
        part = out[tuple(slice(a, b) for a, b in zip(low, high))]
        np.maximum(part, (np.clip((r - far) / soft + 0.5, 0, 1) * 255).astype(np.uint8), out=part)
    places = np.argwhere(out)
    values = out[tuple(places.T)]
    order = np.argsort(values, kind="stable")
    return replace(like, points=(places[order, ::-1] - (n[::-1] - 1) / 2).astype(np.float32), values=values[order], surfaces={}, short=None, solid=None)


def draw(solid: Solid, turn: np.ndarray, colors: dict, size: tuple, px_um: float, middle_um=(0.0, 0.0), flat: bool = True, table: np.ndarray | None = None, background=(0, 0, 0),
         chosen: int = 0, chosen_color=(255, 255, 255), stop=lambda: False) -> tuple[np.ndarray, np.ndarray] | None:
    """(uint8 [height, width, 3], number at each pixel: of a dendrite, or minus that of a spine, or 0). size: (width, height); px_um: of a pixel; middle_um: what
    lies in the middle of the picture, in µm to the right and down from the middle of the stack. colors: "dendrites" and "spines", if they are shown. table: [256, 3], the colours of
    the flat picture from dark to bright, None: grey. None if stop()
    said on the way that the picture is not needed any more."""
    w, h = size
    turn = np.asarray(turn, np.float32)
    out = np.empty((h, w, 3), np.float32)
    out[:] = background
    if flat and turn[2, 2] > 0.02:  # from below it would hide everything
        _put_flat(out, solid, turn, px_um, middle_um, GREY if table is None else table)
    seen, number = np.zeros((h, w), bool), np.zeros(h * w, np.int32)
    keep = np.zeros(len(solid.balls), bool)
    for name, part in (("dendrites", solid.numbers > 0), ("spines", solid.numbers < 0)):
        if name in colors:
            keep |= part
    at = solid.balls[keep, :3] @ turn.T
    r = solid.balls[keep, 3] / px_um
    x, y, z = (at[:, 0] - middle_um[0]) / px_um + w / 2, (at[:, 1] - middle_um[1]) / px_um + h / 2, at[:, 2] / px_um
    here = (x > -r) & (x < w + r) & (y > -r) & (y < h + r)
    x, y, z, r, own = x[here], y[here], z[here], np.maximum(r[here], 0.7), solid.numbers[keep][here]
    if len(x):
        some = _enough(x, y, z, r, own)
        x, y, z, r, own = x[some], y[some], z[some], r[some], own[some]
        depth, index = _balls(x, y, z, r, (h, w), stop)
        if stop():
            return None
        normal = _surface(x, y, z, r, depth, index)
        seen = index >= 0
        number[seen.ravel()] = own[index[seen]]
        _put_shapes(out, depth, normal, number.reshape(h, w), seen, colors, chosen, chosen_color, px_um)
    return np.clip(out, 0, 255).astype(np.uint8), number.reshape(h, w)


def _enough(x, y, z, r, own) -> np.ndarray:
    """Which balls are drawn, the largest of each small cube: seen from near, there are far more than a smooth surface needs."""
    close, wide = CLOSE, 2 ** np.floor(np.log2(r))
    side = np.ceil(r).astype(np.int64) * 2 + 2
    order = np.argsort(-r, kind="stable")
    while True:
        cubes = np.floor(np.stack([x, y, z]) / (close * wide)).astype(np.int64)
        name = own.astype(np.int64) + (cubes * np.array([[73856093], [19349663], [83492791]])).sum(0) * 1_000_003 + np.log2(wide).astype(np.int64) * 7_368_787
        some = np.sort(order[np.unique(name[order], return_index=True)[1]])
        if (side[some] ** 2).sum() <= MOST or close > 1:
            return some
        close *= 1.3


def _balls(x, y, z, r, shape, stop):
    """Depth and which ball is seen, for each pixel."""
    h, w = shape
    side = np.ceil(r).astype(int) * 2 + 2
    index, depth = np.full(h * w, -1, np.int64), np.full(h * w, np.inf, np.float32)
    for n in np.unique(side):
        same = np.flatnonzero(side == n)
        dy, dx = np.divmod(np.arange(n * n), n)
        for k in np.array_split(same, len(same) * n * n // AT_ONCE + 1):
            if stop():
                break
            px, py = np.floor(x[k] - n / 2 + 0.5).astype(int)[:, None] + dx, np.floor(y[k] - n / 2 + 0.5).astype(int)[:, None] + dy
            high = r[k, None] ** 2 - (px + 0.5 - x[k, None]) ** 2 - (py + 0.5 - y[k, None]) ** 2
            good = (high > 0) & (px >= 0) & (px < w) & (py >= 0) & (py < h)
            pixels, which = (py * w + px)[good], np.broadcast_to(k[:, None], good.shape)[good]
            depths = (z[k, None] - np.sqrt(np.maximum(high, 0)))[good].astype(np.float32)
            np.minimum.at(depth, pixels, depths)
            nearest = depths == depth[pixels]
            index[pixels[nearest]] = which[nearest]
    return depth.reshape(h, w), index.reshape(h, w)


def _surface(x, y, z, r, depth, index):
    """Its direction at each pixel."""
    yy, xx = np.nonzero(index >= 0)
    k = index[yy, xx]
    normal = np.zeros((*index.shape, 3), np.float32)
    normal[yy, xx] = np.stack([xx + 0.5 - x[k], yy + 0.5 - y[k], depth[yy, xx] - z[k]], 1) / r[k, None]
    return normal


def _put_shapes(out, depth, normal, number, seen, colors, chosen, chosen_color, px_um):
    soft = max(0.6, 0.15 / px_um)
    for c in range(3):  # the balls become one surface
        normal[..., c] = ndimage.gaussian_filter(normal[..., c], soft)
    normal /= np.maximum(np.linalg.norm(normal, axis=2, keepdims=True), 1e-6)
    light = LIGHT / np.linalg.norm(LIGHT)
    lit = np.clip(normal @ light, 0, 1)
    halfway = light + np.array([0, 0, -1], np.float32)
    shine = np.clip(normal @ (halfway / np.linalg.norm(halfway)), 0, 1) ** 40
    # darker where something nearer is beside it
    near = np.where(seen, depth, np.nan)
    wide = max(2.0, 0.9 / px_um)
    whole = ndimage.gaussian_filter(seen.astype(np.float32), wide)
    around = ndimage.gaussian_filter(np.nan_to_num(near), wide) / np.maximum(whole, 1e-3)
    dark = np.clip((np.nan_to_num(near) - around) * px_um / 6.0, 0, 0.45)
    rgb = np.zeros_like(out)
    for name, part in (("dendrites", number > 0), ("spines", number < 0)):
        if name in colors:
            rgb[part] = colors[name]
    if chosen:
        rgb[number == -chosen] = chosen_color
    shaded = rgb * ((0.34 + 0.72 * lit) * (1 - dark))[..., None] + 70 * shine[..., None]
    edge = ndimage.gaussian_filter(seen.astype(np.float32), 0.5)[..., None]
    solid_ = ndimage.gaussian_filter(np.where(seen[..., None], shaded, 0), (0.5, 0.5, 0)) / np.maximum(edge, 1e-3)
    share = np.clip(edge * 1.6 - 0.3, 0, 1)
    out[:] = out * (1 - share) + solid_ * share


def _put_flat(out, solid, turn, px_um, middle_um, table):
    h, w = out.shape[:2]
    a = solid.flat
    ty, tx = (n / e for n, e in zip(a.shape, solid.extent_um[1:]))
    # screen = turn[:2, :2] (x, y) + turn[:2, 2] floor
    back = np.linalg.inv(turn[:2, :2].astype(float))
    away = turn[:2, 2].astype(float) * solid.floor_um
    sx, sy = np.meshgrid((np.arange(w) + 0.5 - w / 2) * px_um + middle_um[0] - away[0], (np.arange(h) + 0.5 - h / 2) * px_um + middle_um[1] - away[1])
    x = (back[0, 0] * sx + back[0, 1] * sy + solid.extent_um[2] / 2) * tx - 0.5
    y = (back[1, 0] * sx + back[1, 1] * sy + solid.extent_um[1] / 2) * ty - 0.5
    inside = (x > -0.5) & (x < a.shape[1] - 0.5) & (y > -0.5) & (y < a.shape[0] - 0.5)
    v = ndimage.map_coordinates(a.astype(np.float32), [y[inside], x[inside]], order=1, mode="nearest")
    out[inside] = 14 + 0.75 * table[np.clip(np.rint(v), 0, 255).astype(np.uint8)]
