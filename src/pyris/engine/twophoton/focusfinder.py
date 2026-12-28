"""Finds the best depth around the present one. Experimental, and only on a setup that asks for it (focus_finder.offered).

An image with an optical section is sharp at every depth, so there is no single focus. What is looked for is one of three things:

  detail      where there is the most fine structure (1 to 4 pixels) that is more than noise
  signal      where the image is brightest
  reference   where it is most like the reference image of the chosen saved location. finder.py does this too, and x and y with it, but only with the stage

What moves is the piezo or the fine z of the stage (focus_finder.moves). The piezo visits all depths again and again in one live scan, as with piezo
layers, so that slow changes (bleaching, activity, drift) are the same at all of them, and the board gives the times. The order is up over every second depth
and down over the others: no step is longer than two depths. The lines during which the piezo moves are not looked at.

Two looks, the second one closer. At each depth there are two sets of images, one after the other: how well the two agree says whether there is a best
depth at all. Without one, and when it lies at the end of the range, the focus goes back to where it was. It goes back also if the images at the best depth
are not what the search has promised.

Safeguards: the range is limited (most_um, most_v) and cut to what the piezo may get (piezo.limit_v) or refused by the stage; the laser power is not
changed; never during a recording. After Stop the piezo is back where it was, and the stage stands still.
"""

from __future__ import annotations

import math
import queue
import threading
import time
from dataclasses import dataclass, field, replace

import numpy as np

from ... import drivers
from ..journal import commands
from . import lens
from .register import ANGLES, Comparer, Picture, _blur, best_depth
from .scan import STEPS, ScanPlan, _check_piezo, make_plan
from .stage import depth
from .stagejob import Cancelled, StageJob, _ids

DETAIL, SIGNAL, REFERENCE = "detail", "signal", "reference"
PIEZO, STAGE = "piezo", "stage"
MOST_DEPTHS, UNKNOWN_DEPTHS = 21, 13  # of the first look; without µm per volt
CLOSER = 7  # depths of the second look, within 1.5 steps of the first one on both sides
LOOK_S = 15.0  # one look at all depths, about; active cells change within seconds, so many rounds are better than a few
LEAST_LINES = 64  # that are left without those in which the piezo moves
SURE = 6.0  # so many times the noise the best depth has to be better than the worst: noise alone reaches about 3
LEAST_GAIN = 0.05  # and by this share of it
STAYED_UM = 1.0  # the stage, while the piezo looks


@dataclass
class Found:
    kind: str
    unit: str  # µm | V, of all numbers here
    began: float  # where the focus was: volts of the piezo, or fine z
    best: float | None  # where it is now; None: it went back
    error: float = 0.0
    um_per_v: float | None = None
    words: str = ""  # why it went back
    table: list = field(default_factory=list)  # [depth, score] of the first look
    left_px: tuple | None = None  # reference: so far the image is beside it

    @property
    def moved(self) -> float:
        return 0.0 if self.best is None else self.best - self.began

    def in_words(self, by: float) -> str:
        um = by * self.um_per_v if self.unit == "V" and self.um_per_v else by if self.unit == "µm" else None
        return ", ".join(([f"{um:+.1f} µm"] if um is not None else []) + ([f"{by:+.2f} V"] if self.unit == "V" else []))


def detail(halves: np.ndarray) -> float:
    """Fine structure of all channels in two images of the same place [half, channel, line, pixel]. What only one of them has is noise, and does not count."""
    fine, slow = _blur(halves.astype(np.float32), 1.0, 4.0)
    a, b = fine - slow
    return math.sqrt(max(0.0, float((a * b).mean(axis=(-1, -2)).sum())))


def signal(halves: np.ndarray) -> float:
    return float(halves.mean(axis=(0, 2, 3)).sum())


def winding(n: int, first: int) -> list[int]:
    """0 to n - 1 in a circle without a long way back: 0 2 4 ... 5 3 1. It begins with `first`."""
    order = [*range(0, n, 2), *reversed(range(1, n, 2))]
    k = order.index(first)
    return order[k:] + order[:k]


def judge(z, one, two, noise_counts: bool = True) -> tuple[float, float, bool, str]:
    """(best depth, its error, whether there is one, "low" or "high" if it is at that end) from two scores of every depth (z rising)."""
    one, two = np.asarray(one, float), np.asarray(two, float)
    both = (one + two) / 2
    best, inside = best_depth(z, both)
    k = int(np.argmax(both))
    error = abs(best_depth(z, one)[0] - best_depth(z, two)[0]) / 2
    gain = float(np.ptp(both))
    noise = float(np.sqrt(np.mean((one - two - np.mean(one - two)) ** 2))) / 2
    clear = np.isfinite(both).all() and (not noise_counts or gain > SURE * noise and gain > LEAST_GAIN * abs(float(both.max())))
    return best, float(error), bool(clear), "" if inside else "low" if k == 0 else "high"


@commands(name="focus finder", but=("poll", "unit", "um_per_v", "window", "most"))
class FocusFinder(StageJob):
    TITLE = "Finding the focus"

    def __init__(self, engine):
        super().__init__(engine)
        self.result: Found | None = None
        self._want = None  # (makes the plan of a scan, whether it goes back after Stop, answer): for poll()

    # ------------------------------------------------------------------ settings
    @property
    def d(self) -> dict:
        return self.e.cfg["focus_finder"]

    def um_per_v(self) -> float | None:
        v = self.e.cfg["piezo"]["um_per_v"]
        return float(v) if v else None

    def unit(self) -> str:
        """Of the range."""
        return "µm" if self.d["moves"] == STAGE or self.um_per_v() else "V"

    def most(self) -> float:
        return float(self.d["most_um" if self.unit() == "µm" else "most_v"])

    def window(self, reach: float) -> tuple[float, float]:
        """The volts of the piezo that are looked at: the range as far as it is allowed for the piezo."""
        home = float(self.e.cfg["acquisition"]["piezo_offset_v"])
        lo, hi = (float(v) for v in self.e.cfg["piezo"]["limit_v"])
        by = reach / abs(self.um_per_v()) if self.unit() == "µm" else reach
        return max(lo, home - by), min(hi, home + by)

    # ------------------------------------------------------------------ start
    def find(self, kind: str, reach: float) -> None:
        """reach: how far above and below the present depth to look, in unit()."""
        e, moves, reach = self.e, self.d["moves"], float(reach)
        if kind not in (DETAIL, SIGNAL, REFERENCE):
            raise ValueError(f"{kind!r} is not {DETAIL}, {SIGNAL} or {REFERENCE}.")
        if moves not in (PIEZO, STAGE):
            raise ValueError(f"focus_finder.moves: {moves!r} is not {PIEZO} or {STAGE}.")
        if not 0 < reach <= self.most():  # nor what is not a number
            raise ValueError(f"The range has to be more than 0 and at most ± {self.most():g} {self.unit()} (Settings, Find focus).")
        if kind == REFERENCE and e.finder.reference is None:
            raise RuntimeError("Choose a saved location with an image first.")
        self._free(moves)
        look = self._piezo_look if moves == PIEZO else self._stage_look
        (self._check_piezo if moves == PIEZO else self._check_stage)(reach)
        self.result = None
        if e.state == "idle":
            e.start_live()
        self._start("Looking for the best depth", self._find, kind, reach, look)

    def _free(self, moves: str) -> None:
        e = self.e
        if moves == STAGE:
            self._possible()
        else:
            if e.state == "recording":
                raise RuntimeError("Not possible during a recording.")
            e._require_light()
            e._not_finding()
            e._not_calibrating()
            e._not_testing()
            e._need("scanner", "digitizer")
            if e.state not in ("idle", "live"):
                raise RuntimeError(f"Not possible now ({e.state}).")
        if e.on_the_way:
            raise RuntimeError("The stage is still on its way: wait until it has arrived.")
        if e.state == "live" and (e.job is None or e.job["stop"].is_set()):
            raise RuntimeError("Live view is just ending: try again.")
        if e.state == "live" and e.job["scan"].zoom != 1:
            raise RuntimeError("Live view shows the small field for beads (PSF page). Stop it first.")
        if e.state == "live" and e.job.get("pulses") is not None:
            raise RuntimeError("Pulses of the opto laser are tried out in this live view: stop it first.")

    def _check_highest(self, um: float) -> None:
        """At the highest place a pulse has the most energy at the focus. um: so far above the present one."""
        e, at = self.e, self.e.position()
        percent = float(e.links["power"].state.get("percent") or 0.0) if "power" in e.links else 0.0
        e._check_light(percent, z_um=depth(at) - um if "z_fine" in at or "z_coarse" in at else None)

    def _check_piezo(self, reach: float) -> None:
        e, cfg = self.e, self.e.cfg
        if lens.present(cfg):
            raise RuntimeError("This setup has a focus lens in place of a piezo: choose the fine z motor (Settings, Find focus), which is the lens here.")
        if not cfg["scanner"]["piezo"] and not drivers.is_simulated(cfg, "scanner"):
            raise RuntimeError("No output for a piezo is entered (scanner.piezo).")
        if int(cfg["acquisition"]["layers"]) != 1:
            raise RuntimeError("The piezo makes layers now. Set Piezo layers to 1 first.")
        if e.flim:
            raise RuntimeError("Not possible with the piezo on a setup that counts photons: choose the fine z motor (Settings, Find focus).")
        if cfg["power"].get("max_focus_nj") is not None and not self.um_per_v():
            raise RuntimeError("There is a limit for the energy at the focus (power.max_focus_nj), so it has to be known how far the piezo goes: enter piezo.um_per_v.")
        lo, hi = self.window(reach)
        if hi - lo < 0.02:
            raise RuntimeError("The piezo has no room here (piezo.limit_v).")
        self._check_highest((hi - lo) * abs(self.um_per_v() or 0.0))
        self._plan(self._depths(lo, hi))

    def _check_stage(self, reach: float) -> None:
        e = self.e
        z, driver = e.position().get("z_fine"), e.links["stage"].driver
        if z is None:
            raise RuntimeError("The stage has no fine z axis.")
        play = float(e.cfg["stage"]["backlash_um"])
        driver.check({"z_fine": z - reach - play})
        driver.check({"z_fine": z + reach})
        first = getattr(driver, "first_use", None)
        most = first.most("um") if first else None
        if most is not None and 2 * reach + play > most:
            raise ValueError(f"No search with the stage yet. {first.why('um')}")
        self._check_highest(reach + play)

    # ------------------------------------------------------------------ scans: started in poll(), in the thread that also starts and stops the others
    def poll(self) -> None:
        want, self._want = self._want, None
        if want is None:
            return
        make, back, answer = want
        e = self.e
        try:
            if e.state == "live" and e.job is self._job and not self._job["stop"].is_set() and (back or not self._cancel.is_set()):
                self._job = e._start_live(make())
        except Exception as error:
            answer["error"] = error
        answer["done"].set()

    def _scan(self, make, back: bool = False) -> None:
        """Another live scan in place of the present one. back: also after Stop on the panel."""
        answer = {"done": threading.Event()}
        self._want = make, back, answer
        end = time.monotonic() + 10
        while not answer["done"].wait(0.05):
            if self._job["stop"].is_set():  # everything was stopped
                raise Cancelled
            if time.monotonic() > end:
                raise RuntimeError("the scan does not start")
        if "error" in answer:
            raise answer["error"]
        if not back and self._cancelled():
            raise Cancelled

    def _stand(self, volts: float, back: bool = False) -> None:
        """Live view as it is otherwise, with the piezo there."""
        def make():
            self.e.cfg["acquisition"]["piezo_offset_v"] = volts
            scan, plan = self.e.plan()
            if scan is None:
                raise RuntimeError(" ".join(plan.errors))
            return scan
        self._scan(make, back)

    def _cancelled(self) -> bool:
        if self._job["errors"] and not self._job.get("stopped"):
            raise RuntimeError(self._job["errors"][0])
        return super()._cancelled()

    def _halt(self) -> None:
        if self.d["moves"] == STAGE:
            super()._halt()

    def _depths(self, lo: float, hi: float) -> np.ndarray:
        """Of the first look, in volts."""
        per_v = self.um_per_v()
        n = UNKNOWN_DEPTHS if not per_v else int(np.clip(round((hi - lo) * abs(per_v) / float(self.d["step_um"])) + 1, 5, MOST_DEPTHS))
        return np.linspace(lo, hi, n)

    def _plan(self, volts) -> ScanPlan:
        """The present scan, not averaged, with the piezo at these depths in turn. The layers are in the order of winding()."""
        cfg = self.e.cfg
        a = {**cfg["acquisition"], "layers": 1, "line_average": 1, "frame_average": 1, "lasers": 1}
        plan = make_plan({**cfg, "acquisition": a})
        if plan.shape[0] - int(cfg["piezo"]["retrace_lines"]) < LEAST_LINES:
            raise ValueError(f"The image needs at least {int(cfg['piezo']['retrace_lines']) + LEAST_LINES} lines, because the piezo moves during the first ones.")
        home = plan.piezo_offset_v  # there it goes on Stop, and after an error
        order = winding(len(volts), int(np.argmin(np.abs(np.asarray(volts) - home))))
        plan = replace(plan, layers=len(volts), piezo_v=tuple(round(float(volts[k]), 6) for k in order), piezo_movement=STEPS)
        _check_piezo(plan, cfg["piezo"])
        return plan

    # ------------------------------------------------------------------ images at a list of depths (rising): [depth][set] -> halves
    def _frames(self, rate_hz: float, depths: int = 1) -> int:
        """Of each of the two sets at every depth: as in the settings, or fewer if a look at all depths would take longer than LOOK_S."""
        return 2 * max(1, min(int(self.d["frames"]), int(LOOK_S * rate_hz / depths)) // 4)

    def _piezo_look(self, volts) -> list:
        plan = self._plan(volts)
        self._scan(lambda: plan)
        order = winding(len(volts), int(np.argmin(np.abs(np.asarray(volts) - plan.piezo_offset_v))))
        sets = [self._all_layers(self._frames(plan.scan_rate_hz, len(volts))) for _ in range(2)]
        return [[self._lines(s[order.index(k)]) for s in sets] for k in range(len(volts))]

    def _stage_look(self, depths) -> list:
        out, frames = [], self._frames(self._job["scan"].scan_rate_hz, len(depths))
        what = self.busy
        for i, z in enumerate(depths):
            self.busy = f"{what}, {i + 1} of {len(depths)}"
            self._to({"z_fine": z}, from_side=i == 0)
            out.append([self._lines(self._grab_halves(frames)) for _ in range(2)])
        self.busy = what
        return out

    def _lines(self, halves) -> np.ndarray:
        """Without the lines in which the galvo flies back, and with a piezo those in which it moves."""
        return halves[:, :, self._skip():]

    def _skip(self) -> int:
        fly = self._job["scan"].flyback_lines
        return max(fly, int(self.e.cfg["piezo"]["retrace_lines"])) if self.d["moves"] == PIEZO else fly

    def _all_layers(self, frames: int) -> dict:
        """layer: two mean images of every channel, as _grab_halves."""
        e, scan, number, out = self.e, self._job["scan"], next(_ids), {}
        e.commands.put(("grab", {"number": number, "frames": frames, "layer": None, "skip": max(1, int(e.cfg["zseries"]["settle_frames"]))}))
        end = time.monotonic() + 20 + 3 * frames / scan.look_rate_hz
        while len(out) < scan.layers:
            if self._cancelled():
                raise Cancelled
            if time.monotonic() > end:
                raise RuntimeError("no images came")
            try:
                _, kind, data = e._steps.get(timeout=0.1)
            except queue.Empty:
                continue
            if kind == "grabbed" and data["number"] == number:
                out[data["layer"]] = data["halves"]
        return out

    # ------------------------------------------------------------------ the search
    def _find(self, kind: str, reach: float, look) -> None:
        e, piezo = self.e, self.d["moves"] == PIEZO
        at = e.position()
        home = float(e.cfg["acquisition"]["piezo_offset_v"]) if piezo else at["z_fine"]
        found = Found(kind, "V" if piezo else "µm", home, None, um_per_v=self.um_per_v() if piezo else None)
        scorer = _Scorer(self, kind)
        try:
            try:
                if piezo:
                    depths = self._depths(*self.window(reach))
                else:
                    depths = np.linspace(home - reach, home + reach, int(np.clip(round(2 * reach / float(self.d["step_um"])) + 1, 5, MOST_DEPTHS)))
                self._search(found, depths, scorer, look, at)
            finally:
                scorer.close()
        except BaseException as error:  # Stop too: the stage stands still then
            if piezo and not self._job["stop"].is_set():
                self._stand(home, back=True)
            elif not piezo and not isinstance(error, Cancelled):
                self._go_home({"z_fine": home}, ("z_fine",))
            raise
        if found.best is None:
            self.busy = "Going back"
            self._stand(home) if piezo else self._to({"z_fine": home})
        self.result = found
        e._msg(f"Find focus ({kind}): " + (f"{found.in_words(found.moved)} from where it was, ± {found.error:.2g} {found.unit}" if found.best is not None else
                                           f"back to where it was. {found.words}"))

    def _search(self, found: Found, depths, scorer, look, at: dict) -> None:
        """Leaves found.best None, with words, if there is no best depth. The focus is anywhere then."""
        piezo = found.unit == "V"
        images = look(depths)
        one, two = scorer(images)
        found.table = [[round(float(z), 3), round(float(s), 4)] for z, s in zip(depths, (np.asarray(one) + two) / 2)]
        if scorer.lost:
            found.words = "The saved image was not found at any of these depths. Go nearer, or choose a larger range."
            return
        best, _, clear, end = judge(depths, one, two, scorer.noise_counts)
        if not clear:
            found.words = "No depth is clearly better than the others. More light or more images can help."
            return
        if end:
            found.words = f"It is best at the {self._end_words(end, found)} end of the range, so probably farther."
            return
        self.busy = "Looking more closely"
        step = depths[1] - depths[0]
        closer = np.linspace(max(depths[0], best - 1.5 * step), min(depths[-1], best + 1.5 * step), CLOSER)
        one, two = scorer(look(closer))
        best, found.error, _, _ = judge(closer, one, two, False)
        self.busy = "Checking the depth"
        if piezo:
            best = round(best, 2)  # as the field of the piezo has it
            home = float(self.e.cfg["acquisition"]["piezo_offset_v"])
            self._stand(best)
            frames = 2 * self._frames(self._job["scan"].look_rate_hz)
            try:
                got = np.mean(scorer([[self._lines(self._grab_halves(frames))]])[0])
            except BaseException:
                self.e.cfg["acquisition"]["piezo_offset_v"] = home
                raise
        else:
            self._to({"z_fine": best})
            got = np.mean(scorer([[self._lines(self._grab_halves(2 * self._frames(self._job["scan"].scan_rate_hz)))]])[0])
        scores = [s for _, s in found.table]
        now = self.e.position()
        if piezo and any(abs(now[a] - at[a]) > STAYED_UM for a in ("x", "y", "z_fine", "z_coarse") if a in now and a in at):
            found.words = "The stage was moved during the search. Try again."
        elif got < (max(scores) + min(scores)) / 2:
            found.words = "At the best depth the image was not as good as in the search. Did the animal move? Try again."
        else:
            found.best, found.left_px = best, scorer.left_px

    @staticmethod
    def _end_words(end: str, found: Found) -> str:
        if found.unit == "µm":
            return "upper" if end == "low" else "lower"
        return "low-voltage" if end == "low" else "high-voltage"

    # ------------------------------------------------------------------ back
    def back(self) -> None:
        """To where the focus was before the last search."""
        r = self.result
        if r is None or r.best is None:
            raise RuntimeError("There is no search to take back.")
        self._free(PIEZO if r.unit == "V" else STAGE)
        if r.unit == "V":
            self.e.cfg["acquisition"]["piezo_offset_v"] = r.began  # live view starts anew with it: the window looks after that
            self.result = None
            return
        self.e.links["stage"].driver.check({"z_fine": r.began})
        if self.e.state == "idle":
            self.e.start_live()
        self._start("Going back", self._back, r.began)

    def _back(self, z: float) -> None:
        self._to({"z_fine": z})
        self.result = None


class _Scorer:
    """How good the images of each depth are, as two numbers of each: scorer(images) -> (of the first sets, of the second ones)."""

    def __init__(self, job: FocusFinder, kind: str):
        self.job, self.kind = job, kind
        self.noise_counts, self.lost, self.left_px = kind != REFERENCE, False, None  # lost: the reference is nowhere
        self._compare = self._match = None
        if kind == REFERENCE:
            finder = job.e.finder
            self._channels, self._m = finder._reference_channels(), finder.px_per_um
            self._compare = Comparer(finder.reference, self._m)

    def __call__(self, images: list) -> tuple[list, list]:
        if self.kind == REFERENCE:
            scores = self._alike(images)
        else:
            f = detail if self.kind == DETAIL else signal
            scores = [[f(s) for s in sets] for sets in images]
        one, two = np.array([s[0] for s in scores]), np.array([s[-1] for s in scores])
        if self.noise_counts and len(images) > 1 and one.mean() > 0 and two.mean() > 0:  # bleached a little in between
            two = two * one.mean() / two.mean()
        return one, two

    def _pictures(self, sets) -> list:
        """[set][half]"""
        scan = self.job._job["scan"]
        return [[Picture.of(h[self._channels], (scan.roi[0], scan.roi[1] + self.job._skip())) for h in halves] for halves in sets]

    def _alike(self, images) -> list:
        wait = self._wait
        pictures = [self._pictures(sets) for sets in images]
        turn = self._m is not None  # how a turned image looks is known only with the shape of a pixel
        if self._match is None:
            whole = [Picture(np.mean([h.images for halves in sets for h in halves], axis=0), sets[0][0].x0, sets[0][0].y0) for sets in pictures]
            seen = [wait(j) for j in [self._compare.coarse(p, ANGLES if turn else (0.0,)) for p in whole]]
            k = max(range(len(seen)), key=lambda i: seen[i].score * np.sqrt(seen[i].overlap))
            if not seen[k].clear:
                self.lost = True
                return [[float(s.score)] for s in seen]
            self._match = wait(self._compare.refine(whole[k], seen[k], turn))
            self.left_px = tuple(float(v) for v in self._match.shift)
        jobs = [[self._compare.likeness(halves, self._match) for halves in sets] for sets in pictures]
        return [[float(np.mean(wait(j))) for j in js] for js in jobs]

    def _wait(self, job):
        while True:
            try:
                return job.result(timeout=0.1)
            except TimeoutError:
                if self.job._cancelled():
                    raise Cancelled from None

    def close(self) -> None:
        if self._compare is not None:
            self._compare.close()
