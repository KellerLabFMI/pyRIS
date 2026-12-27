"""Cameras with fewer than 16 bits, Thorlabs and the other Photometrics cameras, against imitations of the makers' libraries: no real one was tried."""

import copy
import ctypes
import sys
import types
from collections import deque

import numpy as np
import pytest

from pyris import drivers
from pyris.drivers.camera import photometrics, thorlabs
from pyris.engine.config import DEFAULTS, complete, pixel_bits, top_count


def cfg_of(device, pulse_us=200, modes=None, **camera):
    cfg = complete(copy.deepcopy(DEFAULTS))
    drivers.apply(cfg, device)
    cfg["hardware"]["camera"] = device
    cfg["board"]["trigger_pulse_us"] = pulse_us
    cfg["sensor"]["chosen"] = modes or {}
    cfg["cameras"][0].update(camera)
    return cfg


def connected(cfg):
    return drivers.connect(cfg, "camera")


# ---------------------------------------------------------------------------- Thorlabs
class Tsi:
    """thorlabs_tsi_camera_sdk with some cameras. Every function goes through the real types of ctypes. A region is taken in steps, as cameras do."""

    def __init__(self, cameras=("12345",), model="CS505MU", size=(2448, 2048), bits=12, sensor=0, step=(4, 2), rates=(1.0, 200.0), row_ns=9180):
        self.cameras, self.model, self.step, self.row_ns = cameras, model, step, row_ns
        self.values = {"camera_sensor_type": sensor, "bit_depth": bits, "sensor_width": size[0], "sensor_height": size[1], "gain_range": (0, 480), "gain": 100,
                       "is_hot_pixel_correction_enabled": 1, "is_data_rate_supported": 0, "is_led_supported": 1, "is_led_on": 1, "is_eep_supported": 0, "binx": 1, "biny": 1, "roi": (0, 0, size[0] - 1, size[1] - 1),
                       "exposure_time": 10_000, "operation_mode": 0, "trigger_polarity": 1, "frame_rate_control_value_range": rates, "frame_rate_control_value": 10.0}
        self.log, self.frames, self.armed, self.is_open = [], deque(), 0, False
        self.kept = None  # the memory of the last image: used again for the next one
        for name, args in thorlabs.CALLS.items():
            kinds = [ctypes.c_void_p if a is ctypes.c_char_p else a for a in args]  # else a text comes as a copy, and cannot be filled in
            setattr(self, f"tl_camera_{name}", ctypes.CFUNCTYPE(ctypes.c_int, *kinds)(self._answer(name)))
        self.last_error = ctypes.create_string_buffer(b"imitated error")
        self.tl_camera_get_last_error = ctypes.CFUNCTYPE(ctypes.c_void_p)(lambda: ctypes.addressof(self.last_error))

    def _answer(self, name):
        def call(*args):
            try:
                return getattr(self, f"_{name}", lambda *a: self._usual(name, *a))(*args) or 0
            except Exception as error:  # ctypes would swallow it
                self.log.append(("failed", name, repr(error)))
                return 99
        return call

    def _usual(self, name, *args):
        self.log.append((name, *args[1:]))
        what = name[4:]
        if name.startswith("set_") and what in self.values:
            if self.armed:
                return 14  # the camera has to be stopped
            self.values[what] = args[-1]
        elif name.startswith("get_"):
            value = {"sensor_readout_time": self._readout_ns(), "image_width": (self.values["roi"][2] - self.values["roi"][0] + 1) // self.values["binx"],
                     "image_height": (self.values["roi"][3] - self.values["roi"][1] + 1) // self.values["biny"],
                     "frame_time": max(self.values["exposure_time"], self._readout_ns() // 1000)}.get(what, self.values.get(what))
            outs = [a for a in args[1:] if hasattr(a, "contents")]
            for out, v in zip(outs, value if isinstance(value, tuple) else (value,), strict=True):
                out[0] = v

    def _readout_ns(self):
        return (self.values["roi"][3] - self.values["roi"][1] + 1) * self.row_ns

    def _discover_available_cameras(self, text, size):
        ctypes.memmove(text, " ".join(self.cameras).encode() + b"\0", len(" ".join(self.cameras)) + 1)

    def _open_camera(self, serial, cam):
        assert ctypes.string_at(serial).decode() in self.cameras and not self.is_open
        self.is_open = True
        cam[0] = 77

    def _close_camera(self, cam):
        assert self.is_open and not self.armed
        self.is_open = False

    def _get_model(self, cam, text, size):
        ctypes.memmove(text, self.model.encode() + b"\0", len(self.model) + 1)

    def _set_roi(self, cam, x0, y0, x1, y1):
        sx, sy = self.step
        x0, y0 = x0 // sx * sx, y0 // sy * sy
        self.values["roi"] = (x0, y0, x0 + -(-(x1 - x0 + 1) // sx) * sx - 1, y0 + -(-(y1 - y0 + 1) // sy) * sy - 1)

    def _convert_decibels_to_gain(self, cam, db, out):
        out[0] = round(db * 10)

    def _arm(self, cam, n):
        self.armed = n
        self.frames.clear()

    def _disarm(self, cam):
        self.armed = 0

    def _get_pending_frame_or_null(self, cam, pixels, count, about, size):
        if not self.frames:
            pixels[0] = ctypes.POINTER(ctypes.c_ushort)()
            return
        image, count[0] = self.frames.popleft()
        if self.kept is None or self.kept.shape != image.shape:
            self.kept = np.empty_like(image)
        self.kept[:] = image
        pixels[0] = self.kept.ctypes.data_as(ctypes.POINTER(ctypes.c_ushort))


@pytest.fixture
def tsi(monkeypatch):
    def with_(**kw):
        fake = Tsi(**kw)
        monkeypatch.setattr(thorlabs, "load_library", lambda: fake)
        return fake
    monkeypatch.setattr(thorlabs, "WAKE_S", 0)
    monkeypatch.setattr(thorlabs, "REST_S", 0)
    return with_


def test_thorlabs_records_with_triggers(tsi):
    fake = tsi()
    cam, info, device = connected(cfg_of("thorlabs-cs505mu"))
    assert device == "thorlabs-cs505mu" and info["model"] == "Thorlabs CS505MU" and info["serial"] == "12345" and info["line_time_s"] == pytest.approx(9.18e-6)
    assert fake.values["gain"] == 0 and fake.values["is_hot_pixel_correction_enabled"] == 0 and not fake.values["is_led_on"]  # raw data, and no light
    cam.configure([16, 4, 1600, 1200], 2, 0.01, "external", 30.0)
    assert fake.values["roi"] == (16, 4, 1615, 1203) and fake.values["exposure_time"] == 10_000
    assert fake.values["operation_mode"] == 1 and fake.values["trigger_polarity"] == 0 and ("set_frames_per_trigger_zero_for_unlimited", 1) in fake.log
    cam.start()
    assert fake.armed >= 16 and cam.read(0.01) is None
    images = [np.random.default_rng(k).integers(0, 4096, cam.frame_shape, np.uint16) for k in range(3)]
    fake.frames.extend(zip(images, (1, 2, 5)))  # two were lost
    got = [cam.read(0.5) for _ in images]
    assert [n for _, n in got] == [1, 2, 5]
    assert all(np.array_equal(a, b) and b.dtype == np.uint16 for a, (b, _) in zip(images, got))  # each a copy: the library uses its memory again
    cam.stop()
    cam.close()
    assert not fake.is_open and not fake.armed and not [x for x in fake.log if x[0] == "failed"]


def test_thorlabs_at_its_own_rate(tsi):
    fake = tsi()
    cam, *_ = connected(cfg_of("thorlabs-cs505mu"))
    cam.configure([0, 0, 2448, 2048], 1, 0.005, "internal", 20.0)
    assert fake.values["operation_mode"] == 0 and fake.values["frame_rate_control_value"] == 20.0 and cam.period_s == pytest.approx(0.05)
    cam.start()
    assert fake.log[-1] == ("issue_software_trigger",)
    cam.close()
    fake = tsi(rates=(0.0, 0.0))  # cannot wait between frames: then it says how fast it is
    cam, *_ = connected(cfg_of("thorlabs-cs505mu"))
    cam.configure([0, 0, 2448, 2048], 1, 0.005, "internal", 20.0)
    assert cam.period_s == pytest.approx(2048 * 9.18e-6, rel=0.01)
    cam.close()


@pytest.mark.parametrize("fake, cfg, said", [
    ({"model": "CS505CU", "sensor": 1}, {}, "not CS505MU"),
    ({"model": "CS505MUP1", "sensor": 2}, {}, "colour or polarisation"),
    ({"size": (1920, 1200)}, {}, "1920 x 1200 pixels"),
    ({"bits": 10}, {}, "10 bits per pixel, the settings say 12"),
    ({"cameras": ()}, {}, "in use by another program"),
    ({"cameras": ("1", "2")}, {}, "enter the serial number"),
    ({"cameras": ("1", "2")}, {"serial": 3}, "only 1, 2"),
])
def test_a_wrong_thorlabs_camera_is_refused(tsi, fake, cfg, said):
    f = tsi(**fake)
    with pytest.raises(RuntimeError, match=said):
        connected(cfg_of("thorlabs-cs505mu", **cfg))
    assert not f.is_open


def test_thorlabs_refuses_what_it_would_do_differently(tsi):
    fake = tsi(step=(48, 2))
    cam, *_ = connected(cfg_of("thorlabs-cs505mu"))
    with pytest.raises(RuntimeError, match="does not take this region"):
        cam.configure([16, 0, 1600, 1200], 1, 0.01, "external", 20.0)
    with pytest.raises(RuntimeError, match="frames per second"):
        cam.configure([0, 0, 2400, 2048], 1, 0.01, "external", 80.0)
    cam.cfg["board"]["trigger_pulse_us"] = 100
    with pytest.raises(RuntimeError, match="Camera trigger pulse"):
        cam.configure([0, 0, 2400, 2048], 1, 0.01, "external", 20.0)
    fake.row_ns = 20_000
    with pytest.raises(RuntimeError, match="to read this region"):
        cam.configure([0, 0, 2400, 2048], 1, 0.01, "external", 20.0)
    fake.armed = 5  # a setting that the library refuses
    with pytest.raises(RuntimeError, match="imitated error"):
        cam.configure([0, 0, 2400, 2048], 1, 0.01, "external", 20.0)
    fake.armed = 0
    cam.close()


def test_the_gain_and_the_correction_of_hot_pixels_are_those_that_were_chosen(tsi):
    fake = tsi()
    connected(cfg_of("thorlabs-cs505mu"))[0].close()
    assert fake.values["gain"] == 0 and fake.values["is_hot_pixel_correction_enabled"] == 0
    connected(cfg_of("thorlabs-cs505mu", modes={"Gain": 12.5, "Hot pixels": "Corrected"}))[0].close()
    assert fake.values["gain"] == 125 and fake.values["is_hot_pixel_correction_enabled"] == 1
    fake.values["gain_range"] = (0, 100)
    with pytest.raises(RuntimeError, match="cannot amplify by 12.5 dB"):
        connected(cfg_of("thorlabs-cs505mu", modes={"Gain": 12.5}))


@pytest.mark.parametrize("device, bits, top", [("thorlabs-cs505mu", 12, 4095), ("thorlabs-cs135mu", 10, 1023), ("thorlabs-cs2100m", 16, 65535), ("kinetix", 16, 65535)])
def test_a_pixel_is_full_at_the_largest_count_of_its_camera(device, bits, top):
    cfg = cfg_of(device)
    assert pixel_bits(cfg) == bits and top_count(cfg) == top


# ---------------------------------------------------------------------------- Photometrics
class Pv:
    """A Kinetix as PyVCAM shows it: two readouts with 16 bit, one of them very slow."""
    size, said_ns = (3200, 3200), None
    table = {("Sensitivity", 0): (12, 10, 3531), ("Speed", 1): (8, 5, 625), ("Dynamic Range", 2): (16, 10, 3749), ("Sub-Electron", 3): (16, 100, 60100)}

    def __init__(self):
        self.readout_port, self.speed, self.gain, self.temp_setpoint, self.runs = 0, 0, 1, 0.0, 0
        self.scan_mode = 1  # as a program for a light sheet leaves it
        self.sensor_size, self.serial_no, self.adc_offset, self.chip_name = self.size, "A1", 100, "not known"
        Pv.last = self

    get_available_camera_names = classmethod(lambda cls: ["PMPCIECam00"])
    select_camera = classmethod(lambda cls, name: cls())
    row = property(lambda self: next(v for (_, port), v in self.table.items() if port == self.readout_port))
    bit_depth = property(lambda self: self.row[0])
    port_speed_gain_table = property(lambda self: {name: {"port_value": port, "Speed_0": {"speed_index": 0, "pixel_time": pixel, "gain_range": [1],
                                                          "Standard": {"gain_index": 1, "bit_depth": bits}}} for (name, port), (bits, pixel, _) in self.table.items()})

    def open(self): ...

    def close(self): ...

    def start_live(self, **kw):
        self.runs += 1

    def finish(self):
        self.runs += 1

    def check_param(self, which):
        return which == "scan mode"

    def set_param(self, which, value):
        assert which == "scan mode" and not self.runs, "before the time of a row is asked"
        self.scan_mode = value

    def get_param(self, which, attr=None):
        assert which == "line time" and self.runs == 2, "known only after a run was prepared"
        if self.said_ns == "none":
            raise AttributeError("not available")
        return self.said_ns or self.row[2]


@pytest.fixture
def pvcam(monkeypatch):
    pkg, pvc, const, cam = (types.ModuleType(n) for n in ("pyvcam", "pyvcam.pvc", "pyvcam.constants", "pyvcam.camera"))
    pvc.init_pvcam = pvc.uninit_pvcam = lambda: None
    const.PARAM_SCAN_LINE_TIME, const.EXT_TRIG_EDGE_RISING, const.EXP_RES_ONE_MICROSEC = "line time", 1, 1
    const.PARAM_SCAN_MODE, const.PL_SCAN_MODE_AUTO = "scan mode", 0
    fake = type("Fake", (Pv,), {})
    cam.Camera = fake
    pkg.pvc, pkg.constants, pkg.camera = pvc, const, cam
    for m in (pkg, pvc, const, cam):
        monkeypatch.setitem(sys.modules, m.__name__, m)
    return fake


def test_a_kinetix_gets_the_fast_one_of_its_16_bit_modes(pvcam):
    cam, info, _ = connected(cfg_of("kinetix"))
    assert Pv.last.readout_port == 2 and Pv.last.scan_mode == 0 and info["line_time_s"] == pytest.approx(3.749e-6) and info["sensor"] == (3200, 3200)
    for mode, port, line in (("Speed, 8 bit", 1, 0.625), ("Sensitivity, 12 bit", 0, 3.53125), ("Sub-Electron, 16 bit", 3, 60.1)):
        cam, info, _ = connected(cfg_of("kinetix", modes={"Readout": mode}))
        assert Pv.last.readout_port == port and info["line_time_s"] == pytest.approx(line * 1e-6)


def test_a_readout_that_is_not_the_planned_one_is_refused(pvcam):
    pvcam.said_ns = 60100
    with pytest.raises(RuntimeError, match=r"a row in 60.100 µs, the settings say 3.749 µs"):
        connected(cfg_of("kinetix"))
    pvcam.said_ns = "none"  # some do not tell it
    assert connected(cfg_of("kinetix"))[1]["line_time_s"] == pytest.approx(3.749e-6)
    with pytest.raises(RuntimeError, match="3200 x 3200 pixels .* not 2400 x 2400"):
        connected(cfg_of("kinetix22"))


def test_the_temperature_that_was_set_outlives_a_change_of_the_readout(pvcam):
    cam, *_ = connected(cfg_of("kinetix"))
    cam.set_temperature(-10)
    Pv.last.temp_setpoint = 0.0  # the camera changes it with the port
    cam._set_readout()
    assert Pv.last.temp_setpoint == -10 and photometrics.MODES[16] == (0, 1)
