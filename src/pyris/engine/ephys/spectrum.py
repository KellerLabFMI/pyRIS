"""How strong each frequency is in a signal."""

from __future__ import annotations

import numpy as np

PART_S = 2.0  # the mean of stretches of this length: 0.5 Hz from one value to the next


def spectrum(x: np.ndarray, rate: float, highest: float) -> tuple[np.ndarray, np.ndarray]:
    """(Hz, units of x per root of Hz) from 0.5 Hz to highest. Empty if x is shorter than PART_S."""
    n = round(PART_S * rate)
    if len(x) < n:
        return np.zeros(0), np.zeros(0)
    f = np.fft.rfftfreq(n, 1 / rate)
    use = (f > 0) & (f <= highest)
    return f[use], np.sqrt(_welch(np.asarray(x, float), rate, n)[use])


def _welch(x: np.ndarray, rate: float, n: int) -> np.ndarray:
    """What scipy.signal.welch gives with its defaults. Not taken from there: loading scipy.signal takes a second or more, and the windows
    of all setups would wait for it when they open."""
    window = 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(n) / n)
    step = n - n // 2
    power = np.zeros(n // 2 + 1)
    starts = range(0, len(x) - n + 1, step)
    for i in starts:
        part = x[i:i + n]
        power += np.abs(np.fft.rfft((part - part.mean()) * window)) ** 2
    power *= 2 / (len(starts) * rate * (window ** 2).sum())
    power[0] /= 2
    if n % 2 == 0:
        power[-1] /= 2
    return power
