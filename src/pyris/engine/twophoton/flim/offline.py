"""The images and decays of a saved .ptu file that pyRIS recorded: the same as live, from all its photons."""

from __future__ import annotations

import os
from dataclasses import fields
from pathlib import Path

from ..scan import ScanPlan
from .decay import Clock, arrivals, responses
from .images import BOARD, Collector, View, joined, masks, pulses_per_pixel
from .lens import ALL, Lens
from .ptu import details_of, read_header, read_records
from .records import Decoder, Placer, raster_of


def plan_of(details: dict) -> ScanPlan:
    names = {f.name for f in fields(ScanPlan)}
    return ScanPlan(**{k: tuple(v) if isinstance(v, list) else v for k, v in details["scan"].items() if k in names})


def boards(path, details: dict) -> list:
    """[(path, details)] of the files of all boards that measured together. The first one is <name>_photons.ptu, the others end with _2, _3."""
    path, n = Path(path), int(details.get("boards", 1))
    if n == 1:
        return [(path, details)]
    first = path.stem.rsplit("_photons", 1)[0] + "_photons"
    out = [path.with_name(first + (f"_{k + 1}" if k else "") + path.suffix) for k in range(n)]
    missing = [p.name for p in out if not p.exists()]
    if missing:
        raise ValueError(f"The photons were counted by {n} boards, but {', '.join(missing)} is not in this folder.")
    return [(p, details_of(p)) for p in out]


def load(path, regions=(), layer: int = 0, sine: bool = False, shift_us: float | None = None, progress=lambda share: True, plane: int = ALL,
         lens: Lens | None = None) -> tuple[View, list]:
    """(images and decays, calibration of each detector on that day). shift_us, lens: None as it was when it was recorded. plane: with a TAG lens. progress(share) returns False to stop: InterruptedError.
    ValueError if the file has no photons that can be placed."""
    files = boards(path, details_of(path))
    details = files[0][1]
    plan, unit = plan_of(details), details["unit"]
    if unit.get("lens_marker"):
        lens = lens or Lens(**details["lens"])
    else:
        lens, plane = None, ALL
    raster = raster_of(plan, details["digitizer"], details["line_offset"], {"shift_us": details["shift_us"] if shift_us is None else shift_us}, sine)
    known = responses(details.get("calibration"), len(details["channels"]))
    inputs = joined([d["inputs"] for _, d in files])
    collector = Collector(plan, Clock(unit["resolution_ps"], 1e9 / unit["sync_hz"], unit["divider"]), inputs,
                          masks(regions, plan) if plan.zoom == 1 else (), None, min(layer, plan.layers - 1), lens, plane)
    whole, done, placers = max(1, sum(os.path.getsize(p) - read_header(p)[1] for p, _ in files)), 0, []
    for board, (p, d) in enumerate(files):
        placer = Placer(plan, raster, d["unit"], d["unit"]["sync_hz"], arrivals(known, d["inputs"]))
        placers.append(placer)
        decoder = Decoder()
        for records in read_records(p):
            placed = placer.feed(decoder.feed(records))
            if placed is not None:
                placed.input = placed.input + BOARD * board
                collector.add(placed)
            done += records.nbytes
            if not progress(done / whole):
                raise InterruptedError
    view = collector.view()
    if view is None:
        raise ValueError(next((x.problem for x in placers if x.problem), "") or "There are no photons in this file that belong to a line of the scan.")
    view.info = {"path": str(path), "layer": collector.layer, "roi": plan.roi, "flyback": plan.flyback_lines, "aspect": plan.aspect,
                 "missed_lines": sum(x.missed for x in placers), "lost": sum(x.lost for x in placers), "plane": plane, "lens": lens,
                 "pulses_per_pixel": pulses_per_pixel(plan, raster, unit["sync_hz"], view.scans) * (lens.share(plane) if lens else 1.0), "channels": details["channels"]}
    return view, known
