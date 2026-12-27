"""Photons of the last seconds, or of a whole file, as images and decays."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

import numpy as np

from .decay import Clock, Response, corrected, tau_of
from .lens import ALL, PhaseFinder

WHOLE = "Whole image"
BOARD = 64  # with several boards the inputs of the second one are counted from here on, those of the third one from twice as many


def joined(inputs: list) -> list:
    """inputs: for each board the input of every detector, None: not at this board. -> The input of each detector, counted through all boards."""
    return [next((BOARD * b + of[k] for b, of in enumerate(inputs) if of[k] is not None), None) for k in range(len(inputs[0]))]


@dataclass
class View:
    """What a window shows. Index 0 of the arrays: the detectors that are connected."""
    counts: np.ndarray  # [detector, line, pixel] photons
    g: np.ndarray  # the same, mean phasor as measured; NaN without photons
    s: np.ndarray
    decays: np.ndarray  # [detector, ROI, bin]
    names: list  # of the ROIs; the first one is the whole image
    clock: Clock
    scans: float  # frames that are in it
    seconds: float
    detectors: list  # their numbers
    info: dict = field(default_factory=dict)

    def tau(self, k: int, response: Response, smooth: int = 1) -> tuple[np.ndarray, np.ndarray]:
        """(lifetime in ns, photons it was made from) of each pixel of a detector. smooth: from the photons of so many pixels in each direction."""
        n, g, s = self.counts[k], np.nan_to_num(self.g[k]) * self.counts[k], np.nan_to_num(self.s[k]) * self.counts[k]
        if smooth > 1:
            from scipy.ndimage import uniform_filter
            n, g, s = (uniform_filter(a.astype(np.float32), smooth, mode="constant") * smooth ** 2 for a in (n, g, s))
        with np.errstate(divide="ignore", invalid="ignore"):
            g, s = corrected(g / n, s / n, response, self.clock.omega)
        return tau_of(g, s, self.clock.omega), n

    def crowded(self) -> float:
        """Photons per laser pulse in the brightest places, of about 5 x 5 pixels. There lifetimes get too short long before the mean of the image shows it."""
        from scipy.ndimage import uniform_filter
        pulses = self.info.get("pulses_per_pixel", 0.0)
        if pulses < 60:  # too few to tell
            return 0.0
        return max(float(uniform_filter(n, 5, mode="constant").max()) for n in self.counts) / pulses

    def phasor_of(self, k: int, roi: int) -> tuple[complex, float]:
        """(phasor as measured, photons) of a ROI."""
        d = self.decays[k, roi]
        n = float(d.sum())
        c = self.clock
        w = np.exp(1j * c.omega * c.centers) / np.sinc(1 / c.bins)  # a bin is not a point
        return (complex((d * w).sum() / n) if n else complex(np.nan, np.nan)), n


class Collector:
    """Adds up placed photons. Holds pieces of PIECE_S, so that old ones can be taken away again."""

    PIECE_S = 0.25

    def __init__(self, plan, clock: Clock, inputs: list, regions=(), seconds: float | None = 5.0, layer: int = 0,
                 lens=None, plane: int = ALL):
        """inputs: of each detector, None: not connected. regions: (name, layer, mask of the frame). seconds None: all. lens, plane: with a TAG lens (lens.py), the
        plane whose photons are taken."""
        self.lens, self.plane = lens, plane
        self.turn = PhaseFinder(plan.shape) if lens else None
        self.plan, self.clock, self.layer, self.seconds = plan, clock, layer, seconds
        self.detectors = [k for k, n in enumerate(inputs) if n is not None]
        self.row_of = np.full(256, -1, np.int16)
        for row, k in enumerate(self.detectors):
            self.row_of[inputs[k]] = row
        self.shape = plan.shape
        self.size = self.shape[0] * self.shape[1]
        self.set_regions(regions)

    def set_regions(self, regions) -> None:
        whole = np.zeros(self.shape, bool)
        whole[self.plan.flyback_lines:] = True
        self.regions = [(WHOLE, None, whole.ravel()), *((name, layer, (mask & whole).ravel()) for name, layer, mask in regions)]
        self.clear()

    def clear(self) -> None:
        self.pieces: deque = deque()
        self.now, self.sum, self.photons, self.lines0, self.lines1 = None, None, 0, None, 0

    def _empty(self) -> list:
        d = len(self.detectors)
        return [np.zeros((3, d, self.size)), np.zeros((d, len(self.regions), self.clock.bins)), 0, 0]  # photons, cos, sin; decays; lines from, to

    def add(self, placed) -> None:
        """What was placed in the images since the last call."""
        swept = self.plan.swept_lines
        first = self.lines1
        if self.now is None:
            self.now, self.now[2] = self._empty(), first
        self.lines1 = self.now[3] = max(self.lines1, placed.lines)  # several boards: one can be a little behind the other
        self.photons += len(placed.pixel)
        if self.lens is not None:
            self.turn.add(placed)
            if self.plane != ALL:
                use = self.lens.plane_of(placed.phase) == self.plane
                placed = type(placed)(*(getattr(placed, k)[use] for k in ("pixel", "dtime", "input", "line")), placed.lines)
        layer = placed.line // swept % self.plan.layers if self.plan.layers > 1 else None
        here = layer == self.layer if layer is not None else None
        rows = self.row_of[placed.input]
        for row in range(len(self.detectors)):
            use = rows == row
            seen = use if here is None else use & here
            p, d = placed.pixel[seen], placed.dtime[seen]
            images = self.now[0][:, row]
            images[0] += np.bincount(p, minlength=self.size)
            images[1] += np.bincount(p, self.clock.cos[d], self.size)
            images[2] += np.bincount(p, self.clock.sin[d], self.size)
            for r, (_, of_layer, mask) in enumerate(self.regions):
                if of_layer is None or of_layer == self.layer:
                    in_it = mask[p]
                    times = d[in_it]
                else:
                    times = placed.dtime[use & (layer == of_layer)]
                    times = times[mask[placed.pixel[use & (layer == of_layer)]]]
                self.now[1][row, r] += np.bincount(self.clock.bin_of[times], minlength=self.clock.bins)
        if (self.now[3] - self.now[2]) / self.plan.line_rate_hz >= self.PIECE_S:
            self._cut()

    def _cut(self) -> None:
        piece, self.now = self.now, None
        if self.turn is not None and self.seconds is not None:
            self.turn.forget()
        if self.sum is None:
            self.sum = [piece[0].copy(), piece[1].copy()]
        else:
            self.sum[0] += piece[0]
            self.sum[1] += piece[1]
        if self.seconds is None:
            self.lines0 = piece[2] if self.lines0 is None else self.lines0
            return
        self.pieces.append(piece)
        while len(self.pieces) > 1 and (self.pieces[-1][3] - self.pieces[1][2]) / self.plan.line_rate_hz >= self.seconds:
            old = self.pieces.popleft()
            self.sum[0] -= old[0]
            self.sum[1] -= old[1]
        self.lines0 = self.pieces[0][2]

    def view(self) -> View | None:
        if self.seconds is None and self.now is not None:
            self._cut()
        if self.sum is None:
            return None
        n, c, s = self.sum[0]
        shape = (len(self.detectors), *self.shape)
        with np.errstate(divide="ignore", invalid="ignore"):
            g, s = (np.where(n > 0.5, a / n, np.nan).astype(np.float32).reshape(shape) for a in (c, s))
        until = self.now[2] if self.now is not None else self.lines1
        lines = until - (self.lines0 or 0)
        return View(np.rint(n).astype(np.float32).reshape(shape), g, s, np.maximum(self.sum[1], 0), [r[0] for r in self.regions], self.clock,
                    lines / self.plan.swept_lines, lines / self.plan.line_rate_hz, list(self.detectors))


def pulses_per_pixel(plan, raster, sync_hz: float, scans: float) -> float:
    """Laser pulses that each pixel of the image got."""
    return raster.pixel_us * 1e-6 * sync_hz * plan.line_average * scans / plan.layers


def masks(regions, plan) -> list:
    """ROIs in pixels of the full field -> (name, layer, mask of the frame)."""
    from ..rois import moved
    out, (h, w) = [], plan.shape
    for r in regions:
        y0, y1, inside = moved(r, -plan.roi[0], -plan.roi[1]).mask(h, w, stamp=0)
        mask = np.zeros((h, w), bool)
        mask[y0:y1] = inside
        out.append((r.name, min(r.layer, plan.layers - 1), mask))
    return out
