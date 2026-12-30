"""Scan timing of a MEMS mirror, as in two-photon miniscopes (MINI2P: Zong et al. 2022, Cell 185:1240; UCLA 2P miniscope).

One small mirror tilts around two axes. The fast one is driven with a sine near its resonance, or at a low share of it. Nothing gives a line pulse, so
the board plays the sine and samples the detectors from the same clock:

  a line     half a period: a whole number of samples (line_samples), a multiple of 2 * PER_OUTPUT so that the outputs, which are slower, fit
             in too. The frequency is therefore the one next to mems.frequency_hz that the clock of the board can do (frequency)
  a pixel    the mirror moves as a cosine, fast in the middle and slow at the ends. The samples are sorted into pixels of the same width
             (edges) and averaged. The ends, in which the mirror turns, are left out: mems.fill is the used share of the way
  phase      the mirror follows its voltage late, near the resonance by up to half a period: mems.phase_us, then Phase offset (Line)
  slow axis  moves on evenly through the lines and returns in the lines of the flyback without a jump of its speed, because jumps make
             the mirror ring

A mirror that is driven too hard near its resonance breaks. So the frequency has to lie in one of the ranges that the maker or the authors
of the microscope allow (mems.min_hz, max_hz), the voltages below mems.fast_limit_v and slow_limit_v, and the driver starts and ends with a slow ramp.
"""

from __future__ import annotations

import math

import numpy as np

CLOCK_HZ = 100e6  # of the NI boards (X series): the rates are this, divided by a whole number
LEAST_RAMP_MS = 50.0  # a mirror that starts or stops faster rings, and can break
PER_OUTPUT = 4  # samples of the inputs for one of the outputs
MOST_OUTPUT_HZ = 3.34e6  # two outputs of the NI boards (X series)
ASSUMED = {"frequency_hz": 2000.0, "min_hz": 1.0, "max_hz": 1e5, "fast_v": 3.0, "slow_first_v": -3.0, "slow_last_v": 3.0, "fast_limit_v": 4.0,
           "slow_limit_v": 4.0}  # simulated, where the setup says nothing


def known(cfg: dict) -> dict:
    """The section mems. What was not entered is refused, only a simulated scanner goes on with values that mean nothing."""
    from ... import drivers  # here: the drivers use this file
    m, missing = cfg["mems"], [k for k in ASSUMED if cfg["mems"].get(k) in (None, "", [])]
    if missing and not drivers.is_simulated(cfg, "scanner"):
        raise ValueError(f"Not entered in the rig file: {', '.join(f'mems.{k}' for k in missing)}.")
    out = {**m, **{k: ASSUMED[k] for k in missing}}
    if "frequency_hz" in missing and not {"min_hz", "max_hz"} & set(missing):  # the device in devices/ says the range
        out["frequency_hz"] = (float(m["min_hz"]) + float(m["max_hz"])) / 2
    return out


def start_field(cfg: dict, before: str | None) -> None:
    """A new setup gets another scanner than before: a field that a MEMS mirror can do, as many pixels in a line as the inputs can sample, or the usual
    one again. Once it runs, both are chosen in Settings."""
    from ... import drivers
    from ..config import defaults
    usual = defaults("twophoton")["scan"]
    settings = [d.settings if (d := drivers.devices().get(i or "")) else {} for i in (before, cfg["hardware"]["scanner"])]
    was, now = (s.get("scan", {}).get("mirrors") == "mems" for s in settings)
    if was and not now:
        cfg["scan"].update({k: usual[k] for k in ("pixels", "lines", "min_pixels")})
    elif now:
        inputs = drivers.devices().get(cfg["hardware"]["digitizer"] or "")
        c = {**cfg, "digitizer": {**cfg["digitizer"], **(inputs.settings.get("digitizer", {}) if inputs else {})}, "mems": {**cfg["mems"], **settings[1].get("mems", {})}, "_simulate": True}
        pixels = min(256, int(most_pixels(line_samples(c), float(c["mems"]["fill"])) * 0.95 // 8 * 8))  # room for a frequency beside it
        cfg["scan"].update(pixels=pixels, lines=256, min_pixels=min(pixels, usual["min_pixels"]))


def rate_hz(cfg: dict) -> float:
    """Samples per second of each input: the next rate that the clock of the board can do, for the outputs too."""
    wanted = float(cfg["digitizer"]["input_rate_mhz"]) * 1e6
    if not 0 < wanted <= CLOCK_HZ:
        raise ValueError("The rate of the inputs has to be more than 0 (digitizer.input_rate_mhz).")
    rate = CLOCK_HZ / max(1, math.ceil(CLOCK_HZ / wanted - 1e-6))  # not more than the board can do
    if rate / PER_OUTPUT > MOST_OUTPUT_HZ:
        raise ValueError(f"{rate / 1e6:.4g} MS/s are too many: the outputs, which move the mirror, have a quarter of it and can do 3.33 MS/s. "
                         "Enter 12.5 MS/s or less (digitizer.input_rate_mhz).")
    return rate


def line_samples(cfg: dict) -> int:
    wanted = float(known(cfg)["frequency_hz"])
    if wanted <= 0:
        raise ValueError("The frequency of the mirror has to be more than 0 (mems.frequency_hz).")
    step = 2 * PER_OUTPUT
    return max(step, step * round(rate_hz(cfg) / (2 * wanted) / step))


def frequency(cfg: dict) -> float:
    """Of the fast axis, as it is played."""
    return rate_hz(cfg) / (2 * line_samples(cfg))


def most_pixels(samples: int, fill: float) -> int:
    """So many pixels fit into a line, if the fastest one in the middle still gets a sample."""
    return int(fill / math.sin(math.pi / (2 * samples)) + 1e-9)


def middle_samples(pixels: int, samples: int, fill: float) -> float:
    """Samples of a pixel in the middle of a line, where there are fewest."""
    return fill / math.sin(math.pi / (2 * samples)) / pixels


def set_timing(cfg: dict) -> None:
    """The timing of the digitizer follows from the frequency."""
    d, m = cfg["digitizer"], cfg["mems"]
    try:
        check(cfg)
    except ValueError:
        return  # make_plan says it
    rate, samples = rate_hz(cfg), line_samples(cfg)
    d.update(samples_per_pixel=round(middle_samples(int(cfg["scan"]["pixels"]), samples, float(m["fill"])), 3), sample_rate_mhz=rate / 1e6,
             start_delay=round(float(m["phase_us"]) * rate / 1e6))


def check(cfg: dict) -> None:
    m, fill, pixels = known(cfg), float(cfg["mems"]["fill"]), int(cfg["scan"]["pixels"])
    if not 0.3 <= fill <= 1:
        raise ValueError("The used share of a line has to be 0.3 to 1 (mems.fill).")
    if not float(m["ramp_ms"]) >= LEAST_RAMP_MS:
        raise ValueError(f"The MEMS mirror has to start and stop slowly, in {LEAST_RAMP_MS:g} ms or more (mems.ramp_ms). Faster can break it.")
    samples, f = line_samples(cfg), frequency(cfg)
    lo, hi = float(m["min_hz"]), float(m["max_hz"])
    if not lo <= f <= hi:
        raise ValueError(f"The MEMS mirror would swing at {f:.1f} Hz; {lo:g} to {hi:g} Hz are allowed (mems.min_hz, max_hz). Outside it can break.")
    if not 0 <= float(m["phase_us"]) <= 1e6 / f:
        raise ValueError(f"The mirror follows its voltage by 0 to {1e6 / f:.0f} µs, one period (mems.phase_us).")
    if pixels > most_pixels(samples, fill):
        raise ValueError(f"{pixels} pixels in a line need more samples than the board takes: at {f:.0f} Hz and {rate_hz(cfg) / 1e6:.3g} MS/s at most "
                         f"{most_pixels(samples, fill)} are possible (scan.pixels, digitizer.input_rate_mhz).")


def edges(plan) -> np.ndarray:
    """For each pixel of a line of the region its first sample, and at the end the first one that is not used any more."""
    x0, _, w, _ = plan.roi
    at = -np.cos(np.pi * (np.arange(plan.line_samples) + 0.5) / plan.line_samples) / plan.fill
    return np.searchsorted(at, -1 + 2 * np.arange(x0, x0 + w + 1) / plan.full[0] - 1e-9)


def waveforms(plan, m: dict, phase: int = 0) -> dict:
    """Volts of the outputs for one round, PER_OUTPUT samples of the inputs apart: {"galvo_x": fast axis, "galvo_y": slow axis}. A round is all
    layers; two of them if they have an odd number of lines together, because every second line goes back.
    phase: by so many samples of the inputs the mirror is late. The fast axis is read later by this; the slow one, which follows at once, is
    played later."""
    _, y0, _, h = plan.roi
    n, lines = plan.flyback_lines, h * plan.layers
    rounds = 1 + lines % 2
    per_line = plan.line_samples // PER_OUTPUT
    x = -np.cos(np.pi * (np.arange(per_line * lines * rounds) + 0.5) / per_line)
    t = (np.arange(per_line * h) + 0.5) / per_line  # in lines
    y = t - 0.5
    back = t < n
    if n:
        s = t[back] / n
        y[back] = (2 * s ** 3 - 3 * s ** 2 + 1) * (h - 0.5) + (s ** 3 - 2 * s ** 2 + s) * n + (3 * s ** 2 - 2 * s ** 3) * (n - 0.5) + (s ** 3 - s ** 2) * n
    first, last = float(m["slow_first_v"]), float(m["slow_last_v"])
    out = {"galvo_x": float(m["fast_v"]) / plan.zoom * x,
           "galvo_y": np.roll(np.tile((first + last) / 2 + (last - first) * ((y0 + y) / (plan.full[1] - 1) - 0.5) / plan.zoom, plan.layers * rounds),
                              round(phase / PER_OUTPUT))}
    for v, axis in zip(out.values(), ("fast", "slow")):
        most = float(m[f"{axis}_limit_v"])
        if not np.abs(v).max() <= most + 1e-9:  # so that "not a number" is refused too
            raise ValueError(f"The {axis} axis of the MEMS mirror would get {np.abs(v).max():.3g} V; {most:g} V are allowed (mems.{axis}_limit_v).")
    return out


def ramp(first: int, count: int, length: int) -> np.ndarray:
    """0 to 1 without a jump of the speed, for the samples from first on: how far the mirror swings after the start."""
    return 0.5 - 0.5 * np.cos(np.pi * np.clip((np.arange(first, first + count) + 1) / max(1, length), 0, 1))
