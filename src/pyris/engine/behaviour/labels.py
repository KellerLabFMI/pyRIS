"""Images in which somebody clicked body parts. They serve twice: the body parts are found again by their look (clicked.py), and a network can be
trained with them on another computer (training.py).

A folder holds the images as .png and the places in CollectedData_pyRIS.csv, in the form of DeepLabCut: copied into the folder labeled-data
of a project, both can be used there as they are. Places are in pixels, the middle of the first pixel is 0. An image comes into the table once; its
line says where each body part is, or nothing where it cannot be seen.

tools/deeplabcut/ uses this file on the computer that trains: only numpy is imported here.
"""

from __future__ import annotations

import csv
import io
import re
import struct
import zlib
from pathlib import Path

import numpy as np

from .. import savefile

SCORER = "pyRIS"
TABLE = f"CollectedData_{SCORER}.csv"
COMMON = ("snout", "whiskers", "eye", "left_ear", "right_ear", "left_front_paw", "right_front_paw", "left_hind_paw", "right_hind_paw", "back",
          "tail_base", "tail_tip")  # names to choose from
Points = dict[str, tuple[float, float]]
_HEAD = b"\x89PNG\r\n\x1a\n"


def part_name(words: str) -> str:
    """A name for a body part as DeepLabCut and the files with the points can take it. ValueError if nothing is left of it."""
    name = re.sub(r"[^\w-]+", "_", str(words).strip()).strip("_")
    if not name:
        raise ValueError("Give the body part a name with letters or digits.")
    return name[:40]


# ------------------------------------------------------------------ images
def png(image: np.ndarray) -> bytes:
    """An image of grey values, uint8 [rows x columns]."""
    if image.dtype != np.uint8 or image.ndim != 2:
        raise ValueError(f"{image.dtype} {image.shape} is not an image of the behaviour camera")
    h, w = image.shape
    rows = np.zeros((h, w + 1), np.uint8)  # each begins with 0: the values are as they are
    rows[:, 1:] = image

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return _HEAD + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows.tobytes(), 3)) + chunk(b"IEND", b"")


def read_png(file) -> np.ndarray:
    """An image that png() made. ValueError for one that another program has written in another way."""
    data, at, size, packed = Path(file).read_bytes(), len(_HEAD), None, b""
    while data.startswith(_HEAD) and at + 12 <= len(data):
        length, kind = struct.unpack(">I4s", data[at:at + 8])
        part = data[at + 8:at + 8 + length]
        if kind == b"IHDR":
            size = struct.unpack(">IIBBBBB", part)
        elif kind == b"IDAT":
            packed += part
        at += length + 12
    if size is not None and size[2:] == (8, 0, 0, 0, 0) and packed:
        try:
            rows = np.frombuffer(zlib.decompress(packed), np.uint8).reshape(size[1], size[0] + 1)
        except (zlib.error, ValueError):
            rows = None
        if rows is not None and not rows[:, 0].any():
            return rows[:, 1:].copy()
    raise ValueError(f"{Path(file).name} is not an image that pyRIS has saved")


# ------------------------------------------------------------------ the folder
def _parts(labels: dict[str, Points]) -> list[str]:
    return list(dict.fromkeys(p for points in labels.values() for p in points))


class Labels:
    def __init__(self, folder):
        self.folder = Path(folder)

    def read(self) -> dict[str, Points]:
        """{image file: {body part: (x, y)}}, in the order in which they were clicked."""
        try:
            text = (self.folder / TABLE).read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        lines = list(csv.reader(io.StringIO(text)))
        if len(lines) < 3 or lines[1][0] != "bodyparts" or lines[2][0] != "coords":
            raise ValueError(f"{self.folder / TABLE} is not a table of DeepLabCut")
        first = next((k for k, v in enumerate(lines[2]) if v == "x"), 3)
        parts = lines[1][first::2]
        out: dict[str, Points] = {}
        for line in lines[3:]:
            if line:
                places = [(float(x), float(y)) if x and y else None for x, y in zip(line[first::2], line[first + 1::2])]
                out[re.split(r"[\\/]", line[first - 1])[-1]] = {p: at for p, at in zip(parts, places) if at is not None}
        return out

    def parts(self) -> list[str]:
        """The body parts that were clicked in any of the images."""
        return _parts(self.read())

    def _write(self, labels: dict[str, Points]) -> None:
        parts = _parts(labels)
        text = io.StringIO()
        table = csv.writer(text, lineterminator="\r\n")
        for words, what in (("scorer", [SCORER] * 2 * len(parts)), ("bodyparts", [p for p in parts for _ in "xy"]), ("coords", ["x", "y"] * len(parts))):
            table.writerow([words, "", "", *what])
        for file, points in labels.items():
            table.writerow(["labeled-data", self.folder.name, file, *(f"{v:.2f}" if v is not None else "" for p in parts for v in points.get(p, (None, None)))])
        self.folder.mkdir(parents=True, exist_ok=True)
        savefile.write_text(self.folder / TABLE, text.getvalue(), newline="")

    def put(self, file: str, points: Points, image: np.ndarray | None = None) -> None:
        """The body parts of one image, instead of those that it had. image: needed only for a new one."""
        labels = self.read()
        if image is not None and not (self.folder / file).exists():
            savefile.write_bytes(self.folder / file, png(image))
        elif not (self.folder / file).exists():
            raise ValueError(f"There is no image {file}.")
        labels[file] = {part_name(p): (float(x), float(y)) for p, (x, y) in points.items()}
        self._write(labels)

    def remove(self, file: str) -> None:
        labels = self.read()
        if labels.pop(file, None) is not None:
            self._write(labels)
        (self.folder / file).unlink(missing_ok=True)

    def rename(self, old: str, new: str) -> None:
        """A body part, in all images. ValueError if there is one with the new name."""
        new, labels = part_name(new), self.read()
        if new != old and new in _parts(labels):
            raise ValueError(f"There is a body part {new.replace('_', ' ')} already.")
        self._write({file: {(new if p == old else p): at for p, at in points.items()} for file, points in labels.items()})

    def forget(self, part: str) -> None:
        """A body part, in all images. The images stay."""
        self._write({file: {p: at for p, at in points.items() if p != part} for file, points in self.read().items()})

    def image(self, file: str) -> np.ndarray:
        return read_png(self.folder / file)

    def looks(self, parts, most: int, without: str = "") -> dict[str, list[tuple[np.ndarray, float, float]]]:
        """For clicked.py: of each body part the newest images in which it was clicked, at most so many."""
        out: dict[str, list] = {p: [] for p in parts}
        for file, points in reversed(self.read().items()):
            wanted = [p for p in out if p in points and len(out[p]) < most and file != without]
            if wanted:
                try:
                    image = self.image(file)
                except (OSError, ValueError):
                    continue  # it was deleted, or changed with another program
                for p in wanted:
                    out[p].append((image, *points[p]))
        return {p: looks for p, looks in out.items() if looks}
