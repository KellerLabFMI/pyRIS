"""An electrically tunable lens in the head of a two-photon miniscope: the µTlens of MINI2P, for example.

It takes the place of the fine z axis of the stage (drivers/stage/focus_lens.py). All depths are µm, larger is deeper; lens.curve says which
voltage each one needs. Such a lens is not linear, so the curve is measured, with a slide on a stage that is moved by known steps. Nothing is
taken for granted beyond its ends: a depth outside is refused.

It is fast, so it also takes the place of the piezo for planes that are imaged in turn: the first one at the focus, the others
acquisition.plane_um deeper each. It moves in the first lines of each frame, those of the flyback.

Others are too slow for this or get their voltage from somewhere else, as the liquid lens of the UCLA 2P Miniscope (lens.played is false,
drivers/stage/varioptic_lens.py). They are only fine z.
"""

from __future__ import annotations

import math

import numpy as np

ASSUMED = [[0.0, 240.0], [2.5, 170.0], [5.0, 105.0], [7.5, 48.0], [10.0, 0.0]]  # simulated, without a measured curve: share of the voltages in 10ths, µm


def present(cfg: dict) -> bool:
    return bool(cfg["lens"]["present"])


def played(cfg: dict) -> bool:
    """Does its voltage come from the scanner's board, in step with the frames?"""
    return present(cfg) and bool(cfg["lens"]["played"])


def curve(cfg: dict) -> np.ndarray:
    """[[V, µm]...] from the lowest to the deepest µm. ValueError if there is none, or if a depth would have two voltages."""
    points = cfg["lens"]["curve"]
    if not points:
        from ... import drivers
        if not drivers.is_simulated(cfg, "stage"):
            raise ValueError("The focus lens has no curve yet: enter which voltage gives which depth (lens.curve).")
        low, high = (float(cfg["lens"][k]) for k in ("lowest_v", "highest_v"))
        points = [[low + (high - low) * v / 10, um] for v, um in ASSUMED]
    at = np.asarray(points, float)
    if at.ndim != 2 or at.shape[1] != 2 or len(at) < 2 or not np.isfinite(at).all():
        raise ValueError("The curve of the focus lens needs at least two pairs of V and µm (lens.curve).")
    at = at[np.argsort(at[:, 1])]
    steps = np.diff(at, axis=0)
    if (steps[:, 1] <= 0).any() or not ((steps[:, 0] > 0).all() or (steps[:, 0] < 0).all()):
        raise ValueError("The curve of the focus lens has to go in one direction: to each depth belongs one voltage (lens.curve).")
    lo, hi = (float(cfg["lens"][k]) for k in ("lowest_v", "highest_v"))
    if not (lo <= at[:, 0].min() and at[:, 0].max() <= hi):
        raise ValueError(f"The curve of the focus lens needs {at[:, 0].min():g} to {at[:, 0].max():g} V; {lo:g} to {hi:g} V are allowed (lens.lowest_v, highest_v).")
    return at


def reach(cfg: dict) -> tuple[float, float]:
    at = curve(cfg)
    return float(at[0, 1]), float(at[-1, 1])


def rest_um(cfg: dict) -> float:
    """The depth at the voltage next to 0: there it stands before anybody has moved it."""
    at = curve(cfg)
    return float(at[np.argmin(np.abs(at[:, 0])), 1])


def volts(cfg: dict, um) -> np.ndarray:
    at, um = curve(cfg), np.asarray(um, float)
    if um.min() < at[0, 1] - 1e-6 or um.max() > at[-1, 1] + 1e-6 or not np.isfinite(um).all():
        raise ValueError(f"The focus lens reaches {at[0, 1]:g} to {at[-1, 1]:g} µm, not {um.max() if um.max() > at[-1, 1] else um.min():g} µm.")
    return np.interp(um, at[:, 1], at[:, 0])


def set_reach(cfg: dict) -> None:
    """The travel of fine z is that of the curve."""
    if present(cfg) and "z_fine" in cfg["stage"]["axes"]:
        try:
            lo, hi = reach(cfg)
        except ValueError:
            return  # the driver says it when it is opened
        cfg["stage"]["axes"]["z_fine"] = {**cfg["stage"]["axes"]["z_fine"], "min": lo, "max": hi}


def planes(cfg: dict, layers: int) -> tuple:
    """µm of each plane below the focus."""
    if layers > 1 and not played(cfg):
        raise ValueError("This focus lens does not move in step with the images, so only one plane is possible. For several depths record a z series.")
    apart = float(cfg["acquisition"]["plane_um"])
    if layers > 1 and not apart:
        raise ValueError("The planes need a distance (acquisition.plane_um).")
    return tuple(round(k * apart, 3) for k in range(layers))


def check_planes(cfg: dict, plan, focus: float) -> None:
    """Does the lens reach all planes with the focus there?"""
    lo, hi = reach(cfg)
    ends = [focus + v for v in plan.planes_um] or [focus]
    if min(ends) < lo - 1e-6 or max(ends) > hi + 1e-6:
        raise ValueError(f"The planes would be at {min(ends):.0f} to {max(ends):.0f} µm; the focus lens reaches {lo:g} to {hi:g} µm.")


def samples(cfg: dict, plan, focus: float, per_line: int, rounds: int = 1) -> np.ndarray:
    """Volts for every output sample of so many rounds of all planes, per_line of them for a line."""
    level = volts(cfg, [focus + v for v in plan.planes_um])
    each = plan.swept_lines * per_line
    v = np.repeat(level, each)
    move = min(each, max(1, math.ceil(float(cfg["lens"]["settle_ms"]) / 1000 * plan.line_rate_hz * per_line)))
    way = 0.5 - 0.5 * np.cos(np.pi * np.arange(1, move + 1) / move)
    for k in range(len(level)):
        v[k * each:k * each + move] = level[k - 1] + (level[k] - level[k - 1]) * way
    return np.tile(v, rounds)
