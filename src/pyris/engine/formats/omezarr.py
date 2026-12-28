"""OME-Zarr (OME-NGFF 0.1 to 0.5): a folder .zarr with the images in small pieces. It is one recording, opened with the folder, or with a file at its top.

The package zarr reads the pieces. Zarr can also have them packed in ways that run a program when they are read (pickle): only the usual ones for
numbers are allowed, and that is looked up before the package sees the file.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .. import foreign
from .extra import library
from .other import LARGEST, SECONDS, UM, File, Part, layers_of, names_of

ABOUT = ("zarr.json", ".zattrs", ".zgroup")  # at the top of it
MOST_ABOUT = 1 << 26  # bytes
MOST_IMAGES = 500  # positions, series, fields of a plate
PACKED = {"blosc", "zlib", "gzip", "zstd", "lz4", "bz2", "lzma", "shuffle", "delta", "bitround", "fixedscaleoffset", "quantize", "packbits", "crc32", "crc32c", "adler32",
          "fletcher32", "bytes", "endian", "transpose", "sharding_indexed", "astype"}
UNITS = {**UM, "micrometers": 1.0, "nanometers": 1e-3, "millimeters": 1e3}


def _read(path: Path) -> dict:
    try:
        if path.stat().st_size > MOST_ABOUT:
            raise ValueError(f"{path.name} is too large.")
        about = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (ValueError, RecursionError) as error:
        raise ValueError(f"{path.name} is damaged: {foreign.words(error)[:200]}") from None
    return about if isinstance(about, dict) else {}


def _attributes(folder: Path) -> dict:
    about = _read(folder / "zarr.json").get("attributes") or _read(folder / ".zattrs")
    return about.get("ome") if isinstance(about.get("ome"), dict) else about


def _inside(folder: Path, name) -> Path:
    """A part of the folder that it names itself."""
    parts = [p for p in str(name).split("/") if p]
    if not parts or not all(foreign.is_name(p) for p in parts):
        raise ValueError(f"it names a part outside of itself: {foreign.words(name)[:100]}")
    out = folder.joinpath(*parts)
    if not out.resolve().is_relative_to(folder.resolve()):
        raise ValueError(f"a part of it lies elsewhere: {foreign.words(name)[:100]}")
    return out


def _ways(about) -> set[str]:
    """How the numbers are packed, also inside of shards."""
    out = set()
    for codec in about if isinstance(about, list) else [about]:
        if codec is None:
            continue
        if not isinstance(codec, dict):
            raise ValueError("how its numbers are packed is not known")
        out.add(str(codec.get("id") or codec.get("name")).removeprefix("numcodecs.").lower())
        inner = codec.get("configuration") or {}
        for name in ("codecs", "index_codecs"):
            if inner.get(name):
                out |= _ways(inner[name])
    return out


def _array(folder: Path):
    """The zarr.Array in this folder."""
    new, old = _read(folder / "zarr.json"), _read(folder / ".zarray")
    if new and old or not new and not old:
        raise ValueError(f"{folder.name} is no image of Zarr")
    ways = _ways(new.get("codecs")) if new else _ways(old.get("compressor")) | _ways(old.get("filters") or [])
    if ways - PACKED or new.get("storage_transformers"):
        raise ValueError(f"its numbers are packed in a way that pyRIS does not open: {', '.join(sorted(foreign.words(w) for w in ways - PACKED))}")
    if new and not isinstance(new.get("data_type"), str) or old and not isinstance(old.get("dtype"), str) or old and old["dtype"].lstrip("<>|=")[:1] not in ("u", "i", "f", "b"):
        raise ValueError("it holds no plain numbers")
    out = library("zarr").open_array(str(folder), mode="r", zarr_format=3 if new else 2)
    if out.dtype.kind not in "uifb":
        raise ValueError("it holds no plain numbers")
    return out


def _axes(about: dict, count: int) -> list[tuple[str, str]]:
    """(name, unit) of each dimension."""
    axes = [(str(a.get("name")), str(a.get("unit") or "")) if isinstance(a, dict) else (str(a), "") for a in about.get("axes") or list("tczyx"[-count:])]
    names = [n for n, _ in axes]
    if len(axes) != count or len(set(names)) < count or not {"x", "y"} <= set(names):
        raise ValueError(f"its dimensions are not known: {', '.join(map(foreign.words, names))[:100]}")
    return axes


def _scale(*places, count: int) -> list[float]:
    out = [1.0] * count
    for place in places:
        for t in place.get("coordinateTransformations") or ():
            s = t.get("scale") if t.get("type") == "scale" else None
            if isinstance(s, list) and len(s) == count:
                out = [a * float(b) for a, b in zip(out, s)]
    return out


class ZarrFile(File):
    def __init__(self, path):
        super().__init__(path)
        images = _images(self.path)
        if not images:
            raise ValueError(f"{self.path.name} has no images of OME-Zarr.")
        for name, folder in images[:MOST_IMAGES]:
            self.parts += self._parts(name if len(images) > 1 else "", folder)
        if len(images) > MOST_IMAGES:
            self.parts[0].notes.append(f"only the first {MOST_IMAGES} of its {len(images):,} images are shown")
        self.ready()

    def _parts(self, name: str, folder: Path) -> list[Part]:
        about = _attributes(folder)
        image = about["multiscales"][0]
        notes = []
        for k, level in enumerate(image["datasets"]):
            x = _array(_inside(folder, level["path"]))
            axes = _axes(image, x.ndim)
            size = {n: int(s) for (n, _), s in zip(axes, x.shape)}
            if size["x"] * size["y"] <= LARGEST:
                break
        if min(size.values()) < 1:
            raise ValueError("it has no images")
        if k:
            notes.append(f"shown smaller, {size['x']:,} x {size['y']:,} pixels: the whole images are too large")
        scale = dict(zip(size, _scale(level, image, count=x.ndim)))
        units = {n: u.lower() for n, u in axes}
        um = {n: scale[n] * UNITS[units[n]] if units[n] in UNITS else 0.0 for n in "xyz" if n in size}
        seconds = scale.get("t", 0) * SECONDS.get(units.get("t", ""), 0)
        omero = about.get("omero") if isinstance(about.get("omero"), dict) else {}
        channels = names_of([c.get("label") for c in omero.get("channels") or () if isinstance(c, dict)], size.get("c", 1))
        out = []
        for words, at in layers_of(size, "tczyx"):
            out.append(Part(size["y"], size["x"], np.dtype(x.dtype), channels, ", ".join(filter(None, (name, words))), size.get("t", 1), size.get("z", 1),
                            (um["x"], um["y"]) if min(um["x"], um["y"]) > 0 else (0.0, 0.0), um.get("z", 0.0), 1 / seconds if seconds > 0 else 0.0, notes=list(notes), where=(x, list(size), at)))
        return out

    def plane(self, part, channel, time, depth, y0, y1):
        x, names, at = part.where
        out = x[tuple({"t": time, "c": channel, "z": depth}.get(n, at.get(n, slice(None))) for n in names)]
        return out if names.index("y") < names.index("x") else out.T


def _images(top: Path) -> list[tuple[str, Path]]:
    """(name, folder) of each image: only one, several series, or the fields of a plate."""
    about = _attributes(top)
    if about.get("multiscales"):
        return [("", top)]
    out = []
    if isinstance(about.get("plate"), dict):
        for well in about["plate"].get("wells") or ():
            folder = _inside(top, well["path"])
            out += [(f"{well['path']} field {f['path']}", _inside(folder, f["path"])) for f in (_attributes(folder).get("well") or {}).get("images") or ()]
            if len(out) > MOST_IMAGES:
                break
        return out
    series = _attributes(top / "OME").get("series") if (top / "OME").is_dir() else None
    for name in series or sorted((p.name for p in top.iterdir() if p.name.isdecimal()), key=int):
        folder = _inside(top, name)
        if folder.is_dir() and _attributes(folder).get("multiscales"):
            out.append((f"series {int(name) + 1}" if str(name).isdecimal() else str(name), folder))
    return out


def open_file(path) -> ZarrFile:
    library("zarr")
    return ZarrFile(path)
