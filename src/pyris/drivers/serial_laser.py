"""What the lasers on a COM port have in common, whose light the board switches through an input of the laser itself.

They wait for the board with their emission on. So the order counts: first off, then the input is chosen and read back, then the power is limited, and only
then the emission may be switched on. Its light is looked for at once: while the line of the board is low there must be none. A cable at the wrong input,
or none, is found by that before an animal gets light that nobody asked for.

With an analog input the voltage of the board makes the power (laser.power_control: analog, analog_v_per_mw), as a part of what is set in the laser. So the
laser is then set to the highest power allowed, not to the one asked for."""

from __future__ import annotations

import threading
import time

from ..engine.config import plays_opto
from ..engine.device import Wire
from ..engine.laser import OPTO_FROM, Laser

WORDS = {"digital": "digital input (TTL)", "digital_analog": "digital input (TTL), power by the analog input",
         "enable": "enable input (TTL)", "enable_analog": "enable input (TTL), power by the analog input"}


def wiring(*inputs: str) -> tuple:
    return (OPTO_FROM, Wire("laser.com_port", "COM port of the opto laser", "com", applies=plays_opto),
            Wire("laser.wavelength_nm", "Its wavelength (nm)", "number", applies=plays_opto, hint="The laser is refused if it says another one"),
            Wire("laser.input", "Its light follows the", "choice", start=True, applies=plays_opto, options=tuple((i, WORDS[i]) for i in inputs),
                 hint="The input of the laser at which the line of the board is plugged in. An analog input needs laser.power_control: analog"))


class CableLaser(Laser):
    """The port, and one question at a time on it."""

    BAUD = 115200
    END = "\r"
    GAP_S = 0.0  # the laser needs this time between two commands
    port = None

    def __init__(self, cfg: dict):
        super().__init__(cfg)
        self._lock = threading.RLock()
        self._last = 0.0

    def _connect(self, baud: int | None = None) -> str:
        """Its name is asked at once, so nothing but a question goes to a device that is not this laser."""
        import serial
        name = str(self.cfg.get("com_port", "")).strip()
        if not name:
            raise RuntimeError(f"the COM port of the {self.title} laser is not entered (laser.com_port).")
        self.port = serial.Serial(name, baud or self.BAUD, timeout=1, write_timeout=1)
        return name

    def _disconnect(self) -> None:
        if self.port is not None:
            self.port.close()
            self.port = None

    def _talk(self, text: str) -> str:
        """One line for one line."""
        with self._lock:
            if self.port is None:
                raise RuntimeError("the laser is not connected")
            time.sleep(max(0.0, self._last + self.GAP_S - time.monotonic()))
            self.port.reset_input_buffer()
            self.port.write((text + self.END).encode("ascii"))
            answer = self._read(text)
            self._last = time.monotonic()
        if not answer:
            raise RuntimeError(f"the laser does not answer ({text})")
        return answer

    def _read(self, text: str) -> str:
        return self.port.readline().decode("latin-1").strip()

    @staticmethod
    def _number(text: str, what: str) -> float:
        try:
            value = float(text)
        except ValueError:
            value = float("nan")
        if not abs(value) < 1e9:  # nor what is not a number
            raise RuntimeError(f"asked for its {what} the laser said {text!r}")
        return value

    def close(self) -> None:
        try:
            super().close()
        finally:
            self._disconnect()


class SerialLaser(CableLaser):
    """A driver implements _hello, _limit, _start, _stop, _is_on, _set_input, _wrong_input, _wrong, _write_power, _set_to and _measured."""

    INPUTS = ("digital",)
    POWER_WHEN_ON = False  # it takes a power only while its emission is on
    nm = 0.0  # what the laser says about its wavelength
    DARK_MW, DARK_PART = 1.0, 0.05  # a laser that measures more than this (mW, part of its highest power) while the line is low is not dark

    # ------------------------------------------------------------------ open and close
    @property
    def input(self) -> str:
        chosen = self.cfg.get("input", "digital")
        if chosen not in self.INPUTS:
            raise RuntimeError(f"{self.title} has no input {chosen!r} (laser.input). It has: {', '.join(self.INPUTS)}.")
        if chosen.endswith("_analog") != (self.cfg.get("power_control") == "analog"):
            raise RuntimeError("the analog input of the laser and the analog output of the board belong together: set both laser.input and laser.power_control, "
                               "or neither.")
        return chosen

    def open(self) -> None:
        chosen = self.input
        try:
            self.label = self._hello()
            self.check_identity(self.label)
            wanted = float(self.cfg.get("wavelength_nm") or 0)
            if wanted and self.nm and abs(wanted - self.nm) > 6:  # 470 and 473 nm are the same laser to many
                raise RuntimeError(f"the laser says {self.nm:g} nm, the settings say {wanted:g} nm (laser.wavelength_nm)")
            self.off()
            limit = self._limit()
            if not limit > 0:
                raise RuntimeError(f"it says that its highest power is {limit:g} mW")
            self.max_mw = min(self._max_mw, limit)  # _max_mw: also while less is allowed (firstuse.py)
            self._ready(chosen)
            if not self.POWER_WHEN_ON and self._set_to() > self.max_mw * 1.001:  # a power set by another program must not stay above the limit
                self._hold(self.max_mw)
        except Exception:
            self._disconnect()
            raise
        self.connected = True

    def off(self) -> None:
        """The laser itself has to say that its emission is off."""
        super().off()
        if self.port is not None and self._is_on():
            raise RuntimeError("the laser says that its emission is still on")

    # ------------------------------------------------------------------ light
    def _ready(self, chosen: str) -> None:
        """The input that the light follows. Set again before each use: some lasers forget it, and other programs change it."""
        if self._wrong_input(chosen):
            self._set_input(chosen)
            if why := self._wrong_input(chosen):
                raise RuntimeError(why)

    @property
    def _by_voltage(self) -> bool:
        return self.input.endswith("_analog")

    def _hold(self, mw: float) -> None:
        self._write_power(mw)
        said = self._set_to()
        if abs(said - mw) > max(0.1, 0.01 * mw, 0.0005 * self.max_mw):
            raise RuntimeError(f"the laser was set to {mw:g} mW and says {said:g} mW")

    def set_power(self, mw: float) -> None:
        self.check_power(mw)
        if not self._by_voltage and (self.emission or not self.POWER_WHEN_ON):
            self._hold(float(mw))
        self.power_mw = float(mw)

    def read_power(self) -> float:
        return self.power_mw if self._by_voltage or self.POWER_WHEN_ON and not self.emission else self._set_to()

    def set_emission(self, on: bool) -> None:
        if self.port is None:
            return
        if not on:
            self._stop()
            self.emission = False
            return
        self._ready(self.input)
        if why := self._wrong():
            raise RuntimeError(why)
        self.emission = True
        try:
            self._start_dark()
        except Exception:
            self._stop()
            self.emission = False
            raise

    def _start_dark(self) -> None:
        """Emission on, while the line of the board is low: there must be no light."""
        self._start()
        until = time.monotonic() + max(self.START_S, 1.0)
        while not self._is_on():
            if time.monotonic() > until:
                raise RuntimeError(f"the laser did not switch its emission on{self._why_not_on()}")
            time.sleep(0.1)
        self._ready(self.input)  # the start may have changed it
        time.sleep(0.2)
        if self._by_voltage or self.POWER_WHEN_ON:
            self._hold(self._max_mw if self._by_voltage else self.power_mw)
        light = self._measured()
        if light > max(self.DARK_MW, self.DARK_PART * self._max_mw):
            raise RuntimeError(f"the laser gives {light:.3g} mW although the line of the board is low. Check that its cable is at the input that is chosen "
                               f"in the settings: {WORDS[self.input].split(',')[0]}")

    def check(self) -> str:
        return self._wrong_input(self.input) or self._wrong()

    def read_emission(self) -> bool:
        return self._is_on()

    # ------------------------------------------------------------------ what each laser does in its own words
    def _hello(self) -> str:
        """Open the port, ask for the name and the wavelength (nm). RuntimeError if it is not this laser; nothing may be set before."""
        raise NotImplementedError

    def _limit(self) -> float:
        """Its highest power, in mW."""
        raise NotImplementedError

    def _start(self) -> None:
        raise NotImplementedError

    def _stop(self) -> None:
        raise NotImplementedError

    def _is_on(self) -> bool:
        raise NotImplementedError

    def _why_not_on(self) -> str:
        return ""

    def _set_input(self, chosen: str) -> None:
        raise NotImplementedError

    def _wrong_input(self, chosen: str) -> str:
        """Why its light would not follow this input, or an empty text."""
        raise NotImplementedError

    def _wrong(self) -> str:
        """Key, interlock, faults."""
        raise NotImplementedError

    def _write_power(self, mw: float) -> None:
        raise NotImplementedError

    def _set_to(self) -> float:
        """The power that is set in the laser, in mW."""
        raise NotImplementedError

    def _measured(self) -> float:
        """The light that the laser measures now, in mW."""
        raise NotImplementedError
