"""Motor stages of Physik Instrumente (PI) at the controllers C-884 (up to six axes) and C-863 (one axis, several in a daisy chain), as in MINI2P setups.

Commands: PI's "General Command Set" GCS 2, compared in PI's own drivers for EPICS (motorPIGCS2) and Micro-Manager (PI_GCS_2), in Odemis, and in the manual of the
C-863.12. Text that ends with a line feed: "MOV 1 2.5" is not answered, "POS? 1" with "1=2.5000000". "ERR?" gives the number of the last error and forgets it, so it is asked
after each order. An answer of several lines has a blank at the end of all but the last.

Motor number: that of the axis, 1 to 6. In a daisy chain controller.axis, for example 2.1 (its address, set with the switches at its back, and its axis 1).

What the controller is set to is asked, not assumed: the unit in which it counts (PUN?, usually mm), and its speed. After its power was off, an axis does not
know where it is, and is refused: finding that out is a long way with an objective above the animal, so do it in PIMikroMove. The motors have to be switched on
there, too (servo mode). pyRIS sets nothing.

A new zero can only be given with POS, by a program, and only while the reference mode (RON) is 0. As it comes from the maker, it is 1.

Not yet run with a real one. CHECK there with small moves, first of all the direction of z, and Stop.
"""

from ...engine.follows import MEASURED
from ...engine.twophoton.devices import do_all
from ..serial_stage import SerialStage, wiring

BAUDS = (115200, 38400, 19200, 9600)
UM = {"mm": 1000.0, "um": 1.0, "µm": 1.0, "micron": 1.0}  # its unit in µm
UNIT_PARAMETER = "0x7000601"
STOPPED, UNKNOWN = 10, 2
ERRORS = {5: "the axis does not know where it is, or its motor is off. Look into PIMikroMove: reference and servo", 7: "beyond the limits that are set in the controller",
          15: "there is no such axis", 23: "there is no such axis", 51: "its joystick is on", 83: "its joystick is on",
          -1024: "the axis was too far from where it should be, and the controller switched its motor off. Is it blocked?"}
FASTEST_MM_S = 8.0  # as at the stages of ASI: pyRIS looks about every 0.3 s whether the stage is where it should be


class Pi(SerialStage):
    driver, title = "pi", "PI stage"
    position_is = MEASURED
    wiring = wiring()
    COUNTS = 1  # µm. The controllers count in a unit of length, not in steps
    MOTORS = ()  # also those of a daisy chain
    AXES = "123456"

    def _hello(self):
        self._find()
        for controller in {self._address(a)[0] for a in self.axes}:
            self._tell_error(controller, None)  # of what was before
        self._units = {}
        for a in self.axes:
            who = self._address(a)
            if self._value(who, "FRF?") != "1":
                raise RuntimeError(f"the controller does not know where {a} is, because its power was off. Find the reference position in PIMikroMove, with the objective "
                                   "well away")
            self._units[a] = self._unit(who)
        self.ZERO_BY_HAND = any(self._setting(self._address(a), "RON?") != "1" for a in self.axes)

    def _find(self):
        first = next((self._address(a)[0] for a in self.axes), "")
        for baud in (int(self.d["baud"]), *(b for b in BAUDS if b != int(self.d["baud"]))):
            self.port.baudrate = baud
            for _ in range(2):  # what was sent with another baud rate can spoil the first answer
                try:
                    name = self._ask("*IDN?", first)[0]
                except RuntimeError:
                    continue
                if "physik instrumente" in name.lower():
                    self.label = f"{self.title}, {' '.join(name.split(',')[1:2]).strip()} ({self.d['com_port']})"
                    return
        raise RuntimeError(f"no controller of PI answered on {self.d['com_port']}")

    # ------------------------------------------------------------------ messages
    def _address(self, axis) -> tuple:
        controller, _, number = str(self._motor(axis)).rpartition(".")
        return controller, number

    def _write(self, controller, command):
        self.port.reset_input_buffer()
        self.port.write(f"{controller} {command}\n".lstrip().encode("ascii"))

    def _ask(self, command, controller="") -> list:
        self._write(controller, command)
        lines = []
        while True:
            raw = self.port.read_until(b"\n")
            if not raw.endswith(b"\n"):
                raise RuntimeError(f"the stage gave no whole answer to {command!r}: {raw!r}")
            text = raw.decode("latin-1").lstrip("\0").rstrip("\r\n")
            lines.append(text.strip())
            if not text.endswith(" "):
                break
        if controller:  # in a chain an answer begins with that to whom, 0, and who
            to = f"0 {controller} "
            if not lines[0].startswith(to):
                raise RuntimeError(f"another controller answered {command!r}: {lines[0]!r}")
            lines[0] = lines[0].removeprefix(to)
        return lines

    def _value(self, who, command, *more) -> str:
        controller, axis = who
        answer = self._ask(" ".join((command, axis, *more)), controller)[0]
        name, _, value = answer.partition("=")
        if name.split()[:1] != [axis] or not value:
            raise RuntimeError(f"the stage answered {answer!r} to {command} {axis}")
        return value.strip()

    def _setting(self, who, command, *more) -> str:
        """Empty: this controller does not know the question."""
        try:
            return self._value(who, command, *more)
        except RuntimeError:
            self._tell_error(who[0], None)  # it is one for the controller, too
            return ""

    def _number(self, who, command) -> float:
        value = self._value(who, command)
        try:
            return float(value)
        except ValueError:
            raise RuntimeError(f"the stage answered {value!r} to {command}") from None

    def _unit(self, who) -> float:
        name = self._setting(who, "PUN?") or self._setting(who, "SPA?", UNIT_PARAMETER)
        if name.lower() not in UM:
            raise RuntimeError(f"the controller does not say that it counts axis {who[1]} in mm or µm" + (f", but in {name}" if name else ""))
        return UM[name.lower()]

    def _tell_error(self, controller, command) -> int:
        """The number of the error since the last question, 0 for none. With a command: an error is raised."""
        answer = self._ask("ERR?", controller)[0]
        try:
            number = int(answer)
        except ValueError:
            raise RuntimeError(f"the stage answered {answer!r} to ERR?") from None
        if number and command:
            raise RuntimeError(f"the stage refused {command!r}: " + ERRORS.get(number, f"error {number} (PI's list of GCS errors)"))
        return number

    # ------------------------------------------------------------------ what it can do
    def counts(self):
        """Of one controller; in a daisy chain nobody could say which one it is."""
        return {int(a): (round(self._number(("", a), "POS?") * self._unit(("", a))), None) for a in self._ask("SAI?") if a and a in self.AXES}

    def take(self):
        for a in self.axes:
            who = self._address(a)
            if self._value(who, "SVO?") != "1":
                raise RuntimeError(f"The motor of {a} is off (its servo mode). Switch it on in PIMikroMove")
            speed = self._number(who, "VEL?") * self._units[a] / 1000
            if speed > FASTEST_MM_S:
                raise RuntimeError(f"The controller moves {a} with up to {speed:g} mm/s. pyRIS could not stop it in time, and moves it only with {FASTEST_MM_S:g} mm/s or "
                                   "less: set its velocity in PIMikroMove")
        super().take()

    def _read_counts(self):
        return {a: self._number(self._address(a), "POS?") * self._units[a] for a in self.axes}

    def _send(self, counts):
        orders = {}
        for a, um in counts.items():
            controller, number = self._address(a)
            orders.setdefault(controller, []).append(f"{number} {um / self._units[a]:.6f}")
        for controller, to in orders.items():
            command = " ".join(("MOV", *to))
            self._write(controller, command)
            self._tell_error(controller, command)

    def _busy(self):
        return any(self._value(self._address(a), "ONT?") != "1" for a, (low, high, _) in self._ways.items() if low != high)

    def _stop(self):
        do_all(*(lambda a=a: self._halt(a) for a in self._z_first()))

    def _halt(self, axis):
        controller, number = self._address(axis)
        for command in (f"HLT {number}", "STP"):  # not every controller knows the first
            self._write(controller, command)
            error = self._tell_error(controller, None)
            if error == STOPPED:
                return
            if error != UNKNOWN:
                break
        raise RuntimeError(f"the stage did not confirm Stop of {axis} (error {error}). If it moves, switch the controller off")
