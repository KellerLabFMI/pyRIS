"""Size of a pixel in µm, from moves of the stage: along x and back to the start, along y and back, and if wanted in z.

The user makes the moves, or pyRIS does if it has control of the stage (`alone`). For the user, pyRIS says which move comes next, reads where the
stage is, and takes an image at each place. This also works while moving the stage with pyRIS is locked: a real stage gives no position then, and the
user enters how far it was moved.

  alone    all of it, with moves by pyRIS
  begin    the first image, at the start
  image    the stage has been moved as `wanted` says: the image there. If it cannot be used, the same move is still wanted
  use      the measured size is used from now on
  enter    the user knows the size, x and y: it is used from now on

z has no pixels: the position of the stage is the measure there. The move in z shows how far the image goes sideways with depth.
`Calibrate` (finder.py) is a shorter way for x and y, for finding a reference again.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from ... import drivers
from ..journal import commands
from .placeimage import PlaceImage, _same
from .register import Picture, find
from .scan import RESONANT
from .stage import depth
from .stagejob import Cancelled, pixel_um
from .zlayout import keep_for_zoom

MOVES = ("x", "x back", "y", "y back", "z")  # after the image at the start
LEAST_PX = 5  # an image that has moved by less says too little
ENOUGH, HOME = 0.5, 0.25  # shares of the distance: so far at least, and so near to the start again
ASIDE_UM = 5.0  # in z during the moves in x and y
EXACT = 0.02  # error of the size, at least: the distances of the stage, and an image that is not equally large everywhere
APART = 0.05  # an error above this is worth a warning
MEASURED, ENTERED, SETUP = "measured", "entered", "setup"  # where the size in use comes from


@dataclass(frozen=True)
class Shot:
    picture: Picture
    at: dict  # as the controller counts; empty: it gives no position
    far: float  # µm as entered, if it gives none
    shift: np.ndarray  # px, against the image at the start


@dataclass(frozen=True)
class Result:
    um_per_px: tuple  # x, y
    error: float  # share of it
    apart_um: float  # after a return the image was so far from the start, beyond what the stage says
    px_per_um: list | None  # 2 x 2, how the image moves with the stage; None: without positions nobody knows which way it went
    rotation: float
    sideways: tuple | None = None  # µm in x and y, for 1 µm deeper; without positions: for 1 µm in z
    z_um: float = 0.0  # moved for it

    @property
    def good(self) -> bool:
        return self.error <= APART


@dataclass
class Course:
    """One measurement."""
    by_um: dict  # {"x", "y"}
    z_um: float  # 0: without z
    scan: tuple
    alone: bool = False  # pyRIS makes the moves
    ended: bool = False  # given up
    shots: list = field(default_factory=list)


@commands(name="pixel_size", but=("moved", "in_use", "sideways"))
class PixelSize(PlaceImage):
    TITLE = "Measuring the size of a pixel"

    def __init__(self, engine):
        super().__init__(engine)
        self.course: Course | None = None
        self.result: Result | None = None
        self.used = False

    # ------------------------------------------------------------------ what is seen
    @property
    def reads(self) -> bool:
        """The stage says where it is."""
        return {"x", "y"} <= set(self.e.position())

    @property
    def wanted(self) -> str:
        """The move that the user makes next (MOVES); empty: none."""
        c = self.course
        if c is None or not c.shots or c.alone or c.ended:
            return ""
        return self._next_move()

    def _next_move(self) -> str:
        c = self.course
        left = MOVES[len(c.shots) - 1:] if c.z_um else MOVES[len(c.shots) - 1:-1]
        return left[0] if left else ""

    def moved(self) -> dict:
        """From the start, in µm: x, y and z (deeper: larger). Empty: not known."""
        c = self.course
        return self._from_start(self.e.position()) if c is not None and c.shots and c.shots[0].at and self.reads else {}

    def _from_start(self, at: dict) -> dict:
        start = self.course.shots[0].at
        return {"x": at["x"] - start["x"], "y": at["y"] - start["y"], "z": depth(at) - depth(start)}

    def in_use(self) -> tuple[list, str]:
        """(size of a pixel in x and y, where it comes from: MEASURED, ENTERED or SETUP)."""
        um = self.e.finder.um_per_px()
        if not um:
            return [float(v) for v in self.e.cfg["scan"]["um_per_px"]], SETUP
        return um, ENTERED if "size_entered" in self.e.map.calibration else MEASURED

    def sideways(self) -> tuple | None:
        """(µm in x, in y for 1 µm in z, whether it is known that this is deeper), as measured now or before. None: never."""
        r = self.result
        if r is not None and r.sideways is not None:
            return *r.sideways, r.px_per_um is not None
        kept = self.e.map.calibration.get("sideways")
        return (*kept, True) if kept else None

    # ------------------------------------------------------------------ what the user does
    def begin(self, x_um: float, y_um: float, z_um: float = 0.0) -> None:
        """How far the user will move the stage. z_um 0: not at all in z."""
        if min(x_um, y_um) <= 0 or z_um < 0:
            raise ValueError("Enter how far the stage will be moved.")
        self._ready()
        self.course, self.result, self.used = Course({"x": float(x_um), "y": float(y_um)}, float(z_um), self._scan_now()), None, False
        self._start("Taking the image at the start", self._first)

    def alone(self, x_um: float, y_um: float, z_um: float = 0.0) -> None:
        """pyRIS makes the moves: x and y to larger numbers, fine z up, away from the tissue. It ends where it began."""
        if min(x_um, y_um) <= 0 or z_um < 0:
            raise ValueError("Enter how far the stage will be moved.")
        e, by = self.e, {"x": float(x_um), "y": float(y_um)}
        e._stage_free()
        at, low = e.position(), e.cfg["stage"]["backlash_um"]
        if not {"x", "y"} <= set(at):
            raise RuntimeError("The stage has no x and y axis.")
        if z_um and "z_fine" not in at:
            raise RuntimeError("The stage has no fine z axis.")
        for a in ("x", "y"):  # refused before anything moves
            e.links["stage"].driver.check({a: at[a] + by[a]})
            e.links["stage"].driver.check({a: at[a] - float(low)})
        if z_um:
            e.links["stage"].driver.check({"z_fine": at["z_fine"] - z_um - float(low)})
        self._ready()
        self.course, self.result, self.used = Course(by, float(z_um), self._scan_now(), True), None, False
        self._start("Taking the image at the start", self._all)

    def image(self, far_um: float | None = None) -> None:
        """far_um: how far the user has moved the stage for this. Counts only if the stage does not say it."""
        if not self.wanted:
            raise RuntimeError("First press Move by hand.")
        self._ready()
        if self._scan_now() != self.course.scan:
            raise RuntimeError("The imaging region, the layers or the layer on screen are not those of the first image. Start again.")
        out = "back" not in self.wanted
        if not self.course.shots[0].at and out and not (far_um or 0) > 0:
            raise ValueError("Enter how far the stage was moved.")
        self._start("Taking the image", self._next, float(far_um or 0.0) if out else 0.0)

    def give_up(self) -> None:
        self.cancel()
        self.result, self.used = None, False
        if self.course is not None:
            self.course.ended = True
        if not self.busy:
            self.error = ""

    def use(self) -> None:
        """For everything that is recorded from now on, and for files of Iris at the zoom that pyRIS images with."""
        r = self.result
        if r is None:
            raise RuntimeError("Nothing was measured yet.")
        if self.e.state == "recording":
            raise RuntimeError("Not possible during a recording.")
        if r.px_per_um is not None:
            self.e.map.set_calibration(r.px_per_um, r.rotation)
        else:
            self.e.map.set_pixel_size(r.um_per_px)
        if r.sideways is not None and r.px_per_um is not None:
            self.e.map.set_sideways(r.sideways)
        self._for_files(r.um_per_px)
        self.used = True

    def enter(self, x_um: float, y_um: float) -> None:
        """The user knows the width and the height of a pixel. Find reference keeps what it has measured."""
        if min(x_um, y_um) <= 0:
            raise ValueError("Enter the width and the height of a pixel.")
        if self.e.state == "recording":
            raise RuntimeError("Not possible during a recording.")
        if self.busy or self.wanted:
            raise RuntimeError("The size is being measured: wait, or press Cancel.")
        self.e.map.set_pixel_size((x_um, y_um), entered=True)
        self._for_files((x_um, y_um))
        self.used = False

    def _for_files(self, um) -> None:
        cfg = self.e.cfg
        s = cfg["scanner"]
        if cfg["scan"]["mirrors"] == RESONANT and not drivers.is_simulated(cfg, "scanner"):
            # Iris gives the same two numbers in its .ini: volts of the resonant scanner, and from the lowest to the highest of the y galvo
            volts = float(s["resonant_amplitude_v"]), abs(float(s["galvo_v"][1]) - float(s["galvo_v"][0]))
            keep_for_zoom(cfg["stack3d"], (*volts, int(cfg["scan"]["pixels"]), int(cfg["scan"]["lines"])), um)

    # ------------------------------------------------------------------ images
    def _ready(self) -> None:
        e = self.e
        if e.state == "recording":
            raise RuntimeError("Not possible during a recording.")
        e._not_finding()
        e._not_calibrating()
        e._need("scanner", "digitizer", *(() if e.stage_locked else ("stage",)))  # locked, a real one is not even opened
        if e.on_the_way:
            raise RuntimeError("The stage is still on its way: wait until it has arrived.")
        if e.state == "idle":
            e.start_live()
        elif not self.possible:
            raise RuntimeError("This needs the live view of the full field." if e.state == "live" else f"Not possible now ({e.state}).")

    def _scan_now(self) -> tuple:
        scan = self.e.job["scan"]
        return scan.roi, scan.full, scan.layers, self.e.layer

    def _shot(self) -> tuple[Picture, dict]:
        """The mean image of one second, and where the stage was. It rests before, and is still there afterwards."""
        frames = max(20, int(self._job["scan"].look_rate_hz))
        if not self.reads:
            return self._both(self._grab(frames)), {}
        at = self._rest(float("inf"))
        picture = self._both(self._grab(frames))
        if not _same(at, self._read()[0]):
            raise RuntimeError("The stage has moved while the image was taken. Take it again.")
        return picture, at

    def _first(self) -> None:
        c = self.course
        picture, at = self._shot()
        c.shots.append(Shot(picture, at, 0.0, np.zeros(2)))

    def _all(self) -> None:
        c, home = self.course, self.e.position()
        axes = [a for a in ("x", "y", "z_fine") if a in home and (a != "z_fine" or c.z_um)]
        try:
            self._to({a: home[a] for a in ("x", "y")})  # from the same side as every place after it
            self._first()
            while move := self._next_move():
                axis, back = move.split()[0], "back" in move
                self.busy = f"Move {len(c.shots)} of {5 if c.z_um else 4}: " + (f"back to the start in {axis}" if back else f"along {axis}")
                self._to({"z_fine": home["z_fine"] - c.z_um} if axis == "z" else {axis: home[axis] + (0 if back else c.by_um[axis])})
                self._next(0.0)
            if c.z_um:
                self.busy = "Back to the start"
                self._to({"z_fine": home["z_fine"]})
        except BaseException:
            if not self._cancelled():  # after Stop it stands still
                self._go_home(home, axes)
            raise

    def _halt(self) -> None:
        if self.course is not None and self.course.alone:
            self.e.halt_stage()

    def _next(self, far: float) -> None:
        c, move = self.course, self._next_move()
        picture, at = self._shot()
        if bool(at) != bool(c.shots[0].at):
            raise RuntimeError("The stage gives its position only for a part of the images. Start again.")
        if at:
            self._check_place(move, at)
        self.busy = "Comparing the images"
        m = find(c.shots[0].picture, picture, turn=False)
        if not m.clear:
            raise RuntimeError("The tissue looks too different at this depth: use a smaller move in z." if move == "z" else
                               "The place of the first image is not found in this one. Use a smaller distance, a place with more to see, or more light.")
        shift = np.asarray(m.shift, float)
        far_px, last = float(np.hypot(*shift)), float(np.hypot(*c.shots[-1].shift))
        if move in ("x", "y") and far_px < LEAST_PX:
            raise RuntimeError(f"The image has moved by only {far_px:.1f} pixels: move the stage farther.")
        if not at and "back" in move and far_px > HOME * last:
            raise RuntimeError(f"The image is not back at the start yet: {far_px:.0f} pixels are left of {last:.0f}.")
        if self._cancelled():
            raise Cancelled
        shots = [*c.shots, Shot(picture, at, far, shift)]
        if len(shots) >= MOVES.index("y back") + 2:
            self.result = work_out(shots)  # raises if the moves do not fit together: then this one is still wanted
            r = self.result
            self.e._msg(f"A pixel is {r.um_per_px[0]:.3f} x {r.um_per_px[1]:.3f} µm, measured with the stage")
        c.shots = shots

    def _check_place(self, move: str, at: dict) -> None:
        d, start = self._from_start(at), self.course.shots[0].at
        if abs(at.get("rotation", 0.0) - start.get("rotation", 0.0)) > 0.1:
            raise RuntimeError("The stage was turned since the first image. Turn it back, or start again.")
        if move == "z":
            if abs(d["z"]) < ENOUGH * self.course.z_um:
                raise RuntimeError(f"The stage has moved {abs(d['z']):.1f} µm in z: {self.course.z_um:g} µm are wanted.")
            return
        axis = move[0]
        other, by = "y" if axis == "x" else "x", self.course.by_um[axis]
        if abs(d["z"]) > ASIDE_UM:
            raise RuntimeError(f"The depth is not that of the first image: {abs(d['z']):.1f} µm {'deeper' if d['z'] > 0 else 'higher'}.")
        if abs(d[other]) > HOME * by:
            raise RuntimeError(f"The stage is {abs(d[other]):.1f} µm away from the start in {other}: move it back there first.")
        if "back" in move and abs(d[axis]) > HOME * by:
            raise RuntimeError(f"The stage is not back yet: {abs(d[axis]):.1f} µm are left in {axis}.")
        if "back" not in move and abs(d[axis]) < ENOUGH * by:
            raise RuntimeError(f"The stage has moved {abs(d[axis]):.1f} µm in {axis}: {by:g} µm are wanted.")


def work_out(shots: list) -> Result:
    """From the images at the start, after x, x back, y, y back, and perhaps after z."""
    start, x, back, y, home = shots[:5]
    read = bool(start.at)

    def far(shot) -> np.ndarray:
        return np.array([shot.at[a] - start.at[a] for a in ("x", "y")])
    if read:  # each move against the middle of the two images at the start around it: a steady drift does not count
        px = np.column_stack([m.shift - (a.shift + b.shift) / 2 for a, m, b in ((start, x, back), (back, y, home))])
        um = np.column_stack([far(m) - (far(a) + far(b)) / 2 for a, m, b in ((start, x, back), (back, y, home))])
    else:  # the user can have come back to a place a little beside the start: against the image before
        px = np.column_stack([x.shift, y.shift - back.shift])
        um = np.diag([x.far, y.far])
    m = px @ np.linalg.inv(um)
    if abs(np.linalg.det(m)) < 0.2 * np.prod(np.linalg.norm(m, axis=0)):
        raise RuntimeError("Both moves have moved the image in the same direction: move the stage along x first, then along y.")
    to_um = np.linalg.inv(m)
    left = [to_um @ s.shift - (far(s) if read else 0) for s in (back, home)]
    apart = max(float(np.hypot(*v)) for v in left)
    shortest = min(np.linalg.norm(um, axis=0))
    error = max(EXACT, apart / shortest if read else 0.0, 1 / min(np.linalg.norm(px, axis=0)))
    out = Result(tuple(pixel_um(m)), float(error), apart, m.tolist() if read else None, float(start.at.get("rotation", 0.0)))
    if len(shots) < 6:
        return out
    deep = shots[5]
    if read:
        dz = depth(deep.at) - depth(start.at)
        aside = to_um @ (deep.shift - home.shift) - (far(deep) - far(home))
    else:
        dz, aside = deep.far, to_um @ (deep.shift - home.shift)
    return Result(**{**vars(out), "sideways": tuple(float(v) for v in aside / dz), "z_um": abs(float(dz))})
