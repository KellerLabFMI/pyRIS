"""Reads the places that the program Iris saved for a mouse (its POI navigator). Nothing is written.

  <mouse>/<list>                               text, no extension; the name is a date (yymmdd)
  <mouse>/<list>_snapshots/<list>-<row>.tif    one image for each row, 16 bit, with the lines of the flyback

A list has 20 rows of 8 columns with tabs between: X, Y, Z, the same three relative to the origin, date and time, note; * stands for
empty. The first row is the origin. The relative columns are not used: those of a row that was saved before the origin was set, or
before it was set anew, count from somewhere else.
"""

from __future__ import annotations

import datetime
import os
import re
import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np

LIST = re.compile(r"\d{6}")


@dataclass
class Row:
    number: int  # 0: the origin
    name: str
    x: float  # µm from the origin, as pyRIS counts
    y: float
    z: float
    saved: str
    note: str
    image: np.ndarray | None


def lists(folder) -> list[Path]:
    """The lists in the folder of a mouse, the newest first."""
    try:
        return [Path(e.path) for e in sorted(os.scandir(folder), key=lambda e: e.name, reverse=True) if LIST.fullmatch(e.name) and e.is_file()]
    except FileNotFoundError:
        return []


def read(path, directions: dict) -> list[Row]:
    """directions: {"x": "same" | "opposite", ...}: does the axis of pyRIS count like the one of Iris?"""
    path = Path(path)
    signs = {a: {"same": 1.0, "opposite": -1.0}.get(directions.get(a)) for a in "xyz"}
    if None in signs.values():
        missing = ", ".join(a for a, v in signs.items() if v is None)
        raise RuntimeError(f"Program settings, Subject folder: first enter whether {missing} count in the same direction in Iris and in pyRIS.")
    rows, names, base = [], {"Origin"}, None
    for number, line in enumerate(path.read_text(encoding="cp1252").splitlines()):
        cells = [c.strip() for c in line.split("\t")]
        if len(cells) < 8 or cells[0] in ("*", ""):
            if number == 0:
                raise ValueError(f"{path.name}: its first row, the origin, is empty.")
            continue
        try:
            at = np.array([float(c) for c in cells[:3]])
        except ValueError:
            raise ValueError(f"{path.name}: row {number + 1} has no position.") from None
        base = at if base is None else base
        try:
            saved = datetime.datetime.strptime(cells[6], "%m/%d/%Y %I:%M:%S %p").strftime("%Y-%m-%d %H:%M")
        except ValueError:
            saved = ""
        note = "" if cells[7] == "*" else cells[7]
        wish = note if number and note else f"ROI{number}" if number else "Origin"
        name, n = wish, 2
        while number and name in names:
            name, n = f"{wish} ({n})", n + 1
        names.add(name)
        x, y, z = ((at - base) * [signs[a] for a in "xyz"]).tolist()
        rows.append(Row(number, name, x, y, z, saved, note, _image(path, number)))
    if not rows:
        raise ValueError(f"{path.name} is no list of places.")
    return rows


def _image(path: Path, number: int) -> np.ndarray | None:
    try:
        return read_tiff(path.with_name(f"{path.name}_snapshots") / f"{path.name}-{number}.tif")
    except (OSError, ValueError, KeyError, struct.error):
        return None  # the place can be used without it


def read_tiff(path) -> np.ndarray:
    """An image of Iris: one page of 16 bit values, not compressed. Iris adds 32768 to the measured values."""
    data = Path(path).read_bytes()
    order = {b"II": "<", b"MM": ">"}.get(data[:2])
    if order is None or struct.unpack(order + "H", data[2:4]) != (42,):
        raise ValueError(f"{Path(path).name} is no TIFF file")
    at = struct.unpack(order + "I", data[4:8])[0]
    tags = {}
    for k in range(struct.unpack(order + "H", data[at:at + 2])[0]):
        tag, kind, count, value = struct.unpack(order + "HHI4s", data[at + 2 + 12 * k:at + 14 + 12 * k])
        code = {3: "H", 4: "I"}.get(kind)
        if code:
            size = struct.calcsize(code) * count
            where = value if size <= 4 else data[struct.unpack(order + "I", value)[0]:]
            tags[tag] = struct.unpack(order + code * count, where[:size])
    w, h = tags[256][0], tags[257][0]
    if tags.get(258, (1,)) != (16,) or tags.get(259, (1,)) != (1,):
        raise ValueError(f"{Path(path).name} is not an uncompressed 16 bit image")
    body = b"".join(data[a:a + n] for a, n in zip(tags[273], tags[279]))
    image = np.frombuffer(body, order + "u2", w * h).reshape(h, w).astype(np.int32) - 32768
    return np.clip(image, 0, None).astype(np.uint16)
