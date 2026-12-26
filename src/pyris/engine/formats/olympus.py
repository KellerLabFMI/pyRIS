"""Olympus FluoView .oib and .oif (with its folder), with the package oiffile (Christoph Gohlke, BSD-3-Clause)."""

from __future__ import annotations

import re

import numpy as np
from oiffile import OifFile

from .other import SECONDS, UM, File, Part, layers_of, names_of


class Oif(File):
    def __init__(self, path):
        super().__init__(path)
        self._oif = f = OifFile(path)
        main, shape = f.mainfile, dict(zip(f.axes, f.shape))
        if not f.series or not {"Y", "X"} <= set(shape):
            raise ValueError(f"{self.path.name} has no images: it is a scan along a line, or damaged.")
        series = f.series[0]
        dims = [str(d) for d in series.dims]
        self._files = {tuple(at): name for at, name in zip(series.indices, series)}
        sizes = dict(zip(dims, series.shape))
        self._dims = dims
        first = f.asarray(next(iter(self._files.values())))
        steps = {}
        for k in range(8):
            axis = main.get(f"Axis {k} Parameters Common") or {}
            code, count, unit = axis.get("AxisCode"), int(axis.get("MaxSize") or 0), str(axis.get("PixUnit") or axis.get("UnitName") or "").lower()
            try:
                long = float(axis.get("EndPosition")) - float(axis.get("StartPosition"))
            except (TypeError, ValueError):
                continue
            if code in ("X", "Y") and count:
                steps[code] = abs(long) / count * UM.get(str(axis.get("UnitName") or unit).lower(), 0.0)
            elif code == "Z" and count > 1:
                steps[code] = long / (count - 1) * UM.get(str(axis.get("UnitName") or unit).lower(), 0.0)
            elif code == "T" and count > 1:
                steps[code] = abs(long) / (count - 1) * SECONDS.get(str(axis.get("UnitName") or unit).lower(), 0.0)
        about = [main.get(f"Channel {k + 1} Parameters") or main.get(f"GUI Channel {k + 1} Parameters") or {} for k in range(sizes.get("C", 1))]
        dyes = [(main.get(f"GUI Channel {k + 1} Parameters") or {}).get("DyeName") or a.get("DyeName") or "" for k, a in enumerate(about)]
        channels = names_of(dyes, sizes.get("C", 1))
        there = set(self._files)
        for words, more in layers_of(sizes, "TZC"):
            times, depths = sizes.get("T", 1), sizes.get("Z", 1)
            part = Part(*first.shape[-2:], first.dtype, channels, words, times, depths, (steps.get("X", 0.0), steps.get("Y", 0.0)), steps.get("Z", 0.0),
                        1 / steps["T"] if steps.get("T") else 0.0, where=more)
            part.missing = {(t, z) for t in range(times) for z in range(depths) if self._index(part, 0, t, z) not in there}
            self.parts.append(part)
        self.ready()

    def _index(self, part, channel, time, depth) -> tuple:
        at = {**part.where, "T": time, "Z": depth, "C": channel}
        return tuple(at[d] for d in self._dims)

    def plane(self, part, channel, time, depth, y0, y1):
        name = self._files.get(self._index(part, channel, time, depth))
        return np.zeros((part.height, part.width), part.dtype) if name is None else self._oif.asarray(name)

    def close(self):
        self._oif.close()


def open_file(path) -> File:
    if path.suffix.lower() == ".oif" and not (path.parent / f"{path.name}.files").exists():
        raise ValueError(f"the images of {path.name} are in the folder {re.sub('$', '.files', path.name)}, which has to be beside it.")
    return Oif(path)
