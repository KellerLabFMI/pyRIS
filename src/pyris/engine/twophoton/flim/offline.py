"""The images and decays of a saved .ptu file that pyRIS recorded: the same as live, from all its photons."""

from __future__ import annotations

from dataclasses import dataclass, fields, replace
from pathlib import Path

import numpy as np

from ..scan import ScanPlan
from .decay import Clock, Response, arrivals, responses
from .images import BOARD, Collector, View, joined, masks, pulses_per_pixel
from .lens import ALL, Lens
from .ptu import count_records, details_of, exists, read_records
from .records import Decoder, Placed, Placer, raster_of
from .saved import DEPTH, GROUPS, TIME, Course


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
    missing = [p.name for p in out if not exists(p)]
    if missing:
        raise ValueError(f"The photons were counted by {n} boards, but {', '.join(missing)} is not in this folder.")
    return [(p, details_of(p)) for p in out]


def load(path, regions=(), layer: int = 0, sine: bool = False, shift_us: float | None = None, progress=lambda share: True, plane: int = ALL,
         lens: Lens | None = None, piece: int | None = None, most: int = 0, only_saved: bool = False) -> tuple[View, list]:
    """(images and decays, calibration of each detector on that day). shift_us, lens: None as it was when it was recorded. plane: with a TAG lens. piece: only the photons of this depth of a z series, counted
    through all its stacks. only_saved: only those of images that were saved, not of the time before, between and after them. most: not more than about so many records of each board. info["course"]: the ROIs over time, or over depth (saved.Course). progress(share) returns False to stop: InterruptedError.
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
    pieces, dark = _pieces(details), int(details.get("dark_frames", 0))
    if piece is not None and not 0 <= piece < len(pieces):
        raise ValueError("The file with the photons does not say where this depth is in it.")
    span = _lines(plan, dark, pieces[piece]) if piece is not None else None
    course = _Groups(plan, collector, dark, pieces) if piece is None else None
    edges = np.array([_lines(plan, dark, p) for p in pieces]).ravel() if only_saved and piece is None and pieces else None
    whole, done, placers = max(1, 4 * sum(count_records(p) for p, _ in files)), 0, []
    for board, (p, d) in enumerate(files):
        placer = Placer(plan, raster, d["unit"], d["unit"]["sync_hz"], arrivals(known, d["inputs"]))
        placers.append(placer)
        decoder, begin = Decoder(), done
        for records in read_records(p):
            placed = placer.feed(decoder.feed(records))
            if placed is not None:
                placed.input = placed.input + BOARD * board
                if span is not None:
                    placed = _between(placed, *span)
                elif edges is not None:
                    placed = _only(placed, np.searchsorted(edges, placed.line, side="right") % 2 == 1)
                collector.add(placed)
                if course is not None:
                    course.add(placed)
            done += records.nbytes
            if not progress(done / whole):
                raise InterruptedError
            if span is not None and placed is not None and placed.lines >= span[1] - span[0] or most and done - begin >= most * records.itemsize:
                break
    view = collector.view()
    if view is None:
        raise ValueError(next((x.problem for x in placers if x.problem), "") or "There are no photons in this file that belong to a line of the scan.")
    if edges is not None:
        view.scans = sum(p[1] for p in pieces)
        view.seconds = view.scans * plan.swept_lines / plan.line_rate_hz
    view.info = {"path": str(path), "layer": collector.layer, "roi": plan.roi, "flyback": plan.flyback_lines, "aspect": plan.aspect,
                 "missed_lines": sum(x.missed for x in placers), "lost": sum(x.lost for x in placers), "plane": plane, "lens": lens,
                 "pulses_per_pixel": pulses_per_pixel(plan, raster, unit["sync_hz"], view.scans) * (lens.share(plane) if lens else 1.0), "channels": details["channels"], "course": course and course.made(view)}
    return view, known


MOST = 1 << 28  # photon counts of all detectors together, with 4 bytes each
BINS = 128, 64, 32


@dataclass
class Decays:
    """The decay of every pixel, of one detector."""
    board: int
    detector: int
    counts: np.ndarray  # [image, line, pixel, bin]
    clock: Clock
    depths: list | None  # µm of each image, None: all are of one place, or are layers
    layers: int
    response: Response | None


def by_pixel(path, room, wait=lambda: None) -> list[Decays] | None:
    """Of the images that were saved: all of one place together, but each layer and each depth of a z series by itself. The depths of a TAG lens are together. None: there would be more numbers than
    MOST, also with the fewest bins. room: an existing folder for them, as long as they are used. ValueError as load()."""
    files = boards(path, details_of(path))
    details = files[0][1]
    plan, unit = plan_of(details), details["unit"]
    raster = raster_of(plan, details["digitizer"], details["line_offset"], {"shift_us": details["shift_us"]})
    known = responses(details.get("calibration"), len(details["channels"]))
    pieces, dark = _pieces(details), int(details.get("dark_frames", 0))
    depths = list(dict.fromkeys(p[2] for p in pieces)) or [None]
    edges = np.array([_lines(plan, dark, p) for p in pieces]).ravel()
    depth_of = np.array([depths.index(p[2]) for p in pieces], np.int64)
    detectors = [(b, k, int(n)) for b, (_, d) in enumerate(files) for k, n in enumerate(d["inputs"]) if n is not None]
    images, (h, w) = len(depths) * plan.layers, plan.shape
    for bins in BINS:
        clock = Clock(unit["resolution_ps"], 1e9 / unit["sync_hz"], unit["divider"], bins=bins)
        if len(detectors) * images * h * w * clock.bins <= MOST:
            break
    else:
        return None
    counts = [np.memmap(Path(room) / f"decays_{b}_{k}", np.uint32, "w+", shape=(images, h, w, clock.bins)) for b, k, _ in detectors]
    for board, (p, d) in enumerate(files):
        placer, decoder = Placer(plan, raster, d["unit"], d["unit"]["sync_hz"], arrivals(known, d["inputs"])), Decoder()
        for records in read_records(p):
            wait()
            placed = placer.feed(decoder.feed(records))
            if placed is None:
                continue
            image = placed.line // plan.swept_lines % plan.layers
            use = np.ones(len(image), bool)
            if pieces:
                at = np.searchsorted(edges, placed.line, side="right")
                use = at % 2 == 1
                image = image + depth_of[np.minimum(at // 2, len(pieces) - 1)] * plan.layers
            for (b, _, n), of in zip(detectors, counts):
                if b == board:
                    mine = use & (placed.input == n)
                    np.add.at(of.reshape(-1), (image[mine] * (h * w) + placed.pixel[mine]) * clock.bins + clock.bin_of[placed.dtime[mine]], 1)
        if placer.pulse_us is None:
            raise ValueError(placer.problem or "There are no photons in this file that belong to a line of the scan.")
    return [Decays(b, k, of, clock, [z for z in depths for _ in range(plan.layers)] if depths[0] is not None else None, plan.layers, known[k] if k < len(known) else None)
            for (b, k, _), of in zip(detectors, counts)]


def _pieces(details: dict) -> list:
    """[first frame, frames, depth in µm or None] of what was recorded without a break. Empty: the program ended before it could say it."""
    return [p for p in details.get("segments") or [] if p[1] > 0]


def _lines(plan, dark: int, piece) -> tuple[int, int]:
    """(first line of the scan, the one after the last) of a piece."""
    return (dark + piece[0]) * plan.swept_lines, (dark + piece[0] + piece[1]) * plan.swept_lines


def _between(placed, first: int, last: int):
    """Only the photons of these lines, which are counted from the first of them on."""
    out = _only(placed, (placed.line >= first) & (placed.line < last))
    out.line, out.lines = out.line - first, min(max(placed.lines - first, 0), last - first)
    return out


def _only(placed, use) -> Placed:
    return replace(placed, **{k: getattr(placed, k)[use] for k in ("pixel", "dtime", "input", "line", "phase") if getattr(placed, k) is not None})


class _Groups:
    """Photons of the ROIs in groups of frames: those of a depth, or as many as give a time course of GROUPS points."""

    def __init__(self, plan, collector, dark: int, pieces: list):
        self.c, self.plan = collector, plan
        self.depths = len(pieces) > 1 and pieces[0][2] is not None
        if not pieces:
            self.edges = np.zeros(0)
            return
        first, end = pieces[0][0], pieces[-1][0] + pieces[-1][1]
        step = -(-(end - first) // (GROUPS * plan.layers)) * plan.layers
        starts = [p[0] for p in pieces] if self.depths else list(range(first, end, step))
        self.edges = (dark + np.array([*starts, end])) * plan.swept_lines  # lines at which a group begins
        self.x = np.array([p[2] for p in pieces]) if self.depths else (np.array(starts) - first) * plan.swept_lines / plan.line_rate_hz
        self.sums = np.zeros((3, len(starts), len(collector.detectors), len(collector.regions)))

    def add(self, placed) -> None:
        if not len(self.edges) or not len(placed.line):
            return
        c, n = self.c, len(self.edges) - 1
        group, row = np.searchsorted(self.edges, placed.line, side="right") - 1, c.row_of[placed.input]
        use = (group >= 0) & (group < n) & (row >= 0)
        if c.lens is not None and c.plane != ALL:
            use &= c.lens.plane_of(placed.phase) == c.plane
        layer = placed.line // self.plan.swept_lines % self.plan.layers
        at, d = group * len(c.detectors) + row, placed.dtime
        for r, (_, of_layer, mask) in enumerate(c.regions):
            here = use & mask[placed.pixel] & (layer == (c.layer if of_layer is None else of_layer))
            for k, weights in enumerate((None, c.clock.cos, c.clock.sin)):
                self.sums[k, :, :, r] += np.bincount(at[here], None if weights is None else weights[d[here]], n * len(c.detectors)).reshape(n, -1)

    def made(self, view) -> Course | None:
        if len(self.edges) < 3:
            return None
        out = Course(self.x, DEPTH if self.depths else TIME, view.names, view.detectors)
        out.photons, out.sums = self.sums[0], self.sums[1] + 1j * self.sums[2]
        return out
