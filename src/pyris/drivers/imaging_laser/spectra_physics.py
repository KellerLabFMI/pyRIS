"""Spectra-Physics tuneable lasers over a serial port: Mai Tai (9600 baud) and InSight (USB, 115200 baud).

Both take the same commands for what is needed here. The baud rate and the range of wavelengths are in devices/. The laser
is never switched on or off from here, only tuned and its shutter moved.

An InSight (X3, DeepSee) can have a second beam of 1040 nm with a shutter of its own. pyRIS does not open that one; it says if it is open, and closes it too when
the program closes. Its commands are as in the driver "SpectraPhysicsLasers" of Micro-Manager. The dispersion compensation (DeepSee) stays as it is set in the
maker's program.

Not yet run on a rig. CHECK there: the answers' exact form, and the port.
"""

import re
import time

from ...engine.device import Wire
from ...engine.twophoton.devices import ImagingLaser


class SpectraPhysics(ImagingLaser):
    driver, title = "spectra_physics", "Spectra-Physics Mai Tai or InSight"
    wiring = (Wire("imaging_laser.com_port", "COM port of the imaging laser", "com"),)
    SHUTTER_S = 3.0  # after the command it is normal that the laser still tells the old state for about one second
    port = None
    insight = False

    def open(self):
        import serial
        self.need(self.d, "imaging_laser", "com_port")
        self.port = serial.Serial(self.d["com_port"], int(self.d["baud"]), timeout=0.5, write_timeout=1)
        try:
            self._send("")  # ends what another program, or a try at another baud rate, left behind
            name = self._ask("*IDN?") or self._ask("*IDN?")
            if not name:
                raise RuntimeError(f"no answer on {self.d['com_port']}")
            self.check_identity(name)
            self.insight = "insight" in name.lower()
            lo, hi = self._number("WAVelength:MIN?"), self._number("WAVelength:MAX?")
        except Exception:
            self.port.close()
            self.port = None
            raise
        self.d["min_nm"], self.d["max_nm"] = max(lo, float(self.d["min_nm"])), min(hi, float(self.d["max_nm"]))
        self.label = name
        self.connected = True

    def _send(self, text):
        self.port.write((text + "\r").encode("ascii"))

    def _ask(self, text):
        self.port.reset_input_buffer()
        self._send(text)
        return self.port.readline().decode("ascii", errors="replace").strip()

    def _number(self, text):
        answer = self._ask(text)
        m = re.search(r"-?\d+(\.\d+)?", answer)
        if m is None:
            raise RuntimeError(f"the laser answered {answer!r} to {text}")
        return float(m.group())

    def _write_wavelength(self, nm):
        self._send(f"WAVelength {nm:.0f}")

    def set_shutter(self, is_open):
        self._send(f"SHUTter {int(bool(is_open))}")
        end = time.monotonic() + self.SHUTTER_S
        while bool(self._number("SHUTter?")) != bool(is_open):
            if time.monotonic() < end:
                time.sleep(0.05)
                continue
            raise RuntimeError(f"The laser's shutter did not {'open' if is_open else 'close'}.")

    def _second_beam(self) -> bool:
        """Is the shutter of the 1040 nm beam open?"""
        return self.insight and bool(int(self._number("*STB?")) & 1 << 3)

    def _close_second_beam(self) -> None:
        if not self._second_beam():
            return
        self._send("IRSHUTter 0")
        end = time.monotonic() + self.SHUTTER_S
        while self._second_beam():
            if time.monotonic() > end:
                raise RuntimeError("The shutter of the laser's 1040 nm beam did not close.")
            time.sleep(0.05)

    def status(self):
        nm, wanted = self._number("READ:WAVelength?"), self._number("WAVelength?")
        warm, ready = self._number("READ:PCTWarmedup?"), abs(nm - wanted) < 1.5
        text = f"Warming up, {warm:.0f} %" if warm < 100 else "Ready" if ready else "Tuning"
        if self._second_beam():
            text += ", 1040 nm beam open"
        return {"wavelength_nm": nm, "shutter": bool(self._number("SHUTter?")), "ready": ready and warm >= 100,
                "output_w": self._number("READ:POWer?"), "text": text}

    def close(self):
        try:
            if self.connected:
                self._close_second_beam()
        finally:
            self._close_port()

    def _close_port(self):
        try:
            super().close()
        finally:
            if self.port is not None:
                self.port.close()
                self.port = None
