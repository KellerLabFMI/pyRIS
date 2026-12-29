"""A pulsed or continuous laser that pyRIS does not talk to: it is switched on at the laser or in its maker's program. For lasers of one wavelength (Coherent
Axon, Fidelity and Monaco, Spark ALCOR, Toptica FemtoFiber ultra, laser diodes), and for every other one without a driver.

Only a shutter in its beam is moved, by a digital output. Without one the shutter of the laser is a matter for the user, and pyRIS never says that it is
closed, because it cannot see it. What keeps the light of a two-photon laser from the sample are then the shutter of the microscope (scanner.shutter_line)
and the laser power control. Many of these lasers have a modulator inside with an input of 0 to 5 V: that is the device `aom` for the laser power.

pyRIS takes the wavelength from the settings: the power at the sample and the PSF are kept for each wavelength.
"""

from ...engine.device import Wire
from ...engine.twophoton.devices import ImagingLaser, by_one_photon


def _scanned(cfg) -> bool:
    return cfg["rig"].get("engine") == "twophoton"


class FixedLaser(ImagingLaser):
    driver, title = "fixed", "Laser of one wavelength, or run by hand"
    note = "Without a shutter line pyRIS cannot close the shutter of this laser. A two-photon microscope then needs a shutter of its own."
    talks = False
    wiring = (Wire("imaging_laser.fixed_nm", "Wavelength of the laser (nm)", "number"),
              Wire("imaging_laser.photons", "A molecule is excited by", "choice", start=True, applies=_scanned,
                   options=((1, "one photon"), (2, "two photons"), (3, "three photons")), hint="One photon: with a pinhole, or without one"),
              Wire("power.max_one_photon_mw", "Highest power at the sample with one photon (mW)", "number", applies=lambda cfg: _scanned(cfg) and by_one_photon(cfg, cfg["imaging_laser"]["fixed_nm"]),
                   hint="Far less than with two photons. More is refused"),
              Wire("imaging_laser.shutter_line", "Shutter in its beam (high = open)", "do", needed=False, full=True,
                   hint="Empty: pyRIS moves no shutter. Not a line that switches the light with the frames: that is the TTL input of a light source"))
    task, shutter = None, None

    @staticmethod
    def has_shutter(d):
        return bool(d["shutter_line"])

    def open(self):
        self.need(self.d, "imaging_laser", "fixed_nm")
        self.d = {**self.d, "min_nm": self.d["fixed_nm"], "max_nm": self.d["fixed_nm"]}
        self._connect_line()
        self.label = f"{self.d['name']}, {float(self.d['min_nm']):g} nm"
        self.connected = True

    def _connect_line(self):
        """Of a shutter in its beam, closed at once."""
        if self.has_shutter(self.d):
            import nidaqmx
            self.task = nidaqmx.Task()
            try:
                self.task.do_channels.add_do_chan(self.d["shutter_line"])
                self._line(False)
            except Exception:
                self._free()
                raise

    def _line(self, is_open):
        self.task.write(bool(is_open), auto_start=True)
        self.shutter = bool(is_open)

    def _free(self):
        task, self.task = self.task, None
        if task is not None:
            task.close()

    def _write_wavelength(self, nm):
        pass  # it has only this one, which check_wavelength has seen to

    def _write_shutter(self, is_open):
        if self.task is not None:
            self._line(is_open)
        elif is_open:
            raise RuntimeError(f"{self.d['name']} has no shutter that pyRIS can open: do it at the laser.")

    def _wavelength(self) -> dict:
        return {"wavelength_nm": float(self.d["min_nm"])}

    def status(self):
        return {**self._wavelength(), "shutter": self.shutter, "ready": True, "output_w": None,
                "text": "Ready" if self.task is not None else "Shutter by hand"}

    def close(self):
        try:
            super().close()
        finally:
            self._free()
