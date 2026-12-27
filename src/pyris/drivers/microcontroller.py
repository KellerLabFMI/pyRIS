"""An Arduino Uno or Mega, a Teensy 4, a Raspberry Pi Pico or an ESP32 with the firmware of pyRIS (firmware/pyris_io), one connection for everything that pyRIS does with it: its
outputs (valves/microcontroller.py) and its inputs (behaviour_board/microcontroller.py). A serial port can be opened only once.

It speaks the Harp protocol, so the serial port and the messages are those of harp-serial of the Harp developers (extra behaviour-board-harp, MIT licence).

Safety: the board times each pulse. Before each one it has to confirm its length; it refuses one that is longer than the limit it was given for this output. pyRIS asks for its state
several times during `silence_s`; when that stops, the board sets all outputs low by itself, and says so afterwards. After a restart of the board nothing is an output until pyRIS
has set it up again.

The firmware ran on a computer (tests) and, for the Uno, in a simulator of the chip. Not yet on a board. CHECK there with an oscilloscope, before a mouse is there: length of the
pulses, all outputs low after a pulse, after Stop in the middle of a pulse, when the program is ended by force, when the USB cable is pulled and while the board starts.
"""

from __future__ import annotations

import threading
import time

from ..engine.licks import mcu

INTERFACE = 1  # PYRIS_INTERFACE in firmware/pyris_io/core.h
BOARDS = {0: "test", 1: "Arduino Uno", 2: "Arduino Mega", 3: "Teensy 4", 4: "Raspberry Pi Pico", 5: "Raspberry Pi Pico 2", 6: "ESP32", 7: "ESP32-S3"}
WHY = {1: "it heard nothing from pyRIS for too long", 2: "the serial port was closed", 3: "an output was not low in time", 4: "its program stood still"}
STARTS_S = 6.0  # an Arduino restarts when its port is opened
ANSWER_S = 2.0

_boards: dict[str, Board] = {}  # port -> its connection
_lock = threading.Lock()


def _transport(port: str):
    from harp.serial import SerialTransport
    return SerialTransport(port)


def _registers():
    from harp.protocol import RegisterS32, RegisterU8, RegisterU16, RegisterU16Array, RegisterU32Array

    def one(base, address):
        return type(f"{base.__name__}_{address}", (base,), {"address": address})
    return {"operation": one(RegisterU8, 10), "firmware_h": one(RegisterU8, 6), "firmware_l": one(RegisterU8, 7),
            "interface": one(RegisterU16, 32), "abilities": RegisterU32Array(33, length=10), "silence": one(RegisterU16, 34), "state": one(RegisterU8, 35),
            "release": one(RegisterU8, 36), "line": RegisterU32Array(40, length=4), "pattern": RegisterU32Array(41, length=3), "length": RegisterU32Array(42, length=2),
            "set": one(RegisterU8, 43), "clear": one(RegisterU8, 44), "high": one(RegisterU8, 45), "camera": RegisterU32Array(50, length=4), "run": one(RegisterU8, 51),
            "frame": RegisterU32Array(52, length=2), "input": RegisterU16Array(60, length=4), "inputs": one(RegisterU8, 61), "analog": RegisterU16Array(62, length=2),
            "analogs": RegisterU16Array(63, length=4), "encoder": RegisterU16Array(64, length=3), "count": one(RegisterS32, 65), "lost": one(RegisterU16, 70)}


class Board:
    def __init__(self, port: str, silence_s: float):
        try:
            from harp.device import client
        except ImportError as error:
            raise RuntimeError("the packages for Harp are missing (uv sync --extra behaviour-board-harp)") from error
        self.r, self._refused = _registers(), client.DeviceError
        self.port, self.users, self.problem = port, 0, ""
        self._using = threading.Lock()  # one message at a time: the answer to the first would else count for the second
        self._slots: dict[int, int] = {}  # pin -> its number in the board
        self._over = threading.Event()
        self._device = client.Device(_transport(port))
        self._device.open()
        try:
            self._greet()
            if (theirs := int(self.read("interface"))) != INTERFACE:
                raise RuntimeError(f"The firmware of the microcontroller at {port} does not fit this version of pyRIS (interface {theirs}, needed {INTERFACE}). "
                                   "Load the one of firmware/pyris_io again.")
            self.firmware = f"{int(self.read('firmware_h'))}.{int(self.read('firmware_l'))}"
            can = [int(v) for v in self.read("abilities")]
            self.name = BOARDS.get(can[0], "microcontroller")
            self.analog_bits, self.analog_hz, self.shortest_us = can[5:8]
            self.write("release", 1)
            self._same("silence", round(silence_s * 1000), "the time without a word from pyRIS in ms:")
            self.write("operation", 1)  # events, please
        except Exception:
            self._device.close()
            raise
        self._look_s = min(0.5, silence_s / 5)
        threading.Thread(target=self._watch, name="microcontroller", daemon=True).start()

    def _greet(self) -> None:
        """It may just be starting."""
        last = time.monotonic() + STARTS_S
        self._device.REPLY_TIMEOUT = 0.4
        while True:
            try:
                self.read("interface")
                break
            except TimeoutError:
                if time.monotonic() > last:
                    raise RuntimeError(f"Nothing with the firmware of pyRIS answers at {self.port}. Is it the right port, and is the firmware loaded (docs/microcontrollers.md)?") from None
            except self._refused as error:
                raise RuntimeError(f"The device at {self.port} speaks the Harp protocol, but it does not have the firmware of pyRIS.") from error
        self._device.REPLY_TIMEOUT = ANSWER_S

    def read(self, register: str):
        with self._using:
            return self._device.read(self.r[register]).payload

    def write(self, register: str, value):
        """Returns what the board says that it has taken. ValueError if it refuses it, RuntimeError if it does not answer."""
        with self._using:
            try:
                return self._device.write(self.r[register], value).payload
            except self._refused:
                raise ValueError(f"The microcontroller has refused this: {register} {value}.") from None
            except Exception as error:
                self.problem = self.problem or f"{type(error).__name__}: {error}"
                raise RuntimeError(f"The microcontroller at {self.port} does not answer: {error}") from error

    def _same(self, register: str, value, words: str) -> None:
        said = self.write(register, value)
        said, wanted = ([int(v) for v in said], [int(v) for v in value]) if isinstance(value, (list, tuple)) else (int(said), int(value))
        if said != wanted:
            raise RuntimeError(f"The microcontroller has not taken {words} {wanted}, it says {said}. Nothing is opened.")

    def _watch(self) -> None:
        """Tells the board that pyRIS is there, and sees when it has stopped by itself."""
        while not self._over.wait(self._look_s):
            try:
                if why := int(self.read("state")):
                    self.problem = self.problem or f"it has set all outputs low, because {WHY.get(why, f'of the reason {why}')}"
            except Exception as error:
                self.problem = self.problem or f"{type(error).__name__}: {error}"
            if self.problem:
                return

    # ------------------------------------------------------------------ outputs
    def prepare(self, longest_us: dict[int, int], pause_us: int, patterns: dict[int, tuple[int, int]]) -> None:
        """These pins are outputs from now on, low, each with the longest time that the board allows for it."""
        self.low(longest_us)
        for pin, longest in longest_us.items():
            if longest < self.shortest_us:
                raise ValueError(f"Pin {pin}: the shortest pulse of the {self.name} is {self.shortest_us} µs.")
            if pin not in self._slots:
                if len(self._slots) >= mcu.OUTPUTS:
                    raise ValueError(f"The microcontroller has {mcu.OUTPUTS} outputs for pyRIS, and all are in use. Restart pyRIS after a change of many lines.")
                slot = len(self._slots)
            else:
                slot = self._slots[pin]
            try:
                self._same("line", [slot, pin, longest, pause_us], f"the limits of pin {pin}:")
            except ValueError:
                raise ValueError(f"Pin {pin} of the {self.name} cannot be an output: it has another task there, or is in use. See docs/microcontrollers.md.") from None
            self._slots[pin] = slot
            period, high = patterns.get(pin, (0, 0))
            try:
                self._same("pattern", [slot, period, high], f"the pattern of pin {pin}:")
            except ValueError:
                raise ValueError(f"Pin {pin}: this pattern is too fast for the {self.name}.") from None

    def pulse(self, pin: int, us: int) -> None:
        slot = self._slots[pin]
        try:
            self._same("length", [slot, us], f"the length for pin {pin} in µs:")
            self.write("set", 1 << slot)
        except ValueError as error:
            raise RuntimeError(f"The microcontroller has refused {us:,} µs for pin {pin}. Nothing was opened.") from error

    def low(self, pins) -> None:
        if mask := sum(1 << self._slots[p] for p in pins if p in self._slots):
            self.write("clear", mask)

    # ------------------------------------------------------------------ inputs
    def listen(self, found, s: dict) -> None:
        """found(seconds by the clock of the board, "inputs" | "analogs" | "count" | "frame", payload) in a thread of its own. s: cfg["microcontroller"]"""
        for kind in ("inputs", "analogs", "count", "frame"):
            self._device.subscribe(self.r[kind], lambda m, kind=kind: found(m.timestamp, kind, m.payload))
        for k, (name, (pin, pullup)) in enumerate(mcu.inputs(s["inputs"]).items()):
            self._set_up("input", [k, pin, int(pullup), int(s["quiet_ms"])], f"The input {name}: pin {pin}")
        if n := int(s["analog"]):
            if n > (there := 3 if self.name.startswith("Raspberry") else mcu.ANALOGS):
                raise ValueError(f"The {self.name} has {there} analog inputs, not {n}.")
            if s["analog_hz"] > self.analog_hz:
                raise ValueError(f"The {self.name} reads its analog inputs at most {self.analog_hz} times a second.")
            self._set_up("analog", [(1 << n) - 1, int(s["analog_hz"])], "The analog inputs")
        if pins := mcu.encoder(s["encoder"]):
            self._set_up("encoder", [*pins, int(s["encoder_hz"])], f"The encoder: a pin of {pins[0]} and {pins[1]}")
        for k in mcu.cameras(s):
            self._set_up("camera", [k, int(s[f"camera{k}_pin"]), round(1e6 / s[f"camera{k}_hz"]), int(s[f"camera{k}_us"])], f"Camera {k}: its pin or its rate")
        with self._using:
            now = self._device.read(self.r["inputs"])
        found(now.timestamp, "inputs", now.payload)

    def _set_up(self, register: str, value: list, words: str) -> None:
        try:
            self._same(register, value, f"{words}:")
        except ValueError:
            raise ValueError(f"{words} cannot be used for this on the {self.name}. See docs/microcontrollers.md.") from None

    def cameras(self, wanted: set[int]) -> None:
        """These get triggers from now on, no others."""
        self._same("run", sum(1 << k for k in wanted), "the cameras")

    def lost(self) -> int:
        """Events that found no room in the board since it was connected."""
        return int(self.read("lost"))

    def close(self) -> None:
        self._over.set()
        try:
            if not self.problem:
                self.write("release", 1)
                self.write("operation", 0)
        finally:
            self._device.close()


def take(s: dict) -> Board:
    """The connection of this port, for one more user. Give it back with leave(). s: cfg["microcontroller"]"""
    port = str(s["port"] or "").strip()
    if not port:
        raise RuntimeError("The serial port of the microcontroller is not entered (Settings, Microcontroller).")
    with _lock:
        board = _boards.get(port)
        if board is not None and board.problem:  # it was unplugged, for example
            _boards.pop(port).close()
            board = None
        if board is None:
            board = _boards[port] = Board(port, float(s["silence_s"]))
        board.users += 1
        return board


def leave(board: Board) -> None:
    with _lock:
        board.users -= 1
        if board.users <= 0:
            if _boards.get(board.port) is board:
                del _boards[board.port]
                board.close()
