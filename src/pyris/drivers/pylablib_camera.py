"""What the cameras have in common that are reached through pylablib (package pylablib-lightweight, GPL-3.0, by Alexey Shkarin): Hamamatsu and Andor.

pylablib keeps the images in a ring in memory. If they are not fetched in time, the oldest are written over; that is seen as a gap in the counter.
"""

from __future__ import annotations

import time

import numpy as np

from .checked_camera import CheckedCamera, ring_frames, same_serial


class PylablibCamera(CheckedCamera):
    """A driver implements _all (number of cameras), _one (opens one), _identity (model, serial number), _prepare and _settings."""

    PRETENDS = ()  # words in the name of cameras that the maker's driver only imitates
    BUSY_S = 5.0  # each camera has a process of its own: another one may hold this camera for a moment, to read its serial number

    def __init__(self, cfg: dict, index: int, **_):
        super().__init__(cfg, index)
        self.cam = None

    def _all(self) -> int:
        raise NotImplementedError

    def _one(self, k: int):
        raise NotImplementedError

    def _identity(self, cam) -> tuple:
        raise NotImplementedError

    def _prepare(self) -> float | None:
        """What is the same for all recordings: 16 bit, the fastest readout. Gives the time of a row (s) if the camera tells it."""
        raise NotImplementedError

    def time_of_a_row(self, said: float | None) -> float | None:
        """said: what the camera calls its time per row. If it reads two rows at once, the settings have half of it; then those count."""
        return None if said and abs(said / self.line_s - 2) < 0.1 else said

    def _settings(self, mode: str) -> None:
        """Trigger, exposure and what else makes the images raw data. The region is already set."""
        raise NotImplementedError

    def _exposure_output(self) -> str:
        """Sets it, and says what it does."""
        raise NotImplementedError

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
        size = tuple(int(v) for v in self.cam.get_detector_size())
        self.check_size(model, size)
        self.line_s = self._prepare() or self.line_s
        info = {"model": model, "sensor": size, "line_time_s": self.line_s, "serial": serial}
        if self.exposure_is_read:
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
