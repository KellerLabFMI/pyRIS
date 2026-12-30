"""Valves for water and air, lights, BNC and wire outputs of a Bpod State Machine (Sanworks) r0.7 to r2, with its own firmware 22 or 23.

Each opening is a state machine of one state: the Bpod sets the output, waits for its own timer in steps of 0.1 ms, sets it low and ends. So a program that stands still leaves no valve
open. It runs one at a time, so openings come one after the other.

Written after the published source of the firmware (github.com/sanworks/Bpod_StateMachine_Firmware); nothing of it is copied. pyRIS takes the place of the Bpod software of Sanworks: only
one of the two can use the port.

Not yet run on a Bpod. CHECK there with an oscilloscope, before a mouse is there: how long an opening is, that the output is low after it, after Stop in the middle of one, and when the
program is ended by force or the cable is pulled in the middle of one.
"""

from __future__ import annotations

import struct
import time

from ...engine.device import Wire
from ...engine.licks.valves import BPOD, Valves, split_line

FIRMWARE = (22, 23)
MACHINES = {2: "Bpod r0.7 to r1", 3: "Bpod r2", 4: "Bpod 2+"}
KINDS = {"Valve": "V", "BNC": "B", "Wire": "W", "PWM": "P"}  # letter of the board's own list of outputs
TICK_S = 1e-4
ANSWER_S = 2.0


def _port(name: str):
    import serial
    return serial.Serial(name, 115200, timeout=ANSWER_S, write_timeout=ANSWER_S)


class Machine:
    """What pyRIS needs of the board. Not safe for several threads: Valves takes care of it."""

    def __init__(self, port: str):
        self.port = port
        self._serial = _port(port)
        try:
            self._greet()
            self._ask()
        except Exception:
            self._serial.close()
            raise

    def _read(self, n: int, seconds: float = ANSWER_S) -> bytes:
        self._serial.timeout = seconds
        got = self._serial.read(n)
        if len(got) != n:
            raise RuntimeError(f"The Bpod at {self.port} does not answer.")
        return got

    def _greet(self) -> None:
        last = time.monotonic() + 3
        while time.monotonic() < last:
            self._serial.reset_input_buffer()
            self._serial.write(b"6")
            until = time.monotonic() + 0.5
            self._serial.timeout = 0.1
            while time.monotonic() < until:  # until it is greeted it says 222 again and again
                if self._serial.read(1) == b"5":
                    time.sleep(0.05)
                    self._serial.reset_input_buffer()
                    return
        raise RuntimeError(f"No Bpod answers at {self.port}. Is it the right port, and is the Bpod software closed?")

    def _ask(self) -> None:
        self._serial.write(b"F")
        self.firmware, self.machine = struct.unpack("<HH", self._read(4))
        if self.firmware not in FIRMWARE or self.machine not in MACHINES or (self.machine == 4 and self.firmware < 23):
            raise RuntimeError(f"pyRIS knows the Bpod State Machine r0.7 to 2+ with firmware {FIRMWARE[0]} or {FIRMWARE[1]}. This one is of type {self.machine} with firmware {self.firmware}.")
        self.name = MACHINES[self.machine]
        self._serial.write(b"G")
        if self._read(1) != b"\1":
            raise RuntimeError("This Bpod sends the times of its events only at the end. pyRIS needs a firmware that sends them at once.")
        self._serial.write(b"H")
        _, period_us, _ = struct.unpack("<HHB", self._read(5))
        if self.firmware >= 23:
            self._read(1)
        if period_us != round(TICK_S * 1e6):
            raise RuntimeError(f"This Bpod counts in steps of {period_us} µs, pyRIS expects {TICK_S * 1e6:g} µs.")
        self.timers, _, _ = self._read(3)
        self._read(self._read(1)[0])  # inputs
        self.outputs = self._read(self._read(1)[0]).decode("ascii", "replace")

    def output(self, name: str) -> int | None:
        """Number of this output (Valve1) in the list of the board."""
        kind = name.rstrip("0123456789")
        places = [i for i, letter in enumerate(self.outputs) if letter == KINDS[kind]]
        k = int(name[len(kind):]) - 1
        return places[k] if k < len(places) else None

    def matrix(self, output: int, value: int, ticks: int) -> bytes:
        """One state: this output has this value for so many steps of the timer, then the end."""
        wide = "<HHH" if self.machine == 4 else "<BBB"
        width = "<" + ("I" if self.timers > 16 else "H" if self.timers > 8 else "B")
        body = bytes([1, 0, 0, 0, 1, 0]) + struct.pack(wide, 1, output, value) + bytes(5)  # states, numbers of the rest; after the timer: the end; no inputs; outputs; nothing else
        if self.machine == 4:
            body += bytes(2)
        body += struct.pack(width, 0) * 2 + struct.pack("<I", ticks)
        return body + (b"\0" if self.firmware >= 23 else b"")

    def run(self, output: int, value: int, ticks: int) -> None:
        body = self.matrix(output, value, ticks)
        self._serial.reset_input_buffer()
        self._serial.write(b"C" + struct.pack("<BBH", 1, 0, len(body)) + body)
        if self._read(1) != b"\1":
            raise RuntimeError(f"The Bpod at {self.port} has refused the opening.")
        self._read(8)  # when it started

    def ended(self, seconds: float) -> None:
        """Waits until the state machine is over. RuntimeError if it does not end in time."""
        last = time.monotonic() + seconds
        while True:
            kind, n = self._read(2, max(0.001, last - time.monotonic()))
            if kind == 1:  # events
                events = self._read(n, 0.5)
                if 255 in events:
                    self._read(16, 0.5)  # its own count of what it did
                    return
                self._read(4, 0.5)
            elif kind != 2:
                raise RuntimeError(f"The Bpod at {self.port} has sent something that pyRIS does not know ({kind}).")

    def stop(self) -> None:
        """It ends what runs and sets its outputs low."""
        self._serial.write(b"X")

    def close(self) -> None:
        try:
            self._serial.write(b"Z")
        finally:
            self._serial.close()


class BpodValves(Valves):
    driver, title = "bpod", "Bpod State Machine"
    wiring = (Wire("bpod.port", "Serial port of the Bpod", "com", hint="As in the device manager, for example COM6"),
              *(Wire(f"valves.{key}.line", f"Output of {words}", "text", needed=False, hint="Bpod/Valve1")
                for key, words in (("water_a", "the water valve A"), ("water_b", "the water valve B"), ("puff", "the air puff"), ("cue", "the cue"))))
    note = "Close the Bpod software first: only one program can use the port. Measure each output before an animal is there."

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self._machine: Machine | None = None
        self._outputs: dict[str, tuple[int, int]] = {}  # name -> number, value
        self._runs = False  # one that has not been seen to end
        self._problem = ""

    def open(self) -> str:
        port = str(self.cfg["bpod"]["port"] or "").strip()
        if not port:
            raise RuntimeError("The serial port of the Bpod is not entered (Settings, Training).")
        self._machine = Machine(port)
        self._machine.stop()
        self.label = f"{self._machine.name} (firmware {self._machine.firmware})"
        return self.label

    def _prepare(self, lines):
        if other := [line for line in lines if split_line(line)[0] != BPOD]:
            raise ValueError(f"{', '.join(other)}: an output of the Bpod has the form {BPOD}/Valve1.")
        if self._problem:  # it was unplugged, for example
            old, self._machine = self._machine, None
            if old is not None:
                try:
                    old.close()
                except Exception:
                    pass  # it is gone
            self.open()
            self._problem = ""
        self._low()
        found = {}
        for name in (split_line(line)[1] for line in lines):
            if (number := self._machine.output(name)) is None:
                raise ValueError(f"The {self.label} has no output {name}.")
            found[name] = number, 255 if name.startswith("PWM") else 1
        self._outputs = found

    def _over(self, line):
        if split_line(line)[1] not in self._outputs:
            raise RuntimeError(f"{line} is not one of the lines in use.")
        if self._problem:
            raise RuntimeError(f"The Bpod cannot be used: {self._problem}")
        return not self._runs or time.perf_counter() >= self._until

    def _pulse(self, line, ms):
        ticks = round(ms / 1000 / TICK_S)
        if not 1 <= ticks < 2 ** 32:
            raise ValueError(f"A Bpod cannot time {ms:g} ms.")
        try:
            self._see_end()
            self._machine.run(*self._outputs[split_line(line)[1]], ticks)
        except Exception as error:
            self._problem = str(error)
            raise
        self._runs, self._until = True, time.perf_counter() + ms / 1000

    def _see_end(self):
        if self._runs:
            self._machine.ended(1.0)
            self._runs = False

    def _low(self):
        if self._machine is None or self._problem:
            return
        try:
            self._machine.stop()
        except Exception as error:
            self._problem = str(error)
            raise RuntimeError(f"The Bpod does not answer: {error}") from error
        self._runs = False
        time.sleep(0.01)  # the message of its end, thrown away before the next opening

    def close(self):
        machine = self._machine
        if machine is None:
            return
        try:
            super().close()
        finally:
            self._machine = None
            if not self._problem:
                machine.close()
