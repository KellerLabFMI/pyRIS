"""The depths of a z series, deconvolved with the measured PSF, or with one that is guessed from them, for the images of the data viewer.

The calculation is that of the 3D view (reconstruct.py, sharpen.py): a process of low priority, ended as soon as `waits()` is true. Recordings are only read, and
nothing is stored. The channels are done one after the other.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, replace

import numpy as np

from . import stackcheck
from .zlayout import Layout

READING = 0.9  # share of the time, about


@dataclass(frozen=True)
class Task:
    rec: object  # playback.Recording
    layout: Layout
    stack: int
    found: stackcheck.Found | None  # None: the check has failed, the depths stay as recorded
    in_line: bool
    psf_um: tuple | None  # its widths in z, y, x; None: guessed for each channel from its images (psf_guess.py)
    psf_name: str = ""


def _whole_numbers(a: np.ndarray) -> np.ndarray:
    """Counts, as the recording has them."""
    return np.clip(np.round(a), -32768, 32767).astype(np.int16)


class Deconvolution:
    """start() returns at once; poll() in a timer brings the news."""

    def __init__(self, waits=lambda: False):
        self.waits = waits
        self.task: Task | None = None
        self.state, self.error = "idle", ""  # idle | working | waits
        self.images: dict[int, np.ndarray] = {}  # number of the channel: [depth from above, line, pixel]
        self.rounds: dict[int, int] = {}  # 0: the PSF is lost in the noise of this channel, its images are the plain ones
        self.psf_um: dict[int, tuple] = {}  # that was used, z, y, x
        self.why: dict[int, str] = {}  # no PSF could be guessed: the images are the plain ones
        self._rows: dict[int, dict[int, int]] = {}  # channel: number of the depth -> place in images
        self._job = self._loading = self._loaded = None

    def start(self, task: Task) -> None:
        if self._job is None:
            with stackcheck.LOADING:  # only now: with scipy, which it needs, the program would start more slowly
                from .reconstruct import Reconstruction
            self._job = Reconstruction(self.waits)
        self.task, self.error = task, ""
        self._forget()
        self._loading = self._loaded = None
        self._next()

    def _forget(self) -> None:
        self.images, self.rounds, self.psf_um, self.why, self._rows = {}, {}, {}, {}, {}

    def _next(self) -> None:
        from .reconstruct import Plan
        t, k = self.task, len(self.images)
        movie = t.rec.movies[k]
        self._job.start(Plan(str(movie.path), str(movie.records or ""), t.layout, t.rec.layer, t.stack, depths_in_line=t.in_line, even_shift=t.in_line,
                             psf_um=t.psf_um or (0.0, 0.0, 0.0), psf_name=t.psf_name, guess_psf=t.psf_um is None, found=t.found or stackcheck.Found(((0.0, 0.0),) * len(t.layout.z_um)), scene=False), False)
        self.state = self._job.state

    @property
    def part(self) -> float:
        """Share that is done, of all channels."""
        if self.task is None or self._job is None:
            return 0.0
        now = READING * self._job.part if self._job.step == "read" else READING + (1 - READING) * self._job.part
        return min(1.0, (len(self.images) + (0 if self.state == "idle" else now)) / len(self.task.rec.movies))

    def poll(self) -> None:
        if self.state == "idle":
            return
        self._job.poll()
        if self._job.state != "idle":
            self.state = self._job.state
        elif self._job.error:
            self.state, self.error = "idle", self._job.error
        elif self._loaded is not None:
            k, (what, self._loaded, self._loading) = len(self.images), (self._loaded, None, None)
            if isinstance(what, str):
                self.state, self.error = "idle", what
                return
            z_um, images, self.rounds[k], self.psf_um[k], self.why[k] = what
            depths = np.array(self.task.layout.z_um)
            self._rows[k] = {int(np.abs(depths - z).argmin()): i for i, z in enumerate(z_um)}
            self.images[k] = images
            if len(self.images) < len(self.task.rec.movies):
                self._next()
            else:
                self.state = "idle"
                self._job.close()  # its files
        elif self._loading is None:
            if self.waits():
                self.state = "waits"
                return
            self.state = "working"
            self._loading = threading.Thread(target=self._load, args=(self.task, self._job.folder), name="deconvolved images", daemon=True)
            self._loading.start()

    def _load(self, task, folder) -> None:
        try:
            with np.load(folder / "images.npz") as f:
                z_um = f["z_um"]
            with np.load(folder / "sharp.npz") as f:
                loaded = z_um, _whole_numbers(f["images"]), int(f["rounds"]), tuple(float(v) for v in f["psf_um"]), str(f["why"])
        except Exception as error:  # said in the window, never more
            loaded = f"The deconvolved images could not be read: {error}"
        if task is self.task:
            self._loaded = loaded

    def image(self, channel: int, frame: int) -> np.ndarray | None:
        """What stands for a frame of the recording: the image of its depth. None: there is none (yet)."""
        if channel not in self.images:
            return None
        stack, depth = self.task.layout.places(frame)
        row = self._rows[channel].get(int(depth)) if stack == self.task.stack else None
        return None if row is None else self.images[channel][row]

    def leave(self) -> None:
        """Ends it and forgets the images."""
        self.task, self.state, self.error = None, "idle", ""
        self._forget()
        if self._job is not None:
            self._job.close()

    shutdown = leave


def with_scale(layout: Layout, um_per_px) -> Layout:
    """For a file that does not say the size of a pixel: the one that the user has entered since it was opened."""
    return layout if min(layout.um_per_px) > 0 else replace(layout, um_per_px=tuple(float(v) for v in um_per_px))
