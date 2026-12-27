"""What the cameras have in common that are reached through pylablib (package pylablib-lightweight, GPL-3.0, by Alexey Shkarin): Hamamatsu and Andor.

pylablib keeps the images in a ring in memory. If they are not fetched in time, the oldest are written over; that is seen as a gap in the counter.
"""

from __future__ import annotations

import time

import numpy as np

from ..engine.camera import Camera
from ..engine.config import camera_timed, installed_cameras
from ..engine.device import Wire
from ..engine.resources import share_of_memory
from ..engine.timing import SensorModel

SERIAL = Wire("cameras.*.serial", "Serial number", "serial", needed=lambda cfg: len(installed_cameras(cfg)) > 1,
              hint="With two cameras it tells which one sees which channel")


def ring_frames(camera: Camera) -> int:
    """How many images may wait in the driver: as many as the settings say, but never so many that the other cameras and the file writing get no memory."""
    rows, columns = camera.frame_shape
    return int(max(16, min(int(camera.cfg["sensor"]["fifo_frames"]), min(share_of_memory(), camera.most_memory) / (2 * rows * columns))))


def same_serial(wanted, found) -> bool:
    """No serial number in the settings: any. Makers write them with words around the digits ("S/N: 001234")."""
    if not wanted:
        return True
    return str(wanted).strip().lstrip("0").lower() == str(found).split(":")[-1].strip().lstrip("0").lower()


class PylablibCamera(Camera):
    """A driver implements _all (number of cameras), _one (opens one), _identity (model, serial number), _prepare and _settings."""

    wiring = (SERIAL,)
    PRETENDS = ()  # words in the name of cameras that the maker's driver only imitates
    BUSY_S = 5.0  # each camera has a process of its own: another one may hold this camera for a moment, to read its serial number

    def __init__(self, cfg: dict, index: int, **_):
        super().__init__(cfg, index)
        self.cam = None
        self.line_s = 0.0

    def _all(self) -> int:
        raise NotImplementedError

    def _one(self, k: int):
        raise NotImplementedError

    def _identity(self, cam) -> tuple:
        raise NotImplementedError

    def _prepare(self) -> float | None:
        """What is the same for all recordings: 16 bit, the fastest readout. Gives the time of a row (s) if the camera tells it."""
        raise NotImplementedError

    def _settings(self, mode: str) -> None:
        """Trigger, exposure and what else makes the images raw data. The region is already set."""
        raise NotImplementedError

    def _exposure_output(self) -> str:
        """Sets it, and says what it does."""
        raise NotImplementedError

    @property
    def camera_timed(self) -> bool:
        return camera_timed(self.cfg)

    @staticmethod
    def check_set(what: str, wanted_s: float, got_s: float) -> None:
        """The camera takes the nearest value that it can do."""
        if abs(got_s - wanted_s) > max(0.01 * wanted_s, 20e-6):
            raise RuntimeError(f"the camera took {got_s * 1000:.3f} ms for the {what} instead of {wanted_s * 1000:.3f} ms")

    def check_rate(self, shortest_s: float | None) -> None:
        """A camera leaves out triggers that come too fast (region, exposure, or its cable), and does not say so."""
        if shortest_s and shortest_s > 1.001 / self.fps:
            raise RuntimeError(f"the camera can take {1 / shortest_s:.2f} frames per second with this region and exposure, not {self.fps:.2f}")

    def check_readout(self, read_s: float | None) -> None:
        """The lights are switched by the readout time of the settings. If the camera is slower, light of one channel falls into the images of the other."""
        wanted_s = SensorModel.from_config(self.cfg, self.line_s).readout_s(self.roi[3], self.roi[1])
        if read_s and read_s > 1.02 * wanted_s + 2 * self.line_s:
            raise RuntimeError(f"the camera needs {read_s * 1000:.3f} ms to read this region, the settings say {wanted_s * 1000:.3f} ms. They are for another "
                               "model or mode (sensor.line_time_us, sensor.dual_half_readout)")

    def _find(self, wanted) -> tuple:
        end = time.monotonic() + self.BUSY_S
        while True:
            seen, shut = [], []
            for k in range(self._all()):
                try:
                    cam = self._one(k)
                except Exception as error:
                    shut.append(f"camera {k + 1} cannot be opened: {error}")
                    continue
                try:
                    model, serial = self._identity(cam)
                    real = not any(word in model.lower() for word in self.PRETENDS)
                    if real and same_serial(wanted, serial):
                        self.cam = cam
                        return model, serial
                    if real:
                        seen.append(f"{model} {serial}")
                finally:
                    if self.cam is None:
                        cam.close()
            if not shut or time.monotonic() > end:
                break
            time.sleep(0.2)
        there = "; ".join((*seen, *shut))
        raise RuntimeError(f"no {self.title}" + (f" with the serial number {wanted}" if wanted else "") + " found" + (f", only {there}" if there else ""))

    def open(self) -> dict:
        model, serial = self._find(self.cam_cfg.get("serial"))
        self.check_identity(model)
        size, known = tuple(int(v) for v in self.cam.get_detector_size()), (self.sensor_width, self.sensor_height)
        if size != known:  # then the times of the settings are not those of this camera either
            raise RuntimeError(f"{model} has {size[0]} x {size[1]} pixels, the settings are for one with {known[0]} x {known[1]} (sensor)")
        self.line_s = self._prepare() or float(self.cfg["sensor"]["line_time_us"]) * 1e-6
        info = {"model": model, "sensor": size, "line_time_s": self.line_s, "serial": serial}
        ins = self.cfg["board"].get("camera_exposure_in") or []
        if self.index < len(ins) and ins[self.index]:
            info["exposure_output"] = self._exposure_output()
        return info

    def configure(self, roi, binning, exposure_s, mode, fps=20.0) -> None:
        self.roi = [int(v) for v in roi]
        self.binning = int(binning)
        self.exposure_s = float(exposure_s)
        self.mode = mode
        self.fps = float(fps)
        x0, y0, w, h = self.roi
        self.cam.clear_acquisition()
        self.cam.set_roi(x0, x0 + w, y0, y0 + h, self.binning, self.binning)
        got = tuple(int(v) for v in self.cam.get_roi())
        if got != (x0, x0 + w, y0, y0 + h, self.binning, self.binning):  # pylablib takes the nearest one that the camera can do
            raise RuntimeError(f"the camera does not take this region: it set columns {got[0]} to {got[1]}, rows {got[2]} to {got[3]}, binning {got[4]}")
        self.period_s = None
        self._settings(mode)

    def start(self) -> None:
        self.cam.start_acquisition(mode="sequence", nframes=ring_frames(self))

    def _counter(self, info) -> int:
        """The number of the image, from 1. frame_index counts from 0 all that pylablib has received."""
        return int(info.frame_index) + 1

    def read(self, timeout_s=0.5):
        try:
            if not self.cam.wait_for_frame(timeout=timeout_s, error_on_stopped=True):
                return None
        except self.cam.TimeoutError:
            return None
        got = self.cam.read_oldest_image(return_info=True)
        if got is None:
            return None
        image, info = got
        image = np.asarray(image)
        if image.dtype != np.uint16:
            raise RuntimeError(f"the camera gives {image.dtype} images, not 16 bit")
        return image, self._counter(info)

    def backlog(self) -> int:
        return int(self.cam.get_frames_status().unread)

    def stop(self) -> None:
        if self.cam is not None:
            self.cam.stop_acquisition()

    def close(self) -> None:
        cam, self.cam = self.cam, None
        if cam is not None:
            cam.close()
