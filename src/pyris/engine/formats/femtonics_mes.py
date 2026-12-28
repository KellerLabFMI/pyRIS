"""Femtonics .mes (MES up to version 7): a MATLAB file, of version 5 or 7.3 (HDF5).

DF<number> describes a measurement, with an entry for each image: its Type, the channel, and the name of the variable with the numbers (IMAGE). These have
the pixels of a line first, so they are [line, pixel] here.
  XY       an image for each entry, one after the other for each channel: z series, or single images
  FF       all images of a time series below each other in one variable, from line firstFramePos on
  Line2    line scan, a line for each time

Its y axis goes up unless HeightDirection says otherwise, so the first line is the lowest one.
"""

from __future__ import annotations

import io
import mmap
import re
import zlib
from collections import OrderedDict
from dataclasses import dataclass

import numpy as np

from .. import foreign
from .femtonics import line_height, line_note
from .other import SECONDS, UM, File, Part, names_of

HEAD = 128  # bytes before the first variable
COMPRESSED, MATRIX = 15, 14
NUMBERS = {1: "i1", 2: "u1", 3: "i2", 4: "u2", 5: "i4", 6: "u4", 7: "f4", 9: "f8"}
KEPT = 1 << 30  # bytes of unpacked variables that stay in memory
_MEASUREMENT = re.compile(r"DF\d+", re.IGNORECASE)


# ---------------------------------------------------------------------- the two kinds of MATLAB file
class _Version5:
    """scipy looks through the whole file for each variable. Here it is done once."""

    def __init__(self, path):
        with open(path, "rb") as f:
            self._bytes = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
        self._order = "<" if self._bytes[126:128] == b"IM" else ">"
        self._places, self._kept, at = {}, OrderedDict(), HEAD
        while at + 8 <= len(self._bytes):
            kind, size = self._tag(self._bytes, at)
            if kind not in (COMPRESSED, MATRIX) or at + 8 + size > len(self._bytes):
                break  # cut off
            name = self._name(at, kind, size)
            if name:
                self._places[name] = at, kind, size
            at += 8 + size

    def _tag(self, data, at: int) -> tuple[int, int]:
        kind, size = np.frombuffer(data, f"{self._order}u4", 2, at)
        return int(kind), int(size)

    def _elements(self, data):
        """(kind, first byte, bytes) of the parts of a variable."""
        at = 8
        while at + 8 <= len(data):
            kind, size = self._tag(data, at)
            if kind >> 16:  # up to 4 bytes, in the tag itself
                yield kind & 0xFFFF, at + 4, kind >> 16
                at += 8
            else:
                yield kind, at + 8, size
                at += 8 + (size + 7) // 8 * 8

    def _start(self, at, kind, size) -> bytes:
        """The first bytes of a variable: what it is, but not its numbers."""
        if kind == MATRIX:
            return self._bytes[at:at + 8 + min(size, 400)]
        return zlib.decompressobj().decompress(self._bytes[at + 8:at + 8 + min(size, 4000)], 400)

    def _name(self, at, kind, size) -> str:
        start = self._start(at, kind, size)
        for k, (_, first, n) in enumerate(self._elements(start)):
            if k == 2:
                return start[first:first + n].decode("latin-1")
        return ""

    def names(self) -> list[str]:
        return list(self._places)

    def entries(self, name: str) -> list[dict]:
        from scipy.io import loadmat
        at, _, size = self._places[name]
        found = loadmat(io.BytesIO(self._bytes[:HEAD] + self._bytes[at:at + 8 + size]), squeeze_me=True, struct_as_record=False)[name]
        return [_plain(x) for x in np.atleast_1d(found).ravel()]

    def _numbers(self, data) -> tuple[tuple, np.dtype, int]:
        """(shape, their type, first byte) of [line, pixel]."""
        parts = [p for p, _ in zip(self._elements(data), range(4))]
        shape = np.frombuffer(data, f"{self._order}i4", parts[1][2] // 4, parts[1][1])
        dtype = np.dtype(NUMBERS[parts[3][0]]).newbyteorder(self._order)
        return (int(np.prod(shape[1:])), int(shape[0])), dtype, parts[3][1]

    def shape(self, name: str) -> tuple[tuple, np.dtype]:
        """Without unpacking it."""
        return self._numbers(self._start(*self._places[name]))[:2]

    def image(self, name: str) -> np.ndarray:
        """[line, pixel]"""
        if name in self._kept:
            self._kept.move_to_end(name)
            return self._kept[name]
        at, kind, size = self._places[name]
        data = memoryview(self._bytes)[at:at + 8 + size] if kind == MATRIX else zlib.decompress(self._bytes[at + 8:at + 8 + size])
        shape, dtype, first = self._numbers(data)
        image = np.frombuffer(data, dtype, shape[0] * shape[1], first).reshape(shape)
        if kind == COMPRESSED:
            self._kept[name] = image
            while len(self._kept) > 1 and sum(a.nbytes for a in self._kept.values()) > KEPT:
                self._kept.popitem(last=False)
        return image

    def close(self) -> None:
        self._kept.clear()  # the file itself: with the last image that still looks into it


class _Version7:
    def __init__(self, path):
        import hdf5plugin  # noqa: F401  registers its filters
        self._h5 = foreign.open_h5(path)

    def names(self) -> list[str]:
        return [k for k in self._h5 if not k.startswith("#")]

    def _value(self, x):
        import h5py
        if isinstance(x, h5py.Group):
            return {k: self._value(v) for k, v in x.items()}
        if x.attrs.get("MATLAB_empty"):
            return ""
        if x.dtype == h5py.ref_dtype:
            found = [self._value(self._h5[r]) for r in x[()].ravel()]
            return found[0] if len(found) == 1 else found
        if x.dtype.kind == "u" and _is_letters(x):
            return "".join(map(chr, x[()].T.ravel()))
        return np.squeeze(x[()].T)

    def entries(self, name: str) -> list[dict]:
        import h5py
        group = self._h5[name]
        if not isinstance(group, h5py.Group):
            raise ValueError(f"{name} is no description")
        several = [v.size for v in group.values() if isinstance(v, h5py.Dataset) and v.dtype == h5py.ref_dtype]
        if len(several) < len(group):  # one entry, with the values themselves
            return [self._value(group)]
        return [{k: self._value(self._h5[v[()].ravel()[i]]) for k, v in group.items()} for i in range(min(several))]

    def shape(self, name: str) -> tuple[tuple, np.dtype]:
        image = self._h5[name]
        if image.ndim != 2:
            raise ValueError(f"{name} is no image")
        return image.shape, image.dtype

    def image(self, name: str):
        return self._h5[name]

    def close(self) -> None:
        self._h5.close()


def _is_letters(x) -> bool:
    kind = x.attrs.get("MATLAB_class", b"")
    return (kind.decode() if isinstance(kind, bytes) else str(kind)) == "char"


def _plain(x):
    if hasattr(x, "_fieldnames"):
        return {k: _plain(getattr(x, k)) for k in x._fieldnames}
    return x


# ---------------------------------------------------------------------- what is in it
def _word(entry: dict, key: str) -> str:
    value = entry.get(key)
    return value.strip() if isinstance(value, str) else ""


def _number(entry, key: str, other: float = 0.0) -> float:
    try:
        value = float(np.ravel(entry[key])[0])
    except (KeyError, IndexError, TypeError, ValueError):
        return other
    return value if np.isfinite(value) else other


@dataclass
class _Images:
    """Part.where"""

    names: list  # [channel][image]: the variable. Of FF and line scans only one image
    first: int = 0  # line of the first image in it
    lines: bool = False
    up: bool = True


class Mes(File):
    by_lines = True

    def __init__(self, path):
        super().__init__(path)
        with open(path, "rb") as f:
            head = f.read(HEAD)
        if len(head) < HEAD or not head.startswith(b"MATLAB"):
            raise ValueError(f"{self.path.name} is not a file of MES.")
        self._file = _Version7(path) if head.startswith(b"MATLAB 7.3") else _Version5(path)
        there, odd = set(self._file.names()), []
        for name in sorted((n for n in there if _MEASUREMENT.fullmatch(n)), key=lambda n: int(n[2:])):
            try:
                entries = [e for e in self._file.entries(name) if isinstance(e, dict) and self._variable(e) in there]
                self.parts += self._parts(name, entries)
            except (KeyError, ValueError, TypeError, IndexError, zlib.error, OSError):
                odd.append(name)
        if not self.parts:
            raise ValueError(f"{self.path.name} has no images that can be shown.")
        for p in self.parts:
            p.notes += [f"cannot be read: {', '.join(odd)}"] * bool(odd)
        self.ready()

    @staticmethod
    def _variable(entry) -> str:
        return _word(entry, "IMAGE") or _word(entry, "ImageName")

    def _parts(self, name: str, entries: list[dict]) -> list[Part]:
        if not entries:
            return []
        kind = _word(entries[0], "Type")
        if kind == "FF" or kind.startswith("Line"):
            size = self._file.shape(self._variable(entries[0]))
            alike = [e for e in entries if _word(e, "Type") == kind and self._file.shape(self._variable(e)) == size]
            rest = [e for e in entries if _word(e, "Type") != kind]  # the image on which the lines or the field were chosen
            return [self._series(name, kind, alike, size), *(self._images(f"{name} reference", rest) if rest else [])]
        return self._images(name, entries)

    def _about(self, name: str, entry: dict) -> tuple[str, float, bool]:
        """(name of the measurement, size of a pixel in x, the first line is the lowest one)"""
        words = " ".join(filter(None, (name, _word(entry, "Context"), _word(entry, "Comment").partition("\n")[0].strip())))
        return words, _number(entry, "WidthStep") * UM.get(_word(entry, "WidthUnit").lower(), 0.0), _word(entry, "HeightDirection").lower() != "reverse"

    def _series(self, name: str, kind: str, entries: list[dict], size) -> Part:
        first, ((total, w), dtype) = entries[0], size
        words, um, up = self._about(name, first)
        channels = names_of([_word(e, "Channel") for e in entries], len(entries))
        where = [[self._variable(e)] for e in entries]
        if kind != "FF":
            step = _number(first, "HeightStep") * SECONDS.get(_word(first, "HeightUnit").lower() or "ms", 0.0)
            return Part(line_height(w), w, dtype, channels, f"{words} lines", total, 1, (um, um), hz=1 / step if step > 0 else 0.0, notes=[line_note(w)],
                        where=_Images(where, lines=True))
        folded = first["FoldedFrameInfo"]
        h, start, step = int(_number(folded, "numFrameLines")), int(_number(folded, "firstFramePos", 1)) - 1, _number(folded, "frameTimeLength") / 1000
        times = min(int(_number(folded, "numFrames")), (total - start) // h) if h > 0 else 0
        if times < 1 or start < 0:
            raise ValueError("no whole image")
        y = _number(first, "HeightStep") * UM.get(_word(first, "HeightUnit").lower(), 0.0)  # often it is the time of a line
        return Part(h, w, dtype, channels, words, times, 1, (um, y), hz=1 / step if step > 0 else 0.0, where=_Images(where, start, up=up))

    def _images(self, name: str, entries: list[dict]) -> list[Part]:
        channels: dict[str, list] = {}
        for e in entries:
            channels.setdefault(_word(e, "Channel"), []).append(e)
        n, first = min(map(len, channels.values())), entries[0]
        shapes = {self._file.shape(self._variable(e)) for some in channels.values() for e in some[:n]}
        if len(shapes) > 1:
            raise ValueError("images of several sizes")
        ((h, w), dtype), = shapes
        words, um, up = self._about(name, first)
        z = np.array([_number(e, "Zlevel", np.nan) for e in next(iter(channels.values()))[:n]])
        step = float(np.median(np.diff(z))) if n > 1 else 0.0  # up is above 0
        step = step if np.isfinite(step) else _number(first, "D3Step") * UM.get(_word(first, "D3Unit").lower(), 0.0)
        stack = n > 1 and (step != 0 or _word(first, "D3Name").lower().startswith("z") or "stack" in _word(first, "Context").lower())
        y = _number(first, "HeightStep") * UM.get(_word(first, "HeightUnit").lower(), 0.0)
        return [Part(h, w, dtype, names_of(list(channels), len(channels)), words, 1 if stack else n, n if stack else 1, (um, y),
                     -step if stack else 0.0, where=_Images([[self._variable(e) for e in some[:n]] for some in channels.values()], up=up))]

    def plane(self, part, channel, time, depth, y0, y1):
        where: _Images = part.where
        names = where.names[channel]
        image = self._file.image(names[time + depth] if len(names) > 1 else names[0])
        if where.lines:
            return np.repeat(np.asarray(image[time])[None], y1 - y0, 0)
        first = where.first + (time * part.height if len(names) == 1 else 0)
        if not where.up:
            return image[first + y0:first + y1]
        return image[first + part.height - y1:first + part.height - y0][::-1]

    def close(self):
        self._file.close()


def open_file(path) -> File:
    return Mes(path)
