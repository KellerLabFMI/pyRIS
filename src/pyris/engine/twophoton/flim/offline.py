"""The images and decays of a saved .ptu file that pyRIS recorded: the same as live, from all its photons."""

from __future__ import annotations

import os
from dataclasses import fields

from ..scan import ScanPlan
from .decay import Clock, arrivals, responses
from .images import Collector, View, masks, pulses_per_pixel
from .ptu import details_of, read_header, read_records
from .records import Decoder, Placer, raster_of


def plan_of(details: dict) -> ScanPlan:
    names = {f.name for f in fields(ScanPlan)}
    return ScanPlan(**{k: tuple(v) if isinstance(v, list) else v for k, v in details["scan"].items() if k in names})


def load(path, regions=(), layer: int = 0, sine: bool = False, shift_us: float | None = None, progress=lambda share: True) -> tuple[View, list]:
    """(images and decays, calibration of each detector on that day). shift_us: None as it was when it was recorded. progress(share) returns False to stop: InterruptedError.
    ValueError if the file has no photons that can be placed."""
    details = details_of(path)
    plan, unit = plan_of(details), details["unit"]
    raster = raster_of(plan, details["digitizer"], details["line_offset"], {"shift_us": details["shift_us"] if shift_us is None else shift_us}, sine)
    known = responses(details.get("calibration"), len(details["inputs"]))
    decoder, placer = Decoder(), Placer(plan, raster, unit, unit["sync_hz"], arrivals(known, details["inputs"]))
    collector = Collector(plan, Clock(unit["resolution_ps"], 1e9 / unit["sync_hz"], unit["divider"]), details["inputs"],
                          masks(regions, plan) if plan.zoom == 1 else (), None, min(layer, plan.layers - 1))
    whole, done = max(1, os.path.getsize(path) - read_header(path)[1]), 0
    for records in read_records(path):
        placed = placer.feed(decoder.feed(records))
        if placed is not None:
            collector.add(placed)
        done += records.nbytes
        if not progress(done / whole):
            raise InterruptedError
    view = collector.view()
    if view is None:
        raise ValueError(placer.problem or "There are no photons in this file that belong to a line of the scan.")
    view.info = {"path": str(path), "layer": collector.layer, "roi": plan.roi, "flyback": plan.flyback_lines, "aspect": plan.aspect,
                 "missed_lines": placer.missed, "lost": placer.lost, "pulses_per_pixel": pulses_per_pixel(plan, raster, unit["sync_hz"], view.scans), "channels": details["channels"]}
    return view, known
