"""Faster readout with fewer bits (sensor.fast_readout): off by default, and what follows when it is on."""

import copy
import sys
import time
import types

import numpy as np
import pytest
import yaml
from test_device_choice import window  # noqa: F401

from pyris import drivers, rigs
from pyris.engine.config import DEFAULTS, complete, fast_mode, load_config, top_count
from pyris.engine.engine import Engine
from pyris.engine.playback import Movie
from pyris.engine.timing import AcqParams, SensorModel, solve
from pyris.engine.widfile import WidReader, read_wii


def config(on=True, camera="prime-95b", tmp_path=None):
    cfg = complete(copy.deepcopy(DEFAULTS))
    cfg["hardware"].update(camera="simulated", usual_camera=camera, board="simulated", laser="simulated", opto=False)
    cfg["hardware"]["camera"] = "auto"
    cfg["_simulate"] = True
    cfg["cameras"][1]["installed"] = False
    cfg["acquisition"].update(channel_mode="single", mode="simultaneous", exposure_ms=1.0, roi=None)
    cfg["sensor"]["fast_readout"] = on
    drivers.apply(cfg, camera)
    if tmp_path is not None:
        cfg.update(save_folder=str(tmp_path), test_stack_id_folder=str(tmp_path / "ids"), lost_frames_folder=str(tmp_path / "lost"),
                   records_folder=str(tmp_path / "records"), min_free_disk_gb=0)
        cfg["calibration"]["file"] = str(tmp_path / "cal.yaml")
    return cfg


def rate(cfg):
    return solve(AcqParams.from_config(cfg), SensorModel.from_config(cfg)).fps


def test_it_is_off_on_every_setup():
    for name, rig in rigs.rigs().items():
        for path in [u for u in (getattr(rig, "units", None) or {}).values()] or [rig.path]:
            sensor = load_config(path, session=False).get("sensor") or {}
            assert not sensor.get("fast_readout"), name


def test_rows_are_read_faster_only_when_it_is_on():
    assert fast_mode(config(False)) == {} and top_count(config(False)) == 65535
    assert SensorModel.from_config(config(False)).line_time_s == pytest.approx(20.56e-6)
    assert SensorModel.from_config(config()).line_time_s == pytest.approx(10.42e-6) and top_count(config()) == 4095
    assert rate(config()) > 1.8 * rate(config(False))


@pytest.mark.parametrize("camera", ["pco-edge-42-cl", "pco-edge-42-clhs", "pco-panda-42"])
def test_a_camera_without_such_a_mode_stays_as_it_is(camera):
    assert fast_mode(config(camera=camera)) == {} and top_count(config(camera=camera)) == 65535
    assert rate(config(camera=camera)) == rate(config(False, camera))


# ---------------------------------------------------------------------------- the driver
class Fake:
    """A Photometrics camera with a table of readouts: (port, speed, gain) -> bits."""
    chip = "GS144BSI"
    table = {(0, 0, 1): 12, (0, 0, 2): 12, (0, 0, 3): 12, (0, 1, 1): 16}
    pixel_time = {(0, 0): 5, (0, 1): 10}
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
            speed[f"gain {g}"] = {"gain_index": g, "bit_depth": bits}
        return out

    def open(self): ...

    def close(self): ...

    def start_live(self, **_): ...

    def finish(self): ...

    def check_param(self, which):  # it has no choice of the way in which its rows are read
        return False

    def get_param(self, which):  # another model is asked for its time per row
        return {"line time": 20560}[which]


@pytest.fixture
def camera(monkeypatch):
    pkg, pvc, const, cam = (types.ModuleType(n) for n in ("pyvcam", "pyvcam.pvc", "pyvcam.constants", "pyvcam.camera"))
    pvc.init_pvcam = pvc.uninit_pvcam = lambda: None
    const.PARAM_SCAN_LINE_TIME, const.PARAM_SCAN_MODE, const.EXT_TRIG_EDGE_RISING, const.EXP_RES_ONE_MICROSEC = "line time", "scan mode", 1, 1
    cam.Camera = Fake
    pkg.pvc, pkg.constants, pkg.camera = pvc, const, cam
    for m in (pkg, pvc, const, cam):
        monkeypatch.setitem(sys.modules, m.__name__, m)

    def open_it(on):
        from pyris.drivers.camera.photometrics import PhotometricsCamera
        dev = PhotometricsCamera(config(on), 0)
        info = dev.open()
        return (dev.cam.readout_port, dev.cam.speed, dev.cam.gain), info["line_time_s"]
    return open_it


def test_the_prime_95b_is_set_to_the_mode_that_is_asked_for(camera):
    assert camera(False) == ((0, 1, 1), pytest.approx(20.56e-6))
    assert camera(True) == ((0, 0, 1), pytest.approx(10.42e-6))  # gain 1: Full well


def test_another_model_gets_the_fastest_readout_with_these_bits(camera, monkeypatch):
    monkeypatch.setattr(Fake, "chip", "another chip")
    monkeypatch.setattr(Fake, "table", {(0, 0, 1): 16, (1, 0, 1): 16, (1, 0, 2): 16, (1, 1, 1): 8})
    monkeypatch.setattr(Fake, "pixel_time", {(0, 0): 10, (1, 0): 4, (1, 1): 1})
    assert camera(False)[0] == (1, 0, 1)
    with pytest.raises(RuntimeError, match="no readout with 12 bit"):
        camera(True)


# ---------------------------------------------------------------------------- a recording
@pytest.mark.parametrize("on, camera, bits", [(False, "prime-95b", 16), (True, "prime-95b", 12), (False, "thorlabs-cs505mu", 12)])  # the last one never has more
def test_a_recording_says_its_bits_only_when_they_are_fewer(tmp_path, on, camera, bits):
    cfg = config(on, camera, tmp_path)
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
        assert any("faster readout with 12 bits" in m for m in e.messages) == on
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
    assert read_wii(wid.with_suffix(".wii")).get("Bits_per_pixel") == ("12" if bits == 12 else None)
    assert Movie(wid).top_count == (4095 if bits == 12 else 65535)
    assert (top == 4095 and saturated > 0) if bits == 12 else (top > 4095 and saturated == 0)


# ---------------------------------------------------------------------------- the windows
PRIME, FIBER, PCO = "rig8-wf-2c", "rig8-fiber", "rig1-wf-2c"
ON = {"sensor": {"fast_readout": True}}


def _box(w):
    w.settings.show_field(("sensor", "fast_readout"))
    return next(f for f in w.settings.fields["Cameras"] if f.path[-1] == "fast_readout")


@pytest.mark.parametrize("window", [(PRIME, {}), (FIBER, {})], indirect=True)
def test_the_switch_is_off_and_is_kept_when_applied(window, tmp_path):
    box = _box(window)
    assert not box.widget.isChecked() and box.widget.isEnabled() and "12 instead of 16 bits" in box.status.text()
    assert window.panels[0]._scales["counts"].full == (0.0, 65535.0) and not hasattr(window, "fast_note")
    box.widget.setChecked(True)
    window.settings.apply()
    saved = yaml.safe_load((tmp_path / "settings.yaml").read_text(encoding="utf-8"))
    assert saved["sensor"]["fast_readout"] is True
    assert top_count(window.cfg) == 65535  # until the restart


@pytest.mark.parametrize("window", [(PRIME, ON)], indirect=True)
def test_the_window_says_that_it_is_on(window):
    panel = window.panels[0]
    assert "12 bits is on" in window.fast_note.text()
    assert panel._scales["counts"].full == (0.0, 4095.0) and "4,095" in panel.full_btn.toolTip()
    panel.set_top_count(65535)
    panel.full_range()
    assert panel._levels == (0.0, 65535.0)


@pytest.mark.parametrize("window", [(PCO, {}), (PCO, ON)], indirect=True)
def test_a_camera_without_such_a_mode_has_no_switch_but_can_be_put_right(window):
    box = _box(window)
    on = box.widget.isChecked()
    assert box.widget.isEnabled() == on and "This camera has none" in box.status.text()
    assert any("has no faster readout" in m for m in window.engine.messages) == on and not hasattr(window, "fast_note")
