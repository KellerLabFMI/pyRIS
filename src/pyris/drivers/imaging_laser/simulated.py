"""Simulated tuneable laser. It needs a moment for a new wavelength. Or one that is run by hand (fixed.py without a shutter line), with its shutter open."""

import time

from ... import drivers
from ...engine.twophoton.devices import ImagingLaser


class SimulatedImagingLaser(ImagingLaser):
    driver, title, simulated = "simulated", "Simulated tuneable laser", True

    def open(self):
        self._sim_open("imaging_laser")
        if not self.d["max_nm"]:
            self.d = {**self.d, "min_nm": 690, "max_nm": 1040}
        real = drivers.named(self.cfg, "imaging_laser")  # the one that it stands for
        by_hand = not real.has_shutter(self.d)
        self.label = f"simulated {'tuneable laser' if real.talks else 'laser that is run by hand' if by_hand else 'laser with a shutter line'}"
        self.nm, self.shutter, self.ready_at = 930.0, None if by_hand else False, 0.0
        if not float(self.d["min_nm"]) <= self.nm <= float(self.d["max_nm"]):  # one for three photons
            self.nm = min(max(1300.0, float(self.d["min_nm"])), float(self.d["max_nm"]))
        self.known = not real.typed or bool(self.d["fixed_nm"])
        if not real.talks and not real.typed:
            self.nm = float(self.d["fixed_nm"] or self.nm)
            self.d = {**self.d, "min_nm": self.nm, "max_nm": self.nm}
        self.gdd = None  # None: it follows its curve
        self._tell(nm=self.nm, beam=by_hand)

    def _write_wavelength(self, nm):
        self.ready_at = time.monotonic() + min(2.0, abs(nm - self.nm) / 50)
        self.nm, self.known = nm, True
        self._tell(nm=nm)

    def _write_shutter(self, is_open):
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
        return {**({"dispersion": self.dispersion()} if self.d["dispersion"] else {}), **({"wavelength_nm": self.nm} if self.known else {}),
                "shutter": self.shutter, "ready": ready, "output_w": round(max(0.5, 2.9 - ((self.nm - 800) / 170) ** 2), 2), "text": "Ready" if ready else "Tuning"}
