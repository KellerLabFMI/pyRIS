"""Behaviour cameras that speak GenICam: Basler, FLIR (Teledyne), Allied Vision and others, with the software of their maker on the computer, see drivers/genicam.py.

Not yet run with a real camera.

The camera times itself, with the images per second of genicam.fps. Each image comes with the time stamp that the camera gave it when it was taken. With genicam.ptp the
clock behind these stamps is the one of the network.
"""

from __future__ import annotations

import time

from ...engine.behaviour.device import BehaviourCamera
from ...engine.device import Wire
from ..genicam import GenicamCamera

EXPOSURE = "ExposureTime", "ExposureTimeAbs"  # in µs
RATE = "AcquisitionFrameRate", "AcquisitionFrameRateAbs"
CLOCK_EVERY_S = 10.0


class GenicamBehaviourCamera(BehaviourCamera):
    driver, title = "genicam", "GenICam camera (Basler, FLIR, Allied Vision)"
    wiring = (Wire("camera.name", "Serial number of the camera", "text", hint="It is on the camera, and in the software of its maker"),)
    note = ("Install the software of its maker first: Basler pylon, FLIR Spinnaker or Allied Vision Vimba X, with the GenTL producer. "
            "Only one program at a time can have the camera")
    camera: GenicamCamera | None = None

    def open(self) -> str:
        own = self.cfg["genicam"]
        c = self.camera = GenicamCamera(str(self.cfg["camera"]["name"] or ""), int(self.cfg["camera"]["buffers"]))
        try:
            self.check_identity(c.model)
            c.try_set("Continuous", "AcquisitionMode")
            c.try_set("Off", "TriggerMode")
            c.set("Mono8", "PixelFormat")
            for setting in own["settings"]:
                name, given, value = (part.strip() for part in str(setting).partition("="))
                if given:
                    c.set(value, name)
                elif not c.do(name):
                    raise RuntimeError(f"The camera {c.model} has no command {name}.")
            if self.cfg["exposure_ms"]:
                self.set_exposure(float(self.cfg["exposure_ms"]))
            if own["fps"]:
                self._set_rate(float(own["fps"]))
            if line := str(own["line"] or "").strip():
                self._pulses_at(line)
            if own["ptp"]:
                c.follow_network_clock()
                self.clock = c.network_clock()
            self.width, self.height = int(c.get("Width")), int(c.get("Height"))
        except Exception:
            self.close()
            raise
        rate = c.get("ResultingFrameRate", "AcquisitionResultingFrameRate", "ResultingFrameRateAbs", *RATE)
        self.label = f"{c.model} ({c.serial}), {self.width} x {self.height}" + (f", {rate:.4g} images/s" if rate else "")
        return self.label

    def _set_rate(self, fps: float) -> None:
        self.camera.try_set("Off", "AcquisitionFrameRateAuto")  # older FLIR
        self.camera.try_set(True, "AcquisitionFrameRateEnable", "AcquisitionFrameRateEnabled")
        now = self.camera.set(fps, *RATE)
        if abs(now - fps) > 0.01 * fps:
            raise RuntimeError(f"The camera takes {now:.4g} images per second, not {fps:g}. Shorten the exposure, or make the image smaller.")

    def _pulses_at(self, line: str) -> None:
        """This output of the camera is on while an image is exposed."""
        c = self.camera
        if c.node("LineSelector", "SyncOutSelector")[0] == "SyncOutSelector":  # older Allied Vision
            c.set(line, "SyncOutSelector")
            c.set("Exposing", "SyncOutSource")
            return
        c.set(line, "LineSelector")
        c.try_set("Output", "LineMode")  # one that is always an output does not let it be changed
        c.set("ExposureActive", "LineSource")

    def start(self) -> None:
        self.stamp, self._clock_t = None, time.perf_counter()
        self.camera.start()

    def read(self, timeout_s: float = 1.0):
        end = time.perf_counter() + timeout_s
        while (got := self.camera.fetch(0)) is None:
            now = time.perf_counter()
            if now >= end:
                return None
            if self.clock is not None and now - self._clock_t > CLOCK_EVERY_S:  # while no image waits
                self._clock_t = now
                self._look_at_clock()
            time.sleep(0.0005)
        image, number, now, self.stamp = got
        return image, number, now

    def _look_at_clock(self) -> None:
        try:
            self.clock = self.camera.network_clock()
        except RuntimeError as error:  # the images go on
            self.clock = {"state": str(error), "together": False, "offset_ns": None}

    def exposure_range(self):
        us = self.camera.range_of(*EXPOSURE)
        return None if us is None else (us[0] / 1000, us[1] / 1000)

    def set_exposure(self, ms: float) -> float:
        self.camera.try_set("Off", "ExposureAuto")
        return self.camera.set(1000 * ms, *EXPOSURE) / 1000

    def stop(self) -> None:
        if self.camera is not None:
            self.camera.stop()

    def close(self) -> None:
        if self.camera is not None:
            camera, self.camera = self.camera, None
            camera.close()
