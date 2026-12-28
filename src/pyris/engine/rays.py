"""Ray diagram of a microscope: elements in space, the rays through them, and the image and pupil planes.

An element is a dict: kind (see KINDS), name, pos [x, y, z] in mm, dir [x, y, z], and the fields of its kind. x and y are the table, z is the
height. dir is where a source sends its light, where the front of an objective (the side of the sample) looks, and the normal of all others.

Two kinds of calculation, both with thin lenses. They are ideal, except those with spherical surfaces in trace(), which bend each ray at both
surfaces and so have their aberrations (one kind of glass, the same for all wavelengths):

- trace() follows rays in space from element to element, also where something is tilted or off the axis. It is what the drawing shows.
- Path unfolds the axis of one light source into a line and calculates along it (ray transfer matrices): planes, magnification, focus, aperture.

The slope of a ray at the sample stands for n·sin(angle). An objective of focal length f then has a pupil of radius f·NA, as real ones do
(sine condition), and is drawn with f in front of it, which is not its working distance.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field

import numpy as np

GRID = 25.0  # mm, the holes of an optical table
SOURCES = ("led", "laser", "sample")
FOLDS = ("mirror", "scanner", "dichroic")  # they keep their angle when they latch onto an axis
ENDS = ("camera", "detector", "sample")
FIELD_NUMBER = 25.0  # mm, of an objective: how wide a field it was made for, times its magnification
FAR = 400.0  # how far an axis is followed behind the last element
TOL = 1e-3

_SIZE = ("Diameter", "mm", 1, 200, 1)
_NM = ("Wavelength", "nm", 200, 2000, 0)
# kind: (name, {field: ((label, unit, lowest, highest, decimals), default)})
KINDS = {
    "led": ("LED", {"nm": (_NM, 470), "size": (("Size", "mm", 0.01, 50, 2), 2)}),
    "laser": ("Laser", {"nm": (_NM, 488), "size": (("Beam diameter", "mm", 0.05, 50, 2), 2)}),
    "sample": ("Sample", {"nm": (("Emission", "nm", 200, 2000, 0), 525), "size": (("Field", "mm", 0.001, 50, 3), 1)}),
    "lens": ("Lens", {"f": (("Focal length", "mm", -5000, 5000, 1), 100), "size": (_SIZE, 30)}),
    "objective": ("Objective", {"mag": (("Magnification", "×", 0.5, 200, 1), 10), "na": (("NA", "", 0.01, 1.7, 2), 0.5),
                                "tube": (("Made for tube lens", "mm", 50, 500, 1), 200),
                                "index": (("Immersion index", "", 1, 1.6, 2), 1.33)}),
    "iris": ("Iris", {"size": (("Opening", "mm", 0.005, 100, 3), 10)}),
    "mirror": ("Mirror", {"size": (_SIZE, 40)}),
    "scanner": ("Scan mirror", {"size": (_SIZE, 15), "scan": (("Scan angle of the light, ±", "°", 0, 30, 1), 5)}),
    "dichroic": ("Dichroic", {"size": (_SIZE, 40), "edge": (("Reflects below", "nm", 200, 2000, 0), 500)}),
    "filter": ("Filter", {"size": (_SIZE, 25), "low": (("Passes from", "nm", 200, 2000, 0), 500),
                          "high": (("Passes to", "nm", 200, 2000, 0), 550)}),
    "camera": ("Camera", {"size": (("Sensor width", "mm", 0.5, 60, 2), 13.3), "pixel": (("Pixel", "µm", 0.5, 50, 2), 6.5)}),
    "detector": ("Detector", {"size": (_SIZE, 10)}),
}

GLASS = 1.517  # refractive index of N-BK7
CHOICES = {"lens": {  # kind: {field: (label, {value: name}, tip)}; the first value is the usual one
    "shape": ("Shape", {"bi": "Bi", "plano": "Plano"}, "Convex, or concave with a negative focal length. The curved side of a plano lens looks along its angle"),
    "surface": ("Surface", {"aspherical": "Aspherical", "spherical": "Spherical"},
                "Aspherical: an ideal lens, as a well corrected achromat nearly is. Spherical: N-BK7 glass with its spherical aberration")}}


# ---------------------------------------------------------------------------- elements
def unit(v) -> np.ndarray:
    v = np.asarray(v, float)
    return v / np.linalg.norm(v)


def new(kind: str, pos=(0, 0, 0), towards=(1, 0, 0), name: str = "", **fields) -> dict:
    title, own = KINDS[kind]
    e = {"kind": kind, "name": name or title, "pos": [round(float(v), 4) for v in pos], "dir": [round(float(v), 6) for v in unit(towards)]}
    e |= {k: float(fields.get(k, default)) for k, (_, default) in own.items()}
    for k, (_, names, _) in CHOICES.get(kind, {}).items():
        e[k] = fields.get(k) if fields.get(k) in names else next(iter(names))
    return e


def scan_head(elements: list[dict], pos, light=(0, 1, 0), apart: float = 12.0) -> list[dict]:
    """An XY galvo head for light that comes this way: two scan mirrors, one after the other, that belong together (the same `group`). pos: of the
    first one. The light leaves at a right angle to the way it came and to the way between the mirrors, so that they scan x and y."""
    light = unit(light)
    between = np.array((0.0, 0.0, 1.0) if abs(light[2]) < 0.7 else (0.0, 1.0, 0.0))
    between = unit(between - (between @ light) * light)
    out = np.cross(light, between)
    out *= 1 if (out[0], out[1]) > (0, 0) else -1  # to the right, if it can
    first = new("scanner", pos, between - light, free_name(elements, "scanner", "X galvo"), size=10)
    second = new("scanner", np.array(pos, float) + apart * between, out - between, free_name(elements, "scanner", "Y galvo"), size=10)
    return _one_group(elements, first, second)


def beam_expander(elements: list[dict], pos, light=(1, 0, 0), condenses: bool = False) -> list[dict]:
    """A Galilean telescope for a parallel beam: two lenses that belong together, three times wider or narrower. pos: of the first one."""
    light = unit(light)
    focal = (75, -25) if condenses else (-25, 75)
    name = "Condenser" if condenses else "Expander"
    ends = [new("lens", np.array(pos, float) + way * light, light, free_name(elements, "lens", f"{name} {where}"), f=f, size=12 if f < 0 else 25)
            for f, way, where in zip(focal, (0, sum(focal)), ("in", "out"))]
    return _one_group(elements, *ends)


ASSEMBLIES = {  # several elements that are added at once and belong together: (name, function, usual direction of the light)
    "head": ("XY scan head", scan_head, (0, 1, 0)),
    "expander": ("Beam expander", beam_expander, None),
    "condenser": ("Beam condenser", lambda *a: beam_expander(*a, condenses=True), None)}


def _one_group(elements, *own):
    group = 1 + max((e.get("group", 0) for e in elements), default=0)
    return [{**e, "group": group} for e in own]


def together(elements: list[dict], i: int) -> list[int]:
    """The elements that move with this one, itself included: both mirrors of a scan head, both lenses of a beam expander."""
    group = elements[i].get("group")
    return [k for k, e in enumerate(elements) if k == i or (group and e.get("group") == group)]


def move(elements: list[dict], i: int, pos, about=(0, 0, 1), angle: float = 0.0) -> None:
    """The element goes to pos and is turned by angle around a direction; what belongs to it moves with it as one piece."""
    here, about = np.array(elements[i]["pos"], float), unit(about)

    def turned(v):
        return v * math.cos(angle) + np.cross(about, v) * math.sin(angle) + about * (about @ v) * (1 - math.cos(angle))
    for k in together(elements, i):
        e = elements[k]
        e["pos"] = [round(float(v), 4) for v in np.asarray(pos, float) + turned(np.array(e["pos"]) - here)]
        e["dir"] = [round(float(v), 6) for v in turned(np.array(e["dir"], float))]


def turn_to(elements: list[dict], i: int, pos, towards) -> None:
    """As move(), so that it looks into a direction."""
    was, towards = unit(elements[i]["dir"]), unit(towards)
    about = np.cross(was, towards)
    if np.linalg.norm(about) < 1e-6:
        about = across(was)[0]
    move(elements, i, pos, about, math.acos(float(np.clip(was @ towards, -1, 1))))


def passes(e: dict, nm: float) -> bool:
    """Whether a filter or dichroic lets this wavelength through."""
    if e.get("bands"):
        return any(low <= nm <= high for low, high in e["bands"])
    return e["low"] <= nm <= e["high"] if e["kind"] == "filter" else nm >= e["edge"]


def set_bands(e: dict, bands: list) -> None:
    """[[from, to]] in nm that a filter or dichroic lets through. One band of a filter, or all above the edge of a dichroic, go into its fields; else
    it gets `bands`."""
    top = KINDS["filter"][1]["high"][0][3]
    e.pop("bands", None)
    if not bands:
        return
    if e["kind"] == "filter":
        e["low"], e["high"] = map(float, bands[0])
    else:
        e["edge"] = float(bands[0][0])
    if len(bands) > 1 or (e["kind"] == "dichroic" and bands[0][1] < top):
        e["bands"] = [[float(low), float(high)] for low, high in bands]


def _extras(saved: dict, e: dict) -> dict:
    """What an element may have besides the fields of its kind."""
    out = {}
    if int(saved.get("group") or 0) > 0:
        out["group"] = int(saved["group"])
    if e["kind"] in ("filter", "dichroic") and isinstance(saved.get("bands"), list):
        bands = [[float(low), float(high)] for low, high in saved["bands"]]
        if bands and np.isfinite(bands).all():
            out["bands"] = bands
    if e["kind"] == "laser" and saved.get("photons") in (1, 3):
        out["photons"] = saved["photons"]
        if saved["photons"] == 1:
            out["pinhole"] = bool(saved.get("pinhole"))
    if isinstance(saved.get("assumed"), list):
        out["assumed"] = [k for k in ("pos", *KINDS[e["kind"]][1]) if k in saved["assumed"]]
    return out


def read(saved) -> list[dict]:
    """The elements of a file. What cannot be understood is left out; numbers out of range go to the nearest one that is allowed."""
    out = []
    for e in saved if isinstance(saved, list) else []:
        try:
            pos, towards = np.array(e["pos"], float), np.array(e["dir"], float)
            if pos.shape != (3,) or towards.shape != (3,) or not np.isfinite([pos, towards]).all() or not np.linalg.norm(towards):
                continue
            own = KINDS[e["kind"]][1]
            fields = {k: min(max(float(e.get(k, default)), lo), hi) for k, ((_, _, lo, hi, _), default) in own.items()}
            if not np.isfinite(list(fields.values())).all():
                continue
            fields |= {k: e.get(k) for k in CHOICES.get(e["kind"], {})}
            own = new(e["kind"], pos, towards, str(e.get("name") or ""), **fields)
            out.append({**own, **_extras(e, own)})
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return out


def free_name(elements: list[dict], kind: str, title: str = "") -> str:
    title, names = title or KINDS[kind][0], {e["name"] for e in elements}
    return next(n for n in (title if i == 1 else f"{title} {i}" for i in range(1, len(names) + 2)) if n not in names)


def focal_length(e: dict) -> float:
    """0 for what does not focus."""
    if e["kind"] == "objective":
        return e["tube"] / e["mag"]
    return e["f"] if e["kind"] == "lens" else 0.0


def radii(e: dict) -> tuple[float, float]:
    """(where light gets through or in, the outer edge of the mount)."""
    if e["kind"] == "objective":
        r = focal_length(e) * e["na"] + FIELD_NUMBER / e["mag"] / 2
    elif e["kind"] == "camera":
        r = e["size"] / math.sqrt(2)  # the corner of the sensor
    elif e["kind"] == "sample":
        r = max(e["size"] / 2, 10.0)
    else:
        r = e["size"] / 2
    return r, (max(1.5 * r, 12.5) if e["kind"] == "iris" else 1.1 * r + 1)


def edited(elements: list[dict], i: int, key: str, value) -> None:
    """One field gets a new value. An objective in focus on a sample stays in focus on it when its focal length changes,
    and the lenses of a beam expander stay as far apart as it takes for a parallel beam."""
    e = elements[i]
    if key in (e.get("assumed") or ()):
        e["assumed"] = [k for k in e["assumed"] if k != key]
    before = focal_length(e)
    e[key] = value
    f = focal_length(e)
    if e["kind"] == "lens" and f != before:
        first, *others = (elements[k] for k in together(elements, i))
        for o in others:  # the first one stays where it is
            way = np.array(o["pos"], float) - first["pos"]
            new_way = first["f"] + o["f"]
            if abs(np.linalg.norm(way) - (new_way + before - f)) < 0.05 and new_way > 0:
                o["pos"] = [round(float(v), 4) for v in np.array(first["pos"]) + new_way * unit(way)]
    if e["kind"] != "objective" or f == before:
        return
    pos, front = np.array(e["pos"]), np.array(e["dir"])
    if any(s["kind"] == "sample" and np.linalg.norm(pos + before * front - s["pos"]) < 0.05 for s in elements):
        e["pos"] = [round(float(v), 4) for v in pos + (before - f) * front]


# ---------------------------------------------------------------------------- rays in space
@dataclass
class Rays:
    points: np.ndarray  # [corner, ray, xyz]; a ray that has ended stays at its last point
    end: np.ndarray  # element that each ray ended at, -1 if it left
    arrived: np.ndarray  # it ended in a camera, detector or sample, not at a mount or a filter
    drawn: np.ndarray  # the same with the place where rays enter spherical lenses, which leave them at another height
    hits: list = field(default_factory=list)  # of the first ray: (element, point, direction before, direction after)


def trace(elements: list[dict], start, towards, nm: float, tilt=0.0, beyond: float = 100.0, steps: int = 40, only: int | None = None) -> Rays:
    """start, towards: [ray, xyz]. tilt: -1 to 1, where in their range the scan mirrors stand (one number for each ray). only: the one scan mirror
    that moves, None: all of them."""
    p, d = np.atleast_2d(np.array(start, float)), np.atleast_2d(np.array(towards, float))
    n_rays = len(p)
    tilt = np.broadcast_to(np.asarray(tilt, float), n_rays)
    points, drawn, hits = [p.copy()], [p.copy()], []
    alive, end, arrived = np.ones(n_rays, bool), np.full(n_rays, -1), np.zeros(n_rays, bool)
    here = [(j, e, np.array(e["pos"], float), np.array(e["dir"], float), *radii(e)) for j, e in enumerate(elements) if e["kind"] not in ("led", "laser")]
    for _ in range(steps):
        if not alive.any():
            break
        first, which = np.full(n_rays, np.inf), np.full(n_rays, -1)
        for k, (_, _, c, n, _, outer) in enumerate(here):
            with np.errstate(divide="ignore", invalid="ignore"):
                t = ((c - p) @ n) / (d @ n)
                off = np.linalg.norm(p + t[:, None] * d - c, axis=1)
            near = alive & np.isfinite(t) & (t * np.linalg.norm(d, axis=1) > TOL) & (off <= outer) & (t < first)
            first[near], which[near] = t[near], k
        away = alive & (which < 0)
        p[away] += beyond * d[away] / np.linalg.norm(d[away], axis=1)[:, None]
        alive &= ~away
        before = d.copy()
        p[alive] += first[alive, None] * d[alive]
        drawn.append(p.copy())
        for k in np.unique(which[alive]):
            j, e, c, n, clear, _ = here[k]
            m = np.flatnonzero(alive & (which == k))
            stopped = np.linalg.norm(p[m] - c, axis=1) > clear
            kind = e["kind"]
            if kind == "filter" and not passes(e, nm):
                stopped[:] = True
            elif kind in ENDS:
                arrived[m[~stopped]] = True
                stopped[:] = True
            elif kind in ("lens", "objective"):
                ahead = n * np.sign(d[m] @ n)[:, None]
                slope = d[m] / np.sum(d[m] * ahead, axis=1)[:, None] - ahead
                after = slope - (p[m] - c) / focal_length(e)
                if kind == "objective":
                    from_sample = d[m] @ n < 0
                    stopped |= np.linalg.norm(np.where(from_sample[:, None], slope, after), axis=1) > e["na"] * (1 + 1e-9)
                if e.get("surface") == "spherical":
                    ends_up, after, fails = _through_glass(p[m] - c, slope, ahead, e, d[m] @ n < 0)
                    p[m] = np.where(fails[:, None], p[m], c + ends_up)
                    after = np.where(fails[:, None], 0, after)
                    stopped |= fails
                d[m] = ahead + after
            elif kind in ("mirror", "scanner") or (kind == "dichroic" and not passes(e, nm)):
                turned = d[m] - 2 * (d[m] @ n)[:, None] * n
                if kind == "scanner" and only in (None, j):
                    turned = _swing(turned, d[m], n, np.radians(e["scan"]) * tilt[m])
                d[m] = turned
            end[m[stopped]] = j
            alive[m[stopped]] = False
            if m[0] == 0:
                hits.append((j, p[0].copy(), before[0], d[0].copy()))
        points.append(p.copy())
        if not np.array_equal(p, drawn[-1]):
            drawn.append(p.copy())
    return Rays(np.array(points), end, arrived, np.array(drawn), hits)


def _through_glass(r, slope, ahead, e, curved_first):
    """A lens with two spherical surfaces and no thickness in its middle: (point in its plane, slope, no way through) of rays that meet its plane
    at r. Snell's law at both surfaces, with the way between them."""
    f, both = e["f"], e["shape"] == "bi"
    one = 1 / ((GLASS - 1) * f)  # curvature that does it alone
    c1 = np.where(curved_first, one, 0.0) if not both else np.full(len(r), one / 2)
    d = (ahead + slope) / np.sqrt(1 + np.sum(slope ** 2, axis=1))[:, None]
    fails = np.zeros(len(r), bool)
    for c, n0, n1 in ((c1, 1.0, GLASS), (c1 - one, GLASS, 1.0)):
        g = np.sum(d * ahead, axis=1) - c * np.sum(d * r, axis=1)
        inside = g ** 2 - c ** 2 * np.sum(r * r, axis=1)
        cos0 = np.sqrt(np.maximum(inside, 0))
        bent = 1 - (n0 / n1) ** 2 * (1 - cos0 ** 2)
        fails |= (inside <= 0) | (bent <= 0)  # no glass at this height, or total reflection
        way = c * np.sum(r * r, axis=1) / np.where(fails, 1, g + cos0)
        point = r + way[:, None] * d
        normal = ahead - c[:, None] * point
        d = (n0 / n1) * d + (np.sqrt(np.maximum(bent, 0)) - n0 / n1 * cos0)[:, None] * normal
        along = np.sum(d * ahead, axis=1)
        fails |= along < 1e-3
        along = np.where(fails, 1, along)
        r = point - (np.sum(point * ahead, axis=1) / along)[:, None] * d  # back to the plane of the lens
    return r, d / along[:, None] - ahead, fails


def _swing(d, incoming, n, angle):
    """Turned by angle in the plane of the light that comes and goes, as by a galvo."""
    about = np.cross(incoming, n)
    size = np.linalg.norm(about, axis=1)
    about[size < 1e-6] = across(n)[0]  # hit straight on: any direction is as good
    about /= np.linalg.norm(about, axis=1)[:, None]
    angle = np.asarray(angle)[:, None]
    return d * np.cos(angle) + np.cross(about, d) * np.sin(angle) + about * np.sum(about * d, axis=1)[:, None] * (1 - np.cos(angle))


def across(axis, seen_from=None) -> tuple[np.ndarray, np.ndarray]:
    """Two directions across an axis; the first one lies in the plane of the drawing seen from there, if that is possible."""
    axis = unit(axis)
    for v in ([seen_from] if seen_from is not None else []) + [(0, 1, 0), (0, 0, 1)]:
        first = np.cross(np.asarray(v, float), axis)
        if np.linalg.norm(first) > 1e-3:
            first = unit(first)
            return first, np.cross(axis, first)
    raise ValueError("no direction")


# ---------------------------------------------------------------------------- along the axis of a source
@dataclass
class Plane:
    kind: str  # "image" (sharp together with the sample) or "pupil" (sharp together with the pupil of the objective)
    point: np.ndarray
    axis: np.ndarray
    mag: float  # size there, relative to the sample or to the pupil
    of: str  # what is seen there, if it is not the sample or the pupil


class Path:
    """The light of one source, followed along its axis and unfolded into a line; s is the way from the source in mm."""

    def __init__(self, elements: list[dict], i: int, beyond: float = 100.0):
        self.elements, self.i, self.source = elements, i, elements[i]
        self.laser = self.source["kind"] == "laser"
        rays = trace(elements, self.source["pos"], self.source["dir"], self.source["nm"], beyond=beyond)
        self.corners = rays.points[:, 0]
        self.ways = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(self.corners, axis=0), axis=1))])
        self.length = float(self.ways[-1])
        self.end = int(rays.end[0])
        self.arrived = bool(rays.arrived[0])
        self.hits = rays.hits
        self.stations = []  # (s, element, sample is before it) of what the light goes through
        for (j, point, before, _after), s in zip(rays.hits, self.ways[1:]):
            if j != self.end:
                self.stations.append((float(s), j, bool(before @ np.array(elements[j]["dir"]) < 0)))
        self._limits()

    def at(self, s: float) -> tuple[np.ndarray, np.ndarray]:
        """(point, direction of the light) after the way s."""
        k = int(np.clip(np.searchsorted(self.ways, s, side="left"), 1, len(self.ways) - 1))
        a, b = self.corners[k - 1], self.corners[k]
        axis = unit(b - a)
        return a + (s - self.ways[k - 1]) * axis, axis

    # ---- one ray along the line: height y and slope u from the plane s0 on
    def _run(self, s0, y, u, forward=True, scan=None):
        """[(from, to, height, slope)] with the height at `from`; backwards, from > to. scan: the scan mirror that
        stands at the end of its range."""
        out, here = [], s0
        for s, j, _ in self.stations if forward else reversed(self.stations):
            if (s - s0 if forward else s0 - s) <= TOL:
                continue
            out.append((here, s, y, u))
            y += u * (s - here)
            e, f = self.elements[j], focal_length(self.elements[j])
            if f:
                u += (-1 if forward else 1) * y / f
            if j == scan:
                u += (1 if forward else -1) * math.tan(math.radians(e["scan"]))
            here = s
        out.append((here, self.length if forward else 0.0, y, u))
        return out

    def _sharp(self, s0, y=0.0, u=1.0):
        """[(s, size there relative to s0)] of the planes where s0 is sharp again (with y=1, u=0: where a parallel beam has its focus)."""
        out = []
        for forward in (True, False):
            for (a, b, h, k), (_, _, h1, k1) in zip(self._run(s0, y, u, forward), self._run(s0, 1.0, 0.0, forward)):
                if abs(k) < 1e-9 or (abs(a - s0) <= TOL and y == 0):
                    continue
                s = a - h / k
                if min(a, b) - TOL <= s <= max(a, b) + TOL and -TOL <= s <= self.length + TOL and not any(abs(s - o) < 0.01 for o, _ in out):
                    out.append((s, abs(h1 + k1 * (s - a))))
        return out

    # ---- aperture
    def _own(self, y, u, scan=None):
        """Height at each station and slope on the sample's side of each objective, of a ray that starts with y and u at the source."""
        heights = []
        segments = self._run(0.0, y, u, scan=scan)
        for k, (s, j, sample_before) in enumerate(self.stations):
            a, _, h, slope = segments[k]
            heights.append((j, h + slope * (s - a), slope if sample_before else segments[k + 1][3]))
        a, b, h, slope = segments[-1]
        return heights, h + slope * (b - a), slope

    def _limits(self):
        """What lets the light from the middle of the source through, and what from its edge."""
        self.half = self.source["size"] / 2
        self.cone = self._own(1.0, 0.0) if self.laser else self._own(0.0, 1.0)
        self.scanners = [j for _, j, _ in self.stations if self.elements[j]["kind"] == "scanner" and self.elements[j]["scan"] > 0]
        self.edge = self._own(0.0 if self.laser else self.half, 0.0)
        rows = []
        for (j, a, slope), (_, c, slope_c) in zip(self.cone[0], self.edge[0]):
            e = self.elements[j]
            rows.append((a, c, radii(e)[0] * (abs(self._incidence(j)) if e["kind"] in FOLDS else 1), j))
            if e["kind"] == "objective":
                rows.append((slope, slope_c, e["na"], j))
        if self.arrived and self.elements[self.end]["kind"] == "detector":
            rows.append((self.cone[1], self.edge[1], self.elements[self.end]["size"] / 2, self.end))
        opening = [(r / abs(a), j) for a, _, r, j in rows if abs(a) > 1e-9]
        if self.laser:
            opening.append((self.half, self.i))
        self.opening, self.limited_by = min(opening) if opening else (0.1, None)  # in the unit of cone: slope, or mm for a laser
        spans = [sorted(((-r - c) / a, (r - c) / a)) for a, c, r, _ in rows if abs(a) > 1e-9]
        self.span = max((s[0] for s in spans), default=-0.1), min((s[1] for s in spans), default=0.1)

    def _incidence(self, j):
        for k, (s, other, _) in enumerate(self.stations):
            if other == j:
                return float(self.at(s)[1] @ np.array(self.elements[j]["dir"]))
        return 1.0

    # ---- planes
    def _objective(self):
        """(s, element, sample is before it) of the first objective on the way."""
        return next((st for st in self.stations if self.elements[st[1]]["kind"] == "objective"), None)

    def _sample(self):
        if self.source["kind"] == "sample":
            return 0.0
        return self.length if self.arrived and self.elements[self.end]["kind"] == "sample" else None

    def pupil(self):
        """Where the pupil of the objective is: its focus on the side away from the sample."""
        o = self._objective()
        return None if o is None else o[0] + (1 if o[2] else -1) * focal_length(self.elements[o[1]])

    def planes(self) -> list[Plane]:
        out = []

        def add(kind, s, mag, of=""):
            point, axis = self.at(min(max(s, 0.0), self.length))
            out.append(Plane(kind, point, axis, mag, of))
        sample = self._sample()
        if sample is not None:
            for s, mag in self._sharp(sample):
                add("image", s, mag)
        elif self.laser:
            for s, _ in self._sharp(0.0, 1.0, 0.0):
                add("image", s, 0.0, "focus")
        else:
            for s, mag in self._sharp(0.0):
                add("image", s, mag, self.source["name"])
        pupil, name = self.pupil(), ""
        if pupil is None and self.limited_by not in (None, self.i, self.end):  # without an objective: of what limits the light
            pupil = next(s for s, j, _ in self.stations if j == self.limited_by)
            name = self.elements[self.limited_by]["name"]
        if pupil is not None:
            if -TOL <= pupil <= self.length + TOL:
                add("pupil", pupil, 1.0, name)
            for s, mag in self._sharp(pupil):
                add("pupil", s, mag, name)
        return out

    # ---- the rays that are drawn
    def fans(self, seen_from, rays: int = 7) -> list[tuple[int, np.ndarray]]:
        """[(-1, 0 or 1: one edge, the middle, the other edge; points [corner, ray, xyz])] in the plane seen from there."""
        start, towards = np.array(self.source["pos"], float), np.array(self.source["dir"], float)
        # across the first part of the way that is not seen from its end: a mirror passes this direction on
        ways = [b - a for a, b in zip(self.corners, self.corners[1:]) if np.linalg.norm(b - a) > TOL]
        seen = next((w for w in ways if np.linalg.norm(np.cross(unit(w), seen_from)) > 0.1), towards)
        side, _ = across(seen, seen_from)
        side = unit(side - (side @ towards) * towards) if abs(side @ towards) < 0.9 else across(towards)[0]
        out = self._fans_across(side, start, towards, rays)
        if np.linalg.matrix_rank([unit(w) for w in ways], tol=1e-3) > 2:  # it leaves the plane, as in an XY head: the other direction is seen, too
            out = self._fans_across(np.cross(towards, side), start, towards, rays) + out
        return out

    def _fans_across(self, side, start, towards, rays):
        out = []
        for part in (-1, 1, 0) if self.scanners or not self.laser else (0,):
            if self.laser:
                at = np.linspace(-self.half, self.half, rays)
                r = trace(self.elements, start + at[:, None] * side, np.tile(towards, (rays, 1)), self.source["nm"], part)
            else:
                lo, hi = -self.opening, self.opening
                if part and self.span[0] < self.span[1]:
                    lo, hi = min(lo, *(part * v for v in self.span)), max(hi, *(part * v for v in self.span))
                at = np.linspace(lo, hi, rays) * (1 - 1e-6)
                r = trace(self.elements, np.tile(start + part * self.half * side, (rays, 1)), towards + at[:, None] * side, self.source["nm"])
            out.append((part, r.drawn))
        return out

    def at_the_edge(self) -> float | None:
        """Light that arrives from the edge of the field, relative to its middle. Counted with rays in space."""
        if self.laser or not self.arrived:
            return None
        towards = np.array(self.source["dir"], float)
        a, b = across(towards)
        widest = 1.05 * max(self.opening, *(abs(v) for v in self.span)) if self.span[0] < self.span[1] else 1.05 * self.opening
        g = np.linspace(-widest, widest, 41)
        u, v = (x.ravel() for x in np.meshgrid(g, g))
        d = towards + u[:, None] * a + v[:, None] * b
        count = []
        for off in (0 * a, self.half * a, self.half * b, -self.half * a, -self.half * b):
            r = trace(self.elements, np.tile(np.array(self.source["pos"]) + off, (len(d), 1)), d, self.source["nm"])
            count.append(int((r.arrived & (r.end == self.end)).sum()))
        return min(count[1:]) / count[0] if count[0] else None

    def point_size(self) -> float | None:
        """How wide a point (or the focus of a laser) becomes at the end in µm, by the aberrations of spherical lenses and by defocus: twice the
        standard deviation of rays that fill the opening evenly. None without spherical lenses."""
        if not self.arrived or not any(self.elements[j].get("surface") == "spherical" for _, j, _ in self.stations):
            return None
        towards = np.array(self.source["dir"], float)
        a, b = across(towards)
        g = np.linspace(-1, 1, 41)
        u, v = (x.ravel() for x in np.meshgrid(g, g))
        inside = u ** 2 + v ** 2 <= 1
        off = self.opening * (u[inside, None] * a + v[inside, None] * b)
        start = np.tile(np.array(self.source["pos"], float), (len(off), 1))
        r = trace(self.elements, start + off if self.laser else start, np.tile(towards, (len(off), 1)) + (0 if self.laser else off), self.source["nm"])
        ends = r.points[-1][r.arrived & (r.end == self.end)]
        return 2000 * float(np.sqrt(np.mean(np.sum((ends - ends.mean(axis=0)) ** 2, axis=1)))) if len(ends) else None

    # ---- in words
    def report(self) -> list[tuple[str, str]]:
        """(status or "", text) for each thing to know about this light."""
        names = [e["name"] for e in self.elements]
        rows = []
        for _, j, _ in self.stations:
            e = self.elements[j]
            if e.get("surface") == "spherical" and (radius := (GLASS - 1) * abs(e["f"]) * (2 if e["shape"] == "bi" else 1)) < e["size"] / 2:
                rows.append(("warning", f"{names[j]} cannot be {_mm(e['size'])} wide: its surface has a radius of {_mm(radius)}"))
        for (s, j, _), (_, point, *_rest) in zip(self.stations, self.hits):
            off = float(np.linalg.norm(point - np.array(self.elements[j]["pos"])))
            if off > 0.1 and self.elements[j]["kind"] in ("lens", "objective", "iris"):
                rows.append(("warning", f"{names[j]} is {_mm(off)} off the axis"))
        if self.end < 0:
            return [*rows, ("idle", "Meets nothing that takes it" if not self.stations else f"Leaves after {names[self.stations[-1][1]]}")]
        if not self.arrived:
            e = self.elements[self.end]
            return [*rows, ("warning", f"{e['name']} stops {self.source['nm']:.0f} nm" if e["kind"] == "filter" else f"Stops at the edge of {e['name']}")]
        kind = self.elements[self.end]["kind"]
        if self.source["kind"] == "sample" and kind in ("camera", "detector"):
            rows += self._detection(kind)
        elif kind == "sample":
            rows += self._laser_light() if self.laser else self._led_light()
        return rows or [("idle", f"Reaches {names[self.end]}")]

    def _limit_words(self):
        return "" if self.limited_by is None else f", limited by {self.elements[self.limited_by]['name']}"

    def _detection(self, kind):
        rows, na = [], self.opening
        o = self._objective()
        resolved = 0.61 * self.source["nm"] / na / 1000  # µm at the sample
        if kind == "camera":
            cam = self.elements[self.end]
            a, _, h, k = self._run(0.0, 0.0, 1.0)[-1]
            parallel = abs(k) < 1e-9
            image = math.inf if parallel else a - h / k
            _, _, h1, k1 = self._run(0.0, 1.0, 0.0)[-1]
            mag = abs(h1 + k1 * ((self.length if parallel or image < a else image) - a))
            blur = 2 * abs(self.cone[1]) * na * 1000 / mag if mag > 1e-9 else math.inf
            pixel = cam["pixel"] / mag if mag > 1e-9 else math.inf
            if parallel or image < a:
                rows.append(("warning", f"No image: the light at {cam['name']} does not come together"))
            else:
                rows.append(("", f"{mag:.3g}× · {_mm(cam['size'] / mag)} in view · {pixel:.2g} µm per pixel"))
                real = self.point_size()
                if blur <= max(pixel, 2 * resolved) and real is not None and real / mag > max(pixel, 2 * resolved):
                    rows.append(("warning", f"In focus, but spherical lenses make a point {_um(real / mag)} wide at the sample"))
                elif blur <= max(pixel, 2 * resolved):
                    rows.append(("ok", "In focus"))
                else:
                    way = "too close" if image > self.length else "too far"
                    rows.append(("warning", f"{cam['name']} is {_mm(abs(image - self.length))} {way}: a point is {_um(blur)} wide at the sample"))
        elif o is not None:
            rows.append(("", f"Takes {100 * min(1.0, na / self.elements[o[1]]['na']) ** 2:.0f} % of the light that the objective collects"))
        rows.append(("", f"NA {na:.2f}{self._limit_words()}" + (f" · resolves {resolved:.2g} µm" if kind == "camera" else "")))
        edge = self.at_the_edge()
        if edge is not None:
            rows.append(("warning" if edge < 0.5 else "", f"Edge of the field: {100 * edge:.0f} % of the light of the middle"))
        return rows

    def _led_light(self):
        a, c = self.cone[1], self.edge[1]
        lo, hi = self.span if self.span[0] < self.span[1] else (-self.opening, self.opening)  # from the edge of the LED
        point, picture = 2 * abs(a) * self.opening, abs(a * (lo + hi) + 2 * c)
        lit = 2 * max(point / 2, abs(a * lo + c), abs(a * hi + c))
        rows = [("", f"Lights {_mm(lit)} of the sample{self._limit_words()}")]
        if point < picture:
            rows.append(("warning", "The LED itself is imaged onto the sample: not even"))
        elif point > 5 * picture:
            rows.append(("ok", "Even light (Köhler): the LED is far out of focus at the sample"))
        return rows

    def _laser_light(self):
        rows, o, nm = [], self._objective(), self.source["nm"]
        spot = 2 * abs(self.cone[1]) * self.opening * 1000  # µm, geometry alone
        if o is not None:
            e = self.elements[o[1]]
            slope = abs(next(u for j, _, u in self.cone[0] if j == o[1]))
            fill = slope * self.half / e["na"]
            rows.append(("warning" if fill > 1.05 else "", f"Beam is {_mm(2 * fill * e['na'] * focal_length(e))} wide at the pupil and fills {100 * fill:.0f} % of it" + (", the rest is lost" if fill > 1.05 else "")))
            na = min(slope * self.opening, e["index"] * 0.999)
            if na > 1e-6:
                photons = self.source.get("photons", 2)
                wide, deep = two_photon_focus(nm, na, e["index"], photons) if nm >= 680 or photons == 1 else (0.51 * nm / na / 1000, 0.0)
                how = {1: "one-photon, with a pinhole of about 1 Airy unit", 2: "two-photon", 3: "three-photon"}[photons]
                if photons == 1 and not self.source.get("pinhole"):
                    deep = 0.0
                    rows.append(("", "Without a pinhole: light from all depths is collected, no optical sections"))
                real = self.point_size()
                if spot <= 2 * wide and real is not None and real > 2 * wide:
                    rows.append(("warning", f"In focus, but spherical lenses make it {_um(real)} wide instead of {wide:.2g} µm"))
                elif spot <= 2 * wide:
                    rows.append(("ok", f"In focus, about {wide:.2g} µm wide" + (f" and {deep:.2g} µm deep ({how})" if deep else "")))
                else:
                    rows.append(("", f"Not in focus: lights {_um(spot)} of the sample"))
        else:
            rows.append(("", f"Lights {_um(spot)} of the sample"))
        return rows + (self._scan(o) if self.scanners else [])

    def _scan(self, o):
        """How far the scan mirrors move the light on the sample, and on the pupil. In space: two of them may scan across each other."""
        moves = []
        for j in self.scanners:
            r = trace(self.elements, self.source["pos"], self.source["dir"], self.source["nm"], 1.0, only=j)
            if not r.arrived[0] or r.end[0] != self.end:
                return [("warning", f"At the end of its range {self.elements[j]['name']} sends the light past the sample")]
            moves.append(r.points[-1, 0] - self.corners[-1])
        way = unit(max(moves, key=np.linalg.norm)) if max(map(np.linalg.norm, moves)) > 1e-9 else np.array((1.0, 0, 0))
        along = 2 * sum(abs(m @ way) for m in moves)
        beside = 2 * sum(np.linalg.norm(m - (m @ way) * way) for m in moves)
        rows = [("", f"Scans {_mm(along)} of the sample" if beside < 0.01 * along else f"Scans {along:.3g} × {_mm(beside)} of the sample")]
        if o is None:
            return rows
        pupil, e = self.pupil(), self.elements[o[1]]
        walks = []
        for j in self.scanners:
            a, _, h, k = next(seg for seg in reversed(self._run(0.0, 0.0, 0.0, scan=j)) if seg[0] <= pupil or seg[0] == 0)
            walks.append((abs(h + k * (pupil - a)), j))
        walk, j = max(walks)
        if len(walks) == 2 and self.elements[j].get("group") and walk - min(walks)[0] < 0.2 * walk:
            rows.append(("", f"Each galvo moves the beam by {_mm(walk)} on the pupil, the least without lenses between the two"))
        elif walk > 0.05 * focal_length(e) * e["na"]:
            rows.append(("warning", f"{self.elements[j]['name']} moves the beam by {_mm(walk)} on the pupil: image it onto the pupil"))
        else:
            rows.append(("ok", "The beam stays on the pupil while it scans" + (f" (moves {_mm(walk)})" if walk > 1e-3 else "")))
        return rows


def _mm(v: float) -> str:
    return f"{v:.3g} mm" if v < 1000 else f"{v:.0f} mm"


def _um(v: float) -> str:
    return f"{v:.2g} µm" if v < 100 else f"{v:.0f} µm" if v < 1000 else _mm(v / 1000)


def two_photon_focus(nm: float, na: float, index: float, photons: int = 2) -> tuple[float, float]:
    """Width and depth in µm (half maximum) of the two-photon focus of an evenly filled pupil: Zipfel, Williams and Webb, Nat Biotechnol 2003.
    They give the 1/e width of the squared intensity; with three photons it is that of the cubed one, narrower by the root of 2/3,
    and with one that of the intensity itself: the light of the laser. That is also what a confocal microscope sees with a pinhole of 1 Airy unit or a little more."""
    w = (0.320 / na if na <= 0.7 else 0.325 / na ** 0.91) * nm / math.sqrt(photons)
    z = 0.532 * nm / math.sqrt(photons) / (index - math.sqrt(index ** 2 - na ** 2))
    return tuple(2 * math.sqrt(math.log(2)) * v / 1000 for v in (w, z))


def paths(elements: list[dict], beyond: float = 100.0) -> list[Path]:
    return [Path(elements, i, beyond) for i, e in enumerate(elements) if e["kind"] in SOURCES]


def planes(found: list[Path]) -> list[Plane]:
    """Of all sources, each place once."""
    out = []
    for plane in (p for path in found for p in path.planes()):
        if not any(o.kind == plane.kind and np.linalg.norm(o.point - plane.point) < 0.5 for o in out):
            out.append(plane)
    return out


# ---------------------------------------------------------------------------- latching
@dataclass
class Latched:
    pos: np.ndarray
    towards: np.ndarray | None  # the direction it takes, None: as it was
    words: str
    axis: tuple | None = None  # the line it stands on, to draw it


class Latches:
    """Where one element can latch while it is moved: the axes of the light and of the lenses without it, and the places on them that matter."""

    def __init__(self, elements: list[dict], i: int):
        self.e = copy.deepcopy(elements[i])
        moved = together(elements, i)
        others = [copy.deepcopy(e) for k, e in enumerate(elements) if k not in moved]
        self.lines = []  # (from, to, name, light goes this way)
        self.spots = []  # (point, axis, words, light goes this way)
        f = focal_length(self.e)
        found = paths(others, FAR)
        for path in found:
            for a, b in zip(path.corners, path.corners[1:]):
                if np.linalg.norm(b - a) > TOL:
                    self.lines.append((a, b, f"the axis of {path.source['name']}", True))
        if self.e["kind"] in ("led", "laser"):  # its light goes the same way when it is nearer or farther away
            c, n = np.array(self.e["pos"], float), np.array(self.e["dir"], float)
            self.lines.append((c - FAR * n, c + FAR * n, "the axis that it had", False))
        for e in others:
            if focal_length(e):
                c, n = np.array(e["pos"], float), np.array(e["dir"], float)
                self.lines.append((c - FAR * n, c + FAR * n, f"the axis of {e['name']}", False))
                for way in (1, -1):
                    self._spot(c + way * focal_length(e) * n, n, f"in the focus of {e['name']}", False, f)
        for p in planes(found):
            self._spot(p.point, p.axis, "on a pupil plane" if p.kind == "pupil" else "on an image plane", True, f)
        if self.e["kind"] in FOLDS:
            self._crossings()

    def _spot(self, point, axis, words, light, f):
        if f:  # a lens: with this place in its focus
            for way in (1, -1):
                self.spots.append((point + way * f * axis, axis, f"its focus {words}", light))
        else:
            self.spots.append((point, axis, words, light))

    def _crossings(self):
        for k, (a, b, name, _) in enumerate(self.lines):
            for c, d, other, _ in self.lines[:k]:
                u, v = unit(b - a), unit(d - c)
                square = 1 - (u @ v) ** 2
                if square < 1e-6:
                    continue
                w = a - c
                s, t = ((u @ v) * (v @ w) - u @ w) / square, (v @ w - (u @ v) * (u @ w)) / square
                if np.linalg.norm(a + s * u - c - t * v) < 0.5 and 0 <= s <= np.linalg.norm(b - a) and 0 <= t <= np.linalg.norm(d - c):
                    self.spots.append((a + s * u, u, f"where {name} meets {other}", True))

    def _turn(self, axis, light):
        if self.e["kind"] in FOLDS:
            return None
        if light and self.e["kind"] in ENDS:
            return -axis  # it looks at the light
        return axis if axis @ np.array(self.e["dir"]) >= 0 else -axis

    def at(self, pos, view: tuple[int, int], reach: float, look=None) -> Latched | None:
        """pos: where the mouse has it. view: the two coordinates that are seen. reach: how close is close, in mm. look: matrix from space to
        the drawing, when the third coordinate is seen too."""
        pos, seen = np.array(pos, float), list(view)
        look = np.eye(3)[seen] if look is None else np.asarray(look, float)
        best = min(((float(np.linalg.norm(look @ (p - pos))), k) for k, (p, *_) in enumerate(self.spots)), default=(math.inf, 0))
        if best[0] <= reach:
            point, axis, words, light = self.spots[best[1]]
            return Latched(point, self._turn(axis, light), words, (point - FAR * axis, point + FAR * axis))
        near = (reach, None)
        for a, b, name, light in self.lines:
            flat = look @ (b - a)
            if np.linalg.norm(flat) < 1e-6 * np.linalg.norm(b - a):  # seen from its end: the third coordinate stays
                point = pos.copy()
                point[seen] += look @ (a - pos)
            else:
                t = float(np.clip((look @ (pos - a)) @ flat / (flat @ flat), 0, 1))
                point = a + t * (b - a)
            off = float(np.linalg.norm(look @ (point - pos)))
            if off <= near[0] and (near[1] is None or off < near[0] - 1e-9):
                near = off, Latched(point, self._turn(unit(b - a), light), f"on {name}", (a, b))
        if near[1] is not None:
            return near[1]
        grid = np.round(pos[seen] / GRID) * GRID
        close = np.abs(grid - pos[seen]) <= reach
        if not close.any():
            return None
        pos[seen] = np.where(close, grid, pos[seen])
        return Latched(pos, None, "on the grid")
