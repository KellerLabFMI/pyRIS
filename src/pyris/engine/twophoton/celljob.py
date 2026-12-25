"""Looking for the cells of a two-photon time series as a job of its own (data viewer, experimental).

Everything is calculated in a process at low priority. As soon as anything is recorded (`waits()`), raw data come first: the process is ended, with its
memory, and starts again afterwards. What it has finished is in a temporary folder, so that other limits do not need the images or the network again:

  read     the mean image, that of the activity and the brightest moment (cellimages.py)
  size     how large the cells are, if that is not given: as they are found with a first guess
  network  in each image: directions, and how likely each pixel belongs to a cell (cells.py)
  time     pixels that are active together (cellactivity.py)
  find     the cells on which these searches agree, and their outlines

Without a network, only what is active over time is found.

Recordings are only read.
"""

from __future__ import annotations

import multiprocessing as mp
import queue
import shutil
import tempfile
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from . import cellactivity, cellimages, cells

STEPS = ("read", "size", "network", "time", "find")
WEAKEST = 0.2  # how clear a cell has to be over time to be kept for other limits
MANY = 400  # things that are looked at over time, mostly: for how far it is
WORDS = {"read": "Reading the images", "size": "Finding out how large the cells are", "time": "Looking for what is active together", "network": "Looking for cells in the images", "find": "Dividing them"}


@dataclass(frozen=True)
class Plan:
    movie: str  # .bin of the channel
    records: str  # folder with its frame list
    network: str  # empty: none
    um_per_px: tuple  # y, x; or how much higher than wide a pixel is, and 1
    layer: int = 0
    settings: cells.Settings = field(default_factory=cells.Settings)

    def same_images(self, other) -> bool:
        return other is not None and (self.movie, self.layer, self.records) == (other.movie, other.layer, other.records)

    def same(self, step: str, other) -> bool:
        """What the other plan has calculated in this step can be used."""
        def seen(p):
            s = p.settings
            return p.um_per_px, s.diameter or (s.guess, p.network), (p.network, s.picture) if step == "network" else ()
        return self.same_images(other) and seen(self) == seen(other)

    def needs(self, step: str) -> bool:
        return {"time": self.settings.over_time or not self.network, "network": bool(self.network)}.get(step, True)


# ---------------------------------------------------------------------- in the process
def _work(plan: Plan, steps: tuple, folder: str, say) -> None:
    from ..compression import _set_low_priority
    _set_low_priority()
    folder, parent = Path(folder), mp.parent_process()

    def waiting(name):
        def step(done, of):
            if not parent.is_alive():
                raise SystemExit
            say.put(("step", name, done / max(1, of)))
        return step
    try:
        if "read" in steps:
            say.put(("ready", "read", _read(plan, folder, waiting("read"))))
        if "size" in steps:
            _size(plan, folder, waiting("size"))
            say.put(("ready", "size", None))
        plan = replace(plan, settings=replace(plan.settings, diameter=float(np.load(folder / "size.npy"))))
        if "network" in steps:
            _ask(plan, folder, waiting("network"))
            say.put(("ready", "network", None))
        if "time" in steps:
            _over_time(plan, folder, waiting("time"))
            say.put(("ready", "time", None))
        say.put(("ready", "find", _find(plan, folder, waiting("find"))))
        say.put(("done", "", None))
    except (Exception, MemoryError) as error:  # said in the window, never more
        say.put(("failed", "", "There is not enough memory." if isinstance(error, MemoryError) else str(error) or repr(error)))


def _read(plan: Plan, folder: Path, step) -> dict:
    from ..playback import open_movie
    found = cellimages.read(open_movie(plan.movie, plan.layer, plan.records or None), step, keep=True)
    least = plan.settings.diameter or plan.settings.guess
    small, um = cellactivity.packed(found.pieces, plan.um_per_px, least)
    np.savez(folder / "pieces.npz", pieces=small.astype(np.float32), um=um)
    np.savez(folder / "images.npz", mean=found.mean, highest=found.highest, shifts=found.shifts, **({} if found.activity is None else {"activity": found.activity}))
    return {"frames": found.frames, "moved": found.moved, "unclear": found.unclear, "activity": found.activity is not None, "smallest": least / cellactivity.ROOM}


def images_in(folder) -> tuple[np.ndarray, np.ndarray | None, np.ndarray]:
    """(mean, activity or None, brightest moment)"""
    with np.load(Path(folder) / "images.npz") as f:
        return f["mean"], f["activity"] if "activity" in f else None, f["highest"]


def _size(plan: Plan, folder: Path, step) -> None:
    """The cells are looked for with a guess: in the mean image, or over time without a network. As large as most of them are is the size."""
    step(0, 1)
    s = plan.settings
    if not s.diameter:
        first = replace(s, diameter=s.guess, picture="mean")
        found = cells.find(images_in(folder)[0], None, plan.um_per_px, cells.Network(plan.network), first, step) if plan.network else _active(folder, s.guess, step)
        s = cells.sized(found.labels, plan.um_per_px, s)
    np.save(folder / "size.npy", s.diameter)


def _ask(plan: Plan, folder: Path, step) -> None:
    step(0, 1)
    mean, activity, highest = images_in(folder)
    np.save(folder / "network.npy", cells.ask(mean, activity, plan.um_per_px, cells.Network(plan.network), plan.settings, step, highest))


def _active(folder: Path, diameter: float, step) -> cells.Found:
    with np.load(folder / "pieces.npz") as f:
        pieces, um = f["pieces"], tuple(f["um"])
    found = cellactivity.find(pieces, um, diameter, WEAKEST, step=lambda k: step(min(k, MANY), MANY))
    return cellactivity.unpacked(found, images_in(folder)[0].shape)


def _over_time(plan: Plan, folder: Path, step) -> None:
    step(0, 1)
    found = _active(folder, plan.settings.diameter, step)
    np.savez(folder / "time.npz", labels=found.labels, certain=found.certain)


def _find(plan: Plan, folder: Path, step) -> dict:
    step(0, 1)
    s, um, shape = plan.settings, plan.um_per_px, images_in(folder)[0].shape
    found = cells.searched(np.load(folder / "network.npy"), shape, um, s) if plan.needs("network") else []
    if plan.needs("time"):
        with np.load(folder / "time.npz") as f:
            found.append(cells.clearer(cells.Found(f["labels"], f["certain"]), s.likely))
    out = cells.agreed(found, cells.smallest_of(um, s), s.agree)
    np.save(folder / "labels.npy", out.labels)
    return {"outlines": [cells.outline(out.labels == k) for k in range(1, out.count + 1)], "certain": out.certain.tolist(), "searches": len(found), "diameter": s.diameter,
            "left_out": out.left_out}


# ---------------------------------------------------------------------- in the program
class CellJob:
    """start() returns at once; poll() in a timer brings the news. Never blocks."""

    def __init__(self, waits=lambda: False):
        self.waits = waits
        self.state, self.error = "idle", ""  # idle | working | waits
        self.step, self.part = "", 0.0
        self.plan: Plan | None = None  # of what is in the folder
        self.about: dict | None = None  # of the images
        self.result: dict | None = None  # outlines, certain, left_out
        self.folder: Path | None = None
        self._has: set = set()
        self._process = self._say = None

    def start(self, plan: Plan) -> None:
        """What is there already is not calculated again."""
        self.stop()
        if self.folder is None:
            self.folder = Path(tempfile.mkdtemp(prefix="pyris_cells_"))
        if not plan.same_images(self.plan) or self.about and (plan.settings.diameter or plan.settings.guess) < self.about["smallest"]:
            self._has.clear()
            self.about = None
        self._has -= {k for k in ("size", "network", "time") if not plan.same(k, self.plan)}
        self.result, self.error, self.plan = None, "", plan
        self._go_on()

    def _go_on(self) -> None:
        steps = tuple(k for k in STEPS if k not in self._has and self.plan.needs(k))
        self.state, self.step, self.part = "waits" if self.waits() else "working", steps[0], 0.0
        if self.state == "waits":
            return
        ctx = mp.get_context("spawn")
        self._say = ctx.Queue()
        self._process = ctx.Process(target=_work, args=(self.plan, steps, str(self.folder), self._say), name="Find cells", daemon=True)
        self._process.start()

    def poll(self) -> None:
        if self.state == "waits":
            if not self.waits():
                self._go_on()
            return
        if self._process is None:
            return
        if self.waits():
            self.stop()
            self.state = "waits"
            return
        gone = not self._process.is_alive()  # asked first: then nothing more can come
        while True:
            try:
                kind, step, what = self._say.get(timeout=0.2) if gone else self._say.get_nowait()
            except queue.Empty:
                break
            if kind == "step":
                self.step, self.part = step, what
            elif kind == "ready":
                if step == "find":
                    self.result = what
                else:
                    self._has.add(step)
                    self.about = what if step == "read" else self.about
            else:
                self.error = what or ""
                self._end()
                return
        if gone:
            self.error = "The calculation ended unexpectedly. The memory of the computer may have been full."
            self._end()

    def _end(self) -> None:
        self.state = "idle"
        process, self._process = self._process, None
        self._say.close()
        process.join(timeout=0.5)
        if process.is_alive():
            process.kill()

    def stop(self) -> None:
        """What is calculated just now is given up; finished steps stay."""
        if self._process is not None:
            self._process.kill()
            self._process.join(timeout=2)
            self._process = None
            self._say.close()
        self.state = "idle"

    def close(self) -> None:
        self.stop()
        if self.folder is not None:
            shutil.rmtree(self.folder, ignore_errors=True)
            self.folder = None
        self._has.clear()
        self.plan = self.result = self.about = None

    shutdown = close
