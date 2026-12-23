"""Finds the place of a saved reference image again, and from there every other place that was saved with it.

  calibrate   moves the stage a little in x and y and measures how the image moves with it
  measure     images at depths around the present one, compared with the reference: suggests a move in x, y and fine z
  move        makes the suggested move, then measures x and y once more: what is left is shown
  places      the other places of that file, counted from where its reference is now

Nothing is moved by `measure` in the end: the stage returns to where it was. The mechanics of a stage have play, so
the last part of every move here comes from the same side.
"""

from __future__ import annotations

import itertools
import queue
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .register import ANGLES, Comparer, Match, Picture, best_depth, find, move_for, turned
from .rois import load_rois
from .stage import Location


class Cancelled(Exception):
    pass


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


class Finder:
    def __init__(self, engine):
        self.e = engine
        self.busy = ""  # what it is doing, in words
        self.result: Suggestion | None = None
        self.error = ""
        self.anchor: Anchor | None = None
        self.file: dict | None = None  # of the reference: load_rois, with "path"
        self._ids = itertools.count(1)
        self._others: list = []
        self._thread = None
        self._cancel = threading.Event()

    # ------------------------------------------------------------------ reference
    def set_file(self, path, found: dict) -> None:
        self.cancel()
        self.file = {**found, "path": Path(path)}
        self.result, self.error = None, ""
        if self.anchor is not None and self.anchor.key != self._key(found):
            self.anchor = None  # another mouse or day
        self._others = self._other_files()

    @staticmethod
    def _key(found) -> tuple:
        return found["stage"].get("mouse", ""), found["saved"][:10]

    @property
    def reference(self) -> Picture | None:
        """All channels of the layer on screen."""
        f = self.file
        if f is None or not all(f["images"].get(s) for s in self.e.channels):
            return None
        stacks = [f["images"][s] for s in self.e.channels]
        layer = min(self.e.layer, len(stacks[0]) - 1)
        return Picture.of([s[layer] for s in stacks], f["roi"])

    def _skip(self) -> int:
        return int(self.e.cfg["scan"]["flyback_lines"])

    @property
    def px_per_um(self):
        """How the image moves with the stage; None: to be measured first."""
        c = self.e.map.calibration
        if not c or abs(c.get("rotation", 0.0) - self.e.position().get("rotation", 0.0)) > 0.5:
            return None
        return np.array(c["px_per_um"], float)

    def um_per_px(self) -> list | None:
        m = self.px_per_um
        return None if m is None else [round(float(v), 4) for v in np.linalg.norm(np.linalg.inv(m), axis=0)]

    # ------------------------------------------------------------------ places of the file
    def _other_files(self) -> list:
        """Other recordings of the same mouse and day in the same folder. (name, position)"""
        path, out = self.file["path"], []
        for p in sorted(path.parent.glob("*_rois.json")):
            if p == path or len(out) >= 200:
                continue
            try:
                d = load_rois(p, images=False)
            except ValueError:
                continue
            if self._key(d) == self._key(self.file) and d["stage"].get("position"):
                out.append((p.name.removesuffix("_rois.json"), d["stage"]["position"], d["saved"][:16]))
        return out

    def places(self) -> list[Location]:
        """Everything that was saved with the loaded file. Where it is now, once the reference was found; as saved before."""
        f = self.file
        if f is None or not f["stage"].get("position"):
            return []
        at = f["stage"]["position"]
        out = [Location(f["path"].name.removesuffix("_rois.json"), at, f["saved"][:16])]
        out += [Location(d["name"], d["at"], d.get("saved", ""), d.get("mouse", "")) for d in f["stage"].get("locations") or []]
        out += [Location(*x) for x in self._others]
        m = f["stage"].get("px_per_um") or (None if self.px_per_um is None else self.px_per_um.tolist())
        if m is not None and "x" in at and "y" in at:
            middle = (np.array(f["full"], float) - 1) / 2
            for r in f["regions"]:
                x, y = move_for(np.array([r.x, r.y]) - middle, m)
                out.append(Location(f"ROI {r.name}", {**at, "x": at["x"] + float(x), "y": at["y"] + float(y)}, f["saved"][:16]))
        if self.anchor is None:
            return out
        return [Location(p.name, self.anchor.present(p.at), p.saved, p.mouse) for p in out]

    def to_go(self) -> dict:
        """From the present position to the place that was measured, in µm. It gets smaller while the stage moves there."""
        r, now = self.result, self.e.position()
        return {} if r is None or not r.clear else {a: v - now[a] for a, v in r.target.items() if a in now}

    def here_it_is(self) -> None:
        """Found by eye: the present location is that of the reference."""
        self._set_anchor(self.e.position(), 0.0)

    def _set_anchor(self, now, angle) -> None:
        saved = (self.file or {}).get("stage", {}).get("position")
        if saved and now:
            self.anchor = Anchor(dict(saved), dict(now), float(angle), self._key(self.file))

    # ------------------------------------------------------------------ jobs
    def cancel(self) -> None:
        self._cancel.set()

    def join(self, timeout=None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    def _begin(self, words, do, *args) -> None:
        if self.busy:
            raise RuntimeError(f"{self.busy}: wait, or press Stop.")
        e = self.e
        if e.state == "recording":
            raise RuntimeError("Not possible during a recording.")
        e._not_calibrating()
        e._need("scanner", "digitizer", "stage")
        if not {"x", "y"} <= set(e.position()):
            raise RuntimeError("The stage has no x and y axis.")
        if e.state == "idle":
            e.start_live()
        elif e.state != "live":
            raise RuntimeError(f"Not possible now ({e.state}).")
        e._way = None
        self.busy, self.error = words, ""
        self._cancel = threading.Event()
        self._job = e.job
        self._thread = threading.Thread(target=self._run, args=(do, *args), name="finder", daemon=True)
        self._thread.start()

    def _run(self, do, *args) -> None:
        try:
            do(*args)
        except Cancelled:
            self.error = "Stopped."
            self.e.links["stage"].do(lambda d: d.stop())
        except Exception as error:
            self.error = str(error) or type(error).__name__
            self.e._msg(f"Finding the reference: {self.error}", "ERROR")
        finally:
            self.busy = ""

    def _cancelled(self) -> bool:
        return self._cancel.is_set() or self._job["stop"].is_set()

    def _grab(self, frames: int) -> list[Picture]:
        """Two pictures from frames taken from now on: the even and the odd ones."""
        e, scan, number = self.e, self._job["scan"], next(self._ids)
        e.commands.put(("grab", {"number": number, "frames": frames, "layer": e.layer,
                                 "skip": max(1, int(e.cfg["zseries"]["settle_frames"]))}))
        end = time.monotonic() + 20 + 3 * frames / scan.rate_hz
        while time.monotonic() < end:
            if self._cancelled():
                raise Cancelled
            try:
                _, kind, data = e._steps.get(timeout=0.1)
            except queue.Empty:
                continue
            if kind == "grabbed" and data["number"] == number:
                return [Picture.of(x, scan.roi, self._skip()) for x in data["halves"]]
        raise RuntimeError("no images came")

    @staticmethod
    def _both(halves) -> Picture:
        a, b = halves
        return Picture((a.images + b.images) / 2, a.x0, a.y0)

    def _to(self, target: dict, from_side: bool = True) -> dict:
        """There, the last part always towards larger numbers (for z: from above). Returns where the stage says it is."""
        e = self.e
        target = {a: float(v) for a, v in target.items()}
        play = float(e.cfg["stage"]["backlash_um"])
        e.links["stage"].driver.check(target)
        if from_side and play:
            before = {}
            for a, v in target.items():
                low = e.cfg["stage"]["axes"][a].get("min")
                before[a] = v - play if low is None else max(float(low), v - play)
            if "z_fine" in before:  # up first
                self._wait({"z_fine": before.pop("z_fine")})
            if before:
                self._wait(before)
        sideways = {a: v for a, v in target.items() if not a.startswith("z")}
        for step in (sideways, {a: v for a, v in target.items() if a not in sideways}):
            if step:
                self._wait(step)
        last = None  # until it stands still
        for _ in range(100):
            at = e.links["stage"].do(lambda d: d.position(), quiet=True).result(timeout=10)
            if last is not None and all(abs(at[a] - last[a]) < 0.05 for a in target):
                break
            last = at
            time.sleep(0.02)
        return at

    def _wait(self, step) -> None:
        if not self.e._move_and_wait(step, self._cancelled):
            raise Cancelled

    # ------------------------------------------------------------------ how the image moves with the stage
    def calibrate(self) -> None:
        self._begin("Measuring how the image moves with the stage", self._calibrate)

    def _calibrate(self) -> None:
        e = self.e
        by, home = float(e.cfg["stage"]["calibration_um"]), e.position()
        frames = max(20, int(self._job["scan"].rate_hz / 2))
        columns = []
        try:
            for a in ("x", "y"):
                at, pictures = [], []
                for d in (-by, 0.0, by):
                    p = self._to({a: home[a] + d}, from_side=not pictures)
                    at.append(p[a])
                    pictures.append(self._both(self._grab(frames)))
                shifts = [np.zeros(2)]
                for p in (pictures[0], pictures[2]):
                    m = find(pictures[1], p, turn=False)
                    if not m.clear:
                        raise RuntimeError("the images show too little to measure how they move. Go to a place with bright cells, "
                                           "or average more light.")
                    shifts.append(m.shift)
                low, high = shifts[1] / (at[0] - at[1]), shifts[2] / (at[2] - at[1])
                if np.hypot(*(high - low)) > 0.06 * np.hypot(*(high + low)) / 2:
                    raise RuntimeError(f"the image does not move evenly with {a}: {np.hypot(*low):.3f} and "
                                       f"{np.hypot(*high):.3f} pixels per µm. Check the stage, then try again.")
                columns.append((shifts[2] - shifts[1]) / (at[2] - at[0]))
                self._to({a: home[a]})
        except BaseException:
            if not self._cancelled():
                self._go_home(home, ("x", "y"))
            raise
        m = np.column_stack(columns)
        if abs(np.linalg.det(m)) < 0.2 * np.prod(np.linalg.norm(m, axis=0)):
            raise RuntimeError("x and y move the image in the same direction. Check the axes of the stage.")
        e.map.set_calibration(m, home.get("rotation", 0.0))
        size = self.um_per_px()
        e._msg(f"The image moves with the stage as measured: a pixel is {size[0]:.3f} x {size[1]:.3f} µm")

    def _go_home(self, home, axes) -> None:
        try:
            self.e.links["stage"].do(lambda d: d.move_to({a: home[a] for a in axes if a in home}))
        except Exception:
            pass  # the first error is the one that is told

    # ------------------------------------------------------------------ where is the reference?
    def measure(self, range_um: float) -> None:
        """range_um: how far above and below the present depth to look; 0: x and y only."""
        if self.reference is None:
            raise RuntimeError("The loaded file has no reference images of all channels.")
        if self.px_per_um is None:
            raise RuntimeError("First measure how the image moves with the stage (Calibrate), at this rotation of the stage.")
        z = self.e.position().get("z_fine")
        if range_um and z is None:
            raise RuntimeError("The stage has no fine z axis.")
        if range_um:
            self.e.links["stage"].driver.check({"z_fine": z - range_um})
            self.e.links["stage"].driver.check({"z_fine": z + range_um})
        self._begin("Comparing with the reference", self._measure, float(range_um))

    def _measure(self, range_um: float, remaining: bool = False) -> None:
        ref, m = self.reference, self.px_per_um
        self.result = None
        compare = Comparer(ref, m)
        try:
            self._compare_with(compare, ref, m, range_um, remaining)
        finally:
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
                        jobs.append([compare.similarity(h, rough) for h in self._grab(few)])
                    a, b = np.array([[self._wait_for(j) for j in pair] for pair in jobs]).T
                    best, _ = best_depth(at, (a + b) / 2)
                    z_error = abs(best_depth(at, a)[0] - best_depth(at, b)[0]) / 2
                self.busy = "Measuring x and y"
                self._to({"z_fine": best})
                match, xy_error = self._shift(compare, m, 4 * few)
            finally:
                if not self._cancelled():
                    e.links["stage"].do(lambda d: d.move_to({"z_fine": home["z_fine"]}))
        else:
            match, xy_error = self._shift(compare, m, 4 * few)
        x, y = move_for(match.shift, m)
        move = {"x": float(x), "y": float(y)}
        error = {"x": float(xy_error[0]), "y": float(xy_error[1])}
        if range_um:
            move["z_fine"], error["z_fine"] = float(best - home["z_fine"]), float(z_error)
        target = {a: home[a] + v for a, v in move.items()}
        self.result = Suggestion(move, target, error, match.angle, match.score, match.clear, edge, table, remaining)
        if match.clear and not edge:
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
