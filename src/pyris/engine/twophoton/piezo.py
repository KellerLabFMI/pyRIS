"""How deep the piezo can bring the objective. The stage does not know the piezo, so its way is counted against the allowed travel of fine z.

It is not known where the piezo stood when that travel was measured. So everything is counted from the highest place that the piezo can have (piezo.limit_v):
never too little, at most the way of the piezo too much. If less voltage is deeper, 0 V counts too: there the piezo goes when the computer loses its power.

Without piezo.um_per_v and piezo.more_volts nobody knows how far and in which direction it goes. Then nothing is counted, and the Piezo panel says so.
"""

from __future__ import annotations

import math

from . import lens
from .scan import ScanPlan

DEEPER, HIGHER = "deeper", "higher"  # piezo.more_volts


def um_per_v(cfg: dict) -> float | None:
    """More than 0: more volts are deeper. None: not entered."""
    v, way = cfg["piezo"]["um_per_v"], cfg["piezo"]["more_volts"]
    if way not in (DEEPER, HIGHER) or not v or not 0 < float(v) < math.inf:
        return None
    return float(v) if way == DEEPER else -float(v)


def volts_of(scan: ScanPlan) -> tuple:
    """That a scan can bring it to, with those between its layers."""
    return (*scan.piezo_v, scan.piezo_offset_v, *((scan.piezo_offset_v + scan.piezo_amplitude_v,) if scan.piezo_amplitude_v else ()))


def chosen_volts(cfg: dict) -> tuple:
    """The same for the present settings."""
    a = cfg["acquisition"]
    offset = float(a["piezo_offset_v"])
    return (offset, offset + float(a["piezo_amplitude_v"])) if int(a["layers"]) > 1 else (offset,)


def below_highest(cfg: dict, volts) -> float:
    """So many µm below its highest place the piezo gets with these voltages. 0 without a piezo, and if it is not known."""
    per_v = um_per_v(cfg)
    if per_v is None or lens.present(cfg) or not cfg["scanner"].get("piezo"):
        return 0.0
    ends = [float(v) for v in cfg["piezo"]["limit_v"]]
    return max(0.0, *((v - top) * per_v for v in (*volts, *((0.0,) if per_v < 0 else ())) for top in ends))


def check(cfg: dict, at: dict, travel: dict | None, volts, more_um: float = 0.0) -> None:
    """ValueError if the objective would get deeper than the allowed travel of fine z. at: place of the stage. travel: {"min", "max"} of fine z. Not
    known: nothing to compare with. more_um: added to the way of the piezo."""
    below = below_highest(cfg, volts) + more_um
    end = (travel or {}).get("max")
    if not below or end is None or "z_fine" not in at:
        return
    if not at["z_fine"] + below <= float(end):
        raise ValueError(f"Fine z is at {at['z_fine']:.0f} µm, and with the piezo the objective could get as deep as {at['z_fine'] + below:.0f} µm. The allowed travel "
                         f"ends at {float(end):.0f} µm. Go higher with the stage, or choose another offset or amplitude of the piezo.")
