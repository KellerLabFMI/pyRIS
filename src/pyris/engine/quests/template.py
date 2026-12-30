"""A set of ROIs that is placed as a whole on an image, for example a grid over the cortex: how it is read from a file, how a quest keeps it, and where it lies.

    t = read(file)                     .svg (svg.py), .yaml (recipe.py), .csv, .mat, .roi and .zip of ImageJ, or a label image (.tif, .png).
                                       ValueError: why it cannot be used
    t.regions(placed)                  its ROIs on the image, as [playback.Region]

A quest keeps it as template.json in its folder (own.py). It has units of its own: 0 is its middle, 1 is half of its longer side, x to the right and y down. So
the answers of a quest do not depend on how large it was in its file.

Where it lies are five numbers (`placed`): the point z = x + iy of the template is at a * z + b in the image, |a| pixels for a unit, turned by the angle of a.
They are the real and imaginary parts of a and b, and whether it was mirrored left to right before. Places are in pixels, the middle of the first one is 0.

Some come with pyRIS, in the folder roi_templates.
"""

from __future__ import annotations

import csv
import dataclasses
import io
import json
import struct
import zipfile
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

MOST, MOST_CORNERS, LARGEST = 5000, 200_000, 2 ** 28  # ROIs; corners of all of them; bytes of a file
MOST_MARKS = 20
LARGEST_DRAWING = 2 ** 24  # bytes
ENDINGS = (".svg", ".yaml", ".csv", ".mat", ".roi", ".zip", ".tif", ".tiff", ".png")
ROUND = 24  # corners of a circle or an ellipse
ANCHORS = np.array([-0.5 - 0.5j, 0.5 - 0.5j, 0.5 + 0.5j, -0.5 + 0.5j])  # points of each template, by which two places of it are compared
POINTS = np.array([complex(x, y) for y in (-0.44, -0.22, 0, 0.22, 0.44) for x in (-0.36, -0.18, 0, 0.18, 0.36)])  # those that a network finds: well inside, so they are on the image
OFF = 0.05  # units. A point that is this far from where the others say counts half
SAME = 0.03  # units: so near is a ROI to the mirror image of another one, if both sides are the same
FITS = 0.8  # of the image, before anybody has placed it


class Unreadable(ValueError):
    pass


@dataclass(frozen=True)
class Template:
    names: tuple
    shapes: tuple  # for each ROI its corners, ((x, y), ...)
    marks: tuple = ()  # (name, (x, y)): places that help to lay it right, like lambda and bregma. They are no ROIs
    mm: float = 0.0  # its longer side. 0: not known

    def __post_init__(self):
        if not self.names or len(self.names) != len(self.shapes):
            raise ValueError("The template has no ROIs")

    @property
    def half(self) -> tuple[float, float]:
        """Of its width and of its height."""
        return _half(self)

    @property
    def even(self) -> bool:
        """Its left side is the mirror image of its right one, so whether it was mirrored says nothing."""
        return _even(self)

    def points(self) -> tuple[np.ndarray, np.ndarray]:
        """(all corners as complex numbers, the number of its ROI for each of them)"""
        return _points(self)

    def corners(self, placed) -> list[np.ndarray]:
        """[corner, (x, y)] of each ROI on the image."""
        z, of = self.points()
        at = on_image(z, placed)
        return np.split(np.stack([at.real, at.imag], 1), np.flatnonzero(np.diff(of)) + 1)

    def regions(self, placed, by: float = 1.0) -> list:
        """by: pixels of the recording in one pixel of the image on which it was placed."""
        from ..playback import Region  # there a place is counted from the edge of the first pixel
        return [Region.polygon(name, (c + 0.5) * by) for name, c in zip(self.names, self.corners(placed))]

    def start(self, height: int, width: int, um: float = 0.0) -> np.ndarray:
        """In the middle of an image: at its real size, if that and the size of a pixel (um) are known, else as large as fits."""
        w, h = self.half
        size = 500 * self.mm / um if self.mm > 0 and um > 0 else FITS * min(width / 2 / max(w, 1e-6), height / 2 / max(h, 1e-6))
        return np.array([size, 0, (width - 1) / 2, (height - 1) / 2, 0])


@lru_cache(maxsize=8)
def _points(t: Template) -> tuple[np.ndarray, np.ndarray]:
    return np.array([complex(x, y) for s in t.shapes for x, y in s]), np.repeat(np.arange(len(t.shapes)), [len(s) for s in t.shapes])


@lru_cache(maxsize=8)
def _half(t: Template) -> tuple[float, float]:
    z = _points(t)[0]
    return float(np.abs(z.real).max()), float(np.abs(z.imag).max())


@lru_cache(maxsize=8)
def _even(t: Template) -> bool:
    z, of = _points(t)
    n = np.bincount(of)
    middle = (np.bincount(of, z.real) + 1j * np.bincount(of, z.imag)) / n
    size = np.sqrt(np.bincount(of, np.abs(z - middle[of]) ** 2) / n)
    way = np.abs(-middle.conj()[:, None] - middle[None])
    other = way.argmin(1)
    return bool(way.min(1).max() < SAME and np.abs(size - size[other]).max() < SAME)


# ------------------------------------------------------------------ where it lies
def on_image(z, placed) -> np.ndarray:
    """Where these points of the template are. z: complex."""
    ax, ay, bx, by, mirrored = map(float, placed)
    z = np.asarray(z)
    return complex(ax, ay) * (-z.conj() if mirrored else z) + complex(bx, by)


def moved(placed, dx: float, dy: float) -> np.ndarray:
    return np.asarray(placed, float) + (0, 0, dx, dy, 0)


def turned(placed, degrees: float, by: float = 1.0) -> np.ndarray:
    """Clockwise on the screen, and larger by this factor, about its middle."""
    p = np.array(placed, float)
    a = complex(*p[:2]) * by * np.exp(1j * np.radians(degrees))
    p[:2] = a.real, a.imag
    return p


def mirrored(placed) -> np.ndarray:
    """Its left side is its right one then; it stays at its place on the image, and as it was turned."""
    p = np.array(placed, float)
    p[4] = not p[4]
    return p


def is_place(placed) -> bool:
    try:
        p = np.asarray(placed, float)
    except (ValueError, TypeError):
        return False
    return p.shape == (5,) and bool(np.isfinite(p).all()) and np.hypot(*p[:2]) > 0


def in_words(placed) -> str:
    """For the page: how it was turned."""
    angle = (np.degrees(np.arctan2(placed[1], placed[0])) + 180) % 360 - 180
    return f"turned by {angle:+.0f}°" + (", mirrored" if placed[4] else "")


def fitted(points, of=POINTS, sure=None) -> tuple[np.ndarray, float]:
    """(placed, how far the points are from it, in units of the template) for these points of the template, found in an image: complex numbers. It is only moved,
    turned, made larger and, if the points say so, mirrored. sure: how much each one counts. One that does not fit to the others counts less and less."""
    w, found = np.asarray(points, complex), []
    sure = np.ones(len(w)) if sure is None else np.asarray(sure, float)
    for flip in (False, True):
        z = -np.conj(of) if flip else np.asarray(of)
        counts = sure
        for _ in range(12):
            all_ = max(counts.sum(), 1e-12)
            mz, mw = (counts * z).sum() / all_, (counts * w).sum() / all_
            a = (counts * (z - mz).conj() * (w - mw)).sum() / max((counts * np.abs(z - mz) ** 2).sum(), 1e-12)
            b = mw - a * mz
            away = np.abs(a * z + b - w) / max(abs(a), 1e-9)
            counts = sure / (1 + (away / OFF) ** 2)
        off = float(np.sqrt((sure * np.minimum(away, 0.5) ** 2).sum() / max(sure.sum(), 1e-12)))  # beyond that it is only wrong
        found.append((off, np.array([a.real, a.imag, b.real, b.imag, flip])))
    off, placed = min(found, key=lambda f: f[0])
    return placed, off


def together(places) -> tuple[np.ndarray, float]:
    """(their mean, how far the two that differ most are apart, in units of the template)"""
    places = [np.asarray(p, float) for p in places]
    most = max((apart(p, q) for i, p in enumerate(places) for q in places[:i]), default=0.0)
    return (np.mean(places, 0) if len({p[4] for p in places}) == 1 else places[0]), most


def apart(one, other) -> float:
    """How far two places of a template are from each other, in units of the second one: 0.06 is 3 % of its longer side."""
    p, q = on_image(ANCHORS, one), on_image(ANCHORS, other)
    return float(np.sqrt(np.mean(np.abs(p - q) ** 2)) / max(np.hypot(*np.asarray(other, float)[:2]), 1e-9))


# ------------------------------------------------------------------ on the brain
def on_brain(t: Template) -> tuple[complex, float] | None:
    """(where lambda is, mm of a unit): it has its real size, and a mark for bregma or lambda. Its front is up then. Bregma counts if it has both: electrodes are placed from there."""
    marks = {name.lower(): complex(*at) for name, at in t.marks}
    if t.mm <= 0 or not marks.keys() & {"bregma", "lambda"}:
        return None
    if {"bregma", "lambda"} <= marks.keys():
        way = marks["bregma"] - marks["lambda"]
        if abs(way) == 0 or abs(way / abs(way) + 1j) > 0.1:  # it is turned
            return None
    from ..brainmap import SECOND
    unit = t.mm / 2
    return (marks["bregma"] + 1j * SECOND["bregma"][1] / unit if "bregma" in marks else marks["lambda"]), unit


def carried(placed, one: Template, other: Template) -> np.ndarray | None:
    """The other template at the same place of the brain as this one, which lies at placed. None: it is not known where they are on the brain."""
    a, b = on_brain(one), on_brain(other)
    if a is None or b is None:
        return None
    by = b[1] / a[1]
    shift, turn = a[0] - by * b[0], complex(*placed[:2])
    to = turn * (-shift.conjugate() if placed[4] else shift) + complex(*placed[2:4])
    return np.array([turn.real * by, turn.imag * by, to.real, to.imag, placed[4]], float)


def with_areas(t: Template) -> Template:
    """Its ROIs with the name of the area in which their middle is before their own: "V1 L, L7 row 1". Not on the brain, or without a map: as it is. OSError, ValueError: as brainmap.named_areas."""
    from ..brainmap import named_areas
    if (at := on_brain(t)) is None:
        return t
    middle = np.array([np.mean([complex(*c) for c in s]) for s in t.shapes])
    z = (middle - at[0]) * at[1]
    return dataclasses.replace(t, names=tuple(f"{area}, {name}" if area else name for area, name in zip(named_areas().name_at(z.real, -z.imag), t.names)))


# ------------------------------------------------------------------ as a quest keeps it
def to_bytes(t: Template) -> bytes:
    return json.dumps({"rois": [{"name": n, "corners": [[round(x, 6), round(y, 6)] for x, y in s]} for n, s in zip(t.names, t.shapes)],
                       "marks": [{"name": n, "at": [round(v, 6) for v in at]} for n, at in t.marks], "mm": round(t.mm, 6)}, ensure_ascii=False).encode()


@lru_cache(maxsize=8)
def from_bytes(data: bytes) -> Template:
    try:
        got = json.loads(data)
        rois = got["rois"]
        t = Template(tuple(str(r["name"]) for r in rois), tuple(tuple((float(x), float(y)) for x, y in r["corners"]) for r in rois),
                     tuple((str(m["name"]), (float(m["at"][0]), float(m["at"][1]))) for m in got.get("marks") or ()), float(got.get("mm") or 0))
    except (ValueError, TypeError, KeyError, IndexError) as error:
        raise ValueError(f"template.json cannot be read: {error}") from None
    if len(t.names) > MOST or sum(map(len, t.shapes)) > MOST_CORNERS or min(map(len, t.shapes)) < 3 or not np.isfinite(t.points()[0]).all() or \
            len(t.marks) > MOST_MARKS or not np.isfinite([at for _, at in t.marks]).all() or not 0 <= t.mm < np.inf:
        raise ValueError("template.json is damaged")
    return t


def made(rois, unit: float = 0.0) -> Template:
    """From [(name, [(x, y), ...])] in any unit, y down. unit: how many mm it is, 0 if that is not known. Names that come twice get a number. One place instead of an outline is a mark."""
    rois = [(" ".join(str(name).split()) or "ROI", np.asarray(corners, float).reshape(-1, 2)) for name, corners in rois]
    marks = [(name, c[0]) for name, c in rois if len(c) == 1 and np.isfinite(c).all()][:MOST_MARKS]
    names, shapes, seen, n = [], [], set(), 0
    for name, c in rois:
        if len(c) < 3 or not np.isfinite(c).all() or np.ptp(c, 0).min() <= 0:
            continue
        n += len(c)
        if len(shapes) >= MOST or n > MOST_CORNERS:
            raise Unreadable(f"It has too many ROIs: at most {MOST:,}, with {MOST_CORNERS:,} corners together")
        first, k = name, 1
        while name in seen:
            k += 1
            name = f"{first} {k}"
        seen.add(name)
        names.append(name)
        shapes.append(c)
    if not shapes:
        raise Unreadable("It has no ROIs with a closed outline")
    low, high = (np.array([f(c, 0) for c in shapes]) for f in (np.min, np.max))
    low, high = low.min(0), high.max(0)
    middle, half = (low + high) / 2, (high - low).max() / 2
    return Template(tuple(names), tuple(tuple(map(tuple, ((c - middle) / half).round(6).tolist())) for c in shapes),
                    tuple((name, tuple(((at - middle) / half).round(6).tolist())) for name, at in marks), float(2 * half * unit))


# ------------------------------------------------------------------ files
def read(path) -> Template:
    """Its ROIs, whatever unit they have in the file."""
    path = Path(path)
    end = path.suffix.lower()
    try:
        if end not in ENDINGS:
            raise Unreadable(f"A template is one of these files: {', '.join(ENDINGS)}")
        if path.stat().st_size > LARGEST:
            raise Unreadable("The file is too large for a template")
        if end == ".yaml":
            from . import recipe
            r = recipe.read(path)
            return made(recipe.rois(r), recipe.UNITS[r.unit])
        rois = {".svg": _svg, ".csv": _csv, ".mat": _mat, ".roi": _imagej, ".zip": _imagej_zip}.get(end, _labels)(path)
        return made(rois, 1.0 if end == ".csv" and _of_brain(path) else 0.0)
    except Unreadable as error:
        raise ValueError(f"{path.name}: {error}") from None
    except OSError as error:
        raise ValueError(f"{path.name} cannot be read: {error.strerror or error}") from None
    except Exception as error:  # whatever the libraries say about a damaged file
        raise ValueError(f"{path.name} cannot be read: {' '.join(str(error).split())[:200] or repr(error)}") from None


def _svg(path: Path):
    from . import svg
    if path.stat().st_size > LARGEST_DRAWING:
        raise Unreadable(f"The drawing is larger than {LARGEST_DRAWING >> 20} MB")
    try:
        return svg.shapes(path.read_bytes())
    except svg.NotDrawn as error:
        raise Unreadable(str(error)) from None


def _box(x, y, w, h, round_: bool) -> np.ndarray:
    if round_:
        to = np.arange(ROUND) * 2 * np.pi / ROUND
        return np.stack([x + w / 2 * np.cos(to), y + h / 2 * np.sin(to)], 1)
    return np.array([[x - w / 2, y - h / 2], [x + w / 2, y - h / 2], [x + w / 2, y + h / 2], [x - w / 2, y + h / 2]])


def _of_brain(path: Path) -> bool:
    with open(path, encoding="utf-8-sig") as f:
        return "ml_mm" in f.readline()


def _csv(path: Path):
    """name, x, y and size (or width and height), and shape: circle, square or point (a mark, without a size). y is down. Or as the regions of Brain areas (brainmap.py): ml_mm, ap_mm, size_mm."""
    with open(path, encoding="utf-8-sig", newline="") as f:
        text = f.read()
    rows = csv.DictReader(io.StringIO(text), delimiter=";" if text.partition("\n")[0].count(";") > 1 else ",")
    names = {str(k).strip().lower(): k for k in rows.fieldnames or ()}
    brain = {"ml_mm", "ap_mm", "size_mm"} <= names.keys()
    if not brain and not ({"x", "y"} <= names.keys() and ("size" in names or {"width", "height"} <= names.keys())):
        raise Unreadable("The first line has to name the columns: name, x, y, size (or width, height), shape")
    out = []
    for n, row in enumerate(rows, 1):
        def value(key):
            return float(row[names[key]])
        shape = str(row.get(names.get("shape"), "") or "square").strip().lower()
        if shape not in ("circle", "square", "rectangle", "point"):
            raise Unreadable(f"Line {n + 1}: the shape is circle, square or point, not {shape}")
        w = h = 0.0
        try:
            if brain:
                x, y = value("ml_mm"), -value("ap_mm")
            else:
                x, y = value("x"), value("y")
            if shape != "point" and brain:
                w = h = value("size_mm")
            elif shape != "point":
                w, h = (value("size"),) * 2 if "size" in names else (value("width"), value("height"))
        except (TypeError, ValueError):
            raise Unreadable(f"Line {n + 1} is no ROI") from None
        out.append((row.get(names.get("name")) or f"ROI {n}", [(x, y)] if shape == "point" else _box(x, y, w, h, shape == "circle")))
    if brain:  # there places are counted from lambda
        from ..brainmap import SECOND
        out += [("Lambda", [(0.0, 0.0)]), *((name, [(0.0, -mm)]) for name, mm in SECOND.values())]
    return out


def _outlined(name: str, y, x):
    """Of the pixels of a ROI, or nothing if they make no shape."""
    from ..results import outlined
    return [(r.name, r.corners)] if len(y) > 1 and (r := outlined(name, y, x)) else []


def _of_matlab(thing, field: str) -> str:
    """As text. An empty field is an empty array there."""
    value = np.asarray(getattr(thing, field, ""))
    return str(value.item()).strip() if value.size == 1 else ""


def _mat(path: Path):
    """The templates of the lab's MATLAB programs: a list of ROIs with the field `indices`, their pixels in an image, counted from 1 column by column."""
    from scipy.io import loadmat
    with open(path, "rb") as f:
        if b"MATLAB 7.3" in f.read(128):
            raise Unreadable("It was saved in MATLAB with -v7.3. Save it once more without that")
    got = loadmat(path, squeeze_me=True, struct_as_record=False)
    size, rois = None, None
    for value in [v for k, v in got.items() if not k.startswith("__")]:
        inside = getattr(value, "ROIs", None)
        for one in (value, inside):
            some = np.atleast_1d(one) if one is not None else []
            if len(some) and hasattr(some.flat[0], "indices"):
                rois = some.ravel()
        parameters = getattr(value, "parameters", None)
        if inside is not None and hasattr(parameters, "SIZE_TEMPLATE"):
            size = tuple(int(n) for n in np.ravel(parameters.SIZE_TEMPLATE)[:2])
    if rois is None:
        raise Unreadable("It has no list of ROIs with the field indices")
    if size is None:  # that of the image beside them: the borders of the areas
        size = next((v.shape for v in got.values() if isinstance(v, np.ndarray) and v.ndim == 2 and min(v.shape) > 16 and v.dtype.kind in "buif"), None)
    if size is None:
        raise Unreadable("It does not say how large the image of the template is")
    out, names = [], Counter(_of_matlab(r, "name") for r in rois)
    for n, r in enumerate(rois, 1):
        at = np.atleast_1d(np.asarray(r.indices)).ravel().astype(np.int64) - 1
        if not len(at):
            continue
        if at.min() < 0 or at.max() >= size[0] * size[1]:
            raise Unreadable("Its ROIs are outside of its image")
        x, y = np.divmod(at, size[0])
        name = _of_matlab(r, "name") or f"ROI {n}"
        if names[name] > 1 and (place := [f"{word}{v}" for word in ("ML", "AP") if (v := _of_matlab(r, f"{word}_index"))]):  # hundreds have the name of their hemisphere
            name = " ".join([_of_matlab(r, "Allen_acronym") or name, *place])
        out += [(name, [(x[0] + 0.5, y[0] + 0.5)])] if len(at) == 1 else _outlined(name, y, x)  # one pixel: a point of reference, like lambda
    return out


def _labels(path: Path):
    """An image in which each ROI has a number of its own, or one with only two values: then each piece is a ROI."""
    from scipy import ndimage

    from .own_making import pages
    image = np.asarray(next(pages(path))[1])
    if image.ndim != 2 or image.dtype.kind not in "uib":
        raise Unreadable("A label image has one whole number for each pixel: 0 beside the ROIs, 1 in the first one, 2 in the second one")
    values = np.unique(image)
    if len(values) < 3:
        image = ndimage.label(image > values[0])[0]
    if len(np.unique(image)) > MOST + 1:
        raise Unreadable(f"It has more than {MOST:,} numbers: this is no label image")
    shape, out = image.shape, []
    kept, image = np.unique(np.maximum(image, 0), return_inverse=True)  # 1, 2, 3 ... whatever numbers they have
    image = image.reshape(shape) + int(kept[0] > 0)
    for n, where in enumerate(ndimage.find_objects(image), 1):
        if where is not None:
            y, x = np.nonzero(image[where] == n)
            out += _outlined(f"ROI {kept[n - int(kept[0] > 0)]}", y + where[0].start, x + where[1].start)
    return out


def _imagej(path: Path):
    return [_of_imagej(path.read_bytes(), path.stem)]


def _imagej_zip(path: Path):
    with zipfile.ZipFile(path) as z:
        inside = [i for i in z.infolist() if i.filename.lower().endswith(".roi")]
        if not inside:
            raise Unreadable("It has no ROIs of ImageJ in it")
        if len(inside) > MOST or sum(i.file_size for i in inside) > LARGEST:
            raise Unreadable("It has too many ROIs")
        return [_of_imagej(z.read(i), Path(i.filename).stem) for i in inside]


def _of_imagej(data: bytes, name: str) -> tuple:
    """The file format of ImageJ (ij/io/RoiDecoder.java describes it): numbers with the highest byte first."""
    if data[:4] != b"Iout" or len(data) < 64:
        raise Unreadable(f"{name} is no ROI of ImageJ")
    kind, (top, left, bottom, right, n) = data[6], struct.unpack(">4hH", data[8:18])
    options, = struct.unpack(">H", data[50:52])
    if kind in (1, 2) and not struct.unpack(">i", data[36:40])[0]:  # else it is made of several shapes
        x0, y0, w, h = struct.unpack(">4f", data[18:34]) if options & 128 and data[4:6] >= struct.pack(">H", 223) else (left, top, right - left, bottom - top)
        return name, _box(x0 + w / 2, y0 + h / 2, w, h, kind == 2)
    if kind not in (0, 7, 8) or struct.unpack(">i", data[36:40])[0]:
        raise Unreadable(f"{name} is a line, a point or a joined ROI. A template has rectangles, ellipses and polygons")
    if options & 128 and len(data) >= 64 + 12 * n:
        xy = np.frombuffer(data, ">f4", 2 * n, 64 + 4 * n).reshape(2, n).T
    else:
        xy = np.frombuffer(data, ">i2", 2 * n, 64).reshape(2, n).T + (left, top)
    return name, xy.astype(float)
