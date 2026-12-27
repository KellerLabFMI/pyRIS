"""The modes that the maker of a camera lets one choose (sensor.modes in devices/, sensor.chosen): the first ones by default, and what follows from the others:
the time per row, the shutter and the light, the values of a pixel, the files and the windows."""

import copy
import math
import sys
import time
import types

import numpy as np
import pytest
import yaml
from test_device_choice import window  # noqa: F401

from pyris import drivers, rigs
from pyris.engine.config import DEFAULTS, camera_modes, complete, load_config, pixel_bits, sensor, top_count, unusual_modes
from pyris.engine.engine import Engine
from pyris.engine.playback import Movie
from pyris.engine.timing import SHUTTERS, AcqParams, SensorModel, row_light, solve
from pyris.engine.widfile import WidReader, read_wii

TWELVE = {"Readout": "Full well, 12 bit"}  # of the Prime 95B
CAMERAS = [d.id for d in drivers.devices().values() if d.kind == "camera" and "sensor" in d.settings]


def config(modes=None, camera="prime-95b", tmp_path=None):
    cfg = complete(copy.deepcopy(DEFAULTS))
    cfg["hardware"].update(camera="auto", usual_camera=camera, board="simulated", laser="simulated", opto=False)
    cfg["_simulate"] = True
    cfg["cameras"][1]["installed"] = False
    cfg["acquisition"].update(channel_mode="single", mode="simultaneous", exposure_ms=1.0, roi=None)
    cfg["sensor"]["chosen"] = modes or {}
    drivers.apply(cfg, camera)
    if tmp_path is not None:
        cfg.update(save_folder=str(tmp_path), test_stack_id_folder=str(tmp_path / "ids"), lost_frames_folder=str(tmp_path / "lost"),
                   records_folder=str(tmp_path / "records"), min_free_disk_gb=0)
        cfg["calibration"]["file"] = str(tmp_path / "cal.yaml")
    return cfg


def rate(cfg):
    return solve(AcqParams.from_config(cfg), SensorModel.from_config(cfg)).fps


def test_every_setup_uses_the_first_modes_of_its_camera():
    for name, rig in rigs.rigs().items():
        for path in [u for u in (getattr(rig, "units", None) or {}).values()] or [rig.path]:
            assert not (load_config(path, session=False).get("sensor") or {}).get("chosen"), name


@pytest.mark.parametrize("camera", CAMERAS)
def test_every_mode_in_the_files_can_be_planned(camera):
    usual = config(camera=camera)
    known = {*DEFAULTS["sensor"], "note", "speed", "gain", "compressed", "hot_pixels", "defects", "photon_numbers", "noise_filter", "blemishes"}
    for what, of in usual["sensor"]["modes"].items():
        if "number" in of:
            assert {"number", "lo", "hi", "unit"} <= set(of) and sensor(usual)[of["number"]] == of["lo"] < of["hi"]
            assert sensor(config({what: of["hi"]}, camera))[of["number"]] == of["hi"] and sensor(config({what: of["hi"] + 1}, camera))[of["number"]] == of["lo"]
            continue
        assert next(iter(of.values())) == {}, "the first is what the file itself describes"
        for mode, values in of.items():
            assert isinstance(mode, str) and set(values) <= known, "On and Off need quotation marks"
            cfg = config({what: mode}, camera)
            s = SensorModel.from_config(cfg)
            assert camera_modes(cfg)[what] == mode and s.shutter in SHUTTERS and pixel_bits(cfg) in (8, 10, 11, 12, 16)
            assert s.line_time_s == pytest.approx(values.get("line_time_us", usual["sensor"]["line_time_us"]) * 1e-6)
            cfg["acquisition"].update(exposure_ms=90.0)
            planned = solve(AcqParams.from_config(cfg), s)
            assert planned.ok or s.raw_columns and "compressed" in planned.errors[0], (mode, planned.errors)


def test_a_mode_takes_the_place_of_the_usual_settings_only_when_it_is_chosen():
    assert unusual_modes(config()) == {} and top_count(config()) == 65535
    assert SensorModel.from_config(config()).line_time_s == pytest.approx(20.56e-6)
    assert SensorModel.from_config(config(TWELVE)).line_time_s == pytest.approx(10.42e-6) and top_count(config(TWELVE)) == 4095
    assert rate(config(TWELVE)) > 1.8 * rate(config())
    assert unusual_modes(config({"Gain": 6, "Pixel format": "8 bit"}, "basler-aca1920-155um")) == {"Pixel format": "8 bit", "Gain": "6 dB"}


def test_what_was_chosen_for_another_camera_does_not_count():
    assert unusual_modes(config(TWELVE, "pco-edge-42-cl")) == {} and rate(config(TWELVE, "pco-edge-42-cl")) == rate(config(camera="pco-edge-42-cl"))
    cfg = config(camera="basler-aca1920-155um")
    assert SensorModel.from_config(cfg).shutter == "global"
    drivers.apply(cfg, "pco-panda-42")  # another camera answers than the one expected
    assert SensorModel.from_config(cfg).shutter == "rolling" and cfg["sensor"]["modes"] == {}


# ---------------------------------------------------------------------------- light with the three shutters
def planned(camera, modes, exposure_ms, mode="minimal_crosstalk", roi=None, **acquisition):
    cfg = config(modes, camera)
    cfg["acquisition"].update(channel_mode="multiplexed", mode=mode, exposure_ms=exposure_ms, roi=roi, **acquisition)
    params, s = AcqParams.from_config(cfg), SensorModel.from_config(cfg)
    return solve(params, s), s


GLOBAL, RESET, SLOW = {"Shutter": "Global"}, {"Shutter": "Global reset, slow scan"}, {"Shutter": "Rolling, slow scan"}


@pytest.mark.parametrize("modes, first, last", [(SLOW, True, True), (GLOBAL, False, False), (RESET, False, True)])
def test_every_row_gets_the_same_light_and_none_of_the_other_channel(modes, first, last):
    plan, s = planned("pco-edge-55-clhs", modes, 60.0)
    assert plan.ok, plan.errors
    assert (plan.first_ticks > 0, plan.last_ticks > 0) == (first, last)
    line = max(1, math.ceil(s.line_time_s * plan.sample_rate_hz))
    for c in plan.cameras:
        own, other = row_light(plan, c["channel"], 0, plan.first_ticks + line, max(0, plan.last_ticks - plan.first_ticks))
        assert own.min() == own.max() > 0 and other.max() == 0


def test_with_a_global_shutter_no_time_of_the_exposure_is_lost():
    """20 ms of light for every row: a rolling shutter has to be open longer, by its readout."""
    glob, _ = planned("pco-edge-55-clhs", GLOBAL, 20.0)
    roll, _ = planned("pco-edge-55-clhs", {"Shutter": "Rolling, fast scan"}, 20.0)
    ms = 1000 / glob.sample_rate_hz
    assert glob.lit_ticks[0] * ms == roll.lit_ticks[0] * ms == 20.0
    assert glob.exposure_ticks * ms == pytest.approx(20.0, abs=0.05) and roll.exposure_ticks * ms == pytest.approx(20.0 + 1080 * 9.17e-3, abs=0.05)


def test_the_next_exposure_waits_for_the_readout_of_a_global_shutter():
    plan, s = planned("pco-edge-55-clhs", GLOBAL, 20.0, mode="simultaneous")
    assert plan.fps * 2 <= 1 / (0.020 + s.readout_s(2160)) * 1.001  # two channels in turn on one camera


@pytest.mark.parametrize("camera, exposure_ms, words", [("pco-edge-55-clhs", 5.0, "exposes for at least 9.9"), ("pco-edge-55-clhs", 120.0, "at most 100 ms"), ("zyla-5.5", 9.98, "at least 10.0")])
def test_an_exposure_that_the_global_shutter_cannot_do_is_refused(camera, exposure_ms, words):
    plan, _ = planned(camera, GLOBAL, exposure_ms)
    assert not plan.ok and any(words in e for e in plan.errors), plan.errors


def test_a_global_reset_is_not_for_light_that_stays_on():
    assert "Sequential" in planned("pco-edge-55-clhs", RESET, 60.0, mode="sequential")[0].errors[0]
    cfg = config(RESET, "pco-edge-55-clhs")
    cfg["acquisition"].update(exposure_ms=60.0, simultaneous_led="continuous")
    plan = solve(AcqParams.from_config(cfg), SensorModel.from_config(cfg))
    assert plan.ok and any("more light" in w for w in plan.warnings)


def test_columns_that_would_come_compressed_are_refused():
    fast = {"Shutter": "Rolling, fast scan, up to 1920 columns"}
    assert "compressed" in planned("pco-edge-55-cl", fast, 20.0)[0].errors[0]
    assert planned("pco-edge-55-cl", fast, 20.0, roi=[320, 0, 1920, 2160])[0].ok
    assert planned("pco-edge-55-cl", fast, 20.0, binning=2)[0].ok  # 1280 columns
    assert planned("pco-edge-55-cl", {"Shutter": "Rolling, fast scan, all columns, compressed"}, 20.0)[0].ok


# ---------------------------------------------------------------------------- the driver of the Prime 95B and its relatives
class Fake:
    """A Photometrics camera with a table of readouts: (port, speed, gain) -> bits."""
    chip = "GS144BSI"
    table = {(0, 0, 1): 12, (0, 0, 2): 12, (0, 0, 3): 12, (0, 1, 1): 16}
    pixel_time = {(0, 0): 5, (0, 1): 10}
    names, row_ns = {}, 20560
    sensor_size, serial_no, adc_offset = (1200, 1200), "A1", 100

    def __init__(self):
        self.readout_port, self.speed, self.gain, self.chip_name = 0, 0, 1, Fake.chip

    get_available_camera_names = classmethod(lambda cls: ["PMPCIECam00"])
    select_camera = classmethod(lambda cls, name: cls())
    bit_depth = property(lambda self: self.table[self.readout_port, self.speed, self.gain])

    @property
    def port_speed_gain_table(self):  # as PyVCAM 2.3 builds it
        out = {}
        for (p, s, g), bits in self.table.items():
            speed = out.setdefault(f"port {p}", {"port_value": p}).setdefault(
                f"speed {s}", {"speed_index": s, "pixel_time": self.pixel_time[p, s], "gain_range": []})
            speed[self.names.get((p, s, g), f"gain {g}")] = {"gain_index": g, "bit_depth": bits}
        return out

    def open(self): ...

    def close(self): ...

    def start_live(self, **_): ...

    def finish(self): ...

    def get_param(self, which):  # another model is asked for its time per row
        return {"line time": self.row_ns}[which]

    def check_param(self, which):
        return False


@pytest.fixture
def camera(monkeypatch):
    pkg, pvc, const, cam = (types.ModuleType(n) for n in ("pyvcam", "pyvcam.pvc", "pyvcam.constants", "pyvcam.camera"))
    pvc.init_pvcam = pvc.uninit_pvcam = lambda: None
    const.PARAM_SCAN_LINE_TIME, const.EXT_TRIG_EDGE_RISING, const.EXP_RES_ONE_MICROSEC, const.PARAM_SCAN_MODE = "line time", 1, 1, "scan mode"
    cam.Camera = Fake
    pkg.pvc, pkg.constants, pkg.camera = pvc, const, cam
    for m in (pkg, pvc, const, cam):
        monkeypatch.setitem(sys.modules, m.__name__, m)

    def open_it(modes=None, device="prime-95b"):
        from pyris.drivers.camera.photometrics import PhotometricsCamera
        dev = PhotometricsCamera(config(modes, device), 0)
        info = dev.open()
        return (dev.cam.readout_port, dev.cam.speed, dev.cam.gain), info["line_time_s"]
    return open_it


def test_the_prime_95b_is_set_to_the_mode_that_is_asked_for(camera):
    assert camera() == ((0, 1, 1), pytest.approx(20.56e-6))
    for gain, mode in enumerate(("Full well, 12 bit", "Balanced, 12 bit", "Sensitivity, 12 bit"), 1):
        assert camera({"Readout": mode}) == ((0, 0, gain), pytest.approx(10.42e-6))


def test_another_model_gets_the_fastest_readout_with_these_bits(camera, monkeypatch):
    monkeypatch.setattr(Fake, "chip", "another chip")
    monkeypatch.setattr(Fake, "table", {(0, 0, 1): 16, (1, 0, 1): 16, (1, 0, 2): 16, (1, 1, 1): 8})
    monkeypatch.setattr(Fake, "pixel_time", {(0, 0): 10, (1, 0): 4, (1, 1): 1})
    assert camera()[0] == (1, 0, 1)
    with pytest.raises(RuntimeError, match="no readout with 12 bit"):
        camera(TWELVE)


def test_the_gains_of_a_prime_bsi_are_found_by_their_names(camera, monkeypatch):
    monkeypatch.setattr(Fake, "chip", "another chip")
    monkeypatch.setattr(Fake, "sensor_size", (2048, 2048))
    monkeypatch.setattr(Fake, "table", {(0, 0, 1): 12, (0, 1, 1): 16, (1, 0, 1): 11, (1, 0, 2): 11, (1, 0, 3): 11})
    monkeypatch.setattr(Fake, "pixel_time", {(0, 0): 10, (0, 1): 10, (1, 0): 5})
    monkeypatch.setattr(Fake, "names", {(1, 0, 1): "Full Well", (1, 0, 2): "Balanced", (1, 0, 3): "Sensitivity"})
    for gain, mode in enumerate(("Full well", "Balanced", "Sensitivity"), 1):
        monkeypatch.setattr(Fake, "row_ns", 7700)
        assert camera({"Readout": f"{mode}, 11 bit"}, "prime-bsi") == ((1, 0, gain), pytest.approx(7.7e-6))
    monkeypatch.setattr(Fake, "names", {})
    with pytest.raises(RuntimeError, match="11 bit and the gain balanced"):
        camera({"Readout": "Balanced, 11 bit"}, "prime-bsi")


# ---------------------------------------------------------------------------- a recording
@pytest.mark.parametrize("modes, camera, bits", [({}, "prime-95b", 16), (TWELVE, "prime-95b", 12), ({}, "thorlabs-cs505mu", 12)])  # the last one never has more
def test_a_recording_says_its_modes_and_its_bits_only_when_they_are_not_the_usual_ones(tmp_path, modes, camera, bits):
    cfg = config(modes, camera, tmp_path)
    cfg["acquisition"].update(exposure_ms=60.0, roi=[400, 400, 400, 400], binning=2)  # bright: 60 ms is more than 12 bits can hold
    e = Engine(cfg)
    try:
        def wait(state, s=60):
            end = time.time() + s
            while e.state != state and time.time() < end:
                e.poll()
                time.sleep(0.02)
            assert e.state == state, e.messages
        wait("idle")
        assert any("Readout Full well, 12 bit" in m for m in e.messages) == bool(modes)
        e.start_recording(AcqParams.from_config(cfg), 1.0)
        saturated = 0
        end = time.time() + 60
        while e.state != "idle" and time.time() < end:
            e.poll()
            got = e.previews[0].get()
            saturated = max(saturated, got[2]["saturated"] if got else 0)
            time.sleep(0.02)
    finally:
        e.shutdown()
    wid, = tmp_path.glob("*.wid")
    top = int(np.max(WidReader(wid).frame(0)))
    said = read_wii(wid.with_suffix(".wii"))
    assert said.get("Bits_per_pixel") == ("12" if bits == 12 else None) and said.get("Camera_modes") == ("Readout: Full well, 12 bit" if modes else None)
    assert Movie(wid).top_count == (4095 if bits == 12 else 65535)
    assert (top == 4095 and saturated > 0) if bits == 12 else (top > 4095 and saturated == 0)


# ---------------------------------------------------------------------------- the windows
PRIME, FIBER, PANDA = "rig8-wf-2c", "rig8-fiber", "rig1-wf-1c-4x"
ON = {"sensor": {"chosen": TWELVE}}


def _box(w):
    w.settings.show_field(("sensor", "chosen"))
    return next(f for f in w.settings.fields["Cameras"] if f.path == ("sensor", "chosen"))


@pytest.mark.parametrize("window", [(PRIME, {}), (FIBER, {})], indirect=True)
def test_the_modes_are_offered_and_kept_when_applied(window, tmp_path):
    box = _box(window)
    of = box.boxes["Readout"]
    assert [of.itemText(i) for i in range(of.count())][:2] == ["Combined gain, 16 bit", "Full well, 12 bit"] and of.currentIndex() == 0 and box.value() == {}
    assert "20.56 µs" in box.status.text() and "65,535" in box.status.text()
    assert window.panels[0]._scales["counts"].full == (0.0, 65535.0) and not hasattr(window, "mode_note")
    of.setCurrentText(TWELVE["Readout"])
    assert "10.42 µs" in box.status.text() and "4,095" in box.status.text() and "10,000 instead of 80,000 electrons" in box.status.text()
    window.settings.apply()
    saved = yaml.safe_load((tmp_path / "settings.yaml").read_text(encoding="utf-8"))
    assert saved["sensor"]["chosen"] == TWELVE
    assert top_count(window.cfg) == 65535  # until the restart


@pytest.mark.parametrize("window", [(PRIME, ON)], indirect=True)
def test_the_window_says_which_mode_is_on(window):
    panel, box = window.panels[0], _box(window)
    assert "Full well, 12 bit" in window.mode_note.text() and "4,095" in window.mode_note.toolTip()
    assert panel._scales["counts"].full == (0.0, 4095.0) and "4,095" in panel.full_btn.toolTip()
    panel.set_top_count(65535)
    panel.full_range()
    assert panel._levels == (0.0, 65535.0)
    assert box.value() == TWELVE
    box.boxes["Readout"].setCurrentIndex(0)
    assert box.value() == {"Readout": "Combined gain, 16 bit"}  # said, so that a choice in a rig file does not come back


@pytest.mark.parametrize("window", [("rig1-wf-2c", ON)], indirect=True)
def test_a_choice_that_this_camera_does_not_have_is_told(window):
    box = _box(window)
    assert box.boxes["Readout"].currentText() == "Fast scan" and any("has no Readout Full well, 12 bit: it runs with Fast scan" in m for m in window.engine.messages)
    assert not hasattr(window, "mode_note")


def test_numbers_and_lists_are_made_anew_for_another_camera(window):  # noqa: F811
    box = _box(window)
    box.load(config({"Gain": 6.0}, "basler-aca1920-155um"))
    assert list(box.boxes) == ["Pixel format", "Gain"] and box.boxes["Gain"].value() == 6 and box.boxes["Gain"].maximum() == 36 and box.value() == {"Gain": 6.0}
    assert "brighter" in box.status.text()
    box.boxes["Gain"].setValue(0)
    assert box.value() == {"Gain": 0.0}
    box.load(config(camera="pco-panda-42"))
    assert not box.boxes and "only one mode" in box.status.text()
