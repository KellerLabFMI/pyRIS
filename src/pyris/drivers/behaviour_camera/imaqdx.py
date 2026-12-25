"""Cameras through NI-IMAQdx (niimaqdx.dll, part of NI Vision Acquisition Software), as in the LabVIEW program eye_monitor.
The camera has the same name as there: the one in NI MAX, and the size and kind of image that were set there. GigE, USB3 Vision
and DirectShow cameras (The Imaging Source) all work this way.

Not yet run with a camera. Points to check on the setup are marked CHECK. Made for the eye tracker of pull request 42.

The driver has a ring of camera.buffers images. Each image is fetched by its number, so none is left out while the ring is
not full; after that the driver gives a newer one, and the jump of the number shows how many were lost.
"""

from __future__ import annotations

import ctypes
import time
from ctypes import POINTER, byref, c_char, c_char_p, c_double, c_int, c_uint32, c_void_p

import numpy as np

from ...engine.behaviour.device import BehaviourCamera
from ...engine.device import Wire

U32, F64, STRING, ENUM = 0, 2, 3, 4  # IMAQdxValueType
CONTROLLER = 0  # IMAQdxCameraControlMode: this program sets the camera
BY_NUMBER = 2  # IMAQdxBufferNumberMode
TIMEOUT = 0xBFF6901B - 2**32


class _EnumItem(ctypes.Structure):
    _fields_ = [("value", c_uint32), ("reserved", c_uint32), ("name", c_char * 512)]


def load_library():
    try:
        lib = ctypes.CDLL("niimaqdx.dll")
    except (OSError, AttributeError) as error:
        raise RuntimeError(f"NI-IMAQdx (NI Vision Acquisition Software) is not installed on this computer: {error}") from None
    for name, args in (("OpenCamera", [c_char_p, c_int, POINTER(c_uint32)]), ("CloseCamera", [c_uint32]),
                       ("ConfigureAcquisition", [c_uint32, c_uint32, c_uint32]), ("StartAcquisition", [c_uint32]),
                       ("StopAcquisition", [c_uint32]), ("UnconfigureAcquisition", [c_uint32]),
                       ("GetImageData", [c_uint32, c_void_p, c_uint32, c_int, c_uint32, POINTER(c_uint32)]),
                       ("GetAttribute", [c_uint32, c_char_p, c_int, c_void_p]),
                       ("GetAttributeMinimum", [c_uint32, c_char_p, c_int, c_void_p]),
                       ("GetAttributeMaximum", [c_uint32, c_char_p, c_int, c_void_p]),
                       ("GetErrorString", [c_int, c_char_p, c_uint32])):
        f = getattr(lib, f"IMAQdx{name}")
        f.argtypes, f.restype = args, c_int
    lib.IMAQdxSetAttribute.restype = c_int  # takes its value as "...", so without argtypes
    return lib


class ImaqdxCamera(BehaviourCamera):
    driver, title = "imaqdx", "Camera in NI MAX (IMAQdx)"
    wiring = (Wire("camera.name", "Name of the camera in NI MAX", "text", hint="For example cam0"),)
    note = ("Set the size and the kind of its images in NI MAX: 8-bit mono (Mono 8, Y800), YUY2 or UYVY. "
            "Only one program at a time can have the camera")
    lib = None
    session = None
    _running = False

    def _do(self, name, *args) -> int:
        code = getattr(self.lib, f"IMAQdx{name}")(self.session, *args)
        if code < 0 and code != TIMEOUT:  # above 0 are warnings
            raise RuntimeError(f"IMAQdx {name}: {self._words(code)}")
        return code

    def _words(self, code) -> str:
        text = ctypes.create_string_buffer(512)
        self.lib.IMAQdxGetErrorString(code, text, 512)
        return f"{text.value.decode(errors='replace').strip()} ({code & 0xFFFFFFFF:#x})"

    def _get(self, attribute: str, kind=U32, what="GetAttribute"):
        value = {U32: c_uint32, F64: c_double, ENUM: _EnumItem, STRING: c_char * 512}[kind]()
        self._do(what, attribute.encode(), kind, byref(value))
        text = value.name if kind == ENUM else value.value
        return text.decode(errors="replace") if isinstance(text, bytes) else text

    def _set(self, attribute: str, kind: int, value) -> None:
        self._do("SetAttribute", attribute.encode(), c_uint32(kind), {U32: c_uint32, F64: c_double}[kind](value))

    def open(self) -> str:
        name = str(self.cfg["camera"]["name"]).strip()
        if not name:
            raise RuntimeError("No camera is named. Enter its name in NI MAX (for example cam0) on the Settings page.")
        self.lib = load_library()
        session = c_uint32()
        code = self.lib.IMAQdxOpenCamera(name.encode(), CONTROLLER, byref(session))
        if code < 0:
            raise RuntimeError(f"The camera {name} cannot be opened: {self._words(code)}. If NI MAX shows it: does another program use it, or does Windows "
                               "keep desktop apps from the camera (Settings, Privacy, Camera)?")
        self.session = session
        try:
            model = self._model()
            self.check_identity(model or name)
            self.width, self.height = self._get("Width"), self._get("Height")
            self._size = self._get("PayloadSize")
            self._format = self._get("PixelFormat", ENUM)
            self._gray(np.zeros(self._size, np.uint8))  # says now if the format is not known
            if self.cfg["exposure_ms"]:
                self.set_exposure(float(self.cfg["exposure_ms"]))
        except Exception:
            self.close()
            raise
        self.label = f"{model or 'Camera'} ({name}), {self.width} x {self.height}, {self._format}"
        return self.label

    def _model(self) -> str:
        try:
            return self._get("CameraInformation::ModelName", STRING).strip()  # CHECK
        except RuntimeError:
            return ""

    def _gray(self, data: np.ndarray) -> np.ndarray:
        """The image as 8-bit grey values."""
        pixels, words = self.width * self.height, self._format.lower().replace(" ", "")
        shape = (self.height, self.width)
        if len(data) == pixels:
            return data.reshape(shape)
        if len(data) == 2 * pixels and ("yuy2" in words or "yuyv" in words):
            return data[0::2].reshape(shape)
        if len(data) == 2 * pixels and ("uyvy" in words or "yuv422packed" in words):
            return data[1::2].reshape(shape)
        raise RuntimeError(f"Images of the kind {self._format!r} with {len(data) / pixels:g} bytes per pixel cannot be used. "
                           "Set the camera to 8-bit mono (Mono 8, Y800) in NI MAX.")

    def start(self) -> None:
        self._set("AcquisitionAttributes::Timeout", U32, 1000)
        self._do("ConfigureAcquisition", 1, int(self.cfg["camera"]["buffers"]))
        self._running = True
        self._next = 0
        self._data = np.empty(self._size, np.uint8)
        self._do("StartAcquisition")

    def read(self, timeout_s: float = 1.0):
        number = c_uint32()
        code = self._do("GetImageData", self._data.ctypes.data, self._size, BY_NUMBER, self._next, byref(number))
        now = time.perf_counter()
        if code == TIMEOUT:
            return None
        self._next = number.value + 1
        return self._gray(self._data).copy(), number.value, now  # CHECK: not upside down with a DirectShow camera

    def exposure_range(self):
        c = self.cfg["camera"]
        try:
            return tuple(self._get(c["exposure_attribute"], F64, f"GetAttribute{end}") * float(c["exposure_unit_ms"])
                         for end in ("Minimum", "Maximum"))
        except RuntimeError:  # this camera has no such attribute
            return None

    def set_exposure(self, ms: float) -> float:
        c = self.cfg["camera"]
        self._set(c["exposure_attribute"], F64, ms / float(c["exposure_unit_ms"]))
        return self._get(c["exposure_attribute"], F64) * float(c["exposure_unit_ms"])

    def stop(self) -> None:
        if self._running:
            self._running = False
            self._do("StopAcquisition")
            self._do("UnconfigureAcquisition")

    def close(self) -> None:
        if self.session is not None:
            try:
                self.stop()
            finally:
                session, self.session = self.session, None
                self.lib.IMAQdxCloseCamera(session)
