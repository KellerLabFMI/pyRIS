"""Imaging region, layers and timing of the resonant scan. Pixels and lines are those of the full field.

One frame is `height` lines of the resonant scanner, in both directions. In the first flyback_lines of them the y galvo
returns, so they show no useful image; they are recorded all the same, as in the lab's present files. A lower region is
faster, a narrower one only makes smaller files.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace

import numpy as np

from .settings import check_channels

MAX_ZOOM = 20.0


@dataclass(frozen=True)
class ScanPlan:
    full: tuple  # pixels, lines
    roi: tuple  # x0, y0, width, height
    line_rate_hz: float
    flyback_lines: int
    layers: int = 1
    piezo_v: tuple = (0.0,)  # of each layer
    layer_um: float = 0.0  # distance of the layers, 0: not known
    channels: int = 2
    zoom: float = 1.0  # the same pixels and lines on a field that is smaller by this factor, around the same middle

    @property
    def shape(self) -> tuple[int, int]:
        return self.roi[3], self.roi[2]

    @property
    def shown(self) -> tuple[int, int, int, int]:
        """The region without the lines in which the galvo flies back. They are in the .bin file and nowhere else."""
        x, y, w, h = self.roi
        return x, y + self.flyback_lines, w, h - self.flyback_lines

    @property
    def aspect(self) -> float:
        """Width / height of a pixel on the screen. The scanned field, with the lines of the flyback, is a square; without them
        the image is lower than wide by their share."""
        return self.full[1] / self.full[0]

    @property
    def frame_rate_hz(self) -> float:
        """Frames per second, all layers together."""
        return self.line_rate_hz / self.roi[3]

    @property
    def rate_hz(self) -> float:
        """How often each layer is seen."""
        return self.frame_rate_hz / self.layers

    @property
    def frame_bytes(self) -> int:
        return 2 * self.roi[2] * self.roi[3]

    @property
    def is_full(self) -> bool:
        return self.roi == (0, 0, *self.full)

    def to_dict(self) -> dict:
        return {**asdict(self), "frame_rate_hz": self.frame_rate_hz, "rate_per_layer_hz": self.rate_hz}


def snap_roi(roi, scan: dict) -> tuple[int, int, int, int]:
    """The region as the scanner can do it: inside the field, whole steps, not too small."""
    w_full, h_full, step = int(scan["pixels"]), int(scan["lines"]), int(scan["roi_step"])
    out = []
    for lo, size, full, least in ((roi[0], roi[2], w_full, scan["min_pixels"]), (roi[1], roi[3], h_full, scan["min_lines"])):
        start = int(np.floor(lo / step + 1e-9)) * step
        size = min(full, max(int(least), int(np.ceil((lo + size) / step - 1e-9)) * step - start))  # to the end of what was drawn
        lo = int(np.clip(start, 0, full - size))
        out.append((lo, size))
    return out[0][0], out[1][0], out[0][1], out[1][1]


def chosen_roi(cfg: dict):
    """The region of the settings; None for the full field, also if this setup images nothing else (scan.regions)."""
    return (cfg["acquisition"].get("roi") or None) if cfg["scan"]["regions"] else None


def zoomed_plan(cfg: dict, zoom: float) -> ScanPlan:
    """The full field with one layer, zoomed: for beads (psf.py)."""
    if not 1 < zoom <= MAX_ZOOM:
        raise ValueError(f"A zoom of {zoom:g} is not possible: more than 1, up to {MAX_ZOOM:g}.")
    return replace(make_plan({**cfg, "acquisition": {**cfg["acquisition"], "roi": None, "layers": 1}}), zoom=float(zoom))


def make_plan(cfg: dict) -> ScanPlan:
    check_channels(cfg)
    scan, a, piezo = cfg["scan"], cfg["acquisition"], cfg["piezo"]
    full = (int(scan["pixels"]), int(scan["lines"]))
    roi = chosen_roi(cfg)
    roi = snap_roi(roi, scan) if roi else (0, 0, *full)
    layers = int(a["layers"])
    if not 1 <= layers <= int(piezo["max_layers"]):
        raise ValueError(f"{layers} piezo layers: 1 to {piezo['max_layers']} are possible.")
    if layers > 1:
        if roi[3] <= int(piezo["retrace_lines"]):
            raise ValueError(f"With piezo layers the region needs more than {piezo['retrace_lines']} lines: the piezo "
                             "moves during these.")
    levels = piezo_levels(layers, float(a["piezo_amplitude_v"]), float(a["piezo_offset_v"]), piezo)
    apart = (levels[1] - levels[0]) * float(piezo["um_per_v"]) if layers > 1 and piezo.get("um_per_v") else 0.0
    return ScanPlan(full, roi, 2 * float(scan["resonance_hz"]), int(scan["flyback_lines"]), layers, levels, round(apart, 3),
                    len(cfg["channels"]))


def piezo_levels(layers: int, amplitude_v: float, offset_v: float, piezo: dict) -> tuple:
    """Volts of each layer: the first at the offset, the last at offset + amplitude, the others evenly between."""
    if layers > 1 and amplitude_v <= 0:
        raise ValueError("With piezo layers the piezo amplitude has to be more than 0 V.")
    out = tuple(round(offset_v + (amplitude_v * k / (layers - 1) if layers > 1 else 0.0), 6) for k in range(layers))
    lo, hi = (float(v) for v in piezo["limit_v"])
    if min(out) < lo or max(out) > hi:
        what = "Piezo offset + amplitude reach" if layers > 1 else "The piezo offset is"
        raise ValueError(f"{what} {max(out) if max(out) > hi else min(out):g} V; {lo:g} to {hi:g} V are allowed (piezo.limit_v).")
    return out


def _ease(n: int) -> np.ndarray:
    """0 to 1 without a jump of the speed, n steps, not yet there at the first and there at the last."""
    return 0.5 - 0.5 * np.cos(np.pi * np.arange(1, n + 1) / n)


def waveforms(plan: ScanPlan, scanner: dict, piezo: dict) -> dict:
    """Volts for every line of one round of all layers: {"galvo_y": ..., "piezo": ... (only with layers)}."""
    _, y0, _, h = plan.roi
    first, last = (float(v) for v in scanner["galvo_v"])
    y = y0 + np.arange(h, dtype=float)
    n = plan.flyback_lines
    y[:n] = y[-1] + (y[n] - y[-1]) * _ease(n)
    galvo = (first + last) / 2 + (last - first) * (y / (plan.full[1] - 1) - 0.5) / plan.zoom
    if np.abs(galvo).max() > float(scanner["galvo_limit_v"]):
        raise ValueError("The y galvo would leave its limit (scanner.galvo_limit_v).")
    delay = int(scanner["galvo_delay_lines"])
    if not 0 <= delay <= n:
        raise ValueError(f"scanner.galvo_delay_lines has to be 0 to {n}, the lines of the flyback.")
    out = {"galvo_y": np.roll(np.tile(galvo, plan.layers), -delay)}
    if plan.layers > 1:
        level = np.array(plan.piezo_v)
        v, r = np.repeat(level, h), int(piezo["retrace_lines"])
        for k in range(plan.layers):
            v[k * h:k * h + r] = level[k - 1] + (level[k] - level[k - 1]) * _ease(r)
        out["piezo"] = v
    return out


def line_shift(image: np.ndarray, first_line: int = 0, most: int = 24) -> tuple[float, float]:
    """By how many pixels the lines of the second scan direction are off, and the correlation there: every second line is
    compared with the mean of its two neighbours. odd(x) looks like even(x + shift). first_line: which line of the frame the image begins with."""
    a = np.asarray(image, float)[first_line % 2:]
    a = a[:len(a) // 2 * 2]
    even, odd = (a[:-2:2] + a[2::2]) / 2, a[1:-1:2]
    w = a.shape[1]
    most = min(most, w // 4)
    shifts, scores = np.arange(-most, most + 1), []
    middle = odd[:, most:w - most]
    middle = middle - middle.mean(axis=1, keepdims=True)
    for s in shifts:
        other = even[:, most + s:w - most + s]
        other = other - other.mean(axis=1, keepdims=True)
        scores.append((middle * other).sum() / max(np.sqrt((middle ** 2).sum() * (other ** 2).sum()), 1e-9))
    k = int(np.argmax(scores))
    if k in (0, len(shifts) - 1):
        return float(shifts[k]), 0.0
    left, top, right = scores[k - 1:k + 2]
    bend = left - 2 * top + right
    return float(shifts[k] + (0.5 * (left - right) / bend if bend < 0 else 0.0)), float(top)
