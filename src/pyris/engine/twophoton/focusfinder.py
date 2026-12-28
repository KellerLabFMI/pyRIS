"""Finds the best depth around the present one. Experimental, and only on a setup that asks for it (focus_finder.offered).

An image with an optical section is sharp at every depth, so there is no single focus. What is looked for is one of three things:

  detail      where there is the most fine structure (1 to 4 pixels) that is more than noise
  signal      where the image is brightest
  reference   where it is most like the reference image of the chosen saved location. finder.py does this too, and x and y with it, but only with the stage

What moves is the piezo, if the setup has one (scanner.piezo), otherwise the fine z of the stage. The piezo visits all depths again and again in one live scan, as with piezo
layers, so that slow changes (bleaching, activity, drift) are the same at all of them, and the board gives the times. The order is up over every second depth
and down over the others: no step is longer than two depths. The lines during which the piezo moves are not looked at.

Two looks, the second one closer. At each depth there are two sets of images, one after the other: how well the two agree says whether there is a best
depth at all. Without one, and when it lies at the end of the range, the focus goes back to where it was. It goes back also if the images at the best depth
are not what the search has promised.

Safeguards. No program can see the objective and the sample, so nothing moves before a person has said how much free space there is below the objective:
  - Free space: entered for this place, in live view, never saved. What was used up by going deeper is taken off, also over several searches. It is void after a
    larger move, with another mouse, and at every start of pyRIS (clear_um, set_clear).
  - At most MOST_UM on each side, whatever the settings say. A range that does not fit is refused, not cut; only the voltages of the piezo are cut to piezo.limit_v.
  - The piezo needs its µm per volt and its direction (piezo.more_volts). Its way is added to the place of the stage: together they stay in the allowed travel.
    Counted are also a step that swings too far (SWING), and that the voltage can fall to 0 with the power of the computer.
  - A stage that moves while the piezo looks ends the search. Back is refused once the stage has moved.
  - After Stop, an error or the end of the scan the piezo is back where it was, and the stage stands still. A found offset is not kept in the profile, and the
    stage keeps that much more distance from the end of its travel (Stage.below_um).
The laser power is not changed, and there is no search during a recording.
"""

from __future__ import annotations

import math
import queue
import threading
import time
from dataclasses import dataclass, field, replace

import numpy as np

from ..journal import commands
from . import lens
from .register import ANGLES, Comparer, Picture, _blur, best_depth
from .scan import STEPS, ScanPlan, _check_piezo, make_plan
from .stage import depth
from .stagejob import Cancelled, StageJob, _ids

DETAIL, SIGNAL, REFERENCE = "detail", "signal", "reference"
PIEZO, STAGE = "piezo", "stage"
LEAST_DEPTHS, MOST_DEPTHS = 9, 21  # of the first look. From fewer the noise cannot be told
MOST_UM = 50.0  # on each side, also if the settings allow more
SWING = 0.25  # share of a step by which a piezo may go too far before it stands: added to the deepest place
PLACE_UM, PLACE_DEG = 500.0, 2.0  # moved farther than this, the free space below the objective is not known any more
DEEPER, HIGHER = "deeper", "higher"  # piezo.more_volts
CLOSER = 7  # depths of the second look, within 1.5 steps of the first one on both sides
LOOK_S = 15.0  # one look at all depths, about; active cells change within seconds, so many rounds are better than a few
LEAST_LINES = 64  # that are left without those in which the piezo moves
SURE, SURE_FEW = 6.0, 30.0  # SURE + SURE_FEW / (depths - 1) times the noise the best depth has to be better than the worst: noise alone gets there less than once in 500 searches
LEAST_GAIN = 0.05  # and by this share of it
STAYED_UM = 1.0  # the stage, while the piezo looks


@dataclass
class Found:
    kind: str
    unit: str  # µm | V, of all numbers here
    began: float  # where the focus was: volts of the piezo, or fine z
    best: float | None  # where it is now; None: it went back
    error: float = 0.0
    um_per_v: float | None = None  # more than 0: more volts are deeper
    words: str = ""  # why it went back
    table: list = field(default_factory=list)  # [depth, score] of the first look
    left_px: tuple | None = None  # reference: so far the image is beside it
    at: dict = field(default_factory=dict)  # the stage, at the end

    @property
    def moved(self) -> float:
        return 0.0 if self.best is None else self.best - self.began

    @property
    def deeper_um(self) -> float:
        """How far it is deeper than before; less than 0: higher."""
        return self.moved * (self.um_per_v or 1.0)

    def in_words(self) -> str:
        um = self.deeper_um
        return f"{abs(um):.1f} µm {DEEPER if um > 0 else HIGHER}" + (f" ({self.moved:+.2f} V)" if self.unit == "V" else "")


def detail(halves: np.ndarray) -> float:
    """Fine structure of all channels in two images of the same place [half, channel, line, pixel]. What only one of them has is noise, and does not count.
    Less than 0 if they have less in common than nothing: noise alone is as often below 0 as above, and has to look like noise."""
    fine, slow = _blur(halves.astype(np.float32), 1.0, 4.0)
    a, b = fine - slow
    energy = float((a * b).mean(axis=(-1, -2)).sum())
    return math.copysign(math.sqrt(abs(energy)), energy)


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
    noise = float(np.std(one - two, ddof=1)) / 2
    clear = np.isfinite(both).all() and (not noise_counts or gain > (SURE + SURE_FEW / (len(both) - 1)) * noise and gain > LEAST_GAIN * abs(float(both.max())))
    return best, float(error), bool(clear), "" if inside else "low" if k == 0 else "high"


@commands(name="focus finder", but=("poll", "moves", "um_per_v", "window", "most", "clear_um", "touches"))
class FocusFinder(StageJob):
    TITLE = "Finding the focus"

    def __init__(self, engine):
        super().__init__(engine)
        self.result: Found | None = None
        self._clear = None  # what a person has said: {"um", "depth", "at", "mouse"}, for the focus at this depth
        self._from_v = None  # offset of the piezo before the first search of this start
        self._give_up = False  # for poll(): end the scan
        self._unit, self._at = "", {}  # of the present search: "V" with the piezo, "µm" with the stage; where the stage stands
        self._want = None  # (makes the plan of a scan, whether it goes back after Stop, answer): for poll()

    # ------------------------------------------------------------------ settings
    @property
    def d(self) -> dict:
        return self.e.cfg["focus_finder"]

    def moves(self) -> str:
        """The piezo if there is one. Not for photon counting, which has no piezo layers."""
        cfg = self.e.cfg
        return STAGE if lens.present(cfg) or not cfg["scanner"].get("piezo") or self.e.flim else PIEZO

    def um_per_v(self) -> float | None:
        """More than 0: more volts are deeper. None: how far or in which direction the piezo goes is not entered."""
        v, way = self.e.cfg["piezo"]["um_per_v"], self.e.cfg["piezo"]["more_volts"]
        if way not in (DEEPER, HIGHER) or not v or not 0 < float(v) < math.inf:
            return None
        return float(v) if way == DEEPER else -float(v)

    def most(self) -> float:
        return min(MOST_UM, float(self.d["most_um"]))

    def window(self, reach: float) -> tuple[float, float]:
        """The volts of the piezo that are looked at: the range as far as it is allowed for the piezo."""
        home = float(self.e.cfg["acquisition"]["piezo_offset_v"])
        lo, hi = (float(v) for v in self.e.cfg["piezo"]["limit_v"])
        by = reach / abs(self.um_per_v())
        return max(lo, home - by), min(hi, home + by)

    # ------------------------------------------------------------------ free space below the objective
    def touches(self) -> bool:
        """Can the focus drive something into the sample? A focus lens has nothing that moves outside."""
        return not lens.present(self.e.cfg)

    def _depth(self) -> float | None:
        """Of the focus: stage and piezo. None: not known."""
        at = self.e.position()
        if "z_fine" not in at and "z_coarse" not in at:
            return None
        return depth(at) + float(self.e.cfg["acquisition"]["piezo_offset_v"]) * (self.um_per_v() or 0.0 if self.moves() == PIEZO else 0.0)

    def set_clear(self, um: float) -> None:
        """A person has looked: there are at least so many µm below the objective, now. 0: not known."""
        um = float(um)
        self._clear = None
        if um == 0:
            return
        if not 0 < um < math.inf:
            raise ValueError("The free space below the objective has to be more than 0 µm.")
        if self.busy:
            raise RuntimeError(f"{self.busy}: wait, or press Stop search.")
        if self.e.state != "live":  # until then the piezo may stand somewhere else
            raise RuntimeError("Start live view first, then look at the objective: the piezo goes to its offset only then.")
        deep = self._depth()
        if deep is None:
            raise RuntimeError("The place of the stage is not known, so pyRIS cannot tell when the free space is used up.")
        self._clear = {"um": um, "depth": deep, "at": self.e.position(), "mouse": self.e.mouse.mouse}

    def clear_um(self) -> float | None:
        """What is left of it. None: nobody has said it for this place."""
        c, deep = self._clear, self._depth()
        return None if c is None or deep is None else c["um"] - (deep - c["depth"])

    def _watch_clear(self) -> None:
        c = self._clear
        if c is None:
            return
        now = self.e.position()
        if self.e.mouse.mouse != c["mouse"] or now.keys() != c["at"].keys() \
                or any(abs(now[a] - v) > (PLACE_DEG if a == "rotation" else PLACE_UM) for a, v in c["at"].items()):
            self._clear = None
            self.e._msg("Find focus: this is another place, so the free space below the objective has to be entered again.")

    def _need_clear(self, um: float) -> None:
        """um: so much deeper than now the objective can get."""
        if not self.touches():
            return
        left = self.clear_um()
        if left is None:
            raise RuntimeError("Look at the objective, then enter how much free space there is below it.")
        if not um <= left:
            raise ValueError(f"The objective could get {um:.0f} µm deeper, but only {max(0.0, left):.0f} µm are free below it. Choose a smaller range, or look again "
                             "and enter the free space.")

    # ------------------------------------------------------------------ start
    def find(self, kind: str, reach: float) -> None:
        """reach: how far above and below the present depth to look, in µm."""
        e, moves, reach = self.e, self.moves(), float(reach)
        if kind not in (DETAIL, SIGNAL, REFERENCE):
            raise ValueError(f"{kind!r} is not {DETAIL}, {SIGNAL} or {REFERENCE}.")
        if not 0 < reach <= self.most():  # nor what is not a number
            raise ValueError(f"The range has to be more than 0 and at most ± {self.most():g} µm (Settings, Find focus).")
        if kind == REFERENCE and e.finder.reference is None:
            raise RuntimeError("Choose a saved location with an image first.")
        self._free(moves)
        look = self._piezo_look if moves == PIEZO else self._stage_look
        (self._check_piezo if moves == PIEZO else self._check_stage)(reach)
        self.result, self._give_up = None, False
        if moves == PIEZO and self._from_v is None:
            self._from_v = float(e.cfg["acquisition"]["piezo_offset_v"])
        if e.state == "idle":
            e.start_live()
        self._unit, self._at = "V" if moves == PIEZO else "µm", e.position()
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
        cfg = self.e.cfg
        if int(cfg["acquisition"]["layers"]) != 1:
            raise RuntimeError("The piezo makes layers now. Set Piezo layers to 1 first.")
        if not self.um_per_v():
            raise RuntimeError("Nobody knows how far and in which direction the piezo moves the objective: enter both in Settings, Scanner (piezo.um_per_v, "
                               "piezo.more_volts).")
        lo, hi = self.window(reach)
        if hi - lo < 0.02:
            raise RuntimeError("The piezo has no room here (piezo.limit_v).")
        self._check_deepest(lo, hi)
        self._check_highest((hi - lo) * abs(self.um_per_v()))
        self._plan(self._depths(lo, hi))

    def _check_deepest(self, lo: float, hi: float) -> None:
        """Between these voltages, in steps that may swing too far, or without any voltage: is there space, and is it inside the travel of the stage?"""
        cfg, per_v, home = self.e.cfg, self.um_per_v(), float(self.e.cfg["acquisition"]["piezo_offset_v"])
        ends = [float(v) for v in cfg["piezo"]["limit_v"]]
        swing = SWING * (hi - lo) * abs(per_v)
        self._need_clear(max(*((v - home) * per_v for v in (lo, hi)), 0.0) + swing if per_v > 0 else max((lo - home) * per_v + swing, -home * per_v))
        # it is not known where the piezo stood when the travel was measured: counted from its highest place, so never too little
        deepest = max((v - top) * per_v for v in (lo, hi, *((0.0,) if per_v < 0 else ())) for top in ends) + swing
        self._inside(self._travel_of_z(), deepest)

    def _travel_of_z(self) -> dict:
        """Of fine z, with both ends. Without them, or without the place, nobody knows where the stage is in its travel."""
        e = self.e
        if "z_fine" not in e.position():
            raise RuntimeError("The place of the stage is not known, so pyRIS cannot tell how deep the objective gets.")
        travel = e.links["stage"].driver.d["axes"]["z_fine"]
        if travel.get("min") is None or travel.get("max") is None:
            raise RuntimeError("The allowed travel of fine z is not entered (Settings, Stage).")
        return travel

    def _inside(self, travel: dict, deeper_um: float) -> None:
        z = self.e.position()["z_fine"]
        if not float(travel["min"]) <= z <= float(travel["max"]) - deeper_um:
            raise ValueError(f"Fine z is at {z:.0f} µm, and with the piezo the objective could get as deep as {z + deeper_um:.0f} µm. The allowed travel of the stage ends at "
                             f"{float(travel['max']):.0f} µm.")

    def _check_stage(self, reach: float) -> None:
        e = self.e
        z, driver = e.position().get("z_fine"), e.links["stage"].driver
        if z is None:
            raise RuntimeError("The stage has no fine z axis.")
        self._travel_of_z()
        play = float(e.cfg["stage"]["backlash_um"])
        self._need_clear(reach + driver._beyond("z_fine") + float(e.cfg["stage"]["tolerance"]))
        driver.check({"z_fine": z - reach - play})
        driver.check({"z_fine": z + reach})
        first = getattr(driver, "first_use", None)
        most = first.most("um") if first else None
        if most is not None and 2 * reach + play > most:
            raise ValueError(f"No search with the stage yet. {first.why('um')}")
        self._check_highest(reach + play)

    # ------------------------------------------------------------------ scans: started in poll(), in the thread that also starts and stops the others
    def _keep_distance(self) -> None:
        """The stage does not know the piezo: it has to stay above the end of its travel by as much as a search has brought the objective deeper."""
        e, per_v = self.e, self.um_per_v()
        now = float(e.cfg["acquisition"]["piezo_offset_v"])
        stage = e.links["stage"].driver if "stage" in e.links else None
        if stage is not None:  # it is open
            stage.below_um = max(0.0, (now - self._from_v) * per_v) if per_v and self._from_v is not None else 0.0
        if self.result is not None and self.result.unit == "V" and self.result.best is not None and now == self.result.best:
            e.cfg["_piezo_from_v"] = self._from_v  # for the profile
        elif not self.busy:
            e.cfg["_piezo_from_v"] = None

    def poll(self) -> None:
        self._watch_clear()
        self._keep_distance()
        if self._give_up:
            self._give_up = False
            self.e.stop()
        want, self._want = self._want, None
        if want is None:
            return
        make, back, answer = want
        e = self.e
        try:
            if e.state == "live" and e.job is self._job and not self._job["stop"].is_set() and (back or not self._cancel.is_set()):
                self._job = e._start_live(make())
            else:
                raise Cancelled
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
            self._keep_distance()
            scan, plan = self.e.plan()
            if scan is None:
                raise RuntimeError(" ".join(plan.errors))
            return scan
        self._scan(make, back)

    def _cancelled(self) -> bool:
        if self._job["errors"] and not self._job.get("stopped"):
            raise RuntimeError(self._job["errors"][0])
        if self._unit == "V" and self._stage_moved(self._at):
            raise RuntimeError("The stage was moved during the search, so it has ended. Try again.")
        return super()._cancelled()

    def _stage_moved(self, since: dict) -> bool:
        now = self.e.position()
        return now.keys() != since.keys() or any(abs(now[a] - v) > STAYED_UM for a, v in since.items())

    def _halt(self) -> None:
        if self._unit == "µm":
            super()._halt()

    def _depths(self, lo: float, hi: float) -> np.ndarray:
        """Of the first look, in volts."""
        n = int(np.clip(round((hi - lo) * abs(self.um_per_v()) / float(self.d["step_um"])) + 1, LEAST_DEPTHS, MOST_DEPTHS))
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
        return max(fly, int(self.e.cfg["piezo"]["retrace_lines"])) if self._unit == "V" else fly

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
        e, piezo = self.e, self._unit == "V"
        at = self._at
        home = float(e.cfg["acquisition"]["piezo_offset_v"]) if piezo else at["z_fine"]
        found = Found(kind, "V" if piezo else "µm", home, None, um_per_v=self.um_per_v() if piezo else None)
        scorer = _Scorer(self, kind)
        try:
            try:
                if piezo:
                    depths = self._depths(*self.window(reach))
                else:
                    depths = np.linspace(home - reach, home + reach, int(np.clip(round(2 * reach / float(self.d["step_um"])) + 1, LEAST_DEPTHS, MOST_DEPTHS)))
                self._search(found, depths, scorer, look)
            finally:
                scorer.close()
        except BaseException as error:  # Stop too: the stage stands still then
            if piezo:
                e.cfg["acquisition"]["piezo_offset_v"] = home
                if not self._job["stop"].is_set():
                    try:
                        self._stand(home, back=True)
                    except Cancelled:  # everything was stopped just now
                        pass
                    except BaseException:  # the end of the scan brings it back too
                        self._give_up = True
            elif not isinstance(error, Cancelled):
                self._go_home({"z_fine": home}, ("z_fine",))
            raise
        if found.best is None:
            self.busy = "Going back"
            self._stand(home, back=True) if piezo else self._to({"z_fine": home})
        found.at = e.position() if piezo else e.links["stage"].do(lambda d: d.follow(), quiet=True).result(timeout=10)
        self.result = found
        e._msg(f"Find focus ({kind}): " + (f"{found.in_words()} than it was, ± {found.error:.2g} {found.unit}" if found.best is not None else
                                           f"back to where it was. {found.words}"))

    def _search(self, found: Found, depths, scorer, look) -> None:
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
            got = np.mean(scorer(self._piezo_look([best, best])))  # as layers, so that Stop brings it back
        else:
            self._to({"z_fine": best})
            got = np.mean(scorer([[self._lines(self._grab_halves(2 * self._frames(self._job["scan"].scan_rate_hz)))]])[0])
        scores = [s for _, s in found.table]
        if got < (max(scores) + min(scores)) / 2:
            found.words = "At the best depth the image was not as good as in the search. Did the animal move? Try again."
        else:
            if self._cancelled():
                raise Cancelled
            if piezo:
                self._stand(best, back=True)
            found.best, found.left_px = best, scorer.left_px

    @staticmethod
    def _end_words(end: str, found: Found) -> str:
        return "lower" if (end == "high") == ((found.um_per_v or 1.0) > 0) else "upper"

    # ------------------------------------------------------------------ back
    def back(self) -> None:
        """To where the focus was before the last search."""
        r = self.result
        if r is None or r.best is None:
            raise RuntimeError("There is no search to take back.")
        self._free(PIEZO if r.unit == "V" else STAGE)
        if self._stage_moved(r.at) or r.unit == "V" and float(self.e.cfg["acquisition"]["piezo_offset_v"]) != r.best:
            raise RuntimeError("The stage or the piezo was moved since the search, so the depth from before may be too deep now.")
        self._need_clear((1 + SWING) * max(0.0, -r.deeper_um))
        self._unit, self._at = r.unit, r.at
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
