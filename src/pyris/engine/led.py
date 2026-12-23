"""LED current sources that can be set over USB (slow path). The light itself is switched by the board's TTL line: this
only makes sure that the source follows that line (its TTL mode) at the wanted current.

Used for LEDs that name a `driver` in the rig file, at the start of the program and before each run, never during one.
"""

from __future__ import annotations

from .device import Driver


class LedSource(Driver):
    label = "LED source"
    TOLERANCE_A = 0.03  # sources round the current

    def __init__(self, led: dict):
        self.led = led
        self.percent = float(led.get("current_percent", 0))
        if not 0 < self.percent <= 100:
            raise ValueError(f"{led['name']}: current_percent must be above 0 and at most 100, not {self.percent:g}.")
        self.connected = False
        self.state: dict = {}  # ttl, on, current_a, limit_a, as last read

    # ---- what a driver has to do
    def open(self) -> None:
        """Connect; nothing is switched."""

    def close(self) -> None:
        """Disconnect; nothing is switched."""

    def read(self) -> dict:
        """ttl: it follows the TTL input; on: its output is enabled; current_a; limit_a: 100 %."""
        raise NotImplementedError

    def output(self, on: bool) -> None:
        raise NotImplementedError

    def ttl_mode(self) -> None:
        """Called with the output off."""
        raise NotImplementedError

    def set_current(self, amps: float) -> None:
        raise NotImplementedError

    # ---- the same for all
    def start(self) -> None:
        self.close()  # a connection that failed before
        self.open()
        try:
            self.set_up()
        except Exception:
            self.close()
            raise
        self.connected = True

    def set_up(self) -> None:
        """TTL mode at current_percent of the limit. The board's line has to be low already."""
        self.output(False)
        self.ttl_mode()
        limit = self.read()["limit_a"]
        if not limit > 0:
            raise RuntimeError("it does not know the current limit of its LED. Is the LED connected?")
        wanted = limit * self.percent / 100
        self.set_current(wanted)
        self.output(True)
        self.state = s = self.read()
        if not (s["ttl"] and s["on"] and abs(s["current_a"] - wanted) <= self.TOLERANCE_A):
            self.output(False)
            raise RuntimeError(f"it did not take the settings (now {self.words()}).")

    def check(self) -> str:
        """Before a run. Another mode is put right; a current that was changed by hand is kept. Returns what to tell."""
        self.state = s = self.read()
        if not (s["ttl"] and s["on"]):
            was = self.words()
            self.set_up()
            return f"was changed by hand ({was}) and is set again: {self.words()}"
        if abs(s["current_a"] - s["limit_a"] * self.percent / 100) > self.TOLERANCE_A:
            return f"was changed by hand and stays so: {self.words()} instead of {self.percent:g} %"
        return ""

    def stop(self) -> None:
        """Output off: without the program nothing holds the TTL line."""
        try:
            if self.connected:
                self.output(False)
        finally:
            self.connected = False
            self.close()

    def words(self) -> str:
        s = self.state
        if not s:
            return ""
        return (("TTL mode" if s["ttl"] else "not in TTL mode") + ("" if s["on"] else ", output off")
                + f", {s['current_a']:.2f} A" + (f" ({100 * s['current_a'] / s['limit_a']:.0f} %)" if s["limit_a"] else ""))

    def status(self) -> dict:
        return {"label": self.label, "connected": self.connected, "words": self.words(), **self.state}
