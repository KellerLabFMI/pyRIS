"""Thorlabs power meters (PM100D, PM100USB, PM101, PM16, PM400 and others) over the library TLPM of Thorlabs.

The library comes with their program Optical Power Monitor. The meter has to be in the driver mode TLPM, which that program sets
(Power Meter Driver Switcher); in the mode NI-VISA it is not found. Only one program can use the meter at a time.

Not yet run with a meter. CHECK there: that it is found, that the reading is the one on its display, and that the wavelengths of the sensor are
those on its data sheet.
"""

import ctypes
import math
import os
from ctypes import byref, c_double, c_int16, c_int32, c_uint16, c_uint32, create_string_buffer

from ...engine.device import Wire
from ...engine.twophoton.devices import PowerMeter

LOWEST, HIGHEST = 1, 2  # which value of a setting is asked for (TLPM_ATTR_MIN_VAL, TLPM_ATTR_MAX_VAL)


class ThorlabsMeter(PowerMeter):
    driver, title = "thorlabs", "Thorlabs power meter"
    wiring = (Wire("power_meter.sensor_max_mw", "Most that its sensor takes (mW)", "number", needed=False),
              Wire("power_meter.serial", "Serial number of the power meter", "serial", needed=False, hint="Only if there are several"))
    match = ""  # part of the serial number or model, if there are several
    dll, session = None, None

    def open(self):
        file = str(self.d["library"])
        if not os.path.exists(file):
            raise RuntimeError(f"{file} is not there: install the program Optical Power Monitor of Thorlabs, or enter the readings by hand")
        self.dll = ctypes.CDLL(file)
        self.session = c_uint32(0)
        n = c_uint32(0)
        self._call("findRsrc", byref(n))
        names = []
        for i in range(n.value):
            name = create_string_buffer(1024)
            self._call("getRsrcName", c_uint32(i), name)
            names.append(name.value.decode("latin-1"))
        wanted = [x for x in names if self.match.lower() in x.lower() and str(self.d["serial"]).lower() in x.lower()]
        if not wanted:
            raise RuntimeError("no Thorlabs power meter found" + (f" with {self.d['serial']}, only {', '.join(names)}" if names else
                               ". Is it switched on, in the driver mode TLPM, and not in use by another program?"))
        if len(wanted) > 1:
            raise RuntimeError(f"{len(wanted)} power meters found ({', '.join(wanted)}): enter the serial number of one (power_meter.serial)")
        self._call("init", wanted[0].encode("latin-1"), c_uint16(1), c_uint16(0), byref(self.session))
        self.connected = True
        self._call("setPowerUnit", c_int16(0))  # W
        self._call("setPowerAutoRange", c_uint16(1))
        name, serial, words = (create_string_buffer(1024) for _ in range(3))
        kind, sub, flags = c_int16(), c_int16(), c_int16()
        self._call("getSensorInfo", name, serial, words, byref(kind), byref(sub), byref(flags))
        self.label = f"{wanted[0].split('::')[-2] if '::' in wanted[0] else wanted[0]}, sensor {name.value.decode('latin-1')} " \
                     f"{serial.value.decode('latin-1')}".strip()
        top = c_double()
        self._call("getPowerRange", c_int16(HIGHEST), byref(top))
        self.max_mw = 1000 * top.value if 0 < top.value < 1e3 else None
        self.nm_range = self._wavelengths()

    def _wavelengths(self):
        """Those of the sensor; None if the meter does not tell them: then they are entered."""
        ends = []
        for which in (LOWEST, HIGHEST):
            nm = c_double()
            try:
                self._call("getWavelength", c_int16(which), byref(nm))
            except RuntimeError:
                return None
            ends.append(nm.value)
        return tuple(ends) if 0 < ends[0] < ends[1] else None

    def _call(self, name, *args):
        f = getattr(self.dll, f"TLPM_{name}")
        f.restype = c_int32
        status = f(*args) if name == "init" else f(self.session, *args)
        if status < 0:
            words = create_string_buffer(1024)
            self.dll.TLPM_errorMessage(self.session, c_int32(status), words)
            raise RuntimeError(f"the power meter: {words.value.decode('latin-1') or status}")

    def set_wavelength(self, nm):
        self._call("setWavelength", c_double(float(nm)))

    def read_mw(self):
        watts = c_double()
        self._call("measPower", byref(watts))
        if not math.isfinite(watts.value) or abs(watts.value) > 1e3:  # the meter gives 9.9e37 above its range
            raise RuntimeError("the power meter is above its range")
        return 1000 * watts.value

    def close(self):
        super().close()
        if self.dll is not None and self.session is not None and self.session.value:
            self.dll.TLPM_close(self.session)
            self.session = c_uint32(0)
