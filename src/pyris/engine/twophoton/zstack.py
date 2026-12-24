"""The images of a z series, one per depth, from a finished recording. The files are only read.

A file is one or several stacks, each `depths` times `frames` frames (one piezo layer; order "depths": one stack with a time series at
each depth). Files of pyRIS say this in their .ini. Those of Iris give only the frames and the step per depth, and no size of a pixel:
the user completes it (Layout).
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
from scipy import fft, ndimage

CLEAR = 10.0  # a shift counts if its peak is so many times the spread of all others
MAX_VOXELS = 400e6  # of one stack: more does not fit into the memory of an ordinary PC beside everything else


@dataclass(frozen=True)
class Layout:
    """How the frames of one channel and layer are divided. z_um: depth of each image, as recorded (up or down)."""

    frames: int  # per depth
    z_um: tuple
    stacks: int = 1
    first: int = 0  # number of the first frame of this file in the recording
    um_per_px: tuple = (0.0, 0.0)  # x, y; 0: not known
    known: bool = True  # False: the file does not say it all

    @property
    def step_um(self) -> float:
        return abs(self.z_um[-1] - self.z_um[0]) / (len(self.z_um) - 1) if len(self.z_um) > 1 else 0.0

    def numbers(self, n: int, stack: int) -> list[tuple[int, range]]:
        """(number of the depth, its frames in this file) of a stack, for a file of n frames. Depths that are in another file are left out."""
        out = []
        for d in range(len(self.z_um)):
            a = (stack * len(self.z_um) + d) * self.frames - self.first
            frames = range(max(0, a), min(n, a + self.frames))
            if len(frames):
                out.append((d, frames))
        return out

    def stacks_in(self, n: int) -> list[int]:
        """Those of which this file has more than one depth."""
        return [s for s in range(self.stacks) if len(self.numbers(n, s)) > 1]

    def changed(self, n: int, frames: int, step_um: float, um_per_px) -> "Layout":
        """With what the user has entered. A step that is not that of the file gives new depths."""
        out = replace(self, um_per_px=tuple(float(v) for v in um_per_px))
        if not self.known and frames != self.frames:
            way = -self.step_um if self.z_um[-1] < self.z_um[0] else self.step_um or 1.0
            out = replace(out, frames=frames, z_um=tuple(way * k for k in range(max(1, n // frames))))
        if abs(step_um - out.step_um) > 1e-6:
            way = -1.0 if out.z_um[-1] < out.z_um[0] else 1.0
            out = replace(out, z_um=tuple(out.z_um[0] + way * step_um * k for k in range(len(out.z_um))))
        return out


def _numbers(text) -> list[float]:
    try:
        return [float(v) for v in str(text or "").split()]
    except ValueError:
        return []


def layout_of(movie) -> Layout | None:
    """Of a channel of a two-photon recording (playback.BinMovie). None: it is no z series."""
    info = getattr(movie, "info", None)
    if info is None or movie.path.suffix != ".bin":
        return None

    def one(key, other=0.0):
        return (_numbers(info.get(key)) or [other])[0]
    kind = info.get("pyris.scan.acquisition")
    um = tuple(_numbers(info.get("pyris.scan.um_per_px")))
    if len(um) != 2 or min(um) <= 0:
        um = (0.0, 0.0)
    if kind:
        z = _numbers(info.get("pyris.scan.z_depths_um"))
        frames = int(one("pyris.scan.z_frames_per_depth"))
        if kind == "time" or len(z) < 2 or frames < 1:
            return None
        return Layout(frames, tuple(z), max(1, int(one("pyris.scan.z_stacks", 1))), int(one("pyris.first_frame_in_recording")), um)
    # framesperzstep > 0 says that it is a z series; the frames of a depth are framesperlayer (so does calliope, and the images agree)
    frames, step = int(one("FPGA.framesperzstep")), one("FPGA.zstep")
    if frames > 0:
        frames = int(one("FPGA.framesperlayer")) or frames
    if frames < 1 or step == 0 or movie.n // frames < 2:
        return None
    return Layout(frames, tuple(step * k for k in range(movie.n // frames)), um_per_px=um, known=False)


# ---------------------------------------------------------------------- images in line
class Aligner:
    """Finds by how much images are moved against one image, `most` pixels each way."""

    def __init__(self, target: np.ndarray, most: int):
        self.size = [fft.next_fast_len(n, real=True) for n in target.shape]
        self.window = np.outer(*(np.hanning(n) for n in target.shape)).astype(np.float32)
        self.ys, self.xs = (np.arange(-min(most, n // 2), min(most, n // 2) + 1) for n in target.shape)
        self.target = self._waves(target)

    def _waves(self, a):
        return fft.rfft2((a - a.mean()) * self.window, self.size)

    def __call__(self, image: np.ndarray, fine: bool = False) -> tuple:
        """(lines, pixels) by which it has to be moved to lie on the target: the highest phase correlation. 0, 0 if that does not stand out:
        images of nothing but noise give peaks of 6 to 8 times the spread, at any place. fine: in parts of a pixel, from the values beside the peak."""
        cross = self.target * self._waves(image).conj()
        c = fft.irfft2(cross / np.sqrt(np.abs(cross) + 1e-6), self.size)  # between correlation and phase correlation: noise counts less
        c = ndimage.gaussian_filter(c, 1.0, mode="wrap")
        part = c[np.ix_(self.ys, self.xs)]
        i, j = np.unravel_index(part.argmax(), part.shape)
        if part[i, j] - np.median(c) <= CLEAR * c.std():
            return 0, 0
        at = int(self.ys[i]), int(self.xs[j])
        if not fine:
            return at
        out = []
        for axis, n in enumerate(c.shape):  # top of the parabola through three values
            low, top, high = (float(c[tuple((at[a] + (d if a == axis else 0)) % c.shape[a] for a in (0, 1))]) for d in (-1, 0, 1))
            out.append(at[axis] + float(np.clip((low - high) / (2 * (low - 2 * top + high) or -np.inf), -0.5, 0.5)))
        return tuple(out)


def moved(image: np.ndarray, by: tuple[int, int]) -> np.ndarray:
    """Whole pixels, so that no value is changed; what comes in from outside is NaN."""
    out = np.full(image.shape, np.nan, np.float32)
    (h, w), (dy, dx) = image.shape, by
    out[max(0, dy):h + min(0, dy), max(0, dx):w + min(0, dx)] = image[max(0, -dy):h + min(0, -dy), max(0, -dx):w + min(0, -dx)]
    return out


def _mean(images: list, still: bool, most: int) -> np.ndarray:
    """Of the frames of a depth. still: moved onto each other before, first onto the frame in the middle, then onto that mean."""
    first = np.mean(images, axis=0, dtype=np.float32)
    if not still or len(images) < 2:
        return first
    target = np.mean(images[len(images) // 2 - 1:len(images) // 2 + 2], axis=0, dtype=np.float32)
    for _ in range(2):
        find = Aligner(target, most)
        by = np.array([find(image) for image in images])
        by -= np.round(by.mean(0)).astype(int)  # to the middle of the movement, which is the same place at every depth
        total, count = np.zeros(first.shape, np.float32), np.zeros(first.shape, np.float32)
        for image, way in zip(images, by):
            m = moved(image, tuple(way))
            there = np.isfinite(m)
            total[there] += m[there]
            count += there
        target = np.where(count > 0, total / np.maximum(count, 1), first)
    return target


def _depth_shifts(images: np.ndarray, most: int, even: bool) -> np.ndarray:
    """(lines, pixels) by which each depth has to be moved, in parts of a pixel. From one to the next, added up, so that the stack stays in its place.
    even False: what goes on evenly through the whole stack is left, as calliope does it. It can be the microscope (the axis of the stage is not
    exactly that of the light: the same in every recording) or dendrites that run obliquely (then removing it makes them upright)."""
    at = np.cumsum([(0, 0), *(Aligner(a, most)(b, fine=True) for a, b in zip(images, images[1:]))], axis=0).astype(float)
    k = np.arange(len(at))
    if not even and len(at) > 4:
        at -= np.stack([np.polyval(np.polyfit(k, v, 1), k) for v in at.T], 1)
    return at - np.median(at, axis=0)


@dataclass
class Stack:
    """images [depth, line, pixel], the depths going down; size_um: of a voxel, z, y, x."""

    images: np.ndarray
    z_um: np.ndarray
    size_um: tuple
    left_out: int = 0  # frames that were lost during the recording
    shifts: np.ndarray | None = None  # [depth, (lines, pixels)] by which the depths were moved


def read_stack(movie, layout: Layout, stack: int = 0, region=None, frames_in_line: bool = True, depths_in_line: bool = False, even_shift: bool = False,
               most_um: float = 5.0, step=lambda done, of: None) -> Stack:
    """region: x0, y0, x1, y1 in pixels. most_um: the animal moves by no more than this. step() is called before every depth, and may wait."""
    x0, y0, x1, y1 = region or (0, 0, movie.width, movie.height)
    x0, y0, x1, y1 = max(0, int(x0)), max(0, int(y0)), min(movie.width, int(x1)), min(movie.height, int(y1))
    if min(x1 - x0, y1 - y0) < 16:
        raise ValueError("The region has to be at least 16 pixels wide and high.")
    if min(layout.um_per_px) <= 0 or layout.step_um <= 0:
        raise ValueError("Enter the size of a pixel and the step in z first.")
    there = layout.numbers(movie.n, stack)
    if len(there) < 2:
        raise ValueError("This file has fewer than two depths of the stack.")
    if len(there) * (y1 - y0) * (x1 - x0) > MAX_VOXELS:
        raise ValueError("The stack is too large. Choose a region.")
    most = max(2, int(round(most_um / min(layout.um_per_px))))
    images, z, lost = [], [], 0
    for k, (depth, frames) in enumerate(there):
        step(k, len(there))
        good = [i for i in frames if not movie.blank[i]]
        lost += len(frames) - len(good)
        if not good:
            continue
        images.append(_mean([f[:, x0:x1].astype(np.float32) for f in movie.rows(good, y0, y1)], frames_in_line, most))
        z.append(layout.z_um[depth])
    if len(images) < 2:
        raise ValueError("Nearly all frames of this stack were lost.")
    order = np.argsort(z)
    images, z, shifts = np.stack([images[i] for i in order]), np.array(z, float)[order], None
    if len(z) < len(there):  # a depth without any frame: between its neighbours
        even = np.array(sorted(layout.z_um[d] for d, _ in there))
        at = np.interp(even, z, np.arange(len(z)))
        images = np.stack([images[int(a)] * (1 - a % 1) + images[min(int(a) + 1, len(images) - 1)] * (a % 1) for a in at]).astype(np.float32)
        z = even
    if depths_in_line:
        shifts = _depth_shifts(images, most, even_shift)
        for k, by in enumerate(shifts):
            if np.abs(by).max() > 0.02:
                images[k] = ndimage.shift(images[k], by, order=3, mode="constant", cval=float(np.median(images[k])))
    size = float(layout.step_um), float(layout.um_per_px[1]), float(layout.um_per_px[0])
    return Stack(images, z, size, lost, shifts)
