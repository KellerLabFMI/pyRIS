"""A micromanipulator that holds a patch pipette or an electrode: where the tip is, and moving it from pyRIS. No Qt in here.

The hand control of the manipulator stays the usual way to move it. pyRIS moves nothing until the user takes control, and it gives the
connection back when told, so that the hand control is certain to work. Its serial line belongs to pyRIS alone: the hand control has its own way
into the control box, so the two cannot garble each other's commands (as they can with the stage of the two-photon microscopes).

What keeps a tip and the brain whole:
  - A way is gone in small steps: the next one is ordered when the last one has arrived. If the program, the cable or the computer fails, the
    tip stops at the end of a step, not at the end of the way.
  - Every order names a place, not a distance, so an order that is sent again moves nothing twice.
  - Stop comes before everything else that waits, and what waited is not done any more. The same holds for an order that nobody waits for any more.
  - If an axis is somewhere it was not sent to (the hand control was used, or its counter was set to 0), the way ends.
  - The surface of the brain is where the user says. Below it only the axis that goes in moves, never sideways. How deep, how far and how fast
    is limited; more is refused, not cut off. Once the tip is out, the surface is forgotten: the next pipette has another length.

One thread talks to the control box. The others ask it and get its answer or the reason why not. That may take seconds: a window asks in a
thread of its own.

    m = Manipulator(cfg, print); m.connect(); m.take(); m.step("x", 10); m.set_surface(); m.go_to_depth(300); ...; m.close()
"""

from __future__ import annotations

import math
import queue
import threading
import time
from dataclasses import dataclass

from .. import drivers
from .device import Driver
from .follows import unseen
from .journal import commands

NAMES = {"x": "x", "y": "y", "z": "z", "approach": "Approach"}  # approach: along the pipette
INWARD = ("z", "approach")  # those that can go into the brain
LONGEST_PIECE_S = 5.0
UNMOVED = 0.2  # of a piece: a position that changes by less does not follow
FLATTEST_DEG = 10  # of a pipette: flatter or steeper, one of its two motors would hardly move

MANIPULATOR: dict = {
    "com_port": "",  # COM3
    # Of manipulators in a network (Sensapex):
    "device_number": None,  # as at its control unit
    "address": "",  # of the network. Empty: the maker's
    "group": 0,  # at the control unit 0 is called A
    "max_acceleration_um_s2": 0,  # 0: its own
    "soft_start": None,  # true | false. null: as at the control unit, also the next one
    "own_slow_speed": None,
    # unit: number of the axis in the control box. null: not entered, the axis is not used.
    # deeper: 1 or -1, whether its count goes up or down while the tip goes deeper. null: not known, then there is no way into the brain
    "axes": {
        "x": {"unit": None},
        "y": {"unit": None},
        "z": {"unit": None, "deeper": None},
        "approach": {"unit": None, "deeper": None},
    },
    "goes_in_with": "approach",  # approach | z
    # Where the way along the pipette is made of X and Z (Scientifica):
    "approach_deg": None,  # angle of the pipette above the horizontal
    "approach_x": None,  # 1: along the pipette the counts of X and Z go the same way, -1: against each other
    "travel_um": None,  # each axis goes from 0 to here. null: not known, then the end stops are the only limit
    "arrived_um": None,  # so near to a place it has arrived. null: as good as this kind of manipulator can
    "piece_s": None,  # a way is gone in pieces of this length, only where it keeps to the speed of pyRIS. null: usual for this kind
    "steps_um": [1, 2, 5, 10, 20, 50, 100],
    "step_um": 2.0,
    "speed_um_s": 30.0,
    # Limits. More is refused
    "fastest_um_s": 200.0,  # sideways and outwards
    "fastest_in_um_s": 50.0,  # inwards, whether or not the surface is set
    "deepest_um": 1000.0,  # below the surface
    "longest_um": 3000.0,  # one way while the surface is not set
    "out_um": 500.0,  # Take out ends so far above the surface
    "unexpected_um": 3.0,  # farther than this from where it was sent: something else has moved it
}


class ManipulatorDevice(Driver):
    """All methods are called in the thread of the Manipulator. Positions in µm as the control box counts them."""

    arrived_um = 0.3  # it comes at least so near to a place that it was sent to
    period_s = 0.1  # time for one piece of a way
    keeps_speed = False  # a piece is gone at speed_um_s, not at a speed that is set at the control box
    speed_um_s = 0.0  # of the way for which go() is called

    def __init__(self, cfg: dict):
        self.d = cfg["manipulator"]
        if self.d["arrived_um"] is not None:
            self.arrived_um = float(self.d["arrived_um"])
        if self.keeps_speed and self.d["piece_s"] is not None:
            self.period_s = float(self.d["piece_s"])
        self.axes = {a: x["unit"] for a, x in self.d["axes"].items() if x.get("unit") is not None}

    def open(self) -> str:
        """Find the control box and the axes. Moves nothing. Returns its name."""
        raise NotImplementedError

    def take(self) -> None:
        """Connect, so that it follows this program."""

    def leave(self) -> None:
        """Leave it to the hand control."""

    def position(self, axis: str) -> float:
        raise NotImplementedError

    def second(self, axis: str) -> float:
        """The other counter of the same axis: the difference between the two only changes when one of them is set to 0."""
        raise NotImplementedError

    def travel(self, axis: str) -> tuple | None:
        """The lowest and the highest place where this axis can be. None: not known."""

    def go(self, axis: str, um: float) -> None:
        """Start to go to this position."""
        raise NotImplementedError

    def moves(self) -> bool | None:
        """Is the last go() still under way? None: this control box does not say."""

    def stop(self, axis: str) -> None:
        raise NotImplementedError

    def hindered(self, axis: str) -> str:
        """Why the axis cannot move, as far as the control box knows, or an empty text."""
        return ""

    def close(self) -> None:
        pass


@dataclass
class _Way:
    axis: str
    target: float
    speed: float
    words: str
    others: dict  # the other axes stay here
    last: float  # between these two it may be now
    sent: float
    since: float = 0.0  # when the last step was ordered
    again: float = 0.0  # when its order was sent for the last time
    orders: int = 0  # how often
    step: bool = False
    out: bool = False  # the tip leaves the brain for good


class Refused(RuntimeError):
    """The user asked for something that is not possible. Nothing has moved."""


class Stuck(RuntimeError):
    """It was sent somewhere and did not get there: blocked, or its position is not read."""


class Moved(RuntimeError):
    """It moved without an order while pyRIS had it."""


class NotDone(Refused):
    """Stop was pressed before it began."""


def check(cfg: dict) -> None:
    """ValueError with the reason when these settings cannot be used."""
    s = cfg["manipulator"]
    if s["goes_in_with"] not in INWARD:
        raise ValueError(f"manipulator.goes_in_with is {' or '.join(INWARD)}, not {s['goes_in_with']}.")
    units = [x["unit"] for x in s["axes"].values() if x.get("unit") is not None]
    if any(not isinstance(u, int) or u < 1 for u in units) or len(set(units)) < len(units):
        raise ValueError("manipulator.axes: each unit is a whole number from 1 on, and none is there twice.")
    if any(s["axes"].get(a, {}).get("deeper") not in (None, 1, -1) for a in INWARD):
        raise ValueError("manipulator.axes: deeper is 1 or -1.")
    for key in ("fastest_um_s", "fastest_in_um_s", "deepest_um", "longest_um", "out_um", "unexpected_um", "speed_um_s", "step_um",
                *(k for k in ("travel_um", "arrived_um", "piece_s") if s[k] is not None)):
        if not (isinstance(s[key], (int, float)) and math.isfinite(s[key]) and s[key] > 0):
            raise ValueError(f"manipulator.{key} has to be a number above 0.")
    if s["approach_deg"] is not None and not (isinstance(s["approach_deg"], (int, float)) and FLATTEST_DEG <= s["approach_deg"] <= 90 - FLATTEST_DEG):
        raise ValueError(f"manipulator.approach_deg is an angle from {FLATTEST_DEG} to {90 - FLATTEST_DEG} degrees above the horizontal.")
    if s["approach_x"] not in (None, 1, -1):
        raise ValueError("manipulator.approach_x is 1 or -1.")
    if s["arrived_um"] is not None and s["arrived_um"] >= s["unexpected_um"]:
        raise ValueError("manipulator.arrived_um has to be smaller than manipulator.unexpected_um.")
    if s["piece_s"] is not None and s["piece_s"] > LONGEST_PIECE_S:
        raise ValueError(f"manipulator.piece_s is at most {LONGEST_PIECE_S:g} s: a tip whose computer fails goes on to the end of a piece.")
    for key, lowest in (("device_number", 1), ("group", 0), ("max_acceleration_um_s2", 0)):
        if s[key] is not None and (isinstance(s[key], bool) or not isinstance(s[key], int) or s[key] < lowest):
            raise ValueError(f"manipulator.{key} is a whole number from {lowest} on.")


def has_one(cfg: dict) -> bool:
    return "manipulator" in drivers.kinds(cfg)


@commands(name="manipulator", but=("wait_ready", "where", "used_axes"))
class Manipulator:
    """Which axes there are, and all numbers for the window, are plain values that its thread sets: at, surface, busy, taken, error."""

    LOOK_S = 0.2  # between two readings while nothing moves
    QUIET_S = 2.0  # the same during a recording, which might pick up the messages. The control box ends the connection after 3 s without one
    STILL_UM = 0.3  # what moves less between two readings stands still
    SMALLEST_UM = 1.0  # step of a way: a slow way has fewer steps per second, not smaller ones
    SETTLE_S = 5.0  # after a way or Stop it stands still by then
    UNMOVED_S = 1.5  # the same for one that does not move at all
    LATE_S = 3.0  # a step has to have arrived within this, and the time that it takes
    REST_S, ORDERS = 0.3, 5  # one that stands still beside its place gets its order again after this, so often in all
    ANSWER_S = 5.0
    CORRECTED_UM = 50.0  # the surface can still be set anew when the tip is only so deep: it was set too early

    def __init__(self, cfg: dict, tell=lambda text, level="INFO": None, quiet=lambda: False, alarm=lambda text: None):
        """quiet(): a recording runs, the control box is asked as rarely as possible. alarm(text): something may be damaged."""
        self.cfg, self.s, self._tell = cfg, cfg["manipulator"], tell
        self.simulated = drivers.is_simulated(cfg, "manipulator")
        self.label = self.error = ""
        self.starting = True
        self.taken = False  # pyRIS may move it
        self.at: dict = {}  # axis: µm as the control box counts, as read last. Empty while the hand control has it
        self.surface: float | None = None  # position of the axis that goes in, at the surface of the brain
        self._way: _Way | None = None
        self._ended = ""  # why the last way ended early
        self._offsets: dict = {}  # axis: difference of its two counters
        self._turn = 0  # which axis is looked at next, where not all are
        self._quiet, self._looked = quiet, 0.0
        self._alarm = alarm
        self._rest: dict = {}  # axis: where it stands since the last order. Then it has to stay there while the surface is set
        self._rests_since = None  # since when that is looked for
        self._until = math.inf  # what is ordered now has to begin before this (time.monotonic())
        self._broken = False  # the last contact ended with an error
        self._device: ManipulatorDevice | None = None
        self._jobs: queue.Queue = queue.Queue()
        self._halt, self._end = threading.Event(), threading.Event()
        self._halted = threading.Event()  # set when a Stop was carried out
        self._stop_error = ""
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, name="manipulator", daemon=True)
        self._thread.start()

    # ------------------------------------------------------------------ for the window
    @property
    def connected(self) -> bool:
        return self._device is not None

    @property
    def unseen(self) -> str:
        """What cannot be noticed with this one, in words, or an empty text."""
        return unseen(self._device.position_is) if self._device is not None else ""

    @property
    def axis(self) -> str:
        """The one that goes into the brain."""
        return self.s["goes_in_with"]

    @property
    def doing(self) -> tuple[str, bool]:
        """What it is doing, in words, or an empty text, and whether it moves by single steps: more of them can be added.
        Both in one answer, because a way can end between two questions."""
        way = self._way
        if way is None:
            return "", False
        left = abs(way.target - self.at.get(way.axis, way.target)) / way.speed
        return way.words + (f", {left:.0f} s left" if left >= 1 else ""), way.step

    @property
    def _near(self) -> float:
        """It has arrived when it is so near."""
        return self._device.arrived_um

    @property
    def busy(self) -> str:
        return self.doing[0]

    @property
    def ended(self) -> str:
        """Why the last way ended before its target, or an empty text."""
        return self._ended

    @property
    def may_move(self) -> bool:
        """pyRIS has control, or a stop was not confirmed."""
        return self.taken or bool(self._stop_error)

    @property
    def depth(self) -> float | None:
        """µm below the surface of the brain; None: not known."""
        at, surface = self.at.get(self.axis), self.surface
        return None if at is None or surface is None else (at - surface) * (self.deeper(self.axis) or 1)

    def used_axes(self) -> tuple:
        return tuple(NAMES) if self.simulated else tuple(a for a in NAMES if (self.s["axes"].get(a) or {}).get("unit") is not None)

    def deeper(self, axis: str) -> int | None:
        """1 or -1: the direction in which this axis goes deeper. None: not entered."""
        value = (self.s["axes"].get(axis) or {}).get("deeper")
        return 1 if value is None and self.simulated and axis in INWARD else value

    def where(self) -> dict:
        """For the file with the details of a recording."""
        depth = self.depth
        return {"name": self.label, "read": bool(self.at), "positions_um": {a: round(v, 2) for a, v in self.at.items()}, "goes_in_with": self.axis,
                "depth_um": None if depth is None else round(depth, 2)}

    def wait_ready(self, timeout: float = 20) -> None:
        self._ready.wait(timeout)
        if self.error:
            raise RuntimeError(self.error)

    # ------------------------------------------------------------------ what the user can have done
    def connect(self) -> None:
        """Try again to open it."""
        if not self.connected:
            self._ask(self._open)

    def take(self) -> None:
        """pyRIS may move it from now on."""
        self._ask(self._take)

    def leave(self) -> None:
        """Stop, and leave it to the hand control. The positions are not read any more."""
        try:
            self.stop()
        finally:
            self._ask(self._leave, always=True)

    def step(self, axis: str, um: float) -> None:
        """One step in the direction of the count. A further one on the same axis is added to the one that is under way."""
        self._ask(self._step, axis, float(um))

    def step_in(self, um: float, axis: str = "") -> None:
        """One step deeper, or back with um below 0."""
        axis = axis or self.axis
        self._ask(self._step, axis, float(um) * (self.deeper(axis) or 1))

    def move_in(self, um: float, speed: float) -> None:
        """While the surface is not known yet: so far inwards, at this speed (µm/s)."""
        self._ask(self._move_in, float(um), float(speed))

    def set_surface(self) -> None:
        """The tip is at the surface of the brain now: depths are counted from here."""
        self._ask(self._set_surface)

    def go_to_depth(self, um: float, speed: float) -> None:
        self._ask(self._go_to_depth, float(um), float(speed))

    def take_out(self, speed: float) -> None:
        """Back along the same way until the tip is well above the brain. The surface is forgotten then."""
        self._ask(self._take_out, float(speed))

    def set_axis(self, axis: str) -> None:
        """Which axis goes in."""
        self._ask(self._set_axis, axis)

    def halt(self) -> None:
        """Stop, without waiting until the control box confirms it. What was ordered and has not begun is not done any more."""
        self._halted.clear()
        self._halt.set()

    def stop(self) -> None:
        """Every axis stands still when this returns; an error if the control box did not confirm it."""
        if self.connected:
            self.halt()
            if not self._halted.wait(self.ANSWER_S):
                raise RuntimeError(self.NO_ANSWER)
            if self._stop_error:
                raise RuntimeError(self._stop_error)

    FORGOTTEN = " The surface of the brain is forgotten: sideways is not locked now if the tip is still inside."
    NO_ANSWER = "The control box of the manipulator does not answer. If it moves, stop it there."

    def close(self) -> str:
        """Stop, leave it to the hand control, close. Returns what happened, for the checklist; an error if it was not confirmed."""
        self._end.set()
        self._thread.join(self.ANSWER_S)
        if self._thread.is_alive():
            raise RuntimeError(self.NO_ANSWER)
        if self._stop_error:
            raise RuntimeError(self._stop_error)
        return "Stands still, left to the hand control" if self.label else ""

    def _ask(self, do, *args, always: bool = False):
        """always: also when it comes late. Everything else is not done any more once this has given up waiting."""
        if self._end.is_set():
            raise RuntimeError("The program is closing.")
        answer: queue.Queue = queue.Queue()
        self._jobs.put((do, args, answer, math.inf if always else time.monotonic() + 0.9 * self.ANSWER_S))
        try:
            error = answer.get(timeout=self.ANSWER_S)
        except queue.Empty:
            raise RuntimeError(self.NO_ANSWER) from None
        if error is not None:
            raise error if isinstance(error, NotDone) else RuntimeError(str(error)) from None

    # ------------------------------------------------------------------ its thread
    def _run(self) -> None:
        self._try(self._open)
        self._ready.set()
        while not self._end.is_set():
            if self._halt.is_set():
                self._halt.clear()
                self._forget_orders()
                if self.may_move:
                    self._stop_all("Stopped.")
                self._halted.set()
            try:
                do, args, answer, self._until = self._jobs.get(timeout=0.005 if self._way else self.LOOK_S)
            except queue.Empty:
                pass
            else:
                answer.put(self._try(self._in_time) or self._try(do, *args))
            try:
                if self._way:
                    self._way_on()
                elif self.taken and not (self._quiet() and time.monotonic() - self._looked < self.QUIET_S):
                    self._look()
            except Exception as error:
                self._lost(error)
        if self.connected:
            if self.may_move:
                self._stop_all("")
                self._try(self._leave)
            self._try(self._device.close)

    def _try(self, do, *args):
        try:
            do(*args)
        except Refused as error:
            return error
        except Exception as error:
            if self._way:
                self._lost(error)
            return error
        return None

    def _in_time(self) -> None:
        if time.monotonic() > self._until:
            raise Refused("The control box took too long. Nothing was ordered.")

    def _forget_orders(self) -> None:
        while True:
            try:
                *_, answer, _ = self._jobs.get_nowait()
            except queue.Empty:
                return
            answer.put(NotDone("Not done, because Stop was pressed."))

    def _lost(self, error) -> None:
        """Something is wrong with the control box or with a position: stop, and move nothing until the user takes control again."""
        self._broken = True
        self._stop_all(str(error))
        self._ended = str(error)  # also if nothing was under way
        forgotten = self.surface is not None
        self.taken, self.at = False, {}
        self._drop_surface()
        try:
            self._device.leave()
        except Exception:
            pass
        if isinstance(error, (Stuck, Moved)):
            self._alarm(f"Micromanipulator: {error} It was stopped and is left to the hand control. Look at the tip now, before anything else is moved.")
        self._tell(f"Micromanipulator: {str(error).rstrip('.')}. It is left to the hand control. Look at the tip before you take control again."
                   + (self.FORGOTTEN if forgotten else ""), "ERROR")

    def _stop_all(self, why: str) -> None:
        moved, self._way = self._way, None
        self._rest, self._rests_since = {}, None
        if moved:
            self._ended = why
        problem = ""
        self._looked = 0.0  # where it is now is read soon, also during a recording
        for a in sorted(self._device.axes, key=lambda a: moved is None or a != moved.axis) if self.connected else ():  # the one that moves first
            try:
                self._device.stop(a)
            except Exception as error:
                problem = problem or f"Stop of {NAMES[a]} was not confirmed ({error}). If it moves, stop it at the control box."
        self._stop_error = problem
        if self._stop_error:
            self._tell(f"Micromanipulator: {self._stop_error}", "ERROR")
        elif moved and why == "Stopped.":
            self._tell("Micromanipulator: stopped.")

    def _open(self) -> None:
        self.starting, self.error = True, ""
        try:
            check(self.cfg)
            device, self.label, _ = drivers.connect(self.cfg, "manipulator")
            self._device, self._broken = device, False
            self._tell(f"{self.label} is connected. The hand control has it.")
        except Exception as error:
            self.error = str(error) or type(error).__name__
            self._tell(f"The micromanipulator cannot be used: {self.error}", "ERROR")
            raise
        finally:
            self.starting = False

    def _open_again(self) -> None:
        """The cable may have been out since the last contact. Its old port does not work any more then, although the cable is back."""
        device, self._device = self._device, None
        self._try(device.close)
        self._open()

    def _take(self) -> None:
        if not self.connected:
            raise Refused(self.error or "It is not connected yet.")
        if self._broken:
            self._open_again()
        d = self._device
        d.take()
        first = {a: d.position(a) for a in d.axes}
        time.sleep(0.15)
        at = {a: d.position(a) for a in d.axes}
        if any(abs(at[a] - first[a]) > self.STILL_UM for a in at):
            d.leave()
            raise Refused("The manipulator is moving. Wait until it stands still, then take control.")
        self._offsets = {}
        self._read(d.axes)
        self.taken, self._ended, self._stop_error = True, "", ""

    def _leave(self) -> None:
        if (self.depth or 0) > 1 and not self._end.is_set():
            self._tell("Micromanipulator: left to the hand control." + self.FORGOTTEN, "WARN")
        self.taken, self.at = False, {}
        self._drop_surface()
        if self.connected:
            self._device.leave()

    def _look(self) -> None:
        """The positions while nothing is ordered. Until the surface is set, the hand control may be used meanwhile: that is how the tip gets there."""
        self._looked, before = time.monotonic(), self.at
        if (anew := self._read([self._next_of(self._device.axes)])) and self.surface is not None:
            self._drop_surface()
            self._tell(f"The control box counts {NAMES[anew]} from a new zero. Set the surface of the brain again.", "WARN")
        if self.surface is not None and self.depth < -float(self.s["out_um"]) - 1:
            self._drop_surface()
            self._tell("Micromanipulator: the tip is out. The surface is forgotten: set it again for the next pipette.")
        self._stays(before)

    def _stays(self, before: dict) -> None:
        """The tip is at or in the brain: nothing may move it but an order from here."""
        if self.surface is None:
            self._rest, self._rests_since = {}, None
            return
        self._rests_since = self._rests_since or time.monotonic()
        for a, v in self.at.items():
            if a not in self._rest:
                if a in before and abs(v - before[a]) <= self.STILL_UM:
                    self._rest[a] = v
                elif time.monotonic() - self._rests_since > self.SETTLE_S:
                    raise Moved(f"{NAMES[a]} does not come to rest: it moves without an order from pyRIS. Was the hand control used?")
            elif min(abs(v - self._rest[a]), abs(self._device.position(a) - self._rest[a])) > float(self.s["unexpected_um"]):  # twice: one may be garbled
                raise Moved(f"{NAMES[a]} moved without an order from pyRIS. Was the hand control used?")

    def _next_of(self, axes) -> str:
        self._turn += 1
        return list(axes)[self._turn % len(axes)]

    def _read(self, axes) -> str:
        """Where every axis is. Returns the first of these axes that somebody has given a new zero since the last time, or an empty text. If one of its
        two counters is set to 0, their difference changes. If both are, it may not change, but both jump to 0: every axis is looked at for that."""
        d, before, anew = self._device, self.at, ""
        self.at = {a: d.position(a) for a in d.axes}
        for a, v in self.at.items():
            at_zero = abs(v) <= self.STILL_UM < abs(before.get(a, 0.0))
            if not at_zero and a not in axes:
                continue
            second, again = d.second(a), d.position(a)
            if abs(v - again) > self.STILL_UM:
                continue  # it moves: next time
            last, self._offsets[a] = self._offsets.get(a), v - second
            if last is not None and abs(last - self._offsets[a]) > 2 * self.STILL_UM or at_zero and abs(second) <= self.STILL_UM:
                anew = anew or a
        return anew

    # ------------------------------------------------------------------ orders
    def _allowed(self, axis: str) -> None:
        if not self.connected:
            raise Refused(self.error or "It is not connected yet.")
        if not self.taken:
            raise Refused("The hand control has the manipulator. Take control first.")
        if axis not in self._device.axes:
            raise Refused(f"The axis {NAMES.get(axis, axis)} is not entered in the settings of the setup (manipulator.axes).")

    def _begin(self, axis: str, speed: float, words: str, to: float | None = None, by: float = 0.0, step: bool = False, out: bool = False) -> None:
        """to: a place as the control box counts. Without it: by so far from here. Where here is comes from the same reading as all that is checked, so
        a wrong one cannot make the way longer. Every way goes through here."""
        self._allowed(axis)
        if self._way is not None and not (step and self._way.step and self._way.axis == axis):
            raise Refused("It is moving. Stop it first.")
        if not math.isfinite(by if to is None else to) or not math.isfinite(speed) or speed <= 0:
            raise Refused("Enter a number.")
        under_way = self._way
        if under_way is None and (anew := self._read(self._device.axes)) and self.surface is not None:
            self._drop_surface()
            raise Refused(f"The control box counts {NAMES[anew]} from a new zero. Set the surface of the brain again.")
        here = self.at[axis]
        target = to if to is not None else (here if under_way is None else under_way.target) + by
        deeper = self.deeper(axis)
        inwards = deeper is not None and (target - here) * deeper > 0
        depth = self.depth
        if depth is not None and depth > 1 and axis != self.axis:
            raise Refused(f"The tip is {depth:,.0f} µm deep. Only {self._name()} moves until it is out.")
        s = self.s
        if self.surface is not None and axis == self.axis:
            to = (target - self.surface) * (deeper or 1)
            if inwards and to > float(s["deepest_um"]):
                raise Refused(f"{to:,.0f} µm is deeper than allowed ({float(s['deepest_um']):,.0f} µm).")
        elif abs(target - here) > float(s["longest_um"]):
            raise Refused(f"A way of {abs(target - here):,.0f} µm is longer than allowed ({float(s['longest_um']):,.0f} µm).")
        reach = self._device.travel(axis)
        if reach is not None and not reach[0] <= target <= reach[1]:
            raise Refused(f"{NAMES[axis]} goes from {reach[0]:,.0f} to {reach[1]:,.0f} µm. {target:,.0f} µm is outside.")
        first = self._device.first_use
        if first and not out:  # the way out of the brain is always free
            try:
                first.check(NAMES[axis], target - here, "um")
            except ValueError as error:
                raise Refused(str(error)) from None
        fastest = float(s["fastest_in_um_s" if inwards or axis in INWARD and deeper is None else "fastest_um_s"])
        if speed > fastest:
            raise Refused(f"{speed:g} µm/s is faster than allowed {'inwards ' if inwards else ''}({fastest:g} µm/s).")
        self._in_time()
        self._ended = ""
        if under_way is not None:
            under_way.target = target
            return
        self._rest, self._rests_since = {}, None
        self._way = _Way(axis, target, speed, words, {a: v for a, v in self.at.items() if a != axis}, here, here, step=step, out=out)

    def _name(self) -> str:
        return "the approach axis" if self.axis == "approach" else "z"

    def _step(self, axis: str, um: float) -> None:
        self._allowed(axis)
        largest = max(float(v) for v in self.s["steps_um"])
        if not 0 < abs(um) <= largest:
            raise Refused(f"A step has at most {largest:g} µm.")
        if abs(um) <= self._near:
            raise Refused(f"A step has more than {self._near:g} µm: so far from its place counts as arrived.")
        speed = float(self.s["speed_um_s"])
        self._begin(axis, min(speed, float(self.s["fastest_in_um_s"])) if axis in INWARD else speed, "One step", by=um, step=True)

    def _inward_axis(self) -> int:
        self._allowed(self.axis)
        deeper = self.deeper(self.axis)
        if deeper is None:
            raise Refused(f"It is not entered in which direction {self._name()} goes deeper (manipulator.axes.{self.axis}.deeper).")
        return deeper

    def _move_in(self, um: float, speed: float) -> None:
        deeper = self._inward_axis()
        if self.surface is not None:
            raise Refused("The surface is set: enter a depth.")
        if um <= 0:
            raise Refused("Enter how far it goes in.")
        self._begin(self.axis, speed, f"{um:g} µm inwards", by=deeper * um)

    def _set_surface(self) -> None:
        self._inward_axis()
        if self._way is not None:
            raise Refused("It is moving. Stop it at the surface first.")
        if (self.depth or 0) > self.CORRECTED_UM:
            raise Refused(f"The tip is {self.depth:,.0f} µm deep already. Take it out first.")
        self._read([self.axis])
        if abs(self._device.position(self.axis) - self.at[self.axis]) > self.STILL_UM:  # every depth hangs on this one
            raise Refused("It moves. Wait until it stands still, then set the surface.")
        self.surface, self._rest, self._rests_since = self.at[self.axis], {}, None
        self._tell("Micromanipulator: the tip is at the surface of the brain.")

    def _drop_surface(self) -> None:
        self.surface = None

    def _go_to_depth(self, um: float, speed: float) -> None:
        deeper = self._inward_axis()
        if self.surface is None:
            raise Refused("Set the surface of the brain first.")
        if um < 0:
            raise Refused("A depth is counted from the surface downwards. To go back, take the tip out.")
        self._begin(self.axis, speed, f"To a depth of {um:,g} µm", to=self.surface + deeper * um)

    def _take_out(self, speed: float) -> None:
        deeper = self._inward_axis()
        if self.surface is None:
            raise Refused("The surface is not set, so it is not known how far out is.")
        self._begin(self.axis, speed, "Out of the brain", to=self.surface - deeper * float(self.s["out_um"]), out=True)

    def _set_axis(self, axis: str) -> None:
        if axis not in INWARD:
            raise Refused(f"{axis} does not go into the brain.")
        if self._way is not None or self.surface is not None and (self.depth or 0) > 1:
            raise Refused("Not while the tip is in the brain or moves.")
        self._drop_surface()
        self.s["goes_in_with"] = axis

    # ------------------------------------------------------------------ on the way
    def _way_on(self) -> None:
        w, d, now = self._way, self._device, time.monotonic()
        d.speed_um_s = w.speed
        try:
            at = d.position(w.axis)
        except Exception as error:
            raise Stuck(f"{NAMES[w.axis]} was on its way and gives no position any more ({error}).") from error
        margin = float(self.s["unexpected_um"])
        if not min(w.last, w.sent) - margin <= at <= max(w.last, w.sent) + margin:
            raise Moved(f"{NAMES[w.axis]} is where it was not sent to. Was the hand control used?")
        self.at = {**self.at, w.axis: at}
        if w.others:
            other = self._next_of(w.others)
            v = d.position(other)
            self.at = {**self.at, other: v}
            if abs(v - w.others[other]) > margin:
                raise Moved(f"{NAMES[other]} moved without an order from pyRIS. Was the hand control used?")
        moves = d.moves()
        if moves or abs(at - w.sent) > self._near:
            stuck = moves is False and now - w.again > self.REST_S
            if stuck and w.orders < self.ORDERS:
                w.again, w.orders = now, w.orders + 1
                d.go(w.axis, w.sent)
            else:
                piece, late = abs(w.sent - w.last), now - w.since - abs(w.sent - w.last) / w.speed
                unmoved = abs(at - w.last) < UNMOVED * piece
                if stuck or late > (self.UNMOVED_S if unmoved else self.LATE_S):
                    raise Stuck((f"{NAMES[w.axis]} was sent {piece:.1f} µm, but its position does not change. " if unmoved else f"{NAMES[w.axis]} did not arrive. ")
                                + (d.hindered(w.axis) or "Is it blocked, or switched off at the control box?"))
            return
        left = w.target - at
        if abs(left) <= self._near:
            self._way = None
            if w.out:
                self._drop_surface()
                self._tell("Micromanipulator: the tip is out. The surface is forgotten: set it again for the next pipette.")
            elif not w.step:
                depth = self.depth
                self._tell("Micromanipulator: " + (f"at a depth of {depth:,.0f} µm." if depth is not None else "arrived."))
            return
        size = max(self.SMALLEST_UM, 2 * self._near, w.speed * d.period_s)
        if now - w.since < size / w.speed or self._halt.is_set():  # not before its time: this is what makes the speed
            return
        step = left if abs(left) < 1.5 * size else math.copysign(size, left)
        w.last, w.sent, w.since, w.again, w.orders = at, at + step, now, now, 1
        d.go(w.axis, w.sent)
