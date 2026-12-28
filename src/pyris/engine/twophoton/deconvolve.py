"""The depths of a z series, each the mean of all its frames, plain or deconvolved with the measured PSF, or with one that is guessed from them, for the images of the data viewer.

The calculation is that of the 3D view (reconstruct.py, sharpen.py): a process of low priority, ended as soon as `waits()` is true. Recordings are only read, and
nothing is stored. The channels are done one after the other.
"""

from __future__ import annotations

import os
import threading
import zipfile
from dataclasses import dataclass, replace

import numpy as np

from . import stackcheck
from .zlayout import Layout

THREADS = min(4, max(1, (os.cpu_count() or 2) // 4))  # that read and follow the frames
READING = 0.9  # share of the time, about
LINE_UM = 0.5  # taken for a file that does not say the size of a pixel, to average it: it only limits how far the frames are moved


@dataclass(frozen=True)
class Task:
    rec: object  # playback.Recording
    layout: Layout
    stack: int
    found: stackcheck.Found | None  # None: the check has failed, the depths stay as recorded
    in_line: bool
    psf_um: tuple | None = None  # its widths in z, y, x; None: guessed for each channel from its images (psf_guess.py)
    psf_name: str = ""
    sharp: bool = True  # False: only the mean image of each depth

    def same_means(self, other) -> bool:
        return other is not None and replace(self, psf_um=None, psf_name="", sharp=False) == replace(other, psf_um=None, psf_name="", sharp=False)


def _whole_numbers(a: np.ndarray, dtype=np.int16) -> np.ndarray:
    """Counts, as the recording has them."""
    ends = np.iinfo(dtype)
    return np.clip(np.round(a), ends.min, ends.max).astype(dtype)


def _images_of(file, dtype) -> np.ndarray:
    """[depth, line, pixel] from the .npz of a job, one depth after the other: this is the program that may record, and a stack as decimal numbers can have gigabytes."""
    with zipfile.ZipFile(file) as z, z.open("images.npy") as f:
        np.lib.format.read_magic(f)
        shape, by_columns, stored = np.lib.format.read_array_header_1_0(f)
        if by_columns:
            raise ValueError("its images are stored the other way round")
        out, bytes_ = np.empty(shape, dtype), stored.itemsize * shape[1] * shape[2]
        for a in out:
            a[:] = _whole_numbers(np.frombuffer(f.read(bytes_), stored).reshape(shape[1:]), dtype)
    return out


class Deconvolution:
    """start() returns at once; poll() in a timer brings the news. The mean images stay when a deconvolution is started or ended for the same depths."""

    def __init__(self, waits=lambda: False):
        self.waits = waits
        self.task: Task | None = None
        self.state, self.error = "idle", ""  # idle | working | waits
        self.means: dict[int, np.ndarray] = {}  # number of the channel: [depth from above, line, pixel]
        self.images: dict[int, np.ndarray] = {}  # the same, deconvolved
        self.rounds: dict[int, int] = {}  # 0: the PSF is lost in the noise of this channel, its images are the plain ones
        self.psf_um: dict[int, tuple] = {}  # that was used, z, y, x
        self.why: dict[int, str] = {}  # no PSF could be guessed: the images are the plain ones
        self._sharp: tuple = ()  # PSF that `images` were made with
        self._rows: dict[int, dict[int, int]] = {}  # channel: number of the depth -> place in images
        self._jobs: list = []  # one for each channel: its folder keeps the mean images until the recording is left
        self._todo: list[int] = []  # channels
        self._many, self._reads = 1, False
        self._loading = self._loaded = None

    def start(self, task: Task) -> None:
        if not task.same_means(self.task):
            self.leave()
        self._stop()
        self.task, self.error = task, ""
        if task.sharp and self._sharp != (task.psf_um, task.psf_name):
            self.images, self.rounds, self.psf_um, self.why = {}, {}, {}, {}
            self._sharp = task.psf_um, task.psf_name
        there = self.images if task.sharp else self.means
        self._todo = [k for k in range(len(task.rec.movies)) if k not in there]
        self._many = max(1, len(self._todo))
        self._next()

    def _stop(self) -> None:
        """What is calculated just now is given up."""
        self._loading = self._loaded = None
        if self._todo and self._todo[0] < len(self._jobs):
            self._jobs[self._todo[0]].stop()
        self._todo, self.state = [], "idle"

    def _next(self) -> None:
        if not self._todo:
            self.state = "idle"
            return
        with stackcheck.LOADING:  # only now: with scipy, which it needs, the program would start more slowly
            from .reconstruct import Plan, Reconstruction
        t, k = self.task, self._todo[0]
        while len(self._jobs) <= k:
            self._jobs.append(Reconstruction(self.waits))
        movie, self._reads = t.rec.movies[k], k not in self.means
        self._jobs[k].start(Plan(movie.source, str(movie.records or ""), t.layout, t.rec.layer, t.stack, depths_in_line=t.in_line, even_shift=t.in_line,
                                 psf_um=t.psf_um if t.sharp and t.psf_um else (0.0, 0.0, 0.0), psf_name=t.psf_name, guess_psf=t.sharp and t.psf_um is None,
                                 found=t.found or stackcheck.Found(((0.0, 0.0),) * len(t.layout.z_um)), threads=THREADS, scene=False), False)
        self.state = self._jobs[k].state

    @property
    def part(self) -> float:
        """Share that is done, of all channels."""
        if self.task is None:
            return 0.0
        now = 0.0
        if self._todo:
            job = self._jobs[self._todo[0]]
            read = READING if self.task.sharp else 1.0
            now = job.part if not self._reads else read * job.part if job.step == "read" else read + (1 - read) * job.part
        return min(1.0, (self._many - len(self._todo) + now) / self._many)

    def poll(self) -> None:
        if self.state == "idle":
            return
        job = self._jobs[self._todo[0]]
        job.poll()
        if job.state != "idle":
            self.state = job.state
        elif job.error:
            self._stop()
            self.error = job.error
        elif self._loaded is not None:
            what, k = self._loaded, self._todo.pop(0)
            self._loaded = self._loading = None
            if isinstance(what, str):
                self._stop()
                self.error = what
                return
            z_um, self.means[k], sharp = what
            depths = np.array(self.task.layout.z_um)
            self._rows[k] = {int(np.abs(depths - z).argmin()): i for i, z in enumerate(z_um)}
            if sharp:
                self.images[k], self.rounds[k], self.psf_um[k], self.why[k] = sharp
            self._next()
        elif self._loading is None:
            if self.waits():
                self.state = "waits"
                return
            self.state = "working"
            self._loading = threading.Thread(target=self._load, args=(self.task, job.folder, self._todo[0], self.task.rec.movies[self._todo[0]].dtype), name="averaged images", daemon=True)
            self._loading.start()

    def _load(self, task, folder, channel, dtype) -> None:
        try:
            with np.load(folder / "images.npz") as f:
                z_um, means, sharp = f["z_um"], self.means.get(channel), None
            if means is None:
                means = _images_of(folder / "images.npz", dtype)
            if task.sharp:
                with np.load(folder / "sharp.npz") as f:
                    sharp = _images_of(folder / "sharp.npz", dtype), int(f["rounds"]), tuple(float(v) for v in f["psf_um"]), str(f["why"])
            loaded = z_um, means, sharp
        except Exception as error:  # said in the window, never more
            loaded = f"The averaged images could not be read: {error}"
        if task is self.task:
            self._loaded = loaded

    def image(self, channel: int, frame: int) -> tuple[np.ndarray, bool] | None:
        """What stands for a frame of the recording: the image of its depth, and if it is deconvolved. None: there is none (yet)."""
        if self.task is None or channel not in self.means:
            return None
        sharp = self.task.sharp and channel in self.images
        stack, depth = self.task.layout.places(frame)
        row = self._rows[channel].get(int(depth)) if stack == self.task.stack else None
        return None if row is None else ((self.images if sharp else self.means)[channel][row], sharp and self.rounds[channel] > 0)

    def leave(self) -> None:
        """Ends it and forgets the images."""
        self.task, self.state, self.error = None, "idle", ""
        self.means, self.images, self.rounds, self.psf_um, self.why, self._rows = {}, {}, {}, {}, {}, {}
        self._sharp, self._todo, self._loading, self._loaded = (), [], None, None
        for job in self._jobs:
            job.close()

    shutdown = leave


def with_scale(layout: Layout, um_per_px) -> Layout:
    """For a file that does not say the size of a pixel: the one that the user has entered since it was opened."""
    return layout if min(layout.um_per_px) > 0 else replace(layout, um_per_px=tuple(float(v) for v in um_per_px))


def scaled_anyhow(layout: Layout, aspect: float) -> Layout:
    """To average the frames. aspect: how much wider than high a pixel is."""
    return layout if min(layout.um_per_px) > 0 else replace(layout, um_per_px=(LINE_UM * aspect, LINE_UM))


def depths_in(layout: Layout, n: int) -> list[int]:
    """The frame in the middle of each depth of a file with n frames, one stack after the other."""
    first, last = layout.first // layout.frames, (layout.first + n - 1) // layout.frames
    return [min(max(p * layout.frames - layout.first + layout.frames // 2, 0), n - 1) for p in range(first, min(last, layout.stacks * len(layout.z_um) - 1) + 1)]
