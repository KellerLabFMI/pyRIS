"""What the stages on a COM port have in common: which axis is which motor, counts and µm, the checks before the port is opened.

Fine z can have a controller of its own beside the one for x and y (stage.z_device, two_stages.py): then there are two of these.

The motor numbers 1, 2 and 3 are the axes that the maker calls X, Y and Z. Which of them moves the image where, and which way z goes, only the person at
the setup can say (motor, invert). The travel has to be entered: a stage without limits is not moved.
"""

from __future__ import annotations

import copy

from ..engine.device import Wire
from ..engine.twophoton.devices import Stage, zero_too_near

Z_ALONE = ("asi", "kinesis", "mcm3000", "mpc200", "pi", "scientifica", "zaber")  # the drivers of this kind: each can have fine z alone


def wiring(counts_hint: str = "", counts_needed: bool = False) -> tuple:
    from . import devices
    return (
        Wire("stage.com_port", "COM port of the stage", "com"),
        Wire("stage.z_device", "Controller of fine z", "choice", needed=False, start=True,
             options=(("", "the same"), *((d.id, f"another one: {d.name}") for d in devices("stage").values() if d.driver in Z_ALONE))),
        Wire("stage.z_com_port", "COM port of the controller of fine z", "com", applies=lambda cfg: bool(cfg["stage"].get("z_device"))),
        Wire("stage.shared_line", "Does the control box send on the same serial line?", "choice",
             options=((True, "yes: pyRIS leaves the stage alone"), (False, "no: only one can send at a time"))),
        Wire("stage.axes.*.motor", "Axis of the controller: 1, 2 or 3 for its X, Y or Z", "number", needed=False, hint="An axis without it is not used"),
        *((Wire("stage.axes.*.counts", "Counts per µm", "number", needed=False, hint=counts_hint),) if counts_needed else ()),
        Wire("stage.axes.*.min", "Lowest position allowed", "number", needed=False),
        Wire("stage.axes.*.max", "Highest position allowed", "number", needed=False),
    )


class SerialStage(Stage):
    """A driver implements _hello (after opening), _read_counts, _send and _stop; and _counted, so that motor and travel can be found by hand (stagevalues.py)."""

    COUNTS = None  # per µm, the same for all axes of this controller. None: has to be entered for each axis
    MOTORS = (1, 2, 3)
    ZERO_BY_HAND = True  # somebody can give the controller a new zero at its panel. False only where the maker's manual rules it out
    TIMEOUT_S = 0.5
    FLOW = False  # does its port need flow control by RTS and CTS?
    port = None

    def open(self):
        import serial
        self.need(self.d, "stage", "com_port", "shared_line")
        if self.d["shared_line"] is not False:
            raise RuntimeError("not used: the control box sends on the same serial line as this PC, so commands can be garbled and move the "
                               "stage anywhere. Change the wiring first, then allow it in Settings, Stage (stage.shared_line)")
        entered = {a: x for a, x in self.d["axes"].items() if x.get("motor") is not None}
        if not entered:
            raise RuntimeError("no axis has a motor number in the rig file (stage.axes)")
        for a, x in entered.items():
            self.need(x, f"stage.axes.{a}", *(() if self.COUNTS else ("counts",)), "min", "max")
            if a == "rotation":
                raise RuntimeError(f"{self.title} has no rotation: leave its motor number empty")
        motors = [x["motor"] for x in entered.values()]
        if len(set(motors)) != len(motors):
            raise RuntimeError("two axes have the same motor number (stage.axes)")
        if self.MOTORS and not set(motors) <= set(self.MOTORS):
            raise RuntimeError(f"the motor number of an axis is one of {', '.join(map(str, self.MOTORS))} (stage.axes)")
        self.axes = tuple(a for a in self.axes if a in entered)
        self.port = serial.Serial(self.d["com_port"], int(self.d["baud"]), timeout=self.TIMEOUT_S, write_timeout=1, rtscts=self.FLOW)
        self.label = f"{self.title} ({self.d['com_port']})"
        try:
            self._hello()
            self.position()
        except Exception:
            self.port.close()
            self.port = None
            raise
        self.connected = True

    def _counted(self, motor: int) -> float | None:
        """What a motor counts, also one that is entered for no axis; in COUNTS per µm, if this driver knows how long its counts are. None: there is none."""
        raise NotImplementedError("This stage does not tell what its motors count.")

    def counts(self):
        return {m: (round(c), None) for m in self.MOTORS or (1,) if (c := self._counted(m)) is not None}

    @classmethod
    def counts_once(cls, cfg):
        """Also while the stage is locked: the caller has asked the user that nobody touches the control box now. It only asks for positions."""
        import serial

        from . import apply, expected
        cfg = copy.deepcopy(cfg)
        apply(cfg, expected(cfg, "stage"))  # its baud rate
        if not cfg["stage"]["com_port"]:
            raise RuntimeError("The serial port of the stage is not entered (Settings, Stage).")
        dev = cls(cfg)
        dev.axes = ()  # none is needed for this
        dev.port = serial.Serial(dev.d["com_port"], int(dev.d["baud"]), timeout=cls.TIMEOUT_S, write_timeout=1, rtscts=cls.FLOW)
        try:
            dev._hello()
            return dev.counts()
        finally:
            dev.port.close()

    def _motor(self, axis):
        return self.d["axes"][axis]["motor"]

    def _factor(self, axis) -> float:
        x = self.d["axes"][axis]
        return float(self.COUNTS or x["counts"]) * (-1 if x.get("invert") else 1)

    def _under_way(self) -> dict:
        """Motor -> counts it was sent to, of the axes that have not arrived. For controllers where one command moves several axes."""
        return {int(self._motor(a)): round(v * self._factor(a)) for a, (low, high, v) in self._ways.items() if low != high}

    def take(self):
        if self.ZERO_BY_HAND:
            for a in self.axes:
                why = zero_too_near(a, *self._travel(a))
                if why:
                    raise RuntimeError(why)
        super().take()

    def _z_first(self) -> list:
        """The axes, in the order in which they are stopped: z can touch something."""
        return sorted(self.axes, key=lambda a: not a.startswith("z"))

    def _hello(self) -> None:
        """What has to be set or checked before the first position. Nothing may move."""

    def _read_counts(self) -> dict:
        """Counts of each axis in use."""
        raise NotImplementedError

    def _send(self, counts: dict) -> None:
        """Start the move of these axes and return."""
        raise NotImplementedError

    def position(self):
        return {a: c / self._factor(a) for a, c in self._read_counts().items()}

    def _move(self, target):
        for a in target:
            if a not in self.axes:
                raise RuntimeError(f"the axis {a} is not entered in the rig file")
        self._send({a: v * self._factor(a) for a, v in target.items()})

    def _ask(self, command: str, end: bytes = b"\r") -> str:
        """One line of text."""
        self.port.reset_input_buffer()
        self.port.write(f"{command}\r".encode("ascii"))
        raw = self.port.read_until(end)
        if not raw.endswith(end):
            raise RuntimeError(f"the stage gave no whole answer to {command!r}: {raw!r}")
        return raw.decode("ascii", errors="replace").strip()

    def close(self):
        try:
            super().close()
        finally:
            if self.port is not None:
                self.port.close()
                self.port = None
