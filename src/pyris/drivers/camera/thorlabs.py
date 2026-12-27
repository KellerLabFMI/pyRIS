"""Thorlabs scientific cameras (Kiralux CS135MU, CS235MU, CS505MU; Quantalux CS2100M) through the library of Thorlabs, thorlabs_tsi_camera_sdk. It comes with
their program ThorCam, and with their Scientific Camera Interfaces.

Checked against Micro-Manager (adapter TSI) and pylablib (Thorlabs/TLCamera), which run these cameras with the same calls, and Thorlabs' user manual of the
compact scientific cameras. The two waits (WAKE_S, REST_S) are pylablib's: it found the library more stable with them.

Raw data: the correction of hot pixels is off and the gain is the lowest one, unless the user has chosen something else. The black level is left as it is in the camera.

The Kiralux cameras have a global shutter: all rows expose together. pyRIS plans them like a rolling shutter, row after row. The images are right, but with
lights in turn the camera could be faster.

Not yet run with a real one. CHECK there: that the first frame belongs to the first trigger; that the numbers of the frames start at 1 and have a gap where one was
lost; what a binned pixel is (sum or mean), and at which count it is full; the exposure output of the Quantalux, whose rows do not expose together.
"""

from __future__ import annotations

import ctypes
import os
import sys
import time
from ctypes import POINTER, byref, c_char_p, c_double, c_int, c_longlong, c_ubyte, c_uint, c_ushort, c_void_p
from pathlib import Path

import numpy as np

from ...engine.config import camera_timed, pixel_bits
from ...engine.device import Need
from ..checked_camera import CheckedCamera, ring_frames, same_serial

LIBRARY = "thorlabs_tsi_camera_sdk.dll"
FOLDERS = (r"Thorlabs\Scientific Imaging\ThorCam",
           r"Thorlabs\Scientific Imaging\Scientific Camera Support\Scientific Camera Interfaces\SDK\Native Toolkit\dlls\Native_64_lib")
# of the library's header
SOFTWARE, HARDWARE = 0, 1  # what starts a frame
RISING, MONOCHROME, FASTEST_RATE = 0, 0, 3  # 3: 50 frames per second instead of 30 (only the Quantalux has a choice)
SHORTEST_PULSE_US = 100  # for the trigger input, says the manual
WAKE_S, REST_S = 0.05, 0.2  # between arming and the software trigger; before the camera is disarmed
POLL_MS = 50

_i, _d, _l = POINTER(c_int), POINTER(c_double), POINTER(c_longlong)
CALLS = {"open_sdk": (), "close_sdk": (), "discover_available_cameras": (c_char_p, c_int), "open_camera": (c_char_p, POINTER(c_void_p)), "close_camera": (c_void_p,),
         "get_model": (c_void_p, c_char_p, c_int), "get_camera_sensor_type": (c_void_p, _i), "get_bit_depth": (c_void_p, _i),
         "get_sensor_width": (c_void_p, _i), "get_sensor_height": (c_void_p, _i), "get_sensor_readout_time": (c_void_p, _i), "get_frame_time": (c_void_p, _i),
         "set_is_hot_pixel_correction_enabled": (c_void_p, c_int), "get_is_hot_pixel_correction_enabled": (c_void_p, _i),
         "get_gain_range": (c_void_p, _i, _i), "get_gain": (c_void_p, _i), "set_gain": (c_void_p, c_int),
         "convert_decibels_to_gain": (c_void_p, c_double, _i),
         "get_is_data_rate_supported": (c_void_p, c_int, _i), "set_data_rate": (c_void_p, c_int),
         "get_is_led_supported": (c_void_p, _i), "set_is_led_on": (c_void_p, c_int),
         "get_is_eep_supported": (c_void_p, _i), "set_is_eep_enabled": (c_void_p, c_int),
         "set_binx": (c_void_p, c_int), "get_binx": (c_void_p, _i), "set_biny": (c_void_p, c_int), "get_biny": (c_void_p, _i),
         "set_roi": (c_void_p, c_int, c_int, c_int, c_int), "get_roi": (c_void_p, _i, _i, _i, _i),
         "get_image_width": (c_void_p, _i), "get_image_height": (c_void_p, _i),
         "set_exposure_time": (c_void_p, c_longlong), "get_exposure_time": (c_void_p, _l),
         "set_operation_mode": (c_void_p, c_int), "get_operation_mode": (c_void_p, _i),
         "set_trigger_polarity": (c_void_p, c_int), "get_trigger_polarity": (c_void_p, _i),
         "get_frame_rate_control_value_range": (c_void_p, _d, _d), "set_is_frame_rate_control_enabled": (c_void_p, c_int),
         "set_frame_rate_control_value": (c_void_p, c_double), "get_frame_rate_control_value": (c_void_p, _d),
         "set_frames_per_trigger_zero_for_unlimited": (c_void_p, c_uint), "set_image_poll_timeout": (c_void_p, c_int),
         "arm": (c_void_p, c_int), "disarm": (c_void_p,), "issue_software_trigger": (c_void_p,),
         "get_pending_frame_or_null": (c_void_p, POINTER(POINTER(c_ushort)), _i, POINTER(POINTER(c_ubyte)), _i)}


def load_library():
    if sys.platform != "win32":
        raise RuntimeError("Thorlabs cameras work only on Windows")
    program_files = os.environ.get("PROGRAMFILES", r"C:\Program Files")
    for folder in (Path(program_files) / f for f in FOLDERS):
        if (folder / LIBRARY).is_file():
            os.add_dll_directory(str(folder))
            os.environ["PATH"] = f"{folder}{os.pathsep}{os.environ['PATH']}"  # it loads others itself, in the old way
            return ctypes.CDLL(str(folder / LIBRARY))
    raise RuntimeError(f"{LIBRARY} was not found: install the program ThorCam of Thorlabs")


class ThorlabsCamera(CheckedCamera):
    driver, title = "thorlabs", "Thorlabs scientific camera"
    name = "Thorlabs"
    most_memory = 2.0e9  # the library takes no more (pylablib)
    needs = (Need(f"A trigger pulse of more than {SHORTEST_PULSE_US} µs: this camera may miss shorter ones.",
                  lambda cfg, beside: float(cfg["board"]["trigger_pulse_us"]) > SHORTEST_PULSE_US, applies=lambda cfg: not camera_timed(cfg),
                  fix=(("board", "trigger_pulse_us"), 200, "Set 200 µs")),)

    def __init__(self, cfg: dict, index: int, **_):
        super().__init__(cfg, index)
        self.lib = self.cam = None
        self._armed = False

    # ------------------------------------------------------------------ calls
    def _call(self, name: str, *args) -> None:
        call = getattr(self.lib, f"tl_camera_{name}")
        call.restype, call.argtypes = c_int, CALLS[name]
        if code := call(*args):
            said = self.lib.tl_camera_get_last_error
            said.restype, said.argtypes = c_char_p, ()
            raise RuntimeError(f"the camera refused {name.replace('_', ' ')}: {(said() or b'').decode('latin-1').strip() or 'no reason given'} (error {code})")

    def _get(self, name: str, *before, n: int = 1):
        """One number, or n of them, as the library has them."""
        kinds = [k._type_ for k in CALLS[f"get_{name}"][-n:]]
        out = [k() for k in kinds]
        self._call(f"get_{name}", self.cam, *before, *(byref(o) for o in out))
        return out[0].value if n == 1 else tuple(o.value for o in out)

    def _set(self, name: str, value, read_back: str = "") -> None:
        self._call(f"set_{name}", self.cam, value)
        if (got := self._get(read_back or name)) != value:
            raise RuntimeError(f"the camera did not take {value} for {name.replace('_', ' ')}, it has {got}")

    # ------------------------------------------------------------------ the camera
    def _serials(self) -> list[str]:
        text = ctypes.create_string_buffer(4096)
        self._call("discover_available_cameras", text, len(text))
        return text.value.decode("latin-1").split()

    def open(self) -> dict:
        self.lib = load_library()
        self._call("open_sdk")
        found, wanted = self._serials(), self.cam_cfg.get("serial")
        fitting = [s for s in found if same_serial(wanted, s)]
        if not fitting:
            raise RuntimeError(f"no {self.title}" + (f" with the serial number {wanted}" if wanted else "") + " found" + (f", only {', '.join(found)}" if found else
                               ". Is it in use by another program?"))
        if len(fitting) > 1:
            raise RuntimeError(f"{len(fitting)} Thorlabs cameras found ({', '.join(fitting)}): enter the serial number of one")
        cam = c_void_p()
        self._call("open_camera", fitting[0].encode("latin-1"), byref(cam))
        self.cam = cam
        text = ctypes.create_string_buffer(4096)
        self._call("get_model", self.cam, text, len(text))
        model = text.value.decode("latin-1").strip()
        self.check_identity(model)
        if self._get("camera_sensor_type") != MONOCHROME:
            raise RuntimeError(f"{model} is a colour or polarisation camera: its pixels cannot be used as they are")
        size = self._get("sensor_width"), self._get("sensor_height")
        self.check_size(model, size)
        bits, known = self._get("bit_depth"), pixel_bits(self.cfg)
        if bits != known:
            raise RuntimeError(f"{model} has {bits} bits per pixel, the settings say {known} (sensor.bits)")
        self._call("disarm", self.cam)  # after a crash it can still be armed (Micro-Manager)
        if self._get("is_data_rate_supported", FASTEST_RATE):
            self._call("set_data_rate", self.cam, FASTEST_RATE)
        self._set("is_hot_pixel_correction_enabled", int(bool(self.sensor.get("hot_pixels"))))
        self._set("gain", self._gain())
        if self._get("is_led_supported"):
            self._call("set_is_led_on", self.cam, 0)  # so that the rig stays dark
        if self._get("is_eep_supported"):
            self._call("set_is_eep_enabled", self.cam, 0)  # else the exposure output is up only while all rows expose
        self._region(0, 0, *size, 1)
        self.line_s = self._get("sensor_readout_time") * 1e-9 / size[1] or self.line_s
        info = {"model": f"Thorlabs {model}", "sensor": size, "line_time_s": self.line_s, "serial": fitting[0]}
        if self.exposure_is_read:
            info["exposure_output"] = "STROBE_OUT (up while it exposes)"
        return info

    def _gain(self) -> int:
        """The camera counts its gain in steps of its own."""
        (low, high), wanted = self._get("gain_range", n=2), float(self.sensor.get("gain_db") or 0)
        if not wanted:
            return low
        step = c_int()
        self._call("convert_decibels_to_gain", self.cam, wanted, byref(step))
        if not low <= step.value <= high:
            raise RuntimeError(f"the camera cannot amplify by {wanted:g} dB")
        return step.value

    def _region(self, x0, y0, w, h, binning) -> None:
        for axis in ("binx", "biny"):
            self._set(axis, binning)
        self._call("set_roi", self.cam, x0, y0, x0 + w - 1, y0 + h - 1)  # the last column and row belong to it
        got, image = self._get("roi", n=4), (self._get("image_width"), self._get("image_height"))
        if got != (x0, y0, x0 + w - 1, y0 + h - 1) or image != (w // binning, h // binning):
            raise RuntimeError(f"the camera does not take this region: it set columns {got[0]} to {got[2]}, rows {got[1]} to {got[3]}, images of {image[0]} x {image[1]}")

    def configure(self, roi, binning, exposure_s, mode, fps=20.0) -> None:
        self.roi = [int(v) for v in roi]
        self.binning = int(binning)
        self.exposure_s = float(exposure_s)
        self.mode = mode
        self.fps = float(fps)
        self.period_s = None
        self._region(*self.roi, self.binning)
        self._call("set_exposure_time", self.cam, round(self.exposure_s * 1e6))
        self.check_set("exposure", self.exposure_s, self._get("exposure_time") * 1e-6)
        self.check_readout(self._get("sensor_readout_time") * 1e-9)
        low, high = self._get("frame_rate_control_value_range", n=2)  # 0, 0: it cannot wait between frames
        if high:
            self._call("set_is_frame_rate_control_enabled", self.cam, 0)
        if mode == "external":
            pulse = float(self.cfg["board"]["trigger_pulse_us"])
            if pulse <= SHORTEST_PULSE_US:
                raise RuntimeError(f"the trigger pulse of the board lasts {pulse:g} µs, and this camera may miss pulses of {SHORTEST_PULSE_US} µs or less. "
                                   'Set "Camera trigger pulse" to 200 µs (Settings, Board)')
            self._set("operation_mode", HARDWARE)
            self._set("trigger_polarity", RISING)
            self._call("set_frames_per_trigger_zero_for_unlimited", self.cam, 1)
            self.check_rate(self._get("frame_time") * 1e-6)  # after this it takes the next trigger
            return
        self._set("operation_mode", SOFTWARE)
        self._call("set_frames_per_trigger_zero_for_unlimited", self.cam, 0)
        self.check_rate(self._get("frame_time") * 1e-6)
        if high:
            self._call("set_is_frame_rate_control_enabled", self.cam, 1)
            self._call("set_frame_rate_control_value", self.cam, min(max(self.fps, low), high))
            self.period_s = 1 / self._get("frame_rate_control_value")
        else:
            self.period_s = self._get("frame_time") * 1e-6

    def start(self) -> None:
        self._call("set_image_poll_timeout", self.cam, POLL_MS)
        self._call("arm", self.cam, ring_frames(self))
        self._armed = True
        if self.mode != "external":
            time.sleep(WAKE_S)
            self._call("issue_software_trigger", self.cam)

    def read(self, timeout_s=0.5):
        end = time.perf_counter() + timeout_s
        pixels, count, about, size = POINTER(c_ushort)(), c_int(), POINTER(c_ubyte)(), c_int()
        while True:
            self._call("get_pending_frame_or_null", self.cam, byref(pixels), byref(count), byref(about), byref(size))
            if pixels:
                return np.ctypeslib.as_array(pixels, shape=self.frame_shape).copy(), count.value  # the library uses its memory again
            if time.perf_counter() > end:
                return None

    def stop(self) -> None:
        if self._armed:
            self._armed = False
            time.sleep(REST_S)
            self._call("disarm", self.cam)

    def close(self) -> None:
        try:
            if self.cam is not None:
                try:
                    self.stop()
                finally:
                    cam, self.cam = self.cam, None
                    self._call("close_camera", cam)
        finally:
            if self.lib is not None:
                self._call("close_sdk")
                self.lib = None
