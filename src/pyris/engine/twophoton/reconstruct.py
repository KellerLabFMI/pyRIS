"""The 3D reconstruction of a z series as a job of its own (data viewer, experimental).

Everything is calculated in a process at low priority. It is ended as soon as `waits()` is true: while anything is recorded, raw data come first, and
some of its steps take seconds and gigabytes. Afterwards it goes on with the step that it was at. What is finished is kept in a temporary folder, so that
other thresholds do not need the network again:

  read     one image per depth, corrected by what the check of the z series has found (stackcheck.py)
  view     these, sharpened with the PSF if it is given or can be guessed from them, without the background, and the volume for the view. If this takes
           long, the plain images are shown before ("shown")
  network  the two probabilities of every voxel
  find     dendrites, spines and their measures, and the surfaces for the view; with a second look at each mark if it comes with the network

Chosen dendrites alone (Plan.ways) are cut out of what another job has read: a second one, with a folder of its own, that needs no recording.

Recordings are only read. save() copies the results to a folder that the user sees.
"""

from __future__ import annotations

import multiprocessing as mp
import os
import queue
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

import numpy as np

from .. import helpers
from . import dendrite, psf_guess, render, secondlook, sharpen, solid, spines, stackcheck, stacklook, zstack
from .sideviews import background

THREADS = max(1, min(4, (os.cpu_count() or 2) // 2))  # that take the background away
EDGE = 2.0  # µm at the edge of what was recorded in which nothing is looked for: to a network, the edge itself looks like a dendrite
MARGIN = 6.0  # µm around chosen dendrites that are sharpened with them: the light of what is there reaches into them
STEPS = ("read", "view", "network", "find")
SCENES = {"scene": 1.0, "scene_short": render.Z_DRAWN}  # files: how z is drawn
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
    samples: int = 0  # frames of each depth that are read; 0: all of them
    threads: int = 1  # that read and follow the frames
    scene: bool = True  # False: `view` only sharpens (deconvolve.py)
    guess_psf: bool = False  # there is none: it is guessed from the images (psf_guess.py)
    flat: bool = False  # shown without the background
    ways: tuple = ()  # of the chosen dendrites, each some z, y, x in µm from the corner of the images: only what is around them
    around_um: float = 3.0
    source: str = ""  # with ways: folder of the job that has read the images

    @property
    def images(self) -> tuple:
        """All that decides which images they are."""
        return (self.movie, self.layout, self.layer, self.stack, self.region, self.frames_in_line, self.depths_in_line, self.even_shift, self.samples,
                self.ways, self.around_um, self.source)

    def same_images(self, other) -> bool:
        return other is not None and self.images == other.images

    @property
    def sharpened(self) -> bool:
        return self.guess_psf or max(self.psf_um) > 0

    def same_view(self, other) -> bool:
        return self.same_images(other) and (self.psf_um, self.guess_psf, self.flat) == (other.psf_um, other.guess_psf, other.flat)

    def same_network(self, other) -> bool:
        def seen(plan):
            return plan.network, plan.network_um, (plan.psf_um, plan.guess_psf) if plan.sharp_network and plan.sharpened else None
        return self.same_images(other) and seen(self) == seen(other)


def replace_settings(plan: Plan, **changed) -> Plan:
    return replace(plan, settings=replace(plan.settings, **changed))


# ---------------------------------------------------------------------- in the process
def _work(plan: Plan, steps: tuple, folder: str, say) -> None:
    from ..compression import _set_low_priority
    from ..helpers import _end_with_program
    _set_low_priority()
    threading.Thread(target=_end_with_program, daemon=True).start()
    folder = Path(folder)

    def part(name):
        return lambda done, of: say.put(("step", name, done / max(1, of)))
    try:
        if "read" in steps:
            say.put(("ready", "read", _cut_out(plan, folder) if plan.ways else _read(plan, folder, part)))
        if "view" in steps:
            if plan.scene and not plan.ways and plan.sharpened and not (folder / "scene.npz").exists():
                with np.load(folder / "images.npz") as f:
                    _scenes(f["images"], f["size_um"], folder)
                say.put(("ready", "shown", None))
            say.put(("ready", "view", _view(plan, folder, part("view"))))
        if "network" in steps:
            _ask_network(plan, folder, part("network"))
            say.put(("ready", "network", None))
        if "find" in steps:
            say.put(("ready", "find", _find(plan, folder, part("find"))))
        say.put(("done", "", None))
    except (Exception, MemoryError) as error:  # said in the window, never more
        say.put(("failed", "", "There is not enough memory. Choose a region." if isinstance(error, MemoryError) else str(error) or repr(error)))


def _read(plan: Plan, folder: Path, part) -> stackcheck.Found:
    from ..playback import open_movie
    movie = open_movie(plan.movie, plan.layer, plan.records or None)
    x0, y0, x1, y1 = plan.region or (0, 0, movie.width, movie.height)
    sharpen.room_for(2 * 4 * len(plan.layout.z_um) * (y1 - y0) * (x1 - x0))
    found = plan.found or stacklook.look([movie], plan.layout, plan.stack, part("check"))
    shifts = (found.shifts if plan.even_shift else found.without_even()) if plan.depths_in_line and found.moves else None
    s = zstack.read_stack(movie, plan.layout, plan.stack, plan.region, plan.frames_in_line, shifts, found.elsewhere, found.dark, step=part("read"), samples=plan.samples, threads=plan.threads)
    np.savez(folder / "images.npz", images=s.images, z_um=s.z_um, size_um=s.size_um, left_out=s.left_out,
             shifts=s.shifts if s.shifts is not None else np.zeros((len(s.images), 2)), corner_um=(0.0, 0.0, 0.0), edges=s.edges)
    for name in ("sharp", *SCENES):
        (folder / f"{name}.npz").unlink(missing_ok=True)
    return found


def _cut_out(plan: Plan, folder: Path) -> stackcheck.Found | None:
    with np.load(Path(plan.source) / "images.npz") as f:
        images, size = f["images"], f["size_um"]
        box = dendrite.box_around(plan.ways, plan.around_um, images.shape, size)
        np.savez(folder / "images.npz", images=images[box], z_um=f["z_um"][box[0]], size_um=size, left_out=f["left_out"], shifts=f["shifts"][box[0]],
                 corner_um=[b.start * d for b, d in zip(box, size)], edges=f["edges"] - np.repeat([b.start for b in box[1:]], 2))
    (folder / "sharp.npz").unlink(missing_ok=True)
    return plan.found


def _mask(plan: Plan, folder: Path, shape, size) -> np.ndarray:
    """What belongs to the dendrites that were chosen. shape, size: these voxels fill the images of this folder."""
    with np.load(folder / "images.npz") as f:
        return dendrite.near([np.subtract(way, f["corner_um"]) for way in plan.ways], plan.around_um, shape, size)


def _recorded(folder: Path, shape, size) -> np.ndarray:
    """[depth, line, pixel]: what was recorded, without its edge. Each depth was moved by an amount of its own, and nothing is known of what came in from
    outside. shape, size: these voxels fill the images of this folder."""
    with np.load(folder / "images.npz") as f:
        shifts, edges, um = f["shifts"], f["edges"], f["size_um"]
    inside = []
    for a in (0, 1):
        at = (np.arange(shape[a + 1]) + 0.5) * size[a + 1]
        first, last = ((edges[2 * a + k] + shifts[:, a, None]) * um[a + 1] for k in (0, 1))
        inside.append((at > first + EDGE) & (at < last - EDGE))
    return inside[0][:, :, None] & inside[1][:, None, :]


def _asked(plan: Plan) -> list:
    """Of the sharpening, as it is kept beside its images."""
    return [*plan.psf_um, float(plan.guess_psf)]


def _sharp_there(plan: Plan, folder: Path) -> bool:
    """Sharpened like this already: only the background was changed, or everything was before the dendrites were chosen."""
    if not (folder / "sharp.npz").exists():
        return False
    with np.load(folder / "sharp.npz") as f:
        return list(f["asked"]) == _asked(plan)


def _view(plan: Plan, folder: Path, step) -> dict:
    """What it was sharpened with: psf_um, rounds, why (not with a guessed PSF)."""
    with np.load(folder / "images.npz") as f:
        images, size, corner = f["images"], tuple(f["size_um"]), f["corner_um"] if plan.ways else None
    whole, inner, wide = images, ..., ...
    if plan.ways:  # with some of what is around them
        with np.load(Path(plan.source) / "images.npz") as f:
            whole = f["images"]
        wide = dendrite.box_around(plan.ways, plan.around_um + MARGIN, whole.shape, size)
        starts = [int(round(c / d)) - b.start for c, d, b in zip(corner, size, wide)]
        images, inner = whole[wide], tuple(slice(k, k + n) for k, n in zip(starts, images.shape))
    psf_um, rounds, why = plan.psf_um, 0, ""
    there = Path(plan.source) if plan.ways else folder  # chosen dendrites: their own file has nothing of what is around them
    if not plan.sharpened:
        (folder / "sharp.npz").unlink(missing_ok=True)
    elif _sharp_there(plan, there):
        with np.load(there / "sharp.npz") as f:
            images, psf_um, rounds, why = f["images"], f["psf_um"], int(f["rounds"]), str(f["why"])
        images = images[wide]
    else:
        if plan.guess_psf:
            guess = psf_guess.guess(whole, size, lambda done, of: step(done, 2 * of))
            psf_um, why = guess.fwhm_um, guess.why
            if guess and not any(sharpen.axes(size, psf_um)):
                why = "the pixels and the steps in z are too large for it"
        if not why:
            images, rounds = sharpen.sharpen(images, size, psf_um, step=(lambda done, of: step(of + done, 2 * of)) if plan.guess_psf else step,
                                             at_most=sharpen.MOST_GUESSED if plan.guess_psf else sharpen.MOST)
    if plan.sharpened and not _sharp_there(plan, folder):
        np.savez(folder / "sharp_new.npz", images=images[inner], rounds=rounds, psf_um=psf_um, why=why, asked=_asked(plan))
        os.replace(folder / "sharp_new.npz", folder / "sharp.npz")  # this process can be ended at any time
    if plan.scene:
        limits = None
        if plan.flat:
            images = _flat(images, size)
            limits = 0.0, max(1e-6, float(np.percentile(images, 99.95)))
        np.save(folder / "flat.npy", solid.flat_picture(images[inner], size))  # chosen dendrites: with what is around them
        if plan.ways:
            images = images[inner]
            images = np.maximum(0, images - (0 if plan.flat else np.percentile(images, 1))) * _mask(plan, folder, images.shape, size)
            limits = 0.0, float(np.percentile(images[images > 0], 99.9)) if images.any() else 1.0
        _scenes(images, size, folder, limits)
    return {"psf_um": tuple(float(v) for v in psf_um), "rounds": rounds, "why": why}


def _flat(images: np.ndarray, size) -> np.ndarray:
    with ThreadPoolExecutor(THREADS) as pool:
        return np.concatenate(list(pool.map(lambda k: np.maximum(0, images[k:k + 1] - background(images[k:k + 1], size[1:])), range(len(images)))))


def _scenes(images: np.ndarray, size, folder: Path, limits=None) -> None:
    for name, z_drawn in SCENES.items():
        scene = render.make_scene(images, size, z_drawn, limits=limits)
        np.savez(folder / f"{name}.npz", cube_um=scene.cube_um, extent_um=scene.extent_um, points=scene.points, values=scene.values, z_drawn=z_drawn)


def _ask_network(plan: Plan, folder: Path, step) -> None:
    network = spines.Network(plan.network)
    second = secondlook.of(network) is not None
    (folder / "again.npz").unlink(missing_ok=True)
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
    np.savez(folder / "network.npz", images=images, plain=plain, size_um=size, dendrite=out[0], spine=out[1], second=second)


def _find(plan: Plan, folder: Path, step) -> dict:
    again = None
    with np.load(folder / "network.npz") as f:
        images, size, dendrites, spine = f["plain"], tuple(f["size_um"]), f["dendrite"], f["spine"]
        if f["second"]:
            network = spines.Network(plan.network)
            again = secondlook.Again(network, secondlook.of(network), f["images"] if plan.sharp_network and plan.sharpened else images, size, folder / "again.npz")
    with np.load(folder / "images.npz") as f:
        z_um, corner = f["z_um"], f["corner_um"]
    mask = _recorded(folder, images.shape, size)
    if plan.ways:
        mask = _mask(plan, folder, images.shape, size) * mask
    dendrites, spine = ((a * mask).astype(np.uint8) for a in (dendrites, spine))
    found = spines.find(dendrites, spine, images, size, z_um, plan.settings, step, again)
    if again:
        again.save()
    for scene, z_drawn in SCENES.items():
        with np.load(folder / f"{scene}.npz") as f:
            cube = float(f["cube_um"])
        parts = {}
        for name, labels in (("dendrites", found.dendrite_labels), ("spines", found.spine_labels)):
            for what, a in zip(("points", "directions", "numbers"), render.surface(labels, render.drawn(size, z_drawn), cube)):
                parts[f"{name}_{what}"] = a
        np.savez(folder / f"{scene}_surfaces.npz", **parts)
    if plan.scene:
        s = solid.make(found.dendrite_labels, found.spine_labels, size, np.load(folder / "flat.npy"), THREADS)
        np.savez(folder / "solid.npz", extent_um=s.extent_um, balls=s.balls, numbers=s.numbers)
    np.savez(folder / "labels.npz", dendrites=found.dendrite_labels.astype(np.uint16), spines=found.spine_labels.astype(np.uint16))
    for s in found.spines:  # from the corner of the region, also if this is only a part of it
        s.y_um, s.x_um = s.y_um + float(corner[1]), s.x_um + float(corner[2])
    return {"dendrites": found.dendrites, "spines": found.spines, "left_out": found.left_out, "answers": again.look.answers if again else 0}


# ---------------------------------------------------------------------- in the program
def _delete(folder: Path, reader: threading.Thread | None = None) -> None:
    """Windows refuses it while something still has a file open: a process that was just ended, or a virus scanner. Then it is tried again, without waiting for it."""
    def again():
        if reader is not None:
            reader.join()
        for _ in range(20):
            time.sleep(0.5)
            shutil.rmtree(folder, ignore_errors=True)
            if not folder.exists():
                return
    if reader is None or not reader.is_alive():
        shutil.rmtree(folder, ignore_errors=True)
    if folder.exists():
        threading.Thread(target=again, name="delete the files of a 3D view", daemon=True).start()


class Reconstruction:
    """start() returns at once; poll() in a timer brings the news. Never blocks."""

    def __init__(self, waits=lambda: False):
        self.waits = waits
        self.state, self.error = "idle", ""  # idle | working | waits
        self.step, self.part = "", 0.0
        self.result: dict | None = None  # of `find`
        self.sharp: dict = {}  # of `view`
        self.plan: Plan | None = None  # of what is in the folder
        self.scene_number = 0  # goes up when there is another scene to load
        self._has: set = set()
        self._folder = self._process = self._say = None
        self._wanted: tuple = ()  # steps

    @property
    def folder(self) -> Path | None:
        return self._folder

    def has(self, step: str) -> bool:
        """One of STEPS, or `shown`: there is something to see, perhaps not sharpened yet."""
        return step in self._has

    def start(self, plan: Plan, find: bool) -> None:
        """find: also dendrites and spines. What is there already is not calculated again."""
        self.stop()
        if self._folder is None:
            self._folder = Path(helpers.scratch("3d"))
        if not plan.same_images(self.plan):
            self._has.clear()
        elif self.plan.found is not None:
            plan = replace(plan, found=self.plan.found)  # with it the images were read
        if not plan.same_view(self.plan):
            self._has.discard("view")
        if not plan.same_network(self.plan):
            self._has.discard("network")
        if not (find and "network" in self._has and plan.settings == self.plan.settings):  # what was found does not depend on how the images are shown
            self._has.discard("find")
            self.result = None
        self._wanted = STEPS[:4 if find else 2]
        self.error, self.plan = "", plan
        self.scene_number += "shown" in self._has
        self._go_on()

    def _go_on(self) -> None:
        steps = tuple(k for k in self._wanted if k not in self._has)
        if not steps:
            return
        self.state, self.step, self.part = "waits" if self.waits() else "working", steps[0], 0.0
        if self.state == "waits":
            return
        ctx = mp.get_context("spawn")
        self._say = ctx.Queue()
        self._process = ctx.Process(target=_work, args=(self.plan, steps, str(self._folder), self._say), name="3D reconstruction", daemon=True)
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
                self._has.update((step, "shown") if step == "view" else (step,))
                if step == "shown":
                    self.step, self.part = "view", 0.0
                self.sharp = what if step == "view" else self.sharp
                self.result = what if step == "find" else self.result
                self.plan = replace(self.plan, found=what) if step == "read" else self.plan
                self.scene_number += step in ("shown", "view", "find")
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

    def close(self, reader: threading.Thread | None = None) -> None:
        """reader: a thread that may still read the folder, which is deleted after it."""
        self.stop()
        if self._folder is not None:
            _delete(self._folder, reader)
            self._folder = None
        self._has.clear()
        self.plan = self.result = None

    shutdown = close


def load_scene(folder: Path, surfaces: bool) -> render.Scene:
    """With the one without the spread in z beside it."""
    def one(name):
        with np.load(folder / f"{name}.npz") as f:
            scene = render.Scene(float(f["cube_um"]), f["extent_um"], f["points"], f["values"], z_drawn=float(f["z_drawn"]))
        if surfaces:
            with np.load(folder / f"{name}_surfaces.npz") as f:
                scene.surfaces = {k: tuple(f[f"{k}_{what}"] for what in ("points", "directions", "numbers")) for k in render.SURFACES}
        return scene
    scene, scene.short = (one(name) for name in SCENES)
    scene.folder = scene.short.folder = folder
    if surfaces:
        with np.load(folder / "solid.npz") as f:
            scene.solid = scene.short.solid = solid.Solid(f["extent_um"], f["balls"], f["numbers"], np.load(folder / "flat.npy"))
    return scene


def save(folder: Path, to: Path, plan: Plan, result: dict | None, waits=lambda: False) -> Path:
    """Writes stack.tif, stack_sharpened.tif if there is one, and if spines were looked for: the stack at the pixel size of the network, masks as DeepD3 needs them for more
    training, the numbers of the spines, and the tables. Gives the folder, a new one each time. Nothing is written while `waits()` is true."""
    def wait():
        while waits():
            time.sleep(0.1)

    def save_tif(*what):
        spines.save_tif(*what, wait)
    for k in range(1, 1000):
        out = to if k == 1 else to.with_name(f"{to.name}_{k}")
        try:
            out.mkdir(parents=True)
            break
        except FileExistsError:
            continue
    with np.load(folder / "images.npz") as f:
        save_tif(out / "stack.tif", f["images"].astype(np.float32), f["size_um"])
        z_um, size = [round(float(v), 3) for v in f["z_um"]], f["size_um"]
        shifts = [[round(float(v * d), 3) for v, d in zip(by, size[1:])] for by in f["shifts"]]
    rounds = None
    if plan.sharpened:
        with np.load(folder / "sharp.npz") as f:
            save_tif(out / "stack_sharpened.tif", f["images"].astype(np.float32), size)
            rounds = int(f["rounds"])
    about = {"made_by": "pyRIS, experimental 3D reconstruction", "recording": Path(plan.movie).name, "z_um": z_um, "moved_y_x_um": shifts, "sharpened_rounds": rounds, **asdict(plan)}
    about["movie"], about["network"] = Path(plan.movie).name, Path(plan.network).name
    about.pop("records")
    about.pop("source")
    about["check"] = {k: v for k, v in (about.pop("found") or {}).items() if k != "shifts"}  # these are in moved_y_x_um
    if result is not None:
        with np.load(folder / "network.npz") as f, np.load(folder / "labels.npz") as g:
            size, numbers, dendrites = f["size_um"], g["spines"], g["dendrites"]
            save_tif(out / "training_stack.tif", f["images"].astype(np.float32), size)
        save_tif(out / "training_dendrites.tif", (dendrites > 0).astype(np.uint8) * 255, size)
        save_tif(out / "training_spines.tif", (numbers > 0).astype(np.uint8) * 255, size)
        save_tif(out / "spine_numbers.tif", numbers, size)
        about["left_out"], about["second_look_answers"] = result["left_out"], result["answers"]
        spines.save_tables(out, spines.Found(result["dendrites"], result["spines"]), about)
    else:
        spines.save_tables(out, spines.Found(), about)
    return out
