"""Becker & Hickl .sdt, with the package sdtfile (Christoph Gohlke, BSD-3-Clause): images that SPCM has saved."""

from __future__ import annotations

import numpy as np
from sdtfile import SdtFile

from .lifetimes import LifetimeFile
from .other import Part, names_of


class Sdt(LifetimeFile):
    def __init__(self, path):
        super().__init__(path)
        self._sdt = SdtFile(path)
        same: dict = {}  # blocks of the same size: [lines, pixels, steps] -> [(block, number of the detector in it or None)]
        for block in self._sdt.blocks:
            sizes = dict(zip(block.dims, block.shape))
            if {"Y", "X", "H"} <= set(sizes) and set(sizes) <= set("CYXH") and min(sizes["Y"], sizes["X"]) > 1:
                same.setdefault((sizes["Y"], sizes["X"], sizes["H"]), []).append(block)
        if not same:
            raise ValueError(f"{self.path.name} has no images: it holds single decays or other curves.")
        for n, ((h, w, _), blocks) in enumerate(same.items()):
            channels, notes = self._channels(blocks), []
            times = {len(c) for c in channels}
            if len(times) > 1:
                channels, notes = [c[:min(times)] for c in channels], ["the detectors have different numbers of images; the last ones are left out"]
            self.parts.append(Part(h, w, np.dtype(np.uint32), names_of([], len(channels)), f"size {n + 1}" if len(same) > 1 else "", len(channels[0]), notes=notes, where=channels))
        about = self._sdt.blocks[0].measure_info
        self.unit = bytes(about.mod_type).split(b"\0")[0].decode("ascii", "replace").strip()
        self.ready()

    @staticmethod
    def _channels(blocks) -> list[list]:
        """For each detector its images in time: [(block, index in it)]. Each board is a detector. The blocks of one board are the channels of its router if it had
        one, else one image after the other."""
        boards: dict = {}
        for b in blocks:
            boards.setdefault(int(b.header.lblock_no) >> 24 & 3, []).append(b)
        out = []
        for mine in boards.values():
            if "C" in mine[0].dims:
                out += [[(b, c) for b in mine] for c in range(mine[0].shape[mine[0].dims.index("C")])]
                continue
            m = mine[0].measure_info
            names = m.dtype.names
            routed = max((int(m[a]) * int(m[b]) for a, b in (("scan_rx", "scan_ry"), ("image_rx", "image_ry")) if a in names and b in names), default=1)
            routed = routed if routed > 1 and len(mine) % routed == 0 else 1
            out += [[(b, None) for b in mine[c::routed]] for c in range(routed)]
        return out

    def clock_of(self, part):
        block = part.where[0][0][0]
        m = block.measure_info
        step = 1e12 * (block.tcspc_resolution or 0.0)
        if not step > 0:
            raise ValueError(f"{self.path.name} does not say how long its steps of time are.")
        rate = 0.0
        if "StopInfo" in m.dtype.names and int(m.syn_fd) == 1:  # with a divider it is not sure which of both rates this is
            rate = float(m.StopInfo["max_sync_rate"])
        return step, 1e9 / rate if 1e6 < rate < 1e9 else 0.0, 1

    def histogram(self, part, channel, time, depth):
        block, c = part.where[channel][time]
        data = block.asarray()
        return data if c is None else data[c]

    def close(self):
        self._sdt.close()


def open_file(path) -> LifetimeFile:
    return Sdt(path)
