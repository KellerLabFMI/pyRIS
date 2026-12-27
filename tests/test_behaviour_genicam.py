"""The behaviour camera with the driver genicam: with the simulated camera that comes with the package genicam, and with imitated settings of real ones. And the
time stamps of a camera (engine/behaviour/stamps.py)."""

import copy
import json
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from test_behaviour import make, until  # noqa: F401  make is a fixture

from pyris.drivers import genicam
from pyris.drivers.behaviour_camera.genicam import GenicamBehaviourCamera
from pyris.engine.behaviour.film import Camera, _table
from pyris.engine.behaviour.settings import BEHAVIOUR
from pyris.engine.behaviour.stamps import on_computer


def settings(name="1", exposure_ms=0.0, **own):
    cfg = copy.deepcopy(BEHAVIOUR)
    cfg["camera"]["name"], cfg["exposure_ms"] = name, exposure_ms
    cfg["genicam"].update(own)
    return cfg


# ------------------------------------------------------------------ with the packages
@pytest.fixture
def producer(monkeypatch):
    package = pytest.importorskip("genicam")
    pytest.importorskip("harvesters")
    monkeypatch.setenv(genicam.PRODUCERS, str(Path(package.__file__).parent))


def test_images_come_from_a_producer(producer):
    camera = GenicamBehaviourCamera(settings(fps=50, settings=["Width=320"]))
    try:
        assert "50 images/s" in camera.open() and (camera.width, camera.height) == (320, 400)
        camera.start()
        got = []
        while len(got) < 5:
            assert (image := camera.read(20)) is not None
            got.append(image)
        assert got[0][0].shape == (400, 320) and got[0][0].dtype == np.uint8 and got[0][0].flags.owndata
        assert got[0][1] == 0 and all(b[1] > a[1] and b[2] > a[2] for a, b in zip(got, got[1:]))
    finally:
        camera.close()
    camera.close()  # twice does no harm


@pytest.mark.parametrize("given, words", [
    ({"name": ""}, "several cameras"), ({"name": "77"}, "no camera with the serial number or name 77"), ({"fps": 1000}, "It can be 1 to 200"),
    ({"ptp": True}, "cannot follow"), ({"line": "Line2"}, "no setting LineSelector"), ({"settings": ["Nothing=1"]}, "no setting Nothing"),
    ({"settings": ["Nothing"]}, "no command Nothing")])
def test_what_the_camera_cannot_do_is_refused_with_words(producer, given, words):
    with pytest.raises(RuntimeError, match=words):
        GenicamBehaviourCamera(settings(**given)).open()


def test_it_says_which_software_is_missing(monkeypatch):
    pytest.importorskip("harvesters")
    monkeypatch.delenv(genicam.PRODUCERS, raising=False)
    with pytest.raises(RuntimeError, match="pylon"):
        GenicamBehaviourCamera(settings()).open()


# ------------------------------------------------------------------ imitated
class Node:
    def __init__(self, value=None, most=None, done=None):
        self._value, self.min, self.max, self._done = value, 0, most, done

    @property
    def value(self):
        return self._value

    @value.setter
    def value(self, value):
        if self.max is not None and value > self.max:
            raise ValueError("too large")
        self._value = value

    def execute(self):
        self._done()


def imitated(monkeypatch, vendor="Basler", **nodes):
    """A camera with these settings."""
    def begin(self, name, buffers=100):
        self._harvesters, self._camera, self._running = [], None, False
        self.about = {"vendor": vendor, "model": "Imitated", "serial_number": name, "tl_type": "GEV"}
        self.nodes = SimpleNamespace(PixelFormat=Node("Mono12"), Width=Node(640), Height=Node(480), **nodes)
        self._last = self._count = None

    monkeypatch.setattr(genicam.GenicamCamera, "__init__", begin)


def test_settings_of_a_newer_camera(monkeypatch):
    nodes = {"ExposureAuto": Node("Continuous"), "ExposureTime": Node(5000.0, 1e6), "AcquisitionFrameRateEnable": Node(False), "AcquisitionFrameRate": Node(30.0, 160.0),
             "LineSelector": Node("Line1"), "LineMode": Node("Input"), "LineSource": Node("Off"), "Gain": Node(0.0, 24.0), "TriggerMode": Node("On")}
    imitated(monkeypatch, **nodes)
    camera = GenicamBehaviourCamera(settings(exposure_ms=2.0, fps=125, line="Line2", settings=["Gain = 6"]))
    assert "125 images/s" in camera.open()
    assert {k: n.value for k, n in nodes.items()} == {
        "ExposureAuto": "Off", "ExposureTime": 2000.0, "AcquisitionFrameRateEnable": True, "AcquisitionFrameRate": 125.0, "LineSelector": "Line2", "LineMode": "Output",
        "LineSource": "ExposureActive", "Gain": 6.0, "TriggerMode": "Off"}
    assert camera.camera.nodes.PixelFormat.value == "Mono8" and camera.exposure_range() == (0, 1000)
    with pytest.raises(RuntimeError, match="It can be 0 to 160"):
        GenicamBehaviourCamera(settings(fps=200)).open()


def test_settings_and_network_clock_of_an_older_camera(monkeypatch):
    nodes = {"ExposureTimeAbs": Node(5000.0, 1e6), "AcquisitionFrameRateAbs": Node(30.0, 200.0), "SyncOutSelector": Node("SyncOut2"), "SyncOutSource": Node("GPO"),
             "PtpMode": Node("Off"), "PtpStatus": Node("Listening")}
    imitated(monkeypatch, "Allied Vision", **nodes)
    camera = GenicamBehaviourCamera(settings(exposure_ms=1.0, fps=125, line="SyncOut1", ptp=True))
    camera.open()
    assert [nodes[k].value for k in ("ExposureTimeAbs", "AcquisitionFrameRateAbs", "SyncOutSelector", "SyncOutSource", "PtpMode")] == [1000.0, 125.0, "SyncOut1", "Exposing", "Auto"]
    assert camera.clock == {"state": "Listening", "together": False, "offset_ns": None}
    nodes["PtpStatus"].value = "Slave"
    camera._look_at_clock()
    assert camera.clock["together"]


def test_the_network_clock_is_read_anew_and_has_to_be_locked(monkeypatch):
    read = []
    nodes = {"PtpEnable": Node(False), "PtpDataSetLatch": Node(done=lambda: read.append(1)), "PtpStatus": Node("Slave"), "PtpServoStatus": Node("Unknown"),
             "PtpOffsetFromMaster": Node(-340)}
    imitated(monkeypatch, **nodes)
    camera = GenicamBehaviourCamera(settings(ptp=True))
    camera.open()
    assert nodes["PtpEnable"].value is True and read and camera.clock == {"state": "Slave", "together": False, "offset_ns": -340}
    nodes["PtpServoStatus"].value = "Locked"
    assert camera.camera.network_clock()["together"]


@pytest.mark.parametrize("kind, given, numbers", [
    ("GEV", [1, 2, 4], [0, 1, 3]), ("GEV", [3, 4], [2, 3]), ("U3V", [0, 1, 3], [0, 1, 3]), ("U3V", [1, 2], [1, 2]),
    ("GEV", [65534, 65535, 1, 3], [65533, 65534, 65535, 65537]), ("U3V", [70000, 70001], [70000, 70001])])
def test_numbers_of_the_images(monkeypatch, kind, given, numbers):
    imitated(monkeypatch)
    camera = genicam.GenicamCamera("1")
    camera.about["tl_type"] = kind
    assert [camera._number(n) for n in given] == numbers


def test_the_makers_own_producer_goes_before_others():
    def found(vendor, file, serial="5"):
        return genicam._own(vendor, Path(file)), file, 0, {"model": "M", "serial_number": serial, "user_defined_name": "paws"}

    both = [found("Basler", "Vimba X/cti/VimbaUSBTL.cti"), found("Basler", "Basler/pylon 8/ProducerU3V.cti")]
    for name in ("", "5", "paws"):
        assert "pylon" in genicam.GenicamCamera._choose(both, name)[1]
    with pytest.raises(RuntimeError, match="No GenICam camera"):
        genicam.GenicamCamera._choose([], "")


# ------------------------------------------------------------------ time stamps
def images(seconds, fps=125.0, faster=3e-5, seed=1):
    """(when each was taken on the clock of the computer, stamps, arrived)"""
    rng = np.random.default_rng(seed)
    taken = 50 + np.arange(int(seconds * fps)) / fps
    late = 0.004 + rng.exponential(0.002, len(taken))
    late[len(taken) // 2:len(taken) // 2 + 20] += 0.1  # the computer was busy
    return taken, (7e9 + 1e9 * (taken - 50) * (1 + faster)).round().astype(np.int64), taken + late


@pytest.mark.parametrize("seconds, faster", [(4, 3e-5), (300, 5e-5), (300, -5e-5)])
def test_time_stamps_come_as_evenly_as_the_camera_took_the_images(seconds, faster):
    taken, stamps, arrived = images(seconds, faster=faster)
    off = on_computer(stamps, arrived) - taken - 0.004
    assert np.abs(off).max() < 0.0006 and np.ptp(arrived - taken) > 0.1


def test_a_clock_that_was_set_is_noticed():
    _, stamps, arrived = images(4)
    for by in (-10**9, 10**18):
        jumped = stamps.copy()
        jumped[100:] += by
        assert on_computer(jumped, arrived) is None
    assert on_computer(stamps[:1], arrived[:1])[0] == arrived[0]


def test_a_recording_with_time_stamps(make, tmp_path):  # noqa: F811
    e = make(period_s=30, lose_frames=[20], save={"format": "avi"}, own_clock=True)
    until(lambda: e.recordings)
    data = tmp_path / "data"
    told, rows = json.loads((data / "S1-T1_eye.json").read_text()), _table(data / "S1-T1_eye_camera.csv")
    assert told["camera_clock"] == {"steady": True, "network": None} and abs(told["start_unix_ns"] / 1e9 - time.time()) < 3600
    assert rows["image"].tolist() == [*range(told["images"])]
    assert np.allclose(np.diff(rows["ms"]), np.diff(rows["camera_ns"]) / 1e6, atol=0.002) and np.allclose(np.diff(rows["ms"]) % (1000 / 30) % 33.3, 0, atol=0.1)
    film = Camera(data / "S1-T1_eye.json").film
    film.open(lambda: None)
    assert film.at(5) == pytest.approx(rows["ms"][5] / 1000, abs=1e-6)
    film.close()
