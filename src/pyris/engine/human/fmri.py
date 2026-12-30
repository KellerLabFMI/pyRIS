"""What is usually done with fMRI, for the 3D window of the data viewer. No Qt. The file is not changed.

    brain = Bold(volumes)                        # formats/nifti.py; finds the brain in the images
    found = brain.follow(regressor)              # t of each voxel: how well it follows a task or a signal
    regressor = brain.expected(on, off)          # a task, as the blood flow follows it
    brain.changes(voxels)                        # % of the mean over time, without the drift

The map is a general linear model with one regressor and slow cosines for the drift. Neighbouring volumes are alike, which would make every t too large, so data
and model are both freed of that with one autocorrelation of first order for the whole brain, as SPM does. The images are not moved, but what goes along with the movement of the head can be left out of the map (movement.py).
"""

from __future__ import annotations

import numpy as np
from scipy import ndimage, special, stats

DRIFT_S = 128.0  # slower than this is drift
SMOOTH_MM = 5.0  # full width at half maximum
FINE_S = 0.1


def brain_mask(mean: np.ndarray) -> np.ndarray:
    """The largest bright thing in the images, without holes."""
    counts, edges = np.histogram(mean, 256)
    middle = (edges[1:] + edges[:-1]) / 2
    w, m = np.cumsum(counts), np.cumsum(counts * middle)
    between = (m[-1] * w / w[-1] - m) ** 2 / np.maximum(w * (w[-1] - w), 1)
    mask = ndimage.binary_opening(mean > middle[between.argmax()], iterations=2)
    parts, n = ndimage.label(mask)
    if not n:
        raise ValueError("no brain can be found in these images")
    mask = parts == 1 + np.argmax(ndimage.sum(mask, parts, range(1, n + 1)))
    mask = ndimage.binary_closing(np.pad(mask, 4), iterations=3)[4:-4, 4:-4, 4:-4]
    return ndimage.binary_fill_holes(mask)


def response(seconds: np.ndarray) -> np.ndarray:
    """How the blood flow answers to a short event (the two gammas of SPM)."""
    out = stats.gamma.pdf(seconds, 6) - stats.gamma.pdf(seconds, 16) / 6
    return out / out.sum()


class Bold:
    def __init__(self, volumes, wait=lambda: None):
        """volumes: formats.nifti.Volumes with several times."""
        if not volumes.tr:
            raise ValueError("the file has no time between two volumes")
        self.data, self.affine, self.mm, self.tr = volumes.data, volumes.affine, volumes.mm, volumes.tr
        self.n = self.data.shape[3]
        self.t = np.arange(self.n) * self.tr
        wait()
        self.mean = np.mean(self.data, axis=3, dtype=np.float32)
        self.mask = brain_mask(self.mean)
        self.voxels = np.argwhere(self.mask)
        self.drift = np.stack([np.cos(np.pi * (np.arange(self.n) + 0.5) * j / self.n) for j in range(int(2 * self.n * self.tr / DRIFT_S) + 1)], 1)
        self._smooth: dict[float, np.ndarray] = {}
        self._wait = wait

    def place(self, voxels) -> np.ndarray:
        """mm in the space of the scanner (right, front, top)."""
        return np.asarray(voxels, float) @ self.affine[:3, :3].T + self.affine[:3, 3]

    # ------------------------------------------------------------------ what a voxel may follow
    def expected(self, on, off) -> np.ndarray:
        """Of a task that is on between these times. An event without a length counts for a tenth of a second."""
        fine = np.arange(-30.0, self.n * self.tr, FINE_S)
        box = np.zeros(len(fine))
        for a, b in zip(np.atleast_1d(on), np.atleast_1d(off)):
            box[(fine >= a - 1e-6) & (fine < max(b, a + FINE_S) - 1e-6)] = 1
        return self._at_volumes(fine, box)

    def of_signal(self, seconds: np.ndarray, values: np.ndarray) -> np.ndarray:
        """Of a signal such as the power of a band: as the blood flow would follow it."""
        good = np.isfinite(values) & np.isfinite(seconds)
        if good.sum() < 10 or not np.ptp(values[good]):
            raise ValueError("this signal has no values during the images, or does not change")
        fine = np.arange(-30.0, self.n * self.tr, FINE_S)
        step = np.median(np.diff(seconds[good]))
        x, y = seconds[good], values[good] - values[good].mean()
        if step < FINE_S / 2:  # the mean of each step, not one sample of it
            k = np.floor((x - fine[0]) / FINE_S).astype(int)
            inside = (k >= 0) & (k < len(fine))
            count = np.bincount(k[inside], minlength=len(fine))
            total = np.bincount(k[inside], y[inside], len(fine))
            some = count > 0
            x, y = fine[some] + FINE_S / 2, total[some] / count[some]
        return self._at_volumes(fine, np.interp(fine, x, y, left=0, right=0))

    def _at_volumes(self, fine, x) -> np.ndarray:
        out = np.convolve(x, response(np.arange(0, 32, FINE_S)))[:len(fine)]
        return np.interp(self.t + self.tr / 2, fine, out)  # the slices of a volume are taken one after the other: its middle counts

    # ------------------------------------------------------------------ the map
    def smoothed(self, mm: float) -> np.ndarray:
        """[voxels x times] of the brain."""
        if mm not in self._smooth:
            self._smooth.clear()  # one is large enough
            sigma = mm / 2.3548 / self.mm
            weight = ndimage.gaussian_filter(self.mask.astype(np.float32), sigma) if mm else None
            out = np.empty((len(self.voxels), self.n), np.float32)
            for j in range(self.n):
                self._wait()
                volume = self.data[..., j].astype(np.float32)
                if mm:  # only with what is in the brain too
                    volume = ndimage.gaussian_filter(np.where(self.mask, volume, 0), sigma) / np.maximum(weight, 1e-3)
                out[:, j] = volume[self.mask]
            self._smooth[mm] = out
        return self._smooth[mm]

    def follow(self, regressor: np.ndarray, smooth_mm: float = SMOOTH_MM, beside=None) -> "Map":
        """beside: [times x n] signals that are taken into the model too, so that what they explain is not counted."""
        y = self.smoothed(float(smooth_mm))
        known = self.drift if beside is None else np.column_stack([self.drift, beside / np.maximum(np.abs(beside).max(0), 1e-12)])
        if self.n <= known.shape[1] + 5:
            raise ValueError("there are too few volumes for this map")
        r = regressor - known @ np.linalg.lstsq(known, regressor, rcond=None)[0]
        if np.linalg.norm(r) < 1e-3 * max(np.linalg.norm(regressor), 1e-12) or not np.any(regressor):
            raise ValueError("this changes so slowly, or so little, that it cannot be told from drift" + (" or the movement of the head" if beside is not None else ""))
        design = np.column_stack([regressor / np.abs(regressor).max(), known])
        rest = y - (y @ np.linalg.pinv(design).T) @ design.T
        rho = float(np.clip(np.median((rest[:, 1:] * rest[:, :-1]).sum(1) / np.maximum((rest ** 2).sum(1), 1e-9)), 0, 0.9))
        first = np.sqrt(1 - rho ** 2)

        def white(x):  # along the last axis
            return np.concatenate([first * x[..., :1], x[..., 1:] - rho * x[..., :-1]], -1)
        self._wait()
        x, z = white(design.T).T, white(y)
        inverse = np.linalg.pinv(x)
        beta = z @ inverse.T
        rest = z - beta @ x.T
        dof = self.n - x.shape[1]
        t = beta[:, 0] / np.sqrt(np.maximum((rest ** 2).sum(1) / dof * (inverse[0] @ inverse[0]), 1e-12))
        return Map(t.astype(np.float32), dof, rho)

    def signal_to_noise(self) -> np.ndarray:
        """Of each voxel of the brain: its mean over how much it changes from volume to volume without the drift."""
        y = self.smoothed(0.0)
        rest = y - (y @ np.linalg.pinv(self.drift).T) @ self.drift.T
        return y.mean(1) / np.maximum(rest.std(1), 1e-6)

    def changes(self, which: np.ndarray, smooth_mm: float = 0.0) -> np.ndarray:
        """The mean of these voxels (numbers in self.voxels) over time, % of their mean, without the drift."""
        x, y, z = self.voxels[which].T
        trace = self.data[x, y, z].astype(np.float64)
        level = np.maximum(trace.mean(1), 1e-6)
        trace = (100 * (trace / level[:, None] - 1)).mean(0)
        return trace - self.drift @ np.linalg.lstsq(self.drift, trace, rcond=None)[0]


class Map:
    def __init__(self, t: np.ndarray, dof: int, rho: float):
        self.t, self.dof, self.rho = t, dof, rho

    def limit(self, share: float = 0.05) -> float:
        """The t above which, by chance, one voxel of the whole brain is found in so many of all recordings (Bonferroni, both directions)."""
        return float(-special.stdtrit(self.dof, share / 2 / max(len(self.t), 1)))


# ------------------------------------------------------------------ slices
def slice_at(data: np.ndarray, affine: np.ndarray, axis: int, at_mm: float, low: np.ndarray, high: np.ndarray, step_mm: float = 1.0, order: int = 1, fill: float = np.nan) -> np.ndarray:
    """An image across one axis of the person (0: from the left side, 1: from behind, 2: from above, the front at the top) at this place, between low and high [mm]. Right is at the right."""
    across, up = [(1, 2), (0, 2), (0, 1)][axis]
    a, b = np.arange(low[across], high[across], step_mm), np.arange(high[up], low[up], -step_mm)
    grid = np.empty((3, len(b), len(a)))
    grid[axis], grid[across], grid[up] = at_mm, a, b[:, None]
    back = np.linalg.inv(affine)
    voxel = np.tensordot(back[:3, :3], grid, 1) + back[:3, 3][:, None, None]
    return ndimage.map_coordinates(data, voxel, order=order, mode="constant", cval=fill)


def box_of(shape, affine: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    corners = np.array([[i, j, k] for i in (0, shape[0] - 1) for j in (0, shape[1] - 1) for k in (0, shape[2] - 1)], float) @ affine[:3, :3].T + affine[:3, 3]
    return corners.min(0), corners.max(0)
