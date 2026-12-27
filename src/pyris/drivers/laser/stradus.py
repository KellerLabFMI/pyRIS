"""Vortran Stradus over USB (a COM port) or RS-232, switched by the board through its digital modulation input.

Sources: Vortran's manual of the Stradus VersaLase and its note "Stradus Modulation Operation", compared with vortran_laser (Allen Institute) and navigate
(TheDeanLab). Those two disagree whether digital modulation needs C=0 or C=1. The manual decides it: the power of the pulses (PP) can be set only with C=0.

  digital input   SMB at the head, 50 Ohm, off below 0.8 V, on above 3.5 V. That takes 70 mA: a line of a board cannot do it, a line driver is needed
  analog input    0 to 5 V, lowers the power of the pulses. Open, it lies at about 2.7 V. Its scale is not straight in the pulsed mode
PUL (follow the digital input) is forgotten without power. The power of the pulses can be written only while the emission is on, which is dark as long as
the digital input is low. The emission comes 5 s after its command (DELAY, a rule for laser safety): pyRIS waits for it and leaves the delay as it is.

Not yet run with a laser. CHECK there: whether PUL=1 is taken in standby, and what ?LP says while the input is low.
"""

from __future__ import annotations

import time

from ..serial_laser import SerialLaser, wiring

FAULTS = {32: "cooler off", 64: "diode current", 128: "diode temperature", 256: "temperature of the base plate", 512: "power not held", 1024: "memory",
          2048: "internal communication", 4096: "fan", 8192: "power supply", 16384: "temperature"}
INTERLOCK, WORN = 16, 32768


class StradusLaser(SerialLaser):
    driver, title = "stradus", "Vortran Stradus"
    wiring = wiring("digital", "digital_analog")
    label = "Stradus"
    note = "Its digital input needs a 50 ohm line driver between the board and the laser."
    BAUD = 19200
    INPUTS = ("digital", "digital_analog")
    POWER_WHEN_ON = True
    START_S = 10.0
    DELAY_S = 5.2

    def _read(self, text: str) -> str:
        """An empty line, then NAME=value."""
        for _ in range(3):
            raw = self.port.readline()
            if not raw or raw.strip():
                return raw.decode("latin-1").strip()
        return ""

    def _get(self, name: str) -> str:
        answer = self._talk(f"?{name}").lstrip("?").replace(" ", "")
        if not answer.upper().startswith(f"{name}="):
            raise RuntimeError(f"asked for {name} the laser said {answer!r}")
        return answer.partition("=")[2]

    def _set(self, name: str, value) -> None:
        self._talk(f"{name}={value}")

    # ------------------------------------------------------------------ who it is
    def _hello(self) -> str:
        name = self._connect()
        for quiet in ("ECHO=0", "PROMPT=0"):  # else its answers hold what was asked. The first one may already do
            try:
                self._talk(quiet)
            except RuntimeError:
                pass
        try:
            self.nm = self._number(self._get("LW"), "wavelength")
            return f"Stradus {self.nm:g} nm {self._get('LI')}"
        except RuntimeError as error:
            raise RuntimeError(f"the device on {name} is not a Stradus laser: {error}") from None

    def _limit(self) -> float:
        return self._number(self._get("MAXP"), "highest power")

    # ------------------------------------------------------------------ light
    def _is_on(self) -> bool:
        return self._get("LE") != "0"

    def _start(self) -> None:
        self._set("LE", 1)
        if self._get("DELAY") != "0":
            time.sleep(self.DELAY_S)

    def _stop(self) -> None:
        self._set("LE", 0)

    def _why_not_on(self) -> str:
        return f": {why}" if (why := self._wrong()) else ""

    # ------------------------------------------------------------------ input
    def _set_input(self, chosen: str) -> None:
        for name, value in (("C", 0), ("EPC", int(chosen == "digital_analog")), ("PUL", 1)):
            self._set(name, value)

    def _wrong_input(self, chosen: str) -> str:
        analog = str(int(chosen == "digital_analog"))
        if self._get("PUL") != "1":
            return "The laser does not follow its digital input (PUL=0)."
        if self._get("EPC") != analog:
            return f"The analog input of the laser is {'off' if analog == '1' else 'on'}, not as chosen in the settings."
        return "" if self._get("C") == "0" else "The laser holds its current, not its power (C=1): the power of its pulses cannot be set."

    def _wrong(self) -> str:
        if self._get("IL") != "1":
            return "The interlock of the laser is open."
        code = int(self._number(self._get("FC"), "faults"))
        faults = [words for bit, words in FAULTS.items() if code & bit]
        if code & INTERLOCK:
            faults.insert(0, "interlock")
        if code & WORN:
            self.message = "The laser says that its diode is worn: it needs 20 % more current than when it was new."
        return f"The laser reports a fault ({', '.join(faults)})." if faults else ""

    # ------------------------------------------------------------------ power
    def check_power(self, mw: float) -> None:
        super().check_power(mw)
        if mw != round(mw):
            raise ValueError(f"{mw:g} mW: this laser takes whole mW only.")

    def _write_power(self, mw: float) -> None:
        self._set("PP", int(mw))

    def _set_to(self) -> float:
        return self._number(self._get("PP"), "power")

    def _measured(self) -> float:
        return self._number(self._get("LP"), "light")
