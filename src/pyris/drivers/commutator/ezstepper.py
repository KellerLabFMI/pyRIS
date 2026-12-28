"""A stepper motor with an EZStepper driver of AllMotion (EZHR17EN and the like) that turns a commutator by wheels, over RS-485 at a USB adapter.

After the maker's "Command Set EZHR17EN". A message: "/", the number of the motor, commands, "R" (run), carriage return. Its answer: "/0", a status byte (bit 5: ready;
bits 0 to 3: error), text, 0x03. 9600 baud. Several drivers can share the line. The lab's earlier program for a miniscope turned a commutator with
such a driver; that one needed more than 25 ms between two commands.

Only absolute places are sent, so that a command that arrives twice does no harm, and only when the last turn has ended: a command to a motor that turns is refused.
The place is set to the middle of its count in open(), without turning. The currents of the motor stay as they are in the driver.

Not yet run with a real one. CHECK there, without a cable: the number of the motor, gear_ratio (one turn has to be one turn: a wrong one twists the cable) and the
direction.
"""

import time

from ...engine.commutator import CommutatorDevice
from ...engine.device import Wire

MICROSTEPS = 256  # of a step, the finest that it has
STEPS = 200 * MICROSTEPS  # of one turn of the motor: 1.8 degrees for a step
MIDDLE = 1 << 30
ERRORS = {1: "it could not be initialised", 2: "it does not know the command", 3: "a number is out of range", 5: "it cannot talk to its own parts",
          7: "it is not initialised", 9: "the motor is overloaded", 11: "the turn is not allowed", 15: "it was still busy"}
BUSY = 15


class EzStepper(CommutatorDevice):
    driver, title = "ezstepper", "Stepper motor with an EZStepper driver"
    wiring = (Wire("commutator.com_port", "COM port of the motor driver", "com"),
              Wire("commutator.gear_ratio", "Turns of the motor for one turn of the cable", "number", hint="Teeth of the wheel at the cable, divided by those at the motor"),
              Wire("commutator.motor_address", "Number of the motor at its driver", "number", start=True))
    WAIT_S = 0.03  # between two messages
    port = None

    def open(self):
        import serial
        if not self.d["com_port"]:
            raise RuntimeError("its COM port is not entered (commutator.com_port)")
        self.gear, number = float(self.d["gear_ratio"] or 0), int(self.d["motor_address"])
        if not 0 < self.gear <= 1000 or not 1 <= number <= 9:
            raise RuntimeError("the gear ratio has to be entered, above 0 and up to 1000, and the number of the motor 1 to 9")
        self.address, self._last = str(number), 0.0
        self.port = serial.Serial(self.d["com_port"], 9600, timeout=0.3, write_timeout=0.5)
        try:
            self._ask("T")  # whatever it does
            self._until_ready()
            self._do(f"j{MICROSTEPS}R")  # another value may be stored in it, and the cable would turn too far
            self._until_ready()
            now = int(self._ask("?0")[2])
            self._do(f"A{now}R")  # to where it is: z is only taken after an A
            self._until_ready()
            self._do(f"z{MIDDLE + now % 1024}R")  # the same place within its steps, so that it does not jump
            self._until_ready()
            self.zero = int(self._ask("?0")[2])
            if self.zero != MIDDLE + now % 1024:
                raise RuntimeError("the motor driver did not take its place")
            self._do(f"V{min(max(1, round(float(self.d['turns_per_s']) * self.gear * STEPS)), 1 << 24)}R")
        except Exception:
            self.close()
            raise
        return f"{self.title} ({self.d['com_port']}, motor {number})"

    # ------------------------------------------------------------------ messages
    def _ask(self, command: str) -> tuple[bool, int, str]:
        """(ready, error, text)"""
        if (wait := self._last + self.WAIT_S - time.monotonic()) > 0:
            time.sleep(wait)
        self.port.reset_input_buffer()
        self.port.write(f"/{self.address}{command}\r".encode())
        answer = self.port.read_until(b"\x03")
        self._last = time.monotonic()
        at = answer.find(b"/0")
        if at < 0 or len(answer) < at + 4 or not answer.endswith(b"\x03") or not answer[at + 2] & 0x40:
            raise RuntimeError("the motor driver did not answer" if not answer else "an answer of the motor driver was garbled")
        status = answer[at + 2]
        return bool(status & 0x20), status & 0x0F, answer[at + 3:-1].decode("ascii", "replace")

    def _do(self, command: str) -> bool:
        """False: it is still busy."""
        _, error, _ = self._ask(command)
        if error and error != BUSY:
            raise RuntimeError(f"the motor driver says: {ERRORS.get(error, f'error {error}')}")
        return not error

    def _until_ready(self) -> None:
        end = time.monotonic() + 3
        while not self._ask("Q")[0]:
            if time.monotonic() > end:
                raise RuntimeError("the motor does not come to rest")

    # ------------------------------------------------------------------ what it can do
    def go(self, turns):
        ready, error, _ = self._ask("Q")
        if error and error != BUSY:
            raise RuntimeError(f"the motor driver says: {ERRORS.get(error, f'error {error}')}")
        to = self.zero + round(turns * self.gear * STEPS)
        if not 1024 < to < 2 * MIDDLE - 1024:
            raise RuntimeError("it has come to the end of its count: start pyRIS again")
        return ready and self._do(f"A{to}R")

    def stop(self):
        self._ask("T")

    def close(self):
        if self.port is not None:
            self.port.close()
            self.port = None
