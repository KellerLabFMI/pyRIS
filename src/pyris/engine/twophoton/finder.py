"""Finds the place of a saved reference image again, and from there every other place that was saved with it.

  calibrate   moves the stage a little in x and y and measures how the image moves with it
  measure     images at depths around the present one, compared with the reference: suggests a move in x, y and fine z
  move        makes the suggested move, then measures x and y once more: what is left is shown
  places      the other places of that file, counted from where its reference is now

The reference is that of a loaded file, or of any saved place of a mouse. What is suggested is always a change of the present
position of the stage. A measurement moves the saved places of a mouse only while it is not known where they are (after the mouse was
mounted again). Later it is a check and changes nothing; `here_it_is` moves them.

Nothing is moved by `measure` in the end: the stage returns to where it was. The mechanics of a stage have play, so
the last part of every move here comes from the same side.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..files import records_folder, records_of_day
from ..journal import commands
from .register import ANGLES, Comparer, Match, Picture, best_depth, move_for, turned
from .rois import load_rois
from .stage import Location, depth
from .stagejob import Cancelled, StageJob, pixel_um


@dataclass
class Suggestion:
    """The reference is `move` (µm) from where the stage was. All positions as the controller counts them."""
    move: dict
    target: dict
    error: dict  # difference between two halves of the images: what noise does to the result
    angle: float  # the tissue is turned by this many degrees
    score: float  # similarity, 1: the same image
    clear: bool  # one place, better than any other
    edge: str = ""  # "above" or "below": the best depth was the first or the last one
    depths: list = field(default_factory=list)  # [z, similarity]
    remaining: bool = False  # measured after a move: this is what is left
    places_moved: bool = False  # the saved places were moved with it

    @property
    def sure(self) -> bool:
        return self.clear and not self.edge


@dataclass
class Anchor:
    """Where the reference of a file is now: turns saved positions into present ones."""
    saved: dict
    now: dict
    angle: float  # degrees
    key: tuple  # mouse and day of the file; its other files share the positions

    def present(self, at: dict) -> dict:
        d = {a: float(at[a]) - self.saved[a] for a in ("x", "y", "z_fine", "z_coarse") if a in at and a in self.saved}
        x, y = turned(self.angle, None) @ [d.get("x", 0.0), d.get("y", 0.0)]
        d = {**d, **{a: v for a, v in (("x", x), ("y", y)) if a in d}}
        return {a: self.now[a] + v for a, v in d.items() if a in self.now}


def deeper(record: dict, by: float) -> dict:
    """What is recorded at a place (tour.py), with its z series moved by this."""
    return {**record, **{k: record[k] + by for k in ("start_um", "stop_um") if record.get(k) is not None}}


@commands(name="finder", but=("places", "to_go", "um_per_px"))
class Finder(StageJob):
    TITLE = "Finding the reference"

    def __init__(self, engine):
        super().__init__(engine)
        self.result: Suggestion | None = None
        self.anchor: Anchor | None = None
        self.file: dict | None = None  # of the reference: load_rois, with "path"
        self._others: list = []
        self._before: Suggestion | None = None  # the measurement before this one

    # ------------------------------------------------------------------ reference
    def set_file(self, path, found: dict) -> None:
        self.cancel()
        self.file = {**found, "path": Path(path)}
        self.result, self.error = None, ""
        if self.anchor is not None and (not self._key(found)[0] or self.anchor.key != self._key(found) or found.get("place") is not None):
            self.anchor = None  # another mouse or day, or nobody knows which mouse
        self._others = self._other_files()

    @staticmethod
    def _key(found) -> tuple:
        return found["stage"].get("mouse", ""), found["saved"][:10]

    def _reference_channels(self) -> list[int]:
        """Numbers of the channels with a reference image; a channel that was not recorded has none."""
        return [k for k, s in enumerate(self.e.channels) if self.file and self.file["images"].get(s)]

    @property
    def reference(self) -> Picture | None:
        """The recorded channels of the layer on screen."""
        f, channels = self.file, self._reference_channels()
        if not channels:
            return None
        stacks = [f["images"][self.e.channels[k]] for k in channels]
        layer = min(self.e.layer, len(stacks[0]) - 1)
        return Picture.of([s[layer] for s in stacks], f["roi"])

    @property
    def px_per_um(self):
        """How the image moves with the stage; None: to be measured first."""
        c = self.e.map.calibration
        if not c or abs(c.get("rotation", 0.0) - self.e.position().get("rotation", 0.0)) > 0.5:
            return None
        return np.array(c["px_per_um"], float)

    def um_per_px(self) -> list | None:
        m = self.px_per_um
        return None if m is None else pixel_um(m)

    # ------------------------------------------------------------------ places of the file
    def _other_files(self) -> list:
        """Other recordings of the same mouse and day, in the same folder or in records_folder. `kept` says which file: it has a reference image."""
        if self.file.get("place") is not None or not self._key(self.file)[0]:
            return []  # without a mouse ID they could be of any mouse
        path, out = self.file["path"], []
        found = set(records_of_day(records_folder(self.e.cfg), datetime.date.fromisoformat(self.file["saved"][:10]), "*_rois.json"))
        if not path.is_relative_to(records_folder(self.e.cfg)):  # from before, beside its recording
            found |= set(path.parent.glob("*_rois.json"))
        for p in sorted(found, key=lambda p: p.name):
            if p == path or len(out) >= 200:
                continue
            try:
                d = load_rois(p, images=False)
            except ValueError:
                continue
            if self._key(d) == self._key(self.file) and d["stage"].get("position"):
                out.append(Location(p.name.removesuffix("_rois.json"), d["stage"]["position"], d["saved"][:16], kept={"file": p}))
        return out

    def places(self) -> list[Location]:
        """Everything that was saved with the loaded file. Where it is now, once the reference was found; as saved before."""
        f = self.file
        if f is None or not f["stage"].get("position") or f.get("place") is not None:
            return []  # the places of a mouse are the saved locations themselves
        at = f["stage"]["position"]
        out = [Location(f["path"].name.removesuffix("_rois.json"), at, f["saved"][:16], kept={"file": f["path"]})]
        out += [Location(d["name"], d["at"], d.get("saved", ""), d.get("mouse", ""), None, d.get("record") or {}) for d in f["stage"].get("locations") or []]
        out += self._others
        m = f["stage"].get("px_per_um") or (None if self.px_per_um is None else self.px_per_um.tolist())
        if m is not None and "x" in at and "y" in at:
            middle = (np.array(f["full"], float) - 1) / 2
            for r in f["regions"]:
                x, y = move_for(np.array([r.x, r.y]) - middle, m)
                out.append(Location(f"ROI {r.name}", {**at, "x": at["x"] + float(x), "y": at["y"] + float(y)}, f["saved"][:16]))
        if self.anchor is None:
            return out
        return [Location(p.name, at, p.saved, p.mouse, None, deeper(p.record, depth(at) - depth(p.at)), p.kept)
                for p, at in ((p, self.anchor.present(p.at)) for p in out)]

    def to_go(self) -> dict:
        """From the present position to the place that was measured, in µm. It gets smaller while the stage moves there."""
        r, now = self.result, self.e.position()
        return {} if r is None or not r.clear else {a: v - now[a] for a, v in r.target.items() if a in now}

    def away(self) -> dict:
        """From the present position to the one that was saved with the reference, as the stage counts, in µm. z: fine + coarse."""
        f, now = self.file, self.e.position()
        at = (f or {}).get("stage", {}).get("position")
        if at and f.get("place") is not None:
            at = f["place"].at
        if not at or not now:
            return {}
        if self.anchor is not None and f.get("place") is None:
            at = self.anchor.present(at)
        return {**{a: float(at[a]) - now[a] for a in ("x", "y") if a in at and a in now}, "z_fine": depth(at) - depth(now)}

    def here_it_is(self) -> None:
        """The present location is that of the reference: found by eye, or by a measurement if the stage is where that found it."""
        r, left = self.result, self.to_go()
        measured = r is not None and r.sure and left and max(abs(v) for v in left.values()) < 2
        self._set_anchor(self.e.position(), r.angle if measured else None)

    def _set_anchor(self, now, angle) -> None:
        """angle None: not measured."""
        saved = (self.file or {}).get("stage", {}).get("position")
        if saved and now and self.file.get("place") is not None:  # of a mouse: all its places move with this one
            self.e.mouse.found(self.file["place"], now, angle)
            self.file["stage"]["position"] = dict(now)
            self.anchor = Anchor(dict(now), dict(now), 0.0, self._key(self.file))
            return
        angle = angle or 0.0
        if saved and now:
            self.anchor = Anchor(dict(saved), dict(now), float(angle), self._key(self.file))

    # ------------------------------------------------------------------ jobs
    def _begin(self, words, do, *args, moves: bool = True) -> None:
        self._possible(moves)
        e = self.e
        if not {"x", "y"} <= set(e.position()):
            raise RuntimeError("The stage has no x and y axis.")
        if e.state == "idle":
            e.start_live()
        elif e.job["scan"].zoom != 1:
            raise RuntimeError("Live view shows the small field for beads (PSF page). Stop it first.")
        self._start(words, do, *args)

    # ------------------------------------------------------------------ how the image moves with the stage
    def calibrate(self) -> None:
        self._begin("Measuring how the image moves with the stage", self._calibrate)

    def _calibrate(self) -> None:
        e = self.e
        by, turn = float(e.cfg["stage"]["calibration_um"]), e.position().get("rotation", 0.0)
        m = self._px_per_um((by, by), max(20, int(self._job["scan"].rate_hz / 2)))
        e.map.set_calibration(m, turn)
        size = self.um_per_px()
        e._msg(f"The image moves with the stage as measured: a pixel is {size[0]:.3f} x {size[1]:.3f} µm")

    # ------------------------------------------------------------------ where is the reference?
    def measure(self, range_um: float) -> None:
        """range_um: how far above and below the present depth to look; 0: x and y only."""
        if self.reference is None:
            raise RuntimeError("The loaded file has no reference images.")
        if self.px_per_um is None:
            raise RuntimeError("First measure how the image moves with the stage (Calibrate), at this rotation of the stage.")
        z = self.e.position().get("z_fine")
        if range_um and z is None:
            raise RuntimeError("The stage has no fine z axis.")
        if range_um:
            self.e.links["stage"].driver.check({"z_fine": z - range_um})
            self.e.links["stage"].driver.check({"z_fine": z + range_um})
        self._begin("Comparing with the reference", self._measure, float(range_um), moves=bool(range_um))

    def _measure(self, range_um: float, remaining: bool = False) -> None:
        ref, m = self.reference, self.px_per_um
        self._before, self.result = self.result, None
        compare = Comparer(ref, m)
        self._compared = self._reference_channels()
        try:
            self._compare_with(compare, ref, m, range_um, remaining)
        finally:
            self._compared = StageJob._compared
            compare.close()

    def _compare_with(self, compare, ref, m, range_um, remaining) -> None:
        e = self.e
        rate, home = self._job["scan"].rate_hz, e.position()
        few = max(8, int(rate / 4))
        edge, table, z_error, best = "", [], 0.0, home.get("z_fine")
        if range_um:
            try:
                n = max(5, int(np.ceil(2 * range_um / 3)) + 1)
                zs = np.linspace(home["z_fine"] - range_um, home["z_fine"] + range_um, n)
                at, pictures, jobs = [], [], []
                for i, z in enumerate(zs):
                    self.busy = f"Looking for the depth, {i + 1} of {n}"
                    at.append(self._to({"z_fine": z}, from_side=i == 0)["z_fine"])
                    pictures.append(self._both(self._grab(few)))
                    jobs.append(compare.coarse(pictures[-1], ANGLES))  # goes on while the stage moves
                seen = [self._wait_for(j) for j in jobs]
                table = [[round(z, 2), round(float(x.score), 4)] for z, x in zip(at, seen)]
                k = max(range(n), key=lambda i: seen[i].score * np.sqrt(seen[i].overlap))
                if not seen[k].clear:
                    self._not_found(seen[k], table)
                    return
                rough, best = self._wait_for(compare.refine(pictures[k], seen[k])), at[k]
                if k in (0, n - 1):
                    edge = "below" if k else "above"
                else:
                    around = best + np.arange(-6, 7) * 1.0
                    around = around[(around >= zs[0]) & (around <= zs[-1])]
                    at, jobs = [], []
                    for i, z in enumerate(around):
                        self.busy = f"Looking for the depth more closely, {i + 1} of {len(around)}"
                        at.append(self._to({"z_fine": z}, from_side=i == 0)["z_fine"])
                        jobs.append(compare.likeness(self._grab(few), rough))
                    a, b = np.array([self._wait_for(j) for j in jobs]).T
                    best, _ = best_depth(at, (a + b) / 2)
                    z_error = abs(best_depth(at, a)[0] - best_depth(at, b)[0]) / 2
                self.busy = "Measuring x and y"
                self._to({"z_fine": best})
                match, xy_error = self._shift(compare, m, 4 * few)
            finally:
                if not self._cancelled():
                    e.order_stage({"z_fine": home["z_fine"]}, quiet=True)
        else:
            match, xy_error = self._shift(compare, m, 4 * few)
        x, y = move_for(match.shift, m)
        move = {"x": float(x), "y": float(y)}
        error = {"x": float(xy_error[0]), "y": float(xy_error[1])}
        if range_um:
            move["z_fine"], error["z_fine"] = float(best - home["z_fine"]), float(z_error)
        target = {a: home[a] + v for a, v in move.items()}
        self.result = Suggestion(move, target, error, match.angle, match.score, match.clear, edge, table, remaining)
        place, before = self.file.get("place"), self._before
        known = place is not None and not self.e.mouse.hold and not (remaining and before is not None and before.places_moved)
        if match.clear and not edge and not known:
            self.result.places_moved = place is not None
            # the saved position is that of the middle of the full field; the suggested move fits the middle of the reference
            middle = (np.array(self._job["scan"].full, float) - 1) / 2
            x, y = move_for(match.shift_at(middle, ref, m), m)
            self._set_anchor({**home, **target, "x": home["x"] + float(x), "y": home["y"] + float(y)}, match.angle)
        e._msg("Reference " + ("found: " if match.clear else "not found clearly: ") + ", ".join(
            f"{a} {v:+.1f} µm" for a, v in move.items()) + f", turned {match.angle:.1f}°, similarity {match.score:.2f}")

    def _shift(self, compare, m, frames) -> tuple[Match, np.ndarray]:
        """From many frames; the two halves say how sure it is."""
        halves = self._grab(frames)
        match = self._wait_for(compare.find(self._both(halves)))
        if not match.clear:
            return match, np.zeros(2)
        jobs = [compare.refine(h, match) for h in halves]
        a, b = (move_for(self._wait_for(j).shift, m) for j in jobs)
        return match, np.abs(a - b) / 2

    def _wait_for(self, job):
        while True:
            try:
                return job.result(timeout=0.1)
            except TimeoutError:
                if self._cancelled():
                    raise Cancelled from None

    def _not_found(self, match, table) -> None:
        self.result = Suggestion({}, {}, {}, match.angle, match.score, False, "", table)
        self.e._msg("The reference was not found here")

    # ------------------------------------------------------------------ the move
    def move(self) -> None:
        """To where the reference is, then x and y once more."""
        r = self.result
        if r is None or not r.clear or not r.target:
            raise RuntimeError("There is no suggested move.")
        self.e.links["stage"].driver.check(r.target)
        self._begin("Moving to the reference", self._move, r)

    def _move(self, r) -> None:
        self._to(r.target)
        if not r.edge:
            self.busy = "Checking the position"
            self._measure(0.0, remaining=True)
        else:
            self.result = None
