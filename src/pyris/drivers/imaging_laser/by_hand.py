"""A tuneable laser that is run by hand: tuned at the laser, or with its maker's program on another computer. As fixed.py, but its wavelength is what the user
types in the settings of the two-photon system after each change, because pyRIS cannot ask it. Until then the wavelength is not known, and nothing is guessed: the files say so."""

from .fixed import FixedLaser


class LaserByHand(FixedLaser):
    driver, title = "by_hand", "Tuneable laser, run by hand"
    typed = True
    wiring = tuple(w for w in FixedLaser.wiring if w.path not in ("imaging_laser.fixed_nm", "power.max_one_photon_mw"))
    nm = None

    def open(self):
        self.d = dict(self.d)
        self._connect_line()
        self.nm = float(self.d["fixed_nm"]) if self.d["fixed_nm"] else None
        self.label = f"{self.d['name']}, run by hand"
        self.connected = True

    def _write_wavelength(self, nm):
        self.nm = nm

    def _wavelength(self):
        return {} if self.nm is None else {"wavelength_nm": self.nm}
