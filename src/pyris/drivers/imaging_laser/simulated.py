"""Simulated tuneable laser. It needs a moment for a new wavelength."""

import time

from ...engine.twophoton.devices import ImagingLaser


class SimulatedImagingLaser(ImagingLaser):
    driver, title, simulated = "simulated", "Simulated tuneable laser", True

    def open(self):
        self._sim_open("imaging_laser")
        if not self.d["max_nm"]:
            self.d = {**self.d, "min_nm": 690, "max_nm": 1040}
        self.label = "simulated tuneable laser"
        self.nm, self.shutter, self.ready_at = 930.0, False, 0.0
        self._tell(nm=self.nm, beam=False)

    def _write_wavelength(self, nm):
        self.ready_at = time.monotonic() + min(2.0, abs(nm - self.nm) / 50)
        self.nm = nm
        self._tell(nm=nm)

    def set_shutter(self, is_open):
        self.shutter = bool(is_open)
        self._tell(beam=is_open)

    def status(self):
        ready = time.monotonic() >= self.ready_at
        return {"wavelength_nm": self.nm, "shutter": self.shutter, "ready": ready,
                "output_w": round(2.9 - ((self.nm - 800) / 170) ** 2, 2), "text": "Ready" if ready else "Tuning"}
