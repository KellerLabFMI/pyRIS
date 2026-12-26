"""Places where a spine may point straight up or down: bright spots on a dendrite.

From above such a spine lies on its dendrite, and a network that looks at one depth sees no more than a swelling. So these places are asked about, too, with the
views from the side and in 3D. Up and down are the same here: only the brightness from above counts. What lies there is for people to say: a spine, a swelling, or
something that passes above or below.
"""

from __future__ import annotations

import numpy as np
from scipy import ndimage

SOFT_UM = 0.25  # sigma, less than the blur of the microscope
THICK_UM = 1.2  # what is thicker than twice this is no dendrite
OUT_UM = np.arange(1.3, 2.7, 0.2)  # so far from the spot the dendrite is looked for, on both sides
TURNS = np.deg2rad(np.arange(0, 360, 10))
BRIGHTER = 1.5  # the spot, against the dendrite on both sides
STRAIGHT = 130  # degrees between the two sides: with less, the spot lies beside the bend of something
NOISE = 5.0  # the dendrite, against what is seen between the bright structures
THIRD = 0.6  # with a third way outwards that is so bright against the two others, it is a branch or a crossing
MARGIN_UM = 3.0


def _thin(image: np.ndarray, um: float) -> np.ndarray:
    soft, r = ndimage.gaussian_filter(image.astype(np.float32), SOFT_UM / um), int(np.ceil(THICK_UM / um))
    disk = np.hypot(*np.mgrid[-r:r + 1, -r:r + 1]) * um <= THICK_UM
    return soft - ndimage.grey_opening(soft, footprint=disk, mode="nearest")


def places(images: np.ndarray, near: np.ndarray, um: float, not_here: np.ndarray, apart_um: float = 1.2) -> np.ndarray:
    """[place, (line, pixel)], first those on the brightest dendrites. images [depth, line, pixel]: the depths that are asked about; near: these and more depths
    above and below, in which something may cross. um: of a pixel. not_here [mark, (line, pixel)]: what is asked about anyway."""
    here, wide = _thin(images.mean(0), um), _thin(near.max(0), um)
    noise = max(float(np.percentile(here, 75)), 1e-6)
    top = np.argwhere((here == ndimage.maximum_filter(here, 2 * int(round(0.7 / um)) + 1)) & (here > BRIGHTER * NOISE * noise))
    edge = MARGIN_UM / um
    top = top[(top.min(1) >= edge) & (top[:, 0] < here.shape[0] - edge) & (top[:, 1] < here.shape[1] - edge)] if len(top) else top
    if len(not_here) and len(top):
        top = top[np.hypot(*(top[:, None] - np.asarray(not_here)[None]).transpose(2, 0, 1)).min(1) * um > apart_um]
    if not len(top):
        return np.zeros((0, 2))
    out = [], []
    away = OUT_UM[:, None] / um * np.stack([np.sin(TURNS), np.cos(TURNS)])[:, None]  # [(line, pixel), step outwards, direction]
    apart = np.abs((np.arange(len(TURNS))[:, None] - np.arange(len(TURNS)) + len(TURNS) // 2) % len(TURNS) - len(TURNS) // 2) * 360 // len(TURNS)
    for y, x in top:
        at = away + np.array([y, x])[:, None, None]
        rays, others = (np.percentile(ndimage.map_coordinates(a, at, order=1), 30, axis=0) for a in (here, wide))
        one = int(rays.argmax())
        other = int(np.where(apart[one] >= STRAIGHT, rays, -np.inf).argmax())
        dendrite = (rays[one] + rays[other]) / 2
        third = np.where((apart[one] >= 40) & (apart[other] >= 40), others, -np.inf).max()
        if rays[other] > max(NOISE * noise, 0.4 * rays[one]) and here[y, x] > BRIGHTER * dendrite and third < THIRD * (others[one] + others[other]) / 2:
            out[0].append((y, x))
            out[1].append(dendrite)
    return np.array(out[0], float).reshape(-1, 2)[np.argsort(out[1])[::-1]]
