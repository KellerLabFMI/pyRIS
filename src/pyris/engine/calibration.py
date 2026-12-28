"""Galvo calibration: map galvo volts to camera sensor pixels and back.

Procedure (run from the Calibration tab, or `Engine.run_calibration`):
  1. Put a thin fluorescent target (slide) in the imaging plane.
  2. The board steps the galvos over a grid of voltages. At each point it waits for the
     mirrors to settle, opens the laser for the exposure of one frame, and triggers the
     cameras. One extra frame with the laser closed is taken first as the background.
  3. Each camera finds the laser spot in its frame (background subtracted).
  4. A mapping volts -> sensor pixels and its inverse are fitted (affine or 2nd order
     polynomial, which also takes up scan lens distortion). If both cameras saw the
     spots, an affine map camera B -> camera A is fitted too (channel registration).

Positions are in sensor pixels (full chip, unbinned), so one calibration holds for any
camera ROI and binning.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import yaml

from .savefile import write_text


def grid_points(center_v, half_range_v: float, n: int) -> np.ndarray:
    """Grid of galvo positions in a serpentine order (short moves). Shape (n*n, 2)."""
    xs = np.linspace(center_v[0] - half_range_v, center_v[0] + half_range_v, n)
    ys = np.linspace(center_v[1] - half_range_v, center_v[1] + half_range_v, n)
    pts = []
    for j, y in enumerate(ys):
        row = xs if j % 2 == 0 else xs[::-1]
        pts.extend((x, y) for x in row)
    return np.array(pts, dtype=float)


def _box_blur(img: np.ndarray, r: int) -> np.ndarray:
    """Mean over a (2r+1) square, using cumulative sums (no scipy needed)."""
    if r <= 0:
        return img
    k = 2 * r + 1
    p = np.pad(img, r + 1, mode="edge").astype(np.float64)
    c = p.cumsum(0).cumsum(1)
    s = c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]
    return (s / (k * k))[: img.shape[0], : img.shape[1]]


def find_spot(frame: np.ndarray, background: np.ndarray | None = None, blur_px: int = 2,
              window_px: int = 12) -> dict:
    """Locate the laser spot. Returns image pixel x, y (column, row), peak and SNR."""
    img = frame.astype(np.float64)
    if background is not None and background.shape == frame.shape:
        img = img - background.astype(np.float64)
    sm = _box_blur(img, blur_px)
    iy, ix = np.unravel_index(int(np.argmax(sm)), sm.shape)
    med = float(np.median(sm))
    mad = float(np.median(np.abs(sm - med))) * 1.4826 + 1e-9
    peak = float(sm[iy, ix] - med)
    y0, y1 = max(0, iy - window_px), min(img.shape[0], iy + window_px + 1)
    x0, x1 = max(0, ix - window_px), min(img.shape[1], ix + window_px + 1)
    win = np.clip(img[y0:y1, x0:x1] - med, 0, None)
    total = win.sum()
    if total > 0:
        yy, xx = np.mgrid[y0:y1, x0:x1]
        cx, cy = float((xx * win).sum() / total), float((yy * win).sum() / total)
    else:
        cx, cy = float(ix), float(iy)
    return {"x": cx, "y": cy, "peak": peak, "snr": peak / mad}


def image_to_sensor(x, y, roi, binning: int):
    """Image pixel (of a frame with this ROI/binning) -> sensor pixel (pixel centres)."""
    sx = roi[0] + (np.asarray(x) + 0.5) * binning - 0.5
    sy = roi[1] + (np.asarray(y) + 0.5) * binning - 0.5
    return sx, sy


def _design(xy: np.ndarray, model: str) -> np.ndarray:
    x, y = xy[:, 0], xy[:, 1]
    one = np.ones_like(x)
    if model == "affine":
        return np.column_stack([x, y, one])
    return np.column_stack([x, y, one, x * x, x * y, y * y])


def fit_map(src: np.ndarray, dst: np.ndarray, model: str = "poly2") -> dict:
    """Least squares map src -> dst. Falls back to affine with too few points."""
    src = np.asarray(src, float)
    dst = np.asarray(dst, float)
    if model == "poly2" and len(src) < 8:
        model = "affine"
    if len(src) < 3:
        raise ValueError("At least 3 points are needed for a calibration.")
    a = _design(src, model)
    coef, *_ = np.linalg.lstsq(a, dst, rcond=None)
    resid = np.linalg.norm(a @ coef - dst, axis=1)
    return {"model": model, "coef": coef.T.tolist(), "rms": float(np.sqrt(np.mean(resid ** 2))),
            "max": float(resid.max())}


def apply_map(m: dict, xy) -> np.ndarray:
    xy = np.atleast_2d(np.asarray(xy, float))
    return _design(xy, m["model"]) @ np.asarray(m["coef"]).T


@dataclass
class GalvoCalibration:
    volts_to_px: dict
    px_to_volts: dict
    camera: int = 0
    time: str = ""
    points: list = field(default_factory=list)  # [vx, vy, sx, sy, snr]
    cam_b_to_a: dict | None = None  # sensor px of camera 1 -> sensor px of camera 0
    note: str = ""
    made_with: dict = field(default_factory=dict)  # two-photon: settings of the scan that it holds for

    def pixel_to_volts(self, sx, sy) -> tuple[float, float]:
        v = apply_map(self.px_to_volts, [[sx, sy]])[0]
        return float(v[0]), float(v[1])

    def pixels_to_volts(self, xy) -> np.ndarray:
        return apply_map(self.px_to_volts, xy)

    def summary(self) -> str:
        s = (f"{self.time}: {len(self.points)} spots, camera {self.camera}, model {self.px_to_volts['model']}, "
             f"error {self.volts_to_px['rms']:.2f} px rms ({self.volts_to_px['max']:.2f} max)")
        if self.cam_b_to_a:
            s += f"; channel registration {self.cam_b_to_a['rms']:.2f} px rms"
        return s

    def to_dict(self) -> dict:
        return {"time": self.time, "camera": self.camera, "note": self.note,
                "volts_to_px": self.volts_to_px, "px_to_volts": self.px_to_volts,
                "cam_b_to_a": self.cam_b_to_a, "points": self.points,
                **({"made_with": self.made_with} if self.made_with else {})}

    @classmethod
    def from_dict(cls, d: dict) -> "GalvoCalibration":
        return cls(volts_to_px=d["volts_to_px"], px_to_volts=d["px_to_volts"], camera=int(d.get("camera", 0)),
                   time=d.get("time", ""), points=d.get("points", []), cam_b_to_a=d.get("cam_b_to_a"),
                   note=d.get("note", ""), made_with=d.get("made_with") or {})

    def save(self, path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        write_text(path, yaml.safe_dump(self.to_dict(), sort_keys=False))

    @classmethod
    def load(cls, path) -> "GalvoCalibration | None":
        path = Path(path)
        if not path.exists():
            return None
        with open(path, "r", encoding="utf-8") as f:
            return cls.from_dict(yaml.safe_load(f))


def calibrate(volts: np.ndarray, spots: list[list[dict | None]], camera: int = 0, model: str = "poly2",
              min_snr: float = 8.0) -> GalvoCalibration:
    """Fit from the grid volts and the spots each camera found (sensor pixels).

    spots[c][i] is {'sx','sy','snr'} for camera c at grid point i, or None.
    """
    volts = np.asarray(volts, float)
    keep = [i for i, s in enumerate(spots[camera]) if s and s["snr"] >= min_snr]
    if len(keep) < 3:
        raise ValueError(f"Only {len(keep)} spots were found clearly on camera {camera}; "
                         "check the target, focus, laser power and the grid range.")
    v = volts[keep]
    p = np.array([[spots[camera][i]["sx"], spots[camera][i]["sy"]] for i in keep])
    if any(np.linalg.matrix_rank(a - a.mean(0), tol=1e-3 * max(1e-12, float(np.abs(a - a.mean(0)).max()))) < 2 for a in (v, p)):
        raise ValueError("The spots that were found clearly are all on one line.")
    v2p = fit_map(v, p, model)
    p2v_raw = fit_map(p, v, model)
    # Report the inverse map error in pixels too: volts -> px -> volts -> px.
    cal = GalvoCalibration(volts_to_px=v2p, px_to_volts=p2v_raw, camera=camera,
                           time=_dt.datetime.now().isoformat(timespec="seconds"),
                           points=[[float(volts[i, 0]), float(volts[i, 1]), float(spots[camera][i]["sx"]),
                                    float(spots[camera][i]["sy"]), float(spots[camera][i]["snr"])] for i in keep])
    other = 1 - camera
    if len(spots) > 1 and camera in (0, 1):
        both = [i for i in keep if i < len(spots[other]) and spots[other][i] and spots[other][i]["snr"] >= min_snr]
        if len(both) >= 3:
            b = np.array([[spots[other][i]["sx"], spots[other][i]["sy"]] for i in both])
            a = np.array([[spots[camera][i]["sx"], spots[camera][i]["sy"]] for i in both])
            src, dst = (b, a) if camera == 0 else (a, b)
            cal.cam_b_to_a = fit_map(src, dst, "affine")
    return cal
