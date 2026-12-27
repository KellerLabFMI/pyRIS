"""The image distortion of a MEMS mirror: measured on a slide with a grid, and taken out of the images on the screen.

In a miniscope the mirror stands at 45° to the beam, so its two axes do not move the focus equally far, and straight lines come out bent. A slide with
a fluorescent or dark grid of known spacing shows by how much (MINI2P: 50 µm, Thorlabs R1L3S3P):

  find       the crossings of the lines in a mean image, and which one belongs to which line and column of the grid (find_crossings)
  fit        µm on the slide as a polynomial of the place in the image (fit). Its order is the one that predicts crossings best that it has not
             seen; how far it misses these is the error that is told
  keep       one measurement for each focus: the lens changes the magnification a little. Between two of them the numbers are interpolated

A corrected image has pixels of one size in µm (Distortion.um, across and down), as many as the image as it was scanned, and shows all of it. The slide can
lie turned: the corrected x is the direction in which the fast axis moves in the middle of the field. A shear stays corrected.

The recorded files are never changed. The numbers are written into the .ini, so that anybody can correct the images later (block, from_block).
Places are in pixels of the full field, with their corner at 0: the middle of the first pixel is 0.5. u and v are the same from -1 to 1 across the image,
without the lines of the flyback: so a measurement holds for any number of pixels and lines.
"""

from __future__ import annotations

import datetime
from collections import OrderedDict
from dataclasses import asdict, dataclass, field, replace

import numpy as np

ORDERS = (1, 2, 3, 4, 5)
FOLDS = 5
LEAST = 12  # crossings
FAR = 4.5  # a crossing that is so many times as far off as they usually are does not count, unless somebody has put it there


def terms(order: int) -> list[tuple[int, int]]:
    """Powers of u and v. Those of a lower order come first, so shorter lists of numbers can be filled up with 0."""
    return [(n - b, b) for n in range(order + 1) for b in range(n + 1)]


def _design(uv: np.ndarray, order: int) -> np.ndarray:
    u, v = uv[:, 0], uv[:, 1]
    return np.column_stack([u ** a * v ** b for a, b in terms(order)])


# ------------------------------------------------------------------ the crossings of the grid
def _smooth(image: np.ndarray, period) -> np.ndarray:
    """Without what is brighter or darker over a wide area, in units of what is usual around each place. period: lines, pixels."""
    from scipy import ndimage  # slow to load, and every two-photon setup loads this file
    a = ndimage.gaussian_filter(image.astype(np.float32), 0.7)
    a -= ndimage.uniform_filter(a, [int(1.5 * p) | 1 for p in period])
    return a / (np.sqrt(ndimage.uniform_filter(a * a, [int(2.5 * p) | 1 for p in period])) + 1e-3 * float(np.abs(a).max()) + 1e-9)


def _directions(image: np.ndarray, lines: float) -> tuple[np.ndarray, np.ndarray]:
    """The two steps of the grid in the middle of the image, in pixels, along x and along y: where the image is most like itself again.
    lines: how many are expected across the image, roughly."""
    from scipy import ndimage  # slow to load, and every two-photon setup loads this file
    h, w = image.shape
    a = _smooth(image, (h / lines, w / lines))
    part = a[h // 6:h - h // 6, w // 6:w - w // 6]
    part = (part - part.mean()) * np.hanning(part.shape[0])[:, None] * np.hanning(part.shape[1])
    size = [2 * n for n in part.shape]
    spectrum = np.abs(np.fft.rfft2(part, size)) ** 2
    seen = np.abs(np.fft.rfft2(np.hanning(part.shape[0])[:, None] * np.hanning(part.shape[1]), size)) ** 2
    like, room = (np.fft.fftshift(np.fft.irfft2(x, size)) for x in (spectrum, seen))
    cy, cx = (n // 2 for n in size)
    like = np.where(room > 0.05 * room.max(), like / np.maximum(room, 0.05 * room.max()), 0)
    like = ndimage.gaussian_filter(like / max(float(like[cy, cx]), 1e-9), 0.8)
    yy, xx = np.mgrid[:size[0], :size[1]]
    dx, dy = xx - cx, yy - cy
    r = np.hypot(dx, dy)
    near = np.hypot(dx / part.shape[1], dy / part.shape[0]) < 0.5
    top = (like == ndimage.maximum_filter(like, 5)) & (r > 4) & near & (like > 0.12) & ((dy > 0) | (dy == 0) & (dx > 0))
    k = np.flatnonzero(top)
    k = k[like.ravel()[k] > 0.6 * like.ravel()[k].max()] if len(k) else k
    k = k[np.argsort(r.ravel()[k])][:24]
    steps = [_top_of(like, *np.unravel_index(n, like.shape)) - [cx, cy] for n in k]
    pairs = [(p @ p + q @ q, p, q) for n, p in enumerate(steps) for q in steps[n + 1:]
             if abs(p[0] * q[1] - p[1] * q[0]) > 0.8 * np.hypot(*p) * np.hypot(*q)]  # not along the same line, nor a diagonal
    if not pairs:
        raise RuntimeError("No grid is seen in this image. Bring its lines into focus, with at least three of them in both directions, and take it again.")
    _, p, q = min(pairs, key=lambda x: x[0])  # the nearest ones: farther ones are several steps
    a, b = (p, q) if abs(p[0]) * np.hypot(*q) > abs(q[0]) * np.hypot(*p) else (q, p)
    a = a if a[0] > 0 else -a
    return a, b if a[0] * b[1] - a[1] * b[0] > 0 else -b


def _top_of(a: np.ndarray, y: int, x: int) -> np.ndarray:
    """x, y of a maximum between the pixels."""
    out = []
    for at, n, get in ((x, a.shape[1], lambda k: a[y, k]), (y, a.shape[0], lambda k: a[k, x])):
        if 0 < at < n - 1:
            left, top, right = get(at - 1), get(at), get(at + 1)
            bend = left - 2 * top + right
            at = at + float(np.clip(0.5 * (left - right) / bend, -0.5, 0.5)) if bend < 0 else at
        out.append(float(at))
    return np.array(out)


def _lines(a: np.ndarray, b: np.ndarray, width: float) -> list[np.ndarray]:
    """What the two lines through a crossing look like, a bit shorter than to the next one. width: of a line, as a part of a step."""
    rx, ry = (max(3, int(np.ceil(0.42 * (abs(a[k]) + abs(b[k]))))) for k in (0, 1))
    yy, xx = np.mgrid[-ry:ry + 1, -rx:rx + 1].astype(float)
    place = np.tensordot(np.linalg.inv(np.column_stack([a, b])), np.stack([xx, yy]), 1)
    inside = np.hypot(*place) <= 0.42
    out = []
    for beside, step in ((place[0], a), (place[1], b)):
        line = np.where(inside, np.exp(-(beside / max(width, 0.8 / np.hypot(*step))) ** 2 / 2), 0)
        line[inside] -= line[inside].mean()
        out.append(line / np.sqrt((line ** 2).sum()))
    return out


def find_crossings(image: np.ndarray) -> list[dict]:
    """{"i", "j": column and line of the grid, "x", "y": where it is in the image, "score"}. RuntimeError if there is no grid to be seen. The lines can be
    brighter or darker than what is between them."""
    from scipy.signal import fftconvolve  # slow to load, and only needed here
    image = np.asarray(image, float)
    best, most, why = [], 0.0, None
    for lines in (3, 6, 12):
        try:
            a, b = _directions(image, lines)
        except RuntimeError as e:
            why = why or e
            continue
        flat = _smooth(image, (np.hypot(a[1], b[1]), np.hypot(a[0], b[0])))
        for width in (0.05, 0.09):
            one, other = (fftconvolve(flat, line[::-1, ::-1], mode="same") for line in _lines(a, b, width))
            for sign in (1, -1):
                p, q = sign * one, sign * other
                both = np.minimum(p, q) > 0.3 * np.maximum(p, q)  # a line alone is no crossing
                found = _grow(p + q, both, a, b)
                value = _value(found, image.shape)
                if value > most:
                    best, most = found, value
    if not best:
        raise why or RuntimeError(f"Fewer than {LEAST} crossings of a regular grid are seen in this image. Bring its lines into focus and use more light, or average more.")
    i, j = (sorted(p[k] for p in best)[len(best) // 2] for k in "ij")
    return [{**p, "i": p["i"] - i, "j": p["j"] - j} for p in sorted(best, key=lambda p: (p["j"], p["i"]))]


def _value(found: list[dict], shape) -> float:
    """How good a set of crossings is: how clear they are, 0 if they do not lie as those of a grid do that is bent slowly."""
    if len(found) < LEAST or min(len({p["i"] for p in found}), len({p["j"] for p in found})) < 3:
        return 0.0
    uv = _norm([(p["x"], p["y"]) for p in found], shape[::-1])
    _, off = _best(uv, np.array([(p["i"], p["j"]) for p in found], float), 3)
    usual = float(np.percentile(off, 80))  # in steps of the grid
    return 0.0 if usual > 0.1 else sum(p["score"] for p in found) / np.sqrt(len(found)) * (1 - 5 * usual)


def _grow(like: np.ndarray, both: np.ndarray, a: np.ndarray, b: np.ndarray) -> list[dict]:
    """From the clearest crossing in the middle to its neighbours, and on from these: each is looked for where the steps around it say, so a grid that
    bends slowly is followed to the edge."""
    from scipy import ndimage  # slow to load, and every two-photon setup loads this file
    h, w = like.shape
    size = [max(3, int(0.35 * max(abs(a[k]), abs(b[k]))) | 1) for k in (1, 0)]
    edge = 1.5
    ys, xs = np.nonzero((like == ndimage.maximum_filter(like, size)) & (like > 0) & both)
    middle = (np.abs(xs - w / 2) < w / 5) & (np.abs(ys - h / 2) < h / 5)
    if not middle.any():
        return []
    usual = np.sort(like[ys, xs][middle])[-max(1, min(6, int(middle.sum())) // 2)]
    good = like[ys, xs] > 0.35 * usual
    ys, xs, middle = ys[good], xs[good], middle[good]
    score = like[ys, xs]
    at = np.array([_top_of(like, y, x) for y, x in zip(ys, xs)])
    in_steps = np.linalg.inv(np.column_stack([a, b])).T
    first = int(np.flatnonzero(middle)[np.argmax(score[middle])])
    found, steps, taken = {(0, 0): first}, {(0, 0): (a, b)}, {first}
    todo = [(0, 0)]
    while todo:
        todo.sort(key=lambda k: -score[found[k]])
        i, j = todo.pop(0)
        here, (sa, sb) = at[found[i, j]], steps[i, j]
        for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            to = (i + di, j + dj)
            if to in found:
                continue
            wanted = here + di * sa + dj * sb
            d = np.hypot(*((at - wanted) @ in_steps).T)
            k = int(np.argmin(d))
            if d[k] > 0.28 or k in taken or not (edge <= at[k, 0] <= w - 1 - edge and edge <= at[k, 1] <= h - 1 - edge):
                continue
            step = (at[k] - here) * (di + dj)
            found[to], steps[to] = k, (0.5 * sa + 0.5 * step, sb) if di else (sa, 0.5 * sb + 0.5 * step)
            taken.add(k)
            todo.append(to)
    return [{"i": i, "j": j, "x": float(at[k, 0]) + 0.5, "y": float(at[k, 1]) + 0.5, "score": float(score[k])} for (i, j), k in found.items()]


# ------------------------------------------------------------------ the fit
@dataclass
class Measured:
    """One focus."""
    focus_um: float
    order: int
    x_um: list  # numbers of the polynomials of u and v: see terms()
    y_um: list
    error_um: float = 0.0  # how far crossings were off that the fit had not seen (rms)
    worst_um: float = 0.0  # the one that is farthest off
    before_um: float = 0.0  # the same (rms) for the image as it was, with pixels of one size
    before_worst_um: float = 0.0
    covers: float = 1.0  # share of the field, across and down, between the outermost crossings
    points: list = field(default_factory=list)  # [column, line, u, v] of the crossings that were used
    spacing_um: float = 0.0
    time: str = ""

    def coef(self, order: int) -> np.ndarray:
        out = np.zeros((2, len(terms(order))))
        out[0, :len(self.x_um)], out[1, :len(self.y_um)] = self.x_um, self.y_um
        return out


def _norm(xy, full, skip: int = 0) -> np.ndarray:
    return 2 * (np.atleast_2d(np.asarray(xy, float)) - [0, skip]) / [full[0], full[1] - skip] - 1


def fit(points: list[dict], spacing_um: float, full, focus_um: float = 0.0, skip: int = 0) -> tuple[Measured, np.ndarray, np.ndarray]:
    """(measurement, how far each point is off in µm, which of them were used). points: as from find_crossings, in pixels of the full field; "hand": it was put
    there by somebody and is always used. skip: lines of the flyback, which are no part of the image."""
    if spacing_um <= 0:
        raise ValueError("The distance between two lines of the grid has to be more than 0 µm.")
    if len(points) < LEAST:
        raise ValueError(f"{len(points)} crossings are too few: at least {LEAST} are needed.")
    uv = _norm([(p["x"], p["y"]) for p in points], full, skip)
    grid = np.array([(p["i"], p["j"]) for p in points], float) * spacing_um
    hand = np.array([bool(p.get("hand")) for p in points])
    if min(len(set(grid[:, 0])), len(set(grid[:, 1]))) < 3:
        raise ValueError("Crossings of at least three lines in both directions are needed.")
    used = np.ones(len(points), bool)
    for _ in range(4):
        order, off = _best(uv[used], grid[used])
        coef = np.linalg.lstsq(_design(uv[used], order), grid[used], rcond=None)[0].T
        away = np.linalg.norm((coef @ _design(uv, order).T).T - grid, axis=1)
        limit = max(FAR * float(np.median(away[used])), 0.04 * spacing_um)
        now = hand | (away <= limit)
        if now.sum() < LEAST or (now == used).all():
            break
        used = now
    linear = coef[:, 1:3]  # µm per half field along u and v, in the middle
    turn = np.arctan2(linear[1, 0], linear[0, 0])
    c, s = np.cos(turn), np.sin(turn)
    coef = np.array([[c, s], [-s, c]]) @ coef
    if coef[1, 2] < 0:
        raise ValueError("Lines and columns of the grid are mixed up: find the crossings again.")
    level = grid[used] @ np.array([[c, s], [-s, c]]).T
    plain = [np.column_stack([np.ones(used.sum()), uv[used, k]]) for k in (0, 1)]
    before = np.linalg.norm(np.column_stack([m @ np.linalg.lstsq(m, level[:, k], rcond=None)[0] - level[:, k] for k, m in enumerate(plain)]), axis=1)
    coef[:, 0] = 0  # counted from the middle of the field
    covers = min(np.ptp(uv[used, 0]), np.ptp(uv[used, 1])) / 2
    out = Measured(float(focus_um), order, *coef.round(6).tolist(), error_um=float(np.sqrt((off ** 2).mean())), worst_um=float(off.max()),
                   before_um=float(np.sqrt((before ** 2).mean())), before_worst_um=float(before.max()), covers=float(min(1.0, covers)),
                   points=[[p["i"], p["j"], *map(float, at.round(5))] for p, at, on in zip(points, uv, used) if on], spacing_um=float(spacing_um),
                   time=datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    return out, away, used


def _best(uv: np.ndarray, grid: np.ndarray, highest: int = ORDERS[-1]) -> tuple[int, np.ndarray]:
    """(order, how far each point is off that was left out of the fit). A higher order has to be clearly better."""
    part = np.random.default_rng(0).permutation(len(uv)) % FOLDS
    best = None
    for order in ORDERS[:highest]:
        if best is not None and len(uv) * (FOLDS - 1) / FOLDS < 2 * len(terms(order)):
            break
        d, off = _design(uv, order), np.zeros(len(uv))
        for k in range(FOLDS):
            out = part == k
            c = np.linalg.lstsq(d[~out], grid[~out], rcond=None)[0]
            off[out] = np.linalg.norm(d[out] @ c - grid[out], axis=1)
        if best is None or (off ** 2).mean() < 0.9 * (best[1] ** 2).mean():
            best = order, off
    return best


# ------------------------------------------------------------------ images and places
class Correction:
    """The one for one focus. "Corrected" places are pixels of the corrected image, counted like those of the full field."""

    FAR = 1.05  # half fields: how far out the polynomial is used
    STEP = 8  # pixels between the places that are calculated; the image bends slowly

    def __init__(self, coef: np.ndarray, order: int, full, box, um):
        self.coef, self.order, self.full, self.box, self.um = coef, order, tuple(full), box, um
        self._maps: OrderedDict = OrderedDict()
        self._places: dict = {}

    def um_at(self, xy) -> np.ndarray:
        """µm from the middle of the field, of places in the image as it was scanned."""
        return (self.coef @ _design(_norm(xy, self.full, self.box[2]), self.order).T).T

    def to_corrected(self, xy) -> np.ndarray:
        x0, y0, skip = self.box
        return (self.um_at(xy) - [x0, y0]) / self.um + [0, skip]

    def to_raw(self, xy) -> np.ndarray:
        """The other way, by steps of Newton. NaN: outside the image."""
        x0, y0, skip = self.box
        want = (np.atleast_2d(np.asarray(xy, float)) - [0, skip]) * self.um + [x0, y0]
        uv = np.linalg.solve(self.coef[:, 1:3], (want - self.coef[:, 0]).T).T
        powers = terms(self.order)
        for _ in range(12):
            near = np.clip(uv, -self.FAR, self.FAR)  # beyond it the image goes on evenly: a polynomial would turn back there
            u, v = near[:, 0], near[:, 1]
            du = np.column_stack([a * u ** max(a - 1, 0) * v ** b for a, b in powers])
            dv = np.column_stack([b * u ** a * v ** max(b - 1, 0) for a, b in powers])
            (xu, yu), (xv, yv) = self.coef @ du.T, self.coef @ dv.T
            beyond = uv - near
            miss = (self.coef @ _design(near, self.order).T).T + np.column_stack([xu * beyond[:, 0] + xv * beyond[:, 1], yu * beyond[:, 0] + yv * beyond[:, 1]]) - want
            det = xu * yv - xv * yu
            det = np.where(np.abs(det) < 1e-9, np.nan, det)
            uv = uv - np.nan_to_num(np.column_stack([(yv * miss[:, 0] - xv * miss[:, 1]) / det, (xu * miss[:, 1] - yu * miss[:, 0]) / det]))
        bad = (np.linalg.norm(miss, axis=1) > 0.5 * max(self.um)) | (np.abs(uv) > 1.5).any(axis=1)
        out = (uv + 1) / 2 * [self.full[0], self.full[1] - skip] + [0, skip]
        out[bad] = np.nan
        return out

    def place(self, roi) -> tuple[int, int, int, int]:
        """Where a region of the image lies on the corrected one."""
        got = self._places.get(tuple(roi))
        if got is None:
            x0, y0, w, h = roi
            t, one = np.linspace(0, 1, 33), np.ones(33)
            edge = np.vstack([np.column_stack(v) for v in ((x0 + t * w, y0 * one), (x0 + t * w, (y0 + h) * one), (x0 * one, y0 + t * h), ((x0 + w) * one, y0 + t * h))])
            at = self.to_corrected(edge)
            skip = self.box[2]
            low = np.maximum(np.floor(at.min(axis=0) + 0.01), [0, skip]).astype(int)
            high = np.minimum(np.ceil(at.max(axis=0) - 0.01), self.full).astype(int)
            got = self._places[tuple(roi)] = (*map(int, low), *map(int, np.maximum(high - low, 1)))
        return got

    def _map(self, roi) -> tuple:
        """For each pixel of the corrected image the first of the four pixels around its place, and their weights."""
        got = self._maps.get(tuple(roi))
        if got is None:
            x0, y0, w, h = roi
            left, top, wide, high = self.place(roi)
            gx, gy = (np.arange(0, n + self.STEP, self.STEP) for n in (wide, high))
            nodes = self.to_raw(np.stack(np.meshgrid(gx + left + 0.5, gy + top + 0.5), axis=-1).reshape(-1, 2)).reshape(len(gy), len(gx), 2)

            def between(n, count):  # weights of the nodes for each pixel
                at = np.arange(n) / self.STEP
                k = at.astype(int)
                m = np.zeros((n, count), np.float32)
                m[np.arange(n), k], m[np.arange(n), k + 1] = 1 - (at - k), at - k
                return m
            down, across = between(high, len(gy)), between(wide, len(gx)).T
            unknown = np.isnan(nodes[..., 0])
            x, y = (down @ np.where(unknown, 0, nodes[..., k] - c - 0.5).astype(np.float32) @ across for k, c in ((0, x0), (1, y0)))
            out = ~((x >= -0.5) & (x <= w - 0.5) & (y >= -0.5) & (y <= h - 0.5))
            if unknown.any():
                out |= down @ unknown.astype(np.float32) @ across > 1e-3
            x, y = np.clip(np.where(out, 0, x), 0, w - 1), np.clip(np.where(out, 0, y), 0, h - 1)
            i, j = np.minimum(x.astype(np.intp), w - 2), np.minimum(y.astype(np.intp), h - 2)
            got = j * w + i, x - i.astype(np.float32), y - j.astype(np.float32), out
            self._maps[tuple(roi)] = got
            while len(self._maps) > 4:
                self._maps.popitem(last=False)
        self._maps.move_to_end(tuple(roi))
        return got

    def image(self, frame: np.ndarray, roi) -> tuple[np.ndarray, tuple]:
        """(corrected image [line, pixel], its place()), 0 where nothing was scanned. frame: of the region roi, without the lines of the flyback."""
        if tuple(roi[2:]) != frame.shape[::-1] or min(frame.shape) < 2:
            raise ValueError("The image has another size than its region.")
        k, s, t, out = self._map(roi)
        a, w = frame.ravel(), frame.shape[1]
        top = a[k] * (1 - s) + a[k + 1] * s
        value = top + (a[k + w] * (1 - s) + a[k + w + 1] * s - top) * t
        value[out] = 0
        return np.rint(value).astype(frame.dtype) if np.issubdtype(frame.dtype, np.integer) else value.astype(frame.dtype), self.place(roi)

    def region(self, r, back: bool = False):
        """A ROI that was drawn on the corrected image, on the image as it was scanned; back: the other way. Its shape bends with the image, so it
        becomes a polygon. None: it lies outside."""
        from ..playback import Region
        if r.shape == "polygon":
            corners = np.asarray(r.corners, float)
        else:
            angle = np.linspace(0, 2 * np.pi, 24, endpoint=False)
            rx, ry = (r.radius, r.radius * r.aspect) if r.shape == "circle" else (r.width / 2, r.height / 2)
            if r.shape == "circle":
                corners = np.column_stack([r.x + rx * np.cos(angle), r.y + ry * np.sin(angle)])
            else:
                corners = np.array([(r.x + a * rx, r.y + b * ry) for a, b in ((-1, -1), (0, -1), (1, -1), (1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0))])
        corners = self.to_corrected(corners) if back else self.to_raw(corners)
        if not np.isfinite(corners).all():
            return None
        return Region.polygon(r.name, corners, r.layer)


@dataclass
class Distortion:
    """All measurements of one microscope, for images of this size. They hold for the settings of the scan in made_with."""
    EVERY = 2.0  # µm: between two focuses that are nearer the image does not change
    full: tuple
    skip: int  # lines of the flyback
    measured: list = field(default_factory=list)
    made_with: dict = field(default_factory=dict)

    def __post_init__(self):
        self.full = tuple(int(v) for v in self.full)
        self.measured = sorted(self.measured, key=lambda m: m.focus_um)
        self._known: OrderedDict = OrderedDict()
        if self.measured:
            self._frame()

    def _frame(self) -> None:
        """One size of the pixels for all focuses, so that nothing jumps from depth to depth: the smallest one with which all of each image is seen."""
        w, h = self.full
        self.order = max(m.order for m in self.measured)
        t = np.linspace(0, 1, 33)
        x, y = np.append(t, t) * w, self.skip + np.append(t, t) * (h - self.skip)
        end = np.repeat([0.0, 1.0], 33)
        edge = np.vstack([np.column_stack([x, self.skip + end * (h - self.skip)]), np.column_stack([end * w, y])])
        d = _design(_norm(edge, self.full, self.skip), self.order)
        um = np.vstack([(m.coef(self.order) @ d.T).T for m in self.measured])
        low, high = um.min(axis=0), um.max(axis=0)
        self.um = (float((high[0] - low[0]) / w), float((high[1] - low[1]) / (h - self.skip)))
        self.box = float(low[0]), float(low[1]), self.skip

    def at(self, focus_um: float) -> Correction:
        """For this focus. Beyond the outermost ones that were measured it is that of the nearest."""
        if not self.measured:
            raise ValueError("Nothing was measured yet.")
        key = self.EVERY * round(float(focus_um) / self.EVERY)
        if key not in self._known:
            depths = np.array([m.focus_um for m in self.measured])
            coefs = np.array([m.coef(self.order) for m in self.measured])
            k = int(np.clip(np.searchsorted(depths, key), 1, max(1, len(depths) - 1)))
            if len(depths) == 1:
                coef = coefs[0]
            else:
                part = float(np.clip((key - depths[k - 1]) / max(depths[k] - depths[k - 1], 1e-9), 0, 1))
                coef = coefs[k - 1] * (1 - part) + coefs[k] * part
            self._known[key] = Correction(coef, self.order, self.full, self.box, self.um)
            while len(self._known) > 32:
                self._known.popitem(last=False)
        self._known.move_to_end(key)
        return self._known[key]

    def with_one(self, new: Measured, near_um: float = 1.0) -> Distortion:
        """One more, in place of an older one for the same focus."""
        return replace(self, measured=[m for m in self.measured if abs(m.focus_um - new.focus_um) > near_um] + [new])

    def without(self, focus_um: float) -> Distortion:
        return replace(self, measured=[m for m in self.measured if m.focus_um != focus_um])

    def sized(self, full, skip: int) -> Distortion:
        """The same for images with other numbers of pixels and lines."""
        return self if (tuple(full), skip) == (self.full, self.skip) else replace(self, full=tuple(full), skip=skip)

    # ---- files
    def to_dict(self) -> dict:
        return {"full": list(self.full), "flyback_lines": self.skip, "made_with": self.made_with, "measured": [asdict(m) for m in self.measured]}

    @classmethod
    def from_dict(cls, d: dict) -> Distortion:
        return cls(tuple(d["full"]), int(d["flyback_lines"]), [Measured(**m) for m in d["measured"]], d.get("made_with") or {})

    def block(self) -> dict:
        """For the .ini of a recording: all that is needed to correct its images."""
        n = len(terms(self.order))
        return {"distortion_order": self.order, "distortion_terms": n, "distortion_focus_um": [float(m.focus_um) for m in self.measured],
                "distortion_x_um": [float(v) for m in self.measured for v in m.coef(self.order)[0]],
                "distortion_y_um": [float(v) for m in self.measured for v in m.coef(self.order)[1]],
                "distortion_error_um": [round(m.error_um, 3) for m in self.measured], "distortion_measured": ", ".join(m.time for m in self.measured),
                "distortion_corrected_um_per_px": [float(v) for v in self.um]}

    @classmethod
    def from_block(cls, block: dict, full, skip: int) -> Distortion | None:
        """block: the values as text, without the beginning of their names. None: this recording has none."""
        if not block.get("distortion_order"):
            return None
        order, n = int(float(block["distortion_order"])), int(float(block["distortion_terms"]))
        depths, x, y = (np.array([float(v) for v in str(block[f"distortion_{k}"]).split()]) for k in ("focus_um", "x_um", "y_um"))
        if n != len(terms(order)) or len(x) != len(y) or len(x) != n * len(depths):
            raise ValueError("The numbers for the correction of the distortion are not complete.")
        return cls(full, skip, [Measured(float(d), order, a.tolist(), b.tolist()) for d, a, b in zip(depths, x.reshape(-1, n), y.reshape(-1, n))])


# ------------------------------------------------------------------ simulated
def bend(uv: np.ndarray, degrees: float = 5.0) -> np.ndarray:
    """Where the beam goes that a mirror at 45° deflects, tilted by so many degrees at the edge of the field (u, v = 1) around its two axes. In units of
    half the field."""
    fast, slow = np.deg2rad(degrees) * uv[..., 0], np.deg2rad(degrees) * uv[..., 1]
    r = np.sqrt(0.5)
    # normal of the mirror, turned around the axis in its plane (0, r, r) and around x
    nx, nz0 = np.sin(fast), np.cos(fast)
    ny, nz = -r * nz0, r * nz0
    c, s = np.cos(slow), np.sin(slow)
    ny, nz = ny * c + nz * s, -ny * s + nz * c
    k = -2 * ny  # the beam comes along y
    x, y, z = k * nx, 1 + k * ny, k * nz
    a = 2 * np.deg2rad(degrees)
    return np.stack([x / z / (r * np.sin(a)), y / z / np.tan(a)], axis=-1)
