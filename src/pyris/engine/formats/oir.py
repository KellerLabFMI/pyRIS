"""Olympus and Evident FluoView .oir, with the package oirfile (Christoph Gohlke, BSD-3-Clause)."""

from __future__ import annotations

import numpy as np

from .extra import library
from .other import SECONDS, UM, File, Part, names_of


class Oir(File):
    def __init__(self, path):
        super().__init__(path)
        self._oir = f = library("oirfile").OirFile(str(path))
        sizes = dict(f.sizes)
        if not {"Y", "X"} <= set(sizes) or f.is_linescan:
            raise ValueError(f"{self.path.name} has no images that can be shown: it is a map, a scan along a line, or damaged.")
        units, steps, coords = f.coord_units, f.coord_scales, f.coords
        um = tuple(abs(float(steps.get(a, 0))) * UM.get(units.get(a, "").lower(), 0.0) for a in "XY")
        t = float(steps.get("T", 0)) * SECONDS.get(units.get("T", "").lower(), 0.0)
        which = "C" if "C" in sizes else "S" if "S" in sizes else ""
        names = [str(n) for n in coords[which]] if which and which in coords else [""]
        self._base = [int(a) for a, _ in f._axis_extents]
        self._guids = f._get_ordered_channel_guids()
        for k in range(sizes.get("L", 1)):
            words = f"{float(coords['L'][k]):g} nm" if "L" in sizes and "L" in coords else ""
            part = Part(sizes["Y"], sizes["X"], np.dtype(f.dtype), names_of(names, sizes.get(which, 1)), words, sizes.get("T", 1), sizes.get("Z", 1), um,
                        float(steps.get("Z", 0)) * UM.get(units.get("Z", "").lower(), 0.0), 1 / t if t > 0 else 0.0, where=k)
            part.missing = {(t, z) for t in range(part.times) for z in range(part.depths) if self._key(part, 0, t, z) not in f._pixel_map}
            self.parts.append(part)
        self.ready()

    def _key(self, part, channel, time, depth) -> tuple:
        t, wavelength, z = self._base
        return time + t, part.where + wavelength, depth + z, self._guids[channel] if channel < len(self._guids) else None

    def plane(self, part, channel, time, depth, y0, y1):
        f, out = self._oir, np.zeros(part.height * part.width, part.dtype)
        blocks = f._pixel_map.get(self._key(part, channel, time, depth), ())  # the package itself reads only the whole file at once
        some = b"".join(bytes(f._read_at(at, n) if file == 0 else f._file_cache.read(f._companion_files[file - 1], at, n)) for file, at, n in blocks)
        some = np.frombuffer(some[:len(some) // part.dtype.itemsize * part.dtype.itemsize], part.dtype)[:out.size]
        out[:len(some)] = some
        return out.reshape(part.height, part.width)

    def close(self):
        self._oir.close()


def open_file(path) -> Oir:
    return Oir(path)
