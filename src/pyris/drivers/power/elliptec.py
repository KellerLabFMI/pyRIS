"""Half-wave plate in a Thorlabs Elliptec rotation mount (ELL14, ELL14K) in front of a polariser.

Light = sin(2 (angle - zero))^2, so 45 degrees of the plate go from the least to the most light. Commands: as in pylablib (Thorlabs/elliptec.py) and
Micro-Manager (Thorlabs_ELL14), which both run it: address, two letters, numbers as hexadecimal; "in" says what it is, "ho0" finds its zero, "ma" goes to a
position and is answered with PO and the position when it is there. 9600 baud.

A move that is sent too soon after another command can go to zero instead (pylablib), so there is a pause before each. And a "mechanical time out" can come
although the plate is there (pylablib takes it as valid): then only the position that is asked for afterwards counts.

The mount does not know its angle after its power was off, so it finds its zero each time pyRIS connects. On the way there the plate can let all the light
through. So pyRIS closes the shutter of the laser first, and does not connect the mount if neither that one nor the shutter of the microscope is known to be closed.

Not yet run with a real one. CHECK there: the angle with the least light.
"""

import re
import time

from ...engine.device import Wire
from ...engine.follows import MEASURED
from ...engine.twophoton.devices import Power
from ..needs import SHUTTER

STATES = {1: "communication time out", 2: "mechanical time out", 3: "unknown command", 4: "value out of range", 5: "module isolated", 6: "module out of isolation",
          7: "initialising error", 8: "thermal error", 9: "busy", 10: "sensor error", 11: "motor error", 12: "out of range", 13: "over current"}
BUSY = 9
TIME_OUT = 2
PAUSE_S = 0.1  # before a move
MOVE = "a move"


class Elliptec(Power):
    driver, title = "elliptec", "Half-wave plate in a Thorlabs Elliptec mount"
    position_is = MEASURED
    light_while_opening = True
    needs = (SHUTTER,)
    note = "The plate turns once when pyRIS connects, to find its zero. pyRIS closes the laser's shutter before that."
    wiring = (Wire("power.com_port", "COM port of the rotation mount", "com"), Wire("power.zero_deg", "Angle with the least light (degrees)", "number"))
    ANSWER_S = 5.0  # a whole turn takes about one second
    port = None
    _waits = False  # for the answer to a move
    counts_per_deg = 0.0
    target = 0

    def open(self):
        import serial
        self.need(self.d, "power", "com_port", "zero_deg")
        self.port = serial.Serial(self.d["com_port"], 9600, timeout=0.5, write_timeout=1)
        try:
            what = self._ask("in", "IN")
            travel, pulses = int(what[18:22], 16), int(what[22:30], 16)  # degrees, and counts for a whole turn
            if travel != 360 or not pulses:
                raise RuntimeError(f"the module on {self.d['com_port']} is no rotation mount: its travel is {travel}")
            self.counts_per_deg = pulses / travel
            self._ask("ho0", "PO")
        except Exception:
            self.port.close()
            self.port = None
            raise
        self.label = f"Elliptec rotation mount ({self.d['com_port']})"
        self.connected = True
        self.set_percent(0.0)

    def _send(self, command):
        self.port.reset_input_buffer()
        self.port.write(f"{int(self.d['motor']):X}{command}".encode("ascii"))

    def _answer(self, command, wanted) -> str:
        """Waits until the answer that ends the command has come. It can say several times before that it is busy."""
        end = time.monotonic() + self.ANSWER_S
        while time.monotonic() < end:
            text = self.port.read_until(b"\n").decode("ascii", errors="replace").strip()
            m = re.fullmatch(r"([0-9A-F])([A-Z][A-Z0-9])([0-9A-Z]*)", text)
            if m is None or int(m[1], 16) != int(self.d["motor"]):
                if text:
                    raise RuntimeError(f"the rotation mount answered {text!r} to {command}")
                continue
            if m[2] == wanted:
                return m[3]
            if m[2] == "GS" and command == MOVE and int(m[3], 16) == TIME_OUT:
                return ""  # arrived() asks where it is
            if m[2] == "GS" and int(m[3], 16) not in (0, BUSY):
                raise RuntimeError(f"the rotation mount reports after {command}: {STATES.get(int(m[3], 16), m[3])}")
        raise RuntimeError(f"the rotation mount did not answer {command}")

    def _ask(self, command, wanted):
        self._send(command)
        return self._answer(command, wanted)

    def _finish(self):
        """The answer of the move under way."""
        if self._waits:
            self._waits = False
            self._answer(MOVE, "PO")

    def _write(self, fraction):
        self._finish()  # it takes one move after the other
        # within one turn: the light is the same every 90 degrees
        degrees = (float(self.d["zero_deg"]) + 45 * self.phase(fraction)) % 360
        self.target = round(degrees * self.counts_per_deg)
        time.sleep(PAUSE_S)
        self._send(f"ma{self.target:08X}")
        self._waits = True

    def arrived(self):
        if self._waits and not self.port.in_waiting:
            return False
        self._finish()
        # a tolerance in light would be tiny near zero: 0.2 degrees are less than 0.7 % of the light everywhere
        return self.off() <= 0.2

    def off(self):
        at = int(self._ask("gp", "PO"), 16)
        if at >= 2**31:  # just below its zero
            at -= 2**32
        off = (at - self.target) / self.counts_per_deg
        return abs(off - 360 * round(off / 360))

    def close(self):
        try:
            super().close()
            if self.port is not None:
                self._finish()  # with the least light, before the port is closed
        finally:
            if self.port is not None:
                self.port.close()
                self.port = None
