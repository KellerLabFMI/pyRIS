"""A pulsed or continuous laser of one wavelength (fibre lasers near 920, 1030, 1040 or 1064 nm, laser diodes) that pyRIS does not talk to. Only a shutter in
its beam is moved, by a digital output; without one the shutter of the laser is a matter for the user, and pyRIS says so."""

from ...engine.device import Wire
from ...engine.twophoton.devices import ImagingLaser


class FixedLaser(ImagingLaser):
    driver, title = "fixed", "Laser of one wavelength"
    wiring = (Wire("imaging_laser.fixed_nm", "Wavelength of the laser (nm)", "number"),
              Wire("imaging_laser.shutter_line", "Shutter in its beam (high = open)", "do", needed=False, full=True,
                   hint="Empty: pyRIS moves no shutter. Not a line that switches the light with the frames: that is the TTL input of a light source"))
    task, shutter = None, None

    def open(self):
        self.need(self.d, "imaging_laser", "fixed_nm")
        self.d = {**self.d, "min_nm": self.d["fixed_nm"], "max_nm": self.d["fixed_nm"]}
        if self.d.get("shutter_line"):
            import nidaqmx
            self.task = nidaqmx.Task()
            try:
                self.task.do_channels.add_do_chan(self.d["shutter_line"])
                self._line(False)
            except Exception:
                self._free()
                raise
        self.label = f"{self.d['name']}, {float(self.d['min_nm']):g} nm"
        self.connected = True

    def _line(self, is_open):
        self.task.write(bool(is_open), auto_start=True)
        self.shutter = bool(is_open)

    def _free(self):
        task, self.task = self.task, None
        if task is not None:
            task.close()

    def _write_wavelength(self, nm):
        pass  # it has only this one, which check_wavelength has seen to

    def set_shutter(self, is_open):
        if self.task is not None:
            self._line(is_open)
        elif is_open:
            raise RuntimeError(f"{self.d['name']} has no shutter that pyRIS can open: do it at the laser.")

    def status(self):
        return {"wavelength_nm": float(self.d["min_nm"]), "shutter": self.shutter, "ready": True, "output_w": None,
                "text": "Ready" if self.task is not None else "Shutter by hand"}

    def close(self):
        try:
            super().close()
        finally:
            self._free()
