"""Sensapex uMp-3 and uMp-4 micromanipulators, through the maker's library libum. It comes with their Python package `sensapex`; that package's own
Python part is not used, because it repeats and corrects movements by itself, with a relative step where an axis is stuck.

After the header of the library (umsdk 1.504, LGPL 2.1) and the maker's manual 2.2, compared with the package (sensapex-py), ACQ4 (acq4/devices/Sensapex)
and Ephys Link (bindings/ump_binding), which all run them. The manipulators are in a network with their control unit and this PC. Each has a number of its
own, set at the control unit. Every message is confirmed by the manipulator, and sent up to three times.

What the others have found with real ones, and what follows from it here:
  - A speed below 1 µm/s can crash it (sensapex-py): the driver never sends less. A slower way has pauses between its pieces.
  - Movements shorter than 0.2 s miss their place by much (ACQ4): a piece of a way takes 0.25 s unless another time is entered.
  - It can miss a place by up to about 0.5 µm (sensapex-py, ACQ4): the order is sent again, up to five times in all, then the way ends with an error.
  - An axis can stop following orders in one direction until somebody moves it a little (sensapex-py). A relative step would free it, but one that arrives
    twice moves twice, so that is left to the wheel.
  - The library gives the position 0 for an axis of which it knows nothing. So each position is read a second time from its memory, where such an
    axis is left out.

The calibrations of zero and load drive every axis over its whole range or against its end stop (manual, 6.1.3 and 6.1.4). They stay with the control unit, where the
person sees that nothing is mounted.

Not yet run with a real one. CHECK there, without a pipette or a probe: the direction of each axis, how far it goes when Stop is pressed, and whether the
wheel works while pyRIS has control.
"""

import ctypes
import importlib.util
import math
import sys
import time
from ctypes import POINTER, byref, c_char_p, c_float, c_int, c_uint, c_void_p
from pathlib import Path

from ...engine.device import Wire
from ...engine.follows import MEASURED
from ...engine.manipulator import NAMES, ManipulatorDevice

AXES = {1: "X", 2: "Y", 3: "Z", 4: "D"}
EVERYBODY = "169.254.255.255"  # address of the maker: all in the network of the manipulators
WAIT_MS = 200  # for an answer. The library's own 20 ms are too short (sensapex-py)
OLDEST = (1, 504)  # of the library
FIRST_STAGE = 20  # numbers from here on are Sensapex's stages, lens changers and pressure controls (sensapex-py, ACQ4)
SLOWEST_UM_S = 1  # less can crash it
FRESH, KEPT = -1, 0  # a position: asked for now, or from the memory of the library
TOGETHER = 1
NONE = float("nan")  # an axis that is not meant
FAILED = -1  # state of a movement


def library():
    """The maker's library, as it lies in their package."""
    found = importlib.util.find_spec("sensapex")
    if found is None:
        raise RuntimeError("the package sensapex is not installed (uv sync --extra manipulator-sensapex)")
    file = Path(found.origin).with_name({"win32": "um.dll", "darwin": "libum.dylib"}.get(sys.platform, "libum.so"))
    try:
        lib = ctypes.CDLL(str(file))
    except OSError as error:
        raise RuntimeError(f"the library of Sensapex could not be loaded: {error}") from None
    whole, number = POINTER(c_int), POINTER(c_float)
    for name, gives, takes in (
            ("um_get_version", c_char_p, []), ("um_errorstr", c_char_p, [c_int]), ("um_last_error", c_int, [c_void_p]),
            ("um_open", c_void_p, [c_char_p, c_uint, c_int]), ("um_close", None, [c_void_p]),
            ("um_get_device_list", c_int, [c_void_p, whole, c_int]), ("um_receive", c_int, [c_void_p, c_int]),
            ("um_get_positions", c_int, [c_void_p, c_int, c_int, number, number, number, number, whole]),
            ("um_goto_position_ext", c_int, [c_void_p, c_int, *[c_float] * 8, c_int, c_int]),
            ("um_stop", c_int, [c_void_p, c_int]), ("um_get_drive_status", c_int, [c_void_p, c_int]),
            ("um_set_soft_start_mode", c_int, [c_void_p, c_int, c_int]), ("um_get_soft_start_mode", c_int, [c_void_p, c_int]),
            ("um_set_slow_speed_mode", c_int, [c_void_p, c_int, c_int]), ("um_get_slow_speed_mode", c_int, [c_void_p, c_int])):
        f = getattr(lib, name)
        f.restype, f.argtypes = gives, takes
    return lib


class Ump(ManipulatorDevice):
    driver, title = "ump", "Sensapex uMp"
    position_is = MEASURED
    arrived_um, period_s, keeps_speed = 0.5, 0.25, True
    wiring = (Wire("manipulator.device_number", "Number of the manipulator, as at its control unit", "number", hint="Settings of the control unit, device ID"),
              *(Wire(f"manipulator.axes.{a}.unit", f"{NAMES[a]}: axis of the manipulator, 1 X, 2 Y, 3 Z, 4 D", "number",
                     needed=lambda cfg, a=a: a == cfg["manipulator"]["goes_in_with"]) for a in NAMES),
              *(Wire(f"manipulator.axes.{a}.deeper", f"{NAMES[a]}: its count while the tip goes deeper", "choice",
                     needed=lambda cfg, a=a: a == cfg["manipulator"]["goes_in_with"], options=((1, "goes up"), (-1, "goes down")))
                for a in ("z", "approach")))
    lib = handle = None

    def open(self):
        number = self.d["device_number"]
        if number is None:
            raise RuntimeError("the number of the manipulator is not entered (manipulator.device_number)")
        if number >= FIRST_STAGE:
            raise RuntimeError(f"the number {number} is that of a stage or of another device of Sensapex. A manipulator has 1 to {FIRST_STAGE - 1}")
        if not self.axes:
            raise RuntimeError("no axis is entered (manipulator.axes)")
        if not set(self.axes.values()) <= set(AXES):
            raise RuntimeError("the number of an axis is 1 for X, 2 for Y, 3 for Z or 4 for D (manipulator.axes)")
        self.number = int(number)
        self.lib = library()
        version = self.lib.um_get_version().decode()
        if tuple(int(n) for n in version.lstrip("v").split(".")[:2]) < OLDEST:
            raise RuntimeError(f"the library of Sensapex has version {version}, at least {'.'.join(map(str, OLDEST))} is needed")
        self.handle = self.lib.um_open((self.d["address"] or EVERYBODY).encode("ascii"), WAIT_MS, int(self.d["group"]))
        if not self.handle:
            raise RuntimeError("the network of the manipulators could not be opened. Is the cable plugged in at this computer?")
        try:
            places = self._places()
        except RuntimeError:
            others = self._others()
            raise RuntimeError(f"manipulator {self.number} does not answer. " + (f"There is {', '.join(map(str, others))}" if others else
                               "No other one does either: look at the cable, and allow pyRIS in the firewall")) from None
        for a, unit in self.axes.items():
            if not math.isfinite(places[unit - 1]):
                raise RuntimeError(f"manipulator {self.number} has no axis {AXES[unit]} ({NAMES[a]})")
        self._modes()
        return f"{self.title} {self.number}"

    # ------------------------------------------------------------------ the library
    def _do(self, name: str, *args) -> int:
        given = getattr(self.lib, name)(self.handle, *args)
        if given < 0:
            why = self.lib.um_errorstr(self.lib.um_last_error(self.handle)).decode(errors="replace").lower()
            raise RuntimeError("the manipulator did not answer" if why == "timeout" else f"the library of Sensapex says {why!r} to {name}")
        return given

    def _others(self) -> list:
        """Numbers of the manipulators that answer."""
        numbers = (c_int * 50)()
        try:
            return sorted(n for n in numbers[:self._do("um_get_device_list", numbers, len(numbers))] if n < FIRST_STAGE)
        except RuntimeError:
            return []

    def _places(self) -> list:
        """µm of X, Y, Z and D; not a number for an axis that it does not have."""
        out, age = [c_float(NONE) for _ in AXES], c_int()
        for source in (FRESH, KEPT):
            for v in out:
                v.value = NONE
            self._do("um_get_positions", self.number, source, *map(byref, out), byref(age))
        places = [v.value for v in out]
        if not any(v and math.isfinite(v) for v in places):  # all 0: the library knows no axis at all
            raise RuntimeError("the manipulator gave no position")
        return places

    def _modes(self):
        """What somebody has entered for them. Empty: they stay as they are at the control unit."""
        for key, name, words in (("soft_start", "soft_start", "Soft start"), ("own_slow_speed", "slow_speed", "The slow speed of its own")):
            if (wanted := self.d[key]) is None:
                continue
            self._do(f"um_set_{name}_mode", self.number, int(wanted))
            if self._do(f"um_get_{name}_mode", self.number) != int(wanted):
                raise RuntimeError(f"{words} could not be switched {'on' if wanted else 'off'}")

    # ------------------------------------------------------------------ what it can do
    def travel(self, axis):
        return None if self.d["travel_um"] is None else (0.0, float(self.d["travel_um"]))

    def position(self, axis):
        value = self._places()[self.axes[axis] - 1]
        if not math.isfinite(value):
            raise RuntimeError(f"the manipulator gave no position of {NAMES[axis]}")
        return value

    def second(self, axis):
        """It has only one counter for each axis."""
        return self.position(axis)

    def go(self, axis, um):
        to, speed = [NONE] * 4, [0.0] * 4
        to[self.axes[axis] - 1], speed[self.axes[axis] - 1] = um, float(max(SLOWEST_UM_S, math.ceil(self.speed_um_s)))
        self._do("um_goto_position_ext", self.number, *to, *speed, TOGETHER, int(self.d["max_acceleration_um_s2"]))

    def moves(self):
        self._do("um_receive", 0)  # what it has told meanwhile
        state = self.lib.um_get_drive_status(self.handle, self.number)
        self._failed = state == FAILED
        return state > 0

    _failed = False

    def stop(self, axis):
        """Of the whole manipulator. It is confirmed once this axis stands still."""
        self._do("um_stop", self.number)
        at, end = self.position(axis), time.monotonic() + 1.0
        while True:
            time.sleep(0.03)
            before, at = at, self.position(axis)
            if abs(at - before) <= 0.1:
                return
            if time.monotonic() > end:
                raise RuntimeError("it still moves")

    def hindered(self, axis):
        return ("The manipulator could not go there. " if self._failed else "") + "If nothing is in its way, move this axis a little with the wheel, then take control again."

    def close(self):
        if self.handle:
            self.lib.um_close(self.handle)
        self.handle = None
