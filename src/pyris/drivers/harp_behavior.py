"""The Harp Behavior board (harp-tech.org, WhoAmI 1216), one connection for everything that pyRIS does with it: its outputs (valves/harp.py) and its inputs
(behaviour_board/harp.py). A serial port can be opened only once.

Needs the extra behaviour-board-harp: harp-serial and harp-behavior of the Harp developers (MIT licence). Registers and their meaning: github.com/harp-tech/device.behavior, device.yml.

Safety: an output is only opened as a pulse of the board itself, also a light or a tone (PWM). Before each one the board has to confirm the length of the pulse and that the pulse
is switched on for this output; without that nothing is opened. If the program ends, the board still ends the pulse. The board cannot do that for a servo motor: valves/harp.py
sends it back, and nothing beyond the limits of the settings is ever sent. What the board does by itself (camera triggers, servo motors, copies of signals) is switched off when
the connection is made and when it is given back.

Not yet run on a board. CHECK there with an oscilloscope, before a mouse is there: length of the pulses, all outputs low after a pulse, after Stop in the middle of a pulse, and
when the program is ended by force or the USB cable is pulled in the middle of a pulse; the current of the LED outputs; the pulses for a servo motor, before it is connected.
"""

from __future__ import annotations

import threading
import time

from ..engine.licks.harpboard import COPIES, output_problem, rgb

OUTPUTS = {  # name -> (name in DigitalOutputs, register with the length of its pulse)
    **{f"SupplyPort{k}": (f"SUPPLY_PORT{k}", f"PulseSupplyPort{k}") for k in range(3)},
    **{f"DOPort{k}": (f"DO_PORT{k}", f"PulseDOPort{k}") for k in range(3)},
    **{f"DO{k}": (f"DO{k}", f"PulseDO{k}") for k in range(4)},
    **{f"PWM{k}": (f"DO{k}", f"PulseDO{k}") for k in range(4)},
    **{f"LED{k}": (f"LED{k}", f"PulseLed{k}") for k in range(2)},
    **{f"RGB{k}": (f"RGB{k}", f"PulseRgb{k}") for k in range(2)},
}
SERVOS = ("Servo2", "Servo3")
LONGEST_MS = 65535
CAMERA_ENDS_S = 1.0  # the last pulse at the lowest rate is over by then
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
            raise RuntimeError("the packages for Harp are missing (uv sync --extra behaviour-board-harp)") from error
        self.b, self.core = behavior, core
        self.port, self.users, self.problem = port, 0, ""
        self._device = client.Device(_transport(port), behavior)
        self._device.open()  # asks which device it is, and refuses another one
        try:
            self._write(core.OperationControl, core.OperationControlPayload(
                operation_mode=core.OperationMode.ACTIVE, dump_registers=False, mute_replies=False, visual_indicators=core.EnableFlag.ENABLED,
                operation_led=core.EnableFlag.ENABLED, heartbeat=core.EnableFlag.DISABLED))
            self._write(behavior.EventEnable, behavior.Events(0))  # until somebody listens
            self._quiet()
            self.firmware = f"{int(self._read(core.FirmwareVersionHigh))}.{int(self._read(core.FirmwareVersionLow))}"
        except Exception:
            self._device.close()
            raise
        self._rest: dict[str, int] = {}  # servo motor -> its pulse at rest, in µs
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

    def _quiet(self) -> None:
        """Nothing that it does by itself, also not from a program that was ended by force."""
        b = self.b
        self._write(b.StopCameras, b.CameraOutputs(3))
        self._write(b.PwmStop, b.PwmOutputs(15))
        self._write(b.DisableServos, b.ServoOutputs(12))
        self._write(b.EnableSerialTimestamp, b.SerialTimestampPorts(0))
        for key in COPIES:
            self._write(self._copy(key), b.MimicOutput.NONE)

    def _copy(self, key: str):
        """copy_ir0 -> MimicPort0IR"""
        what, k = key[5:-1], key[-1]
        return getattr(self.b, f"MimicPort{k}{'IR' if what == 'ir' else 'Valve'}")

    def _set(self, register: str, value, words: str) -> None:
        """RuntimeError if the board does not say the same back."""
        if (said := int(self._write(getattr(self.b, register), value))) != value:
            raise RuntimeError(f"The Harp board has not taken {words} {value}, it says {said}. Nothing is opened.")

    # ------------------------------------------------------------------ outputs
    def _mask(self, outputs):
        """Without the servo motors."""
        mask = self.b.DigitalOutputs(0)
        for o in outputs:
            if o not in SERVOS:
                mask |= self.b.DigitalOutputs[OUTPUTS[o][0]]
        return mask

    def _tones(self, outputs):
        mask = self.b.PwmOutputs(0)
        for o in outputs:
            if o.startswith("PWM"):
                mask |= self.b.PwmOutputs[f"PWM_DO{o[-1]}"]
        return mask

    def prepare(self, outputs, settings: dict) -> None:
        """All low, and each opens only as a pulse from now on; servo motors go to their place at rest. The function of the others stays as it is. settings: cfg["harp"]"""
        if why := next(filter(None, (output_problem(o, settings) for o in outputs)), ""):
            raise ValueError(why)
        mask = self._mask(outputs)
        self.low(outputs)
        for o in outputs:
            self._set_up(o, settings)
        if not mask:
            return
        self._write(self.b.OutputPulseEnable, self._read(self.b.OutputPulseEnable) | mask)
        if self._read(self.b.OutputPulseEnable) & mask != mask:
            raise RuntimeError("The Harp board has not switched the pulses of these outputs on, so it would not close them by itself. Nothing is opened.")

    def _set_up(self, output: str, s: dict) -> None:
        kind, k = output[:-1], output[-1]
        if kind == "PWM":
            self._set(f"PwmFrequencyDO{k}", s[f"pwm{k}_hz"], f"the frequency of {output} in Hz:")
            self._set(f"PwmDutyCycleDO{k}", s[f"pwm{k}_duty"], f"the duty cycle of {output} in %:")
        elif kind == "LED":
            self._set(f"Led{k}Current", 2, f"the current of {output} in mA:")  # the lowest one: it must never be above the highest current
            self._set(f"Led{k}MaxCurrent", s[f"led{k}_most_ma"], f"the highest current of {output} in mA:")
            self._set(f"Led{k}Current", s[f"led{k}_ma"], f"the current of {output} in mA:")
        elif kind == "RGB":
            red, green, blue = rgb(s[f"rgb{k}"])
            self._write(getattr(self.b, f"Rgb{k}"), self.b.RgbPayload(green=green, red=red, blue=blue))
        elif kind == "Servo":
            self._rest[output] = s[f"servo{k}_rest_us"]
            self._set(f"ServoMotor{k}Period", s["servo_period_us"], f"the period of {output} in µs:")
            self._set(f"ServoMotor{k}Pulse", self._rest[output], f"the pulse of {output} in µs:")
            self._write(self.b.EnableServos, self.b.ServoOutputs[f"SERVO_OUTPUT{k}"])

    def servo(self, output: str, us: int) -> None:
        self._set(f"ServoMotor{output[-1]}Pulse", us, f"the pulse of {output} in µs:")

    def servos_off(self, outputs) -> None:
        """No pulses any more: the motor holds nothing."""
        for o in outputs:
            self._rest.pop(o, None)
            self._write(self.b.DisableServos, self.b.ServoOutputs[f"SERVO_OUTPUT{o[-1]}"])

    def pulse(self, output: str, ms: int) -> None:
        mask, register = self._mask([output]), getattr(self.b, OUTPUTS[output][1])
        if int(self._write(register, ms)) != ms or self._read(self.b.OutputPulseEnable) & mask != mask:
            raise RuntimeError(f"The Harp board has not confirmed the {ms} ms for {output}. Nothing was opened.")
        if tone := self._tones([output]):
            self._write(self.b.PwmStart, tone)  # the board ends it with the pulse
        else:
            self._write(self.b.OutputSet, mask)

    def low(self, outputs) -> None:
        """Servo motors that are in use go to their place at rest."""
        if tones := self._tones(outputs):
            self._write(self.b.PwmStop, tones)
        if mask := self._mask(outputs):
            self._write(self.b.OutputClear, mask)
        for o in outputs:
            if o in self._rest:
                self.servo(o, self._rest[o])

    # ------------------------------------------------------------------ inputs
    def listen(self, found, settings: dict) -> None:
        """found(seconds of the Harp clock, "digital" | "dio" | "analog" | "camera0" | "camera1", payload) in a thread of its own. settings: cfg["harp"]"""
        b, analog, encoder = self.b, settings["analog"], settings["encoder"]
        for key in COPIES:
            self._write(self._copy(key), b.MimicOutput[settings[key].upper()])
        self._set("PokeInputFilter", settings["poke_ms"], "the pause after a change of an input in ms:")
        self._write(b.EnableSerialTimestamp, b.SerialTimestampPorts(4 if settings["timestamp"] else 0))
        if encoder != "off":
            self._write(b.EncoderMode, b.EncoderModeMask[encoder.upper()])
        self._write(b.EnableEncoders, b.EncoderInputs.ENCODER_PORT2 if encoder != "off" else b.EncoderInputs(0))
        self._device.subscribe(b.DigitalInputState, lambda m: found(m.timestamp, "digital", m.payload))
        fast = analog or encoder != "off"
        if fast:
            self._device.subscribe(b.AnalogData, lambda m: found(m.timestamp, "analog", m.payload))
        events = b.Events.PORT_DI | (b.Events.ANALOG_DATA if fast else b.Events(0))
        if settings["dio"]:
            self._device.subscribe(b.PortDIOStateEvent, lambda m: found(m.timestamp, "dio", m.payload))
            events |= b.Events.PORT_DIO
        for k in range(2):
            if settings[f"camera{k}"] != "off":
                self._device.subscribe(getattr(b, f"Camera{k}Frame"), lambda m, k=k: found(m.timestamp, f"camera{k}", m.payload))
                events |= b.Events[f"CAMERA{k}"]
        self._write(b.EventEnable, events)
        now = self._device.read(b.DigitalInputState)
        found(now.timestamp, "digital", now.payload)
        if settings["dio"]:
            now = self._device.read(b.PortDIOStateEvent)
            found(now.timestamp, "dio", now.payload)

    def cameras(self, k: int, hz: int) -> None:
        """Triggers from now on. Waits until the board has ended the last pulse of the ones before: until then it would not take the start."""
        mask, last = self.b.CameraOutputs[f"CAMERA_OUTPUT{k}"], time.monotonic() + CAMERA_ENDS_S
        while self._read(self.b.StartCameras) & mask and time.monotonic() < last and not self._over.wait(0.002):
            pass
        self._set(f"Camera{k}Frequency", hz, f"the rate of camera {k} in Hz:")
        self._write(self.b.StartCameras, mask)
        if not self._read(self.b.StartCameras) & mask:
            raise RuntimeError(f"The Harp board has not started the triggers of camera {k}.")

    def cameras_off(self, k: int) -> None:
        """After the pulse that is just given."""
        self._write(self.b.StopCameras, self.b.CameraOutputs[f"CAMERA_OUTPUT{k}"])

    def close(self) -> None:
        self._over.set()
        try:
            if not self.problem:
                self._quiet()
        finally:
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


