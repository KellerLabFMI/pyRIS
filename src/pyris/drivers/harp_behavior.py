"""The Harp Behavior board (harp-tech.org, WhoAmI 1216), one connection for everything that pyRIS does with it: its outputs (valves/harp.py) and its inputs
(behaviour_board/harp.py). A serial port can be opened only once.

Needs the extra harp: harp-serial and harp-behavior of the Harp developers (MIT licence). Registers and their meaning: github.com/harp-tech/device.behavior, device.yml.

Safety: an output is only opened as a pulse of the board itself. Before each one the board has to confirm the length of the pulse and that the pulse is switched on for this
output; without that nothing is opened. If the program ends, the board still ends the pulse.

Not yet run on a board. CHECK there with an oscilloscope, before a mouse is there: length of the pulses, all outputs low after a pulse, after Stop in the middle of a pulse, and
when the program is ended by force or the USB cable is pulled in the middle of a pulse.
"""

from __future__ import annotations

import threading

OUTPUTS = {  # name -> (name in DigitalOutputs, register with the length of its pulse)
    **{f"SupplyPort{k}": (f"SUPPLY_PORT{k}", f"PulseSupplyPort{k}") for k in range(3)},
    **{f"DOPort{k}": (f"DO_PORT{k}", f"PulseDOPort{k}") for k in range(3)},
    **{f"DO{k}": (f"DO{k}", f"PulseDO{k}") for k in range(4)},
}
LONGEST_MS = 65535
LOOK_S = 1.0  # so often it is asked whether it still answers

_boards: dict[str, Board] = {}  # port -> its connection
_lock = threading.Lock()


def _transport(port: str):
    from harp.serial import SerialTransport
    return SerialTransport(port)


class Board:
    def __init__(self, port: str):
        try:
            from harp.device import behavior, client, core
        except ImportError as error:
            raise RuntimeError("the packages for Harp are missing (uv sync --extra harp)") from error
        self.b, self.core = behavior, core
        self.port, self.users, self.problem = port, 0, ""
        self._device = client.Device(_transport(port), behavior)
        self._device.open()  # asks which device it is, and refuses another one
        try:
            self._write(core.OperationControl, core.OperationControlPayload(
                operation_mode=core.OperationMode.ACTIVE, dump_registers=False, mute_replies=False, visual_indicators=core.EnableFlag.ENABLED,
                operation_led=core.EnableFlag.ENABLED, heartbeat=core.EnableFlag.DISABLED))
            self._write(behavior.EventEnable, behavior.Events(0))  # until somebody listens
            self.firmware = f"{int(self._read(core.FirmwareVersionHigh))}.{int(self._read(core.FirmwareVersionLow))}"
        except Exception:
            self._device.close()
            raise
        self._over = threading.Event()
        threading.Thread(target=self._watch, name="Harp board", daemon=True).start()

    def _read(self, register):
        return self._device.read(register).payload

    def _write(self, register, value):
        """Returns what the board says that it has now."""
        try:
            return self._device.write(register, value).payload
        except Exception as error:
            self.problem = self.problem or f"{type(error).__name__}: {error}"
            raise RuntimeError(f"The Harp board at {self.port} does not answer: {error}") from error

    def _watch(self) -> None:
        while not self._over.wait(LOOK_S):
            try:
                self._read(self.core.WhoAmI)
            except Exception as error:
                self.problem = self.problem or f"{type(error).__name__}: {error}"
                return

    # ------------------------------------------------------------------ outputs
    def _mask(self, outputs):
        mask = self.b.DigitalOutputs(0)
        for o in outputs:
            mask |= self.b.DigitalOutputs[OUTPUTS[o][0]]
        return mask

    def prepare(self, outputs) -> None:
        """All low, and each opens only as a pulse from now on. The function of the others stays as it is."""
        mask = self._mask(outputs)
        self.low(outputs)
        self._write(self.b.OutputPulseEnable, self._read(self.b.OutputPulseEnable) | mask)
        if self._read(self.b.OutputPulseEnable) & mask != mask:
            raise RuntimeError("The Harp board has not switched the pulses of these outputs on, so it would not close them by itself. Nothing is opened.")

    def pulse(self, output: str, ms: int) -> None:
        mask, register = self._mask([output]), getattr(self.b, OUTPUTS[output][1])
        if int(self._write(register, ms)) != ms or self._read(self.b.OutputPulseEnable) & mask != mask:
            raise RuntimeError(f"The Harp board has not confirmed the {ms} ms for {output}. Nothing was opened.")
        self._write(self.b.OutputSet, mask)

    def low(self, outputs) -> None:
        if outputs:
            self._write(self.b.OutputClear, self._mask(outputs))

    # ------------------------------------------------------------------ inputs
    def listen(self, found, analog: bool, encoder: str) -> None:
        """found(seconds of the Harp clock, "digital" | "analog", payload) in a thread of its own. encoder: off | position | displacement"""
        b = self.b
        if encoder != "off":
            self._write(b.EncoderMode, b.EncoderModeMask[encoder.upper()])
        self._write(b.EnableEncoders, b.EncoderInputs.ENCODER_PORT2 if encoder != "off" else b.EncoderInputs(0))
        self._device.subscribe(b.DigitalInputState, lambda m: found(m.timestamp, "digital", m.payload))
        fast = analog or encoder != "off"
        if fast:
            self._device.subscribe(b.AnalogData, lambda m: found(m.timestamp, "analog", m.payload))
        self._write(b.EventEnable, b.Events.PORT_DI | (b.Events.ANALOG_DATA if fast else b.Events(0)))
        now = self._device.read(b.DigitalInputState)
        found(now.timestamp, "digital", now.payload)

    def close(self) -> None:
        self._over.set()
        self._device.close()


def take(port: str) -> Board:
    """The connection of this port, for one more user. Give it back with leave()."""
    port = str(port or "").strip()
    if not port:
        raise RuntimeError("The serial port of the Harp board is not entered (Settings, Harp board).")
    with _lock:
        board = _boards.get(port)
        if board is not None and board.problem:  # it was unplugged, for example
            _boards.pop(port).close()
            board = None
        if board is None:
            board = _boards[port] = Board(port)
        board.users += 1
        return board


def leave(board: Board) -> None:
    with _lock:
        board.users -= 1
        if board.users <= 0:
            if _boards.get(board.port) is board:
                del _boards[board.port]
            board.close()


def whole_ms(ms: float) -> int:
    """The board counts whole ms. ValueError for anything else: it is refused, not rounded."""
    if float(ms) != int(ms) or not 1 <= ms <= LONGEST_MS:
        raise ValueError(f"The Harp board opens for whole ms from 1 to {LONGEST_MS:,}, not for {ms:g} ms.")
    return int(ms)


