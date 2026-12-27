"""Femtonics .mesc (MESc): an HDF5 file with every measurement of a session, MSession_<i>/MUnit_<k>/Channel_<c> [image, line, pixel].

All about a measurement is in the attributes of its MUnit. The third axis is time or depth: ZAxisGeomRole says which (0 time, 3 depth), as does its unit. MESc
shows stored x ConversionLinearScale + ConversionLinearOffset, and so does this. It matters: files of MESc 1 and 3 have their values upside down (65535 - x),
others have the dark level of the detector in them, which would make ΔF/F too small.
"""

from __future__ import annotations

import re

import h5py
import numpy as np

from .other import SECONDS, UM, File, Part, names_of

DEPTH = 3  # ZAxisGeomRole
PAUSE = 1.5  # images: a longer time from one to the next is a pause


def _text(value) -> str:
    """Written as numbers of 8 or 16 bits with a 0 at the end, or as text."""
    if isinstance(value, np.ndarray) and value.dtype.kind in "ui":
        value = value.astype(np.uint8).tobytes() if value.dtype.itemsize == 1 else value.astype("<u2").tobytes().decode("utf-16-le", "replace")
    elif isinstance(value, np.ndarray):
        value = value.ravel()[0] if value.size else ""
    return (value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)).partition("\0")[0].strip()


def _number(attrs, key: str, other: float = 0.0) -> float:
    try:
        value = float(np.ravel(attrs[key])[0])
    except (KeyError, IndexError, TypeError, ValueError):
        return other
    return value if np.isfinite(value) else other


def _numbered(group, kind: str) -> list[str]:
    """MUnit_2 comes before MUnit_10."""
    return sorted((k for k in group if re.fullmatch(rf"{kind}_\d+", k)), key=lambda k: int(k.rpartition("_")[2]))


def _axis(attrs, axis: str, units: dict) -> float:
    """From one image, line or pixel to the next, in the unit that `units` leads to. 0: it is not said, or in another unit."""
    unit = _text(attrs.get(f"{axis}AxisConversionUnitName", "")).lower()
    return _number(attrs, f"{axis}AxisConversionConversionLinearScale") * units.get(unit, 0.0)


class Mesc(File):
    by_lines = True

    def __init__(self, path):
        super().__init__(path)
        self._h5 = f = h5py.File(path, "r")
        sessions = _numbered(f, "MSession")
        if not sessions:
            raise ValueError(f"{self.path.name} is not a file of MESc.")
        damaged = []
        for session in sessions:
            for unit in _numbered(f[session], "MUnit"):
                name = unit if len(sessions) == 1 else f"{session} {unit}"
                try:
                    part = self._part(f[session][unit], name)
                except (OSError, RuntimeError, KeyError):  # the last one, if the file was copied while MESc still wrote it
                    damaged.append(name)
                    continue
                if part:
                    self.parts.append(part)
        if not self.parts:
            raise ValueError(f"{self.path.name} has no images" + (f"; damaged: {', '.join(damaged)}." if damaged else "."))
        if damaged:
            for p in self.parts:
                p.notes.append(f"cannot be read: {', '.join(damaged)}")
        self.ready()
        for k, (p, _) in enumerate(self.layers):
            for c, data in enumerate(p.where):
                if p.dtype.kind == "f":
                    self.factors[k, c] = _kept(data.dtype, *self._conversion(data))

    def _part(self, group, name: str) -> Part | None:
        about = group.attrs
        channels = _numbered(group, "Channel")
        data = [group[c] for c in channels]
        data = [d for d in data if isinstance(d, h5py.Dataset) and d.ndim == 3 and d.size and d.shape == data[0].shape]
        if not data:
            return None  # a measurement without images, or one that was broken off before the first
        n, h, w = data[0].shape
        unit = _text(about.get("ZAxisConversionUnitName", "")).lower()
        depth = _number(about, "ZAxisGeomRole") == DEPTH if "ZAxisGeomRole" in about else unit in UM
        step = _axis(about, "Z", UM if depth else SECONDS)
        words = _text(about.get("Comment", "")).partition("\n")[0].strip()
        plain = all(self._conversion(d) == (1.0, 0.0) for d in data)
        part = Part(h, w, data[0].dtype if plain else np.dtype(np.float32), names_of([_text(about.get(f"{d.name.rpartition('/')[2]}_Name", "")) for d in data], len(data)),
                    f"{name} {words}".strip(), 1 if depth else n, n if depth else 1, (_axis(about, "X", UM), _axis(about, "Y", UM)),
                    -step if depth else 0.0,  # z of MESc goes up
                    1 / step if step > 0 and not depth else 0.0, where=data)
        if not depth:
            part.notes += _pauses(group, n, step)
        return part

    @staticmethod
    def _conversion(data) -> tuple[float, float]:
        """(scale, offset) of the values of a channel."""
        about, name = data.parent.attrs, data.name.rpartition("/")[2]
        return _number(about, f"{name}_Conversion_ConversionLinearScale", 1.0) or 1.0, _number(about, f"{name}_Conversion_ConversionLinearOffset")

    def plane(self, part, channel, time, depth, y0, y1):
        data = part.where[channel]
        image = data[time + depth, y0:y1]  # one of them is 0
        if part.dtype.kind != "f":
            return image
        scale, offset = self._conversion(data)
        return image * np.float32(scale) + np.float32(offset)

    def close(self):
        self._h5.close()


def _kept(stored: np.dtype, scale: float, offset: float) -> tuple[np.dtype, float]:
    """(16 bits with or without a sign, what the values are multiplied with), so that all which the file can have fit: 1 for those that are upside down, a
    half if the offset makes some of them negative."""
    ends = np.iinfo(stored) if stored.kind in "ui" else np.iinfo(np.uint16)
    low, high = sorted((ends.min * scale + offset, ends.max * scale + offset))
    dtype = np.dtype(np.uint16 if low >= 0 else np.int16)
    return dtype, float(2.0 ** np.floor(np.log2(np.iinfo(dtype).max / max(-low, high))))


def _pauses(group, images: int, step: float) -> list[str]:
    """MESc writes when each image was finished, and stands still now and then. The data viewer has only the rate, so it is said."""
    for name in _numbered(group, "Curve"):
        curve = group[name]
        times = curve.get("CurveDataYRawData")
        if "TIMESTAMP" not in _text(curve.attrs.get("Comment", "")).upper() or not isinstance(times, h5py.Dataset) or not times.size or times.size < 3:
            continue
        between = np.diff(np.ravel(times[()]).astype(float)[:images])
        usual = float(np.median(between))
        long = np.flatnonzero(between > PAUSE * usual) if usual > 0 else []
        if len(long) and step > 0:
            lost = step * float(np.sum(between[long] / usual - 1))
            where = f"after image {long[0] + 1}" if len(long) == 1 else f"{len(long)} times, first after image {long[0] + 1}"
            return [f"MESc paused {where}: later images were taken up to {lost:.3g} s later than shown"]
        return []
    return []


def open_file(path) -> File:
    return Mesc(path)
