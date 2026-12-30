"""ROIs drawn as an SVG, for example in Inkscape or Illustrator: each closed shape is one ROI, with the name that it has there.

    shapes(data)                       [(name, [(x, y), ...])] in the units of the drawing, y down. A place that helps to lay the template has only one corner

The file comes from anywhere, so only shapes are read: no scripts, no links, no pictures, nothing from outside of it. Lines that are not closed, text and what is
hidden are left out. How large the drawing is meant to be does not matter, because a template is made larger or smaller on each image.
"""

from __future__ import annotations

import re
from xml.parsers import expat

import numpy as np

MOST_PARTS, MOST_NUMBERS, DEEPEST = 20_000, 1_000_000, 100  # elements; numbers of all paths; groups in groups
STEPS = 8  # straight pieces for one curve
ROUND = 32  # corners of a circle
MARKS = ("lambda", "bregma")  # these are always marks. Others are called "point ..."
UNSEEN = {"defs", "symbol", "clipPath", "mask", "pattern", "marker", "style", "script", "text", "image", "foreignObject", "metadata", "linearGradient", "radialGradient", "filter"}
NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
PIECE = re.compile(r"([MmLlHhVvCcSsQqTtAaZz])([^MmLlHhVvCcSsQqTtAaZz]*)")
TURN = re.compile(r"(matrix|translate|scale|rotate|skewX|skewY)\s*\(([^)]*)\)")
NEEDS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7}


class NotDrawn(ValueError):
    pass


def _length(text) -> float:
    """Of an attribute: mm, pt or px behind it are not looked at, as all of them stand in the same units in these programs."""
    m = NUMBER.match((text or "0").strip())
    if m is None or (text or "").strip().endswith("%"):
        raise NotDrawn(f"A length in it is not a number: {str(text)[:40]}")
    return float(m[0])


def _transform(text: str) -> np.ndarray:
    out = np.eye(3)
    for kind, inside in TURN.findall(text or ""):
        v = [float(x) for x in NUMBER.findall(inside)]
        m = np.eye(3)
        if kind == "matrix" and len(v) == 6:
            m[:2] = [[v[0], v[2], v[4]], [v[1], v[3], v[5]]]
        elif kind == "translate" and v:
            m[:2, 2] = v[0], v[1] if len(v) > 1 else 0
        elif kind == "scale" and v:
            m[0, 0], m[1, 1] = v[0], v[1] if len(v) > 1 else v[0]
        elif kind == "rotate" and v:
            c, s = np.cos(np.radians(v[0])), np.sin(np.radians(v[0]))
            x, y = v[1:3] if len(v) > 2 else (0.0, 0.0)
            m[:2] = [[c, -s, x - c * x + s * y], [s, c, y - s * x - c * y]]
        elif kind in ("skewX", "skewY") and v:
            m[(0, 1) if kind == "skewX" else (1, 0)] = np.tan(np.radians(v[0]))
        else:
            raise NotDrawn(f"This in it is not understood: {kind}({inside[:40]})")
        out = out @ m
    return out


def _numbers(command: str, text: str) -> list[float]:
    if command not in "Aa":
        return [float(x) for x in NUMBER.findall(text)]
    out, at = [], 0  # the two flags of an arc may stand without a space before what follows
    while True:
        while at < len(text) and text[at] in " ,\t\r\n":
            at += 1
        if at >= len(text):
            return out
        if len(out) % 7 in (3, 4) and text[at] in "01":
            out.append(float(text[at]))
            at += 1
            continue
        m = NUMBER.match(text, at)
        if m is None:
            raise NotDrawn("An arc in it is damaged")
        out.append(float(m[0]))
        at = m.end()


def _arc(a: complex, b: complex, rx: float, ry: float, turned: float, large: bool, sweep: bool) -> list[complex]:
    rx, ry = abs(rx), abs(ry)
    if a == b:
        return []
    if not rx or not ry:
        return [b]
    turn = np.exp(1j * np.radians(turned))
    half = (a - b) / 2 / turn
    x, y = half.real / rx, half.imag / ry  # on a circle of radius 1 from here on
    far = x * x + y * y
    if far > 1:  # too small for these two points: it is made as large as needed
        rx, ry, x, y, far = rx * far ** 0.5, ry * far ** 0.5, x / far ** 0.5, y / far ** 0.5, 1.0
    away = ((1 - far) / far) ** 0.5 * (-1 if large == sweep else 1)
    cx, cy = away * y, -away * x
    begin, end = np.arctan2(y - cy, x - cx), np.arctan2(-y - cy, -x - cx)
    over = (end - begin) % (2 * np.pi)
    if not sweep and over:
        over -= 2 * np.pi
    t = begin + over * np.arange(1, 4 * STEPS + 1) / (4 * STEPS)
    out = (rx * (np.cos(t) + cx) + 1j * ry * (np.sin(t) + cy)) * turn + (a + b) / 2
    return [*out[:-1].tolist(), b]


def _path(text: str) -> list[list[complex]]:
    """Its closed pieces."""
    out, now, at, start, control, before = [], [], 0j, 0j, 0j, ""

    def end(closed: bool):
        if len(now) > 2 and (closed or abs(now[0] - now[-1]) <= 1e-6 * np.ptp(np.abs(np.asarray(now) - now[0]))):
            out.append(list(now))
        now.clear()
    t = np.arange(1, STEPS + 1) / STEPS
    if text.strip() and text.strip()[0] not in "Mm":
        raise NotDrawn("A path in it is damaged")
    for command, inside in PIECE.findall(text):
        kind, near = command.upper(), command.islower()
        if kind == "Z":
            end(True)
            at, before = start, kind
            continue
        v, n = _numbers(command, inside), NEEDS[kind]
        if not v or len(v) % n:
            raise NotDrawn("A path in it is damaged")
        for k in range(0, len(v), n):
            p, zero = v[k:k + n], at if near else 0j
            if kind == "M" and k == 0:
                end(False)
                at = start = complex(*p) + zero
                now.append(at)
                before = "M"
                continue
            if not now:
                now.append(at)  # goes on after a Z
            if kind == "H":
                to = complex(p[0] + zero.real, at.imag)
                now.append(to)
            elif kind == "V":
                to = complex(at.real, p[0] + zero.imag)
                now.append(to)
            elif kind == "A":
                to = complex(*p[5:]) + zero
                now += _arc(at, to, p[0], p[1], p[2], bool(p[3]), bool(p[4]))
            elif kind in "ML":
                to = complex(*p) + zero
                now.append(to)
            else:
                q = [complex(*p[i:i + 2]) + zero for i in range(0, n, 2)]
                to = q[-1]
                if kind in "ST":  # the first control point is the last one, seen from the other side
                    q.insert(0, 2 * at - control if before in ("CS" if kind == "S" else "QT") else at)
                control = q[-2]
                if len(q) == 3:
                    curve = (1 - t) ** 3 * at + 3 * (1 - t) ** 2 * t * q[0] + 3 * (1 - t) * t ** 2 * q[1] + t ** 3 * to
                else:
                    curve = (1 - t) ** 2 * at + 2 * (1 - t) * t * q[0] + t ** 2 * to
                now += curve.tolist()
            at, before = to, kind
    end(False)
    return out


def _of(kind: str, a: dict) -> list[list[complex]]:
    if kind == "path":
        return _path(a.get("d", ""))
    if kind == "rect":
        x, y, w, h = (_length(a.get(k)) for k in ("x", "y", "width", "height"))
        return [[complex(x, y), complex(x + w, y), complex(x + w, y + h), complex(x, y + h)]]
    if kind in ("circle", "ellipse"):
        rx, ry = (_length(a.get("r")),) * 2 if kind == "circle" else (_length(a.get("rx")), _length(a.get("ry")))
        t = 2 * np.pi * np.arange(ROUND) / ROUND
        return [(complex(_length(a.get("cx")), _length(a.get("cy"))) + rx * np.cos(t) + 1j * ry * np.sin(t)).tolist()]
    v = [float(x) for x in NUMBER.findall(a.get("points", ""))]
    p = [complex(*v[i:i + 2]) for i in range(0, len(v) - 1, 2)]
    return [p] if len(p) > 2 and (kind == "polygon" or p[0] == p[-1]) else []


def _inside(point: complex, ring: list[complex]) -> bool:
    c = np.asarray(ring) - point
    n = np.roll(c, -1)
    cross = (c.imag > 0) != (n.imag > 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        return bool((cross & (c.real - c.imag * (n.real - c.real) / (n.imag - c.imag) > 0)).sum() % 2)


def _area(ring) -> float:
    c = np.asarray(ring)
    return float((c.conj() * np.roll(c, -1)).imag.sum() / 2)


def joined(outer: list[complex], hole: list[complex]) -> list[complex]:
    """One outline around a shape with a hole: along the outside, through a cut without a width to the hole, and around it the other way."""
    if _area(outer) * _area(hole) > 0:
        hole = hole[::-1]
    o, h = np.asarray(outer), np.asarray(hole)
    i, k = np.unravel_index(np.abs(o[:, None] - h[None]).argmin(), (len(o), len(h)))
    return [*outer[:i + 1], *hole[k:], *hole[:k + 1], *outer[i:]]


def _whole(rings: list[list[complex]]) -> list[list[complex]]:
    """The pieces of one path: those within another one are holes in it."""
    out: list[list[complex]] = []
    outlines: list[list[complex]] = []
    for ring in sorted(rings, key=lambda r: -abs(_area(r))):
        i = next((i for i, o in enumerate(outlines) if _inside(ring[0], o)), None)
        if i is None:
            out.append(ring)
            outlines.append(ring)
        else:
            out[i] = joined(out[i], ring)
    return out


def _named(a: dict) -> str:
    name = a.get("inkscape:label") or a.get("data-name") or a.get("id") or ""
    return re.sub(r"_x([0-9A-Fa-f]{2,4})_", lambda m: chr(int(m[1], 16)), name).replace("_", " ").strip()  # Illustrator writes other letters that way


def _hidden(a: dict) -> bool:
    style = a.get("style", "").replace(" ", "")
    return a.get("display") == "none" or a.get("visibility") == "hidden" or "display:none" in style or "visibility:hidden" in style


def shapes(data: bytes) -> list:
    out: list[list] = []  # [name, its pieces, whether it is a rectangle]
    stack: list[tuple[np.ndarray, bool]] = [(np.eye(3), True)]  # where it lies, and whether it is seen
    title: list | None = None
    n = numbers = 0

    def begin(tag, a):
        nonlocal n, numbers, title
        tag = tag.rpartition(":")[2]
        n += 1
        if n > MOST_PARTS or len(stack) > DEEPEST:
            raise NotDrawn(f"The drawing is too large: at most {MOST_PARTS:,} parts")
        if n == 1 and tag != "svg":
            raise NotDrawn("This is no SVG")
        at, seen = stack[-1]
        seen = seen and tag not in UNSEEN and not _hidden(a)
        at = at @ _transform(a.get("transform", ""))
        if seen and tag == "use":
            raise NotDrawn("Shapes in it are copies (clones, symbols) of others. Make shapes of them first, in Inkscape with Edit, Clone, Unlink clone")
        if seen and tag in ("path", "rect", "circle", "ellipse", "polygon", "polyline"):
            numbers += len(a.get("d", "")) + len(a.get("points", ""))
            if numbers > 8 * MOST_NUMBERS:
                raise NotDrawn("The drawing is too large")
            rings = []
            for ring in _whole([r for r in _of(tag, a) if min(np.ptp(np.real(r)), np.ptp(np.imag(r))) > 0]):
                c = np.asarray(ring)
                rings.append((np.stack([c.real, c.imag, np.ones(len(c))], 1) @ at.T)[:, :2])
            if rings:
                out.append([_named(a), rings, tag == "rect"])
                stack.append((at, seen))
                return
        title = None
        if tag == "title" and len(stack) > 1 and out and kinds and kinds[-1] in ("path", "rect", "circle", "ellipse", "polygon", "polyline"):
            title = out[-1]
            title[0] = ""
        stack.append((at, seen))
    kinds: list[str] = []

    def started(tag, a):
        begin(tag, a)
        kinds.append(tag.rpartition(":")[2])

    def ended(_tag):
        nonlocal title
        title = None
        stack.pop()
        kinds.pop()

    def words(text):
        if title is not None:
            title[0] = (title[0] + text)[:200]

    def entity(name, _parameter, value, *_):
        raise NotDrawn(f"It has a name for something else in it ({name[:40]}). Save it once more as a plain SVG")
    parser = expat.ParserCreate()
    parser.StartElementHandler, parser.EndElementHandler, parser.CharacterDataHandler, parser.EntityDeclHandler = started, ended, words, entity
    try:
        parser.Parse(data, True)
    except expat.ExpatError as error:
        raise NotDrawn(f"The SVG is damaged: {error}") from None
    done = []
    corners = [c for _, rings, _ in out for c in rings]
    if len(out) > 1:  # a page drawn behind everything is no ROI
        low, high = np.min([c.min(0) for c in corners], 0), np.max([c.max(0) for c in corners], 0)
        out = [o for o in out if not (o[2] and np.allclose(o[1][0].min(0), low) and np.allclose(o[1][0].max(0), high))]
    for name, rings, _ in out:
        mark = name.lower().startswith("point ") or name.lower() in MARKS
        for c in rings:
            done.append((name.removeprefix("point ").removeprefix("Point ") or "ROI", [tuple((c.min(0) + c.max(0)) / 2)] if mark else c))
    return done
