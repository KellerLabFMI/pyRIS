"""Hamamatsu and Andor cameras (drivers/camera/dcam.py, andor.py) against imitations of the makers' libraries: no real one was tried."""

import copy
import weakref

import numpy as np
import pytest

from imitated_cameras import Dcam, Sdk3
from pyris import drivers
from pyris.engine.config import DEFAULTS, complete

pytest.importorskip("pylablib", reason="uv sync --extra camera-hamamatsu")


def cfg_of(device, modes=None, **camera):
    cfg = complete(copy.deepcopy(DEFAULTS))
    cfg["sensor"]["chosen"] = modes or {}
    drivers.apply(cfg, device)
    cfg["sensor"]["fifo_frames"] = 50  # not 2000: the store of an Andor camera is real memory here too, 4 GB
    cfg["hardware"]["camera"] = device
    cfg["cameras"][0].update(camera)
    return cfg


CAMS = []


def close_all():
    """The makers' libraries count the cameras when the first one is opened, and forget them when the last one is closed."""
    while CAMS:
        CAMS.pop().close()


@pytest.fixture
def dcam(monkeypatch):
    from pylablib.devices.DCAM import DCAM
    fake = Dcam(DCAM)
    fake.install(monkeypatch, DCAM.lib)
    yield fake
    close_all()


@pytest.fixture
def sdk3(monkeypatch):
    from pylablib.devices.Andor import AndorSDK3, atcore_lib
    fake = Sdk3(atcore_lib, AndorSDK3)
    fake.install(monkeypatch, AndorSDK3.lib)
    yield fake
    close_all()


def opened(cfg, driver):
    cam = drivers.load("camera", driver)(cfg, 0)
    CAMS.append(cam)
    cam.match = drivers.devices()[cfg["hardware"]["camera"]].match
    return cam, cam.open()


def test_hamamatsu_records_with_triggers(dcam):
    cam, info = opened(cfg_of("orca-flash4-v3"), "dcam")
    assert info["sensor"] == (2048, 2048) and "C13440" in info["model"] and info["line_time_s"] == pytest.approx(9.74436e-6)
    assert dcam.value("READOUT SPEED") == 2 and dcam.value("BIT PER CHANNEL") == 16
    assert dcam.value("SENSOR MODE") == 1 and dcam.value("TRIGGER GLOBAL EXPOSURE") == 3  # another program had them otherwise
    cam.configure([512, 512, 1024, 1024], 2, 0.01, "external", 50.0)
    assert [dcam.value(n) for n in ("TRIGGER SOURCE", "TRIGGER ACTIVE", "TRIGGER MODE", "TRIGGER POLARITY", "TRIGGER DELAY", "DEFECT CORRECT MODE")] == \
        [2, 1, 1, 2, 0, 1]
    cam.start()
    assert cam.read(0.05) is None
    images = [dcam.give(stamp) for stamp in (0, 1, 4)]  # two were lost
    got = [cam.read(0.05) for _ in images]
    assert [n for _, n in got] == [1, 2, 5]
    assert all(np.array_equal(a, b) and a.shape == cam.frame_shape == (512, 512) and a.dtype == np.uint16 for a, (b, _) in zip(images, got))
    dcam.give(5)
    assert cam.backlog() == 1
    cam.stop()
    cam.configure([0, 0, 2048, 2048], 1, 0.01, "external", 40.0)  # the memory for images is given back first
    cam.start()
    dcam.give(9)
    assert cam.read(0.05)[1] == 1  # each recording counts from 1
    cam.close()
    assert not dcam.opened


def test_hamamatsu_counts_over_the_end_of_the_stamp(dcam):
    cam, _ = opened(cfg_of("orca-flash4-v3"), "dcam")
    cam.configure([0, 896, 256, 256], 1, 0.001, "external", 100.0)
    cam.start()
    dcam.give(65534)
    dcam.give(65535)
    dcam.give(1)
    assert [cam.read(0.05)[1] for _ in range(3)] == [1, 2, 4]


def test_hamamatsu_by_its_own_clock(dcam):
    cfg = cfg_of("orca-flash4-v3")
    cfg["board"]["frames_started_by"], cfg["board"]["camera_exposure_in"] = "camera", ["PFI0", "PFI1"]
    cam, info = opened(cfg, "dcam")
    assert "any row" in info["exposure_output"] and dcam.value("OUTPUT TRIGGER KIND[0]") == 6 and dcam.value("OUTPUT TRIGGER POLARITY[0]") == 2
    cam.configure([0, 0, 2048, 2048], 1, 0.005, "internal", 50.0)
    assert dcam.value("TRIGGER SOURCE") == 1 and cam.period_s == pytest.approx(0.02) and dcam.value("EXPOSURE TIME") == 0.005
    cam.close()
    dcam.props[0x001C0160][6] = (1, 2, 3)  # without the signal for any row the lights would come too late
    with pytest.raises(RuntimeError, match="cannot start the lights"):
        opened(cfg, "dcam")


def test_hamamatsu_refuses_what_the_camera_does_not_do(dcam):
    cam, _ = opened(cfg_of("orca-flash4-v3"), "dcam")
    with pytest.raises(RuntimeError, match="frames per second"):
        cam.configure([0, 0, 2048, 2048], 1, 0.01, "external", 80.0)
    with pytest.raises(RuntimeError, match="does not take this region"):
        cam.configure([2, 0, 1022, 2048], 1, 0.01, "external", 20.0)
    with pytest.raises(RuntimeError, match="does not take this region"):
        cam.configure([0, 0, 2048, 2048], 8, 0.01, "external", 20.0)
    dcam.lines[2.0] *= 2.0  # it reads more slowly than the settings say
    with pytest.raises(RuntimeError, match="line_time_us"):
        cam.configure([0, 0, 2048, 2048], 1, 0.01, "external", 20.0)
    dcam.lines[2.0] /= 2.0
    cam.configure([0, 0, 2048, 2048], 1, 0.01, "external", 20.0)
    cam.start()
    dcam.give(0, np.uint8)
    with pytest.raises(RuntimeError, match="not 16 bit"):
        cam.read(0.05)
    cam.close()


def test_the_camera_with_the_entered_serial_number(dcam):
    dcam.serials = ("S/N: 000111", "S/N: 000222")
    dcam.busy_times = 2  # held by the process of the other camera for a moment
    cam, info = opened(cfg_of("orca-flash4-v3", serial=222), "dcam")
    assert info["serial"].endswith("222") and dcam.opened == {1}
    cam.close()
    cfg = cfg_of("orca-flash4-v3", serial="333")
    with pytest.raises(RuntimeError, match="serial number 333 found, only .*000111.*000222"):
        opened(cfg, "dcam")
    assert not dcam.opened
    dcam.model = "C14440-20UP"
    cam = drivers.load("camera", "dcam")(cfg_of("orca-flash4-v3"), 0)
    cam.match = "C13440"
    with pytest.raises(RuntimeError, match="not C13440"):
        cam.open()
    cam.close()
    dcam.serials = ()
    with pytest.raises(RuntimeError, match="no Hamamatsu camera found"):
        opened(cfg_of("orca-flash4-v3"), "dcam")


@pytest.mark.parametrize("gain", ["SimplePreAmpGainControl", "GainMode"])
def test_andor_records_with_triggers(sdk3, gain):
    if gain != sdk3.gain:
        sdk3.f[gain], sdk3.gain = sdk3.f.pop(sdk3.gain), gain
    cam, info = opened(cfg_of("zyla-4.2"), "andor")
    assert "ZYLA" in info["model"] and sdk3.opened == {2}  # not one of the simulated ones
    assert "16-bit" in sdk3.value(gain) and sdk3.value("PixelEncoding") == "Mono16" and sdk3.value("PixelReadoutRate") == "540 MHz"
    assert sdk3.value("SensorCooling") and not sdk3.value("MetadataEnable") and sdk3.value("ElectronicShutteringMode") == "Rolling"
    assert sdk3.value("SensorReadoutMode") == "Centre Out Simultaneous"  # these four as another program had them
    assert not any(sdk3.value(n) for n in ("AlternatingReadoutDirection", "ScanSpeedControlEnable", "ExternalTriggerDelay"))
    cam.configure([512, 512, 1024, 1024], 2, 0.01, "external", 30.0)
    assert sdk3.value("TriggerMode") == "External" and sdk3.value("ExposureTime") == pytest.approx(0.01)
    assert not any(sdk3.value(n) for n in ("SpuriousNoiseFilter", "StaticBlemishCorrection", "Overlap", "RollingShutterGlobalClear"))
    cam.start()
    assert cam.read(0.05) is None
    images = [sdk3.give() for _ in range(3)]
    got = [cam.read(0.5) for _ in images]
    assert [n for _, n in got] == [1, 2, 3]
    assert all(np.array_equal(a, b) and b.shape == cam.frame_shape and b.dtype == np.uint16 for a, (b, _) in zip(images, got))
    sdk3.on_overflow()  # frames were lost, and nobody can say which
    with pytest.raises(Exception, match="overflow"):
        cam.read(0.05)
    cam.close()
    assert not sdk3.opened


def test_andor_refuses_what_the_camera_does_not_do(sdk3):
    cam, _ = opened(cfg_of("zyla-4.2"), "andor")
    with pytest.raises(RuntimeError, match="frames per second"):
        cam.configure([0, 0, 2048, 2048], 1, 0.001, "external", 60.0)  # the sensor could, the cable cannot
    cam.configure([0, 0, 2048, 2048], 1, 0.01, "internal", 20.0)
    assert sdk3.value("TriggerMode") == "Internal" and cam.period_s == pytest.approx(0.05)
    cam.close()
    sdk3.f[sdk3.gain][1] = 0
    sdk3.f[sdk3.gain][3], sdk3.f["BitDepth"][3] = ["12-bit (high well capacity)", "12-bit (low noise)"], ["12 Bit", "12 Bit"]
    with pytest.raises(RuntimeError, match="the settings say 16 bits"):
        opened(cfg_of("zyla-4.2"), "andor")
    sdk3.f["SensorWidth"][1] = 2560
    with pytest.raises(RuntimeError, match="2560 x 2048 pixels"):
        opened(cfg_of("zyla-4.2"), "andor")


def test_andor_exposure_output(sdk3):
    cfg = cfg_of("zyla-4.2")
    cfg["board"]["camera_exposure_in"] = ["PFI0", None]
    _, info = opened(cfg, "andor")
    assert "FireRow1" in info["exposure_output"] and sdk3.value("AuxiliaryOutSource") == "FireRow1"


# ---------------------------------------------------------------------------- the modes that the user has chosen
def test_hamamatsu_in_another_mode(dcam):
    cam, info = opened(cfg_of("orca-flash4-v3", {"Readout": "Slow scan", "Shutter": "Global reset", "Defective pixels": "Corrected"}), "dcam")
    assert info["line_time_s"] == pytest.approx(32.4812e-6) and dcam.value("READOUT SPEED") == 1 and dcam.value("TRIGGER GLOBAL EXPOSURE") == 5
    cam.configure([0, 0, 2048, 2048], 1, 0.01, "external", 15.0)
    assert dcam.value("DEFECT CORRECT MODE") == 2
    cam.close()
    dcam.props[0x001F0300][6] = (3, 4)
    with pytest.raises(RuntimeError, match="cannot start all its rows together"):
        opened(cfg_of("orca-flash4-v3", {"Shutter": "Global reset"}), "dcam")


def test_a_zyla_55_with_its_global_shutter(sdk3):
    sdk3.make_55()
    cam, info = opened(cfg_of("zyla-5.5", {"Shutter": "Global", "Readout": "200 MHz"}), "andor")
    assert sdk3.value("ElectronicShutteringMode") == "Global" and sdk3.value("PixelReadoutRate") == "200 MHz" and info["line_time_s"] == pytest.approx(25.41e-6)
    cam.configure([0, 0, 2560, 2160], 1, 0.03, "external", 15.0)
    cam.close()
    _, info = opened(cfg_of("zyla-5.5"), "andor")
    assert sdk3.value("ElectronicShutteringMode") == "Rolling" and info["line_time_s"] == pytest.approx(9.24e-6)
    close_all()
    sdk3.f["ElectronicShutteringMode"][3] = ["Rolling", "Rolling"]
    with pytest.raises(RuntimeError, match="does not take Global for ElectronicShutteringMode"):
        opened(cfg_of("zyla-5.5", {"Shutter": "Global"}), "andor")


@pytest.mark.parametrize("gain, name", [("Low noise, 12 bit", "12-bit (low noise)"), ("High well, 12 bit", "12-bit (high well capacity)")])
def test_andor_with_12_bits_and_its_filters(sdk3, gain, name):
    on = {"Gain": gain, "Shutter": "Global clear", "Noise filter": "On", "Blemish correction": "On"}
    cam, _ = opened(cfg_of("zyla-4.2", on), "andor")
    assert sdk3.value(sdk3.gain) == name and sdk3.value("PixelEncoding") == "Mono12"
    cam.configure([512, 512, 1024, 1024], 1, 0.03, "external", 15.0)
    assert all(sdk3.value(n) for n in ("SpuriousNoiseFilter", "StaticBlemishCorrection", "RollingShutterGlobalClear")) and not sdk3.value("Overlap")
    cam.start()
    image = sdk3.give()
    assert np.array_equal(cam.read(0.5)[0], image)


def test_andor_gives_the_memory_for_images_back(sdk3):
    """Without Python's search for unused objects, which is switched off while pyRIS records (and in the tests)."""
    cam, _ = opened(cfg_of("zyla-4.2"), "andor")
    stores = []
    for _ in range(3):
        cam.configure([512, 512, 1024, 1024], 1, 0.03, "external", 15.0)
        cam.start()
        stores.append([weakref.ref(b) for b in cam.cam._buffer_mgr.buffers])
        image = sdk3.give()
        assert np.array_equal(cam.read(0.5)[0], image)
        cam.stop()
        assert all(b() is not None for b in stores[-1]) and not any(b() is not None for store in stores[:-1] for b in store)
    cam.close()
    assert not any(b() is not None for b in stores[-1])


# ---------------------------------------------------------------------------- cameras that read two rows at a time, and other models
@pytest.mark.parametrize("readout, line_us, speed, sensor_mode, fps", [
    ("Standard scan", 3.6, 2, 1, 60.0), ("Ultra quiet scan", 86.4, 1, 1, 4.0), ("Photon numbers", 86.4, 1, 18, 4.0)])
def test_orca_quest(dcam, readout, line_us, speed, sensor_mode, fps):
    dcam.make_quest()
    if sensor_mode == 18:  # the speed property counts only for the other sensor mode
        dcam.props[0x00400110][1] &= ~2
    cam, info = opened(cfg_of("orca-quest", {"Readout": readout}), "dcam")
    assert info["line_time_s"] == pytest.approx(line_us * 1e-6) and dcam.value("SENSOR MODE") == sensor_mode
    assert dcam.value("READOUT SPEED") == speed
    cam.configure([0, 200, 4096, 1200], 1, 0.005, "external", fps)  # not in the middle: it takes no longer than there
    assert dcam.value("DEFECT CORRECT MODE") == 1
    cam.start()
    image = dcam.give(0)
    got, n = cam.read(0.5)
    assert n == 1 and got.shape == (1200, 4096) and np.array_equal(got, image)


def test_other_hamamatsu_cameras_have_no_photon_numbers(dcam):
    cfg = cfg_of("orca-flash4-v3")
    cfg["sensor"]["photon_numbers"] = True
    with pytest.raises(RuntimeError, match="does not give numbers of photons"):
        opened(cfg, "dcam")


@pytest.mark.parametrize("readout, speed, line_us", [("Standard scan", 1, 32.4812), ("Rapid rolling", 2, 10)])
def test_orca_flash_lt(dcam, readout, speed, line_us):
    dcam.make_lt()
    dcam.lines[2.0] = 10e-6
    cam, info = opened(cfg_of("orca-flash4-lt", {"Readout": readout}), "dcam")
    assert dcam.value("READOUT SPEED") == speed and info["line_time_s"] == pytest.approx(line_us * 1e-6)
    cam.configure([0, 0, 2048, 2048], 1, 0.005, "external", 20.0)


def test_orca_flash_v2_is_not_taken_for_a_v3(dcam):
    dcam.model = "C11440-22CU"
    assert opened(cfg_of("orca-flash4-v2"), "dcam")[1]["model"] == "C11440-22CU"
    close_all()
    for other in ("orca-flash4-v3", "orca-flash4-lt", "orca-quest"):
        with pytest.raises(RuntimeError, match="C11440-22CU"):
            opened(cfg_of(other), "dcam")


@pytest.mark.parametrize("readout, name, encoding, line_us", [
    ("High dynamic range, 16 bit", "16-bit (high dynamic range)", "Mono16", 6.6), ("Low noise, 12 bit", "12-bit (low noise)", "Mono12", 11.2),
    ("High speed, 11 bit", "11-bit (high speed)", "Mono12", 3.6)])
def test_sona_6(sdk3, readout, name, encoding, line_us):
    sdk3.make_sona6()
    cam, info = opened(cfg_of("sona-4.2b-6", {"Readout": readout}), "andor")
    assert sdk3.value(sdk3.gain) == name and sdk3.value("PixelEncoding") == encoding and info["line_time_s"] == pytest.approx(line_us * 1e-6)
    cam.configure([0, 0, 2048, 2046], 1, 0.005, "external", 30.0)
    close_all()
    sdk3.f[sdk3.gain][3], sdk3.f["BitDepth"][3] = ["12-bit (low noise)", "12-bit (low noise)", "16-bit (high dynamic range)"], ["12 Bit", "12 Bit", "16 Bit"]
    if "11" in readout:  # a camera from before 2023
        with pytest.raises(RuntimeError, match="no mode with 11 bits"):
            opened(cfg_of("sona-4.2b-6", {"Readout": readout}), "andor")
