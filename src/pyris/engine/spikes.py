"""Estimated spikes from the calcium trace of an ROI, for the data viewer. Read only, no Qt.

    s = estimate(values, fps, decay_s)      # values: mean of the ROI in each frame; s: in each frame by how much ΔF/F jumped up there

The calcium jumps up with each spike and decays with the time constant of the indicator (1/e). Those jumps are looked for, none of them negative, whose sum of
decays lies closest to the trace (OASIS, Friedrich, Zhou and Paninski 2017, PLoS Comput Biol 13:e1005423; written anew from the paper). There is no penalty for
many small jumps, no rise time and no fit of the decay for each cell: compared with recorded spikes none of them helped, and a decay that is wrong by a factor of two
hardly mattered (Pachitariu, Stringer and Harris 2018, J Neurosci 38:7976). Before that the slow baseline is taken off: the trace, smoothed, of it the lowest
value within a minute, and of these the highest.

What comes out is no number of spikes, and cannot be compared between cells: how much one spike gives is not known. Noise also gives small jumps.
"""

from __future__ import annotations

import math

import numpy as np

OF_THE_LAB_S = {"GCaMP6f": 0.7, "GCaMP6s": 1.3, "jGCaMP8s": 0.5, "jGCaMP8m": 0.3, "jGCaMP7f": 0.45, "jRGECO1a": 0.7,
                "GCaMP5G": 1.2}  # those in the papers of the lab. GCaMP5G: 1.7 times that of GCaMP6f (Chen et al. 2013, Nature 499:295)
DECAYS_S = {**OF_THE_LAB_S, "GCaMP6m": 1.0, "jGCaMP7s": 1.0, "jGCaMP8f": 0.25, "OGB-1": 1.25, "jRCaMP1a": 2.0}  # 1/e, as usual for cells of mice
RED_NM = 570  # channels from here on
SHORTEST_S, LONGEST_S = 0.05, 10.0
BASELINE_S = 60.0  # the baseline does not change faster
SMOOTH_S = 0.5  # sigma, before the lowest value is taken: else that is the noise
PER_DECAY = 2.0  # frames in one decay time at least, else a jump cannot be told from noise


def usual(channel: str) -> str:
    """The indicator of a channel for which none was chosen yet. channel: with its wavelength, as ch525."""
    nm = "".join(c for c in channel if c.isdigit())
    return "jRGECO1a" if nm and int(nm) >= RED_NM else "GCaMP6f"


def lowest_rate(decay_s: float) -> float:
    """Frames per second that are needed."""
    return PER_DECAY / decay_s


def baseline(y: np.ndarray, fps: float) -> np.ndarray:
    """Without scipy: loading that would hold up the window when the button is pressed."""
    sigma = max(1.0, SMOOTH_S * fps)
    far = int(4 * sigma + 0.5)
    bell = np.exp(-0.5 * (np.arange(-far, far + 1) / sigma) ** 2)
    smooth = np.convolve(np.pad(y, far, mode="edge"), bell / bell.sum(), mode="valid")
    half = max(1, int(round(BASELINE_S * fps / 2)))
    return -_lowest(-_lowest(smooth, half), half)


def _lowest(y: np.ndarray, half: int) -> np.ndarray:
    """For each value the lowest among it and the half before and after it. From the lowest up to there and from there on, in blocks as long as the window."""
    width, n = 2 * half + 1, len(y)
    blocks = np.pad(y, (half, half + -(n + 2 * half) % width), mode="edge").reshape(-1, width)
    until = np.minimum.accumulate(blocks, axis=1).ravel()
    after = np.minimum.accumulate(blocks[:, ::-1], axis=1)[:, ::-1].ravel()
    return np.minimum(after[:n], until[width - 1:width - 1 + n])


def jumps(y: np.ndarray, keep: float) -> np.ndarray:
    """keep: what is left of the calcium from one frame to the next, 0 to 1. Pools of frames in which it only decays; a pool that would begin below
    the end of the one before it is put together with that one."""
    value, weight, length = [], [], []  # of each pool: calcium in its first frame, sum of the squares of its decay, frames
    power = np.power(keep, np.arange(len(y) + 1)).tolist()
    square = keep * keep
    for now in y.tolist():
        v, w, n = now, 1.0, 1
        while value and v < value[-1] * power[length[-1]]:
            v0, w0, n0 = value.pop(), weight.pop(), length.pop()
            down = power[n0]
            total = w0 + down * down * w
            v, w, n = (w0 * v0 + down * w * v) / total, total, n0 + n
        if not value and v < 0:
            v = 0.0
        value.append(v)
        weight.append(w)
        length.append(n)
    first = np.cumsum([0, *length[:-1]])
    value, out = np.maximum(value, 0.0), np.zeros(len(y))
    out[first] = value
    out[first[1:]] -= value[:-1] * np.array(power)[length[:-1]]
    out[0] = 0.0  # what was there before the recording began
    return np.maximum(out, 0.0)


def estimate(values: np.ndarray, fps: float, decay_s: float) -> np.ndarray:
    """All NaN without a positive median. A blank frame (NaN) is NaN in the result; the line between its neighbours stands for it in the calculation."""
    ok = np.isfinite(values)
    median = float(np.median(values[ok])) if ok.any() else 0.0
    if median <= 0:
        return np.full(len(values), np.nan)
    y = values / median
    if not ok.all():
        at = np.arange(len(y))
        y = np.interp(at, at[ok], y[ok])
    out = jumps(y - baseline(y, fps), math.exp(-1 / (fps * decay_s)))
    out[~ok] = np.nan
    return out
