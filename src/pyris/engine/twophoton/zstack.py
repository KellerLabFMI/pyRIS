"""The images of a z series, one per depth, from a finished recording. The files are only read.

A file is one or several stacks, each `depths` times `frames` frames (one piezo layer; order "depths": one stack with a time series at
each depth). Files of pyRIS say this in their .ini. Those of Iris give only the frames and the step per depth, and no size of a pixel:
the user completes it (Layout).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache

import numpy as np
from scipy import fft, ndimage

CLEAR = 10.0  # a shift counts if its peak is so many times the spread of all others
PIECES = 16  # that the frames of a depth are looked at in, one after the other
FINE = 0.135  # µm: how exactly frames are put onto each other
FEW = 0.1  # of the frames of a depth: if no more show it, its image is taken from its neighbours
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

    def places(self, frames) -> tuple[np.ndarray, np.ndarray]:
        """(stack, number of the depth) of frames of this file. Those after the last stack have one that is not in range(stacks)."""
        return np.divmod((self.first + np.asarray(frames)) // self.frames, len(self.z_um))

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


def layout_of(movie, um_per_px=(0.0, 0.0)) -> Layout | None:
    """Of a channel of a two-photon recording (playback.BinMovie). None: it is no z series. um_per_px: x, y for a file that does not say it."""
    info = getattr(movie, "info", None)
    if info is None or movie.path.suffix != ".bin":
        return None

    def one(key, other=0.0):
        return (_numbers(info.get(key)) or [other])[0]
    kind = info.get("pyris.scan.acquisition")
    um = tuple(_numbers(info.get("pyris.scan.um_per_px")))
    if len(um) != 2 or min(um) <= 0:
        um = tuple(float(v) for v in um_per_px)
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
        f2 = fft.fftfreq(self.size[0])[:, None] ** 2 + fft.rfftfreq(self.size[1]) ** 2
        self.smooth = np.exp(-2 * np.pi ** 2 * f2).astype(np.float32)  # a Gaussian of 1 pixel
        self.target = self.waves(target)

    def waves(self, image: np.ndarray) -> np.ndarray:
        return fft.rfft2((image - image.mean()) * self.window, self.size)

    def __call__(self, image: np.ndarray, fine: bool = False) -> tuple:
        """(lines, pixels) by which it has to be moved to lie on the target. 0, 0 if that is not clear."""
        return self.find(self.waves(image), fine) or (0, 0)

    def find(self, waves: np.ndarray, fine: bool = False, target: np.ndarray | None = None) -> tuple | None:
        """The same for an image and a target of which waves() are known: None if it is not clear. fine: in parts of a pixel."""
        return self.top(self.likeness(waves, target), fine)

    def likeness(self, waves: np.ndarray, target: np.ndarray | None = None) -> np.ndarray:
        """Of an image that is moved by each (line, pixel) to the target, something between correlation and phase correlation: noise counts less. Of several
        images at once, if waves and target have more dimensions."""
        cross = (self.target if target is None else target) * waves.conj()
        return fft.irfft2(self.smooth * cross / np.sqrt(np.abs(cross) + 1e-6), self.size)

    def top(self, c: np.ndarray, fine: bool = False, favour: np.ndarray | None = None) -> tuple | None:
        """Where the likeness is highest, or None if that does not stand out: images of nothing but noise give peaks of 6 to 8 times the spread, at any place.
        favour: a factor for each of the shifts self.ys, self.xs. fine: from the values beside the peak."""
        part = c[np.ix_(self.ys, self.xs)]
        i, j = np.unravel_index((part if favour is None else part * favour).argmax(), part.shape)
        if part[i, j] - c.mean() <= CLEAR * c.std():
            return None
        at = int(self.ys[i]), int(self.xs[j])
        if not fine:
            return at
        out = []
        for axis in (0, 1):  # top of the parabola through three values
            low, top, high = (float(c[tuple((at[a] + (d if a == axis else 0)) % c.shape[a] for a in (0, 1))]) for d in (-1, 0, 1))
            out.append(at[axis] + float(np.clip((low - high) / (2 * (low - 2 * top + high) or -np.inf), -0.5, 0.5)))
        return tuple(out)


def placed(image: np.ndarray, by, beside: float | None = None) -> np.ndarray:
    """The image moved by (lines, pixels), parts of a pixel in Fourier space: there neither detail nor noise gets weaker, as it does between pixels.
    beside: what comes in from outside; None: the edge again."""
    whole = np.floor(by).astype(int)
    edge = np.abs(whole).max() + 12
    out = np.pad(image, edge, mode="edge").astype(np.float32)
    rest = np.array(by) - whole
    if rest.any():
        size = [fft.next_fast_len(n, real=True) for n in out.shape]
        y, x = fft.fftfreq(size[0])[:, None], fft.rfftfreq(size[1])
        low = out.mean()
        out = fft.irfft2(fft.rfft2(out - low, size) * np.exp(-2j * np.pi * (y * rest[0] + x * rest[1])).astype(np.complex64), size) + low
    y, x = edge - whole
    out = out[y:y + image.shape[0], x:x + image.shape[1]]
    if beside is not None:
        for lines, n in zip((out, out.T), np.round(by).astype(int)):
            lines[slice(n) if n >= 0 else slice(n, None)] = beside
    return out


def follow(images: list, most: int, um=None, start: np.ndarray | None = None) -> np.ndarray | None:
    """By how much each frame has to be moved to lie on the others, [frame, (lines, pixels)] in parts of a pixel, 0 on average. None if they show too little.

    A frame has so few photons that its own best place is often wrong by a pixel. But the animal goes on from where it was: how well each frame fits at every
    place is put together forth and back in time, with as much movement from one to the next as the frames themselves show (a hidden Markov model, as in
    Dombeck et al. 2007). A frame is compared with the mean of all others: its own noise in that mean would hold it where it is.
    images: one after the other, at even distances in time. most: pixels each way, the smaller ones if they are not square. um: size of a pixel (y, x).
    start: what is known already. Many frames are first followed in PIECES."""
    n = len(images)
    if n < 2:
        return None
    if start is None and n >= 2 * PIECES:
        at = np.linspace(0, n, PIECES + 1).astype(int)
        start = follow([np.mean(images[a:b], axis=0, dtype=np.float32) for a, b in zip(at[:-1], at[1:])], most, um)
        if start is None:
            return None
        start = np.stack([np.interp(np.arange(n), (at[:-1] + at[1:] - 1) / 2, by) for by in start.T], axis=1)
    fit = _Fit(images, most, np.array(um if um is not None and min(um) > 0 else (0.3, 0.3), float))
    found = map(fit.better, [start] if start is not None else [np.zeros((n, 2)), fit.one_by_one()])
    return max((by for by in found if by is not None), key=fit.together, default=None)


class _Fit:
    """How well frames lie on each other, at many places at once."""

    def __init__(self, images: list, most: int, um: np.ndarray):
        n, shape = len(images), images[0].shape
        size = [fft.next_fast_len(k, real=True) for k in shape]
        # waves shorter than 1.4 µm say little of the place. And no more of them than fit into 0.1 GB
        cut = min(0.7, (12e6 / n / (2 * np.prod(size * um))) ** 0.5)
        fy, fx = fft.fftfreq(size[0]), fft.rfftfreq(size[1])
        kept = np.ix_(np.abs(fy) <= cut * um[0], fx <= cut * um[1])
        self.fy, self.fx = fy[kept[0].ravel()].astype(np.float32), fx[kept[1].ravel()].astype(np.float32)
        edges = (np.minimum(1, (np.minimum(np.arange(k), np.arange(k)[::-1]) + 0.5) / (0.12 * k)) for k in shape)
        window = np.outer(*(np.sin(np.pi / 2 * e) ** 2 for e in edges)).astype(np.float32)
        self.um, self.waves = um, np.empty((n, len(self.fy), len(self.fx)), np.complex64)
        for k, a in enumerate(images):
            self.waves[k] = fft.rfft2((a - a.mean(dtype=np.float32)) * window, size)[kept]
        self.soft = np.exp(-2 * (np.pi * 0.5) ** 2 * ((self.fy[:, None] / um[0]) ** 2 + (self.fx / um[1]) ** 2)).astype(np.float32)
        self.step = np.minimum(1.0, FINE / um)  # of the places that are tried, pixels
        self.ys, self.xs = (np.arange(-m, m + 1) * d for m, d in zip(np.minimum(most * um.min() / um, np.array(shape) / 2) // self.step, self.step))
        self.to_y = np.exp(2j * np.pi * np.outer(self.ys, self.fy)).astype(np.complex64)
        self.to_x = (np.exp(2j * np.pi * np.outer(self.fx, self.xs)) * np.where(self.fx > 0, 2, 1)[:, None]).astype(np.complex64)

    def moved(self, k: int, by) -> np.ndarray:
        return self.waves[k] * np.outer(np.exp(-2j * np.pi * self.fy * by[0]), np.exp(-2j * np.pi * self.fx * by[1])).astype(np.complex64)

    def on(self, k: int, target: np.ndarray) -> np.ndarray:
        """[line, pixel]: how well a frame fits there."""
        cross = target * self.waves[k].conj()
        return np.real(self.to_y @ (self.soft * cross / (np.sqrt(np.abs(cross)) + 1e-6)) @ self.to_x)

    def together(self, by: np.ndarray) -> float:
        """The more, the better all of them lie on each other."""
        return (self.soft * np.abs(sum(self.moved(k, b) for k, b in enumerate(by))) ** 2).sum()

    def one_by_one(self) -> np.ndarray:
        """Each on those before it. If the animal was at two places, the mean of all shows both, and every frame would fit where it is."""
        by, total = [np.zeros(2)], self.waves[0].copy()
        for k in range(1, len(self.waves)):
            near = 1 / (1 + ((self.ys - by[-1][0])[:, None] * self.um[0]) ** 2 + ((self.xs - by[-1][1]) * self.um[1]) ** 2)
            i, j = np.unravel_index((self.on(k, total) * near).argmax(), near.shape)
            by.append(np.array((self.ys[i], self.xs[j])))
            total += self.moved(k, by[-1])
        return np.array(by) - np.mean(by, axis=0)

    def better(self, by: np.ndarray) -> np.ndarray | None:
        n, walk = len(by), 0.15  # µm from one frame to the next
        for again in range(2):
            total = sum(self.moved(k, b) for k, b in enumerate(by))
            fits = np.stack([self.on(k, total - self.moved(k, by[k])) for k in range(n)]).astype(np.float32)
            fits -= fits.mean((1, 2), keepdims=True)
            noise = float(np.sqrt(np.median((fits[1:] - fits[:-1]) ** 2) / 0.91)) + 1e-9 * float(fits.max())
            # how high it is at the right place. Nothing but noise gives 3 to 4 for one frame, less for the mean of some
            high = max(float(np.median(ndimage.gaussian_filter1d(fits, 4, axis=0).max((1, 2)))), float(np.median(fits.max((1, 2)))) - 4 * noise)
            if not high >= max(2, 7 / n ** 0.5) * noise > 0:
                return None
            by = _way(fits * (high / noise ** 2), self.ys, self.xs, walk / self.um / self.step)
            by -= by.mean(0)
            walk = float(np.clip(1.3 * np.sqrt(((np.diff(by, axis=0) * self.um) ** 2).sum(1).mean() / 2), 0.03, 0.5))
        return by


def _way(likely: np.ndarray, ys: np.ndarray, xs: np.ndarray, walk: np.ndarray) -> np.ndarray:
    """The mean place of each frame, from the logarithm of how likely it is at each of them, and from all frames before and after it. walk: from one frame to
    the next, in steps of the places."""
    likely = np.exp(likely - likely.max((1, 2), keepdims=True))

    def on(p):
        p = ndimage.gaussian_filter(p, walk, mode="nearest", truncate=3)
        return p / p.sum() + 1e-9  # it can also jump
    before, p = [], np.ones(likely.shape[1:], np.float32)
    for here in likely:
        before.append(p := on(p) * here)
    after, out = np.ones_like(p), []
    for p, here in zip(before[::-1], likely[::-1]):
        p = p / p.max() * after
        out.append((p.sum(1) @ ys / p.sum(), p.sum(0) @ xs / p.sum()))
        after = on(after * here)
    return np.array(out[::-1])


def _mean(images: list, by: np.ndarray | None, um: np.ndarray) -> np.ndarray:
    """Of frames, each moved by (lines, pixels) before, to within FINE. Those that need the same part of a pixel are added first: whole pixels cost no time."""
    mean = np.mean(images, axis=0, dtype=np.float32)
    if by is None:
        return mean
    (h, w), level, parts = mean.shape, mean.mean(), np.maximum(1, np.ceil(um / FINE - 0.01)).astype(int)
    total, count = np.zeros_like(mean), np.zeros_like(mean)
    at = np.round(by * parts).astype(int)
    for rest in np.unique(at % parts, axis=0):
        some, many = np.zeros_like(mean), np.zeros_like(mean)
        for k in np.flatnonzero((at % parts == rest).all(1)):
            y, x = at[k] // parts
            here = slice(max(0, y), h + min(0, y)), slice(max(0, x), w + min(0, x))
            some[here] += images[k][max(0, -y):h + min(0, -y), max(0, -x):w + min(0, -x)] - level
            many[here] += 1
        total += placed(some, rest / parts)
        count += many
    return np.where(count > 0.1 * len(images), total / np.maximum(count, 1) + level, mean)


@dataclass
class Stack:
    """images [depth, line, pixel], the depths going down; size_um: of a voxel, z, y, x."""

    images: np.ndarray
    z_um: np.ndarray
    size_um: tuple
    left_out: int = 0  # frames that were lost during the recording
    shifts: np.ndarray | None = None  # [depth, (lines, pixels)] by which the depths were moved


def _showing(there: list, layout: Layout, elsewhere) -> dict[int, dict]:
    """{number of the depth: {depth at which they were recorded: frames that show it}}, each frame of the file once."""
    out = {d: {} for d, _ in there}
    for d, frames in there:
        shown = np.full(layout.frames, d)
        for depth, a, b, other in elsewhere:
            if depth == d and other in out:
                shown[a:b] = other
        frames = np.array(frames, int)
        shown = shown[(frames + layout.first) % layout.frames]
        for k in np.unique(shown):
            out[int(k)][d] = frames[shown == k]
    return out


def read_stack(movie, layout: Layout, stack: int = 0, region=None, frames_in_line: bool = True, shifts=None, elsewhere=(), without=(),
               most_um: float = 5.0, step=lambda done, of: None) -> Stack:
    """region: x0, y0, x1, y1 in pixels. What the check has found (stackcheck.py): shifts, (lines, pixels) by which each depth of the recording is moved, in
    parts of a pixel; elsewhere, frames that show another depth and are used there; without, numbers of depths that are not used. These, and depths that
    hardly any frame shows, get what is between their neighbours. most_um: the animal moves by no more than this. step() is called before every depth, and
    may wait."""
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
    um = np.array(layout.um_per_px[::-1], float)
    most = max(2, int(round(most_um / um.min())))
    ways = np.zeros((len(layout.z_um), 2)) if shifts is None else np.array(shifts, float)
    edge = [int(np.ceil(v)) + 2 if v else 0 for v in np.abs(ways).max(0)]  # what lies beside the region is read too: it can move in
    a0, a1, b0, b1 = max(0, y0 - edge[0]), min(movie.height, y1 + edge[0]), max(0, x0 - edge[1]), min(movie.width, x1 + edge[1])
    lost = sum(bool(movie.blank[i]) for _, frames in there for i in frames)
    showing = _showing([(d, [i for i in frames if not movie.blank[i] and d not in without]) for d, frames in there], layout, elsewhere)

    @lru_cache(8)  # frames show depths near their own: each depth is read once
    def recorded(d: int) -> dict:
        """{depth that they show: mean of these frames} of what was recorded at a depth. All are followed together, as the check has seen them."""
        good = np.sort(np.concatenate([some[d] for some in showing.values() if d in some]))
        images = [f[:, b0:b1] for f in movie.rows(good, a0, a1)]
        by, out = follow(images, most, um) if frames_in_line else None, {}
        for depth, some in showing.items():
            if d in some:
                at = np.searchsorted(good, some[d])
                out[depth] = _mean([images[i] for i in at], None if by is None else by[at], um)
        return out
    images, numbers = [], []
    for k, (depth, some) in enumerate(showing.items()):
        step(k, len(showing))
        many = sum(map(len, some.values()))
        if not many or many < layout.frames * FEW and elsewhere:
            continue
        total, order = 0.0, sorted(some, key=lambda d: (d != depth or len(some[d]) < many * FEW, -len(some[d])))  # its own first, if there are enough
        for d in order:
            image, by = recorded(d)[depth], ways[d]
            if d == order[0]:
                onto = Aligner(image, most) if len(order) > 1 else None
            elif (more := onto.find(onto.waves(image), fine=True)) is not None:  # what moved up or down has mostly moved sideways too
                by = ways[order[0]] + more
            if np.abs(by).max() > 0.02:
                image = placed(image, by, float(np.median(image)))
            total = total + image[y0 - a0:y1 - a0, x0 - b0:x1 - b0] * (len(some[d]) / many)
        images.append(total)
        numbers.append(depth)
    if len(images) < 2:
        raise ValueError("Nearly all frames of this stack were lost.")
    # a depth without an image: between its neighbours, but nothing before the first and after the last
    every = np.arange(numbers[0], numbers[-1] + 1)
    if len(every) > len(images):
        at = np.interp(every, numbers, np.arange(len(images)))
        images = [images[int(a)] if a == int(a) else images[int(a)] * (1 - a % 1) + images[int(a) + 1] * (a % 1) for a in at]
    z = np.array([layout.z_um[d] for d in every], float)
    order = np.argsort(z)
    size = float(layout.step_um), float(layout.um_per_px[1]), float(layout.um_per_px[0])
    return Stack(np.stack([images[i] for i in order]).astype(np.float32), z[order], size, lost, None if shifts is None else ways[every][order])
