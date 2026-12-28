"""Spectra-Physics tuneable lasers over a serial port: Mai Tai (9600 baud) and InSight (USB, 115200 baud).

Both take the same commands for what is needed here. The baud rate and the range of wavelengths are in devices/. The laser
is never switched on or off from here, only tuned and its shutter moved.

An InSight (X3, DeepSee) can have a second beam of 1040 nm with a shutter of its own. pyRIS does not open that one; it says if it is open, and closes it too when
the program closes. Its commands are as in the driver "SpectraPhysicsLasers" of Micro-Manager.

Dispersion compensation (DeepSee), only with imaging_laser.dispersion: the position of its motor in % of its travel, between two limits that depend on the
wavelength (InSight X3 user's manual, CONTrol:MTRMOV, DSMPOSition?, SLMIN?, SLMAX?; the public programs easunarunachalam/spectraphysics_control and
gadorlhiac/srsmicro use the same). The laser cuts a position beyond its limits without a word; here it is refused. After a change of the wavelength the laser
goes to the position of the objective that is chosen in the maker's program. A Mai Tai without DeepSee does not answer and is left alone.

On or not, mode-locked or not: bits 0 and 1 of *STB? (Mai Tai: github.com/SWC-Advanced-Microscopy/LaserControl; InSight: its manual, table A-1).

Not yet run on a rig. CHECK there: the answers' exact form, and the port; a Mai Tai DeepSee.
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
    insight = deepsee = False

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
            self.deepsee = bool(self.d["dispersion"]) and self._limits() is not None
        except Exception:
            self.port.close()
            self.port = None
            raise
        self.d["min_nm"], self.d["max_nm"] = max(lo, float(self.d["min_nm"] or lo)), min(hi, float(self.d["max_nm"] or hi))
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

    def _write_shutter(self, is_open):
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

    def _limits(self) -> tuple[float, float] | None:
        """Of the DeepSee's motor, in %, at the present wavelength."""
        try:
            lo, hi = self._number("CONTrol:SLMIN?"), self._number("CONTrol:SLMAX?")
        except RuntimeError:
            return None
        return (lo, hi) if 0 <= lo < hi <= 100 else None

    def dispersion(self):
        limits = self._limits() if self.deepsee else None
        if limits is None:
            return None
        return {"value": self._number("CONTrol:DSMPOSition?"), "lo": limits[0], "hi": limits[1], "unit": "%", "curve": None, "can_follow": False}

    def _write_dispersion(self, value):
        self._send(f"CONTrol:MTRMOV {value:.2f}")

    def status(self):
        nm, wanted = self._number("READ:WAVelength?"), self._number("WAVelength?")
        warm, tuned = self._number("READ:PCTWarmedup?"), abs(nm - wanted) < 1.5
        bits = int(self._number("*STB?"))
        aligning = self.insight and bits >> 16 & 0x7F == 60
        text = (f"Warming up, {warm:.0f} %" if warm < 100 else "Off" if not bits & 1 else "Alignment mode" if aligning else "Tuning" if not tuned else
                "Ready" if bits & 2 else "Not mode-locked")
        ready = text == "Ready"
        if self._second_beam():
            text += ", 1040 nm beam open"
        out = {"wavelength_nm": nm, "shutter": bool(self._number("SHUTter?")), "ready": ready, "output_w": self._number("READ:POWer?"), "text": text}
        return {**out, "dispersion": self.dispersion()} if self.deepsee else out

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
