"""Basler and FLIR as imaging cameras (drivers/camera/genicam.py), with imitated settings of these cameras: no real one was tried."""

import copy
from types import SimpleNamespace

import numpy as np
import pytest

from pyris import drivers
from pyris.drivers import genicam
from pyris.engine.config import DEFAULTS, complete


class Node:
    """A setting: with the words or the range that it can have, in steps, and perhaps only to be read."""

    def __init__(self, value, words=None, low=None, high=None, step=None, fixed=False):
        self._value, self._words, self._range, self._step, self._fixed = value, words, (low, high), step, fixed
        if words:
            self.symbolics = words
        if high is not None:
            self.min, self.max = low, high

    @property
    def value(self):
        return self._value() if callable(self._value) else self._value

    @value.setter
    def value(self, value):
        low, high = self._range
        if self._fixed or self._words and value not in self._words or high is not None and not low <= value <= high:
            raise ValueError(f"not {value}")
        self._value = value if self._step is None else value // self._step * self._step


class PerTrigger(Node):
    """TriggerMode: each trigger has its own."""

    def __init__(self, selector):
        super().__init__("On", ("Off", "On"))
        self.selector, self.each = selector, dict.fromkeys(selector.symbolics, "On")

    value = property(lambda self: self.each[self.selector.value], lambda self, v: self.each.update({self.selector.value: v}))


def common(size, **own):
    selector = Node("FrameBurstStart", ("AcquisitionStart", "FrameBurstStart", "FrameStart"))
    return {"SensorWidth": Node(size[0], fixed=True), "SensorHeight": Node(size[1], fixed=True), "AcquisitionMode": Node("SingleFrame", ("SingleFrame", "Continuous")),
            "TriggerSelector": selector, "TriggerMode": PerTrigger(selector), "TriggerSource": Node("Software", ("Software", "Line0", "Line1", "Line2")),
            "TriggerActivation": Node("FallingEdge", ("FallingEdge", "RisingEdge")), "TriggerDelay": Node(50.0, low=9.0, high=1e6),
            "ExposureAuto": Node("Continuous", ("Off", "Continuous")), "ExposureMode": Node("TriggerWidth", ("Timed", "TriggerWidth")), "ExposureTime": Node(5000.0, low=20.0, high=3e7),
            "GainAuto": Node("Continuous", ("Off", "Continuous")), "Gain": Node(12.0, low=0.0, high=47.0), "ReverseX": Node(True),
            "BinningHorizontal": Node(1, low=1, high=4), "BinningVertical": Node(1, low=1, high=4),
            "OffsetX": Node(8, low=0, high=size[0], step=8), "OffsetY": Node(0, low=0, high=size[1], step=2), "Width": Node(640, low=8, high=size[0], step=8),
            "Height": Node(480, low=2, high=size[1], step=2), "LineSelector": Node("Line0", ("Line0", "Line1", "Line2")), "LineMode": Node("Input", ("Input", "Output")),
            "LineSource": Node("Off", ("Off", "ExposureActive")), "AcquisitionFrameRate": Node(10.0, low=1.0, high=500.0), **own}


def flir(**own):
    return "FLIR", "Blackfly S BFS-U3-51S5M", common((2448, 2048), **{
        "PixelFormat": Node("Mono8", ("Mono8", "Mono12p", "Mono16")), "AdcBitDepth": Node("Bit10", ("Bit10", "Bit12")), "IspEnable": Node(True), "GammaEnable": Node(True),
        "Gamma": Node(1.0, low=0.25, high=4.0), "TriggerOverlap": Node("Off", ("Off", "ReadOut")), "AcquisitionFrameRateEnable": Node(True),
        "AcquisitionResultingFrameRate": Node(26.0, fixed=True), "DeviceLinkThroughputLimit": Node(10_000_000, low=10_000_000, high=380_000_000)} | own)


def basler(**own):
    return "Basler", "acA1920-155um", common((1936, 1216), **{
        "PixelFormat": Node("Mono8", ("Mono8", "Mono12", "Mono12p")), "Gamma": Node(0.5, low=0.0, high=4.0), "SensorReadoutTime": Node(6177.0, fixed=True),
        "ResultingFrameRate": Node(80.0, fixed=True), "AcquisitionFrameRateEnable": Node(False), "DeviceLinkThroughputLimitMode": Node("On", ("Off", "On"))} | own)


def imitated(monkeypatch):
    """connects to an imitated camera; .images is what it will give"""
    images, opened = [], []

    def begin(self, name, buffers):
        self.about, self.nodes, self._harvesters, self._camera, self._running = about, SimpleNamespace(**nodes), [], None, False
        opened.append((name, buffers))

    about, nodes = {}, {}

    def connect(kind, device, serial="", exposure_in="", modes=None, **own):
        maker, model, its = kind(**own)
        about.update(vendor=maker, model=model, serial_number="7", tl_type="U3V")
        nodes.update(its)
        cfg = complete(copy.deepcopy(DEFAULTS))
        cfg["hardware"]["camera"], cfg["cameras"][0]["serial"], cfg["board"]["camera_exposure_in"] = device, serial, [exposure_in]
        cfg["sensor"]["chosen"] = modes or {}
        cam, info, _ = drivers.connect(cfg, "camera")
        return cam, info, nodes
    monkeypatch.setattr(genicam.GenicamCamera, "__init__", begin)
    monkeypatch.setattr(genicam.GenicamCamera, "start", lambda self: None)
    monkeypatch.setattr(genicam.GenicamCamera, "fetch", lambda self, timeout_s: images.pop(0) if images else None)
    return SimpleNamespace(connect=connect, images=images, opened=opened)


@pytest.fixture
def camera(monkeypatch):
    return imitated(monkeypatch)


def test_what_another_program_left_in_the_camera_is_put_back(camera):
    """Every maker has the user set "Default", as the camera left the factory."""
    done = []
    chosen = Node("UserSet0", ("Default", "UserSet0"))
    own = {"UserSetSelector": chosen, "UserSetLoad": SimpleNamespace(execute=lambda: done.append(chosen.value)), "DeviceIndicatorMode": Node("Active", ("Active", "Inactive"))}
    for kind, device in (flir, "flir-bfs-u3-51s5m"), (basler, "basler-aca1920-155um"):
        *_, nodes = camera.connect(kind, device, **own)
        assert done.pop() == "Default" and not done and nodes["DeviceIndicatorMode"].value == "Inactive"


def values(nodes, *names):
    return [nodes[n].value for n in names]


def test_a_flir_camera_records_with_triggers(camera):
    cam, info, nodes = camera.connect(flir, "flir-bfs-u3-51s5m", serial=7, exposure_in="ctr0")
    assert camera.opened[0][0] == "7" and camera.opened[0][1] >= 16 and info["model"] == "FLIR Blackfly S BFS-U3-51S5M" and "Line1" in info["exposure_output"]
    assert values(nodes, "PixelFormat", "AdcBitDepth", "IspEnable", "GammaEnable", "GainAuto", "Gain", "ExposureAuto", "ReverseX", "DeviceLinkThroughputLimit") == \
        ["Mono16", "Bit12", False, False, "Off", 0.0, "Off", False, 380_000_000]
    assert values(nodes, "LineSelector", "LineMode", "LineSource") == ["Line1", "Output", "ExposureActive"]
    cam.configure([16, 8, 1600, 1200], 2, 0.01, "external", 20.0)
    assert nodes["TriggerMode"].each == {"AcquisitionStart": "Off", "FrameBurstStart": "Off", "FrameStart": "On"}
    assert values(nodes, "TriggerSource", "TriggerActivation", "TriggerDelay", "TriggerOverlap", "ExposureMode", "ExposureTime", "AcquisitionFrameRateEnable") == \
        ["Line0", "RisingEdge", 9.0, "ReadOut", "Timed", 10_000.0, False]
    assert values(nodes, "OffsetX", "OffsetY", "Width", "Height") == [8, 4, 800, 600] and cam.frame_shape == (600, 800)
    cam.start()
    counts = np.random.default_rng(1).integers(0, 4096, (600, 800), np.uint16)
    camera.images += [(counts << 4, 0, 1.0, 5_000_000), (counts << 4, 3, 1.1, None), (counts << 4 | 1, 4, 1.2, None), (counts[:10], 5, 1.3, None)]
    image, number = cam.read()
    assert np.array_equal(image, counts) and number == 1 and cam.frame_time_s == pytest.approx(0.005)
    assert cam.read()[1] == 4  # two were lost
    with pytest.raises(RuntimeError, match="more than 12 bits"):
        cam.read()
    with pytest.raises(RuntimeError, match="800 x 600"):
        cam.read()
    assert cam.read() is None
    cam.close()


def test_a_basler_camera_at_its_own_rate(camera):
    cam, info, nodes = camera.connect(basler, "basler-aca1920-155um")
    assert info["line_time_s"] == pytest.approx(6177e-6 / 1216) and values(nodes, "PixelFormat", "Gamma", "DeviceLinkThroughputLimitMode") == ["Mono12", 1.0, "Off"]
    cam.configure([0, 0, 1936, 1216], 1, 0.005, "internal", 40.0)
    assert set(nodes["TriggerMode"].each.values()) == {"Off"} and values(nodes, "AcquisitionFrameRateEnable", "AcquisitionFrameRate") == [True, 40.0]
    assert cam.period_s == pytest.approx(0.025)
    counts = np.full((1216, 1936), 4095, np.uint16)
    camera.images.append((counts, 0, 1.0, None))
    assert np.array_equal(cam.read()[0], counts)  # these are at the lower end already
    cam.configure([0, 0, 1936, 1216], 1, 0.005, "external", 40.0)
    assert values(nodes, "TriggerSource") == ["Line1"]
    with pytest.raises(RuntimeError, match="80.00 frames per second"):
        cam.configure([0, 0, 1936, 1216], 1, 0.005, "external", 90.0)
    with pytest.raises(RuntimeError, match="does not take this region"):
        cam.configure([4, 0, 1600, 1200], 1, 0.005, "external", 40.0)
    with pytest.raises(RuntimeError, match="does not take ExposureTime"):
        cam.configure([0, 0, 1936, 1216], 1, 1e-6, "external", 40.0)


@pytest.mark.parametrize("kind, device", [(flir, "flir-bfs-u3-51s5m"), (basler, "basler-aca1920-155um")])
def test_8_bit_and_a_gain_if_they_are_chosen(camera, kind, device):
    cam, _, nodes = camera.connect(kind, device, modes={"Pixel format": "8 bit", "Gain": 6.0})
    assert values(nodes, "PixelFormat", "Gain") == ["Mono8", 6.0] and ("AdcBitDepth" not in nodes or nodes["AdcBitDepth"].value == "Bit10")
    cam.configure([0, 0, 1600, 1200], 1, 0.01, "external", 20.0)
    counts = np.arange(1200 * 1600, dtype=np.uint32).reshape(1200, 1600).astype(np.uint8)
    camera.images.append((counts, 0, 1.0, None))
    image, _ = cam.read()
    assert image.dtype == np.uint16 and image.max() == 255 and np.array_equal(image, counts)


def test_a_gain_that_the_camera_cannot_do_is_refused(camera):
    with pytest.raises(RuntimeError, match="cannot amplify by 30 dB, only by 0 to 24 dB"):
        camera.connect(basler, "basler-aca1920-155um", modes={"Gain": 30.0}, Gain=Node(0.0, low=0.0, high=24.0))
    with pytest.raises(RuntimeError, match="did not take a gain of 30.5 dB"):
        camera.connect(basler, "basler-aca1920-155um", modes={"Gain": 30.5}, Gain=Node(0.0, low=0.0, high=36.0, step=2.0))


@pytest.mark.parametrize("own, words", [
    ({"SensorWidth": Node(1920)}, "1920 x 2048 pixels"), ({"AdcBitDepth": Node("Bit10", ("Bit10",))}, "measures with Bit10"),
    ({"IspEnable": Node(True, fixed=True)}, "does not switch off IspEnable"), ({"PixelFormat": Node("Mono8", ("Mono8",))}, "PixelFormat = Mono16")])
def test_a_camera_that_does_not_give_raw_images_is_refused(camera, own, words):
    with pytest.raises(RuntimeError, match=words):
        camera.connect(flir, "flir-bfs-u3-51s5m", **own)


def test_other_makers_and_models_are_refused(camera):
    with pytest.raises(RuntimeError, match="not BFS-U3-51S5M"):
        camera.connect(basler, "flir-bfs-u3-51s5m")
    with pytest.raises(RuntimeError, match="Basler and FLIR cameras only"):
        camera.connect(lambda: ("Somebody", "acA1920-155um", basler()[2]), "basler-aca1920-155um")
