"""The inputs of an Arduino, Teensy, Pico or ESP32 with the firmware of pyRIS: digital inputs with names, analog inputs, an encoder, and triggers for two cameras.

As with the Harp board (harp.py) each change comes with the time of the board's own clock, and when something happened by the clock of the recorder follows from when it came
through USB. To bring both together exactly, give the board the start trigger of the recording at one of its inputs.

Not yet run on a board.
"""

from __future__ import annotations

import threading
import time

from ...engine.device import Wire
from ...engine.licks import mcu
from ...engine.triggers.live import Signal
from ...engine.triggers.outside import EVENT_HIGH, BehaviourBoard, Came
from ...engine.triggers.sources import Clock
from .. import microcontroller

AGAIN_S = 2.0


def signals(cfg: dict) -> list[Signal]:
    s = cfg["microcontroller"]
    out = [Signal(name, f"Pin {pin} of the microcontroller: {EVENT_HIGH:g} while it is high, else 0") for name, (pin, _) in mcu.inputs(s["inputs"]).items()]
    out += [Signal(f"Analog {k}", f"Analog input {k} of the microcontroller, as its converter gives it", "counts") for k in range(int(s["analog"]))]
    if mcu.encoder(s["encoder"]):
        out.append(Signal("Encoder", "Encoder at the microcontroller, all counts together", "counts"))
    return out + [Signal(f"Camera {k}", f"Triggers that the microcontroller has given to camera {k}, counted from the first one", "triggers") for k in mcu.cameras(s)]


class MicrocontrollerBoard(BehaviourBoard):
    driver, title = "microcontroller", "Microcontroller"
    wiring = (Wire("microcontroller.port", "Serial port of the microcontroller", "com", hint="As in the device manager, for example COM5"),)
    note = "Its inputs become traces for triggers. They are saved beside each recording with the time of its clock. Most of these boards take at most 3.3 V at an input."

    def __init__(self, cfg: dict, **more):
        super().__init__(cfg, **more)
        self._board, self._over = None, threading.Event()
        self._wake = threading.Event()  # a recording has begun or ended, or it is over
        self._recording = False
        self._running: set[int] = set()  # cameras
        self._high: dict[str, bool] = {}
        self._clock, self._lost = Clock(), 0
        self._why = "Not connected yet"

    def signals(self):
        return signals(self.cfg)

    def open(self) -> str:
        if wrong := mcu.problems(self.cfg["microcontroller"]):
            raise ValueError(" ".join(wrong))
        self._board = microcontroller.take(self.cfg["microcontroller"])
        return f"{self._board.name} (firmware {self._board.firmware}) is connected"

    def start(self) -> None:
        try:
            self._begin()
        except Exception as error:
            self._why, board, self._board = str(error), self._board, None
            microcontroller.leave(board)
            self._said(f"The inputs of the microcontroller cannot be used: {error}", "ERROR")
        threading.Thread(target=self._watch, name="inputs of the microcontroller", daemon=True).start()

    def _begin(self) -> None:
        self._high, self._clock, self._running, self._lost = {}, Clock(), set(), 0
        self._board.listen(self._found, self.cfg["microcontroller"])
        self._wake.set()

    def recording(self, on: bool) -> None:
        self._recording = on
        self._wake.set()

    def _run_cameras(self, board) -> None:
        s = self.cfg["microcontroller"]
        wanted = {k for k in mcu.cameras(s) if self._recording or s[f"camera{k}"] == "always"}
        if wanted != self._running:
            board.cameras(wanted)
            self._running = wanted

    def _look_for_lost(self, board) -> None:
        if (n := board.lost()) > self._lost:
            self._said(f"The microcontroller had no room for {n - self._lost} changes of its inputs or triggers: they are missing in the file.", "ERROR")
        self._lost = n

    def _watch(self) -> None:
        """If it does not answer any more it is tried again and again."""
        while not self._over.is_set():
            if self._wake.wait(0.2):
                self._wake.clear()
            board = self._board
            if board is not None and not board.problem:
                try:
                    self._run_cameras(board)
                    self._look_for_lost(board)
                except Exception as error:
                    board.problem = board.problem or str(error)
            if board is not None and board.problem:
                self._why, self._board = board.problem, None
                microcontroller.leave(board)
                self._said(f"The microcontroller cannot be used any more: {self._why}. No trigger comes from there. pyRIS tries again.", "ERROR")
            elif board is None and not self._over.wait(AGAIN_S):
                self._again()

    def _again(self) -> None:
        board = None
        try:
            board = self._board = microcontroller.take(self.cfg["microcontroller"])
            self._begin()
            self._said("The microcontroller is connected again.")
        except Exception as error:
            self._why, self._board = str(error), None
            if board is not None:
                microcontroller.leave(board)

    def _found(self, board_s: float, kind: str, payload) -> None:
        now, s = time.perf_counter(), self.cfg["microcontroller"]
        at, told = float(self._clock([board_s], now)[0]), f"{board_s:.6f}"
        if kind == "inputs":
            for k, name in enumerate(mcu.inputs(s["inputs"])):
                high = bool(int(payload) >> k & 1)
                if self._high.get(name) != high:
                    self._high[name] = high
                    self._came(Came("value", name, EVENT_HIGH * high, at, (told, name, int(high))))
        elif kind == "frame":
            name, count = f"Camera {int(payload[0])}", int(payload[1])
            self._came(Came("value", name, float(count), at, (told, name, count)))
        elif kind == "count":
            self._came(Came("value", "Encoder", float(payload), at, (told, "Encoder", int(payload))))
        else:
            for k in range(int(s["analog"])):
                self._came(Came("value", f"Analog {k}", float(payload[k]), at, (told, f"Analog {k}", int(payload[k]))))

    @property
    def connected(self) -> bool:
        return self._board is not None and not self._board.problem

    def state(self) -> tuple[str, str]:
        board = self._board
        return ("ok", f"{board.name} is connected (firmware {board.firmware})") if board is not None and not board.problem else ("error", f"The microcontroller cannot be used: {self._why}")

    def close(self) -> None:
        self._over.set()
        self._wake.set()
        board, self._board = self._board, None
        if board is not None:
            microcontroller.leave(board)
