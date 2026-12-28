"""A motorised commutator that turns with the head, so that the cable of a miniscope does not twist. For any engine that knows the head orientation.

    com = Commutator(cfg, tell)         # its thread opens the device; nothing here ever waits for it
    com.look(quaternions)               # the newest ones (w, x, y, z), from the program's poll()
    com.follow(True)                    # turn with the head from now on; what has been twisted since free() is turned back, too
    com.by_hand(0.25)                   # turns, clockwise from above
    com.free()                          # the cable is not twisted now

Everything that talks to the device is in a thread of the window's process: neither the camera process nor a recording waits for it. If the device fails, following
ends and it is said; the recording goes on.

How far the head has turned: its heading, and the whole turns by adding up the small turns about the vertical between one image and the next. While the
sensor stands steeper than STEEP the heading says nothing, so only these are added up. While no images come nobody sees whole turns: after that the nearest is taken.
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from time import monotonic

from .. import drivers
from .device import Driver
from .follows import ORDERED, unseen
from .miniscope import orientation

STEEP = 65.0  # degrees of pitch
DEFAULTS = {  # section commutator of a setup
    "com_port": "",
    "gear_ratio": None,  # not known; turns of the motor for one of the cable: teeth of the wheel at the cable, divided by those of the wheel at the motor
    "motor_address": 1,  # of a motor driver that shares its line with others
    "reversed": False,  # it turns the other way round: to be found out with the buttons beside Follow
    "turns_per_s": 0.5,  # of the cable
    "least_deg": 5.0,  # smaller turns of the head are not followed
}


class CommutatorDevice(Driver):
    """What a driver in drivers/commutator/ does."""

    position_is = ORDERED  # none of them tells how far the cable was turned

    def __init__(self, cfg: dict, **_):
        self.d = {**DEFAULTS, **(cfg.get("commutator") or {})}
        self.label = self.title

    def open(self) -> str:
        """Connect, without turning. Returns what it is."""
        raise NotImplementedError

    def go(self, turns: float) -> bool:
        """Turn the cable to this place, in turns clockwise from above, counted from where it was in open(). Returns at once. False: not now, ask again."""
        raise NotImplementedError

    def stop(self) -> None:
        """At once."""

    def close(self) -> None:
        pass


class Turned:
    """How far the head has turned about the vertical, in degrees, beyond 360."""

    def __init__(self):
        self.degrees, self.last, self._offset = 0.0, None, None

    def add(self, q, held=(), nose=()) -> None:
        q = tuple(float(v) for v in q)
        length = math.sqrt(sum(v * v for v in q))
        if not math.isfinite(length) or length < 0.5:
            return
        q = tuple(v / length for v in q)
        heading, pitch, _ = orientation.angles(orientation.level(q, held, nose) if len(held) == 4 else q)[0]
        if self.last is not None:
            self.degrees += _about_vertical(self.last, q)
        self.last = q
        if abs(pitch) < STEEP:
            if self._offset is None:
                self._offset = self.degrees - heading
            at = heading + self._offset
            self.degrees = at + 360 * round((self.degrees - at) / 360)

    def forget_level(self) -> None:
        """Another pose counts as level: the heading has another zero, the cable has not turned."""
        self._offset = None


def _about_vertical(a, b) -> float:
    """Degrees of the turn from one quaternion to the next about the vertical of the room."""
    w, x, y, z = orientation._times(b, (a[0], -a[1], -a[2], -a[3]))
    if w < 0:
        w, x, y, z = -w, -x, -y, -z
    s = math.sqrt(x * x + y * y + z * z)
    return 0.0 if s < 1e-12 else math.degrees(2 * math.atan2(s, w)) * z / s


class Commutator:
    EVERY_S = 0.05
    AGAIN_S = 5.0  # after it could not be opened
    BUSY_S = 60.0  # one that takes no turn for so long is blocked. The one of Open Ephys charges for up to 30 s

    def __init__(self, cfg: dict, tell=lambda text, level: None, alarm=lambda text: None):
        """tell(text, level): a message for the user, from the thread. alarm(text): the animal may be in danger."""
        self.cfg, self._tell, self._alarm = cfg, tell, alarm
        self._busy_since = None  # since when it has taken no turn
        self.simulated = drivers.is_simulated(cfg, "commutator")
        self.device, self.label, self.error = None, "", ""
        self.following = False
        self._turned, self._new = Turned(), deque(maxlen=1000)
        # all in turns of the cable, clockwise from above
        self._zero = 0.0  # degrees of the head at which the cable was free
        self._done = 0.0  # how far the commutator was sent since then
        self._hand = self._hand_done = 0.0  # of these by the buttons: asked for, and sent. They correct the place, so that they are not followed back
        self._at = 0.0  # where the device was sent, by its own count
        self._freed = 0  # how often it was counted anew
        self._lock, self._ends = threading.Lock(), threading.Event()
        self._thread = threading.Thread(target=self._run, name="commutator", daemon=True)
        self._thread.start()

    @property
    def s(self) -> dict:
        return {**DEFAULTS, **self.cfg["commutator"]}

    # ------------------------------------------------------------------ from the window; all return at once
    def look(self, quaternions) -> None:
        self._new.extend(quaternions)

    def follow(self, on: bool) -> None:
        if self.following != bool(on):
            self.following = bool(on)
            self._tell("The commutator follows the head" if on else "The commutator stands still", "INFO")

    def by_hand(self, turns: float) -> None:
        with self._lock:
            self._hand += turns

    def free(self) -> None:
        with self._lock:
            self._zero, self._done, self._hand, self._hand_done = self._turned.degrees, 0.0, 0.0, 0.0
            self._freed += 1

    def level_changed(self) -> None:
        with self._lock:
            self._turned.forget_level()

    @property
    def unseen(self) -> str:
        """What cannot be noticed with it, in words."""
        return unseen(CommutatorDevice.position_is)

    @property
    def ready(self) -> bool:
        return self.device is not None

    @property
    def twist(self) -> float:
        """Turns by which the cable is twisted now, as far as it is known: those of the head that the commutator was not sent after."""
        with self._lock:
            return self._head() + self._hand_done - self._done

    def close(self) -> None:
        self._ends.set()
        self._thread.join(5)

    # ------------------------------------------------------------------ in the thread
    def _head(self) -> float:
        """Turns, clockwise from above. The heading grows the other way round: about an axis that points up."""
        return -(self._turned.degrees - self._zero) / 360

    def _run(self) -> None:
        try:
            while not self._ends.wait(self.EVERY_S):
                if self.device is None and not self._open():
                    self._read()
                    self._ends.wait(self.AGAIN_S)
                    continue
                self._read()
                try:
                    self._send()
                except Exception as error:
                    self._failed(error)
        finally:
            self._shut()

    def _open(self) -> bool:
        try:
            self.device, self.label, _ = drivers.connect(self.cfg, "commutator")
        except Exception as error:
            text = str(error) or type(error).__name__
            if text != self.error:
                self._tell(f"Commutator: {text}. It is tried again; recordings are not affected.", "ERROR")
            self.error, self.following = text, False
            return False
        self._at, self.error = 0.0, ""  # it counts from where it is now
        return True

    def _read(self) -> None:
        about = self.cfg.get("miniscope") or {}
        held, nose = list(about.get("held_level") or ()), list(about.get("nose") or ())
        with self._lock:
            while self._new:
                self._turned.add(self._new.popleft(), held, nose)

    def _send(self) -> None:
        s = self.s
        with self._lock:
            freed, hand, more = self._freed, self._hand, self._hand - self._hand_done
            turns = self._head() + hand - self._done if self.following else more
        if not more and abs(turns) * 360 < max(float(s["least_deg"]), 0.5):
            self._busy_since = None
            return
        to = self._at + (-turns if s["reversed"] else turns)
        if not self.device.go(to):
            self._busy_since = self._busy_since or monotonic()
            if monotonic() - self._busy_since > self.BUSY_S:
                raise RuntimeError(f"it has taken no turn for {self.BUSY_S:g} s")
        else:
            self._busy_since = None
            with self._lock:
                self._at = to
                if freed == self._freed:  # not counted anew meanwhile
                    self._done += turns
                    self._hand_done += more

    def _failed(self, error) -> None:
        followed, self._busy_since = self.following, None
        self.error, self.following = str(error) or type(error).__name__, False
        text = f"The commutator does not turn any more: {self.error}. The recording goes on; look at the cable."
        self._tell(text, "ERROR")
        if followed:
            self._alarm(f"{text} It twists with every turn of the animal.")
        self._shut()

    def _shut(self) -> None:
        device, self.device = self.device, None
        for do in ("stop", "close"):
            try:
                if device is not None:
                    getattr(device, do)()
            except Exception:
                pass  # it is gone
