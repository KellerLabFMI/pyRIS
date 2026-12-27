"""The inputs of a Harp Behavior board: beams of the nose ports, digital inputs, analog inputs and the encoder at port 2, and what it does by itself: triggers for cameras and
copies of signals.

The board tells each change with the time of its own clock, and up to 1000 times a second the analog inputs and the encoder, if they are wanted. Its clock is not that of the
recorder: when something happened by the clock of the recorder follows from when it came through USB, see Clock in engine/triggers/sources.py. The time of the board is in the
file as well. To bring both together exactly, give the board the start trigger of the recording at one of its inputs.

Camera triggers: the board gives them at an even rate and tells the time of each one. They begin when the reader of the recorder has seen the start trigger, some ms after it.

Not yet run on a board.
"""

from __future__ import annotations

import threading
import time

from ...engine.device import Wire
from ...engine.licks.harpboard import problems
from ...engine.triggers.live import Signal
from ...engine.triggers.outside import EVENT_HIGH, BehaviourBoard, Came
from ...engine.triggers.sources import Clock
from .. import harp_behavior

DIGITAL = {"Port 0": "DI_PORT0", "Port 1": "DI_PORT1", "Port 2": "DI_PORT2", "DI3": "DI3"}
DIO = {"DIO0": "DIO0", "DIO1": "DIO1", "DIO2": "DIO2"}
ANALOG = {"Analog input 0": "analog_input0", "Analog input 1": "analog_input1"}
AGAIN_S = 2.0


def signals(cfg: dict) -> list[Signal]:
    """Of the real and of the simulated board."""
    out = [Signal(name, f"Digital input {name} of the Harp board: {EVENT_HIGH:g} while it is high, else 0") for name in DIGITAL]
    if cfg["harp"]["dio"]:
        out += [Signal(name, f"Line {name} of the Harp board: {EVENT_HIGH:g} while it is high, else 0") for name in DIO]
    if cfg["harp"]["analog"]:
        out += [Signal(name, f"{name} of the Harp board, as its converter gives it", "counts") for name in ANALOG]
    if cfg["harp"]["encoder"] != "off":
        out.append(Signal("Encoder", "Encoder at port 2 of the Harp board", "counts"))
    out += [Signal(f"Camera {k}", f"Triggers that the Harp board has given to camera {k}, counted from the first one", "triggers") for k in cameras(cfg)]
    return out


def cameras(cfg: dict) -> list[int]:
    return [k for k in range(2) if cfg["harp"][f"camera{k}"] != "off"]


def running(cfg: dict, recording: bool) -> set[int]:
    """The cameras that should get triggers now."""
    return {k for k in cameras(cfg) if recording or cfg["harp"][f"camera{k}"] == "always"}


class HarpBoard(BehaviourBoard):
    driver, title = "harp", "Harp Behavior board"
    wiring = (Wire("harp.port", "Serial port of the Harp board", "com"),)
    note = "Its inputs become traces for triggers. They are saved beside each recording with the time of the Harp clock."

    def __init__(self, cfg: dict, **more):
        super().__init__(cfg, **more)
        self._board, self._over = None, threading.Event()
        self._wake = threading.Event()  # a recording has begun or ended, or it is over
        self._recording = False
        self._running: set[int] = set()  # cameras
        self._count = [0, 0]
        self._high: dict[str, bool] = {}
        self._clock = Clock()
        self._why = "Not connected yet"

    def signals(self):
        return signals(self.cfg)

    def open(self) -> str:
        if wrong := problems(self.cfg["harp"]):
            raise ValueError(" ".join(wrong))
        self._board = harp_behavior.take(self.cfg["harp"]["port"])
        return f"Harp Behavior board (firmware {self._board.firmware}) is connected"

    def start(self) -> None:
        self._begin()
        threading.Thread(target=self._watch, name="inputs of the Harp board", daemon=True).start()

    def _begin(self) -> None:
        self._high, self._clock, self._running = {}, Clock(), set()
        self._board.listen(self._found, self.cfg["harp"])
        self._wake.set()

    def recording(self, on: bool) -> None:
        self._recording = on
        self._wake.set()

    def _run_cameras(self, board) -> None:
        wanted = running(self.cfg, self._recording)
        for k in self._running - wanted:
            board.cameras_off(k)
        for k in wanted - self._running:
            self._count[k] = 0
            board.cameras(k, self.cfg["harp"][f"camera{k}_hz"])
        self._running = wanted

    def _watch(self) -> None:
        """If it does not answer any more it is tried again and again."""
        while not self._over.is_set():
            if self._wake.wait(0.2):
                self._wake.clear()
            board = self._board
            if board is not None and not board.problem:
                try:
                    self._run_cameras(board)
                except Exception as error:
                    board.problem = board.problem or str(error)
            if board is not None and board.problem:
                self._why, self._board = board.problem, None
                harp_behavior.leave(board)
                self._said(f"The Harp board does not answer any more: {self._why}. No trigger comes from there. pyRIS tries again.", "ERROR")
            elif board is None and not self._over.wait(AGAIN_S):
                try:
                    self._board = harp_behavior.take(self.cfg["harp"]["port"])
                    self._begin()
                    self._said("The Harp board is connected again.")
                except Exception as error:
                    self._why = str(error)

    def _found(self, harp_s: float, kind: str, payload) -> None:
        now = time.perf_counter()
        at = float(self._clock([harp_s], now)[0]) if harp_s is not None else now
        told = "" if harp_s is None else f"{harp_s:.6f}"
        if kind.startswith("camera"):
            k = int(kind[-1])
            self._count[k] += 1
            self._came(Came("value", f"Camera {k}", float(self._count[k]), at, (told, f"Camera {k}", self._count[k])))
            return
        if kind in ("digital", "dio"):
            for name, bit in (DIGITAL if kind == "digital" else DIO).items():
                high = bool(payload & self._board_bit(kind, bit))
                if self._high.get(name) != high:
                    self._high[name] = high
                    self._came(Came("value", name, EVENT_HIGH * high, at, (told, name, int(high))))
            return
        for name, field in (ANALOG if self.cfg["harp"]["analog"] else {}).items():
            value = int(getattr(payload, field))
            self._came(Came("value", name, float(value), at, (told, name, value)))
        if self.cfg["harp"]["encoder"] != "off":
            value = int(payload.encoder)
            self._came(Came("value", "Encoder", float(value), at, (told, "Encoder", value)))

    @staticmethod
    def _board_bit(kind: str, name: str):
        from harp.device import behavior
        return (behavior.DigitalInputs if kind == "digital" else behavior.PortDIOLines)[name]

    @property
    def connected(self) -> bool:
        return self._board is not None and not self._board.problem

    def state(self) -> tuple[str, str]:
        return ("ok", f"The Harp board is connected (firmware {self._board.firmware})") if self.connected else ("error", f"The Harp board does not answer: {self._why}")

    def close(self) -> None:
        self._over.set()
        self._wake.set()
        board, self._board = self._board, None
        if board is not None:
            harp_behavior.leave(board)
