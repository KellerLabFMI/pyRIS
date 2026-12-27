"""Settings that a USB camera has beyond the usual ones (the "extension unit" of the USB video class), read and written while another library takes its images.
Windows only, without a package: the camera is opened a second time, only to talk to it. Not yet tried with a real one.

Used by drivers/camera/miniscope.py."""

from __future__ import annotations

import ctypes
import sys
import uuid

IOCTL_KS_PROPERTY = 0x002F0003
GET, SET, TOPOLOGY = 0x1, 0x2, 0x10000000
READ_WRITE, SHARE_BOTH, OPEN_EXISTING = 0xC0000000, 0x3, 3
NODES = range(16)  # the unit is one of the nodes of the camera; which one is found by asking


class _Property(ctypes.Structure):
    _fields_ = [("unit", ctypes.c_ubyte * 16), ("id", ctypes.c_uint32), ("flags", ctypes.c_uint32), ("node", ctypes.c_uint32), ("reserved", ctypes.c_uint32)]


class ExtensionUnit:
    """ExtensionUnit.find() gives None if the camera has no such unit."""

    def __init__(self, path: str, unit: str):
        """path: of the camera, as Windows lists it. unit: its GUID. Raises OSError if the camera cannot be opened."""
        self._unit, self.node = (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(unit).bytes_le), 0
        k = self._k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
        k.CreateFileW.restype = ctypes.c_void_p
        k.DeviceIoControl.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32,
                                      ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        self._file = k.CreateFileW(path, READ_WRITE, SHARE_BOTH, None, OPEN_EXISTING, 0, None)
        if self._file in (None, ctypes.c_void_p(-1).value):
            self._file = None
            raise ctypes.WinError(ctypes.get_last_error())

    @classmethod
    def find(cls, path: str, unit: str, control: int, size: int):
        """(the unit, what its setting `control` of `size` bytes is), or (None, b"") if this camera has no such unit."""
        if sys.platform != "win32":
            return None, b""
        found = cls(path, unit)
        for found.node in NODES:
            try:
                return found, found.read(control, size)
            except OSError:
                pass
        found.close()
        return None, b""

    def read(self, control: int, size: int) -> bytes:
        data = (ctypes.c_ubyte * size)()
        got = self._ask(control, GET, data)
        if got != size:
            raise OSError(f"{got} bytes instead of {size}")
        return bytes(data)

    def write(self, control: int, data: bytes) -> None:
        self._ask(control, SET, (ctypes.c_ubyte * len(data)).from_buffer_copy(data))

    def _ask(self, control: int, flag: int, data) -> int:
        what, got = _Property(self._unit, control, flag | TOPOLOGY, self.node, 0), ctypes.c_uint32()
        if not self._k.DeviceIoControl(self._file, IOCTL_KS_PROPERTY, ctypes.byref(what), ctypes.sizeof(what), data, len(data), ctypes.byref(got), None):
            raise ctypes.WinError(ctypes.get_last_error())
        return got.value

    def close(self) -> None:
        if self._file is not None:
            self._k.CloseHandle(self._file)
            self._file = None
