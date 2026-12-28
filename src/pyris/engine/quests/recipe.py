"""Templates of ROIs that are made in pyRIS: a grid, ROIs of the same shape at places of your own, for example around electrodes, and drawn ones.

A recipe is a .yaml file. pyRIS has some in the folder roi_templates, a lab keeps its own in the folder roi_templates of its private settings:

    title: Rings around electrodes
    about: where the numbers come from
    unit: mm
    grid: {width: 6, height: 4, size: 0.4, gap: 0.1, shape: square, area: round, without: [L3 row 2]}
    places: {size: 0.8, inner: 0.6, parts: 4, shape: circle, at: [[E1, -1.5, 2.3], [E2, 1.5, 2.3]]}
    drawn: [[left V1, [[-3, 0], [-2, 0], [-2, 1]]]]
    marks: [[Bregma, 0, 0], [Lambda, 0, -4.2]]

One unit for all numbers: mm, um, or any, if the real size is not known. A place is (to the right, upwards) from the middle of the grid, and so is a corner of
what was drawn. There may be a grid, places and drawn ROIs, each of them or only one.

    ROIs of a grid are called after their column, counted from the middle to the left (L) and to the right (R), and their row from the top. So L3 row 2 and
    R3 row 2 are partners in the two halves.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from pathlib import Path

import numpy as np
import yaml

from ..config import REPO_ROOT, private_folder
from ..savefile import write_text
from .svg import joined

FOLDER = "roi_templates"
SHAPES, AREAS = ("square", "circle"), ("rectangle", "round")
UNITS = {"mm": 1.0, "um": 1e-3, "any": 0.0}  # in mm
MOST = 5000
ROUND = 24  # corners of a circle
CLOSE = 1e-9


@dataclass(frozen=True)
class Grid:
    width: float = 6.0
    height: float = 6.0
    size: float = 0.4
    gap: float = 0.1
    shape: str = "square"
    area: str = "rectangle"
    without: tuple = ()  # names of ROIs that are left out


@dataclass(frozen=True)
class Places:
    at: tuple = ()  # (name, to the right, upwards)
    size: float = 0.8
    shape: str = "circle"
    inner: float = 0.0  # so wide is the hole in it
    parts: int = 1  # it is cut into so many


@dataclass(frozen=True)
class Recipe:
    title: str = ""
    about: str = ""
    grid: Grid | None = None
    places: Places | None = None
    marks: tuple = ()  # as Places.at
    unit: str = "mm"
    drawn: tuple = ()  # (name, ((to the right, upwards), ...)): the corners of each


# ------------------------------------------------------------------ what it makes
def cells(g: Grid) -> dict[str, complex]:
    """The middle of each ROI of a grid, also of those that are left out. y is down."""
    step = g.size + g.gap
    nx, ny = (int((long + g.gap) / step + CLOSE) for long in (g.width, g.height))
    if nx * ny > 4 * MOST:
        raise ValueError(f"These are too many ROIs: at most {MOST:,}")
    x, y = (np.arange(nx) - (nx - 1) / 2) * step, (np.arange(ny) - (ny - 1) / 2) * step
    out, shape = {}, _outline(g.shape, g.size)
    for j in range(ny):
        for i in range(nx):
            if g.area == "round":  # the whole ROI lies within it
                far = shape + complex(x[i], y[j])
                if np.hypot(far.real / (g.width / 2), far.imag / (g.height / 2)).max() > 1 + CLOSE:
                    continue
            column = i - (nx - 1) / 2
            side = "M" if not column else f"{'L' if column < 0 else 'R'}{int(abs(column) + 0.5)}"
            out[f"{side} row {j + 1}"] = complex(x[i], y[j])
    return out


def partner(name: str) -> str:
    """The ROI at the same place in the other half of a grid."""
    return {"L": "R", "R": "L"}.get(name[:1], name[:1]) + name[1:]


def moved_to(old: Grid, new: Grid) -> Grid:
    """The new grid without the ROIs that lie where some were left out of the old one."""
    if not old.without:
        return replace(new, without=())
    before = cells(old)
    if not before:
        return replace(new, without=())
    at, gone = np.array(list(before.values())), np.array([n in old.without for n in before])
    return replace(new, without=tuple(n for n, z in cells(new).items() if gone[np.abs(at - z).argmin()]))


def _outline(shape: str, size: float) -> np.ndarray:
    if shape == "circle":
        return size / 2 * np.exp(2j * np.pi * np.arange(ROUND) / ROUND)
    return size / 2 * np.array([-1 - 1j, 1 - 1j, 1 + 1j, -1 + 1j])


def _pieces(p: Places) -> list[np.ndarray]:
    """Around 0. Parts go clockwise, and begin at the top."""
    whole, hole = _outline(p.shape, p.size), _outline(p.shape, p.inner)
    if p.parts == 1:
        return [np.array(joined(whole.tolist(), hole.tolist())) if p.inner else whole]
    out = []
    for k in range(p.parts):
        a = 2 * np.pi * np.linspace(k, k + 1, max(ROUND // p.parts, 2) + 1) / p.parts - np.pi / 2
        if p.shape == "square":  # with its own corners
            a = np.union1d(a, [c for c in np.pi / 4 + np.pi / 2 * np.arange(-3, 4) if a[0] < c < a[-1]])
        to = np.exp(1j * a)
        if p.shape == "square":
            to = to / np.maximum(np.abs(to.real), np.abs(to.imag))
        out.append(np.concatenate([p.size / 2 * to, p.inner / 2 * to[::-1] if p.inner else [0]]))
    return out


def rois(r: Recipe) -> list:
    """[(name, [(x, y), ...])] as template.made() takes them, y down. A mark has one place."""
    out = []
    if r.grid:
        shape, gone = _outline(r.grid.shape, r.grid.size), set(r.grid.without)
        out += [(name, z + shape) for name, z in cells(r.grid).items() if name not in gone]
    if r.places:
        pieces = _pieces(r.places)
        out += [(f"{name} part {k}" if len(pieces) > 1 else name, complex(x, -y) + piece) for name, x, y in r.places.at for k, piece in enumerate(pieces, 1)]
    out += [(name, np.array([complex(x, -y) for x, y in corners])) for name, corners in r.drawn]
    if len(out) > MOST:
        raise ValueError(f"These are {len(out):,} ROIs, and at most {MOST:,} are possible")
    out += [(name, np.array([complex(x, -y)])) for name, x, y in r.marks]
    return [(name, np.stack([z.real, z.imag], 1)) for name, z in out]


# ------------------------------------------------------------------ what is entered
def places_in(text: str) -> tuple:
    """Lines "name, right, up", also as they come from a table (tab, semicolon). ValueError: which line is wrong."""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        parts = [p.strip() for p in (line.split("\t") if "\t" in line else line.split(";") if ";" in line else line.split(","))]
        try:
            name, x, y = parts
            x, y = (float(v.replace(",", ".")) for v in (x, y))
        except ValueError:
            raise ValueError(f"Line {n}: a name and two numbers, for example E1, -1.5, 2.3") from None
        out.append((name, x, y))
    return tuple(out)


def in_lines(at) -> str:
    return "\n".join(f"{name}, {x:g}, {y:g}" for name, x, y in at)


def _number(value, what: str, least: float, inclusive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not np.isfinite(value) or value < least or value == least and not inclusive:
        raise ValueError(f"{what}: a number {'from' if inclusive else 'above'} {least:g}")
    return float(value)


def _at(given, what: str) -> tuple:
    out = []
    for one in given or ():
        if not isinstance(one, list | tuple) or len(one) != 3:
            raise ValueError(f"{what}: each one has a name and two numbers")
        name, x, y = one
        out.append((" ".join(str(name).split()) or "ROI", _number(x, what, -np.inf), _number(y, what, -np.inf)))
    return tuple(out)


def checked(r: Recipe) -> Recipe:
    """ValueError: what is wrong."""
    grid, places = r.grid, r.places
    if grid:
        grid = replace(grid, width=_number(grid.width, "Width of the grid", 0), height=_number(grid.height, "Height of the grid", 0), size=_number(grid.size, "Size of a ROI", 0),
                       gap=_number(grid.gap, "Gap", 0, True), without=tuple(map(str, grid.without or ())))
        if grid.shape not in SHAPES or grid.area not in AREAS:
            raise ValueError(f"A ROI is a {' or a '.join(SHAPES)}, and the grid fills a {' or a '.join(AREAS)} area")
    if places:
        parts = _number(places.parts, "Parts", 1, True)
        places = replace(places, at=_at(places.at, "Places"), size=_number(places.size, "Size of a ROI at a place", 0), inner=_number(places.inner, "Hole", 0, True), parts=int(parts))
        if places.shape not in SHAPES:
            raise ValueError(f"A ROI is a {' or a '.join(SHAPES)}")
        if places.inner >= places.size:
            raise ValueError("The hole is as large as the ROI")
        if parts != int(parts) or parts > ROUND:
            raise ValueError(f"Parts: a whole number up to {ROUND}")
    if r.unit not in UNITS:
        raise ValueError(f"unit is one of {', '.join(UNITS)}")
    drawn = []
    for one in r.drawn or ():
        if not isinstance(one, list | tuple) or len(one) != 2 or not isinstance(one[1], list | tuple) or not 3 <= len(one[1]) <= MOST or \
                not all(isinstance(c, list | tuple) and len(c) == 2 for c in one[1]):
            raise ValueError("Drawn ROIs: each one has a name and at least three corners")
        drawn.append((" ".join(str(one[0]).split()) or "ROI", tuple(tuple(_number(v, "A corner", -np.inf) for v in c) for c in one[1])))
    if not grid and not places and not drawn:
        raise ValueError("It has no ROIs")
    return replace(r, title=" ".join(str(r.title or "").split()), about=str(r.about or "").strip(), grid=grid, places=places, marks=_at(r.marks, "Marks"), drawn=tuple(drawn))


def of(got) -> Recipe:
    """From what is in the file."""
    if not isinstance(got, dict):
        raise ValueError("This is no recipe for a template")
    got, parts = dict(got), {}
    for key, kind in (("grid", Grid), ("places", Places)):
        if (part := got.pop(key, None)) is None:
            continue
        if not isinstance(part, dict) or (unknown := set(part) - set(kind.__dataclass_fields__)):
            raise ValueError(f"{key}: {'unknown: ' + ', '.join(map(str, unknown)) if isinstance(part, dict) else 'not understood'}")
        parts[key] = kind(**part)
    if unknown := set(got) - {"title", "about", "marks", "unit", "drawn"}:
        raise ValueError(f"Unknown: {', '.join(map(str, unknown))}")
    return checked(Recipe(**got, **parts))


def read(path) -> Recipe:
    with open(path, encoding="utf-8") as f:
        try:
            return of(yaml.safe_load(f))
        except yaml.YAMLError as error:
            raise ValueError(f"it is no .yaml file: {' '.join(str(error).split())[:200]}") from None


def write(path, r: Recipe) -> None:
    got = {k: v for k, v in asdict(checked(r)).items() if v}
    for key in ("grid", "places"):
        if key in got:
            got[key] = {k: [list(x) if isinstance(x, tuple) else x for x in v] if isinstance(v, tuple) else v for k, v in got[key].items() if v or k == "gap"}
    if "drawn" in got:
        got["drawn"] = [[name, [[round(v, 6) for v in c] for c in corners]] for name, corners in got["drawn"]]
    if "marks" in got:
        got["marks"] = [list(m) for m in got["marks"]]
    write_text(path, yaml.safe_dump(got, sort_keys=False, allow_unicode=True, default_flow_style=None, width=160))


def ready() -> dict[str, Path]:
    """{title: file} of those that come with pyRIS, and of the lab's: any file that can be a template. Of the lab, the title is the name of the file."""
    out = {}
    for path in sorted((REPO_ROOT / FOLDER).glob("*.yaml")):
        try:
            out[read(path).title or path.stem] = path
        except (OSError, ValueError):
            pass  # somebody changed it; it can still be chosen as a file, which says what is wrong
    from .template import ENDINGS
    try:
        out |= {f"{p.stem} (of the lab)": p for p in sorted((private_folder() / FOLDER).iterdir()) if p.suffix.lower() in ENDINGS}
    except OSError:
        pass
    return out
