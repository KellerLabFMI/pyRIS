"""Imaging region, layers and timing of the resonant scan. Pixels and lines are those of the full field.

One frame is `height` lines of the resonant scanner, in both directions. In the first flyback_lines of them the y galvo
returns, so they show no useful image; they are recorded all the same, as in the lab's present files. A lower region is
faster, a narrower one only makes smaller files.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np


@dataclass(frozen=True)
class ScanPlan:
    full: tuple  # pixels, lines
    roi: tuple  # x0, y0, width, height
    line_rate_hz: float
    flyback_lines: int
    layers: int = 1
    layer_um: float = 0.0
    channels: int = 2

    @property
    def shape(self) -> tuple[int, int]:
        return self.roi[3], self.roi[2]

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
        size = min(full, max(int(least), int(np.ceil(size / step - 1e-9)) * step))
        lo = int(np.clip(int(np.floor(lo / step + 1e-9)) * step, 0, full - size))
        out.append((lo, size))
    return out[0][0], out[1][0], out[0][1], out[1][1]


def make_plan(cfg: dict) -> ScanPlan:
    scan, a, piezo = cfg["scan"], cfg["acquisition"], cfg["piezo"]
    full = (int(scan["pixels"]), int(scan["lines"]))
    roi = snap_roi(a["roi"], scan) if a.get("roi") else (0, 0, *full)
    layers, layer_um = int(a["layers"]), float(a["layer_um"])
    if not 1 <= layers <= int(piezo["max_layers"]):
        raise ValueError(f"{layers} piezo layers: 1 to {piezo['max_layers']} are possible.")
    if layers > 1:
        if not 0 < (layers - 1) * layer_um <= float(piezo["range_um"]):
            raise ValueError(f"{layers} layers {layer_um:g} µm apart need {(layers - 1) * layer_um:g} µm; the piezo has "
                             f"{float(piezo['range_um']):g} µm.")
        if roi[3] <= int(piezo["retrace_lines"]):
            raise ValueError(f"With piezo layers the region needs more than {piezo['retrace_lines']} lines: the piezo "
                             "moves during these.")
    return ScanPlan(full, roi, 2 * float(scan["resonance_hz"]), int(scan["flyback_lines"]), layers,
                    layer_um if layers > 1 else 0.0, len(cfg["channels"]))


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
    galvo = first + (last - first) * y / (plan.full[1] - 1)
    if np.abs(galvo).max() > float(scanner["galvo_limit_v"]):
        raise ValueError("The y galvo would leave its limit (scanner.galvo_limit_v).")
    out = {"galvo_y": np.tile(galvo, plan.layers)}
    if plan.layers > 1:
        if not piezo.get("um_per_v"):
            raise ValueError("piezo.um_per_v is not entered in the rig file.")
        level = np.arange(plan.layers) * plan.layer_um / float(piezo["um_per_v"]) + float(piezo["limit_v"][0])
        if level.max() > float(piezo["limit_v"][1]):
            raise ValueError("The piezo would leave its range (piezo.limit_v).")
        v, r = np.repeat(level, h), int(piezo["retrace_lines"])
        for k in range(plan.layers):
            v[k * h:k * h + r] = level[k - 1] + (level[k] - level[k - 1]) * _ease(r)
        out["piezo"] = v
    return out
