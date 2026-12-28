"""I2C and digital lines of an NI USB-8451 or USB-8452, through NI's own library ni845x.dll (Windows, installed with the NI-845x driver).

The calls are those of NI's header ni845x.h; I2C is set up as in the control script of the UCLA 2P Miniscope (github.com/golshanilab/UCLA_2P_Miniscope).

Not tried on hardware. CHECK on the first one: that a line set as output drives what it is connected to.
"""

from __future__ import annotations

import ctypes
import sys

KHZ = 100


def _library():
    if sys.platform != "win32":
        raise RuntimeError("the NI USB-845x works only on Windows")
    try:
        return ctypes.WinDLL("ni845x.dll")
    except OSError as error:
        raise RuntimeError("the NI-845x driver is not installed (ni845x.dll). It comes from ni.com") from error


class Ni845x:
    """One adapter and one address on its I2C bus."""

    def __init__(self, name: str, address: int):
        self._dll = _library()
        self._device, self._config = ctypes.c_size_t(0), ctypes.c_size_t(0)
        self._call("Open", name.encode("ascii"), ctypes.byref(self._device))
        try:
            self._dll.ni845xSetIoVoltageLevel(self._device, ctypes.c_uint8(33))  # 3.3 V. A USB-8451 has no other and refuses this
            self._dll.ni845xI2cSetPullupEnable(self._device, ctypes.c_uint8(0))  # the head has its own. A USB-8451 has none and may refuse this
            self._call("I2cConfigurationOpen", ctypes.byref(self._config))
            self._call("I2cConfigurationSetClockRate", self._config, ctypes.c_uint16(KHZ))
            self._call("I2cConfigurationSetAddressSize", self._config, ctypes.c_int32(0))  # 7 bits
            self._call("I2cConfigurationSetAddress", self._config, ctypes.c_uint16(address))
        except Exception:
            self.close()
            raise

    def _call(self, name, *args):
        status = getattr(self._dll, f"ni845x{name}")(*args)
        if status < 0:  # above 0: a warning
            words = ctypes.create_string_buffer(1024)
            self._dll.ni845xStatusToString(ctypes.c_int32(status), ctypes.c_uint32(len(words)), words)
            raise RuntimeError(f"NI USB-845x: {words.value.decode('ascii', 'replace').strip() or 'error'} ({status}, {name})")

    def write(self, *data: int) -> None:
        self._call("I2cWrite", self._device, self._config, ctypes.c_uint32(len(data)), (ctypes.c_uint8 * len(data))(*data))

    def as_output(self, line: int) -> None:
        """Line of port 0, driven high and low. The others stay inputs."""
        self._call("DioSetDriverType", self._device, ctypes.c_uint8(0), ctypes.c_uint8(1))  # push-pull
        self._call("DioSetPortLineDirectionMap", self._device, ctypes.c_uint8(0), ctypes.c_uint8(1 << line))

    def set_line(self, line: int, high: bool) -> None:
        self._call("DioWriteLine", self._device, ctypes.c_uint8(0), ctypes.c_uint8(line), ctypes.c_int32(int(high)))

    def line(self, line: int) -> bool:
        level = ctypes.c_int32(0)
        self._call("DioReadLine", self._device, ctypes.c_uint8(0), ctypes.c_uint8(line), ctypes.byref(level))
        return bool(level.value)

    def close(self) -> None:
        if self._config:
            self._dll.ni845xI2cConfigurationClose(self._config)
        if self._device:
            self._dll.ni845xClose(self._device)
        self._config, self._device = ctypes.c_size_t(0), ctypes.c_size_t(0)
