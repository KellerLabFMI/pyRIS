"""Coherent Chameleon (Ultra, Vision) over a serial port. The laser is never switched on or off from here, only tuned and its shutter moved.

Commands: the operator's manual of the Chameleon Ultra, Vision and Vision S (Coherent 1313538, tables 5-1 to 5-6), compared with public programs that run it: github.com/ScopeFoundry/HW_chameleon_laser, williamstoy/chameleon-calibration,
SWC-Advanced-Microscopy/LaserControl, SweepMe/instrument-drivers, anegrean/DAQLab and ACQ4. They agree on ?VW (wavelength), ?TS (0: tuned) and ?MDLK
(0: off, 1: mode-locked, 2: continuous). It has no command for its name in there, so it is recognised by a sensible wavelength.

Dispersion compensation (Vision; an Ultra has none and answers with an error), only with imaging_laser.dispersion: GDD in fs², between ?GDDMIN and ?GDDMAX, which
depend on the wavelength. GDD=n sets it by hand, GDDCURVE=n has the laser follow its curve n again (manual of the Discovery, table 7-4; ACQ4 does the same with
a Vision). The curves are made and chosen in the maker's program.

Not yet run with a laser. CHECK there: the answers' exact form, the baud rate, the range of wavelengths, what ?GDDCURVE answers while the GDD is set by hand.
"""

import re
import time

from ...engine.device import Wire
from ...engine.twophoton.devices import ImagingLaser


class Chameleon(ImagingLaser):
    driver, title = "chameleon", "Coherent Chameleon"
    wiring = (Wire("imaging_laser.com_port", "COM port of the imaging laser", "com"),)
    port = None
    compensates = False  # it has a dispersion compensation, and it is to be used
    curve = None  # the last curve that it followed

    def open(self):
        import serial
        self.need(self.d, "imaging_laser", "com_port")
        self.port = serial.Serial(self.d["com_port"], int(self.d["baud"]), timeout=0.5, write_timeout=1)
        try:
            self._ask("")  # ends what another program left behind
            self._ask("ECHO=0")
            self._ask("PROMPT=0")
            nm = self._number("?VW")
            if not 600 <= nm <= 1400:
                raise RuntimeError(f"the device on {self.d['com_port']} is not a Chameleon: it gave {nm:g} as its wavelength")
            self.compensates = bool(self.d["dispersion"]) and self._has_compensation()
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
        answer = self.port.readline().decode("ascii", errors="replace").strip()
        answer = re.sub(r"^chameleon>\s*", "", answer, flags=re.I)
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

    def _write_shutter(self, is_open):
        self._ask(f"SHUTTER={int(bool(is_open))}")
        end = time.monotonic() + 1.0
        while bool(self._number("?S")) != bool(is_open):
            if time.monotonic() > end:
                raise RuntimeError(f"The laser's shutter did not {'open' if is_open else 'close'}.")
            time.sleep(0.05)

    def _has_compensation(self) -> bool:
        try:
            return self._number("?GDDMIN") < self._number("?GDDMAX")
        except RuntimeError:
            return False

    def dispersion(self):
        if not self.compensates:
            return None
        curve = int(self._number("?GDDCURVE"))
        self.curve = curve if curve >= 0 else self.curve
        value = self._ask("?GDD").removesuffix("X")  # X: worked out beyond the points of its curve
        return {"value": float(value), "lo": self._number("?GDDMIN"), "hi": self._number("?GDDMAX"), "unit": "fs²", "curve": curve if curve >= 0 else None,
                "can_follow": self.curve is not None}

    def _write_dispersion(self, value):
        self._ask(f"GDD={value:.0f}")

    def follow_curve(self):
        if self.curve is None:
            raise RuntimeError("The laser has not told which curve it followed. Choose one in its maker's program.")
        self._ask(f"GDDCURVE={self.curve}")

    def _state(self) -> str:
        """Ready, or why not."""
        return "Tuning" if self._number("?TS") else {0: "Off", 1: "Ready"}.get(self._number("?MDLK"), "Not mode-locked")

    def status(self):
        text = self._state()
        out = {"wavelength_nm": self._number("?VW"), "shutter": bool(self._number("?S")), "ready": text == "Ready", "output_w": self._number("?UF") / 1000,
               "text": text}
        return {**out, "dispersion": self.dispersion()} if self.compensates else out

    def close(self):
        try:
            super().close()
        finally:
            if self.port is not None:
                self.port.close()
                self.port = None
