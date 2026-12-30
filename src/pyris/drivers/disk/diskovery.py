"""Andor Diskovery (Spectral, now Andor) over its USB port, which Windows shows as a COM port with 115200 baud.

A question is "Q:NAME", an order "A:NAME,value", both end with a line feed; the unit answers "NAME=value" and says "STATUS=0" while it moves and "STATUS=1"
when it stands. Another disk can take 25 s. The speed of the disk is fixed. The facts are those that Micro-Manager's adapter uses; its code is not used here.

Not yet run with a unit. CHECK there: that STATUS=1 follows each order.
"""

import time

from ...engine.confocal.device import SerialDisk
from ...engine.follows import UNKNOWN
from ..disk_wires import COM_PORT, FIXED, IMAGES


class Diskovery(SerialDisk):
    driver, title = "diskovery", "Andor Diskovery"
    position_is = UNKNOWN
    wiring = (COM_PORT, FIXED, IMAGES)
    can = ("spin",)
    END, TIMEOUT_S, MOVE_S = b"\n", 3.0, 30.0
    PRESETS = {"disk": ("PRESET_SD", 5), "iris": ("PRESET_IRIS", 4), "emission": ("PRESET_FILTER_W", 4), "filter_t": ("PRESET_FILTER_T", 4)}

    def open(self):
        self.open_port()
        try:
            time.sleep(0.1)  # it sends garbage when the port opens
            model = self._value("PRODUCT_MODEL")
            if model != "DISKOVERY":
                raise RuntimeError(f"the device on {self.d['com_port']} is not a Diskovery: it answered {model!r}")
            for name, (preset, number) in self.PRESETS.items():
                try:
                    self._value(preset)
                except RuntimeError:
                    continue
                self.parts[name] = number
        except Exception:
            self.close_port()
            raise
        self.label = f"{self.title} ({self.d['com_port']})"
        self.connected = True

    def _value(self, name):
        self.port.reset_input_buffer()
        self.port.write(f"Q:{name}\n".encode("ascii"))
        return self._wait(name, self.TIMEOUT_S)

    def _wait(self, name, seconds, value=None):
        """The next "name=..." that it says, or the one with this value."""
        got, end = b"", time.monotonic() + seconds
        while time.monotonic() < end:
            got += self.port.read_until(b"\n")
            if got.endswith(b"\n"):
                key, _, said = got.decode("latin-1").strip().partition("=")
                got = b""
                if key == name and value in (None, said):
                    return said
        raise RuntimeError(f"the Diskovery did not say {name}{'=' + value if value else ''} in time")

    def _order(self, name, value):
        if self._value(name) == str(value):
            return  # nothing would move, and it would say nothing
        self.port.reset_input_buffer()
        self.port.write(f"A:{name},{value}\n".encode("ascii"))
        self._wait("STATUS", self.MOVE_S, "1")
        if self._value(name) != str(value):
            raise RuntimeError(f"the Diskovery did not set {name} to {value}")

    def _spin(self, on):
        self._order("MOTOR_RUNNING_SD", int(on))

    def _part(self, name, position):
        self._order(self.PRESETS[name][0], position)

    def status(self):
        on = self._value("MOTOR_RUNNING_SD") == "1"
        return {"rpm": self.highest if on else 0.0, "wanted": self.highest, "spinning": on, "shutter": None, "in_beam": None,
                "parts": {n: int(self._value(self.PRESETS[n][0])) for n in self.parts}}
