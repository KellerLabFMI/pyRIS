"""Cameras: the interface of every camera driver (drivers/camera/).

A camera runs either
  'external'  every frame is started by a trigger edge from the board (recording,
              live view, calibration), pco trigger mode 'external exposure start &
              software trigger', or
  'internal'  the camera times itself at a frame rate, on setups whose cameras have no trigger
              (board.frames_started_by: camera). Its exposure output then switches the LEDs through the board.

read() returns (frame, counter) in arrival order, or None on timeout. frame has shape
(n_lines, line_length) uint16 exactly as the camera delivers it; the counter is the
camera's own image number (from the pco time stamp), so gaps mean lost frames.
"""

from __future__ import annotations

from .device import Driver


class Camera(Driver):
    name = "camera"

    def __init__(self, cfg: dict, index: int):
        self.cfg = cfg
        self.index = index
        self.cam_cfg = cfg["cameras"][index]
        self.sensor_width = int(cfg["sensor"]["width"])
        self.sensor_height = int(cfg["sensor"]["height"])
        self.roi = [0, 0, self.sensor_width, self.sensor_height]
        self.binning = 1
        self.exposure_s = 0.01
        self.mode = "internal"
        self.fps = 20.0  # frames of this camera per second, of all its channels together
        self.frame_time_s = None  # start of the last frame's exposure on the camera's own clock, if it says it
        self.period_s = None  # internal: the frame period that the camera says it has, if it can say it

    # --- to implement -------------------------------------------------
    def open(self) -> dict:
        """Open the camera; returns facts: sensor size, line time, model."""
        raise NotImplementedError

    def configure(self, roi, binning: int, exposure_s: float, mode: str, fps: float = 20.0) -> None:
        raise NotImplementedError

    def start(self) -> None:
        raise NotImplementedError

    def read(self, timeout_s: float = 0.5):
        raise NotImplementedError

    def stop(self) -> None:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError

    def backlog(self) -> int:
        """Frames waiting in the driver when the last frame was read (0 if not known)."""
        return 0

    @property
    def frame_shape(self) -> tuple[int, int]:
        return self.roi[3] // self.binning, self.roi[2] // self.binning
