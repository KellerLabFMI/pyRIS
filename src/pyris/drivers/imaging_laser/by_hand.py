"""A two-photon laser that pyRIS does not talk to: it is switched on, and its shutter moved, at the laser or in its maker's program. For lasers of one
wavelength (Coherent Axon, Fidelity and Monaco, Spark ALCOR, Toptica FemtoFiber ultra), and for every other one without a driver.

pyRIS takes the wavelength from the settings: the power at the sample and the PSF are kept for each wavelength. It never says that the shutter is closed,
because it cannot see it. What keeps the light from the sample are the shutter of the microscope (scanner.shutter_line) and the laser power control. Many of
these lasers have a modulator inside with an input of 0 to 5 V: that is the device `aom` for the laser power.
"""

from __future__ import annotations

from ...engine.device import Wire
from ...engine.twophoton.devices import ImagingLaser


class ByHand(ImagingLaser):
    driver, title = "by_hand", "Laser that is run by hand"
    note = "pyRIS cannot close this laser's own shutter, so the microscope needs one (shutter line of the scanner)."
    wiring = (Wire("imaging_laser.nm", "Wavelength of the laser (nm)", "number"),)

    def open(self):
        self.need(self.d, "imaging_laser", "nm")
        self.d["min_nm"] = self.d["max_nm"] = float(self.d["nm"])
        self.label = f"{self.d['name']}, run by hand"
        self.connected = True

    def _write_wavelength(self, nm): ...

    def set_shutter(self, is_open):
        if is_open:
            raise RuntimeError("pyRIS cannot open the shutter of this laser: open it by hand.")

    def status(self):
        return {"wavelength_nm": float(self.d["nm"]), "shutter": None, "ready": True, "output_w": None, "text": "Run by hand"}
