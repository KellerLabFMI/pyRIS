"""Zeiss .czi, with the package czifile (Christoph Gohlke, BSD-3-Clause). Each scene is a layer; the tiles of a mosaic are put together."""

from __future__ import annotations

import numpy as np
from czifile import CziFile

from .other import LARGEST, File, Part, layers_of, names_of, rate


def _number(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class Czi(File):
    def __init__(self, path):
        super().__init__(path)
        self._czi = CziFile(path)
        times = self._czi.timestamps
        scenes = list(self._czi.scenes.values())
        for k, scene in enumerate(scenes):
            image, scale = scene, scene.mpp or (0.0, 0.0)
            notes = []
            for level in scene.levels:  # of a whole slide: the first that is not too large
                sizes = level.sizes
                if sizes["Y"] * sizes["X"] <= LARGEST:
                    image = level
                    break
            sizes, whole = dict(image.sizes), scene.sizes
            if image is not scene:
                smaller = whole["X"] / sizes["X"]
                scale = tuple(v * smaller for v in scale)
                notes.append(f"shown at 1/{smaller:.3g} of its size")
            first = dict(zip(image.dims, image.start))
            about = list(image.channels.values())
            samples = sizes.get("S", 1)
            channels = names_of([c.get("DyeName") or c.get("Fluor") or name for name, c in image.channels.items()], sizes.get("C", 1), samples,
                                [_number(c.get("EmissionWavelength")) for c in about])
            steps = image.coord_scales
            n_times = sizes.get("T", 1)
            hz = rate(times[:n_times]) if times is not None and len(times) >= n_times > 1 else 0.0
            if not hz and steps.get("T", 0) > 0 and image.coord_units.get("T") == "second":
                hz = 1 / steps["T"]
            for words, more in layers_of(sizes, "TZCYXS"):
                name = ", ".join(filter(None, (f"scene {k + 1}" if len(scenes) > 1 else "", words)))
                self.parts.append(Part(sizes["Y"], sizes["X"], np.dtype(image.dtype), channels, name, n_times, sizes.get("Z", 1), scale,
                                       steps.get("Z", 0.0) * 1e6 if image.coord_units.get("Z") == "meter" else 0.0, hz, samples, notes=notes,
                                       where=(image, {d: i + int(first[d]) for d, i in more.items()}, sizes, first)))
        self.ready()

    def plane(self, part, channel, time, depth, y0, y1):
        image, at, sizes, first = part.where
        wanted = {d: i + int(first[d]) for d, i in (("T", time), ("Z", depth), ("C", channel // part.samples)) if d in sizes}
        return image(**at, **wanted).asarray()

    def close(self):
        self._czi.close()


def open_file(path) -> File:
    return Czi(path)
