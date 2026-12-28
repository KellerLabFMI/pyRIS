"""How the head has moved during fMRI: each volume is laid onto the mean of all by shifting and turning. No Qt.

    moved = find(bold)
    moved.shift, moved.turn        # [volumes x 3] mm to the right, front, top; degrees around these axes. 0: as in the mean of all volumes
    moved.step                     # mm from each volume to the next, the turn counted on a ball of 50 mm (Power et al. 2012, NeuroImage 59:2142)
    moved.regressors               # for Bold.follow: what in the signal goes along with the movement is not counted for the task

The images themselves are not moved. Slices that were taken at different moments of a volume are treated as if taken together.
"""

from __future__ import annotations

import numpy as np
from scipy import ndimage

BALL_MM = 50.0
MUCH_MM = 0.5  # from one volume to the next: what is usually left out or looked at
SMOOTH_MM = 5.0
POINTS = 15_000
ENOUGH_MM = 0.002


class Movement:
    def __init__(self, shift: np.ndarray, turn: np.ndarray):
        self.shift, self.turn = shift, turn
        all_ = np.column_stack([shift, np.deg2rad(turn) * BALL_MM])
        self.step = np.r_[0.0, np.abs(np.diff(all_, axis=0)).sum(1)]
        self.regressors = all_ - all_.mean(0)

    @property
    def often(self) -> int:
        return int((self.step > MUCH_MM).sum())


def _matrix(p: np.ndarray, middle: np.ndarray) -> np.ndarray:
    """p: shift in mm, turn in radians around the middle."""
    angle = np.linalg.norm(p[3:])
    out = np.eye(4)
    if angle > 1e-12:
        x, y, z = p[3:] / angle
        k = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
        out[:3, :3] += np.sin(angle) * k + (1 - np.cos(angle)) * k @ k
    out[:3, 3] = middle + p[:3] - out[:3, :3] @ middle
    return out


def _numbers(m: np.ndarray, middle: np.ndarray) -> np.ndarray:
    turn = 0.5 * np.array([m[2, 1] - m[1, 2], m[0, 2] - m[2, 0], m[1, 0] - m[0, 1]])  # the sine of the angle: a head turns little
    return np.r_[m[:3, :3] @ middle + m[:3, 3] - middle, turn]


def find(bold, wait=lambda: None, tell=lambda share: None) -> Movement:
    """bold: fmri.Bold. ValueError if it cannot be found."""
    sigma = SMOOTH_MM / 2.3548 / np.asarray(bold.mm)
    mean = ndimage.gaussian_filter(bold.mean.astype(np.float32), sigma)
    slopes = np.stack(np.gradient(mean), -1)  # per voxel
    around = ndimage.binary_dilation(bold.mask, iterations=2)  # its edge says most
    at = np.argwhere(around)
    edge = ((at >= 2) & (at < np.array(mean.shape) - 2)).all(1)
    at = at[edge][::max(1, int(edge.sum()) // POINTS)]
    if len(at) < 200:
        raise ValueError("the brain is too small in these images to find its movement")
    back = np.linalg.inv(bold.affine)
    places, middle = bold.place(at), bold.place(bold.voxels.mean(0))
    want = mean[tuple(at.T)]
    slope = slopes[tuple(at.T)] @ back[:3, :3]  # per mm to the right, front, top
    design = np.column_stack([slope, np.cross(places - middle, slope), want])  # the last one: a volume that is brighter as a whole
    solve = np.linalg.pinv(design)
    m, out = np.eye(4), np.empty((bold.n, 6))
    for j in range(bold.n):
        wait()
        volume = ndimage.gaussian_filter(bold.data[..., j].astype(np.float32), sigma)
        for _ in range(15):  # begins where the volume before was
            now = back @ m
            seen = ndimage.map_coordinates(volume, (places @ now[:3, :3].T + now[:3, 3]).T, order=1, mode="nearest")
            p = solve @ (want - seen)
            m = m @ _matrix(p[:6], middle)
            if np.abs(p[:3]).max() < ENOUGH_MM and np.abs(p[3:6]).max() * BALL_MM < ENOUGH_MM:
                break
        out[j] = _numbers(m, middle)
        tell((j + 1) / bold.n)
    if np.abs(out[:, :3]).max() > 40 or not np.isfinite(out).all():
        raise ValueError("the volumes are too different to find the movement of the head")
    return Movement(out[:, :3], np.rad2deg(out[:, 3:]))
