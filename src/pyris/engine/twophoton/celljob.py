"""Looking for the cells of a two-photon time series as a job of its own (data viewer, experimental).

Everything is calculated in a process at low priority. As soon as anything is recorded (`waits()`), raw data come first: the process is ended, with its
memory, and starts again afterwards. What it has finished is in a temporary folder, so that other limits do not need the images or the network again:

  read     the mean image, that of the activity and the brightest moment (cellimages.py)
  size     how large the cells are, if that is not given: as they are found with a first guess
  network  in each image: directions, and how likely each pixel belongs to a cell (cells.py)
  time     pixels that are active together (cellactivity.py)
  find     the cells on which these searches agree, and their outlines; and one image of the whole recording, to see them in
  follow   where the animal has moved them to in each frame, for their traces (cellimages.follow). The images on screen stay as they were recorded

Without a network, only what is active over time is found.

Recordings are only read.
"""

from __future__ import annotations

import multiprocessing as mp
import os
import queue
import shutil
import tempfile
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from .. import helpers
from . import cellactivity, cellimages, cells

STEPS = ("read", "size", "network", "time", "find", "follow")
WEAKEST = 0.2  # how clear a cell has to be over time to be kept for other limits
WITH_ANOTHER = 0.25  # and to count if another search has to find it too. On public recordings marked by people this is better than the limit for a cell alone
MANY = 400  # things that are looked at over time, mostly: for how far it is
WORDS = {"read": "Reading the images", "size": "Size of the cells", "network": "Cells in the images", "time": "Cells over time", "find": "Outlines",
         "follow": "Movement of the animal"}  # short: beside a bar


@dataclass(frozen=True)
class Plan:
    movie: str  # .bin of the channel
    records: str  # folder with its frame list
    network: str  # empty: none
    um_per_px: tuple  # y, x; or how much higher than wide a pixel is, and 1
    layer: int = 0
    settings: cells.Settings = field(default_factory=cells.Settings)
    follow: bool = False  # for the traces in the data viewer
    every: int = 1  # they use every so many-th frame

    def same_images(self, other) -> bool:
        return other is not None and (self.movie, self.layer, self.records) == (other.movie, other.layer, other.records)

    def same(self, step: str, other) -> bool:
        """What the other plan has calculated in this step can be used."""
        def seen(p):
            s = p.settings
            return p.um_per_px, s.diameter or (s.guess, p.network), {"network": (p.network, s.picture), "find": (p.network, s)}.get(step)
        if step == "follow":
            return self.same_images(other) and self.every % other.every == 0
        return self.same_images(other) and seen(self) == seen(other)

    def needs(self, step: str) -> bool:
        return {"time": self.settings.over_time or not self.network, "network": bool(self.network), "follow": self.follow}.get(step, True)


def scale_of(movie, um=(0.0, 0.0)) -> tuple[tuple[float, float], bool]:
    """((y, x) of a pixel, whether that is in µm). um: the same, if the file does not say it but somebody else does. Nobody: 1 for x, and for y how much higher
    than wide a pixel is shown."""
    try:
        x, y = (float(v) for v in str(movie.info.get("pyris.scan.um_per_px", "")).split())
        um = (y, x) if min(x, y) > 0 else um
    except ValueError:
        pass
    return (tuple(um), True) if min(um) > 0 else ((1 / movie.aspect, 1.0), False)


def plan_for(movie, network: str, wanted: dict, layer: int = 0, um=(0.0, 0.0)) -> Plan:
    """wanted: "cells" of the settings."""
    size, known = scale_of(movie, um)
    return Plan(movie.source, str(movie.records or ""), str(network), size, layer, cells.Settings(
        diameter=float(wanted["diameter_um" if known else "diameter_px"]), guess=cells.Settings.guess if known else cells.GUESS_PX, likely=float(wanted["likely"]),
        misfit=float(wanted["misfit"]), picture=wanted["picture"], over_time=bool(wanted["over_time"]), found_by=wanted["found_by"]))


# ---------------------------------------------------------------------- in the process
def _steps(plan: Plan, steps, folder: Path, step):
    """step(name, done, of). Gives (step, result) after each one."""
    def part(name):
        return lambda done, of: step(name, done, of)
    if "read" in steps:
        yield "read", _read(plan, folder, part("read"))
    if "size" in steps:
        _size(plan, folder, part("size"))
        yield "size", None
    plan = replace(plan, settings=replace(plan.settings, diameter=float(np.load(folder / "size.npy"))))
    if "network" in steps:
        _ask(plan, folder, part("network"))
        yield "network", None
    if "time" in steps:
        _over_time(plan, folder, part("time"))
        yield "time", None
    if "find" in steps:
        yield "find", _find(plan, folder, part("find"))
    if "follow" in steps:
        _follow(plan, folder, part("follow"))
        yield "follow", None


def at_once(plan: Plan, step=lambda name, done, of: None) -> tuple[dict, np.ndarray, np.ndarray, np.ndarray]:
    """All of it in this process, for programs without a window. (images: mean, activity, highest, and with them picture, all three in one, 0 to 255; shifts, hints, see cells.py, and across: lines
    and pixels of a cell; numbers of the cells; how certain each one is; which searches found it [cell, search]: the network in one image after the other, mean
    first, and then over time, as far as they were made)"""
    with tempfile.TemporaryDirectory(prefix=f"pyris_cells_{os.getpid()}_") as folder:
        results = dict(_steps(plan, [k for k in STEPS if plan.needs(k)], Path(folder), step))
        with np.load(Path(folder) / "images.npz") as f:
            top = int(f["top"])
            images = {k: _whole(f[k], top) if f[k].ndim == 2 and k != "shifts" else f[k] for k in f.files if k != "top"}
        if plan.needs("network"):
            with np.load(Path(folder) / "network.npz") as f:
                lines, pixels = images["mean"].shape
                images["hints"] = np.pad(cells.hints(f["raw"], (lines - top, pixels)), ((0, 0), (top, 0), (0, 0)))
        found = results["find"]
        images["across"] = found["diameter"] / np.array(plan.um_per_px)
        images["picture"] = np.load(Path(folder) / "picture.npy")
        return images, np.load(Path(folder) / "labels.npy"), np.array(found["certain"]), np.array(found["by"], bool).reshape(-1, found["searches"])


def _work(plan: Plan, steps: tuple, folder: str, say) -> None:
    from ..compression import _set_low_priority
    _set_low_priority()
    parent = mp.parent_process()

    def waiting(name, done, of):
        if not parent.is_alive():
            raise SystemExit
        say.put(("step", name, done / max(1, of)))
    try:
        for name, result in _steps(plan, steps, Path(folder), waiting):
            say.put(("ready", name, result))
        say.put(("done", "", None))
    except (Exception, MemoryError) as error:  # said in the window, never more
        say.put(("failed", "", "There is not enough memory." if isinstance(error, MemoryError) else str(error) or repr(error)))


def _read(plan: Plan, folder: Path, step) -> dict:
    from ..playback import open_movie
    found = cellimages.read(open_movie(plan.movie, plan.layer, plan.records or None), step, keep=True)
    least = plan.settings.diameter or plan.settings.guess
    small, um = cellactivity.packed(found.pieces, plan.um_per_px, least)
    np.savez(folder / "pieces.npz", pieces=small.astype(np.float32), um=um)
    np.savez(folder / "images.npz", mean=found.mean, highest=found.highest, shifts=found.shifts, top=found.top, **({} if found.activity is None else {"activity": found.activity}))
    return {"frames": found.frames, "moved": found.moved, "unclear": found.unclear, "activity": found.activity is not None, "smallest": least / cellactivity.ROOM}


def images_in(folder) -> tuple[np.ndarray, np.ndarray | None, np.ndarray]:
    """(mean, activity or None, brightest moment), without the lines before the image"""
    with np.load(Path(folder) / "images.npz") as f:
        return f["mean"], f["activity"] if "activity" in f else None, f["highest"]


def _whole(image: np.ndarray, top: int, **fill) -> np.ndarray:
    """With the lines before the image, so that the places are those of the recording."""
    return np.pad(image, ((top, 0), (0, 0)), **fill or {"mode": "edge"})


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
    network = cells.Network(plan.network)
    np.savez(folder / "network.npz", raw=cells.ask(mean, activity, plan.um_per_px, network, plan.settings, step, highest),
             names=cells.searches(network, plan.settings, activity, highest))


def _active(folder: Path, diameter: float, step) -> cells.Found:
    with np.load(folder / "pieces.npz") as f:
        pieces, um = f["pieces"], tuple(f["um"])
    found = cellactivity.find(pieces, um, diameter, WEAKEST, step=lambda k: step(min(k, MANY), MANY))
    return cellactivity.unpacked(found, images_in(folder)[0].shape)


def _over_time(plan: Plan, folder: Path, step) -> None:
    step(0, 1)
    found = _active(folder, plan.settings.diameter, step)
    np.savez(folder / "time.npz", labels=found.labels, certain=found.certain)


def _follow(plan: Plan, folder: Path, step) -> None:
    from ..playback import open_movie
    step(0, 1)
    with np.load(folder / "images.npz") as f:
        mean, shifts, top = f["mean"], f["shifts"], int(f["top"])
    np.save(folder / "follow.npy", cellimages.follow(open_movie(plan.movie, plan.layer, plan.records or None), mean, shifts, top, plan.every, step).astype(np.int16))


def _find(plan: Plan, folder: Path, step) -> dict:
    step(0, 1)
    mean, activity, highest = images_in(folder)
    images = [a for a in (mean, activity, highest) if a is not None]
    s, um, shape, found = plan.settings, plan.um_per_px, mean.shape, []
    if plan.needs("network"):
        with np.load(folder / "network.npz") as f:
            found = cells.searched(f["raw"], shape, um, s, f["names"].tolist())
    if plan.needs("time"):
        with np.load(folder / "time.npz") as f:
            found.append(cells.clearer(cells.Found(f["labels"], f["certain"]), min(s.likely, WITH_ANOTHER) if found and s.found_by != "one" else s.likely))
    out = cells.together(found, um, s, images)
    with np.load(folder / "images.npz") as f:
        top = int(f["top"])
    labels = _whole(out.labels, top, mode="constant")
    np.save(folder / "labels.npy", labels)
    np.save(folder / "picture.npy", _whole(cells.in_bytes(cells.picture(mean, activity, "sum", highest, [s.diameter / d for d in um])), top, mode="constant"))
    return {"outlines": [cells.outline(labels == k) for k in range(1, out.count + 1)], "certain": out.certain.tolist(), "searches": len(found), "by": out.by.tolist(),
            "diameter": s.diameter, "left_out": out.left_out}


# ---------------------------------------------------------------------- in the program
class CellJob:
    """start() returns at once; poll() in a timer brings the news. Never blocks."""

    def __init__(self, waits=lambda: False):
        self.waits = waits
        self.state, self.error = "idle", ""  # idle | working | waits
        self.step, self.part = "", 0.0
        self.plan: Plan | None = None  # of what is in the folder
        self.about: dict | None = None  # of the images
        self.result: dict | None = None  # outlines, certain, left_out. It is there before the movement is known
        self.folder: Path | None = None
        self._has: set = set()
        self._process = self._say = None

    def start(self, plan: Plan) -> None:
        """What is there already is not calculated again."""
        self.stop()
        if self.folder is None:
            self.folder = Path(helpers.scratch("cells"))
        if not plan.same_images(self.plan) or self.about and (plan.settings.diameter or plan.settings.guess) < self.about["smallest"]:
            self._has.clear()
            self.about = None
        self._has -= {k for k in ("size", "network", "time", "find", "follow") if not plan.same(k, self.plan)}
        self.error, self.plan = "", replace(plan, every=self.plan.every) if "follow" in self._has else plan
        if self.result is None or "find" not in self._has:
            self.result = None
            self._has.discard("find")
        self._go_on()

    def picture(self) -> np.ndarray | None:
        """To see the cells that were found: the mean, the brightest moment and the activity of the whole recording in one image, 0 to 255."""
        return None if self.result is None else np.load(self.folder / "picture.npy")

    def movement(self) -> np.ndarray | None:
        """For the regions that were found: Region.moved. None: they stay, for it is not wanted, or nothing has moved."""
        moved = np.load(self.folder / "follow.npy") if self.plan is not None and self.plan.follow and "follow" in self._has else None
        return moved if moved is not None and moved.any() else None

    def _go_on(self) -> None:
        steps = tuple(k for k in STEPS if k not in self._has and self.plan.needs(k))
        if not steps:
            return
        self.state, self.step, self.part = "waits" if self.waits() else "working", steps[0], 0.0
        if self.state == "waits":
            return
        ctx = mp.get_context("spawn")
        self._say = ctx.Queue()
        self._process = ctx.Process(target=_work, args=(self.plan, steps, str(self.folder), self._say), name="Find cells", daemon=True)
        self._process.start()

    def poll(self) -> None:
        waits = self.waits()
        if self.state == "waits" and not waits:
            self.stop()
            self._go_on()
        if self.state != "working":
            return
        gone = not waits and not self._process.is_alive()  # asked first: then nothing more can come
        while True:
            try:
                kind, step, what = self._say.get(timeout=0.2) if gone else self._say.get_nowait()
            except queue.Empty:
                break
            if kind == "step":
                self.step, self.part = step, what
            elif kind == "ready":
                self._has.add(step)
                self.result = what if step == "find" else self.result
                self.about = what if step == "read" else self.about
            else:
                self.error = what or ""
                self._leave("idle")
                return
        if gone:
            self.error = "The calculation ended unexpectedly. The memory of the computer may have been full."
        if gone or waits:
            self._leave("idle" if gone else "waits")

    def _leave(self, state: str) -> None:
        """Ends the process, but does not wait until it is gone, because this thread looks after the devices; stop() does before another one starts."""
        self._process.kill()
        self.state = state

    def stop(self) -> None:
        """What is calculated just now is given up; finished steps stay."""
        if self._process is not None:
            self._process.kill()
            if not self.waits():  # a file server that does not answer can hold its end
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
