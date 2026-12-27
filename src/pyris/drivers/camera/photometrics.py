"""Photometrics cameras (Prime 95B; Prime BSI, Prime BSI Express and Kinetix untested) through PyVCAM (package `pyvcam`, needs the PVCAM runtime on the computer).

The order of the calls and the facts marked "measured" come from the lab's FiberQuest (KellerLabFMI/i-fiberquest,
MIT License, Copyright (c) 2026 Keller Lab), which ran live view on a Prime 95B; frames triggered by a board
were not tried there.
"""

from __future__ import annotations

import time

import numpy as np

from ...engine.camera import Camera
from ...engine.config import installed_cameras, line_time_us, pixel_bits, sensor
from ...engine.device import Wire
from ...engine.timing import SensorModel

PRIME_95B = "GS144BSI"  # its chip, the only name it gives
# port and speed of the Prime 95B by bits, as its table says (read from the camera with FiberQuest). 16 bit was used there, 12 bit was not. With
# 12 bit there are three gains: 1 "Full well", in which a pixel takes the most light, 2 "Balanced", 3 "Sensitivity"
MODES = {16: (0, 1), 12: (0, 0)}
FAILED_AFTER_S = 3.0  # free running: "not active" this long after the last frame is an error


class PhotometricsCamera(Camera):
    """Not yet run by this program. Points to check on the rig are marked CHECK.

    Saved frames are raw: every filter in the camera (despeckle, PrimeEnhance, PrimeLocate) is switched off at each
    start, and the camera refuses to start if one stays on. There is no time stamp in the pixels, unlike with pco:
    the frame number comes from the frame's metadata.
    """

    driver, title = "photometrics", "Photometrics camera"
    most_memory = 1e9
    wiring = (Wire("cameras.*.serial", "Serial number", "serial", needed=lambda cfg: len(installed_cameras(cfg)) > 1,
                   hint="With two cameras it tells which one sees which channel"),)
    name = "Photometrics"

    def __init__(self, cfg: dict, index: int, **_):
        super().__init__(cfg, index)
        self.cam = self.pvc = self.const = None
        self.sensor = sensor(cfg)  # in the modes that the user has chosen
        known = MODES.get(pixel_bits(cfg))
        gain = self.sensor.get("gain")
        self.readout = (*known, gain if isinstance(gain, int) else 1) if known else None  # port, speed, gain; open() looks for those of another model
        self._running = False
        self._setpoint = None  # °C, as set by the user
        self._last = 0.0  # time of the last frame

    def open(self) -> dict:
        from pyvcam import constants, pvc
        from pyvcam.camera import Camera as PvCamera
        pvc.init_pvcam()
        self.pvc, self.const = pvc, constants
        names = PvCamera.get_available_camera_names()
        if len(names) != 1:
            raise RuntimeError("no Photometrics camera found" if not names else
                               f"{len(names)} Photometrics cameras found: only one can be used")
        self.cam = PvCamera.select_camera(names[0])
        self.cam.open()
        size = tuple(int(v) for v in self.cam.sensor_size)
        # the camera only gives its chip as a name (GS144BSI for the Prime 95B)
        model = f"{getattr(self.cam, 'chip_name', '')}".strip()
        self.check_identity(model)
        if size != (self.sensor_width, self.sensor_height):  # the chip names of the other models are not known: their size tells them apart
            raise RuntimeError(f"found a camera with {size[0]} x {size[1]} pixels (chip {model or 'without a name'}), not {self.sensor_width} x {self.sensor_height}")
        bits = pixel_bits(self.cfg)
        if PRIME_95B not in model:
            self.readout = self._find_readout(bits)
        if self.readout is None:
            raise RuntimeError(f"the camera has no readout with {bits} bit" + (f" and the gain {gain}" if (gain := self.sensor.get("gain")) else ""))
        self._set_readout()
        if int(self.cam.bit_depth) != bits:
            raise RuntimeError("the camera reads {} bit with port {}, speed {}, gain {}, not {}".format(self.cam.bit_depth, *self.readout, bits))
        if PRIME_95B not in model:
            if self.cam.check_param(self.const.PARAM_SCAN_MODE):  # a camera keeps what another program has set: rows one by one, for a light sheet
                self.cam.set_param(self.const.PARAM_SCAN_MODE, self.const.PL_SCAN_MODE_AUTO)
            self._check_line_time()
        info = {"model": f"Photometrics {model}", "sensor": size,
                # never asked from the camera: before a start its readout time is wrong, during a run the question
                # ends the run (measured with a Prime 95B)
                "line_time_s": line_time_us(self.cfg) * 1e-6, "serial": str(self.cam.serial_no)}
        info.update(self._asked(offset_counts=lambda: float(self.cam.adc_offset)))  # only shown
        ins = self.cfg["board"].get("camera_exposure_in") or []
        if self.index < len(ins) and ins[self.index]:
            info["exposure_output"] = "expose out = Any Row (up when the first row starts)"
        return info

    def _find_readout(self, bits: int) -> tuple | None:
        """Port, speed and gain of the fastest readout with so many bits (of the slowest one with speed: slow), from the table that PyVCAM reads when it opens
        the camera; of its gains the one whose name has the words of the settings, or the first. CHECK with each new model."""
        wanted = str(self.sensor.get("gain") or "").lower()
        found = [(speed["pixel_time"], port["port_value"], speed["speed_index"], gain["gain_index"])
                 for port in self.cam.port_speed_gain_table.values()
                 for speed in port.values() if isinstance(speed, dict)
                 for name, gain in speed.items() if isinstance(gain, dict) and int(gain["bit_depth"]) == bits and wanted in name.lower()]
        if self.sensor.get("speed") == "slow" and found:
            found = [f for f in found if f[0] == max(found)[0]]
        return min(found)[1:] if found else None

    def _set_readout(self) -> None:
        self.cam.readout_port, self.cam.speed, self.cam.gain = self.readout  # in this order (PyVCAM)
        if self._setpoint is not None:
            self.cam.temp_setpoint = self._setpoint  # a Kinetix changes it with the port (PVCAM's manual)

    def _check_line_time(self) -> None:
        """Is this the readout that the settings describe? A Kinetix has two with 16 bit, and one needs 16 times as long for a row. PVCAM knows the time only after a run was
        prepared (its manual), so one is: it waits for a trigger that does not come, and is ended. CHECK"""
        cam = self.cam
        cam.exp_mode, cam.exp_res = self.const.EXT_TRIG_EDGE_RISING, self.const.EXP_RES_ONE_MICROSEC
        cam.start_live(exp_time=1000, buffer_frame_count=2)
        cam.finish()
        said = self._asked(us=lambda: float(cam.get_param(self.const.PARAM_SCAN_LINE_TIME)) / 1000).get("us")  # not every camera tells it
        planned = line_time_us(self.cfg)
        if said and abs(said / planned - 1) > 0.05:
            raise RuntimeError(f"the camera reads a row in {said:.3f} µs, the settings say {planned:g} µs (sensor.line_time_us). They are for another model or mode")

    def _raw_data_only(self) -> None:
        on = []
        for feature in self.cam.post_processing_table:
            for param in self.cam.post_processing_table[feature]:
                if "ENABLED" in param.upper():
                    self.cam.set_post_processing_param(feature, param, 0)
                    if self.cam.get_post_processing_param(feature, param):
                        on.append(feature)
        located = self.const.PARAM_CENTROIDS_ENABLED
        if self.cam.check_param(located):
            self.cam.set_param(located, False)
            if self.cam.get_param(located):
                on.append("PrimeLocate")
        if on:
            raise RuntimeError(f"the camera did not switch off {', '.join(on)}: the frames would not be raw data")

    def configure(self, roi, binning, exposure_s, mode, fps=20.0) -> None:
        self.roi = [int(v) for v in roi]
        self.binning = int(binning)
        self.exposure_s = float(exposure_s)
        self.mode = mode
        self.fps = float(fps)
        if mode == "internal":
            # The camera cannot wait between frames, so the little that is missing to the planned period is exposed too.
            # Light does not change: only a switched LED leaves such a rest (timing.solve). CHECK the rate on the rig:
            # it cannot be asked for, the board measures it from the exposure output
            s = SensorModel.from_config(self.cfg)
            read = s.readout_s(self.roi[3], self.roi[1])
            shortest = (max(self.exposure_s, read) if s.readout_overlap else self.exposure_s + read) + s.frame_overhead_s
            self.exposure_s += max(0.0, 1.0 / self.fps - shortest)
        cam = self.cam
        self._set_readout()
        self._raw_data_only()
        # "Any Row" is up while any row exposes: its rising edge is the exposure start of the frame
        cam.exp_out_mode = self.const.EXPOSE_OUT_ANY_ROW
        # clearing before each exposure costs most of the frame rate (12.6 instead of 33.7 Hz, measured)
        cam.clear_mode = "Never"
        cam.reset_rois()  # otherwise a second region is added
        cam.set_roi(*self.roi)  # sensor pixels, also when binned
        cam.binning = self.binning
        # by number: "Software Edge" has the word edge in its name too
        cam.exp_mode = self.const.EXT_TRIG_EDGE_RISING if mode == "external" else self.const.EXT_TRIG_INTERNAL
        cam.exp_res = self.const.EXP_RES_ONE_MICROSEC
        cam.metadata_enabled = True  # the camera's own frame number

    FANS = {"High": 0, "Medium": 1, "Low": 2}  # 3 is off, only for liquid cooling: not offered

    def cooling(self) -> dict:
        """CHECK on the rig (from FiberQuest, not tried there either). A question during an acquisition can end it."""
        def limits():
            c = self.const
            return tuple(self.cam.get_param(c.PARAM_TEMP_SETPOINT, which) / 100 for which in (c.ATTR_MIN, c.ATTR_MAX))

        def fan():
            now = int(self.cam.fan_speed)
            return next((word for word, n in self.FANS.items() if n == now), "Off")
        out = self._asked(fan=fan, range_c=limits, setpoint_c=lambda: float(self.cam.temp_setpoint),
                          sensor_c=lambda: float(self.cam.temp))
        return {"fans": list(self.FANS), **out} if "fan" in out else out

    def set_fan(self, word) -> None:
        if word not in self.FANS:
            raise ValueError(f"choose {', '.join(self.FANS)}")
        self.cam.fan_speed = self.FANS[word]

    def set_temperature(self, setpoint_c) -> None:
        self.cam.temp_setpoint = float(setpoint_c)  # refused by PyVCAM outside the range of the camera
        self._setpoint = float(setpoint_c)

    def start(self) -> None:
        frame_bytes = 2 * self.frame_shape[0] * self.frame_shape[1]
        n = int(max(16, min(int(self.cfg["sensor"]["fifo_frames"]), self.most_memory // frame_bytes)))
        self.cam.start_live(exp_time=int(round(self.exposure_s * 1e6)), buffer_frame_count=n, reset_frame_counter=True)
        self._running = True
        self._last = time.perf_counter()

    def read(self, timeout_s=0.5):
        if not self._running:
            return None
        try:
            frame, _fps, count = self.cam.poll_frame(timeout_ms=max(1, int(timeout_s * 1000)), oldestFrame=True,
                                                     copyData=True)
        except RuntimeError as error:  # PyVCAM has only this type: the text says what happened
            text = str(error).lower()
            if "timeout" in text:
                return None
            if "not active" in text and (self.mode == "external"
                                         or time.perf_counter() - self._last < FAILED_AFTER_S):
                time.sleep(0.002)  # waits for its next trigger. CHECK: what PVCAM says between triggers
                return None
            raise
        self._last = time.perf_counter()
        meta = frame.get("meta_data")
        # PyVCAM throws the oldest frames away when its buffer is full: a jump in the number shows that.
        # CHECK: with metadata the number is the camera's own, so a frame lost on the way is seen too
        counter = int(meta["frame_header"]["frameNr"]) if meta else int(count)
        ps = meta["frame_header"].get("timestampBofPs") if meta else None  # as FiberQuest reads it
        self.frame_time_s = None if ps is None else ps * 1e-12
        return np.asarray(frame["pixel_data"], dtype=np.uint16), counter

    def stop(self) -> None:
        if self._running:
            self._running = False
            self.cam.finish()

    def close(self) -> None:
        try:
            if self.cam is not None:
                self.stop()
                self.cam.close()
        finally:
            self.cam = None
            if self.pvc is not None:
                self.pvc.uninit_pvcam()
                self.pvc = None
