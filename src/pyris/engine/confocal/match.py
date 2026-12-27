"""Do the exposure of the camera and the turning of the disk fit together?

A disk draws its pattern of pinholes over the whole image several times per turn (images_per_turn: 12 for a Yokogawa CSU-X1). An exposure that is not a
whole number of these scans leaves a part of the image with one scan more than the rest: stripes. With n + f scans, f the broken part, the part f of the
image has n + 1 scans and the rest n, so their brightness differs by 1/n and its standard deviation over the image is sqrt(f (1 - f)) / (n + f).

That is the worst case with sharp edges, for light that is on and off at once. Camera and disk run on clocks of their own, so the stripes also move from
frame to frame.
"""

from __future__ import annotations

import math

STRIPES = 0.01  # of the brightness: from here on they are told


def scans(exposure_s: float, rpm: float, images_per_turn: float) -> float:
    """How often the pattern is drawn over the image in one exposure."""
    return exposure_s * rpm / 60 * images_per_turn


def stripes(n: float) -> float:
    """Standard deviation of the brightness over the image, as a part of it."""
    if n <= 0:
        return math.inf
    f = n - math.floor(n)
    return math.sqrt(f * (1 - f)) / n if n >= 1 else math.sqrt((1 - n) / n)


def fits(n: float) -> bool:
    return n > 1 - 1e-3 and stripes(n) <= STRIPES


def fitting_rpm(exposure_s: float, images_per_turn: float, lowest: float, highest: float) -> float | None:
    """The highest speed in this range with a whole number of scans, in whole rpm as the units take it. None: there is none."""
    k = math.floor(scans(exposure_s, highest, images_per_turn) + 1e-9)
    while k >= 1:
        exact = 60 * k / (exposure_s * images_per_turn)
        if exact < lowest:
            return None
        rpm = min(round(exact), math.floor(highest))
        if rpm >= lowest and fits(scans(exposure_s, rpm, images_per_turn)):
            return float(rpm)
        k -= 1
    return None


def fitting_exposure(exposure_s: float, rpm: float, images_per_turn: float) -> float:
    """The nearest exposure with a whole number of scans, for a disk whose speed cannot be changed."""
    return max(1, round(scans(exposure_s, rpm, images_per_turn))) * 60 / (rpm * images_per_turn)
