"""The commutators of Open Ephys (coax and SPOC), over their USB serial port.

After the maker's description of the remote control and its firmware (github.com/open-ephys/commutators, read December 2026; no code was taken over):
one JSON object in each message. {"enable": true} switches the motor on; {"turn": 1.1} adds turns to where it is going, clockwise if positive; {"print": true} is
answered by a line with its state. The gears are known to the box, so gear_ratio is not used. Speed is not set: the firmware there does not take it, although
the description names it. What is set is kept by the box.

The buttons on the box go first: Stop switches the motor off, and pyRIS then stops following instead of switching it on again.

Not yet run with a real one. CHECK there, without an animal: the direction, and that Stop on the box ends following.
"""

import json
import time

from ...engine.commutator import CommutatorDevice
from ...engine.device import Wire


class OpenEphysCommutator(CommutatorDevice):
    driver, title = "open_ephys", "Open Ephys commutator"
    wiring = (Wire("commutator.com_port", "COM port of the commutator", "com"),)
    ASK_S = 1.0  # so often its state is looked at while it turns
    MOST = 100.0  # turns in one message: more is a mistake
    port = None

    def open(self):
        import serial
        if not self.d["com_port"]:
            raise RuntimeError("its COM port is not entered (commutator.com_port)")
        self.port = serial.Serial(self.d["com_port"], 9600, timeout=0.5, write_timeout=0.5)
        try:
            state = self._state()
            self.check_identity(state["type"])
            self._write(enable=True)
        except Exception:
            self.close()
            raise
        self._at, self._asked = 0.0, time.monotonic()
        return f"{state['type']} ({self.d['com_port']})"

    def _write(self, **command) -> None:
        self.port.write(json.dumps(command).encode() + b"\n")

    def _state(self) -> dict:
        self.port.reset_input_buffer()
        self._write(print=True)
        line = self.port.read_until(b"\n")
        try:
            state = json.loads(line)
            state["type"], state["enable"]
        except (ValueError, KeyError, TypeError):
            raise RuntimeError("the commutator did not answer as expected" if line else "the commutator did not answer") from None
        return state

    def go(self, turns):
        now = time.monotonic()
        if now - self._asked > self.ASK_S:
            state, self._asked = self._state(), now
            if not state["enable"]:
                raise RuntimeError("it was switched off at the box")
            if state.get("power_good") is False:
                return False  # it charges, for up to 30 s
        more = turns - self._at
        if abs(more) > self.MOST:
            raise RuntimeError(f"it should make {more:.0f} turns at once, which cannot be right")
        self._write(turn=round(more, 5))
        self._at += round(more, 5)
        return True

    def stop(self):
        """Its motor is switched off, which also ends a turn at once."""
        self._write(enable=False)

    def close(self):
        if self.port is not None:
            self.port.close()
            self.port = None
