"""What is recorded: a time series, a z series, or both together, and how it is divided into files.

A Segment is recorded without a pause at one depth. Between two segments the stage moves and the frames that come
meanwhile are not saved. The scanner runs on all the time, so every time is a number of frames.
A `round` is one frame of every piezo layer (without layers: one frame).
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field

import numpy as np

from ..files import file_minutes
from .devices import check_power
from .opto import Pulses
from .scan import ScanPlan


@dataclass(frozen=True)
class Segment:
    rounds: int
    z_um: float | None = None  # fine + coarse z of the stage; None: it stays where it is
    depth: int = 0  # number of the depth
    stack: int = 0  # number of the stack
    power: float | None = None  # %; None: unchanged
    gains: tuple | None = None
    start_round: int = 0  # not before this many rounds after the start of the recording


@dataclass
class Acquisition:
    kind: str
    segments: list = field(default_factory=list)
    files: list = field(default_factory=list)  # rounds in each file
    depths: list = field(default_factory=list)  # µm
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    seconds: float = 0.0  # about, with the moves
    pulses: Pulses | None = None  # of the opto laser

    @property
    def rounds(self) -> int:
        return sum(s.rounds for s in self.segments)

    @property
    def uses_z(self) -> bool:
        return self.kind != "time"


def depths(start: float, stop: float, step: float) -> np.ndarray:
    """From start towards stop in whole steps; the last one is at stop or less than a step before it."""
    if step <= 0:
        raise ValueError("The step has to be larger than 0.")
    n = int(np.floor(abs(stop - start) / step + 1e-6)) + 1
    return start + np.sign(stop - start) * step * np.arange(n)


def compensation(z: dict, at: np.ndarray) -> tuple[list, list]:
    """(laser power, gains) for each depth, None where nothing is compensated. Light is lost exponentially with depth,
    so the power goes up exponentially from its value at start to that at stop; the gain goes in a straight line."""
    start, stop = float(z["start_um"]), float(z["stop_um"])
    share = np.zeros(len(at)) if stop == start else (at - start) / (stop - start)
    power = gains = [None] * len(at)
    if z.get("power_on"):
        a, b = (float(v) for v in z["power_percent"])
        if min(a, b) <= 0:
            raise ValueError("Laser compensation needs a power above 0 % at start and stop.")
        power = [float(v) for v in a * (b / a) ** share]
    if z.get("gain_on"):
        a, b = (np.asarray(v, float) for v in z["gain_percent"])
        gains = [tuple(float(v) for v in a + (b - a) * s) for s in share]
    return power, gains


def split(blocks: list[int], most: int) -> list[int]:
    """Rounds in each file. A block (a stack, or the time series of one depth) stays whole where it fits."""
    out, now = [], 0
    for n in blocks:
        if now and now + n > most:
            out.append(now)
            now = 0
        while n > most:
            out.append(most)
            n -= most
        now += n
    return out + [now] if now else out


def plan_acquisition(cfg: dict, scan: ScanPlan, wavelength_nm: float = 0.0) -> Acquisition:
    a, z, rate = cfg["acquisition"], cfg["zseries"], scan.rate_hz
    kind = a["type"]
    out = Acquisition(kind)
    minutes = file_minutes(cfg)
    most = max(1, int(round(minutes * 60 * rate))) if minutes else sys.maxsize
    if kind == "time":
        n = int(round(float(a["duration_s"]) * rate))
        if n < 1:
            out.errors.append("The recording is shorter than one frame.")
            return out
        out.segments, out.files, out.seconds = [Segment(n)], split([n], most), n / rate
        return out
    if z["start_um"] is None or z["stop_um"] is None:
        out.errors.append("Set the start and the stop position of the z series first.")
        return out
    try:
        at = depths(float(z["start_um"]), float(z["stop_um"]), float(z["step_um"]))
        power, gains = compensation(z, at)
        for p in power:
            if p is not None:
                if p > float(cfg["power"]["max_percent"]):
                    raise ValueError(f"The laser compensation needs {p:.0f} %, more than the allowed "
                                     f"{float(cfg['power']['max_percent']):g} %.")
                check_power(cfg["power"], p, wavelength_nm, cfg.get("_power_curves"))
        top = float(cfg["detector"]["max_percent"])
        if any(g is not None and not 0 <= min(g) <= max(g) <= top for g in gains):
            raise ValueError(f"The gain compensation leaves 0 to {top:g} %.")
    except ValueError as error:
        out.errors.append(str(error))
        return out
    out.depths = [float(v) for v in at]
    if len(at) > 2000:
        out.errors.append(f"{len(at)} depths: use a larger step.")
        return out
    move = 0.3 + int(z["settle_frames"]) / scan.look_rate_hz + (scan.frame_average - 1) / 2 / scan.look_rate_hz  # and until the next frame begins  # about, for the estimate only
    frames = max(1, int(z["frames"]))
    time_at_depth = kind == "time_z" and z["order"] == "depths"
    if time_at_depth:
        frames = max(1, int(round(float(z["depth_duration_s"]) * rate)))
    stacks = max(1, int(z["repeats"])) if kind == "time_z" and not time_at_depth else 1
    interval = int(round(float(z["interval_s"]) * rate)) if stacks > 1 else 0
    for s in range(stacks):
        out.segments += [Segment(frames, float(v), i, s, power[i], gains[i], s * interval if i == 0 else 0)
                         for i, v in enumerate(at)]
    one = len(at) * (frames / rate + move)
    out.seconds = one if stacks == 1 else max(one, interval / rate) * (stacks - 1) + one
    if interval and one > interval / rate:
        out.warnings.append(f"One stack takes about {one:.0f} s, longer than the interval: the stacks follow each other "
                            "without a pause.")
    out.files = split([frames] * len(at) if time_at_depth else [frames * len(at)] * stacks, most)
    return out
