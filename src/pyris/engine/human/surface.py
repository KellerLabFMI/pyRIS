"""A solid brain, drawn without a graphics card, with values on it. No Qt.

    mesh = of_mask(mask, affine)                      # the outline of the brain in the images of the scanner
    picture = draw(mesh, turn, size, mm_px, values=v, limit=3, top=10, table=colors)
    picture.rgb, picture.seen                         # and which corner of the surface is seen at each pixel

Places are in mm: right, front, top, from the middle of the mesh when drawn. turn: [3 x 3] from those to right, down and away from the viewer, as in twophoton/render.py.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy import ndimage, sparse
from scipy.sparse import csgraph
from scipy.spatial import cKDTree

LIGHT = np.array([-0.40, -0.52, -0.75])
SKIN = np.array([188.0, 186.0, 182.0])  # grey of the surface where there is no value
DEEP = 0.62  # of that brightness, in the folds
LARGEST = 1500  # pixels on a side


@dataclass
class Mesh:
    places: np.ndarray  # [corners x 3], mm
    faces: np.ndarray  # [triangles x 3], turning to the left seen from outside
    shade: np.ndarray | None = None  # of each corner, 0 to 1: folds are darker
    halves: int | None = None  # so many corners are of the left half
    normals: np.ndarray = field(init=False)
    middle: np.ndarray = field(init=False)

    def __post_init__(self):
        a, b, c = (self.places[self.faces[:, k]] for k in range(3))
        n = np.cross(b - a, c - a)
        total = np.stack([sum(np.bincount(self.faces[:, k], n[:, j], len(self.places)) for k in range(3)) for j in range(3)], 1)
        self.normals = (total / np.maximum(np.linalg.norm(total, axis=1), 1e-9)[:, None]).astype(np.float32)
        self.middle = (self.places.min(0) + self.places.max(0)) / 2

    @property
    def wide(self) -> float:
        """mm from the middle to the farthest corner, twice."""
        return 2 * float(np.linalg.norm(self.places - self.middle, axis=1).max())

    def neighbours(self) -> sparse.csr_matrix:
        if not hasattr(self, "_near"):
            f, n = self.faces, len(self.places)
            pairs = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
            self._near = sparse.csr_matrix((np.ones(len(pairs), np.int8), pairs.T), (n, n))
        return self._near

    def connected(self, on: np.ndarray, corner: int) -> np.ndarray:
        """The corners that hang together with this one, over those that are on."""
        some = np.flatnonzero(on)
        if corner not in some:
            return some[:0]
        _, part = csgraph.connected_components(self.neighbours()[some][:, some], directed=False)
        return some[part == part[np.searchsorted(some, corner)]]


def of_mask(mask: np.ndarray, affine: np.ndarray, step_mm: float = 2.0, smooth_mm: float = 3.0) -> Mesh:
    """Around the voxels that are True: one corner in each cube of the grid that the surface goes through, in the middle of where it does (surface nets)."""
    mm = np.sqrt((affine[:3, :3] ** 2).sum(0))
    pad = np.ceil(10 / mm).astype(int)
    volume = ndimage.gaussian_filter(np.pad(mask, [(p, p) for p in pad]).astype(np.float32), smooth_mm / mm)
    shape = np.maximum(4, np.ceil(np.array(volume.shape) * mm / step_mm)).astype(int)
    step = (np.array(volume.shape) - 1) / (shape - 1)
    fine = ndimage.map_coordinates(volume, np.meshgrid(*(np.arange(n) * s for n, s in zip(shape, step)), indexing="ij"), order=1) - 0.5
    if not (fine > 0).any():
        raise ValueError("the brain in these images is too small for a surface")
    inside = fine > 0
    total, count = np.zeros((*(shape - 1), 3)), np.zeros(shape - 1)
    corners = [np.array(c) for c in np.ndindex(2, 2, 2)]

    def part(a, c):
        return a[tuple(slice(k, n - 1 + k) for k, n in zip(c, shape))]
    for a in corners:
        for axis in range(3):
            if a[axis]:
                continue
            b = a.copy()
            b[axis] = 1
            va, vb = part(fine, a), part(fine, b)
            cut = part(inside, a) != part(inside, b)
            where = np.where(cut, va / np.where(cut, va - vb, 1), 0)
            for j in range(3):
                total[..., j] += cut * (a[j] + (where if j == axis else 0))
            count += cut
    has = count > 0
    number = np.full(has.shape, -1)
    number[has] = np.arange(has.sum())
    places = (np.argwhere(has) + total[has] / count[has][:, None]) * step - pad
    quads = []
    for axis in range(3):
        u, v = (axis + 1) % 3, (axis + 2) % 3
        low = inside[tuple(slice(0, -1) if k == axis else slice(1, -1) for k in range(3))]
        high = inside[tuple(slice(1, None) if k == axis else slice(1, -1) for k in range(3))]
        for way, change in ((1, low & ~high), (-1, ~low & high)):
            at = np.argwhere(change)
            at[:, [u, v]] += 1
            around = []
            for du, dv in ((1, 1), (0, 1), (0, 0), (1, 0))[::way]:
                p = at.copy()
                p[:, u] -= du
                p[:, v] -= dv
                around.append(number[tuple(p.T)])
            quads.append(np.stack(around, 1))
    quads = np.concatenate(quads)
    quads = quads[(quads >= 0).all(1)]
    faces = np.concatenate([quads[:, [0, 1, 2]], quads[:, [0, 2, 3]]])
    if np.linalg.det(affine[:3, :3]) < 0:
        faces = faces[:, ::-1]
    return Mesh((places @ affine[:3, :3].T + affine[:3, 3]).astype(np.float32), faces.astype(np.int64))


@dataclass
class Picture:
    rgb: np.ndarray  # uint8 [height, width, 3]
    seen: np.ndarray  # number of the nearest corner at each pixel, -1: none
    px_mm: float


def colored(values: np.ndarray, limit: float, top: float, table: np.ndarray, signed: bool) -> tuple[np.ndarray, np.ndarray]:
    """(colour, how much of it, 0 to 1) of each value. table: [256 x 3]. signed: its middle is 0, and values below -limit are shown too."""
    size = np.abs(values) if signed else values
    size = np.nan_to_num(size, nan=-np.inf)
    share = np.clip((size - limit) / max(top - limit, 1e-9), 0, 1)
    # the first colour is one that can be seen on grey, not the darkest or the palest
    k = 127.5 + np.sign(np.nan_to_num(values)) * (30 + 97.5 * share) if signed else 90 + 165 * share
    soft = max(0.04 * (top - limit), 1e-9)
    return table[np.clip(np.rint(k), 0, 255).astype(int)].astype(np.float32), np.clip((size - limit) / soft + 0.5, 0, 1)


def draw(mesh: Mesh, turn: np.ndarray, size: tuple[int, int], px_mm: float, middle_px=(0.0, 0.0), values=None, limit: float = 0.0, top: float = 1.0, table=None,
         signed: bool = False, areas=(), outline=None, background=(0, 0, 0), stop=lambda: False) -> Picture | None:
    """px_mm: pixels for 1 mm. values: of each corner. areas: (colour, corners) of each. outline: True for corners whose border is drawn, with outline_color. None if stop() said
    on the way that it is not needed any more."""
    w, h = size
    turn = np.asarray(turn, np.float32)
    at = (mesh.places - mesh.middle) @ turn.T * px_mm
    x, y, z = at[:, 0] + w / 2 + middle_px[0], at[:, 1] + h / 2 + middle_px[1], at[:, 2]
    f = mesh.faces
    ax, ay, bx, by, cx, cy = x[f[:, 0]], y[f[:, 0]], x[f[:, 1]], y[f[:, 1]], x[f[:, 2]], y[f[:, 2]]
    area = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
    front = area < -1e-6  # y goes down, so what faces the viewer turns the other way
    left, right = np.minimum(np.minimum(ax, bx), cx), np.maximum(np.maximum(ax, bx), cx)
    high, low = np.minimum(np.minimum(ay, by), cy), np.maximum(np.maximum(ay, by), cy)
    front &= (right > 0) & (left < w) & (low > 0) & (high < h)
    some = np.flatnonzero(front)
    x0, x1 = np.maximum(0, np.ceil(left[some] - 0.5)).astype(np.int32), np.minimum(w - 1, np.floor(right[some] - 0.5)).astype(np.int32)
    y0, y1 = np.maximum(0, np.ceil(high[some] - 0.5)).astype(np.int32), np.minimum(h - 1, np.floor(low[some] - 0.5)).astype(np.int32)
    there = (x1 >= x0) & (y1 >= y0)
    some, x0, x1, y0, y1 = some[there], x0[there], x1[there], y0[there], y1[there]
    far = z[f[some]].mean(1)
    order = np.argsort(-far, kind="stable")  # the nearest last, so that it stays
    some, x0, y0, wide, tall = some[order], x0[order], y0[order], (x1 - x0 + 1)[order], (y1 - y0 + 1)[order]
    face = np.full(w * h, -1, np.int32)
    n = wide.astype(np.int64) * tall
    ends = np.cumsum(n)
    begin = 0
    while begin < len(some):  # in pieces, for the memory
        if stop():
            return None
        end = max(begin + 1, int(np.searchsorted(ends, (ends[begin - 1] if begin else 0) + 3_000_000)))
        s = slice(begin, end)
        which = np.repeat(np.arange(begin, end), n[s])
        k = np.arange(len(which)) - np.repeat(ends[s] - n[s] - (ends[begin - 1] if begin else 0), n[s])
        row, column = np.divmod(k, wide[which])
        px, py, t = x0[which] + column, y0[which] + row, some[which]
        u, v = px + 0.5, py + 0.5
        inside = (((bx[t] - ax[t]) * (v - ay[t]) - (by[t] - ay[t]) * (u - ax[t]) <= 1e-3) & ((cx[t] - bx[t]) * (v - by[t]) - (cy[t] - by[t]) * (u - bx[t]) <= 1e-3)
                  & ((ax[t] - cx[t]) * (v - cy[t]) - (ay[t] - cy[t]) * (u - cx[t]) <= 1e-3))
        face[(py[inside] * w + px[inside])] = t[inside]
        begin = end
    on = np.flatnonzero(face >= 0)
    t = face[on]
    u, v = on % w + 0.5, on // w + 0.5
    weight = np.empty((len(on), 3), np.float32)
    weight[:, 0] = ((bx[t] - u) * (cy[t] - v) - (by[t] - v) * (cx[t] - u)) / area[t]
    weight[:, 1] = ((cx[t] - u) * (ay[t] - v) - (cy[t] - v) * (ax[t] - u)) / area[t]
    weight[:, 2] = 1 - weight[:, 0] - weight[:, 1]
    corners = f[t]

    def there_(of):  # a value of the corners, at each pixel
        return (of[corners] * (weight if of.ndim == 1 else weight[..., None])).sum(1)
    color = np.empty((len(mesh.places), 3), np.float32)
    color[:] = SKIN
    if mesh.shade is not None:
        color *= (DEEP + (1 - DEEP) * mesh.shade)[:, None]
    rgb = there_(color)
    if values is not None and table is not None:
        own, much = colored(there_(np.asarray(values, np.float32)), limit, top, table, signed)
        rgb += (own - rgb) * much[:, None]
    nearest = corners[np.arange(len(on)), weight.argmax(1)]
    for area_color, which in areas:
        mark = np.zeros(len(mesh.places), np.float32)
        mark[which] = 1
        share = there_(mark)
        edge = (share > 0.5)[:, None]
        rgb = np.where(edge, 0.7 * rgb + 0.3 * np.asarray(area_color, np.float32), rgb)
    normal = there_(mesh.normals @ turn.T)
    normal /= np.maximum(np.linalg.norm(normal, axis=1), 1e-6)[:, None]
    light = LIGHT / np.linalg.norm(LIGHT)
    half = light + np.array([0, 0, -1])
    lit = np.clip(normal @ light, 0, 1)
    shine = np.clip(normal @ (half / np.linalg.norm(half)), 0, 1) ** 30
    out = np.empty((h * w, 3), np.float32)
    out[:] = background
    out[on] = rgb * (0.42 + 0.66 * lit)[:, None] + 26 * shine[:, None]
    out = out.reshape(h, w, 3)
    for color_, which in (*areas, *([outline] if outline is not None else [])):
        mark, seen_there = np.zeros(h * w, np.float32), np.zeros(h * w, bool)
        flag = np.zeros(len(mesh.places), np.float32)
        flag[which] = 1
        mark[on], seen_there[on] = there_(flag), True
        inner = (mark > 0.5).reshape(h, w)
        border = inner & ~ndimage.binary_erosion(inner, iterations=max(1, round(0.5 * px_mm)), border_value=1)
        out[border] = color_
    seen = np.full(h * w, -1, np.int64)
    seen[on] = nearest
    return Picture(np.clip(out, 0, 255).astype(np.uint8), seen.reshape(h, w), px_mm)


# ------------------------------------------------------------------ values on it
def from_voxels(mesh: Mesh, voxels: np.ndarray, values: np.ndarray, shape, affine: np.ndarray, deep_mm: float = 10.0) -> tuple[np.ndarray, np.ndarray]:
    """(value, number of the voxel) of each corner: the strongest one straight below it, down to deep_mm. NaN and -1: no voxel of the brain is there."""
    number = np.full(shape, -1)
    number[tuple(voxels.T)] = np.arange(len(voxels))
    back = np.linalg.inv(affine)
    best, which = np.full(len(mesh.places), np.nan, np.float32), np.full(len(mesh.places), -1)
    for deep in np.arange(0, deep_mm + 0.1, 1.5):
        at = np.rint((mesh.places - deep * mesh.normals) @ back[:3, :3].T + back[:3, 3]).astype(int)
        inside = ((at >= 0) & (at < np.array(shape))).all(1)
        k = np.full(len(at), -1)
        k[inside] = number[tuple(at[inside].T)]
        v = np.where(k >= 0, values[k], np.nan)
        better = np.isfinite(v) & ~(np.abs(v) <= np.abs(best))  # also where there was none yet
        best[better], which[better] = v[better], k[better]
    return best, which


def spread(points: np.ndarray, places: np.ndarray, smooth: float = 1e-3) -> np.ndarray:
    """[corners x electrodes]: the voltage at each corner from that at the electrodes, with splines on a sphere (Perrin et al. 1989). NaN: far below the lowest electrode.
    points: of the electrodes; places: of the corners; both in mm in the same space."""
    middle, radius = _ball(points)
    electrodes, corners = (v / np.maximum(np.linalg.norm(v, axis=1), 1e-9)[:, None] for v in (points - middle, places - middle))

    def g(cosine):
        n = np.arange(1, 25)
        return np.polynomial.legendre.legval(np.clip(cosine, -1, 1), np.r_[0, (2 * n + 1) / (n ** 4.0 * (n + 1) ** 4.0)]) / (4 * np.pi)
    k = len(points)
    system = np.ones((k + 1, k + 1))
    system[:k, :k] = g(electrodes @ electrodes.T) + smooth * g(1.0) * np.eye(k)
    system[k, k] = 0
    back = np.linalg.pinv(system)[:, :k]
    out = np.empty((len(corners), k), np.float32)
    for a in range(0, len(corners), 20_000):
        part = corners[a:a + 20_000]
        out[a:a + 20_000] = np.column_stack([g(part @ electrodes.T), np.ones(len(part))]) @ back
    far = cKDTree(electrodes).query(corners)[0]
    usual = np.median(cKDTree(electrodes).query(electrodes, k=2)[0][:, 1]) if k > 1 else 0.5
    out[far > max(0.45, 1.6 * usual)] = np.nan
    return out


def flat_map(points: np.ndarray, side: int = 96) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The head from above, the nose at the top: ([side x side] True in the head, weights of the electrodes for those pixels [pixels x electrodes], x and y of each electrode
    from -1 to 1). The rim is a little below the ears."""
    middle, radius = _ball(points)
    unit = (points - middle) / np.linalg.norm(points - middle, axis=1)[:, None]
    rim = max(np.pi / 2, float(np.arccos(np.clip(unit[:, 2], -1, 1)).max())) * 1.03
    far = np.arccos(np.clip(unit[:, 2], -1, 1)) / rim
    flat = unit[:, :2] / np.maximum(np.linalg.norm(unit[:, :2], axis=1), 1e-9)[:, None] * far[:, None]
    line = (np.arange(side) + 0.5) / side * 2 - 1
    x, y = np.meshgrid(line, -line)
    r = np.hypot(x, y)
    inside = r <= 1
    angle, r = r[inside] * rim, np.maximum(r[inside], 1e-9)
    there = np.column_stack([x[inside] / r * np.sin(angle), y[inside] / r * np.sin(angle), np.cos(angle)])
    return inside, np.nan_to_num(spread(points, middle + radius * there)), flat


def _ball(points: np.ndarray) -> tuple[np.ndarray, float]:
    """Middle and radius of the ball that fits the electrodes best."""
    a = np.column_stack([2 * points, np.ones(len(points))])
    x = np.linalg.lstsq(a, (points ** 2).sum(1), rcond=None)[0]
    middle, radius = x[:3], float(np.sqrt(max(x[3] + (x[:3] ** 2).sum(), 1.0)))
    if len(points) < 8 or not 60 < radius < 140:
        middle = points.mean(0) - [0, 0, 40]
        radius = float(np.linalg.norm(points - middle, axis=1).mean())
    return middle, radius
