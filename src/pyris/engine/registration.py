"""Takes the movement of the animal out of the live images while they come, for the screen only.

Each image is compared with the mean of the first ones (the reference) and moved by whole pixels to lie on it. It all happens in one thread of the window, never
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
FIRST = 20  # images that make the reference
LOST = 20  # so many in a row that do not fit: a new reference
DOUBT = 5  # so many in a row: it is said
STEADY, STEADY_S = 3, 0.3  # each image is moved as the median of the last 3 says, if they came within this time: with few photons the place found
# jumps by a pixel or two. In real recordings with little movement the images lay worse on each other without this, with much movement as well as with it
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


class Reference:
    """What the images of one place are laid on."""

    def __init__(self, wide: float | None = None):
        """wide: width in pixels of what the place is seen by, for example neurons in one-photon images: what is much finer (noise, and the fixed pattern of
        the camera, which does not move with the brain) or much wider (light from out of focus) does not count. None: all that is finer than SLOW."""
        self.wide = wide
        self._aligners: dict = {}
        self._sums: dict = {}
        self.n = self.unclear = 0
        self.by = (0.0, 0.0)  # of the last image that was clear, in pixels of the image

    def find(self, images: dict) -> tuple[float, float]:
        """(lines, pixels) by which these images, taken at the same time, have to be moved. If that is not clear, as the last one."""
        from .twophoton.cellimages import _even, _most
        from .twophoton.zstack import Aligner
        shape = next(iter(images.values())).shape
        self.binned = n = next((k for k in (1, 2, 4) if max(shape) <= k * LARGEST), 4)
        small = {c: _small(a, n) for c, a in images.items()}
        found, best = None, 0.0
        for c, a in small.items():  # the channel in which the place is clearest decides for all: one may be dark
            if c not in self._aligners:
                continue
            aligner = self._aligners[c]
            likeness = aligner.likeness(aligner.waves(_even(a)))
            spread = float(likeness.std())
            stands_out = (float(likeness.max()) - float(likeness.mean())) / spread if spread > 0 else 0.0
            if stands_out > best and (at := aligner.top(likeness, fine=True)) is not None:
                found, best = at, stands_out
        self.unclear = 0 if found is not None or not self.n else self.unclear + 1
        if found is not None:
            self.by = (found[0] * n, found[1] * n)
        if self.n < FIRST:
            self.n += 1
            for c, a in small.items():
                a = shifted(a, np.round(np.array(self.by) / n))
                self._sums[c] = self._sums[c] + a if c in self._sums else a.copy()
                mean = _even(self._sums[c] / self.n)
                if c in self._aligners:
                    self._aligners[c].target = self._aligners[c].waves(mean)
                else:
                    self._aligners[c] = one = Aligner(mean, _most(*a.shape))
                    fine, slow = (1.0, SLOW) if self.wide is None else (max(1.0, self.wide / 4 / n), max(2.0, self.wide * 0.8 / n))
                    one.smooth = one.smooth ** (fine ** 2) * (1 - one.smooth ** (slow ** 2))  # without waves longer than that: light and activity, not the place
        return self.by

    @property
    def lost(self) -> bool:
        """The images do not fit any more, or are as far away as is looked for."""
        if self.unclear >= LOST:
            return True
        a = next(iter(self._aligners.values()))
        return any(abs(v) >= (places[-1] - 1) * self.binned for v, places in zip(self.by, (a.ys, a.xs)))


@dataclass
class _Group:
    waiting: tuple | None = None  # the newest that was offered
    done: Registered | None = None
    key: object = None
    reference: Reference | None = None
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
        found = g.reference.find({c: a[top:] for c, a in images.items()})
        now = time.monotonic()
        g.path.append((now, found))
        last = [at for t, at in list(g.path)[-STEADY:] if now - t <= STEADY_S]
        by = tuple(int(v) for v in np.round(np.median(last, axis=0) if len(last) == STEADY else found))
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
