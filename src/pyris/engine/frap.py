"""FRAP: fluorescence recovery after photobleaching. The recording is a time series in which the opto laser bleaches; this is what is calculated from it.

The trace of the bleached ROI is freed of the background, divided by an ROI that was not bleached (what the imaging itself bleaches, and the laser's drift), and
then by its own mean before the bleach, so that this is 1 (double normalisation, Phair et al. 2004). Time 0 is the end of the bleach. Fitted is

    F(t) = first + (plateau - first) (1 - exp(-t ln 2 / half))        mobile fraction = (plateau - first) / (1 - first)

No diffusion coefficient: the known formulas for two photons (Brown et al. 1999) hold for a beam that stands still for the bleach and for the images. Here one
laser bleaches a spot of the size of its own focus and another one scans, so they would give a wrong number.
"""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass, field

import numpy as np

LABEL = "FRAP"  # of the event that the dialog plans
LEAST_AFTER = 8  # images of the recovery


@dataclass(frozen=True)
class Bleach:
    name: str
    start_s: float
    end_s: float
    targets: tuple = ()
    mw: float = 0.0


def bleaches(path) -> list[Bleach]:
    """Every event of a _stim.csv, one after the other. All points and pulses of one event are one bleach."""
    found: dict = {}
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            try:
                a, b, key = float(row["on_s"]), float(row["off_s"]), (row.get("event") or "", int(row.get("repeat") or 1))
                mw = float(row.get("power_mw") or 0)
            except (KeyError, TypeError, ValueError):
                continue
            if row.get("light") == "0":  # of a hologram that was not there in time
                continue
            old = found.get(key)
            who = (row["target"],) if row.get("target") else ()
            found[key] = [a, b, who, mw] if old is None else [min(a, old[0]), max(b, old[1]), old[2] + tuple(w for w in who if w not in old[2]), max(mw, old[3])]
    many = {e for e, r in found if r > 1}
    return sorted((Bleach(f"{e}, {r}" if e in many else e, *v) for (e, r), v in found.items()), key=lambda b: b.start_s)


def stim_file(rec):
    """The pulses of this recording, or None."""
    if rec is None or not rec.movies:
        return None
    return next((p for p in (rec.records / f"{rec.base}_stim.csv", rec.folder / f"{rec.base}_stim.csv") if p.exists()), None)


def offered(rec, cfg: dict) -> bool:
    """The recording has a bleach that was planned here, or this setup has FRAP and the recording has pulses."""
    path = stim_file(rec)
    if path is None or not rec.rate_known:
        return False
    try:
        found = bleaches(path)
    except OSError:
        return False
    return any(b.name.startswith(LABEL) for b in found) or bool(found) and bool((cfg.get("frap") or {}).get("offered"))


@dataclass
class Recovery:
    t: np.ndarray  # s from the end of the bleach, of the middle of each image
    f: np.ndarray  # 1 before the bleach
    before: float  # uncertainty of the mean before the bleach, as a share of it
    kept: float = 1.0  # of the light of the reference at the end
    notes: list = field(default_factory=list)
    bleach_s: float = 0.0  # how long the bleach took


def recovery(times, frame_s: float, roi, start_s: float, end_s: float, reference=None, background=0.0, until: float = math.inf, since: float = -math.inf) -> Recovery:
    """times: start of each image. Images in which there was light of the bleach are left out. background: a trace, or the zero of the PMT."""
    t, roi = np.asarray(times, float), np.asarray(roi, float)
    bg = np.broadcast_to(np.asarray(background, float), roi.shape)
    y = roi - bg
    before, after = (t >= since) & (t + frame_s <= start_s), (t >= end_s) & (t + frame_s <= until)
    kept, notes = 1.0, []
    if reference is not None:
        r = np.asarray(reference, float) - bg
        ok = before & np.isfinite(r)
        first = r[ok].mean() if ok.any() else np.nan
        if not first > 0:
            raise ValueError("The reference has no light before the bleach.")
        r = np.where(r > 0, r / first, np.nan)
        late = r[after & np.isfinite(r)]
        kept = float(np.mean(late[-max(1, len(late) // 10):])) if len(late) else 1.0
        y = y / r
    ok = np.isfinite(y)
    before, after = before & ok, after & ok
    if before.sum() < 2:
        raise ValueError("At least two images before the bleach are needed.")
    if after.sum() < LEAST_AFTER:
        raise ValueError(f"At least {LEAST_AFTER} images after the bleach are needed.")
    level = y[before].mean()
    if not level > 0:
        raise ValueError("The ROI is not brighter than the background before the bleach.")
    if reference is None:
        notes.append("Without a reference, what the imaging itself bleaches looks like a smaller mobile fraction")
    elif kept < 0.7:
        notes.append(f"The reference has kept only {100 * kept:.0f} % of its light: the imaging bleaches too much. Use less laser power")
    use = after | before
    return Recovery((t + frame_s / 2 - end_s)[use], (y / level)[use], float(_error_of_mean(y[before]) / level), kept, notes, end_s - start_s)


def _spread(rest) -> float:
    """By how much the uncertainty is larger because neighbouring images are alike (cells are active, the animal moves)."""
    r = np.asarray(rest, float)
    if len(r) < 4 or not r.std() > 0:
        return 1.0
    r = r - r.mean()
    alike = float(np.clip((r[1:] * r[:-1]).sum() / (r ** 2).sum(), 0, 0.98))
    return math.sqrt((1 + alike) / (1 - alike))


def _error_of_mean(v) -> float:
    return float(v.std(ddof=1) / math.sqrt(len(v)) * _spread(v)) if len(v) > 1 else math.nan


def _darker(f, k: int, before: float) -> bool:
    """Whether the first images after the bleach are darker than the noise of the images explains. k: how many at least. In noisy recordings one
    image does not show it, but the mean of more does. before: uncertainty of the light before the bleach."""
    noise = float(np.std(np.diff(f)) / math.sqrt(2)) if len(f) > 2 else 0.0  # of one image, whatever comes back meanwhile
    while k <= len(f):
        if float(np.mean(f[:k])) <= 1 - 3 * max(math.hypot(before, noise / math.sqrt(k)), 1e-9):
            return True
        k *= 2
    return False


@dataclass
class Fit:
    first: float  # light at the end of the bleach, 1: as before
    plateau: float
    half_s: float
    mobile: float
    half_ci: tuple  # 95 %
    mobile_ci: tuple
    t: np.ndarray
    line: np.ndarray
    notes: list


def curve(t, first, plateau, half):
    return first + (plateau - first) * (1 - np.exp(-np.asarray(t, float) * math.log(2) / half))


def fit(r: Recovery) -> Fit:
    """ValueError with the reason where there is nothing to fit."""
    from scipy.optimize import least_squares
    from scipy.stats import t as student
    on = r.t > 0
    t, f = r.t[on], r.f[on]
    step = float(np.median(np.diff(t)))
    k = max(1, len(t) // 50)
    low, high = float(np.mean(f[:k])), float(np.mean(f[-max(k, len(f) // 10):]))
    if not _darker(f, k, r.before):
        raise ValueError("The ROI is not darker after the bleach than before.")

    def off(p):
        return curve(t, p[0], p[1], math.exp(p[2])) - f
    tries = [least_squares(off, (low, high, math.log(h)), x_scale=(0.1, 0.1, 1.0),
                           bounds=((-1, -1, math.log(step / 20)), (3, 3, math.log(100 * t[-1])))) for h in np.geomspace(step, t[-1], 6)]
    best = min(tries, key=lambda s: s.cost)
    first, plateau, half = best.x[0], best.x[1], math.exp(best.x[2])
    rest, free = best.fun, len(t) - 3
    var = float((rest ** 2).sum() / free) * _spread(rest) ** 2
    try:
        cov = np.linalg.inv(best.jac.T @ best.jac) * var
    except np.linalg.LinAlgError:
        cov = np.full((3, 3), np.inf)
    q = float(student.ppf(0.975, free))
    mobile = (plateau - first) / (1 - first)
    by = np.array([(plateau - 1) / (1 - first) ** 2, 1 / (1 - first), 0.0])  # how the mobile fraction follows from the three
    error = math.sqrt(max(0.0, float(by @ cov @ by) if np.isfinite(cov).all() else math.inf) + (r.before * (plateau - first) / (1 - first) ** 2) ** 2)  # the last: both are shares of the light before
    wide = q * math.sqrt(cov[2, 2]) if cov[2, 2] >= 0 else math.inf
    notes = list(r.notes)
    noise = math.sqrt(float((rest ** 2).sum() / free))
    if plateau - first < 2 * noise / math.sqrt(len(t)) * _spread(rest):
        notes.append("No recovery is seen, so its half-time means nothing")
    elif half < 2 * step:
        notes.append("The recovery is hardly slower than the images: its half-time is only an upper limit")
    elif t[-1] < 4 * half:
        notes.append(f"Only {t[-1] / half:.1f} half-times were recorded. Record at least 4, or the mobile fraction is a guess")
    if r.bleach_s > half:
        notes.append("The bleach took longer than the half-time: much came back and was bleached meanwhile, so the mobile fraction is too small. Use a shorter bleach")
    if first > 0.7:
        notes.append(f"Only {100 * (1 - first):.0f} % was bleached")
    if plateau > 1.05:
        notes.append("It gets brighter than before the bleach: did the tissue move, or is the reference not a good one?")
    return Fit(first, plateau, half, mobile, _limits(half, wide), (mobile - q * error, mobile + q * error), t, curve(t, first, plateau, half), notes)


def _limits(half: float, wide: float) -> tuple:
    """In a logarithm: a time is above 0."""
    return (half * math.exp(-wide), half * math.exp(wide)) if wide < 50 else (0.0, math.inf)


MOST_LEFT = 0.7  # share of acceptors after the bleach


def efficiency(r: Recovery, acceptor: Recovery | None = None) -> tuple[float, float]:
    """(E, half of the 95 % interval) from the donor before and after its acceptor was bleached. acceptor: the light of the acceptor alone, in the same images. It
    says which share `left` of the acceptors is still there, for one acceptor per donor (Roszik et al. 2008, doi:10.1186/1471-2105-9-346):

        E = 1 - (1 - left) / (after / before - left)

    Without it all are taken as bleached, and E is larger than this where some are left."""
    after = r.f[r.t > 0]
    a, error = float(after.mean()), _error_of_mean(after)
    left = left_error = 0.0
    if acceptor is not None:
        there = acceptor.f[acceptor.t > 0]
        left, left_error = max(0.0, float(there.mean())), math.hypot(_error_of_mean(there), acceptor.before * float(there.mean()))
        if left > MOST_LEFT:
            raise ValueError(f"{100 * left:.0f} % of the acceptor's light is still there: too little was bleached.")
    if not a > left:
        raise ValueError("The donor has no light after the bleach." if not a > 0 else "The donor got darker with the acceptor: it was bleached, too.")
    by = (a - left) ** 2
    return 1 - (1 - left) / (a - left), 1.96 * math.hypot((1 - left) * error / by, (1 - left) * r.before * a / by, (a - 1) * left_error / by)
