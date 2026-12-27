"""Basler and FLIR (Teledyne) cameras as imaging cameras, through GenICam (drivers/genicam.py), with the software of their maker on the computer.

Checked against Micro-Manager (Basler, Spinnaker), Basler's documentation, and FLIR's data sheet of the Blackfly S.

Raw data: gain at its lowest unless the user has chosen another, and everything in the camera that calculates with the pixels is off. A FLIR camera gives its 12 bits at the upper end of 16; they
are moved down, so that a pixel is full at 4,095 as with Basler. That loses nothing: the 4 bits below are looked at in every image, and are empty.

Not yet run with a real one. CHECK there: that the first frame belongs to the first trigger; the delay of the opto-isolated input, and that it sees the pulse of the
board; the level of the exposure output while it exposes; what binning does with the counts.
"""

from __future__ import annotations

import numpy as np

from ...engine.config import pixel_bits
from ..checked_camera import CheckedCamera, ring_frames
from ..genicam import GenicamCamera

EXPOSURE = "ExposureTime", "ExposureTimeAbs"  # µs
RATE = "AcquisitionFrameRate", "AcquisitionFrameRateAbs"
FASTEST = "ResultingFrameRate", "AcquisitionResultingFrameRate", "BslResultingAcquisitionFrameRate", "ResultingFrameRateAbs"
READOUT = "SensorReadoutTime", "ReadoutTimeAbs"  # µs
LINES = {"basler": ("Line1", "Line2"), "flir": ("Line0", "Line1"), "point grey": ("Line0", "Line1"), "teledyne": ("Line0", "Line1")}  # their opto-isolated input and output
# what a camera may calculate with its pixels, or change by itself. Each has some of them
OFF = (("Off", "ExposureAuto"), ("Off", "GainAuto"), ("Off", "BlackLevelAuto"), ("Off", "BalanceWhiteAuto"), (False, "IspEnable"), (False, "GammaEnable"), (1.0, "Gamma"),
       (False, "SharpeningEnable"), (False, "SaturationEnable"), (False, "LUTEnable"), (False, "DefectCorrectStaticEnable"),
       ("Off", "BslDefectPixelCorrectionMode"), ("Off", "BslStaticDefectPixelCorrectionMode"), (0, "DigitalShift"), ("Off", "PgiMode"), (False, "ReverseX"),
       (False, "ReverseY"), ("Off", "SequencerMode"), ("Off", "TestPattern", "TestImageSelector"))


class GenicamImagingCamera(CheckedCamera):
    driver, title = "genicam", "Basler or FLIR camera"
    name = "GenICam"
    most_memory = 2e9
    camera: GenicamCamera | None = None
    _shift = 0  # empty bits below those of a pixel

    def open(self) -> dict:
        size = self.sensor_width, self.sensor_height
        self.roi = [0, 0, *size]
        c = self.camera = GenicamCamera(str(self.cam_cfg.get("serial") or ""), ring_frames(self))
        self.check_identity(c.model)
        self._in, self._out = self._lines()
        self.check_size(c.model, tuple(int(c.get(*names) or 0) for names in (("SensorWidth", "WidthMax"), ("SensorHeight", "HeightMax"))))
        if c.try_set("Default", "UserSetSelector"):
            c.do("UserSetLoad")  # as it left the factory: another program may have left what is not named here
        c.try_set("Continuous", "AcquisitionMode")
        c.try_set("Inactive", "DeviceIndicatorMode")  # its lamp, so that the rig stays dark
        self._triggers_off()
        for value, *names in OFF:
            now = c.get(*names)
            if now is not None and now != value and not c.try_set(value, *names) and c.get(*names) != value:
                raise RuntimeError(f"the camera does not switch off {names[0]}: the frames would not be raw data")
        self._gain()
        self._pixels()
        c.try_set("Off", "DeviceLinkThroughputLimitMode")  # Basler. FLIR has only a number:
        if most := c.range_of("DeviceLinkThroughputLimit"):
            c.try_set(int(most[1]), "DeviceLinkThroughputLimit")
        self._region(*self.roi, 1)
        self.line_s = (c.get(*READOUT) or 0) * 1e-6 / size[1] or self.line_s
        info = {"model": c.model, "sensor": size, "line_time_s": self.line_s, "serial": c.serial}
        if self.exposure_is_read:
            c.set(self._out, "LineSelector")
            c.try_set("Output", "LineMode")  # one that is always an output does not let it be changed
            c.try_set(False, "LineInverter")
            c.set("ExposureActive", "LineSource")
            info["exposure_output"] = f"{self._out} = ExposureActive (up while it exposes)"
        return info

    def _lines(self) -> tuple:
        for word, lines in LINES.items():
            if word in self.camera.model.lower():
                return lines
        raise RuntimeError(f"{self.camera.model}: pyRIS knows the inputs and outputs of Basler and FLIR cameras only")

    def _gain(self) -> None:
        c, wanted = self.camera, float(self.sensor.get("gain_db") or 0)
        if wanted:
            limits = c.range_of("Gain")  # in dB with both makers. GainRaw is a number of steps
            if not limits or not limits[0] <= wanted <= limits[1]:
                raise RuntimeError(f"the camera cannot amplify by {wanted:g} dB" + (f", only by {limits[0]:g} to {limits[1]:g} dB" if limits else ""))
            if abs(c.set(wanted, "Gain") - wanted) > 0.1:  # they have steps
                raise RuntimeError(f"the camera did not take a gain of {wanted:g} dB, it has {c.get('Gain'):g} dB")
        elif gain := c.range_of("Gain", "GainRaw"):
            c.set(gain[0], "Gain", "GainRaw")

    def _pixels(self) -> None:
        c, bits = self.camera, pixel_bits(self.cfg)
        if bits == 8:  # measured with more, of which the camera sends the upper 8. The fewest are the fastest
            any(c.try_set(f"Bit{n}", "AdcBitDepth") for n in (8, 10, 12))
            c.set("Mono8", "PixelFormat")
            self._shift = 0
            return
        c.try_set(f"Bit{bits}", "AdcBitDepth")  # FLIR. Often 10 when it is new
        if (adc := c.get("AdcBitDepth")) not in (None, f"Bit{bits}"):
            raise RuntimeError(f"the camera measures with {adc}, the settings say {bits} bits per pixel (sensor.bits)")
        if c.try_set(f"Mono{bits}", "PixelFormat"):
            self._shift = 0
        else:
            c.set("Mono16", "PixelFormat")
            self._shift = 16 - bits

    def _triggers_off(self) -> None:
        """A camera has several: for a frame, for a burst of frames, for the start."""
        c = self.camera
        _, selector = c.node("TriggerSelector")
        for one in getattr(selector, "symbolics", None) or ("FrameStart",):
            if selector is None or c.try_set(one, "TriggerSelector"):
                c.try_set("Off", "TriggerMode")
        if selector is not None:
            c.set("FrameStart", "TriggerSelector")
        c.set("Off", "TriggerMode")

    def _region(self, x0, y0, w, h, binning) -> None:
        c = self.camera
        for name in ("BinningHorizontal", "BinningVertical"):
            if binning > 1:
                c.try_set("Sum", f"{name}Mode")  # a sum that is too large stays at the highest count, so that it is seen as full
            if binning > 1 or c.get(name) not in (None, 1):
                c.set(binning, name)
        wanted = {"OffsetX": x0 // binning, "OffsetY": y0 // binning, "Width": w // binning, "Height": h // binning}
        for name in ("OffsetX", "OffsetY"):  # else a larger size does not fit
            c.set(0, name)
        for name in ("Width", "Height", "OffsetX", "OffsetY"):
            c.set(wanted[name], name)
        got = {name: int(c.get(name)) for name in wanted}
        if got != wanted:
            raise RuntimeError(f"the camera does not take this region: it set {', '.join(f'{k} {v}' for k, v in got.items())}")

    def configure(self, roi, binning, exposure_s, mode, fps=20.0) -> None:
        self.roi = [int(v) for v in roi]
        self.binning = int(binning)
        self.exposure_s = float(exposure_s)
        self.mode = mode
        self.fps = float(fps)
        self.period_s = None
        c = self.camera
        self._triggers_off()
        self._region(*self.roi, self.binning)
        c.try_set("Off", "AcquisitionFrameRateAuto")  # older FLIR
        c.try_set(False, "AcquisitionFrameRateEnable", "AcquisitionFrameRateEnabled")  # else it limits the exposure
        c.try_set("Timed", "ExposureMode")
        self.check_set("exposure", self.exposure_s, c.set(self.exposure_s * 1e6, *EXPOSURE) * 1e-6)
        self.check_readout((c.get(*READOUT) or 0) * 1e-6)
        fastest = c.get(*FASTEST)  # with this region, exposure, number of bits and cable
        self.check_rate(1 / fastest if fastest else None)
        if mode == "external":
            c.set(self._in, "TriggerSource")
            c.set("RisingEdge", "TriggerActivation")
            if delay := c.range_of("TriggerDelay", "TriggerDelayAbs"):
                c.try_set(delay[0], "TriggerDelay", "TriggerDelayAbs")  # some cannot do without any
            c.try_set("ReadOut", "TriggerOverlap")  # FLIR: else a trigger during the readout is left out
            c.set("On", "TriggerMode")
            return
        c.try_set(True, "AcquisitionFrameRateEnable", "AcquisitionFrameRateEnabled")
        self.period_s = 1 / c.set(self.fps, *RATE)

    def start(self) -> None:
        self.camera.start()

    def read(self, timeout_s=0.5):
        got = self.camera.fetch(timeout_s)
        if got is None:
            return None
        image, number, _, stamp = got
        if image.dtype == np.uint8 and pixel_bits(self.cfg) == 8:
            image = image.astype(np.uint16)
        if image.dtype != np.uint16 or image.shape != self.frame_shape:
            raise RuntimeError(f"the camera gives {image.dtype} images of {image.shape[1]} x {image.shape[0]}, not 16 bit and {self.frame_shape[1]} x {self.frame_shape[0]}")
        if self._shift:
            if int(np.bitwise_or.reduce(image, axis=None)) & (1 << self._shift) - 1:
                raise RuntimeError(f"the pixels of the camera have more than {16 - self._shift} bits: something in the camera calculates with them")
            image >>= self._shift
        self.frame_time_s = None if stamp is None else stamp * 1e-9
        return image, number + 1

    def stop(self) -> None:
        if self.camera is not None:
            self.camera.stop()

    def close(self) -> None:
        camera, self.camera = self.camera, None
        if camera is not None:
            camera.close()
