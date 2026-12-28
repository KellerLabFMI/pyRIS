"""<name>_photometry.csv: the traces of the lights of one recording, from its .lvd file."""

from __future__ import annotations

from pathlib import Path

from ..savefile import write_text
from .demultiplex import Pulses, from_file
from .settings import LIGHT, lags, places, settle_samples


def write_traces(base: Path, f) -> dict:
    """base: path of the recording without its ending. f: core._File or engine._File, what is wrong goes into its problems. Returns lines for the .ach file."""
    if not f.lit:
        f.problems.append("the lights were off when it started")
    if getattr(f, "switched_later", False):
        f.problems.append("the lights were switched during the recording")
    used = {**f.cfg, "photometry": f.photometry or f.cfg["photometry"], "channels": f.channels}  # as they are in the file
    pulses = from_file(base.with_name(base.name + f.raw), *places(used), float(used["photometry"]["threshold_v"]), settle_samples(used, f.rate), lags(used, f.rate))
    if not len(pulses):
        return f.lit
    path = base.with_name(f"{base.name}_photometry.csv")
    if path.exists():
        f.problems.append(f"{path.name} is there already, it was not touched")
    else:
        write_text(path, table(pulses, [{**LIGHT, **light}["name"] for light in used["lights"]], f.rate))
    return {**f.lit, "photometry.file": path.name}


def table(pulses: Pulses, names: list[str], rate: float) -> str:
    """One line for each pulse. time_s counts from the first sample of the .lvd file, volts are without the dark value."""
    rows = [f"{names[k]},{at / rate:.6f},{v:.6f},{d:.6f}" for k, at, v, d in
            zip(pulses.light.tolist(), pulses.at.tolist(), pulses.volts.tolist(), pulses.dark.tolist())]
    return "\n".join(["light,time_s,volts,dark_volts", *rows]) + "\n"
