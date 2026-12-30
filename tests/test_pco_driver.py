"""The driver of the pco cameras, with a stand-in for the package `pco`. It takes only the names and words that pco 2.6 takes (its camera.py, sdk.py and
recorder.py), refuses what that refuses, and answers in the same units. What a real camera makes of it can only be seen on the setup."""

import copy
import datetime
import sys
import time
import types

import numpy as np
import pytest

from pyris import drivers
from pyris.drivers.camera.pco import PcoCamera
from pyris.engine.config import DEFAULTS, complete
from pyris.engine.widfile import encode_pco_timestamp

KEYS = {"exposure time", "delay time", "roi", "timestamp", "pixel rate", "conversion factor", "trigger", "acquire", "acquire sequence number", "noise filter",
        "metadata", "binning", "auto exposure", "pixel format"}
TRIGGERS = {"auto sequence", "software trigger", "external exposure start & software trigger", "external exposure control", "external synchronized",
            "fast external exposure control", "external CDS control", "slow external exposure control", "external synchronized HDSDI"}
READOUT_S = 0.010


class Sdk:
    def __init__(self, camera):
        self.camera, self.fan, self.setpoint = camera, {"mode": "auto", "value": 0}, 5.0
        self.hot, self.table = "off", 0
        self.description = {"Min Cool Set DESC": 0, "Max Cool Set DESC": 0, "Num Cooling Setpoints": 0, "cooling setpoints": [0] * 10}

    def get_cmos_line_timing(self):
        return {"parameter": "off", "line time": self.camera.line_time}

    def get_camera_setup(self, setup_type):
        assert setup_type == "shutter mode"
        return {"type": setup_type, "setup": {1: "rolling shutter", 2: "global shutter", 4: "global reset"}[self.camera.shutter], "supported pixel formats": []}

    def set_timeouts(self, command_timeout, image_timeout, transfer_timeout):
        self.waits = command_timeout, image_timeout, transfer_timeout

    def set_camera_setup(self, setup_type, setup_mode):
        assert setup_type == "shutter mode" and self.waits == (2000, 3000, 250) and not self.camera.recording
        Camera.next = {"rolling shutter": 1, "global shutter": 2, "global reset": 4}[setup_mode]

    def reboot_camera(self):  # only now it takes the new mode
        Camera.shutter, Camera.away = Camera.next, 2

    def get_hot_pixel_correction_mode(self):
        return {"hot pixel correction mode": self.hot}

    def set_hot_pixel_correction_mode(self, mode):
        assert mode in ("off", "on")
        self.hot = mode

    def get_active_lookup_table(self):
        return {"identifier": self.table, "parameter": 0}

    def arm_camera(self):
        self.camera.armed = {"exposure": self.camera.exposure_time, "delay": self.camera.delay_time}

    def get_coc_runtime(self):  # of what is armed; a part of the delay vanishes in the readout
        a = self.camera.armed
        return {"time second": 0.0, "time nanosecond": 0.0, "coc runtime": max(READOUT_S, a["exposure"] + a["delay"] - 0.0007)}

    def get_camera_description(self):
        return self.description

    def get_temperature(self):
        return {"sensor temperature": 5.1, "camera temperature": 30.0}

    def get_cooling_setpoint_temperature(self):
        return {"cooling setpoint temperature": self.setpoint}

    def set_cooling_setpoint_temperature(self, cooling_setpoint):
        self.setpoint = float(int(cooling_setpoint))

    def get_fan_control_parameters(self):
        return dict(self.fan)

    def set_fan_control_parameters(self, mode, value=100):
        assert mode in ("auto", "user") and value in range(0, 101)
        self.fan = {"mode": mode, "value": value}


class Camera:
    """pco.Camera"""
    camera_name, camera_serial = "pco.edge 4.2 CL", 61001234
    description = {"max width": 2048, "max height": 2048, "pixelrates": [95_333_333, 272_250_000], "roi steps": (4, 1), "roi is vert symmetric": True}
    made, line_time = [], 9.76e-6
    shutter, next, away = 1, 1, 0  # its mode, the one after a reboot, and how often it does not answer after that

    def __init__(self, name="", interface=None, serial=None):
        if Camera.away:
            Camera.away -= 1
            raise ValueError("No camera found")
        assert interface in (None, "FireWire", "Camera Link MTX", "GenICam", "Camera Link NAT", "GigE", "USB 2.0", "Camera Link ME4", "USB 3.0", "CLHS")
        self.asked = {"interface": interface, "serial": serial}
        self.sdk, self.rec = Sdk(self), types.SimpleNamespace(get_status=lambda: dict(self.status))
        self.status = {"bFIFOOverflow": False, "dwProcImgCount": 0, "bIsRunning": False, "dwLastError": 0}
        self.exposure_time = self.delay_time = 0.0
        self.recording, self.closed, self.images, self.hwio, self.set, self.armed = False, False, [], {}, {}, {}
        Camera.made.append(self)

    @property
    def configuration(self):
        return dict(self.set)

    @configuration.setter
    def configuration(self, arg):
        assert type(arg) is dict and not set(arg) - KEYS and not self.recording
        assert arg["trigger"] in TRIGGERS and arg["acquire"] in ("auto", "external", "external modulated")
        assert arg["timestamp"] in ("off", "binary", "binary & ascii", "ascii") and arg["binning"][2] in ("sum", "average")
        assert arg["pixel rate"] in self.description["pixelrates"]
        x0, y0, x1, y1 = arg["roi"]
        bx, by, _ = arg["binning"]
        assert 1 <= x0 < x1 <= self.description["max width"] // bx and 1 <= y0 < y1 <= self.description["max height"] // by  # binned pixels, from 1
        self.set, self.exposure_time, self.delay_time = dict(arg), arg["exposure time"], arg["delay time"]
        self.sdk.arm_camera()

    def configureHWIO_1_exposureTrigger(self, on, edgePolarity):
        assert not self.recording and edgePolarity in ("rising edge", "falling edge")
        self.hwio[1] = on, edgePolarity

    def configureHWIO_4_statusExpos(self, on, polarity, signal_type, signal_timing=None):
        assert not self.recording and polarity in ("high level", "low level") and signal_type in ("status expos", "status line", "status armed")
        assert signal_timing in (None, "first line", "last line", "global", "all lines") and (signal_timing is None) == (self.shutter != 1)
        self.hwio[4] = on, polarity, signal_type, signal_timing
        return True

    def record(self, number_of_images=1, mode="sequence", file_path=None, flags=0):
        assert mode == "fifo" and number_of_images >= 4
        self.recording, self.fifo = True, number_of_images

    def frame(self, counter, stamp=True):
        """An image has arrived."""
        x0, y0, x1, y1 = self.set["roi"]
        image = np.full((y1 - y0 + 1, x1 - x0 + 1), 100 + counter, np.uint16)
        if stamp:
            encode_pco_timestamp(image, counter, datetime.datetime(2026, 12, 27, 3, 4, 5, 678900))
        self.images.append((image, {"recorder image number": 1000 + counter}))
        self.status["dwProcImgCount"] = len(self.images)

    def image(self, image_index=0, crop=None, data_format="Undefined", comp_params=None):
        assert image_index == 0 and self.images  # fifo: always the oldest one
        out = self.images.pop(0)
        self.status["dwProcImgCount"] = len(self.images)
        return out

    def stop(self):
        self.recording = False

    def close(self):
        self.closed = True


@pytest.fixture
def cfg(monkeypatch):
    package = types.ModuleType("pco")
    package.Camera = Camera
    monkeypatch.setitem(sys.modules, "pco", package)
    for name in ("made", "shutter", "next", "away", "line_time", "description"):
        monkeypatch.setattr(Camera, name, copy.deepcopy(getattr(Camera, name)))
    Camera.made.clear()
    cfg = complete(copy.deepcopy(DEFAULTS))
    cfg["sensor"].update(pixel_rate_hz=272_300_000, fifo_frames=50)
    cfg["cameras"][0].update(serial=61001234, interface="Camera Link ME4")
    return cfg


def opened(cfg, index=0):
    d = PcoCamera(cfg, index)
    return d, d.open(), Camera.made[-1]


def test_the_camera_with_the_entered_serial_number_is_opened(cfg):
    d, info, cam = opened(cfg)
    assert cam.asked == {"interface": "Camera Link ME4", "serial": 61001234}
    assert (info["model"], info["serial"], info["sensor"], info["line_time_s"]) == ("pco.edge 4.2 CL", 61001234, (2048, 2048), 9.76e-6)
    assert "exposure_output" not in info and 4 not in cam.hwio  # not wired: its output stays as it is
    cfg["board"]["camera_exposure_in"] = ["PFI0", ""]
    d, info, cam = opened(cfg)
    assert cam.hwio[4] == (True, "high level", "status expos", "first line") and "Status Expos" in info["exposure_output"]
    d.close()
    assert cam.closed and d.cam is None


@pytest.mark.parametrize("binning", [1, 2, 4])
def test_the_region_is_the_one_that_was_drawn(cfg, binning):
    d, _, cam = opened(cfg)
    d.configure([824, 400, 400, 640], binning, 0.005, "external")
    x0, y0, x1, y1 = cam.set["roi"]
    assert ((x0 - 1) * binning, (y0 - 1) * binning, x1 * binning, y1 * binning) == (824, 400, 1224, 1040)  # counted from 1, its last pixel is in it
    assert cam.set["binning"] == (binning, binning, "sum") and d.frame_shape == (640 // binning, 400 // binning)
    d.configure([0, 0, 2048, 2048], binning, 0.005, "external")
    assert cam.set["roi"] == (1, 1, 2048 // binning, 2048 // binning)
    cam.frame(1)
    assert d.read()[0].shape == d.frame_shape


def test_the_board_starts_each_exposure_or_the_camera_itself_at_the_planned_rate(cfg):
    d, _, cam = opened(cfg)
    d.configure([0, 0, 2048, 2048], 1, 0.0123, "external")
    assert cam.set["trigger"] == "external exposure start & software trigger" and cam.hwio[1] == (True, "rising edge")
    assert cam.set["exposure time"] == 0.0123 and cam.set["delay time"] == 0 and cam.set["pixel rate"] == 272_250_000 and cam.set["timestamp"] == "binary"
    assert d.period_s is None
    d.configure([0, 0, 2048, 2048], 1, 0.0123, "internal", fps=40.0)
    assert cam.set["trigger"] == "auto sequence" and d.period_s == pytest.approx(0.025, abs=2e-6)  # what the camera says, not what was asked for
    assert cam.armed["exposure"] == 0.0123 and cam.armed["delay"] == cam.delay_time
    d.configure([0, 0, 2048, 2048], 1, 0.0123, "internal", fps=500.0)
    assert d.period_s == pytest.approx(0.0123 - 0.0007)  # it cannot be that fast: its own rate is told


def test_images_come_in_their_order_with_the_number_of_the_camera(cfg):
    d, _, cam = opened(cfg)
    d.configure([0, 0, 64, 32], 1, 0.005, "external")
    d.start()
    assert cam.recording and 16 <= cam.fifo <= 50 and d.read(0.01) is None
    for n in (1, 2, 4):
        cam.frame(n)
    seen = []
    while (got := d.read(0.01)) is not None:
        frame, number = got
        assert frame.dtype == np.uint16 and frame[-1, -1] == 100 + number  # the image that belongs to this number
        seen.append((number, d.backlog()))
    assert seen == [(1, 2), (2, 1), (4, 0)]  # 3 was lost, and this shows it
    cam.frame(7, stamp=False)
    assert d.read(0.01)[1] == 1007  # without a time stamp: the number of the recorder
    d.stop()
    assert not cam.recording


def test_images_that_the_driver_lost_are_an_error(cfg):
    d, _, cam = opened(cfg)
    d.configure([0, 0, 64, 32], 1, 0.005, "external")
    d.start()
    cam.frame(1)
    cam.status["bFIFOOverflow"] = True
    with pytest.raises(RuntimeError, match="overflow"):
        d.read(0.01)
    cam.status.update(bFIFOOverflow=False, dwProcImgCount=0, dwLastError=0xC0000001)  # a warning
    assert d.read(0.01) is None
    cam.status["dwLastError"] = 0x80002010
    with pytest.raises(RuntimeError, match="0x80002010"):
        d.read(0.01)


def test_cooling_offers_only_what_the_camera_has(cfg):
    d, _, cam = opened(cfg)
    assert d.cooling() == {"fan": "Automatic", "sensor_c": 5.1, "fans": list(d.FANS)}  # no setpoint: its limits are all 0
    with pytest.raises(ValueError, match="no setpoint"):
        d.set_temperature(5)
    cam.sdk.description.update({"Min Cool Set DESC": -10, "Max Cool Set DESC": 20})
    d.set_temperature(-10)
    assert d.cooling()["range_c"] == (-10, 20) and d.cooling()["setpoint_c"] == -10
    with pytest.raises(ValueError, match="-10 to 20"):
        d.set_temperature(21)
    cam.sdk.description.update({"Num Cooling Setpoints": 2, "cooling setpoints": [5, 15, 0, 0, 0, 0, 0, 0, 0, 0]})
    with pytest.raises(ValueError, match="5, 15 "):
        d.set_temperature(0)
    d.set_temperature(15)
    d.set_fan("50 %")
    assert d.cooling()["setpoint_c"] == 15 and d.cooling()["fan"] == "50 %"


# ---------------------------------------------------------------------------- the modes that the user has chosen
@pytest.fixture
def cfg55(cfg, monkeypatch):
    """A pco.edge 5.5 with Camera Link, and a clock that does not wait."""
    now = [0.0]
    # only the driver's own `time`: threads that an earlier test left would otherwise move this clock too
    clock = types.SimpleNamespace(monotonic=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s), perf_counter=time.perf_counter)
    monkeypatch.setattr("pyris.drivers.camera.pco.time", clock)
    Camera.description = {**Camera.description, "max width": 2560, "max height": 2160, "pixelrates": [95_333_333, 286_000_000]}
    Camera.line_time = 27.52e-6

    def chosen(**modes):
        c = copy.deepcopy(cfg)
        c["sensor"]["chosen"] = {k.replace("_", " "): v for k, v in modes.items()}
        drivers.apply(c, "pco-edge-55-cl")
        return c
    chosen.clock = now
    return chosen


@pytest.mark.parametrize("mode, number", [("Global", 2), ("Global reset, slow scan", 4)])
def test_another_shutter_starts_the_camera_anew(cfg55, mode, number):
    c = cfg55(Shutter=mode)
    c["board"]["camera_exposure_in"] = ["PFI0", ""]
    d, info, cam = opened(c)
    first = Camera.made[0]
    assert Camera.shutter == number and first.closed and cam is not first and not cam.closed and 10 <= cfg55.clock[0] < 15  # pco: wait 10 s
    assert cam.hwio[4] == (True, "high level", "status expos", None) and "first line" not in info["exposure_output"]
    d.configure([0, 0, 2560, 2160], 1, 0.02, "external")
    assert cam.set["pixel rate"] == (286_000_000 if number == 2 else 95_333_333) and info["line_time_s"] == pytest.approx(9.17e-6 if number == 2 else 27.52e-6)
    d.close()
    before = len(Camera.made)
    opened(c)
    assert len(Camera.made) == before + 1  # it has kept the mode
    opened(cfg55())
    assert Camera.shutter == 1 and len(Camera.made) == before + 3  # and is put back


def test_a_camera_that_does_not_come_back_is_told(cfg55, monkeypatch):
    monkeypatch.setattr(Sdk, "reboot_camera", lambda self: setattr(Camera, "away", 1000))
    with pytest.raises(RuntimeError, match="did not come back after its change to global shutter: No camera found"):
        opened(cfg55(Shutter="Global"))
    assert cfg55.clock[0] < 60 - 15  # sooner than the start of pyRIS gives up


def test_a_camera_that_keeps_its_shutter_is_told(cfg55, monkeypatch):
    monkeypatch.setattr(Sdk, "reboot_camera", lambda self: None)
    with pytest.raises(RuntimeError, match="did not change to global shutter"):
        opened(cfg55(Shutter="Global"))
    monkeypatch.setattr(Sdk, "get_camera_setup", lambda self, setup_type: {}["setup"])  # as the pco.panda, which has one shutter only
    opened(cfg55())
    with pytest.raises(RuntimeError, match="does not say its shutter mode"):
        opened(cfg55(Shutter="Global"))


def test_images_that_would_come_compressed_are_refused_unless_they_are_chosen(cfg55):
    fast, all_columns = "Rolling, fast scan, up to 1920 columns", "Rolling, fast scan, all columns, compressed"
    d, _, cam = opened(cfg55(Shutter=fast))
    d.configure([320, 0, 1920, 2160], 1, 0.02, "external")
    cam.sdk.table = 0x1612  # pco's driver takes it only when the recording starts
    with pytest.raises(RuntimeError, match="compressed"):
        d.start()
    assert not cam.recording
    with pytest.raises(RuntimeError, match="compressed"):
        d.configure([320, 0, 1920, 2160], 1, 0.02, "external")
    d, _, cam = opened(cfg55(Shutter=all_columns))
    cam.sdk.table = 0x1612
    d.configure([0, 0, 2560, 2160], 1, 0.02, "external")
    d.start()
    assert cam.recording and cam.set["pixel rate"] == 286_000_000


def test_hot_pixels_are_left_as_they_are_unless_it_is_chosen(cfg55):
    _, info, cam = opened(cfg55())
    assert info["hot_pixel_correction"] == "off"
    _, info, cam = opened(cfg55(Hot_pixels="On"))
    assert info["hot_pixel_correction"] == "on" == cam.sdk.hot


def test_a_time_per_row_that_does_not_fit_is_not_taken(cfg55):
    """The camera may give that of another speed or of a light sheet."""
    Camera.line_time = 4.88e-6
    assert opened(cfg55())[1]["line_time_s"] == pytest.approx(27.52e-6)


def test_another_model_is_told_by_its_size(cfg55):
    Camera.description = {**Camera.description, "max width": 2048, "max height": 2048}
    with pytest.raises(RuntimeError, match="found a camera with 2048 x 2048 pixels .* not 2560 x 2160"):
        opened(cfg55())
