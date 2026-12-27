"""Hamamatsu ORCA cameras (Flash4.0, Fusion, Fusion BT, Quest) through DCAM-API, by the package pylablib-lightweight. Needs Hamamatsu's DCAM-API on the computer.

Checked against navigate (TheDeanLab, devices/APIs/hamamatsu), which runs these cameras with the same properties and values, Hamamatsu's list of the
properties of each camera (DCAM-SDK) and its manuals for the times. In pylablib setup_ext_trigger(invert=False) sets the falling edge, so the trigger is set property by property here.

Raw data: the correction of defective pixels is switched off, unless the user has chosen it. The number of a frame is the count of those received, with the gaps that the stamp of the
camera shows. A frame that is lost before the first one arrives cannot be seen.

Not yet run with a real one. CHECK there: that the first frame belongs to the first trigger; the delay from trigger to exposure; the exposure output; and
with two cameras, that Hamamatsu's driver lets two processes in at the same time (pyRIS has one for each camera).
"""

from __future__ import annotations

from ..pylablib_camera import PylablibCamera

# numbers of the properties and values in Hamamatsu's dcamprop.h
READOUT_SPEED, DEFECT_CORRECT = 0x00400110, 0x00470010
TRIGGER_SOURCE, TRIGGER_ACTIVE, TRIGGER_MODE, TRIGGER_POLARITY, TRIGGER_DELAY = 0x00100110, 0x00100120, 0x00100210, 0x00100220, 0x00100260
EXPOSURE_TIME, FRAME_INTERVAL, LINE_INTERVAL = 0x001F0110, 0x00403820, 0x00403850
READOUT_TIME, MIN_TRIGGER_INTERVAL = 0x00403010, 0x00403050
PIXEL_BITS, PIXEL_TYPE, MONO16 = 0x00420130, 0x00420270, 2
OUTPUT_KIND, OUTPUT_POLARITY, STAMP_PRODUCER = 0x001C0160, 0x001C0120, 0x00410A20
SENSOR_MODE, AREA, PHOTON_NUMBERS = 0x00400210, 1, 18  # all rows, one after the other; the same, as numbers of photons (ORCA-Quest)
GLOBAL_EXPOSURE, DELAYED, TOGETHER = 0x001F0300, 3, 5  # a trigger starts the first row, or all rows (global reset)
INTERNAL, EXTERNAL, EDGE, NORMAL, POSITIVE, OFF, ON = 1, 2, 1, 1, 2, 1, 2
EXPOSURE, ANY_ROW = 2, 6  # kinds of the output: all rows expose, any row exposes
STAMPED = (3, 4, 5)  # the driver, the frame grabber or the camera counts the frames
STAMPS = 65536  # some count with 16 bit


class DcamCamera(PylablibCamera):
    driver, title = "dcam", "Hamamatsu camera"
    name = "Hamamatsu"

    def _all(self):
        from pylablib.devices import DCAM
        return DCAM.get_cameras_number()

    def _one(self, k):
        from pylablib.devices import DCAM
        return DCAM.DCAMCamera(k)

    def _identity(self, cam):
        info = cam.get_device_info()
        return info.model, info.serial_number

    def _property(self, number):
        """None if this camera does not have it."""
        from pylablib.devices.DCAM.DCAM import DCAMAttribute
        try:
            return DCAMAttribute(self.cam.handle, number)
        except self.cam.Error:
            return None

    def _ask(self, number):
        p = self._property(number)
        return p.get_value() if p is not None and p.readable else None

    def _set(self, number, value, needed=True):
        p = self._property(number)
        if p is None:
            if needed:
                raise RuntimeError(f"the camera has no property {number:#010x} of DCAM")
            return
        if p.get_value() != value:
            p.set_value(value)
            if p.get_value() != value:
                raise RuntimeError(f"the camera did not take {value} for {p.name}, it has {p.get_value()}")

    def _prepare(self):
        together, photons = self.sensor["shutter"] == "reset", bool(self.sensor.get("photon_numbers"))
        for number, wanted in ((SENSOR_MODE, PHOTON_NUMBERS if photons else AREA), (GLOBAL_EXPOSURE, TOGETHER if together else DELAYED)):  # a camera keeps what another program has set
            p = self._property(number)
            if p is not None and p.writable and wanted in p.ivalues:
                self._set(number, wanted)
            elif wanted == TOGETHER:
                raise RuntimeError("this camera cannot start all its rows together (global reset)")
            elif wanted == PHOTON_NUMBERS:
                raise RuntimeError("this camera does not give numbers of photons")
        speeds, wanted = self._property(READOUT_SPEED), self.sensor.get("speed")  # 1 is the slowest
        if photons:
            pass  # it has one speed then, and the property counts only for the other sensor mode
        elif speeds is not None and speeds.writable:
            if wanted and int(wanted) > speeds.max:
                raise RuntimeError(f"the camera has only {speeds.max:g} readout speeds")
            self._set(READOUT_SPEED, int(wanted or speeds.max))
        elif wanted:
            raise RuntimeError("the camera does not let its readout speed be chosen")
        self._set(PIXEL_BITS, 16, needed=False)  # another program can have left it at 8 or 12
        self._set(PIXEL_TYPE, MONO16, needed=False)
        self._stamped = self._ask(STAMP_PRODUCER) in STAMPED
        return self.time_of_a_row(self._ask(LINE_INTERVAL))  # an ORCA-Quest reads two (Hamamatsu's manual)

    def _exposure_output(self):
        kind = self._property(OUTPUT_KIND)
        if kind is None:
            raise RuntimeError("this camera has no exposure output that can be set")
        any_row = ANY_ROW in kind.ivalues
        if not any_row and self.camera_timed:
            raise RuntimeError("the exposure output of this camera only tells when all rows expose, so it cannot start the lights. Let the board trigger it "
                               "(board.frames_started_by)")
        self._set(OUTPUT_KIND, ANY_ROW if any_row else EXPOSURE)
        self._set(OUTPUT_POLARITY, POSITIVE)
        return "output 1 = any row (up when the first row starts)" if any_row else "output 1 = global exposure (up while all rows expose)"

    def _settings(self, mode):
        self._count = None
        self.check_readout(self._ask(READOUT_TIME))
        correct = bool(self.sensor.get("defects"))
        self._set(DEFECT_CORRECT, ON if correct else OFF, needed=correct)
        self._set(TRIGGER_MODE, NORMAL, needed=False)
        self._set(TRIGGER_SOURCE, EXTERNAL if mode == "external" else INTERNAL)
        exposure = self._property(EXPOSURE_TIME)
        if mode == "external":
            self._set(TRIGGER_ACTIVE, EDGE)
            self._set(TRIGGER_POLARITY, POSITIVE)
            self._set(TRIGGER_DELAY, 0, needed=False)
            self.check_set("exposure", self.exposure_s, exposure.set_value(self.exposure_s))
            self.check_rate(self._ask(MIN_TRIGGER_INTERVAL))
            return
        interval = self._property(FRAME_INTERVAL)
        if interval is not None and interval.writable:
            self.check_set("exposure", self.exposure_s, exposure.set_value(self.exposure_s))
            interval.set_value(1 / self.fps)
        else:  # it cannot wait between frames, so what is missing to the planned period is exposed too, as with photometrics.py
            self.exposure_s = max(self.exposure_s, 1 / self.fps)
            self.check_set("exposure", self.exposure_s, exposure.set_value(self.exposure_s))
        self.period_s = self._ask(FRAME_INTERVAL)

    def _counter(self, info):
        if not self._stamped:
            return super()._counter(info)
        if self._count is None:
            self._count, self._stamp = super()._counter(info), info.framestamp
        else:
            self._count += (info.framestamp - self._stamp) % STAMPS
            self._stamp = info.framestamp
        return self._count
