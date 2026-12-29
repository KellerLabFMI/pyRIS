"""Sections of the Settings page of a fiber photometry setup: those of the widefield setups, without what its files do not have."""

from __future__ import annotations

from .. import settings_page
from ..settings_page import LIVE, _Field

NOT_HERE = ("record_nwb", "online_compression", "codec", "level", "delete_raw_after_verify")


def sections(cfg) -> list:
    out = []
    for name, keys, note, fields in settings_page.default_sections(cfg):
        if name == "Subject folder":
            continue
        if name == "Storage":
            fields = [f for f in fields if f.path[-1] not in NOT_HERE]
        elif name == "Cameras":
            fields = [*fields, _Field(("cameras", 0, "offset_counts"), "What the camera adds to every pixel", "float", hi=65535, decimals=1,
                                      suffix=" counts", tip="For ΔF/F on the screen, if the camera does not say it. The files keep the raw counts.")]
            fields[0].tip = ("The camera: for a camera without a trigger cable. It exposes without a pause, so there are no protocols with "
                             "laser pulses then.")
            fields[0].widget.setToolTip(fields[0].tip)
        out.append((name, keys, note, fields))
        if name == "General":
            out.append(("Fibers", ("fiber",), LIVE, _fibers()))
    return out


def _fibers() -> list:
    volts = {"kind": "float", "decimals": 2, "suffix": " V"}
    return [
        _Field(("fiber", "sets_folder"), "Folder for fiber sets"),
        _Field(("fiber", "protocols_folder"), "Folder for protocols"),
        _Field(("fiber", "pulse_ms"), "Laser pulse in each stimulation frame", "float", lo=0.01, hi=1000, decimals=2, suffix=" ms"),
        _Field(("fiber", "margin_ms"), "Dark time around the pulse, together", "float", hi=100, decimals=2, suffix=" ms",
               tip="Half of it is before the pulse and half after it, so that no light of the laser is in a frame"),
        _Field(("fiber", "scan", "centre_v"), "Fiber scan: centre x, y (V)", "pair"),
        _Field(("fiber", "scan", "half_width_v"), "Fiber scan: to either side", lo=0.01, hi=10, **volts),
        _Field(("fiber", "scan", "points"), "Fiber scan: points per side", "int", lo=3, hi=100),
        _Field(("fiber", "scan", "fine_points"), "Fiber scan: points per side of the fine scan", "int", lo=0, hi=50,
               tip="Around each fiber that was found. Below 3: no fine scan."),
        _Field(("fiber", "aligned", "frames_before"), "Around the stimulations: frames before", "int", lo=1, hi=100000),
        _Field(("fiber", "aligned", "frames_after"), "Around the stimulations: frames after", "int", lo=1, hi=100000),
        _Field(("fiber", "aligned", "max_trials"), "Around the stimulations: trials that are kept", "int", lo=1, hi=100000),
    ]


def check(cfg) -> None:
    """Refuses what a scan or a pulse could not use."""
    scan, limit = cfg["fiber"]["scan"], float(cfg["galvo"]["limit_v"])
    if max(abs(float(c)) for c in scan["centre_v"]) + float(scan["half_width_v"]) > limit:
        raise ValueError(f"The fiber scan goes outside the galvo limits (±{limit:g} V).")
