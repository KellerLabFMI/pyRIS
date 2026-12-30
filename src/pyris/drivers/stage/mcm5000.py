"""Thorlabs MCM5000, the motor controller of the Bergamo and B-Scope microscopes.

It takes text commands (Thorlabs' list "BScopeCommands v1.3", as the lab's present program uses them): /<motor>A<counts>R
goes to a position, /<motor>?8R asks for the encoder (answer /0<counts>R), /<motor>TR stops. 9600 baud.

Motor number, counts and steps per µm (rotation: per degree) and the allowed travel of every axis are in the rig file. An axis
without them is not used, and without any the driver refuses to open.

The encoder counts one thing and A takes another: x has 2 counts and 25.6 steps per µm, in Iris (getPosMCM5000.vi,
moveAbsMCM5000.vi) and in Thorlabs' own program (ThorBScope of ThorImageLS, from 2013 until today). Before a move the steps (?0) have to agree with the encoder. If they do not,
nothing moves, because A would end somewhere else. The move is ordered from the steps that belong to the present place.

At the very end of its travel an axis answers LL or UL instead of a number. Both programs leave 50 ms to each command; Thorlabs' notes that less
"may cause bad communications". So does this driver.

The panel of the controller can do more than turn a motor: set the zero, change the objective (it moves fine z), and let one knob move several
axes at once. After a new zero, min and max of that axis are no longer true. Stage in engine/twophoton/devices.py says what is done about it; here
take() asks for a travel that is away from 0, so that a new zero shows at the next reading.

The PC is connected with a USB cable, which Windows shows as a COM port; Iris opens the same port (com_ch.mcontroller in its settings, 9600 baud) and sends the
same commands. The control box beside the microscope moves the same motors. It does not share the line of the PC (the lab, 2026-12-29; before, one shared
RS232 line was assumed). What the controller does if both order a move at once is not known, and the commands have no checksum. So the driver refuses to open until
somebody has said that only one can send (stage.shared_line; the name is from before), and Stage in engine/twophoton/devices.py watches for movement that was not
ordered. With stage.read_while_locked it opens all the same, but sends nothing except /<motor>?8R: no move and no stop, whoever asks for them.

Not yet run on a rig. CHECK there with small moves, first of all the direction of z.
"""

import re
import time

from ...engine.device import Wire
from ...engine.follows import MEASURED
from ...engine.twophoton.devices import LOCKED, Stage, do_all, locked, zero_too_near


MOTORS = (1, 2, 3, 4, 5)  # in Iris: x, y, fine z, rotation, coarse z
PAUSE_S = 0.05  # from one command to the next, at least


def _exchange(port, text) -> str:
    """Sends one command and returns the answer."""
    port.reset_input_buffer()
    port.write(f"{text}\r".encode("ascii"))
    sent = time.perf_counter()  # not monotonic(): on Windows that goes in steps of 16 ms, and the pause could be so much too short
    answer = port.read_until(b"\r").decode("ascii", errors="replace").strip()
    time.sleep(max(0.0, sent + PAUSE_S - time.perf_counter()))
    return answer


def _counts_of(port, motor, what=8) -> tuple:
    """(what the motor counts, or None if this is no valid answer; the answer). what: 8 encoder, 0 the steps that were ordered."""
    answer = _exchange(port, f"/{motor}?{what}R")
    m = re.fullmatch(r"/0(-?\d+)R", answer)
    return (int(m.group(1)) if m else None), answer


def _all_counts(port) -> dict:
    read = {m: _counts_of(port, m)[0] for m in MOTORS}
    return {m: (v, _counts_of(port, m, 0)[0]) for m, v in read.items() if v is not None}


class Mcm5000(Stage):
    driver, title = "mcm5000", "Thorlabs MCM5000"
    position_is = MEASURED
    reads_while_locked = True
    wiring = (
        Wire("stage.com_port", "COM port of the stage", "com"),
        Wire("stage.shared_line", "Can the control box move the stage too, while this PC is connected?", "choice",
             options=((True, "yes: pyRIS leaves the stage alone"), (False, "no: only one can send at a time"))),
        Wire("stage.axes.*.motor", "Motor number", "number", needed=False, hint="An axis without it is not used"),
        Wire("stage.axes.*.counts", "Encoder counts per µm, or per degree", "number", needed=False),
        Wire("stage.axes.*.steps", "Motor steps per µm, or per degree", "number", needed=False),
        Wire("stage.axes.*.min", "Lowest position allowed", "number", needed=False),
        Wire("stage.axes.*.max", "Highest position allowed", "number", needed=False),
    )
    port = None
    read_only = False  # opened while the stage is locked: it is only asked for its position

    def open(self):
        import serial
        self.need(self.d, "stage", "com_port", "shared_line")
        self.read_only = locked(self.cfg)
        if self.read_only and not self.d["read_while_locked"]:
            raise RuntimeError("not used: the control box can move the stage too, and it is not known what the MCM5000 does if the box and "
                               "this PC send at once. To move it with pyRIS, first let only one of them send, see TODO.md of the setup, then allow it in Settings, "
                               "Stage (stage.shared_line). To see its position only: Settings, Stage (stage.read_while_locked)")
        entered = {a: x for a, x in self.d["axes"].items() if x.get("motor") is not None}
        for a, x in entered.items():
            self.need(x, f"stage.axes.{a}", "counts", *(() if self.read_only else ("steps", "min", "max")))
        if not entered:
            raise RuntimeError("no axis has a motor number in the rig file (stage.axes)")
        self.axes, self._seen = tuple(a for a in self.axes if a in entered), {}
        self.port = serial.Serial(self.d["com_port"], int(self.d["baud"]), timeout=0.3, write_timeout=1)
        try:
            silent = self._leave_out_silent() if self.read_only else ()
            self.position()
        except RuntimeError:
            self.port.close()
            self.port = None
            raise
        words = [self.d["com_port"], *(["position only"] if self.read_only else []), *(f"no answer from {a.replace('_', ' ')}" for a in silent)]
        self.label = f"MCM5000 ({', '.join(words)})"
        self.connected = True

    def _leave_out_silent(self) -> tuple:
        """Only to show positions: a motor that this microscope does not have must not hide those of the others."""
        silent = tuple(a for a in self.axes if not self._ask_place(a)[1])
        if len(silent) == len(self.axes):
            raise RuntimeError(f"the MCM5000 does not answer at {self.d['com_port']}: is it on, and is this its port?")
        self.axes = tuple(a for a in self.axes if a not in silent)
        return silent

    def _ask(self, axis, command):
        if self.read_only:
            raise RuntimeError(LOCKED)
        return _exchange(self.port, f"/{self.d['axes'][axis]['motor']}{command}")

    def _factor(self, axis, what="counts"):
        x = self.d["axes"][axis]
        return float(x[what]) * (-1 if x.get("invert") else 1)

    def position(self):
        return self._shown() if self.read_only else {a: self._number(a) / self._factor(a) for a in self.axes}

    def _shown(self) -> dict:
        """While the stage is locked, so nothing is moved after these numbers. A jump is asked for again before it is shown. At the end of its travel an axis
        tells no number: then its last one stays, as in Iris, and `at_end` names it; at the start there is none yet, and the axis is left out."""
        out, ends = {}, []
        for a in self.axes:
            now, answer = self._ask_place(a)
            if now is not None and a in self._seen and abs(now - self._seen[a]) > self._margin(a):
                now, answer = self._ask_place(a)
            if now is None and re.search("UL|LL", answer):
                ends.append(a)
                now = self._seen.get(a)
            elif now is None:
                raise RuntimeError(f"the stage answered {answer!r} to the position of {a}")
            if now is not None:
                out[a] = now
        self._seen, self.at_end = out, tuple(ends)
        return out

    def _ask_place(self, axis) -> tuple:
        n, answer = _counts_of(self.port, self.d["axes"][axis]["motor"])
        return (None if n is None else n / self._factor(axis)), answer

    def _number(self, axis, what=8):
        n, answer = _counts_of(self.port, self.d["axes"][axis]["motor"], what)
        if n is None:
            raise RuntimeError(f"the stage answered {answer!r} to the position of {axis}")
        return n

    def counts(self):
        return _all_counts(self.port)

    @classmethod
    def counts_once(cls, cfg):
        """Also while the stage is locked: the caller has asked the user that nobody touches the control box now. It only asks for positions."""
        import serial
        d = cfg["stage"]
        if not d["com_port"]:
            raise RuntimeError("The serial port of the stage is not entered (Settings, Stage).")
        port = serial.Serial(d["com_port"], int(d["baud"]), timeout=0.3, write_timeout=1)
        try:
            return _all_counts(port)
        finally:
            port.close()

    def take(self):
        if self.read_only:
            raise RuntimeError(LOCKED)
        for a in self.axes:
            why = zero_too_near(a, *self._travel(a))
            if why:
                raise RuntimeError(why)
        super().take()

    def _move(self, target):
        if self.read_only:
            raise RuntimeError(LOCKED)
        for a in target:
            if a not in self.axes:
                raise RuntimeError(f"the axis {a} is not entered in the rig file")
        to = {a: self._steps_for(a, v) for a, v in target.items()}  # all are known before anything moves
        for a, steps in to.items():
            answer = self._ask(a, f"A{steps}R")
            if "ok" not in answer:
                raise RuntimeError(f"the stage answered {answer!r} to a move of {a}")

    def _steps_for(self, axis, v):
        """Where the motor has to go for the position v. The steps are asked before and after the encoder, because the axis may be moving."""
        per = self._factor(axis, "steps")
        before, at, after = self._number(axis, 0) / per, self._number(axis) / self._factor(axis), self._number(axis, 0) / per
        off = max(min(before, after) - at, at - max(before, after))
        if off > self._margin(axis):
            raise RuntimeError(f"{axis} does not move: its steps and its encoder differ by {off:.1f} {'degrees' if axis == 'rotation' else 'µm'}, so it would "
                               "end somewhere else. Check its counts and steps: Settings, Measure by moving it by hand")
        return round(((before + after) / 2 + v - at) * per)

    def _stop(self):
        if self.read_only:
            return  # nothing was moved from here, and the control box may be moving it now
        first = sorted(self.axes, key=lambda a: not a.startswith("z"))  # z can touch something
        do_all(*(lambda a=a: self._stop_axis(a) for a in first))

    def _stop_axis(self, axis):
        for _ in range(3):  # a command can be lost if something else is on the line
            answer = self._ask(axis, "TR")
            if "ok" in answer:
                return
        raise RuntimeError(f"the stage did not confirm Stop of {axis} (its answer: {answer!r}). If it moves, switch the controller off")

    def close(self):
        try:
            super().close()
        finally:
            if self.port is not None:
                self.port.close()
                self.port = None
