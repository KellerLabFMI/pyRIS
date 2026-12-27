"""The inputs of a Harp Behavior board: beams of the nose ports, digital inputs, analog inputs and the encoder at port 2.

The board tells each change with the time of its own clock, and up to 1000 times a second the analog inputs and the encoder, if they are wanted. Its clock is not that of the
recorder: when something happened by the clock of the recorder follows from when it came through USB, see Clock in engine/triggers/sources.py. The time of the board is in the
file as well. To bring both together exactly, give the board the start trigger of the recording at one of its inputs.

Not yet run on a board.
"""

from __future__ import annotations

import threading
import time

from ...engine.device import Wire
from ...engine.triggers.live import Signal
from ...engine.triggers.outside import EVENT_HIGH, BehaviourBoard, Came
from ...engine.triggers.sources import Clock
from .. import harp_behavior

DIGITAL = {"Port 0": "DI_PORT0", "Port 1": "DI_PORT1", "Port 2": "DI_PORT2", "DI3": "DI3"}
ANALOG = {"Analog input 0": "analog_input0", "Analog input 1": "analog_input1"}
AGAIN_S = 2.0


def signals(cfg: dict) -> list[Signal]:
    """Of the real and of the simulated board."""
    out = [Signal(name, f"Digital input {name} of the Harp board: {EVENT_HIGH:g} while it is high, else 0") for name in DIGITAL]
    if cfg["harp"]["analog"]:
        out += [Signal(name, f"{name} of the Harp board, as its converter gives it", "counts") for name in ANALOG]
    if cfg["harp"]["encoder"] != "off":
        out.append(Signal("Encoder", "Encoder at port 2 of the Harp board", "counts"))
    return out


class HarpBoard(BehaviourBoard):
    driver, title = "harp", "Harp Behavior board"
    wiring = (Wire("harp.port", "Serial port of the Harp board", "com"),)
    note = "Its inputs become traces for triggers. They are saved beside each recording with the time of the Harp clock."

    def __init__(self, cfg: dict, **more):
        super().__init__(cfg, **more)
        self._board, self._over = None, threading.Event()
        self._high: dict[str, bool] = {}
        self._clock = Clock()
        self._why = "Not connected yet"

    def signals(self):
        return signals(self.cfg)

    def open(self) -> str:
        self._board = harp_behavior.take(self.cfg["harp"]["port"])
        return f"Harp Behavior board (firmware {self._board.firmware}) is connected"

    def start(self) -> None:
        self._begin()
        threading.Thread(target=self._watch, name="inputs of the Harp board", daemon=True).start()

    def _begin(self) -> None:
        self._high, self._clock = {}, Clock()
        self._board.listen(self._found, bool(self.cfg["harp"]["analog"]), self.cfg["harp"]["encoder"])

    def _watch(self) -> None:
        """If it does not answer any more it is tried again and again."""
        while not self._over.wait(0.2):
            board = self._board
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
        if kind == "digital":
            for name, bit in DIGITAL.items():
                high = bool(payload & self._board_bit(bit))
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
    def _board_bit(name: str):
        from harp.device import behavior
        return behavior.DigitalInputs[name]

    @property
    def connected(self) -> bool:
        return self._board is not None and not self._board.problem

    def state(self) -> tuple[str, str]:
        return ("ok", f"The Harp board is connected (firmware {self._board.firmware})") if self.connected else ("error", f"The Harp board does not answer: {self._why}")

    def close(self) -> None:
        self._over.set()
        board, self._board = self._board, None
        if board is not None:
            harp_behavior.leave(board)
