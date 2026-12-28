"""What the jobs share that move the stage and look at the live image: finding a reference (finder.py), measuring the
point spread function (psf.py). Such a job has a thread of its own; one of them runs at a time.

The mechanics of a stage have play, so the last part of a move here comes from the same side.
"""

from __future__ import annotations

import itertools
import queue
import threading
import time
from collections import deque

import numpy as np

from ..journal import commands
from .register import Picture, find

_ids = itertools.count(1)  # of all jobs: an answer that comes late is not taken for that of the next one


class Cancelled(Exception):
    pass


@commands(name="job", but=("join",))
class StageJob:
    TITLE = ""  # in the log
    _compared = slice(None)  # channels of the images that _grab gives

    def __init__(self, engine):
        self.e = engine
        self.busy = ""  # what it is doing, in words
        self.error = ""
        self._thread = None
        self._job = None
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def join(self, timeout=None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    # ------------------------------------------------------------------ run
    def _possible(self, moves: bool = True) -> None:
        """moves: the job moves the stage."""
        e = self.e
        if e.state == "recording":
            raise RuntimeError("Not possible during a recording.")
        e._require_light()
        e._not_finding()
        e._not_calibrating()
        e._need("scanner", "digitizer", "stage")
        if moves:
            e.need_stage_control()
        if e.state not in ("idle", "live"):
            raise RuntimeError(f"Not possible now ({e.state}).")

    def _start(self, words, do, *args) -> None:
        """In the live view that is running now."""
        self.e._way = None
        self.busy, self.error = words, ""
        self._cancel = threading.Event()
        self._job = self.e.job
        self._thread = threading.Thread(target=self._run, args=(do, *args), name=self.TITLE, daemon=True)
        self._thread.start()

    def _run(self, do, *args) -> None:
        try:
            do(*args)
        except Cancelled:
            self.error = self._ended_by() or "Stopped."
            self._halt()
        except Exception as error:
            self.error = str(error) or type(error).__name__
            self.e._msg(f"{self.TITLE}: {self.error}", "ERROR")
        finally:
            self.busy = ""

    def _ended_by(self) -> str:
        """Why the live view ended, if nobody has pressed Stop. The engine has said it already."""
        job = self._job or {}
        return "" if self._cancel.is_set() else "; ".join(job.get("errors") or ()) or str((job.get("ended") or {}).get("error") or "")

    def _halt(self) -> None:
        """After Stop."""
        self.e.halt_stage()

    def _cancelled(self) -> bool:
        return self._cancel.is_set() or self._job["stop"].is_set()

    # ------------------------------------------------------------------ images
    def _grab_halves(self, frames: int, layer: int | None = None) -> np.ndarray:
        """Two mean images of every channel from frames taken from now on, as they are scanned (scan.look_rate_hz), those of the even and of the odd ones:
        [half, channel, line, pixel], with the lines of the flyback. layer: other than the one on screen."""
        e, scan, number = self.e, self._job["scan"], next(_ids)
        e.commands.put(("grab", {"number": number, "frames": frames, "layer": e.layer if layer is None else layer,
                                 "skip": max(1, int(e.cfg["zseries"]["settle_frames"]))}))
        end = time.monotonic() + 20 + 3 * frames / scan.look_rate_hz
        while time.monotonic() < end:
            if self._cancelled():
                raise Cancelled
            try:
                _, kind, data = e._steps.get(timeout=0.1)
            except queue.Empty:
                continue
            if kind == "grabbed" and data["number"] == number:
                return data["halves"]
        raise RuntimeError("no images came")

    def _grab(self, frames: int) -> list[Picture]:
        scan = self._job["scan"]
        return [Picture.of(x[self._compared], scan.roi, scan.flyback_lines) for x in self._grab_halves(frames)]

    @staticmethod
    def _both(halves) -> Picture:
        a, b = halves
        return Picture((a.images + b.images) / 2, a.x0, a.y0)

    # ------------------------------------------------------------------ moves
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
        return self._still(target)

    def _wait(self, step) -> None:
        if not self.e._move_and_wait(step, self._cancelled):
            raise Cancelled

    def _still(self, target: dict) -> dict:
        """Where it came to rest: at the target for 0.1 s, or beside it for 0.5 s. A small step is shorter than the
        distance at which a move counts as finished, so this has to look whether the stage is still on its way."""
        seen, begin = deque(), time.monotonic()

        def rests(seconds, within=0.05):
            late = [at for t, at in seen if t >= seen[-1][0] - seconds]
            return seen[-1][0] - seen[0][0] >= seconds and all(np.ptp([at[a] for at in late]) < within for a in target)
        while True:
            if self._cancelled():
                raise Cancelled
            at = self.e.links["stage"].do(lambda d: d.follow(), quiet=True).result(timeout=10)
            seen.append((time.monotonic(), at))
            if (all(abs(at[a] - v) < 0.1 for a, v in target.items()) and rests(0.1)) or rests(0.5):
                return at
            late = time.monotonic() - begin
            if late > 2 and rests(0.5, within=0.5):  # its readings vary a little, or it holds its place by small corrections
                return at
            if late > float(self.e.cfg["stage"]["timeout_s"]):
                self.e.give_up_stage("It does not come to rest.")
            time.sleep(0.02)

    def _go_home(self, home, axes) -> None:
        try:
            self.e.order_stage({a: home[a] for a in axes if a in home}, quiet=True)
        except Exception:
            pass  # the first error is the one that is told

    # ------------------------------------------------------------------ how the image moves with the stage
    def _px_per_um(self, by: tuple, frames: int, part=lambda p: p) -> np.ndarray:
        """2 x 2 matrix from µm of the stage to pixels. The stage moves by -by, 0 and +by in x, then in y, and returns.
        part: which part of a picture is looked at."""
        e = self.e
        home, columns = e.position(), []
        try:
            for a, far in zip(("x", "y"), by):
                at, pictures = [], []
                for d in (-far, 0.0, far):
                    p = self._to({a: home[a] + d}, from_side=not pictures)
                    at.append(p[a])
                    pictures.append(part(self._both(self._grab(frames))))
                shifts = [np.zeros(2)]
                for p in (pictures[0], pictures[2]):
                    m = find(pictures[1], p, turn=False)
                    if not m.clear:
                        raise RuntimeError("the images show too little to measure how they move. Go to a place with more to see, "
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
        return m


def pixel_um(px_per_um) -> list[float]:
    """Width and height of a pixel in µm."""
    return [round(float(v), 5) for v in np.linalg.norm(np.linalg.inv(px_per_um), axis=0)]
