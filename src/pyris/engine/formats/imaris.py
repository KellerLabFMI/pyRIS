"""Imaris .ims (from version 5.5 on): an HDF5 file."""

from __future__ import annotations

import hdf5plugin  # noqa: F401  registers its filters
import numpy as np

from .. import foreign
from .other import LARGEST, File, Part, names_of, rate


def _text(attrs, key: str, other: str = "") -> str:
    """Written as single letters."""
    value = attrs.get(key)
    return other if value is None else b"".join(np.atleast_1d(value).tolist()).decode("utf-8", "replace").strip() if np.asarray(value).dtype.kind == "S" else str(value)


class Ims(File):
    by_lines = True

    def __init__(self, path):
        from datetime import datetime
        super().__init__(path)
        self._h5 = foreign.open_h5(path)
        try:
            data, info = self._h5["DataSet"], self._h5["DataSetInfo"]
            about = info["Image"].attrs
            whole = [int(_text(about, k, "0")) for k in "XYZ"]
            for number in range(len(data)):  # each level is smaller than the one before
                level = data[f"ResolutionLevel {number}"]
                first = level["TimePoint 0"]["Channel 0"]
                w, h, d = (int(_text(first.attrs, f"ImageSize{a}", str(n))) for a, n in zip("XYZ", whole))
                if w * h <= LARGEST:
                    break
        except KeyError as error:
            raise ValueError(f"{self.path.name} is not a file of Imaris 5.5 or later: {error}") from None
        ends = [(float(_text(about, f"ExtMin{k}", "0")), float(_text(about, f"ExtMax{k}", "0"))) for k in range(3)]
        unit = 1.0 if _text(about, "Unit", "um") in ("um", "µm", "") else 0.0
        times, count = len(level), len(level["TimePoint 0"])
        channels = [info[f"Channel {k}"].attrs if f"Channel {k}" in info else {} for k in range(count)]
        light = [_text(c, "LSMEmissionWavelength") for c in channels]
        when = []
        if "TimeInfo" in info:
            for t in range(times):
                try:
                    when.append(datetime.fromisoformat(_text(info["TimeInfo"].attrs, f"TimePoint{t + 1}")).timestamp())
                except ValueError:
                    when = []
                    break
        self.parts = [Part(h, w, first["Data"].dtype, names_of([_text(c, "Name") for c in channels], count, 1, [float(v) if v.replace(".", "", 1).isdigit() else None for v in light]),
                           "", times, d, tuple(unit * (b - a) / n for (a, b), n in zip(ends, (w, h))), unit * (ends[2][1] - ends[2][0]) / d if d > 1 else 0.0,
                           rate(when), where=level, notes=[f"shown at 1/{whole[0] / w:.3g} of its size"] if number else [])]
        self.ready()

    def plane(self, part, channel, time, depth, y0, y1):
        return part.where[f"TimePoint {time}"][f"Channel {channel}"]["Data"][depth, y0:y1, :part.width]

    def close(self):
        self._h5.close()


def open_file(path) -> File:
    return Ims(path)
