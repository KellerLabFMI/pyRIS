"""How strong each frequency is in a signal."""

from __future__ import annotations

import numpy as np
from scipy.signal import welch

PART_S = 2.0  # the mean of stretches of this length: 0.5 Hz from one value to the next


def spectrum(x: np.ndarray, rate: float, highest: float) -> tuple[np.ndarray, np.ndarray]:
    """(Hz, units of x per root of Hz) from 0.5 Hz to highest. Empty if x is shorter than PART_S."""
    n = round(PART_S * rate)
    if len(x) < n:
        return np.zeros(0), np.zeros(0)
    f, power = welch(x, rate, nperseg=n)
    use = (f > 0) & (f <= highest)
    return f[use], np.sqrt(power[use])
