"""The 3D reconstruction of a z series as a job of its own (data viewer, experimental).

Everything is calculated in a process at low priority, which holds back while `waits()` is true: as long as anything is recorded, raw data
come first. The process keeps what it has in a temporary folder, so that other thresholds do not need the network again:

  read     one image per depth, corrected by what the check of the z series has found (stackcheck.py)
  view     these, sharpened with the PSF if it is given, and the volume for the view
  network  the two probabilities of every voxel
  find     dendrites, spines and their measures, and the surfaces for the view

Recordings are only read. save() copies the results to a folder that the user sees.
"""

from __future__ import annotations

import multiprocessing as mp
import queue
import shutil
import tempfile
import time
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

import numpy as np

from . import render, sharpen, spines, stackcheck, stacklook, zstack

STEPS = ("read", "view", "network", "find")
WORDS = {"check": "Checking the z series", "read": "Reading the images", "view": "Preparing the view", "network": "Looking for dendrites and spines", "find": "Putting them together in 3D"}


@dataclass(frozen=True)
class Plan:
    movie: str  # .bin of the channel
    records: str  # folder with its frame list
    layout: zstack.Layout
    layer: int = 0
    stack: int = 0
    region: tuple | None = None  # x0, y0, x1, y1 in pixels of the image
    frames_in_line: bool = True
    depths_in_line: bool = False
    even_shift: bool = False  # with depths_in_line: also what goes on evenly through the stack
    psf_um: tuple = (0.0, 0.0, 0.0)  # its widths (FWHM) in z, y, x; 0: not sharpened
    psf_name: str = ""  # which measurement
    sharp_network: bool = False  # the network sees the sharpened images
    network: str = ""
    network_um: tuple = (0.0, 0.0)  # x, y of a pixel in its training; 0: the pixels stay as they were recorded
    settings: spines.Settings = field(default_factory=spines.Settings)
    found: stackcheck.Found | None = None  # what the check has found; None: it is done first

    def same_images(self, other) -> bool:
        return other is not None and all(getattr(self, k) == getattr(other, k) for k in (
            "movie", "layout", "layer", "stack", "region", "frames_in_line", "depths_in_line", "even_shift"))

    @property
    def sharpened(self) -> bool:
        return max(self.psf_um) > 0

    def same_view(self, other) -> bool:
        return self.same_images(other) and self.psf_um == other.psf_um

    def same_network(self, other) -> bool:
        def seen(plan):
            return plan.network, plan.network_um, plan.psf_um if plan.sharp_network and plan.sharpened else None
        return self.same_images(other) and seen(self) == seen(other)


def replace_settings(plan: Plan, **changed) -> Plan:
    return replace(plan, settings=replace(plan.settings, **changed))


# ---------------------------------------------------------------------- in the process
def _work(plan: Plan, steps: tuple, folder: str, say, hold) -> None:
    from ..compression import _set_low_priority
    _set_low_priority()
    folder, parent = Path(folder), mp.parent_process()

    def waiting(name):
        def step(done, of):
            told = False
            while hold.is_set():
                if not told:
                    say.put(("waits", name, 0))
                    told = True
                if not parent.is_alive():
                    raise SystemExit
                time.sleep(0.1)
            if not parent.is_alive():
                raise SystemExit
            say.put(("step", name, done / max(1, of)))
        return step
    try:
        if "read" in steps:
            say.put(("ready", "read", _read(plan, folder, waiting)))
        if "view" in steps:
            _view(plan, folder, waiting("view"))
            say.put(("ready", "view", None))
        if "network" in steps:
            _ask_network(plan, folder, waiting("network"))
        if "find" in steps:
            say.put(("ready", "find", _find(plan, folder, waiting("find"))))
        say.put(("done", "", None))
    except (Exception, MemoryError) as error:  # said in the window, never more
        say.put(("failed", "", "There is not enough memory. Choose a region." if isinstance(error, MemoryError) else str(error) or repr(error)))


def _read(plan: Plan, folder: Path, waiting) -> stackcheck.Found:
    from ..playback import open_movie
    movie = open_movie(plan.movie, plan.layer, plan.records or None)
    found = plan.found or stacklook.look([movie], plan.layout, plan.stack, waiting("check"))
    shifts = (found.shifts if plan.even_shift else found.without_even()) if plan.depths_in_line and found.moves else None
    s = zstack.read_stack(movie, plan.layout, plan.stack, plan.region, plan.frames_in_line, shifts, found.elsewhere, found.dark, step=waiting("read"))
    np.savez(folder / "images.npz", images=s.images, z_um=s.z_um, size_um=s.size_um, left_out=s.left_out,
             shifts=s.shifts if s.shifts is not None else np.zeros((len(s.images), 2)))
    return found


def _view(plan: Plan, folder: Path, step) -> None:
    with np.load(folder / "images.npz") as f:
        images, size = f["images"], tuple(f["size_um"])
    (folder / "sharp.npz").unlink(missing_ok=True)
    if plan.sharpened:
        images, rounds = sharpen.sharpen(images, size, plan.psf_um, step=step)
        np.savez(folder / "sharp.npz", images=images, rounds=rounds)
    scene = render.make_scene(images, size)
    np.savez(folder / "scene.npz", cube_um=scene.cube_um, extent_um=scene.extent_um, points=scene.points, values=scene.values)


def _ask_network(plan: Plan, folder: Path, step) -> None:
    network = spines.Network(plan.network)
    with np.load(folder / "images.npz") as f:
        plain, size = f["images"], tuple(f["size_um"])
    um = tuple(to or own for to, own in zip(reversed(plan.network_um), size[1:]))
    images = None
    if plan.sharp_network and plan.sharpened:
        with np.load(folder / "sharp.npz") as f:
            images, _ = spines.resampled(f["images"], size, um)
    plain, size = spines.resampled(plain, size, um)
    images = plain if images is None else images
    out = [np.empty(images.shape, np.uint8) for _ in range(2)]
    for k, planes in enumerate(network.planes(images, size[0], step)):
        for a, p in zip(out, planes):
            a[k] = p
    np.savez(folder / "network.npz", images=images, plain=plain, size_um=size, dendrite=out[0], spine=out[1])


def _find(plan: Plan, folder: Path, step) -> dict:
    with np.load(folder / "network.npz") as f:
        images, size, dendrite, spine = f["plain"], tuple(f["size_um"]), f["dendrite"], f["spine"]
    with np.load(folder / "images.npz") as f:
        z_um = f["z_um"]
    found = spines.find(dendrite, spine, images, size, z_um, plan.settings, step)
    with np.load(folder / "scene.npz") as f:
        cube = float(f["cube_um"])
    parts = {}
    for name, labels in (("dendrites", found.dendrite_labels), ("spines", found.spine_labels)):
        for what, a in zip(("points", "directions", "numbers"), render.surface(labels, size, cube)):
            parts[f"{name}_{what}"] = a
    np.savez(folder / "surfaces.npz", **parts)
    np.savez(folder / "labels.npz", dendrites=found.dendrite_labels.astype(np.uint16), spines=found.spine_labels.astype(np.uint16))
    return {"dendrites": found.dendrites, "spines": found.spines, "left_out": found.left_out}


# ---------------------------------------------------------------------- in the program
class Reconstruction:
    """start() returns at once; poll() in a timer brings the news. Never blocks."""

    def __init__(self, waits=lambda: False):
        self.waits = waits
        self.state, self.error = "idle", ""  # idle | working | waits
        self.step, self.part = "", 0.0
        self.result: dict | None = None  # of `find`
        self.plan: Plan | None = None  # of what is in the folder
        self.scene_number = 0  # goes up when there is another scene to load
        self._has: set = set()
        self._folder = self._process = self._say = None
        self._hold = None

    @property
    def folder(self) -> Path | None:
        return self._folder

    def has(self, step: str) -> bool:
        return step in self._has

    def start(self, plan: Plan, find: bool) -> None:
        """find: also dendrites and spines. What is there already is not calculated again."""
        self.stop()
        if self._folder is None:
            self._folder = Path(tempfile.mkdtemp(prefix="pyris_3d_"))
        if not plan.same_images(self.plan):
            self._has.clear()
        elif self.plan.found is not None:
            plan = replace(plan, found=self.plan.found)  # with it the images were read
        if not plan.same_view(self.plan):
            self._has.discard("view")
        if not plan.same_network(self.plan):
            self._has.discard("network")
        steps = tuple(k for k in STEPS[:4 if find else 2] if k == "find" or k not in self._has)
        self._has.discard("find")
        self.result, self.error, self.plan = None, "", plan
        self.scene_number += "view" not in steps
        if not steps:
            return
        ctx = mp.get_context("spawn")
        self._say, self._hold = ctx.Queue(), ctx.Event()
        if self.waits():
            self._hold.set()
        self.state, self.step, self.part = "working", steps[0], 0.0
        self._process = ctx.Process(target=_work, args=(plan, steps, str(self._folder), self._say, self._hold), name="3D reconstruction", daemon=True)
        self._process.start()

    def poll(self) -> None:
        if self._process is None:
            return
        self._hold.set() if self.waits() else self._hold.clear()
        gone = not self._process.is_alive()  # asked first: then nothing more can come
        while True:
            try:
                kind, step, what = self._say.get(timeout=0.2) if gone else self._say.get_nowait()
            except queue.Empty:
                break
            if kind in ("step", "waits"):
                self.state = "working" if kind == "step" else "waits"
                if step != self.step and self.step == "network":
                    self._has.add("network")
                self.step, self.part = step, what
            elif kind == "ready":
                self._has.add(step)
                self.result = what if step == "find" else self.result
                self.plan = replace(self.plan, found=what) if step == "read" else self.plan
                self.scene_number += step != "read"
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
        if self._folder is not None:
            shutil.rmtree(self._folder, ignore_errors=True)
            self._folder = None
        self._has.clear()
        self.plan = self.result = None

    shutdown = close


def load_scene(folder: Path, surfaces: bool) -> render.Scene:
    with np.load(folder / "scene.npz") as f:
        scene = render.Scene(float(f["cube_um"]), f["extent_um"], f["points"], f["values"])
    if surfaces:
        with np.load(folder / "surfaces.npz") as f:
            scene.surfaces = {k: tuple(f[f"{k}_{what}"] for what in ("points", "directions", "numbers")) for k in render.SURFACES}
    return scene


def save(folder: Path, to: Path, plan: Plan, result: dict | None) -> Path:
    """Writes stack.tif, stack_sharpened.tif if there is one, and if spines were looked for: the stack at the pixel size of the network, masks as DeepD3 needs them for more
    training, the numbers of the spines, and the tables. Gives the folder, a new one each time."""
    for k in range(1, 1000):
        out = to if k == 1 else to.with_name(f"{to.name}_{k}")
        try:
            out.mkdir(parents=True)
            break
        except FileExistsError:
            continue
    with np.load(folder / "images.npz") as f:
        spines.save_tif(out / "stack.tif", f["images"].astype(np.float32), f["size_um"])
        z_um, size = [round(float(v), 3) for v in f["z_um"]], f["size_um"]
        shifts = [[round(float(v * d), 3) for v, d in zip(by, size[1:])] for by in f["shifts"]]
    rounds = None
    if plan.sharpened:
        with np.load(folder / "sharp.npz") as f:
            spines.save_tif(out / "stack_sharpened.tif", f["images"].astype(np.float32), size)
            rounds = int(f["rounds"])
    about = {"made_by": "pyRIS, experimental 3D reconstruction", "recording": Path(plan.movie).name, "z_um": z_um, "moved_y_x_um": shifts, "sharpened_rounds": rounds, **asdict(plan)}
    about["movie"], about["network"] = Path(plan.movie).name, Path(plan.network).name
    about.pop("records")
    about["check"] = {k: v for k, v in (about.pop("found") or {}).items() if k != "shifts"}  # these are in moved_y_x_um
    if result is not None:
        with np.load(folder / "network.npz") as f, np.load(folder / "labels.npz") as g:
            size, numbers, dendrites = f["size_um"], g["spines"], g["dendrites"]
            spines.save_tif(out / "training_stack.tif", f["images"].astype(np.float32), size)
        spines.save_tif(out / "training_dendrites.tif", (dendrites > 0).astype(np.uint8) * 255, size)
        spines.save_tif(out / "training_spines.tif", (numbers > 0).astype(np.uint8) * 255, size)
        spines.save_tif(out / "spine_numbers.tif", numbers, size)
        about["left_out"] = result["left_out"]
        spines.save_tables(out, spines.Found(result["dendrites"], result["spines"]), about)
    else:
        spines.save_tables(out, spines.Found(), about)
    return out
