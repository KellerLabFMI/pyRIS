"""Frames out of samples that come without a pause, a whole number of them per line: what the digitizers of two galvos and of a MEMS mirror have in common.

Frame n begins n frames after the first sample, and later by the start delay, because the mirrors follow late. The samples of a pixel are averaged; those of the
turns at the end of the lines are dropped. Where the mirror is not equally fast the pixels have different numbers of samples (mems.edges, scan.edges).
"""

import numpy as np

from ..engine.twophoton import mems
from ..engine.twophoton.devices import Digitizer, turn_lines
from ..engine.twophoton.scan import MEMS, edges


class Samples(Digitizer):
    per_line = None  # samples; known once a scan has started
    edges = None

    def __init__(self, cfg, world=None):
        super().__init__(cfg, world)
        self.d, self.device = cfg["digitizer"], cfg["scanner"]["device"]

    def _prepare(self, plan, more=0, dtype=np.int16):
        """For a new scan. more: so many samples can come beyond what is needed."""
        self.plan, self.edges = plan, None
        if plan.mirrors == MEMS:
            self.edges, self.per_line = mems.edges(plan), plan.line_samples
            self.swept = self.per_line
        else:
            self.per_pixel = int(self.d["samples_per_pixel"])
            self.per_line = plan.line_px * self.per_pixel
            self.swept = plan.sweep_px * self.per_pixel
            if plan.edge_px:
                self.edges = edges(plan, self.per_pixel)
        self.latest = (1 + (plan.mirrors == MEMS)) * self.per_line  # a MEMS mirror can be late by a whole period
        self.per_frame = self.per_line * plan.roi[3]
        self.set_line_offset(self.line_offset)
        self.n, self.filled = 0, 0  # the next frame; samples of it that are here
        self.samples = np.empty((plan.channels, self.per_frame + self.latest + more), dtype)

    def set_line_offset(self, samples):
        """Also while it runs: from the next frame on."""
        late = int(self.d["start_delay"]) + int(samples)
        if late < 0 or (self.per_line is not None and late > self.latest):
            raise ValueError("The phase offset has to leave the first pixel between the start of its line and that of the next one.")
        super().set_line_offset(samples)

    def _late(self) -> int:
        return min(int(self.d["start_delay"]) + self.line_offset, self.latest)

    def _missing(self) -> int:
        """Samples that the next frame still needs."""
        return self.per_frame + self._late() - self.filled

    def _frame(self):
        """(its number, the next frame), once nothing of it is missing."""
        c, (h, w), late = self.plan.channels, self.plan.shape, self._late()
        lines = self.samples[:, late:late + self.per_frame].reshape(c, h, self.per_line)
        total = np.int32 if self.samples.dtype.kind == "i" else np.float32
        if self.edges is None:
            mean = lines[:, :, :w * self.per_pixel].reshape(c, h, w, self.per_pixel).sum(axis=3, dtype=total) / np.float32(self.per_pixel)
        else:
            mean, first = np.empty((c, h, w), np.float32), self.n * h % 2  # is the first line one of those that go back?
            for k, e in ((first, self.edges), (1 - first, self.swept - self.edges[::-1])):  # there and back
                mean[:, k::2] = np.add.reduceat(lines[:, k::2, :e[-1]], e[:-1], axis=2, dtype=total) / np.diff(e).astype(np.float32)
        out = np.clip(np.rint(int(self.d["polarity"]) * mean), -32768, 32767).astype(np.int16)
        self.filled -= self.per_frame
        self.samples[:, :self.filled] = self.samples[:, self.per_frame:self.per_frame + self.filled].copy()
        i, self.n = self.n, self.n + 1
        return i, turn_lines(out, i * h)
