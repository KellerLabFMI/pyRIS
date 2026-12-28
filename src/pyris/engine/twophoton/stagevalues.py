"""What has to be entered for the axes of the stage, found by moving it by hand: motor, counts and steps per µm (rotation: per degree), direction of z,
and the allowed travel. pyRIS moves nothing. The user moves one axis with the control box, and pyRIS reads what each motor of the controller counts.

  begin(axis, "counts")  reads the start; then `read` after a known distance, and after the way back
  begin(axis, "travel")  then `read` at the one end that is safe, and at the other
  begin(axis, "zero")    reads all motors; then `read` after the controller was switched off and on
  use                    enters what was found in the settings, for the next start

Reading is sending too. While the control box may send on the same serial line (devices.locked), each reading needs the word of the user that nobody
touches the box at that moment and that Iris is closed. The box may stay connected: its display asks for the position, as it did beside Iris. A reading
counts only if the next one gives the same, so an answer that was garbled, or meant for the display, is not taken.

Not to be found this way: which direction of x, y and the rotation should have the larger numbers (free to choose), and what the controller does not count.
"""

from __future__ import annotations

import copy
import threading
from dataclasses import dataclass, field, replace

from ... import drivers
from ..config import save_overrides
from ..journal import commands
from .devices import locked

NEAR, ALIKE = 0.05, 0.002  # share by which a measurement may differ from what is entered and still confirm it: counts, and steps for each count
LEAST = 100  # counts: a move that is shorter says too little
STILL = 3  # counts, between two readings of a stage that stands
ALONE = 0.05  # share of the move: another motor that moved by more was moved too
GOOD = 0.02  # way there and way back differ by less
SAME = 50  # counts: after the controller was off
NEXT = {"counts": ("start", "away", "back"), "travel": ("one end", "other end"), "zero": ("before", "after")}
HANDS_OFF = ("Reading sends to the controller too. First take the hands off the control box and close Iris, so that nothing gives the stage an order "
             "meanwhile. Then say so here.")
AT_END = "At the very end of its travel a motor tells none: move it back a little, then read again."
READINGS = 4  # at most, until two in a row agree


@dataclass(frozen=True)
class Found:
    """Of one axis. What is None was not measured."""
    motor: int
    counts: float
    invert: bool
    error: float = 0.0  # share by which the way there and the way back differ
    low: float | None = None
    high: float | None = None
    steps: float | None = None  # as counts; negative if the motor counts against its encoder
    confirms: bool = False  # what was entered, whose numbers it has: they are more exact than a distance measured by hand


@dataclass
class Course:
    axis: str
    kind: str  # NEXT
    readings: list = field(default_factory=list)  # motor: counts of the encoder
    steps: list = field(default_factory=list)  # of the same readings, motor: steps that were ordered, or None
    by: float = 0.0  # µm or degrees, as the user measured it


def scale(axis: str, readings: list[dict], by: float, invert: bool) -> Found:
    """From the readings at the start, after `by` µm or degrees, and back at the start. z was moved up."""
    if not by > 0:
        raise ValueError("Enter how far it was moved.")
    start, away = readings[:2]
    went = {m: away[m] - start[m] for m in start}
    motor = max(went, key=lambda m: abs(went[m]))
    if abs(went[motor]) < LEAST:
        raise ValueError(f"No motor counted more than {abs(went[motor])}. Move it farther, then read again.")
    others = [str(m) for m, v in went.items() if m != motor and abs(v) > max(LEAST / 10, ALONE * abs(went[motor]))]
    if others:
        raise ValueError(f"More than one motor moved ({motor} and {', '.join(others)}). Begin again, and move one axis only.")
    if axis in ("z_fine", "z_coarse"):
        invert = went[motor] > 0  # up is to smaller numbers: z is depth
    ways = [abs(went[motor])]
    if len(readings) > 2:
        ways.append(abs(away[motor] - readings[2][motor]))
        if abs(readings[2][motor] - start[motor]) > abs(went[motor]) / 2:
            raise ValueError("It is not back at the start yet.")
    mean = sum(ways) / len(ways)
    return Found(motor, round(mean / by, 4), invert, (max(ways) - min(ways)) / mean)


def same(one: dict, other: dict) -> bool:
    """Two readings, motor: (encoder, steps or None), of a stage that stands."""
    return one.keys() == other.keys() and all((a is None) == (b is None) and (a is None or abs(a - b) <= STILL)
                                              for m in one for a, b in zip(one[m], other[m]))


def steps_of(motor: int | None, start: tuple, away: tuple) -> float | None:
    """Steps that the motor was ordered for each count of its encoder; pyRIS reads counts and orders steps. Negative: they run against each other. None: the
    controller does not tell its steps. start, away: (counts of the encoders, steps). motor None: none was found by its encoder."""
    went = {m: away[1][m] - start[1][m] for m in start[1] if start[1][m] is not None and away[1].get(m) is not None}
    if motor is None:
        blind = [m for m, v in went.items() if abs(v) >= LEAST and abs(away[0][m] - start[0][m]) < STILL]
        if blind:
            raise ValueError(f"Motor {blind[0]} moved by {abs(went[blind[0]])} steps, but its encoder counts nothing. pyRIS cannot use this axis yet.")
        return None
    if motor not in went:
        return None
    if abs(went[motor]) < STILL:
        raise ValueError(f"Motor {motor} was turned, but not by the controller. Move it with the control box, not at its knob.")
    return went[motor] / (away[0][motor] - start[0][motor])


@commands(name="stage_values", but=("entered", "travel"))
class StageValues:
    def __init__(self, engine):
        self.e = engine
        self.course: Course | None = None
        self.found: Found | None = None
        self.zero = ""  # what came out: same, moved
        self.busy, self.error, self.used = "", "", False
        self._thread = None

    # ------------------------------------------------------------------ what is seen
    @property
    def wanted(self) -> str:
        """What is read next (NEXT); empty: nothing."""
        c = self.course
        return NEXT[c.kind][len(c.readings)] if c is not None and len(c.readings) < len(NEXT[c.kind]) else ""

    def entered(self, axis: str) -> dict:
        """As it will be at the next start."""
        return {**self.e.cfg, **(self.e.cfg.get("_pending") or {})}["stage"]["axes"][axis]

    def travel(self, axis: str) -> tuple | None:
        """What a measurement of the travel needs: (motor, counts, invert)."""
        x = self.entered(axis)
        return (int(x["motor"]), float(x["counts"]), bool(x.get("invert"))) if x.get("motor") is not None and x.get("counts") else None

    # ------------------------------------------------------------------ what the user does
    def begin(self, axis: str, kind: str, hands_off: bool = False) -> None:
        self._ready(hands_off or kind == "travel")  # which reads nothing yet: the user goes to the first end
        if kind == "travel" and self.travel(axis) is None:
            raise RuntimeError("First measure the counts of this axis and enter them.")
        self.course, self.found, self.zero, self.used = Course(axis, kind), None, "", False
        if kind == "travel":
            self.error = ""
        else:
            self._start()

    def read(self, by: float = 0.0, hands_off: bool = False) -> None:
        """The stage was moved as `wanted` says. by: how far, for "away"."""
        if not self.wanted:
            raise RuntimeError("Nothing is being measured.")
        self._ready(hands_off)
        if self.wanted == "away":
            if not by > 0:
                raise ValueError("Enter how far it was moved.")
            self.course.by = float(by)
        self._start()

    def give_up(self) -> None:
        if self.busy:
            raise RuntimeError("Wait until it is read.")
        self.course, self.found, self.error, self.zero = None, None, "", ""

    def use(self) -> None:
        """In the settings, for the next start. The travel that was entered for other counts is taken out: without one the stage is not opened."""
        c, f = self.course, self.found
        if c is None or f is None or self.busy:
            raise RuntimeError("Nothing was measured.")
        if self.e.state in ("recording", "calibrating"):
            raise RuntimeError("Not during a recording or calibration.")
        now = {**self.e.cfg, **(self.e.cfg.get("_pending") or {})}
        stage = copy.deepcopy(now["stage"])
        for a, x in stage["axes"].items():
            if a != c.axis and x.get("motor") is not None and int(x["motor"]) == f.motor:
                raise RuntimeError(f"Motor {f.motor} is entered for {a.replace('_', ' ')} already. Correct that first.")
        x = stage["axes"][c.axis]
        if c.kind == "counts" and self.travel(c.axis) != (f.motor, f.counts, f.invert):
            x.update(min=None, max=None)
        x.update(motor=f.motor, counts=f.counts, invert=f.invert)
        if c.kind == "counts":
            x["steps"] = f.steps
        if f.low is not None:
            x.update(min=f.low, max=f.high)
        save_overrides(self.e.cfg, {"stage": stage})
        self.e.cfg.setdefault("_pending", {})["stage"] = stage
        self.used = True

    def join(self, timeout=None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    # ------------------------------------------------------------------ reading
    def _ready(self, hands_off: bool) -> None:
        if self.busy:
            raise RuntimeError("Wait until it is read.")
        if self.e.state != "idle" or self.e.busy_with:
            raise RuntimeError("Stop the live view first.")
        if locked(self.e.cfg) and not hands_off:
            raise RuntimeError(HANDS_OFF)

    def _start(self) -> None:
        self.busy, self.error = "Reading what the motors count", ""
        self._thread = threading.Thread(target=self._run, name="stage values", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        try:
            self._take(*self._still())
        except Exception as error:
            self.error = str(error) or type(error).__name__
        finally:
            self.busy = ""

    def _counts(self) -> dict:
        link, axis = self.e.links["stage"], self.course.axis
        if link.connected:
            return link.do(lambda d: d.of_axis(axis).counts(), quiet=True).result(timeout=20)
        cfg = self._cfg_of(axis)
        return drivers.named(cfg, "stage").counts_once(cfg)

    def _cfg_of(self, axis: str) -> dict:
        """The settings of the controller of this axis alone."""
        return drivers.each_stage(self.e.cfg)[-1 if axis == "z_fine" else 0]

    def _still(self) -> tuple[dict, dict]:
        """(encoders, steps). Two readings in a row that agree: the stage stands, and no answer was garbled or meant for the display of the box."""
        before, any_answer = None, False
        for _ in range(READINGS):
            now = self._counts()
            any_answer = any_answer or bool(now)
            if now and before and same(before, now):
                return tuple({m: v[k] for m, v in now.items()} for k in (0, 1))
            before = now
        if not any_answer:
            raise RuntimeError("No motor answered. Is the controller on, and connected to this computer?")
        raise RuntimeError("The readings did not agree: the stage moves, or something else is sending. Wait until it stands still, then read again.")

    def _confirmed(self, f: Found) -> Found:
        x = self.entered(self.course.axis)
        if x.get("motor") is None or int(x["motor"]) != f.motor or not x.get("counts") or not x.get("steps"):
            return f
        counts, steps = float(x["counts"]), float(x["steps"])
        if abs(f.counts / counts - 1) > NEAR or abs((f.steps / f.counts) / (steps / counts) - 1) > ALIKE:
            return f
        return replace(f, counts=counts, steps=steps, confirms=True)

    def _by_the_maker(self, f: Found) -> Found:
        """A controller that always counts the same is more exact than a distance measured by hand, and the driver goes by it."""
        axis, open_one = self.course.axis, self.e.links["stage"].driver
        known = (open_one.of_axis(axis) if open_one else drivers.named(self._cfg_of(axis), "stage")).COUNTS  # a simulated one has its own
        if not known:
            return f
        if abs(f.counts / known - 1) > NEAR:
            raise ValueError(f"The motor counted {f.counts:g} per µm, and this controller always counts {known:g}. Was the stage moved by {self.course.by:g} µm?")
        return replace(f, counts=float(known))

    def _take(self, now: dict, steps: dict) -> None:
        c = self.course
        if c.readings and now.keys() != c.readings[0].keys():
            raise RuntimeError(f"Not the same motors told their position as before. {AT_END}")
        readings = [*c.readings, now]
        if c.kind == "counts" and len(readings) > 1:
            here = (c.readings[0], c.steps[0]), (readings[1], [*c.steps, steps][1])
            steps_of(None, *here)
            found = self._by_the_maker(scale(c.axis, readings, c.by, bool(self.entered(c.axis).get("invert"))))
            each = steps_of(found.motor, *here)
            self.found = found if each is None else self._confirmed(replace(found, steps=round(each * found.counts, 4)))
        elif c.kind == "travel":
            motor, counts, invert = self.travel(c.axis)
            if motor not in now:
                raise RuntimeError(f"Motor {motor} does not tell its position. {AT_END}")
            if len(readings) > 1:
                ends = [r[motor] for r in readings]
                if abs(ends[1] - ends[0]) < LEAST:
                    raise RuntimeError("It has hardly moved since the first end.")
                low, high = sorted(v / (counts * (-1 if invert else 1)) for v in ends)
                self.found = Found(motor, counts, invert, low=round(low, 2), high=round(high, 2))
        elif c.kind == "zero" and len(readings) > 1:
            self.zero = "same" if all(abs(now[m] - readings[0][m]) <= SAME for m in now) else "moved"
        c.readings, c.steps = readings, [*c.steps, steps]
