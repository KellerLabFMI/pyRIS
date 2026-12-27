"""Andor sCMOS cameras (Zyla, Neo, Sona, Marana) through Andor SDK3, by the package pylablib-lightweight. Needs Andor's SDK3 (or Solis) on the computer.

Checked against Micro-Manager (AndorSDK3), which runs them with the same features: it also switches the cooling on when it connects. Andor's hardware guides of
the Zyla and the Sona for the times.

Raw data: the filter for noisy pixels and the correction of blemishes are switched off. If the memory for images overflows, Andor's driver does not say which
frames are gone, so the recording ends with an error then.

Not yet run with a real one. CHECK there: that the first frame belongs to the first trigger; the delay from trigger to exposure; the exposure output.
"""

from __future__ import annotations

import re

from ..pylablib_camera import PylablibCamera


class AndorCamera(PylablibCamera):
    driver, title = "andor", "Andor camera"
    name = "Andor"
    PRETENDS = ("simcam",)  # Andor's SDK3 counts two simulated cameras of its own

    def _all(self):
        from pylablib.devices import Andor
        return Andor.get_cameras_number_SDK3()

    def _one(self, k):
        from pylablib.devices import Andor
        return Andor.AndorSDK3Camera(k)

    def _identity(self, cam):
        info = cam.get_device_info()
        return f"{info.camera_name} {info.camera_model}".strip(), info.serial_number

    def _feature(self, name):
        """None if this camera does not have it."""
        p = self.cam.get_attribute(name, update_properties=True, error_on_missing=False)
        return p if p is not None and p.readable else None

    def _ask(self, name):
        p = self._feature(name)
        return None if p is None else p.get_value()

    def _set(self, name, value, needed=True):
        p = self._feature(name)
        if p is None:
            if needed:
                raise RuntimeError(f"the camera has no {name}")
            return
        if p.get_value() != value:
            p.set_value(value)
            if p.get_value() != value:
                raise RuntimeError(f"the camera did not take {value} for {name}, it has {p.get_value()}")

    def _choose(self, name, wanted) -> bool:
        """wanted: gives the best of a list of values, or None. False if this camera cannot choose here."""
        p = self._feature(name)
        if p is None or not p.writable:
            return False
        best = wanted(p.values)
        if best is None:
            return False
        self._set(name, best)
        return True

    def _prepare(self):
        # not in pylablib's list. Micro-Manager prefers the first two to SimplePreAmpGainControl and AuxiliaryOutSource
        for name, kind in (("GainMode", "enum"), ("AuxOut1", "enum"), ("MaxInterfaceTransferRate", "float")):
            try:
                self.cam.add_attribute(name, kind)
            except self.cam.Error:
                pass
        self._set("SensorCooling", True, needed=False)
        self._set("ElectronicShutteringMode", "Rolling", needed=False)
        # a camera keeps what another program has set, for a light sheet for example. Micro-Manager has the same settings
        self._set("AlternatingReadoutDirection", False, needed=False)
        self._set("ScanSpeedControlEnable", False, needed=False)
        self._set("ExternalTriggerDelay", 0.0, needed=False)
        if self.cfg["sensor"]["dual_half_readout"]:
            self._choose("SensorReadoutMode", lambda values: "Centre Out Simultaneous" if "Centre Out Simultaneous" in values else None)

        def sixteen(values):
            return next((v for v in values if "16-bit" in str(v).lower() or "16 bit" in str(v).lower()), None)
        for name in ("GainMode", "SimplePreAmpGainControl"):
            if self._choose(name, sixteen):
                break
        self._set("PixelEncoding", "Mono16")
        depth = self._ask("BitDepth")
        if depth and "16" not in str(depth):  # fewer bits would never reach the value at which pyRIS says that an image is saturated
            raise RuntimeError(f"the camera gives {depth} in this mode, and pyRIS needs its 16-bit mode")

        def fastest(values):
            rates = {float(m[0]): v for v in values if (m := re.match(r"\d+(\.\d+)?", str(v)))}
            return rates[max(rates)] if rates else None
        self._choose("PixelReadoutRate", fastest)
        self.cam.enable_metadata(False)
        return self._ask("RowReadTime")

    def _exposure_output(self):
        output = "AuxOut1" if self._feature("AuxOut1") else "AuxiliaryOutSource"
        self._set(output, "FireRow1")
        return f"{output} = FireRow1 (up when the first row starts)"

    def _settings(self, mode):
        for name in ("SpuriousNoiseFilter", "StaticBlemishCorrection", "Overlap", "RollingShutterGlobalClear"):
            self._set(name, False, needed=False)
        self.check_readout(self._ask("ReadoutTime"))
        self._set("TriggerMode", "Internal")
        self.check_set("exposure", self.exposure_s, self.cam.set_exposure(self.exposure_s))
        fastest = self._feature("FrameRate").max  # it depends on the region and the exposure
        self.check_rate(1 / min(r for r in (fastest, self._ask("MaxInterfaceTransferRate")) if r))
        if mode == "external":
            self._set("TriggerMode", "External")  # one frame for each rising edge, exposed for ExposureTime
        else:
            self.period_s = self.cam.set_frame_period(1 / self.fps)
