"""Lifetimes in the data viewer, without a setup: of files of other programs (formats/lifetimes.py) and of recordings of pyRIS (offline.py), as images, decays and time
courses. No Qt.

Files of other programs do not always say all that is needed:
- When the light of a pulse arrives and how much it is spread (Response) is found from the photons themselves, by a fit, unless a dye was measured.
- Some units see only a part of the time between two pulses. It is where there are photons at all (Clock.window).
- Some do not say how often the laser pulses. Then the user does.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

import numpy as np

from ...savefile import write_text
from . import decay
from .decay import Clock, Response, Scale
from .images import WHOLE, View

GROUPS = 400  # points of a time course at most
AT_ONCE = 1 << 22  # numbers of a histogram
FEW_STEPS = 8  # a channel with fewer has no lifetimes
FOR_RESPONSE = 5000  # photons from which the response is found
TIME, DEPTH, NUMBER = "Time (s)", "Depth (µm)", "Image"  # what a course goes over
COLUMN = {TIME: "time_s", DEPTH: "depth_um", NUMBER: "image"}


class Course:
    """Photons and phasors of the ROIs over time, or over depth."""

    def __init__(self, x, across: str, names: list, detectors: list):
        """x: of each group of frames. across: words for it."""
        self.x, self.across, self.names, self.detectors = np.asarray(x, float), across, names, detectors
        self.photons = np.zeros((len(self.x), len(detectors), len(names)))
        self.sums = np.zeros(self.photons.shape, complex)

    def tau(self, k: int, roi: int, scale: Scale, least: float = 1) -> np.ndarray:
        """Lifetimes in ns, of the detector with this place in detectors. NaN where there are fewer photons."""
        n = self.photons[:, k, roi]
        with np.errstate(divide="ignore", invalid="ignore"):
            z = np.where(n >= max(1, least), self.sums[:, k, roi] / n, np.nan)
        return scale.tau(z.real, z.imag)


def clock_for(resolution_ps: float, period_ns: float, divider: int, decays: np.ndarray) -> Clock:
    """decays: photons in each step, of everything that was read [.., step]. Steps without any photon at the beginning or end were not measured."""
    total = decays.reshape(-1, decays.shape[-1]).sum(axis=0)
    whole = Clock(resolution_ps, period_ns, divider)
    some = np.flatnonzero(total[:whole.used])
    if not len(some):
        return whole
    a, b = int(some[0]), int(some[-1]) + 1
    if b < whole.used and b - a > 2 * FEW_STEPS and total[b - 1] < 0.7 * total[b - 2]:  # its time was only partly measured
        b -= 1
    return whole if (a, b) == (0, whole.used) else Clock(resolution_ps, period_ns, divider, window=(a, b))


def response_of(decays, clock: Clock) -> Response | None:
    """From the decay itself: when it rises, and how steeply. None: too few photons."""
    if decays.sum() < FOR_RESPONSE:
        return None
    one, two = (decay.fit(decays, clock, parts) for parts in (1, 2))
    f = two if two.chi2 < 0.98 * one.chi2 else one
    return Response(f.t0, f.sigma, "from the photons of this file")


def masks_of(regions, height: int, width: int, stamp: int = 0) -> list:
    """[(name, mask)] of ROIs that are drawn on the image."""
    out = []
    for r in regions:
        y0, y1, inside = r.mask(height, width, stamp=stamp)
        mask = np.zeros((height, width), bool)
        mask[y0:y1] = inside
        out.append((r.name, mask))
    return out


def has_lifetimes(movie) -> bool:
    from ...formats.lifetimes import LifetimeFile
    return bool(getattr(movie, "other", False)) and isinstance(movie.file, LifetimeFile) and not getattr(movie.file, "ours", False)


def load(movie, regions=(), frames: range | None = None, laser_mhz: float = 80.0, progress=lambda share: True) -> View:
    """All detectors of a file of another program, at the layer of this movie (other.OtherMovie). frames: of the movie, None: all. laser_mhz: taken if the file does
    not say it (info["laser_mhz"]). progress(share) returns False to stop: InterruptedError. ValueError if there is nothing with lifetimes."""
    file, part = movie.file, movie.file.layers[movie.layer][0]
    resolution, period, divider = file.clock_of(part)
    said = period > 0
    period = period or 1e3 / laser_mhz
    frames = range(movie.n) if frames is None else frames
    h, w = part.height, part.width
    regions = [(WHOLE, np.ones((h, w), bool)), *masks_of(regions, h, w)]
    names = [name for name, _ in regions]
    per = -(-len(frames) // GROUPS)
    groups = [frames[k:k + per] for k in range(0, len(frames), per)]
    images, decays, courses, detectors = [], [], [], []
    for channel in range(len(part.channels)):
        sums, each, tables = np.zeros((3, h * w)), None, None
        for g, group in enumerate(groups):
            for times, depth in _runs([movie._at(i, part) for i in group]):
                for y, piece in file.summed(part, channel, times, depth):
                    if piece.shape[2] < FEW_STEPS:
                        break
                    if each is None:
                        steps = piece.shape[2]
                        t = 2 * np.pi * (np.arange(steps) + 0.5) * resolution * 1e-3 / period
                        tables = np.stack([np.ones(steps), np.cos(t), np.sin(t)], axis=1).astype(np.float32)
                        each = np.zeros((len(groups), len(regions), steps))
                    lines = max(1, AT_ONCE // (w * steps))
                    for a in range(0, len(piece), lines):
                        some = piece[a:a + lines]
                        sums[:, (y + a) * w:(y + a + len(some)) * w] += (some.reshape(-1, steps).astype(np.float32) @ tables).T
                    for r, (_, mask) in enumerate(regions):
                        here = mask[y:y + len(piece)]
                        if here.any():
                            each[g, r] += (piece[here] if r else piece.reshape(-1, steps)).sum(axis=0)
            if not progress((channel + (g + 1) / len(groups)) / len(part.channels)):
                raise InterruptedError
        if each is not None:
            images.append(sums)
            courses.append(each)
            decays.append(each.sum(axis=0))
            detectors.append(channel)
    if not detectors:
        raise ValueError(f"{file.path.name} has the photons of these images, but not their times after the laser pulse, so there are no lifetimes.")
    longest = max(d.shape[-1] for d in decays)
    decays = np.stack([np.pad(d, ((0, 0), (0, longest - d.shape[-1]))) for d in decays])
    clock = clock_for(resolution, period, divider, decays)
    n = np.stack([s[0] for s in images])
    with np.errstate(divide="ignore", invalid="ignore"):
        g, s = (np.stack([np.where(a[0] > 0.5, a[k] / a[0], np.nan) for a in images]).astype(np.float32).reshape(-1, h, w) for k in (1, 2))
    course = None
    if len(groups) > 1:
        middle = np.array([(a[0] + a[-1]) / 2 for a in groups])
        layout = movie.layout
        if layout is not None and layout.stacks == 1:
            course = Course(np.interp(middle, np.arange(movie.n), np.asarray(layout.z_um)[layout.places(np.arange(movie.n))[1]]), DEPTH, names, detectors)
        else:
            course = Course(middle / movie.fps, TIME, names, detectors) if movie.fps else Course(middle + 1, NUMBER, names, detectors)
        wave = clock.cos + 1j * clock.sin
        for k, each in enumerate(courses):
            seen = slice(clock.seen.start, min(clock.seen.stop, each.shape[2]))
            course.photons[:, k] = each[..., seen].sum(axis=2)
            course.sums[:, k] = each[..., seen] @ wave[seen]
    view = View(n.astype(np.float32).reshape(-1, h, w), g, s, _in_bins(decays, clock), names, clock, len(frames), len(frames) / movie.fps if movie.fps else 0.0, detectors)
    view.info = {"path": str(file.path), "flyback": 0, "aspect": movie.aspect, "channels": list(part.channels), "course": course, "laser_mhz": 1e3 / period, "laser_said": said,
                 "unit": file.unit}
    return view


def _in_bins(decays: np.ndarray, clock: Clock) -> np.ndarray:
    seen = slice(clock.seen.start, min(clock.seen.stop, decays.shape[-1]))
    out = np.zeros((*decays.shape[:2], clock.bins))
    for k, r in np.ndindex(decays.shape[:2]):
        out[k, r] = np.bincount(clock.bin_of[seen], decays[k, r, seen], clock.bins)
    return out


def _runs(places: list) -> list:
    """(time, depth) of frames -> [(times that follow each other, depth)]"""
    out: list = []
    for time, depth in places:
        if out and out[-1][1] == depth and out[-1][0].stop == time:
            out[-1] = (range(out[-1][0].start, time + 1), depth)
        else:
            out.append((range(time, time + 1), depth))
    return out


# ---------------------------------------------------------------------- calibrations with a dye
def kept_for(kept: list, view: View, k: int) -> Response | None:
    """The calibration that fits to a detector of this file: same unit, name of the channel, steps of time and laser. The latest one if there are several."""
    c, name = view.clock, view.info["channels"][view.detectors[k]]
    for d in reversed(kept):
        try:
            if (d["unit"], d["channel"]) == (view.info.get("unit", ""), name) and abs(d["resolution_ps"] / (c.resolution * 1e3) - 1) < 0.01 and abs(d["period_ns"] / c.period - 1) < 0.01:
                return Response.of(d)
        except (KeyError, TypeError):
            continue  # from a hand edit
    return None


def keep(kept: list, view: View, k: int, response: Response | None) -> list:
    """The list with this calibration in place of the one that fitted before. None: without it."""
    c, name = view.clock, view.info["channels"][view.detectors[k]]
    out = [d for d in kept if kept_for([d], view, k) is None]
    if response is None:
        return out
    return [*out, {"unit": view.info.get("unit", ""), "channel": name, "resolution_ps": round(c.resolution * 1e3, 4), "period_ns": round(c.period, 5),
                   "t0_ns": round(response.t0_ns, 4), "sigma_ns": round(response.sigma_ns, 4), "source": response.source}]


# ---------------------------------------------------------------------- values
def table(view: View, responses: list, fits: dict) -> str:
    """As .csv: lifetimes of all ROIs over time, and those of all photons together. responses: of each detector of the view. fits: {(its place, name of the ROI): decay.Fit}"""
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    course = view.info.get("course")
    across = COLUMN[course.across] if course else "time_s"
    w.writerow(["file", across, "channel", "roi", "photons", "lifetime_ns", "fit_ns", "fit_tau1_ns", "fit_tau2_ns", "fit_share2"])
    name = Path(view.info["path"]).name

    def said(tau):
        return f"{tau:.4f}" if np.isfinite(tau) else ""
    for k, d in enumerate(view.detectors):
        scale, channel = Scale(view.clock, responses[k]) if responses[k] else None, view.info["channels"][d]
        for r, roi in enumerate(view.names):
            z, n = view.phasor_of(k, r)
            f = fits.get((k, roi))
            w.writerow([name, "all", channel, roi, int(n), said(float(scale.tau(z.real, z.imag))) if scale else "",
                        *([said(f.tau_mean), said(f.taus[0]), *([said(f.taus[1]), said(f.amounts[1])] if len(f.taus) == 2 else ["", ""])] if isinstance(f, decay.Fit) else [""] * 4)])
            if course:
                taus = course.tau(k, r, scale) if scale else np.full(len(course.x), np.nan)
                w.writerows([name, f"{x:.4f}", channel, roi, int(n), said(tau), "", "", "", ""] for x, n, tau in zip(course.x, course.photons[:, k, r], taus))
    return out.getvalue()


def save_table(path, *what) -> None:
    write_text(path, table(*what))
