"""For cameras of any maker: checks that what the camera took is what the plan of the recording needs.

A camera that takes the nearest value it can do, or reads more slowly than the settings say, is refused: the board switches the lights by the plan.
"""

from __future__ import annotations

from ..engine.camera import Camera
from ..engine.config import camera_timed, installed_cameras, line_time_us, sensor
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


class CheckedCamera(Camera):
    wiring = (SERIAL,)

    def __init__(self, cfg: dict, index: int, **_):
        super().__init__(cfg, index)
        self.sensor = sensor(cfg)  # in the modes that the user has chosen
        self.line_s = line_time_us(cfg) * 1e-6  # of a row. A driver replaces it by what the camera says

    @property
    def exposure_is_read(self) -> bool:
        """Does the board read the exposure output of this camera?"""
        ins = self.cfg["board"].get("camera_exposure_in") or []
        return self.index < len(ins) and bool(ins[self.index])

    def check_size(self, model: str, size: tuple) -> None:
        known = self.sensor_width, self.sensor_height
        if tuple(size) != known:  # then the times of the settings are not those of this camera either
            raise RuntimeError(f"{model} has {size[0]} x {size[1]} pixels, the settings are for one with {known[0]} x {known[1]} (sensor)")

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
