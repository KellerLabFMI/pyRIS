"""Leica .lif and .lof, with the package liffile (Christoph Gohlke, BSD-3-Clause). Each image of the project is a layer."""

from __future__ import annotations

import numpy as np
from liffile import LifFile

from .other import File, Part, layers_of, names_of, rate


def _step(image, axis: str) -> float:
    at = image.coords.get(axis)
    return float(at[-1] - at[0]) / (len(at) - 1) if at is not None and len(at) > 1 and at.dtype.kind == "f" else 0.0


class Lif(File):
    def __init__(self, path):
        super().__init__(path)
        self._lif = LifFile(path)
        images = [i for i in self._lif.images if {"Y", "X"} <= set(i.sizes) and hasattr(i, "frame")]
        for image in images:
            sizes = image.sizes
            count, samples, coords = sizes.get("C", 1), sizes.get("S", 1), image.coords
            names = [str(n) for n in coords["C"]] if "C" in coords and coords["C"].dtype.kind in "UO" else []
            when = image.timestamps
            hz = 0.0
            if (times := sizes.get("T", 1)) > 1:
                hz = 1 / _step(image, "T") if _step(image, "T") > 0 else 0.0
                if not hz and when is not None and len(when) >= times and when.dtype.kind == "M":
                    each = when[::len(when) // times][:times]
                    hz = rate((each - each[0]) / np.timedelta64(1, "us") * 1e-6)
            for words, more in layers_of(sizes, "TZCYXS"):
                name = ", ".join(filter(None, (image.name if len(images) > 1 else "", words)))
                self.parts.append(Part(sizes["Y"], sizes["X"], np.dtype(image.dtype), names_of(names, count, samples), name, times, sizes.get("Z", 1),
                                       tuple(abs(_step(image, a)) * 1e6 for a in "XY"), _step(image, "Z") * 1e6, hz, samples, where=(image, more, sizes)))
        if not self.parts:
            raise ValueError(f"{self.path.name} has no images.")
        self.ready()

    def plane(self, part, channel, time, depth, y0, y1):
        image, at, sizes = part.where
        return image.frame(**at, **{d: i for d, i in (("T", time), ("Z", depth), ("C", channel // part.samples)) if d in sizes})

    def close(self):
        self._lif.close()


def open_file(path) -> File:
    return Lif(path)
