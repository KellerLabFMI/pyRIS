"""Nikon .nd2, with the package nd2 (Talley Lambert, BSD-3-Clause). Each position is a layer."""

from __future__ import annotations

import nd2

from .other import File, Part, names_of


def _hz(experiment) -> float:
    for loop in experiment:
        if loop.type in ("TimeLoop", "NETimeLoop"):
            p = loop.parameters
            for period in getattr(p, "periods", None) or [p]:  # the first of several phases
                took = getattr(period.periodDiff, "avg", 0) or period.periodMs
                if took and took > 0:
                    return 1000 / took
    return 0.0


class Nd2(File):
    def __init__(self, path):
        super().__init__(path)
        self._nd2 = f = nd2.ND2File(path)
        sizes, loops = f.sizes, f.experiment
        about = [c.channel for c in f.metadata.channels or []]
        self._colours, count, samples = f.is_rgb, sizes.get("C", 1), sizes.get("S", 1)
        channels = names_of([c.name for c in about], count, samples, [c.emissionLambdaNm for c in about])
        voxel, steps = f.voxel_size(), [loop.parameters.stepUm for loop in loops if loop.type == "ZStackLoop"]
        names = [p.name for loop in loops if loop.type == "XYPosLoop" for p in loop.parameters.points]
        um = (voxel.x or 0.0, voxel.y or 0.0) if (voxel.x, voxel.y) != (1, 1) else (0.0, 0.0)  # 1 stands there if nobody has entered it
        extra = [d for d in sizes if d not in "TZCYXS"]
        frames: dict = {}  # what is more than time and depth: {(time, depth): number of the frame in the file}
        for number, at in enumerate(f.loop_indices or ({},)):
            frames.setdefault(tuple(at.get(d, 0) for d in extra), {})[at.get("T", 0), at.get("Z", 0)] = number
        times, depths = sizes.get("T", 1), sizes.get("Z", 1)
        for at, numbers in sorted(frames.items()):
            words = [names[k] if d == "P" and k < len(names) and names[k] else f"{'position' if d == 'P' else d} {k + 1}" for d, k in zip(extra, at)]
            missing = {(t, z) for t in range(times) for z in range(depths)} - set(numbers) if len(numbers) < times * depths else set()
            self.parts.append(Part(sizes["Y"], sizes["X"], f.dtype, channels, ", ".join(words) if len(frames) > 1 else "", times, depths,
                                   um, (steps[0] if steps else voxel.z) if depths > 1 else 0.0, _hz(loops), samples, missing=missing,
                                   where=numbers))
        self.ready()

    def plane(self, part, channel, time, depth, y0, y1):
        image = self._nd2.read_frame(part.where[time, depth])  # [channel, line, pixel, colour], without those that there is one of
        if image.ndim > 2 + (part.samples > 1):
            image = image[channel // part.samples]
        return image

    def close(self):
        self._nd2.close()


def open_file(path) -> File:
    return Nd2(path)
