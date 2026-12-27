"""The makers' libraries of Hamamatsu and Andor cameras, imitated below pylablib, so that the tests go through its real code.

They keep to the rules that matter for a driver: what may be set, how values are rounded, what comes with a frame. They cannot show that a real camera
does the same.
"""

from __future__ import annotations

import ctypes
import time
from types import SimpleNamespace

import numpy as np

READ, WRITE, MODE, LONG, REAL = 0x10000, 0x20000, 1, 2, 3


class Dcam:
    """Hamamatsu's DCAM-API with one ORCA-Flash4.0 per serial number. Frames are made with give()."""

    def __init__(self, module, serials=("S/N: 001234",), model="C13440-20CU"):
        self.lib_error = module.dcamapi4_lib.DCAMLibError
        self.err = module.dcamapi4_lib.DCAMERR
        self.status = module.dcamapi4_lib.DCAMCAP_STATUS
        self.strings = module.dcamapi4_lib.DCAM_IDSTR
        self.serials, self.model = serials, model
        self.opened, self.busy_times = set(), 0
        self.lines = {1.0: 32.4812e-6, 2.0: 9.74436e-6}  # s for a row at each speed
        self.log = []  # (property, value) in the order in which they were set
        self.running, self.buffers, self.frames = False, 0, []
        self.pairs = False  # reads two rows at a time from the top, not both halves from the middle
        both = READ | WRITE
        full = [2048.0]
        self.props = {  # number: [name, flags, lowest, highest, step, value, values that a mode has]
            0x00400110: ["READOUT SPEED", both | LONG, 1, 2, 1, 1.0, None],
            0x00470010: ["DEFECT CORRECT MODE", both | MODE, 1, 2, 1, 2.0, (1, 2)],
            0x00400210: ["SENSOR MODE", both | MODE, 1, 12, 1, 12.0, (1, 12)],  # as a program for a light sheet leaves it
            0x001F0300: ["TRIGGER GLOBAL EXPOSURE", both | MODE, 3, 5, 1, 5.0, (3, 5)],
            0x00100110: ["TRIGGER SOURCE", both | MODE, 1, 4, 1, 1.0, (1, 2, 3, 4)],
            0x00100120: ["TRIGGER ACTIVE", both | MODE, 1, 3, 1, 2.0, (1, 2, 3)],
            0x00100210: ["TRIGGER MODE", both | MODE, 1, 6, 1, 6.0, (1, 6)],
            0x00100220: ["TRIGGER POLARITY", both | MODE, 1, 2, 1, 1.0, (1, 2)],
            0x00100260: ["TRIGGER DELAY", both | REAL, 0, 10, 1e-6, 0.002, None],
            0x001F0110: ["EXPOSURE TIME", both | REAL, 0.001, 10, 0, 0.01, None],
            0x00403820: ["INTERNAL FRAME INTERVAL", both | REAL, 0.001, 10, 0, 0.01, None],
            0x00403850: ["INTERNAL LINE INTERVAL", READ | REAL, 0, 1, 0, 9.74436e-6, None],
            0x00403010: ["TIMING READOUT TIME", READ | REAL, 0, 1, 0, 0.0, None],
            0x00403050: ["TIMING MIN TRIGGER INTERVAL", READ | REAL, 0, 1, 0, 0.0, None],
            0x00420130: ["BIT PER CHANNEL", both | LONG, 8, 16, 4, 12.0, None],
            0x00420270: ["IMAGE PIXEL TYPE", both | MODE, 1, 2, 1, 1.0, (1, 2)],
            0x001C0160: ["OUTPUT TRIGGER KIND[0]", both | MODE, 1, 6, 1, 1.0, (1, 2, 3, 4, 6)],
            0x001C0120: ["OUTPUT TRIGGER POLARITY[0]", both | MODE, 1, 2, 1, 1.0, (1, 2)],
            0x00410A20: ["FRAMESTAMP PRODUCER", READ | MODE, 1, 5, 1, 5.0, (1, 2, 3, 4, 5)],
            0x00402150: ["SUBARRAY MODE", both | MODE, 1, 2, 1, 1.0, (1, 2)],
            0x00402110: ["SUBARRAY HPOS", both | LONG, 0, 2044, 4, 0.0, None],
            0x00402120: ["SUBARRAY HSIZE", both | LONG, 4, full[0], 4, 2048.0, None],
            0x00402130: ["SUBARRAY VPOS", both | LONG, 0, 2044, 4, 0.0, None],
            0x00402140: ["SUBARRAY VSIZE", both | LONG, 4, full[0], 4, 2048.0, None],
            0x00401110: ["BINNING", both | MODE, 1, 4, 1, 1.0, (1, 2, 4)],
            0x00420210: ["IMAGE WIDTH", READ | LONG, 4, 2048, 4, 2048.0, None],
            0x00420220: ["IMAGE HEIGHT", READ | LONG, 4, 2048, 4, 2048.0, None],
        }

    def make_quest(self):
        """As in Hamamatsu's list of the properties of the C15550-20UP: two rows at a time, and photon numbers with a speed of their own."""
        self.model, self.pairs, self.lines = "C15550-20UP", True, {1.0: 172.8e-6, 2.0: 7.2e-6}
        for number, size in ((0x00402120, 4096), (0x00402140, 2304), (0x00420210, 4096), (0x00420220, 2304)):
            self.props[number][3] = self.props[number][5] = float(size)
        self.props[0x00400210][3], self.props[0x00400210][6] = 18, (1, 12, 18)
        self.props[0x001F0110][2] = 7.2e-6

    def make_lt(self):
        """An ORCA-Flash4.0 LT has one sensor mode, does not tell its time per row, and has no output for any row."""
        self.model = "C11440-42U40"
        self.props[0x00400210][1:] = [READ | MODE, 1, 1, 1, 1.0, (1,)]
        self.props[0x001C0160][6] = (1, 2, 3, 4, 5)

    def install(self, monkeypatch, lib):
        for name in dir(self):
            if name.startswith("dcam"):
                monkeypatch.setattr(lib, name, getattr(self, name), raising=False)
        monkeypatch.setattr(lib, "initlib", lambda: None)

    def fail(self, what, code):
        raise self.lib_error(what, code)

    def value(self, name):
        return next(p[5] for p in self.props.values() if p[0] == name)

    def _follow(self):
        p = {v[0]: v for v in self.props.values()}
        p["INTERNAL LINE INTERVAL"][5] = self.lines[p["READOUT SPEED"][5]]
        rows = p["SUBARRAY VSIZE"][5]
        top = p["SUBARRAY VPOS"][5]
        half = rows / 2 if self.pairs else min(rows, max(1024 - top, top + rows - 1024))
        read = half * p["INTERNAL LINE INTERVAL"][5]
        p["TIMING READOUT TIME"][5] = read
        p["TIMING MIN TRIGGER INTERVAL"][5] = p["EXPOSURE TIME"][5] + read + 10 * p["INTERNAL LINE INTERVAL"][5]
        p["IMAGE WIDTH"][5] = p["SUBARRAY HSIZE"][5] // p["BINNING"][5]
        p["IMAGE HEIGHT"][5] = rows // p["BINNING"][5]

    # --- what pylablib calls ----------------------------------------
    def dcamapi_init(self):
        return len(self.serials)

    def dcamapi_uninit(self): ...

    def dcamdev_open(self, k):
        if self.busy_times:
            self.busy_times -= 1
            self.fail("dcamdev_open", self.err.DCAMERR_BUSY)
        self.opened.add(k)
        self._follow()
        return k + 100

    def dcamdev_close(self, h):
        self.opened.discard(h - 100)

    def dcamdev_getstring(self, h, what):
        s = self.strings
        return {s.DCAM_IDSTR_VENDOR: b"Hamamatsu", s.DCAM_IDSTR_MODEL: self.model.encode(), s.DCAM_IDSTR_CAMERAID: self.serials[h - 100].encode()}.get(what, b"1")

    def dcamwait_open(self, _h):
        return SimpleNamespace(hwait=1)

    def dcamwait_close(self, _w): ...

    def dcamprop_getallids(self, _h, _option):
        return list(self.props)

    def _of(self, number):
        return self.props[number] if number in self.props else self.fail("dcamprop", self.err.DCAMERR_INVALIDPROPERTYID)

    def dcamprop_getname(self, _h, number):
        return self._of(number)[0].encode()

    def dcamprop_getattr(self, _h, number):
        _, flags, low, high, step, _, _ = self._of(number)
        return SimpleNamespace(valuemin=low, valuemax=high, valuestep=step, valuedefault=low, iUnit=0, attribute=flags)

    def dcamprop_getvalue(self, _h, number):
        return self._of(number)[5]

    def dcamprop_getvaluetext(self, _h, number, value):
        p = self._of(number)
        return f"{p[0]} {value}".encode() if p[6] and value in p[6] else self.fail("dcamprop_getvaluetext", self.err.DCAMERR_INVALIDVALUE)

    def dcamprop_setgetvalue(self, _h, number, value, option=0):
        p = self._of(number)
        if not p[1] & WRITE:
            self.fail("dcamprop_setgetvalue", self.err.DCAMERR_NOTWRITABLE)
        if self.buffers and p[0].startswith(("SUBARRAY", "BINNING", "IMAGE", "BIT")):
            self.fail("dcamprop_setgetvalue", self.err.DCAMERR_BUSY)  # not while there is memory for images
        if not p[2] <= value <= p[3] or p[6] and value not in p[6]:
            self.fail("dcamprop_setgetvalue", self.err.DCAMERR_INVALIDVALUE)
        p[5] = float(value)
        self.log.append((p[0], float(value)))
        self._follow()
        return p[5]

    def dcambuf_alloc(self, _h, n):
        self.buffers = n

    def dcambuf_release(self, _h, _kind):
        self.buffers = 0

    def dcamcap_start(self, _h, _mode):
        self.running, self.frames = True, []

    def dcamcap_stop(self, _h):
        self.running = False

    def dcamcap_status(self, _h):
        return self.status.DCAMCAP_STATUS_BUSY if self.running else self.status.DCAMCAP_STATUS_READY

    def dcamcap_transferinfo(self, _h, _kind):
        return (len(self.frames) - 1) % max(1, self.buffers), len(self.frames)

    def dcamwait_start(self, _w, _mask, timeout):
        time.sleep(timeout / 1000)
        self.fail("dcamwait_start", self.err.DCAMERR_TIMEOUT)

    def dcambuf_lockframe(self, _h, k):
        n = max(i for i in range(len(self.frames)) if i % self.buffers == k)
        image, stamp = self.frames[n]
        return SimpleNamespace(left=0, top=0, framestamp=stamp, timestamp=(0, n), camerastamp=stamp, type=2, bpp=image.itemsize, btot=image.nbytes,
                               buf=image.ctypes.data, width=image.shape[1], height=image.shape[0])

    def give(self, stamp, dtype=np.uint16):
        shape = int(self.value("IMAGE HEIGHT")), int(self.value("IMAGE WIDTH"))
        image = np.arange(shape[0] * shape[1], dtype=np.uint32).reshape(shape).astype(dtype) + dtype(stamp % 7)
        self.frames.append((image, stamp))
        return image


class Sdk3:
    """Andor's SDK3 with a Zyla 4.2 or 5.5, and the two simulated cameras that it always has. Frames are made with give()."""

    def __init__(self, module, sdk3, gain="SimplePreAmpGainControl"):
        self.error, self.codes = module.AndorSDK3LibError, module.AT_ERR
        self.manager = sdk3.AndorSDK3Camera.BufferManager
        self.log, self.opened, self.taken, self.buffers, self.used = [], set(), 0, [], 0
        self.on_overflow, self.from_top = None, False
        gains = ["12-bit (high well capacity)", "12-bit (low noise)", "16-bit (low noise & high well capacity)"]
        self.rows_s = {"216 MHz": 24e-6, "540 MHz": 9.6e-6}
        self.f = {  # name: [kind, value, lowest, highest or list of values, may it be set]
            "CameraName": ["str", "Zyla"], "CameraModel": ["str", "ZYLA-4.2P-USB3"], "SerialNumber": ["str", "VSC-01234"], "FirmwareVersion": ["str", "1"],
            "SensorWidth": ["int", 2048], "SensorHeight": ["int", 2048],
            "AOIWidth": ["int", 2048, 25, 2048, True], "AOIHeight": ["int", 2048, 8, 2048, True],
            "AOILeft": ["int", 1, 1, 2024, True], "AOITop": ["int", 1, 1, 2041, True],
            "AOIHBin": ["int", 1, 1, 64, True], "AOIVBin": ["int", 1, 1, 64, True], "AOIStride": ["int", 4096], "ImageSizeBytes": ["int", 8388608],
            "FrameCount": ["int", 1, 1, 2147483647, True],
            "BytesPerPixel": ["float", 2.0], "ExposureTime": ["float", 0.01, 9e-6, 30.0, True], "FrameRate": ["float", 10.0, 0.01, 49.0, True],
            "ReadoutTime": ["float", 0.0], "RowReadTime": ["float", 9.6e-6], "MaxInterfaceTransferRate": ["float", 40.0],
            "SensorCooling": ["bool", False, 0, 1, True], "MetadataEnable": ["bool", True, 0, 1, True], "Overlap": ["bool", True, 0, 1, True],
            "SpuriousNoiseFilter": ["bool", True, 0, 1, True], "StaticBlemishCorrection": ["bool", True, 0, 1, True],
            "RollingShutterGlobalClear": ["bool", True, 0, 1, True], "CameraAcquiring": ["bool", False], "EventEnable": ["bool", False, 0, 1, True],
            "EventSelector": ["enum", 0, 0, ["ExposureEndEvent", "BufferOverflowEvent"], True],
            "ElectronicShutteringMode": ["enum", 1, 0, ["Rolling", "Global"], True],
            gain: ["enum", 0, 0, gains, True],
            "PixelEncoding": ["enum", 0, 0, ["Mono12", "Mono12Packed", "Mono16", "Mono32"], True],
            "SensorReadoutMode": ["enum", 0, 0, ["Bottom Up Sequential", "Bottom Up Simultaneous", "Centre Out Simultaneous"], True],
            "AlternatingReadoutDirection": ["bool", True, 0, 1, True], "ScanSpeedControlEnable": ["bool", True, 0, 1, True],
            "ExternalTriggerDelay": ["float", 0.002, 0.0, 10.0, True], "PixelReadoutRate": ["enum", 0, 0, ["216 MHz", "540 MHz"], True], "BitDepth": ["enum", 0, 0, ["12 Bit", "12 Bit", "16 Bit"], False],
            "AuxiliaryOutSource": ["enum", 2, 0, ["FireRow1", "FireRowN", "FireAll", "FireAny"], True],
            "TriggerMode": ["enum", 0, 0, ["Internal", "Software", "External", "External Start", "External Exposure"], True],
            "AcquisitionStart": ["comm", None], "AcquisitionStop": ["comm", None],
            "CycleMode": ["enum", 0, 0, ["Fixed", "Continuous"], True],
        }
        self.gain = gain

    def make_55(self):
        for name, size in (("Width", 2560), ("Height", 2160)):
            self.f[f"Sensor{name}"][1] = self.f[f"AOI{name}"][1] = self.f[f"AOI{name}"][3] = size
        self.f["CameraModel"][1], self.rows_s = "ZYLA-5.5-CL10", {"200 MHz": 25.41e-6, "560 MHz": 9.24e-6}
        self.f["PixelReadoutRate"][3], self.f["MaxInterfaceTransferRate"][1] = ["200 MHz", "560 MHz"], 100.0
        self.f["ElectronicShutteringMode"][4], self.f["RollingShutterGlobalClear"][4] = True, False

    def make_sona6(self):
        """Andor's hardware guide of the 4.2B-6; the names of its modes as in Odemis. With 11 bits it reads two rows at a time."""
        self.f["SensorHeight"][1] = self.f["AOIHeight"][1] = self.f["AOIHeight"][3] = 2046
        self.f["CameraName"][1], self.f["CameraModel"][1], self.from_top = "Sona", "SONA-4BV6X", True
        self.rows_s = {"180 MHz": 11.2e-6, "310 MHz": 6.6e-6, "570 MHz": 7.2e-6}
        self.f[self.gain][3], self.f["BitDepth"][3] = ["11-bit (high speed)", "12-bit (low noise)", "16-bit (high dynamic range)"], ["11 Bit", "12 Bit", "16 Bit"]
        self.f["PixelReadoutRate"][3:] = [["570 MHz", "180 MHz", "310 MHz"], False]  # it goes with the gain
        self.f["MaxInterfaceTransferRate"][1] = 200.0
        del self.f["SensorReadoutMode"], self.f["AlternatingReadoutDirection"]

    def install(self, monkeypatch, lib):
        for name in dir(self):
            if name.startswith("AT_") or name == "flush_buffers":
                monkeypatch.setattr(lib, name, getattr(self, name), raising=False)
        monkeypatch.setattr(lib, "initlib", lambda: None)
        fake = self

        def loop(manager):  # pylablib has it in C, with the addresses of the library's functions
            manager.evt.set()
            while manager.looping.value:
                manager.nread.value = fake.taken
                time.sleep(0.001)
        monkeypatch.setattr(self.manager, "_loop", loop)

    def value(self, name):
        kind, v, *more = self.f[name]
        return more[1][v] if kind == "enum" else v

    def fail(self, code):
        raise self.error("AT", code)

    def _follow(self):
        if self.from_top:
            self.f["PixelReadoutRate"][1] = self.f[self.gain][1]
        self.f["RowReadTime"][1] = self.rows_s[self.value("PixelReadoutRate")]
        half = self.f["SensorHeight"][1] // 2
        rows, top, exposure = self.f["AOIHeight"][1] * self.f["AOIVBin"][1], self.f["AOITop"][1] - 1, self.f["ExposureTime"][1]
        read = min(rows, max(half - top, top + rows - half)) * self.f["RowReadTime"][1]
        if self.from_top:
            read = rows * self.f["RowReadTime"][1] / (2 if "11-bit" in self.value(self.gain) else 1)
        self.f["ReadoutTime"][1] = read
        self.f["FrameRate"][3] = 1 / (exposure + read)
        self.f["AOIStride"][1] = self.f["AOIWidth"][1] * 2
        self.f["ImageSizeBytes"][1] = self.f["AOIStride"][1] * self.f["AOIHeight"][1]
        self.f["BitDepth"][1] = self.f[self.gain][1]

    # --- what pylablib calls ----------------------------------------
    def AT_InitialiseLibrary(self): ...

    def AT_FinaliseLibrary(self): ...

    def AT_Open(self, k):
        self.opened.add(k)
        self._follow()
        return k + 100

    def AT_Close(self, h):
        self.opened.discard(h - 100)

    def _has(self, h, name):
        return name in self.f

    AT_IsImplemented = AT_IsReadable = _has

    def AT_IsWritable(self, h, name):
        return name in self.f and len(self.f[name]) > 4 and self.f[name][4]

    def _get(self, h, name):
        if h == 1:
            return 3 if name == "DeviceCount" else "3.15"
        if h < 102 and name == "CameraModel":  # the first two
            return "SIMCAM CMOS"
        return self.f[name][1]

    AT_GetInt = AT_GetFloat = AT_GetBool = AT_GetEnumIndex = _get

    def AT_GetString(self, h, name, _n):
        return self._get(h, name)

    def AT_GetStringMaxLength(self, _h, _name):
        return 64

    def AT_GetIntMin(self, _h, name):
        return self.f[name][2] if len(self.f[name]) > 3 else self.fail(self.codes.AT_ERR_NOTIMPLEMENTED)

    def AT_GetIntMax(self, _h, name):
        return self.f[name][3] if len(self.f[name]) > 3 else self.fail(self.codes.AT_ERR_NOTIMPLEMENTED)

    AT_GetFloatMin, AT_GetFloatMax = AT_GetIntMin, AT_GetIntMax

    def AT_GetEnumCount(self, _h, name):
        return len(self.f[name][3])

    def AT_IsEnumIndexAvailable(self, _h, _name, _k):
        return True

    def AT_IsEnumIndexImplemented(self, _h, _name, _k):
        return True

    def AT_GetEnumStringByIndex(self, _h, name, k, _n):
        return self.f[name][3][k]

    def _set(self, h, name, value):
        entry = self.f[name]
        if len(entry) < 5 or not entry[4]:
            self.fail(self.codes.AT_ERR_NOTWRITABLE)
        if entry[0] in ("int", "float") and not entry[2] <= value <= entry[3] * (1 + 1e-9):
            self.fail(self.codes.AT_ERR_OUTOFRANGE)
        entry[1] = value
        self.log.append((name, self.value(name)))
        self._follow()

    AT_SetInt = AT_SetFloat = AT_SetBool = AT_SetEnumIndex = _set

    def AT_SetEnumString(self, h, name, text):
        self._set(h, name, self.f[name][3].index(text) if text in self.f[name][3] else self.fail(self.codes.AT_ERR_STRINGNOTAVAILABLE))

    def AT_Command(self, _h, name):
        self.f["CameraAcquiring"][1] = name == "AcquisitionStart"

    def AT_RegisterFeatureCallback(self, _h, _name, callback):
        self.on_overflow = callback
        return callback

    def AT_UnregisterFeatureCallback(self, *_): ...

    def AT_QueueBuffer(self, _h, pointer, size):
        if self.taken == 0 or not self.f["CameraAcquiring"][1]:
            if not self.used:
                self.buffers, self.used = [], 1
            self.buffers.append((ctypes.addressof(pointer.contents), size))

    def flush_buffers(self, _h):
        self.taken, self.used = 0, 0

    def give(self):
        address, size = self.buffers[self.taken % len(self.buffers)]
        image = np.arange(size // 2, dtype=np.uint32).astype(np.uint16) + np.uint16(self.taken)
        ctypes.memmove(address, image.ctypes.data, size)
        self.taken += 1
        return image.reshape(self.f["AOIHeight"][1], self.f["AOIWidth"][1])
