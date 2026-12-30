"""Finds the size of a pixel from recordings (infer.py), in a process of low priority that is ended as soon as anything is recorded. Recordings are only read."""

from __future__ import annotations

import multiprocessing as mp
import queue
import shutil
import threading
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from .. import helpers
from .zlayout import Layout

FRAMES = 200  # of a recording without depths: so many are averaged, from its middle
START_UM = 0.5  # of a pixel, until it is known: only for how far the animal may move
READING = 0.5  # share of the time


@dataclass(frozen=True)
class Series:
    """A z series."""
    movie: str
    records: str
    layout: Layout
    layer: int = 0
    stack: int = 0
    nm: float = 920.0
    aspect: float = 0.0  # width / height of a pixel; 0: not known
    photons: int = 2  # that excite a molecule at a time


@dataclass(frozen=True)
class Moves:
    """Recordings of the same place before and after the stage moved. x, y: (file, µm), or None if it was not moved along this axis."""
    before: str
    x: tuple | None
    y: tuple | None
    layer: int = 0
    shape_xy: tuple = (0.0, 0.0)  # size of a pixel as far as it is known: for the axis along which it was not moved


def mean_of(path: str, layer: int = 0) -> np.ndarray:
    """Of the frames in the middle of a recording, without the movement of the animal."""
    from ..playback import open_movie
    from . import zstack
    movie = open_movie(path, layer)
    first = max(0, (movie.n - FRAMES) // 2)
    at = [i for i in range(first, min(movie.n, first + FRAMES)) if not movie.blank[i]]
    if not at:
        raise ValueError(f"{Path(path).name} has no images.")
    images = list(movie.rows(at, 0, movie.height))
    um = np.array([START_UM, START_UM])
    return zstack._mean(images, zstack.follow(images, round(5 / START_UM), um), um)


def find(asked, folder, step=lambda done, of: None):
    """The calculation itself: infer.Scale."""
    from . import infer
    if isinstance(asked, Moves):
        files = [f for f in (asked.x, asked.y) if f is not None]
        before, moved = mean_of(asked.before, asked.layer), {}
        for k, axis in enumerate("xy"):
            if (one := getattr(asked, axis)) is not None:
                step(1 + k, 1 + len(files))
                moved[axis] = infer.shift_between(before, mean_of(one[0], asked.layer))
        return infer.from_moves(moved.get("x"), moved.get("y"), *(getattr(asked, k)[1] if getattr(asked, k) else 0.0 for k in "xy"), asked.shape_xy)
    from . import reconstruct
    lay = asked.layout
    if lay.step_um <= 0:
        return infer.Scale(why="Enter the step in z.")
    if min(lay.um_per_px) <= 0:
        lay = replace(lay, um_per_px=(START_UM, START_UM))
    plan = reconstruct.Plan(asked.movie, asked.records, lay, asked.layer, asked.stack, depths_in_line=True, even_shift=True)
    reconstruct._read(plan, Path(folder), lambda name: lambda done, of: step(READING * (0.5 * (name == "read") + 0.5 * done / max(1, of)), 1))
    with np.load(Path(folder) / "images.npz") as f:
        images = f["images"]
    return infer.from_series(images, lay.step_um, asked.nm, step=lambda done, of: step(READING + (1 - READING) * done / of, 1), aspect=asked.aspect, photons=asked.photons)


def _work(asked, folder, say) -> None:
    from ..compression import _set_low_priority
    from ..helpers import _end_with_program
    _set_low_priority()
    threading.Thread(target=_end_with_program, daemon=True).start()
    try:
        say.put(("done", find(asked, folder, lambda done, of: say.put(("step", done / of)))))
    except (Exception, MemoryError) as error:  # said in the window, never more
        say.put(("failed", str(error) or repr(error)))


class Finding:
    """start() returns at once; poll() in a timer brings the news."""

    def __init__(self, waits=lambda: False):
        self.waits = waits
        self.state, self.error, self.part = "idle", "", 0.0  # idle | working | waits
        self.scale = None  # infer.Scale, once it is done
        self._asked = self._process = self._say = self._folder = None

    def start(self, asked) -> None:
        self.stop()
        self._asked, self.scale, self.error = asked, None, ""
        self._go()

    def _go(self) -> None:
        self.part = 0.0
        self.state = "waits" if self.waits() else "working"
        if self.state == "waits":
            return
        self._folder = helpers.scratch("scale")
        ctx = mp.get_context("spawn")
        self._say = ctx.Queue()
        process = ctx.Process(target=_work, args=(self._asked, self._folder, self._say), name="size of a pixel", daemon=True)
        process.start()
        self._process = process

    def poll(self) -> None:
        if self.state == "waits" and not self.waits():
            self._go()
        if self.state != "working":
            return
        if self.waits():
            self._end()
            self.state = "waits"
            return
        gone = not self._process.is_alive()  # asked first: then nothing more can come
        while True:
            try:
                kind, what = self._say.get(timeout=0.2) if gone else self._say.get_nowait()
            except queue.Empty:
                break
            if kind == "step":
                self.part = what
                continue
            self.scale, self.error = (what, "") if kind == "done" else (None, what)
            return self.stop()
        if gone:
            self.error = "The calculation ended unexpectedly. The memory of the computer may have been full."
            self.stop()

    def _end(self) -> None:
        if self._process is not None:
            self._process.kill()
            if not self.waits():  # a file server that does not answer can hold its end
                self._process.join(timeout=2)
            self._process = None
            self._say.close()
        if self._folder is not None:
            shutil.rmtree(self._folder, ignore_errors=True)
            self._folder = None

    def stop(self) -> None:
        self._end()
        self.state = "idle"

    shutdown = stop
