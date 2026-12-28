"""Takes the movement of the animal out of the live images while they come, for the screen only.

Each image is compared with the mean of the first ones (the reference) and moved by whole pixels to lie on it; a dim one also by where those before it were, so that it
does not jump by its noise (Reference). It all happens in one thread of the window, never
in a process that acquires. The thread keeps only the newest image of each group: what comes while it is busy is left out on the screen, and nothing waits for it.
The frames given here are never changed; files, snapshots and what goes to a device are made from the frames as they came.

A new reference is taken when the key changes (another run, region, layer or place of the stage), and when the images do not fit any more: the animal, or the stage
moved by hand, is somewhere else.
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from dataclasses import dataclass, field

import numpy as np

LARGEST = 768  # pixels: of larger images each way 2 or 4 are put together before they are compared, which is enough for the place to a pixel
SLOW = 8.0  # of these pixels: width (sigma) of a blur, of which only what is finer says where the image is
FIRST = 60  # images that make the reference
LOST = 20  # so many in a row that do not fit: a new reference
DOUBT = 5  # so many in a row: it is said
COST = 3.0  # how unlikely it is that the animal has moved by one more pixel since the last image, as a logarithm
FAR = 10.0  # no movement is less likely than that: a jerk, or images that were left out in between
STAYS = 0.6  # pixels: an image is shown moved by other whole pixels once its place is so far from them. 0.5 and a place between two pixels would jump back and forth
OTHERWISE = 0.03  # share of its power by which an image differs from the reference also with any number of photons
DRIFT_S = 1.0  # the slow part of the movement: the median over this time
IDLE_S = 5.0  # without an image: the thread ends, until the next one comes


@dataclass
class Registered:
    """images {channel: frame, moved}; by: (lines, pixels) by which the newest was moved; drift: the same without what is faster than a second."""
    key: object
    number: int
    images: dict
    by: tuple[int, int]
    drift: tuple[int, int]
    clear: bool  # False: the last images show too little to tell where they are


def shifted(frame: np.ndarray, by, top: int = 0) -> np.ndarray:
    """A copy, moved by (lines, pixels), whole numbers. Where nothing was imaged, the line or column at the edge is repeated. The first `top` lines (flyback) stay."""
    dy, dx = (int(v) for v in by)
    if not dy and not dx:
        return frame
    out = frame.copy()
    a, b = frame[top:], out[top:]
    h, w = a.shape
    dy, dx = max(1 - h, min(h - 1, dy)), max(1 - w, min(w - 1, dx))
    ys, xs = slice(max(0, dy), h + min(0, dy)), slice(max(0, dx), w + min(0, dx))
    b[ys, xs] = a[max(0, -dy):h - max(0, dy), max(0, -dx):w - max(0, dx)]
    if dx > 0:
        b[:, :dx] = b[:, dx:dx + 1]
    elif dx < 0:
        b[:, dx:] = b[:, dx - 1:dx]
    if dy > 0:
        b[:dy] = b[dy]
    elif dy < 0:
        b[dy:] = b[dy - 1]
    return out


def _small(image: np.ndarray, n: int) -> np.ndarray:
    if n == 1:
        return image.astype(np.float32)
    h, w = (k // n * n for k in image.shape)
    return image[:h, :w].reshape(h // n, n, w // n, n).sum(axis=(1, 3), dtype=np.float32) / (n * n)


def simulated_movement(t: float, most: float) -> tuple[int, int]:
    """(lines, pixels) of a simulated animal after t seconds: it breathes, shifts its weight, and sinks a little."""
    return round(most * (0.5 * math.sin(2.1 * t) + 0.5 * math.sin(0.23 * t))), round(most * (0.6 * math.sin(1.3 * t) - 0.4 * math.sin(0.31 * t)))


def _reach(likely: np.ndarray, cost: float) -> np.ndarray:
    """The best that each place can be come to from: likely, less `cost` for each line and pixel on the way."""
    for axis, n in enumerate(likely.shape):
        way = (np.arange(n, dtype=np.float32) * cost).reshape((-1, 1) if axis == 0 else (1, -1))
        up = np.maximum.accumulate(likely + way, axis) - way
        likely = np.maximum(up, np.flip(np.maximum.accumulate(np.flip(likely - way, axis), axis), axis) + way)
    return likely


class _Channel:
    """The mean of the first images of one channel, and how likely it is that another image of it lies at each place."""

    def __init__(self, image: np.ndarray, wide: float | None, n: int):
        from .twophoton.cellimages import _even, _most
        from .twophoton.zstack import Aligner
        self._even, self.sum = _even, image.copy()
        self.aligner = a = Aligner(_even(image), _most(*image.shape))
        h, w = a.size
        y, x = np.fft.fftfreq(h)[:, None], np.fft.rfftfreq(w)
        f2 = y ** 2 + x ** 2
        self._ring = np.minimum(np.sqrt(f2) * 128, 64).astype(np.intp)  # frequencies of about the same size
        self._in_ring = np.bincount(self._ring.ravel(), minlength=65)
        self._noise = (f2 > 0.35 ** 2) & (f2 < 0.5 ** 2)  # there an image shows nothing but its noise
        fine, slow = (0.0, SLOW) if wide is None else (max(1.0, wide / 4 / n), max(2.0, wide * 0.8 / n))
        gauss = lambda sigma: np.exp(-2 * np.pi ** 2 * f2 * sigma ** 2)
        self._band = (gauss(fine) * (1 - gauss(slow))).astype(np.float32)  # without waves longer than that: light and activity, not the place
        twice = np.where((np.arange(w // 2 + 1) == 0) | (np.arange(w // 2 + 1) * 2 == w), 1, 2)  # what rfft2 leaves out
        self._bend = [(twice * (2 * np.pi * v) ** 2 * self._band).astype(np.float32) for v in (y, x)]
        self._window = float((a.window ** 2).sum())
        self._look(1)

    def _look(self, n: int) -> None:
        """What of the mean of n images is more than noise, by frequency."""
        self._power = np.bincount(self._ring.ravel(), (np.abs(self.aligner.target) ** 2).ravel(), 65) / np.maximum(self._in_ring, 1)
        share = np.clip(1 - self._power[45:62].mean() / np.maximum(self._power, 1e-9), 0, 1)
        share = np.convolve(np.pad(share, 1, mode="edge"), (0.25, 0.5, 0.25), "valid")
        self._share = np.where(share < 0.05, 0, share)

    def add(self, image: np.ndarray, n: int) -> None:
        """One more, moved to lie on the others: n with it."""
        self.sum += image
        self.aligner.target = self.aligner.waves(self._even(self.sum / n))
        self._look(n)

    def likely(self, image: np.ndarray) -> tuple:
        """([line, pixel] of aligner.ys, xs: log likelihood that the image has to be moved by that, by how much it falls off beside the best place: 1 / pixel ** 2 for
        lines and pixels), or (None, None) if nothing stands out. Each frequency counts by how far it stands out of the noise of this one image; the bright ones are
        never trusted to more than OTHERWISE, because the cells also change their brightness."""
        from scipy import fft

        from .twophoton.zstack import CLEAR
        a = self.aligner
        waves = a.waves(self._even(image))
        noise = float((np.abs(waves[self._noise]) ** 2).mean())
        if not noise > 0:
            return None, None
        weight = (self._share / (noise + OTHERWISE * self._power)).astype(np.float32)[self._ring]
        out = fft.irfft2(a.target * waves.conj() * weight * self._band, a.size) * self._window
        spread, mean = float(out.std()), float(out.mean())
        part = out[np.ix_(a.ys, a.xs)] - mean
        if not float(part.max()) > CLEAR * spread:
            return None, None
        power = np.abs(a.target) ** 2 * weight
        return part, np.array([float((power * b).sum()) for b in self._bend]) * self._window / (a.size[0] * a.size[1])


class Reference:
    """What the images of one place are laid on.

    With few photons the best place of a single image is wrong by a pixel or two, and the image would jump although the animal is still. So how likely each place is
    is carried on from image to image: the animal goes on from where it was, and COST says how unlikely a step is (as follow() of twophoton/zstack.py does for a
    z series, only without the images that are still to come). A bright image says so clearly where it is that it alone decides, and fast movement is followed at once;
    of dim ones several count together. Nothing has to be averaged for that."""

    def __init__(self, wide: float | None = None):
        """wide: width in pixels of what the place is seen by, for example neurons in one-photon images: what is much finer (noise, and the fixed pattern of
        the camera, which does not move with the brain) or much wider (light from out of focus) does not count. None: all that is finer than SLOW."""
        self.wide = wide
        self._channels: dict = {}
        self._likely = None  # of each place, after the last image
        self.n = self.unclear = 0
        self.by = (0.0, 0.0)  # of the last image that was clear, in pixels of the image
        self.whole = (0, 0)  # the same in whole pixels, for the screen: it stays until the place is clearly another one

    def find(self, images: dict) -> tuple[float, float]:
        """(lines, pixels) by which these images, taken at the same time, have to be moved. If that is not clear, as the last one."""
        shape = next(iter(images.values())).shape
        self.binned = n = next((k for k in (1, 2, 4) if max(shape) <= k * LARGEST), 4)
        small = {c: _small(a, n) for c, a in images.items()}
        found = [f for f in (self._channels[c].likely(a) for c, a in small.items() if c in self._channels) if f[0] is not None]  # one channel may be dark
        self.unclear = 0 if found or not self.n else self.unclear + 1
        if found:
            self._go(sum(f[0] for f in found), sum(f[1] for f in found))
        if self.n < FIRST:
            self.n += 1
            for c, a in small.items():
                if c in self._channels:
                    self._channels[c].add(shifted(a, np.round(np.array(self.whole) / n)), self.n)
                else:
                    self._channels[c] = _Channel(a, self.wide, n)
        return self.by

    def _go(self, likely: np.ndarray, sharp: np.ndarray) -> None:
        if self._likely is not None:
            likely = likely + np.maximum(_reach(self._likely, COST), -FAR)
        self._likely = likely = likely - likely.max()
        at = np.unravel_index(likely.argmax(), likely.shape)
        a = next(iter(self._channels.values())).aligner
        by, whole = [], []
        for axis, places in enumerate((a.ys, a.xs)):  # top of the parabola through three values
            k, line = at[axis], likely[:, at[1]] if axis == 0 else likely[at[0]]
            part = 0.0
            if 0 < k < len(line) - 1 and (bend := float(line[k - 1] - 2 * line[k] + line[k + 1])) < 0:
                part = float(np.clip((line[k - 1] - line[k + 1]) / (2 * bend), -0.5, 0.5))
            by.append((int(places[k]) + part) * self.binned)
            stays = STAYS + 2 * self.binned / max(float(sharp[axis]), 1e-3)  # the less one image says, the farther
            whole.append(round(by[-1]) if abs(by[-1] - self.whole[axis]) > stays else self.whole[axis])
        self.by, self.whole = tuple(by), tuple(whole)

    @property
    def lost(self) -> bool:
        """The images do not fit any more, or are as far away as is looked for."""
        if self.unclear >= LOST:
            return True
        a = next(iter(self._channels.values())).aligner
        return any(abs(v) >= (places[-1] - 1) * self.binned for v, places in zip(self.by, (a.ys, a.xs)))


@dataclass
class _Group:
    waiting: tuple | None = None  # the newest that was offered
    done: Registered | None = None
    key: object = None
    reference: Reference | None = None
    number: int | None = None  # of the last image
    last: deque = field(default_factory=deque)  # (number, {channel: moved frame}) for the average
    sums: dict | None = None
    path: deque = field(default_factory=deque)  # (time, by)
    wide: float | None = None  # see Reference


class OnlineRegistration:
    """offer() and take() return at once. A group is what moves together: all channels of a scan, or one camera."""

    def __init__(self, wide: float | None = None):
        self.wide = wide  # see Reference
        self.moves = True  # False: the images stay where they are, and only `after` is done
        self.after = None  # what is done with every image that comes out, in the thread: after(image) gives an image
        self._groups: dict = {}
        self._lock, self._wake = threading.Lock(), threading.Event()
        self._thread: threading.Thread | None = None
        self.error = ""
        self._loading: threading.Thread | None = None
        self.took = 0.0  # s, for the last image

    def ready(self) -> bool:
        """The first time, the program parts that it needs are loaded in a thread, which takes seconds on some computers. The images are shown as they come until then."""
        if self._loading is None:
            self._loading = threading.Thread(target=self._load, name="load the registration", daemon=True)
            self._loading.start()
        return not self._loading.is_alive()

    def _load(self) -> None:
        try:
            Reference().find({0: np.zeros((64, 64), np.int16)})
        except Exception as error:
            self.error = f"{type(error).__name__}: {error}"

    def offer(self, group, key, images: dict, number: int, average: int = 1, top: int = 0) -> None:
        """images: {channel: frame}, taken at the same time. number: of the frame; the images of the last `average` numbers are averaged. top: first lines that
        are not part of the image."""
        if self.error:
            return
        with self._lock:
            self._groups.setdefault(group, _Group(wide=self.wide)).waiting = (key, images, number, average, top)
            self._wake.set()
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="register images", daemon=True)
                self._thread.start()

    def take(self, group) -> Registered | None:
        """The newest one, once."""
        with self._lock:
            g = self._groups.get(group)
            if g is None or g.done is None:
                return None
            done, g.done = g.done, None
            return done

    def forget(self) -> None:
        """Everything begins anew with the next image."""
        with self._lock:
            self._groups = {}

    # ---- in the thread
    def _run(self) -> None:
        while True:
            there = self._wake.wait(IDLE_S)
            with self._lock:
                if not there and not self._wake.is_set():
                    self._thread = None
                    return
                self._wake.clear()
                todo = [(g, g.waiting) for g in self._groups.values() if g.waiting is not None]
                for g, _ in todo:
                    g.waiting = None
            for g, what in todo:
                began = time.perf_counter()
                try:
                    done = self._register(g, *what) if self.moves else Registered(what[0], what[2], what[1], (0, 0), (0, 0), False)
                    if self.after is not None:
                        done.images = {c: self.after(a) for c, a in done.images.items()}
                except Exception as error:  # the images are shown as they come then
                    self.error = f"{type(error).__name__}: {error}"
                    with self._lock:
                        self._thread = None
                    return
                with self._lock:
                    g.done = done
                self.took = time.perf_counter() - began

    @staticmethod
    def _register(g: _Group, key, images: dict, number: int, average: int, top: int) -> Registered:
        shapes = {c: a.shape for c, a in images.items()}
        if g.reference is None or (key, shapes) != g.key or g.reference.lost:
            g.key, g.reference, g.sums = (key, shapes), Reference(g.wide), None
            g.last.clear()
            g.path.clear()
        if number != g.number or not g.path:  # the same image once more says nothing new
            g.number = number
            g.reference.find({c: a[top:] for c, a in images.items()})
        by, now = g.reference.whole, time.monotonic()
        g.path.append((now, by))
        while now - g.path[0][0] > DRIFT_S:
            g.path.popleft()
        drift = tuple(int(v) for v in np.round(np.median([b for _, b in g.path], axis=0)))
        moved = {c: shifted(a, by, top) for c, a in images.items()}
        return Registered(key, number, _averaged(g, moved, number, average), by, drift, g.reference.unclear < DOUBT)


def _averaged(g: _Group, moved: dict, number: int, average: int) -> dict:
    if average <= 1:
        g.last.clear()
        g.sums = None
        return moved
    if g.last and number <= g.last[-1][0]:
        g.last.clear()
        g.sums = None
    if g.sums is None:
        g.last.clear()
        g.sums = {c: np.zeros(a.shape, np.int32) for c, a in moved.items()}
    g.last.append((number, moved))
    for c, a in moved.items():
        g.sums[c] += a
    while g.last[0][0] <= number - average:
        for c, a in g.last.popleft()[1].items():
            g.sums[c] -= a
    return {c: (s // len(g.last)).astype(moved[c].dtype) for c, s in g.sums.items()}
