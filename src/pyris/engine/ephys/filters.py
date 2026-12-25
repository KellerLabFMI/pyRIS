"""Filters for the ePhys signals of a finished recording, only to look at them: low-pass, high-pass, band-pass, and a notch for the hum of the mains.

    f = Filter.of({"kind": "band", "low_hz": 1, "high_hz": 300, "notch": True}, rate)
    y = f(x, rate)      # [channels x samples]. What is nearer than f.lead_s to an end of x is not right yet

It gives what a Butterworth filter of second order gives that runs forwards and then backwards, in MATLAB filtfilt(butter(2, ...)): nothing is moved in time, so
the signals stay in line with the images, and half of the amplitude is left at the limits. It is computed with the Fourier transform, and that of a piece that is
longer by lead_s at both ends is enough. So any piece of a long recording can be filtered by itself, first the one that is on the screen.

The filter of the live view (view.py) runs forwards only, because it does not know what comes next.
"""

from __future__ import annotations

from functools import lru_cache
from typing import NamedTuple

import numpy as np

MAINS_HZ = 50.0
NOTCH_HZ = 2.0  # width of the notch: the mains are not at 50 Hz exactly
READY = {"lfp": (1.0, 300.0), "spikes": (300.0, 6000.0)}  # ready-made band-passes
START = {"kind": "none", "low_hz": 1.0, "high_hz": 300.0, "notch": False}  # kind: none | low (pass) | high (pass) | band (pass) | one of READY
LEAD = 1.8  # periods of a limit after which less than a ten-thousandth of a step is left


def settings(given) -> dict:
    """What was chosen, with what is missing or makes no sense as at first."""
    given = given if isinstance(given, dict) else {}
    out = dict(START)
    if given.get("kind") in ("none", "low", "high", "band", *READY):
        out["kind"] = given["kind"]
    for k in ("low_hz", "high_hz"):
        if isinstance(v := given.get(k), (int, float)) and 0 < v < 1e6:
            out[k] = float(v)
    out["notch"] = given.get("notch") is True
    if out["kind"] in READY:
        out["low_hz"], out["high_hz"] = READY[out["kind"]]
    return out


class Filter(NamedTuple):
    """In Hz. low, high: what is slower than the one and quicker than the other is taken out, 0: no limit. notch: this frequency is, 0: none."""
    low: float = 0.0
    high: float = 0.0
    notch: float = 0.0

    @classmethod
    def of(cls, chosen: dict, rate: float) -> Filter:
        """chosen: as START. A limit that these samples cannot have (half their rate, or more) is none. ValueError if the lower one is not below the other."""
        c = settings(chosen)
        low, high = c["low_hz"] if c["kind"] not in ("none", "low") else 0.0, c["high_hz"] if c["kind"] not in ("none", "high") else 0.0
        if low and high and low >= high:
            raise ValueError(f"{low:g} Hz is not below {high:g} Hz")
        if low >= rate / 2:
            raise ValueError(f"the signal has nothing above {rate / 2:g} Hz")
        return cls(low, high if high < rate / 2 else 0.0, MAINS_HZ if c["notch"] and MAINS_HZ + NOTCH_HZ < rate / 2 else 0.0)

    @property
    def lead_s(self) -> float:
        """What is farther than this from a sample does not count for it."""
        band = 1 / self.low + 2 / (self.high - self.low) if self.low and self.high else 1 / (self.low or self.high) if any(self[:2]) else 0.0
        return LEAD * max(band, 2 / NOTCH_HZ if self.notch else 0.0)

    @property
    def words(self) -> str:
        low, high = self.low, self.high
        band = f"{low:g} to {high:g} Hz" if low and high else f"from {low:g} Hz" if low else f"up to {high:g} Hz" if high else ""
        return ", ".join(w for w in (band, f"no {self.notch:g} Hz" if self.notch else "") if w)

    def __call__(self, x: np.ndarray, rate: float) -> np.ndarray:
        """x may be used for the work."""
        from scipy import fft  # not before somebody wants a filter
        n = x.shape[-1]
        parts = fft.rfft(x, axis=-1, workers=2, overwrite_x=True)
        parts *= _left(self, n, float(rate))
        return fft.irfft(parts, n, axis=-1, workers=2, overwrite_x=True)


@lru_cache(maxsize=4)
def _left(f: Filter, n: int, rate: float) -> np.ndarray:
    """What is left of each frequency in n samples: 1 / (1 + q⁴), where q is 1 at the limits."""
    def scale(hz):  # as the digital filter has it, which ends at half the sampling rate
        return np.tan(np.pi * hz / rate)
    x, out = scale(np.arange(n // 2 + 1) * (rate / n)), np.ones(n // 2 + 1)
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        if f.low and f.high:
            a, b = scale(f.low), scale(f.high)
            out /= 1 + ((x * x - a * b) / (x * (b - a))) ** 4
        elif f.low:
            out /= 1 + (scale(f.low) / x) ** 4
        elif f.high:
            out /= 1 + (x / scale(f.high)) ** 4
        if f.notch:
            a, b = scale(f.notch - NOTCH_HZ / 2), scale(f.notch + NOTCH_HZ / 2)
            out /= 1 + (x * (b - a) / (x * x - a * b)) ** 4
    return np.nan_to_num(out, nan=0.0).astype(np.float32)
