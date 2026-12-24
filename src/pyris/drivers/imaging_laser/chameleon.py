"""Coherent Chameleon (Ultra, Vision) over a serial port. The laser is never switched on or off from here, only tuned and its shutter moved.

Commands: two public Python programs for this laser (github.com/ScopeFoundry/HW_chameleon_laser and
github.com/williamstoy/chameleon-calibration), not its manual. It has no command for its name in there, so it is recognised by a sensible wavelength.

Not yet run with a laser. CHECK there: the answers' exact form, the baud rate, the range of wavelengths.
"""

import re
import time

from ...engine.device import Wire
from ...engine.twophoton.devices import ImagingLaser


class Chameleon(ImagingLaser):
    driver, title = "chameleon", "Coherent Chameleon"
    wiring = (Wire("imaging_laser.com_port", "COM port of the imaging laser", "com"),)
    port = None

    def open(self):
        import serial
        self.need(self.d, "imaging_laser", "com_port")
        self.port = serial.Serial(self.d["com_port"], int(self.d["baud"]), timeout=0.5, write_timeout=1)
        try:
            self._ask("")  # ends what another program left behind
            self._ask("ECHO=0")
            self._ask("PROMPT=0")
            nm = self._number("PRINT WAVELENGTH")
            if not 600 <= nm <= 1400:
                raise RuntimeError(f"the device on {self.d['com_port']} is not a Chameleon: it gave {nm:g} as its wavelength")
        except Exception:
            self.port.close()
            self.port = None
            raise
        self.label = f"Coherent Chameleon ({self.d['com_port']})"
        self.connected = True

    def _ask(self, text):
        """Its answer, without the command and the prompt that it may repeat."""
        self.port.reset_input_buffer()
        self.port.write((text + "\r\n").encode("ascii"))
        answer = self.port.readline().decode("ascii", errors="replace").replace("CHAMELEON>", "").strip()
        if "error" in answer.lower():
            raise RuntimeError(f"the laser answered {answer!r} to {text}")
        return answer.removeprefix(text).strip()

    def _number(self, text):
        answer = self._ask(text)
        m = re.fullmatch(r"-?\d+(\.\d+)?", answer)
        if m is None:
            raise RuntimeError(f"the laser answered {answer!r} to {text}")
        return float(answer)

    def _write_wavelength(self, nm):
        self._ask(f"WAVELENGTH={nm:.0f}")

    def set_shutter(self, is_open):
        self._ask(f"SHUTTER={int(bool(is_open))}")
        end = time.monotonic() + 1.0
        while bool(self._number("?S")) != bool(is_open):
            if time.monotonic() > end:
                raise RuntimeError(f"The laser's shutter did not {'open' if is_open else 'close'}.")
            time.sleep(0.05)

    def status(self):
        ready = self._number("?TS") == 0
        return {"wavelength_nm": self._number("PRINT WAVELENGTH"), "shutter": bool(self._number("?S")), "ready": ready,
                "output_w": self._number("?UF") / 1000, "text": "Ready" if ready else "Tuning"}

    def close(self):
        try:
            super().close()
        finally:
            if self.port is not None:
                self.port.close()
                self.port = None
