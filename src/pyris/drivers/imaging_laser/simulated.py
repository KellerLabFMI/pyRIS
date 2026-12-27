"""Simulated tuneable laser. It needs a moment for a new wavelength. Or one that is run by hand (by_hand.py), with its shutter open."""

import time

from ...engine.twophoton.devices import ImagingLaser


class SimulatedImagingLaser(ImagingLaser):
    driver, title, simulated = "simulated", "Simulated tuneable laser", True

    def open(self):
        self._sim_open("imaging_laser")
        if not self.d["max_nm"]:
            self.d = {**self.d, "min_nm": 690, "max_nm": 1040}
        by_hand = not self.d["own_shutter"]
        self.label = f"simulated {'laser that is run by hand' if by_hand else 'tuneable laser'}"
        self.nm, self.shutter, self.ready_at = float(self.d["nm"] or 930), None if by_hand else False, 0.0
        if by_hand:
            self.d["min_nm"] = self.d["max_nm"] = self.nm
        self.gdd = None  # None: it follows its curve
        self._tell(nm=self.nm, beam=by_hand)

    def _write_wavelength(self, nm):
        self.ready_at = time.monotonic() + min(2.0, abs(nm - self.nm) / 50)
        self.nm = nm
        self._tell(nm=nm)

    def set_shutter(self, is_open):
        if self.shutter is None:
            if is_open:
                raise RuntimeError("pyRIS cannot open the shutter of this laser: open it by hand.")
            return
        self.shutter = bool(is_open)
        self._tell(beam=is_open)

    def dispersion(self):
        """As in a Chameleon Vision."""
        if not self.d["dispersion"] or self.shutter is None:
            return None
        hi = round(47000 * (680 / self.nm) ** 4)
        return {"value": min(hi, round(hi / 3) if self.gdd is None else self.gdd), "lo": 0, "hi": hi, "unit": "fs²", "curve": 1 if self.gdd is None else None,
                "can_follow": True}

    def _write_dispersion(self, value):
        self.gdd = value

    def follow_curve(self):
        self.gdd = None

    def status(self):
        ready = time.monotonic() >= self.ready_at
        return {**({"dispersion": self.dispersion()} if self.d["dispersion"] else {}), "wavelength_nm": self.nm, "shutter": self.shutter, "ready": ready,
                "output_w": round(2.9 - ((self.nm - 800) / 170) ** 2, 2), "text": "Ready" if ready else "Tuning"}
