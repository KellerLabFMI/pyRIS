"""Dendrites that a person has chosen in the 3D window, kept for the training of a network that follows a dendrite through crossings. In the folder that
all setups share, beside the answers of the Quests:

  <folder>/dendrites/<setup>/<stack>.npz             images [depth, line, pixel], size_um and z_um: the mean image of each depth, lined up
  <folder>/dendrites/<setup>/<stack>.<person>.json   the lines of this person, all of them each time. Saved again, they are replaced

Of each line: `way` (z, y, x in µm from the corner of the images) and its `points`; how it was begun (`begun`: "whole" by one click, "along" by drawing;
`begun_at`: y, x); `proposed`, the way that pyRIS found from that alone; and `corrected`, whether a person has changed it afterwards. A line that nobody has
changed was at least looked at: its owner went on with it.

If the shared folder cannot be used, the files wait on this computer and go there the next time.
"""

from __future__ import annotations

import hashlib
import io
import json
import queue
import re
import threading
import time
import zipfile
from pathlib import Path

import numpy as np

from .. import helpers
from ..quests import sources
from ..formats import stem_of
from ..quests.files import person_name
from ..savefile import write_bytes

FOLDER = "dendrites"
WAITS_S = 0.2  # until it is looked again whether something is still recorded


def lines_of(ways: dict, begun: dict) -> list[dict]:
    """ways: {points of a dendrite: its way}; begun: {points: (how, places, points at first, way at first)}, as the 3D window has them."""
    out = []
    for points, way in ways.items():
        how, places, at_first, proposed = begun[points]
        out.append({"way": np.round(way, 3).tolist(), "points": np.round(points, 3).tolist(), "begun": how, "begun_at": np.round(places, 3).tolist(),
                    "proposed": np.round(proposed, 3).tolist(), "corrected": points != at_first})
    return out


def name_of(plan) -> str:
    """The same for the same images: another region, or depths that were lined up otherwise, are other ones."""
    others = hashlib.sha256(repr((plan.layer, plan.region, plan.frames_in_line, plan.depths_in_line, plan.even_shift, plan.samples)).encode()).hexdigest()[:8]
    movie = re.sub(r"[^\w-]+", "-", stem_of(plan.movie))[:80]  # not inside the f-string: the trainings run with Python 3.11
    return f"{movie}__{plan.stack:03d}-{others}"


class Keeper:
    """Writes in a thread, never while something is recorded: not even half of a stack."""

    def __init__(self, rests=helpers.recording, say=lambda text, level="INFO": None, folder=None, kept=None):
        """rests: this computer has something more important to do. folder: that all setups share; None: the one that is entered. kept: where files wait."""
        self.rests, self.say, self.folder, self.kept = rests, say, folder, Path(kept or sources.KEPT)
        self._tasks: queue.Queue = queue.Queue()
        self._over = False
        self._thread: threading.Thread | None = None

    def add(self, setup: str, person: str, plan, folder, lines: list[dict]) -> None:
        """folder: of the job that has read the images. They are taken into memory at once in the thread, because it does not stay. Returns at once."""
        self._tasks.put((sources._name(setup), person_name(person), name_of(plan), Path(folder) / "images.npz", lines))
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="keep dendrites", daemon=True)
            self._thread.start()

    @property
    def busy(self) -> bool:
        return self._tasks.unfinished_tasks > 0

    def close(self) -> None:
        """What is not written yet is given up: a program that ends does not wait for a server."""
        self._over = True

    def _run(self) -> None:
        while not self._over:
            task = self._tasks.get()
            try:
                self._write(*task)
            except InterruptedError:
                pass
            except Exception as error:  # a broken file among them: the next ones are written all the same
                self.say(f"The lines of the chosen dendrites could not be kept for training: {error}", "WARN")
            self._tasks.task_done()

    def _rest(self) -> None:
        while self.rests() and not self._over:
            time.sleep(WAITS_S)
        if self._over:
            raise InterruptedError

    def _write(self, setup, person, name, images, lines) -> None:
        with np.load(images) as f:
            stack = {key: f[key] for key in ("images", "size_um", "z_um")}
        shared = self.folder or sources.shared_folder()[0]
        told = json.dumps({"by": person, "at": time.strftime("%Y-%m-%d %H:%M:%S"), "lines": lines}).encode()
        for top in filter(None, (shared, self.kept)):
            to = Path(top) / FOLDER / setup
            try:
                self._rest()
                if not (to / f"{name}.npz").exists():
                    write_bytes(to / f"{name}.npz", self._pack(stack))
                self._rest()
                write_bytes(to / f"{name}.{person}.json", told)
                break
            except InterruptedError:
                raise
            except OSError:
                if top == self.kept:
                    raise
        else:
            raise OSError("no folder is entered")
        if top != self.kept:
            self._hand_in(Path(top))

    def _pack(self, stack: dict) -> bytes:
        """As np.savez_compressed, but it can stop between two depths; whole numbers, of which `scale` make one of the image."""
        images = stack["images"]
        scale = 60000 / max(1.0, float(images.max()))
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
            with z.open("images.npy", "w", force_zip64=True) as f:
                np.lib.format.write_array_header_1_0(f, {"descr": "<u2", "fortran_order": False, "shape": images.shape})
                for depth in images:
                    self._rest()
                    f.write(np.clip(np.rint(depth * scale), 0, 65535).astype("<u2").tobytes())
            for key, value in (("size_um", stack["size_um"]), ("z_um", stack["z_um"]), ("scale", np.float64(scale))):
                with z.open(f"{key}.npy", "w") as f:
                    np.lib.format.write_array(f, np.asanyarray(value))
        return out.getvalue()

    def _hand_in(self, shared: Path) -> None:
        """What had to wait on this computer. Images first, so that no line is there without them."""
        waiting = [f for end in (".npz", ".json") for f in sorted((self.kept / FOLDER).glob(f"*/*{end}"))]
        for file in waiting:
            self._rest()
            to = shared / FOLDER / file.parent.name / file.name
            if not to.exists() or file.suffix == ".json" and to.stat().st_mtime < file.stat().st_mtime:
                write_bytes(to, file.read_bytes())
        for file in waiting:
            file.unlink()


def read(folder):
    """For a training: (images [depth, line, pixel], size_um, lines, person) of all that were kept."""
    for file in sorted((Path(folder) / FOLDER).glob("*/*.json")):
        name, _, person = file.stem.rpartition(".")
        with np.load(file.with_name(f"{name}.npz")) as f:
            yield f["images"] / f["scale"], tuple(f["size_um"]), json.loads(file.read_text(encoding="utf-8"))["lines"], person
