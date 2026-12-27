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
from .widfile import MAX_COUNTS


class Camera(Driver):
    name = "camera"
    top_count = MAX_COUNTS  # a pixel with this value is saturated
    most_memory = float("inf")  # bytes that its images may take in the driver; else as many as sensor.fifo_frames says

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
        self.values = None  # what the camera says about the last frame besides the image, {name: number or word}: kept for every frame (framevalues.py)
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

    # --- cooling ------------------------------------------------------
    def cooling(self) -> dict:
        """What of the cooling can be set, and how it is now. Only the keys that this camera has: fans (words to choose from),
        fan, range_c (lowest, highest) or setpoints_c (only these), setpoint_c, sensor_c. Asked only while no frames are taken."""
        return {}

    def set_fan(self, word: str) -> None:
        raise ValueError("this camera has no fan that can be set")

    def set_temperature(self, setpoint_c: float) -> None:
        raise ValueError("the temperature of this camera cannot be set")

    def cool(self) -> dict:
        """Set what the setup asks for (cameras: fan_speed, temperature_c; empty: left as it is). Gives cooling(), with a problem
        in words: a camera that is not cooled as asked still records."""
        problems = []
        for key, what, do in (("fan_speed", "fan", self.set_fan), ("temperature_c", "temperature", self.set_temperature)):
            wanted = self.cam_cfg.get(key, "")
            if wanted in ("", None):
                continue
            try:
                do(wanted)
            except Exception as error:
                problems.append(f"{what} {wanted}: {error}")
        return {**self.cooling(), "problem": "; ".join(problems)}

    @staticmethod
    def _asked(**questions) -> dict:
        """The answers of a camera, without those that it cannot give."""
        out = {}
        for key, ask in questions.items():
            try:
                out[key] = ask()
            except Exception:
                pass
        return out

    def adjust(self, settings: dict) -> None:
        """Settings that can change while frames come (a miniscope: led_percent, gain, focus). They hold for the next runs too."""

    def news(self) -> list[str]:
        """What the user should know since the last call, for example that the connection was broken for a while."""
        return []

    def backlog(self) -> int:
        """Frames waiting in the driver when the last frame was read (0 if not known)."""
        return 0

    @property
    def frame_shape(self) -> tuple[int, int]:
        return self.roi[3] // self.binning, self.roi[2] // self.binning
