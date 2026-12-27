"""The imaging laser behind a Pockels cell or AOM that is switched at exact places of the scan (power.timed), by a board and not by the computer.

  dark where nothing is recorded   while the y galvo returns, and with two galvos also in the turn at the end of each line (power.dark_return)
  two lasers in turn               frame by frame (second_laser, acquisition.lasers = 2). They take the place of layers: with 3 piezo layers and 2 lasers a
                                   round has 6 frames, of which the first two are at the same depth
  stimulation with the same beam   laser.beam: imaging, with two galvos only. The beam leaves the image, stays at the targets of an event, and goes on with
                                   the image. The scan goes on counting meanwhile, so every frame keeps its time; the lines in between are dark

With two galvos the modulator is one more output of the board that moves them, one sample per pixel (Waves). With a resonant mirror it is on a second board,
with one sample per line (lit), so there it cannot follow a pixel.

Everything here is calculated; what plays it is drivers/scanner/ni_galvos.py and drivers/ni_light.py.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, replace

import numpy as np

from .devices import mw_at
from .scan import GALVOS, MEMS, RESONANT, ScanPlan, _volts, pixel_time

IMAGING, OWN = "imaging", "own"  # laser.beam


def timed(cfg: dict) -> bool:
    return bool(cfg["power"].get("timed"))


def same_beam(cfg: dict) -> bool:
    """Stimulation is done with the imaging laser itself."""
    return cfg["laser"].get("beam") == IMAGING


def aims(cfg: dict) -> bool:
    """Events have targets."""
    return bool(cfg["hardware"].get("opto_scan_head")) or same_beam(cfg) or cfg["hardware"].get("slm", "none") != "none"


def lasers(cfg: dict) -> int:
    return 2 if cfg["second_laser"]["present"] and int(cfg["acquisition"].get("lasers") or 1) == 2 else 1


def why_not(cfg: dict) -> str:
    """Why this setup cannot switch its imaging laser as its settings say, or an empty text."""
    mirrors = cfg["scan"]["mirrors"]
    if same_beam(cfg) and mirrors != GALVOS:
        return "Stimulation with the imaging beam needs two galvos: a resonant or MEMS mirror cannot stand still at a target (laser.beam)."
    if (same_beam(cfg) or lasers(cfg) == 2) and not timed(cfg):
        what = "Stimulation with the imaging beam needs" if same_beam(cfg) else "Two lasers in turn need"
        return f"{what} a Pockels cell or AOM that is switched together with the mirrors (power.timed)."
    if not timed(cfg):
        return ""
    from ...drivers import named  # which needs the engine itself
    if not named(cfg, "power").with_mirrors:
        return "The laser power is not set by a Pockels cell or AOM, so it cannot be switched together with the mirrors (hardware.power, power.timed)."
    if mirrors == MEMS:
        return "With a MEMS mirror the imaging laser cannot be switched at exact lines yet (power.timed)."
    boards = [board_of(d["analog_line"]) for d in modulators(cfg) if d["analog_line"]]
    scanner = str(cfg["scanner"]["device"]).lower()
    if mirrors == GALVOS and any(b != scanner for b in boards):
        return "With two galvos the modulator of the imaging laser has to be on the board that moves them (power.analog_line)."
    if mirrors == RESONANT:
        if scanner in boards:
            return "With a resonant mirror the modulator of the imaging laser needs a second board: the outputs of the first one move the scanner (power.analog_line)."
        if len(set(boards)) > 1:
            return "The modulators of both imaging lasers have to be on the same board."
        if cfg["laser"].get("power_control") == "analog" and str(cfg["galvo"]["device"]).lower() in boards:
            return "The modulators of the imaging and of the stimulation laser need a board each: a board has only one clock for its outputs."
    return ""


def board_of(line: str) -> str:
    return str(line).strip("/").split("/")[0].lower()


def modulators(cfg: dict) -> list[dict]:
    """Settings of the modulator of each laser that this setup has."""
    return [cfg["power"], *([cfg["second_laser"]] if cfg["second_laser"]["present"] else [])]


def modulator_volts(d: dict, share, where: str = "power") -> np.ndarray:
    """For these shares of the most light, 0 to 1. A Pockels cell and an AOM let through a squared sine of their voltage. Refused, never clipped."""
    share = np.asarray(share, float)
    if not np.all((share >= 0) & (share <= 1)):  # nor what is not a number
        raise ValueError("A modulator gives 0 to 100 % of its light.")
    zero, full = float(d["zero_v"]), float(d["full_v"])
    lo, hi = (float(v) for v in d["limit_v"])
    if not (lo <= zero <= hi and lo <= full <= hi):
        raise ValueError(f"{where}.zero_v or {where}.full_v is outside {where}.limit_v.")
    return zero + (full - zero) * (share if d.get("curve") == "line" else 2 / np.pi * np.arcsin(np.sqrt(share)))


def percent_for(power: dict, mw, nm: float, curves: dict | None = None, share: float = 1.0) -> np.ndarray:
    """Percent of the modulator for these powers at the sample, from what was measured. ValueError where that is not known or not enough.
    share: of the time with light while it was measured (devices.lit_share). A beam that stays at a target is lit all the time, so there it is more."""
    p = np.linspace(0, float(power["max_percent"]), 1001)
    if mw_at(power, 100, nm, curves) is None:
        raise ValueError(f"the power at the sample was not measured at {nm:g} nm: do that first (Laser power page).")
    there = np.maximum.accumulate([mw_at(power, v, nm, curves) for v in p]) / share
    mw = np.asarray(mw, float)
    if not np.all((mw >= 0) & (mw <= there[-1])):
        raise ValueError(f"the imaging laser gives at most {there[-1]:.4g} mW at the sample at {nm:g} nm.")
    first = np.concatenate([[True], np.diff(there) > 0])  # where it is flat the lowest percentage counts
    return np.interp(mw, there[first], p[first])


class Field:
    """In place of a calibration: the imaging galvos themselves say where a pixel is. The same calls as calibration.GalvoCalibration."""

    def __init__(self, cfg: dict):
        self.cfg, self.points = cfg, []
        self.time = _dt.datetime.now().isoformat(timespec="seconds")

    @property
    def made_with(self) -> dict:
        from .head import geometry
        return geometry(self.cfg)  # always that of now

    def pixels_to_volts(self, xy) -> np.ndarray:
        xy, s, (w, h) = np.atleast_2d(np.asarray(xy, float)), self.cfg["scanner"], (int(self.cfg["scan"][k]) for k in ("pixels", "lines"))
        return np.column_stack([_volts(xy[:, 0], s["galvo_x_v"], w, 1.0), _volts(xy[:, 1], s["galvo_v"], h, 1.0)])

    def pixel_to_volts(self, x, y) -> tuple[float, float]:
        return tuple(float(v) for v in self.pixels_to_volts([[x, y]])[0])

    def summary(self) -> str:
        return "the imaging galvos themselves, no calibration needed"

    def save(self, path) -> None:
        """Nothing that is not in the settings."""


@dataclass(frozen=True)
class Visit:
    """What the imaging beam does away from the image. Samples of the galvos, counted from the first line."""
    on: np.ndarray  # light at a target from here
    off: np.ndarray  # to before here
    percent: np.ndarray
    t: np.ndarray  # from here on it moves to v, eased over `ease` samples
    v: np.ndarray  # volts x, y; NaN: back to the image
    leave: np.ndarray  # the image is dark from here
    back: np.ndarray  # to before here, the first sample of a line
    ease: int
    per_line: int

    def later(self, lines: int) -> "Visit":
        n = lines * self.per_line
        return replace(self, **{k: getattr(self, k) + n for k in ("on", "off", "t", "leave", "back")})

    def lit_s(self, first_line: int, end_line: int, line_rate_hz: float) -> np.ndarray:
        """Seconds of light of each stay at a target within these lines."""
        a, b = first_line * self.per_line, end_line * self.per_line
        return np.clip(np.minimum(self.off, b) - np.maximum(self.on, a), 0, None) / self.per_line / line_rate_hz

    def dark_lines(self, first: int, end: int) -> np.ndarray:
        """For each of these lines: is a part of it missing in the image?"""
        lines, a = np.arange(first, end), self.leave // self.per_line
        k = np.searchsorted(a, lines, side="right") - 1
        return (k >= 0) & (lines * self.per_line < self.back[np.maximum(k, 0)])


def visit(on, off, volts, percent, settle: int, lag: int, per_line: int) -> Visit:
    """Stays at the targets in their order, as short a way as possible: between two of them the beam returns to the image if at least one whole line fits.
    settle: samples of dark before the light comes on. The mirrors follow `lag` samples late, so the voltage has to be there earlier by that."""
    on, off, volts = np.asarray(on, np.int64), np.asarray(off, np.int64), np.asarray(volts, float).reshape(-1, 2)
    ease = settle - lag
    if ease < 1:
        raise ValueError("the time to settle has to be longer than the time by which the mirrors follow late (galvo.settle_us, scan.mirror_lag_us).")
    t, v, leave, back = [], [], [], []
    for k in range(len(on)):
        begin = int(on[k]) - settle
        if k and begin < back[-1] + per_line:  # no whole line fits: it goes straight on
            t.pop(), v.pop(), back.pop()
        else:
            leave.append(begin)
        if k and begin < off[k - 1]:
            raise ValueError("two events overlap in time.")
        t.append(begin), v.append(volts[k])
        t.append(int(off[k])), v.append((np.nan, np.nan))
        back.append(-(-(int(off[k]) + settle) // per_line) * per_line)
    return Visit(on, off, np.asarray(percent, float), np.array(t, np.int64), np.array(v, float), np.array(leave, np.int64), np.array(back, np.int64), ease, per_line)


def lit(plan: ScanPlan, cfg: dict) -> np.ndarray:
    """[laser, sample] of one round, as long as that of the mirrors: is this laser on? A sample is a pixel with two galvos, else a swept line."""
    n = plan.swept_lines * plan.layers
    lines = n * (1 + n % 2 if plan.mirrors == GALVOS else 1)
    line, flyback = np.arange(lines), plan.flyback_lines * plan.line_average
    in_frame, dark = line % plan.swept_lines, bool(cfg["power"]["dark_return"])
    turn = line // plan.swept_lines % plan.lasers  # which laser
    if plan.mirrors != GALVOS:  # a line begins somewhat after its pulse, so one line on both sides stays lit
        on = ~((in_frame >= 1) & (in_frame < flyback - 1)) if dark else np.ones(lines, bool)
        return np.stack([on & (turn == k) for k in range(plan.lasers)])
    w, a_line = plan.roi[2], plan.roi[2] + plan.turn_px
    late, margin = round(float(cfg["scan"]["mirror_lag_us"]) / plan.pixel_us), max(1, plan.turn_px // 4)
    at = (np.arange(lines * a_line) - late + margin) % (lines * a_line)  # when the mirrors are where their voltage was
    line, pixel = np.divmod(at, a_line)
    on = (in_frame[line] >= flyback) & (pixel < w + 2 * margin) if dark else np.ones(len(at), bool)
    return np.stack([on & (turn[line] == k) for k in range(plan.lasers)])


class Waves:
    """Two galvos: the volts of all outputs for any stretch of samples, without an end. rows(): galvo_x, galvo_y, piezo if there is one, then each modulator."""

    def __init__(self, cfg: dict, plan: ScanPlan, wave: dict, pulses=None):
        self.mods, self.plan = modulators(cfg), plan
        self.names = [k for k in ("galvo_x", "galvo_y", "piezo") if k in wave]
        self.wave = np.stack([wave[k] for k in self.names])
        self.lit = lit(plan, cfg)
        if len(self.lit) < len(self.mods):  # the second laser stays dark
            self.lit = np.vstack([self.lit, np.zeros((len(self.mods) - len(self.lit), self.lit.shape[1]), bool)])
        self.visit = None if pulses is None else pulses.visit

    def rows(self, first: int, end: int, percents) -> np.ndarray:
        i = np.arange(first, end)
        at = i % self.wave.shape[1]
        out = self.wave[:, at]
        share = self.lit[:, at] * (np.asarray(percents, float)[:, None] / 100)
        p = self.visit
        if p is not None and len(p.on):
            k = np.searchsorted(p.t, i, side="right") - 1
            if (k >= 0).any():
                image, k = out[:2].T, np.maximum(k, 0)
                to, start = p.v[k], np.vstack([[np.nan, np.nan], p.v])[k]
                to, start = np.where(np.isnan(to), image, to), np.where(np.isnan(start), image, start)
                e = np.clip((i - p.t[k] + 1) / p.ease, 0, 1)
                e = (0.5 - 0.5 * np.cos(np.pi * e))[:, None]  # smooth, also where it joins the moving image
                out[:2] = (start * (1 - e) + to * e).T
            k = np.searchsorted(p.leave, i, side="right") - 1
            share[:, (k >= 0) & (i < p.back[np.maximum(k, 0)])] = 0
            k = np.searchsorted(p.on, i, side="right") - 1
            there = (k >= 0) & (i < p.off[np.maximum(k, 0)])
            share[0, there] = p.percent[k[there]] / 100
        return np.vstack([out, *(modulator_volts(d, s, w) for d, s, w in zip(self.mods, share, ("power", "second_laser")))])


def pixel_rate_hz(cfg: dict) -> float:
    return 1e6 / pixel_time(cfg)


def lag_pixels(cfg: dict) -> int:
    return int(np.ceil(float(cfg["scan"]["mirror_lag_us"]) / pixel_time(cfg) - 1e-9))
