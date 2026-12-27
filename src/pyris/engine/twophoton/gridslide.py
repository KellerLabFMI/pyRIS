"""The images of a MEMS mirror put straight (distortion.py): measured on a slide with a grid, kept beside the rig file, used for the screen.

  take       a mean image of the live view that runs. The crossings are found, or an error says why not
  change     crossings can be put elsewhere, taken away and added by hand; each time the fit is made again
  keep       for the focus that the image was taken at. Several focuses together serve all between them

The files of a recording stay as they are scanned. The numbers go into their .ini, so that the data viewer and other programs can correct them.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import yaml

from ...drivers import is_simulated
from ..savefile import read_bytes, write_bytes, write_text
from . import lens, mems
from .devices import WORLD
from .distortion import Correction, Distortion, Measured, find_crossings, fit
from .scan import MEMS
from .stagejob import StageJob


def made_with(cfg: dict) -> dict:
    """What decides how the image is bent. After a change a measurement does not hold any more. The numbers of pixels and lines do not matter."""
    m = mems.known(cfg)
    out = {"mems_hz": round(mems.frequency(cfg), 2), **{k: float(m[k]) for k in ("fast_v", "slow_first_v", "slow_last_v", "fill")}}
    if lens.present(cfg):
        out["lens_curve"] = [[float(v) for v in p] for p in lens.curve(cfg)]
    return out


class GridSlide(StageJob):
    TITLE = "Measuring the distortion"

    def __init__(self, engine, folder: Path | None):
        super().__init__(engine)
        cfg = engine.cfg
        self.there = cfg["scan"]["mirrors"] == MEMS
        self.on = False  # the images on screen are corrected, and so are the places of the ROIs: engine.set_corrected
        self.saved: Distortion | None = None
        self.file = folder / f"distortion{'_simulated' if is_simulated(cfg, 'digitizer') else ''}.yaml" if folder and self.there else None
        self.number = 0  # of images taken
        self.unreadable = ""  # then it is not written over
        if self.file is not None and self.file.exists():
            try:
                self.saved = Distortion.from_dict(yaml.safe_load(read_bytes(self.file).decode("utf-8")))
            except Exception as error:
                self.unreadable = f"{self.file.name} cannot be read: {error}"
                engine._msg(f"The correction of the image distortion is off. {self.unreadable}", "ERROR")
        self.forget()

    def forget(self) -> None:
        """The image that was taken last, and what was found in it."""
        self.image = None  # [line, pixel], without the flyback
        self.points: list[dict] = []  # as from find_crossings, in pixels of the full field
        self.focus = 0.0
        self.now: Measured | None = None  # the fit of the points
        self.away = np.zeros(0)  # µm by which each of them is off
        self.used = np.zeros(0, bool)
        self.why = ""  # there is no fit
        self.kept = False

    # ---- use
    @property
    def outdated(self) -> bool:
        try:
            return self.saved is not None and self.saved.made_with != made_with(self.e.cfg)
        except ValueError:
            return True

    @property
    def usable(self) -> bool:
        return self.there and self.saved is not None and bool(self.saved.measured) and not self.outdated

    def focus_of(self, scan, layer: int) -> float:
        """µm: of a layer that is imaged now. 0 in a microscope without a focus lens."""
        focus = float(self.e.position().get("z_fine") or 0.0) if lens.present(self.e.cfg) else 0.0
        return focus + (scan.planes_um[min(layer, len(scan.planes_um) - 1)] if scan.planes_um else 0.0)

    def of(self, scan, layer: int) -> Correction | None:
        """For the images of this layer. None: there is no measurement that holds."""
        if not self.usable or scan is None or scan.zoom != 1:
            return None
        return self.saved.sized(scan.full, scan.flyback_lines).at(self.focus_of(scan, layer))

    def slide(self, there: bool) -> None:
        """Only simulated: the grid lies under the objective, or the tissue again."""
        self.e.world[WORLD.index("grid")] = float(there and self.there)

    # ---- measure
    def take(self, channel: int, frames: int, spacing_um: float) -> None:
        """Returns at once. When `busy` is empty again there is an image, with or without points, or an `error`."""
        e = self.e
        if not self.there:
            raise RuntimeError("Only for a MEMS mirror.")
        e._not_finding()
        e._not_calibrating()
        if e.state != "live" or e.job is None or e.job.get("stopped"):
            raise RuntimeError("Start the live view and bring the lines of the grid into focus first.")
        if tuple(e.job["scan"].roi) != (0, 0, *e.job["scan"].full):
            raise RuntimeError("The whole field is needed: choose Full frame on the Imaging page.")
        if e.on_the_way:
            raise RuntimeError("The focus still moves: wait until it has arrived.")
        self.forget()
        self._start("Taking the image of the grid", self._take, channel, frames, spacing_um)

    def _take(self, channel, frames, spacing_um) -> None:
        scan = self._job["scan"]
        focus = self.focus_of(scan, self.e.layer)
        image = self._grab_halves(max(2, frames))[:, channel, scan.flyback_lines:].mean(axis=0)
        if abs(self.focus_of(scan, self.e.layer) - focus) > 0.5:
            raise RuntimeError("the focus has moved meanwhile. Take the image again.")
        self.busy = "Looking for the grid"
        self.full, self.skip = scan.full, scan.flyback_lines
        self.focus, self.image = focus, image.astype(np.float32)
        self.find(spacing_um)
        self.number += 1

    def find(self, spacing_um: float) -> None:
        """The crossings anew, without what was changed by hand."""
        try:
            self.points = [{**p, "y": p["y"] + self.skip} for p in find_crossings(self.image)]
        except RuntimeError as error:
            self.points, self.now, self.why = [], None, str(error)
            return
        self.fit(spacing_um)

    def fit(self, spacing_um: float) -> None:
        self.kept = False
        try:
            self.now, self.away, self.used = fit(self.points, spacing_um, self.full, self.focus, self.skip)
            self.why = ""
        except ValueError as error:
            self.now, self.why = None, str(error)
            self.away, self.used = np.zeros(len(self.points)), np.ones(len(self.points), bool)

    # ---- by hand
    def put(self, k: int, x: float, y: float, spacing_um: float) -> None:
        self.points[k] = {**self.points[k], "x": float(x), "y": float(y), "hand": True}
        self.fit(spacing_um)

    def drop(self, k: int, spacing_um: float) -> None:
        del self.points[k]
        self.fit(spacing_um)

    def add(self, x: float, y: float, spacing_um: float) -> None:
        """A crossing that was not found. Its line and column are those that the fit expects there."""
        if self.now is None:
            raise RuntimeError("Too few crossings are known to say which one this is.")
        i, j = self._number(x, y)
        if any((p["i"], p["j"]) == (i, j) for p in self.points):
            raise RuntimeError("This crossing is there already: drag it to where it belongs.")
        self.points.append({"i": i, "j": j, "x": float(x), "y": float(y), "score": 0.0, "hand": True})
        self.fit(spacing_um)

    def _number(self, x: float, y: float) -> tuple[int, int]:
        """From the nearest crossings, as if the grid went on evenly beside them."""
        at = np.array([(p["x"], p["y"]) for p in self.points])
        grid = np.array([(p["i"], p["j"]) for p in self.points], float)
        near = np.argsort(np.hypot(*(at - [x, y]).T))[:8]
        m = np.column_stack([np.ones(len(near)), at[near]])
        c = np.linalg.lstsq(m, grid[near], rcond=None)[0]
        i, j = np.array([1, x, y]) @ c
        return round(float(i)), round(float(j))

    def preview(self) -> tuple[np.ndarray, Distortion] | None:
        """The image as the fit of now corrects it."""
        if self.now is None or self.image is None:
            return None
        d = Distortion(self.full, self.skip, [self.now])
        (w, h), n = self.full, self.skip
        return d.at(self.focus).image(self.image, (0, n, w, h - n))[0], d

    # ---- files
    def keep(self) -> None:
        """What was measured holds from now on, for this focus in place of an older one. Those that were made with other settings go."""
        if self.now is None:
            raise RuntimeError(self.why or "Nothing was measured yet.")
        with_ = made_with(self.e.cfg)
        base = self.saved if self.saved is not None and not self.outdated else Distortion(self.full, self.skip, [], with_)
        self._save(base.sized(self.full, self.skip).with_one(self.now, near_um=5.0))
        self.kept = True

    def delete(self, focus_um: float) -> None:
        if self.saved is not None:
            self._save(self.saved.without(focus_um))

    def _save(self, new: Distortion) -> None:
        """The file before stays beside it, with .old at the end."""
        if self.file is not None:
            if self.file.exists():
                write_bytes(self.file.with_name(self.file.name + ".old"), read_bytes(self.file))
            self.file.parent.mkdir(parents=True, exist_ok=True)
            write_text(self.file, yaml.safe_dump(new.to_dict(), sort_keys=False))
            self.unreadable = ""
        self.e.change_correction(lambda: setattr(self, "saved", new))

    def block(self) -> dict:
        """For the .ini of a recording. Empty: there is nothing that holds."""
        return self.saved.block() if self.usable else {}

    def _halt(self) -> None:
        """Nothing was moved from here."""
