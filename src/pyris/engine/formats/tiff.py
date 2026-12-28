"""TIFF of any kind, with the package tifffile (Christoph Gohlke, BSD-3-Clause): OME-TIFF (also in several files, as of Bruker), ImageJ, ScanImage, Zeiss
.lsm, MetaMorph .stk, Micro-Manager, plain ones; compressed or not. Numbered files with one image each are one time series."""

from __future__ import annotations

import html
import os
import re
from pathlib import Path

import numpy as np
import tifffile

from .. import foreign
from . import _NUMBER
from .other import LARGEST, SECONDS, UM, File, Part, layers_of, names_of

NUMBERED = 10  # so many files with names that differ only in their number are taken for one recording
SLICES = 200  # so many "slices" of ImageJ with no step in z are taken for times: it calls images so if nobody has told it what they are
COARSE_UM = 50.0  # a pixel as large as this comes from a resolution for printing
_OME_NAMES = re.compile(r"""\bFileName\s*=\s*(?:"([^"]*)"|'([^']*)')""")
_OME_SIZE = re.compile(r'\bSize[TZC]="(\d+)"')


def numbered(path) -> list[Path]:
    """This file and those beside it whose names have another number at the same place, in the order of the numbers."""
    path = Path(path)
    mark = _NUMBER.search(path.stem)
    if mark is None:
        return [path]
    before, after = path.stem[:mark.start()], path.stem[mark.end():] + path.suffix
    out = []
    for e in os.scandir(path.parent):
        name = e.name
        if name.startswith(before) and name.endswith(after) and (number := name[len(before):len(name) - len(after)]).isdecimal():
            out.append((int(number), name))
    return [path.parent / name for _, name in sorted(out)]


def several_images(path) -> tuple[bool, bool]:
    """(the file belongs to more than one image, it has only one itself). Looks only at its beginning."""
    try:
        with tifffile.TiffFile(path) as tif:
            page = tif.pages.first
            try:
                one = tif.pages[1] is None
            except IndexError:
                one = True
            if not one:
                return True, False
            if tif.is_ome:
                return any(int(n) > 1 for n in _OME_SIZE.findall(page.description)), True
            if tif.is_imagej:
                return int((tif.imagej_metadata or {}).get("images", 1)) > 1, True
            return page.ndim > 2 and page.samplesperpixel == 1 or bool(tif.is_stk), True
    except Exception:  # whatever is wrong with it: it is not listed
        return False, False


def _in_a_circle(tif) -> bool:
    """Each image says where the next one is. In a damaged file that can be one before it, and tifffile would go on until the memory is full."""
    n = 64
    while True:
        try:
            tif.pages[n]  # finds all before it
        except IndexError:
            break
        except Exception:
            pass  # damaged itself, but its place is known
        if len(set(tif.pages._offsets)) < len(tif.pages._offsets):
            return True
        n *= 2
    return len(set(tif.pages._offsets)) < len(tif.pages._offsets)


def _open(path) -> tifffile.TiffFile:
    """An OME-TIFF can name others that belong to it. If one of them is not beside it, only this file is read."""
    tif = tifffile.TiffFile(path)
    if _in_a_circle(tif):
        tif.close()
        raise ValueError(f"{Path(path).name} is damaged: its list of images does not end.")
    if tif.is_ome:
        about = tif.pages.first.description
        names = [html.unescape(a or b) for a, b in _OME_NAMES.findall(about)]
        if "<!ENTITY" in about or not all(map(foreign.is_inside, names)):
            tif.close()
            return tifffile.TiffFile(path, _multifile=False)
    return tif


def _step(series, axis: str, units: dict) -> float:
    unit = str(series.coord_units.get(axis, "")).strip()
    if series.kind == "scanimage":
        unit = "s" if axis == "T" else "um"
    return float(series.coord_scales.get(axis, 0.0)) * units.get(unit, units.get(unit.lower(), 0.0))


class _Images:
    """A series of the file: any image by its place in all dimensions."""

    def __init__(self, series):
        self.series, self.dims, self.shape = series, list(series.dims), list(series.shape)
        page = series.keyframe
        self.lead = len(self.dims) - page.ndim
        self.count = self.shape[:self.lead]  # of the dimensions that go from page to page
        self.discarded = 0  # images at the end of each volume that are not kept
        flat = self.dims[-2:] == ["Y", "X"] or self.dims[-3:] == ["Y", "X", "S"]
        self.offset = series.dataoffset if flat and series.transform is None and not series.is_multifile else None
        self.dtype = np.dtype(series.dtype)
        self.stored = self.dtype.newbyteorder(page.parent.byteorder)

    def read(self, at: dict, y0: int, y1: int, file) -> np.ndarray:
        """All lines, unless they are one after the other in the file."""
        if self.offset is not None:
            k = self.dims.index("Y")
            line = int(np.prod(self.shape[k + 1:]))
            start = (int(np.ravel_multi_index([at.get(d, 0) for d in self.dims[:k]], self.shape[:k])) if k else 0) * self.shape[k] + y0
            file.seek(self.offset + start * line * self.stored.itemsize)
            data = file.read((y1 - y0) * line * self.stored.itemsize)
            return np.frombuffer(data, self.stored).reshape(y1 - y0, *self.shape[k + 1:])
        number = int(np.ravel_multi_index([at.get(d, 0) for d in self.dims[:self.lead]], self.count)) if self.lead else 0
        page = self.series[number]
        if page is None:
            return np.zeros([n for d, n in zip(self.dims, self.shape) if d in "YXS"], self.dtype)
        image, dims = page.asarray(), self.dims[self.lead:]
        if self.series.transform is not None:
            image = self.series.transform(image)
        image = image[tuple(slice(None) if d in "YXS" else at.get(d, 0) for d in dims)]
        return np.moveaxis(image, 0, -1) if "S" in dims and dims.index("S") < dims.index("Y") else image


class Tiff(File):
    def __init__(self, path):
        super().__init__(path)
        self._tif, self._raw = _open(path), None
        series = [s for s in self._tif.series if {"Y", "X"} <= set(s.dims)]
        for k, one in enumerate(series):
            whole = one
            for one in whole.levels:  # each is smaller than the one before
                if np.prod([n for d, n in zip(one.dims, one.shape) if d in "YX"]) <= LARGEST:
                    break
            images = _Images(one)
            unknown = next((d for d in images.dims if d[0] in "IQ"), None)
            if unknown and "T" not in images.dims:  # the file does not say of what it has so many
                images.dims[images.dims.index(unknown)] = "T"
            slices = whole.kind == "imagej" and "T" not in images.dims and "Z" in images.dims and images.shape[images.dims.index("Z")] > SLICES and \
                "spacing" not in (self._tif.imagej_metadata or {})
            if slices:
                images.dims[images.dims.index("Z")] = "T"
            hz, step_um = 1 / t if (t := _step(whole, "T", SECONDS)) > 0 else 0.0, _step(whole, "Z", UM)
            names, about = self._channels(whole)
            if whole.kind == "scanimage":
                hz = self._volumes(images, about, hz)
            sizes = dict(zip(images.dims, images.shape))
            um, notes = [_step(whole, a, UM) for a in "XY"], []
            if one is not whole:
                smaller = dict(zip(whole.dims, whole.shape))["X"] / sizes["X"]
                um, notes = [v * smaller for v in um], [f"shown at 1/{smaller:.3g} of its size"]
            if slices:
                notes.append("the file names no step in z, so its images are taken for times")
            if max(um) > COARSE_UM and whole.kind not in ("ome", "imagej", "scanimage"):
                um = [0.0, 0.0]
            samples = sizes.get("S", 1)
            times, depths = sizes.get("T", 1), sizes.get("Z", 1) - images.discarded
            order = [d for d in images.dims if d in ("T", "Z") and sizes[d] > 1]
            for words, more in layers_of(sizes, "TZCYXS"):
                name = ", ".join(filter(None, ((whole.name or f"series {k + 1}") if len(series) > 1 else "", words)))
                self.parts.append(Part(sizes["Y"], sizes["X"], images.dtype, names_of(names, sizes.get("C", 1), samples), name, times, depths, tuple(um), step_um, hz,
                                       samples, first_all_times=whole.kind == "scanimage" and order == ["Z", "T"], notes=notes, where=(images, more)))
        if not self.parts:
            raise ValueError(f"{self.path.name} has no images.")
        self.by_lines = all(p.where[0].offset is not None for p in self.parts)
        self.ready()

    def _channels(self, series) -> tuple[list, dict]:
        """(their names, settings of ScanImage)"""
        about = {}
        if series.kind == "scanimage":
            about = (self._tif.scanimage_metadata or {}).get("FrameData") or {}
            saved, names = about.get("SI.hChannels.channelSave", 1), about.get("SI.hChannels.channelName") or []
            saved = [int(np.ravel(c)[0]) for c in saved] if isinstance(saved, list) else [int(saved)]
            return [str(names[c - 1]) if isinstance(names, list) and 0 < c <= len(names) else f"channel {c}" for c in saved], about
        if series.kind == "ome" and len(found := re.findall(r"<Channel\b[^>]*>", self._tif.ome_metadata or "")) == dict(zip(series.dims, series.shape)).get("C", 1):
            return [name[1] if (name := re.search(r'\bName="([^"]*)"', one)) else "" for one in found], about
        names = series.coords.get("C")
        if names is not None and np.asarray(names).dtype.kind in "UO":
            return [str(n) for n in names], about
        return [], about

    @staticmethod
    def _volumes(images: _Images, about: dict, hz: float) -> float:
        """A fast z scan (piezo): the images of a volume follow each other, some more at its end while the piezo goes back. Gives the volumes per second."""
        each = about.get("SI.hFastZ.numFramesPerVolume")
        back = about.get("SI.hFastZ.numDiscardFlybackFrames") or 0
        total = int(np.prod([n for d, n in zip(images.dims, images.count) if d in ("Z", "T")]))
        if not about.get("SI.hFastZ.enable") or not isinstance(each, (int, float)) or not 1 < each <= total:
            return hz
        each, k = int(each), images.lead
        channels = images.count[images.dims.index("C")] if "C" in images.dims[:k] else 1
        images.dims[:k], images.shape[:k], images.count = ["T", "Z", "C"], [total // each, each, channels], [total // each, each, channels]
        images.lead = 3
        images.discarded = int(back) if about.get("SI.hFastZ.discardFlybackFrames") and back < each else 0
        return hz / each

    def plane(self, part, channel, time, depth, y0, y1):
        images, more = part.where
        if self._raw is None:
            self._raw = open(self.path, "rb", buffering=0)
        return images.read({**more, "T": time, "Z": depth, "C": channel // part.samples}, *((y0, y1) if self.by_lines else (0, part.height)), self._raw)

    def close(self):
        if self._raw is not None:
            self._raw.close()
        self._tif.close()


class Numbered(File):
    """Files with one image each."""

    def __init__(self, path, paths):
        super().__init__(path)
        self._paths = paths
        with _open(path) as tif:
            page = tif.pages.first
            samples = page.shape[2] if page.axes == "YXS" else 1
            um = [_step(tif.series[0], a, UM) for a in "XY"]
            self.parts = [Part(*page.shape[:2], page.dtype, names_of([], 1, samples), "", len(paths), um=tuple(um) if max(um) <= COARSE_UM else (0.0, 0.0),
                               samples=samples, notes=[f"{len(paths):,} files with one image each"])]
        self.ready()

    def plane(self, part, channel, time, depth, y0, y1):
        with _open(self._paths[time]) as tif:
            image = tif.asarray()
        if image.shape[:2] != (part.height, part.width):
            raise ValueError(f"{self._paths[time].name} has another size than {self.path.name}")
        return image


def open_file(path) -> File:
    file = Tiff(path)
    p = file.parts[0]
    if len(file.parts) == 1 and p.times * p.depths == 1 and len(p.channels) == p.samples and len(paths := numbered(path)) >= NUMBERED:
        file.close()
        return Numbered(path, paths)
    return file
