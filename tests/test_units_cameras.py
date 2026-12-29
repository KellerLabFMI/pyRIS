"""Setups with several units in one window, and the cameras of the lab other than the pco.edge."""

import copy
import json
import os
import shutil
import sys
import time
import types

import numpy as np
import pytest
import yaml

from pyris import drivers, rigs
from pyris.engine.config import DEFAULTS, complete, load_config, shipped
from pyris.engine.files import recordings_today
from pyris.engine.timing import AcqParams, SensorModel, solve


def cfg_with(camera, usual=""):
    cfg = complete(copy.deepcopy(DEFAULTS))
    cfg["hardware"].update(camera=camera, usual_camera=usual)
    return cfg


# ---------------------------------------------------------------------------- cameras
def test_cameras_say_the_same_things_so_that_nothing_of_the_last_one_is_left():
    cameras = {name: d for name, d in drivers.devices("camera").items() if not d.engines}
    keys = [{(s, k) for s, v in d.settings.items() for k in v if k not in drivers.OF_ONE_CAMERA} for d in cameras.values()]
    assert len(keys) >= 3 and all(k == keys[0] for k in keys)
    cfg = cfg_with("auto")
    for d in [*cameras, *reversed(cameras)]:  # the others go back to what is usual
        drivers.apply(cfg, d)
        alone = cfg_with("auto")
        drivers.apply(alone, d)
        assert cfg["sensor"] == alone["sensor"], d


def test_usual_camera_is_tried_first_and_simulated():
    cfg = cfg_with("auto", "prime-95b")
    assert drivers._candidates(cfg, "camera")[0][0].id == "prime-95b"
    others = {d.id for d in drivers.devices("camera").values() if d.automatic}
    assert {d.id for d, _ in drivers._candidates(cfg, "camera")} == others > {"prime-95b", "pco-edge-42-cl"}  # the others can still be found
    assert not others & {"orca-fusion", "zyla-4.2"}  # not those that no setup here has: they have to be chosen
    cfg["_simulate"] = True
    cam, info, device = drivers.connect(cfg, "camera")
    assert cam.simulated and device == "prime-95b" and info["sensor"] == (1200, 1200)
    with pytest.raises(ValueError, match="usual_camera"):
        drivers._candidates(cfg_with("auto", "typo"), "camera")


def test_camera_that_cannot_expose_during_readout_is_planned_slower():
    cfg = cfg_with("auto", "prime-95b")
    drivers.apply(cfg, "prime-95b")
    cfg["acquisition"].update(channel_mode="single", mode="simultaneous", exposure_ms=5.0)
    s = solve(AcqParams.from_config(cfg), SensorModel.from_config(cfg))
    assert s.ok and s.fps == pytest.approx(33.6, abs=0.3)  # 33.7 Hz measured with clearing Never
    drivers.apply(cfg, "pco-panda-42")
    s = solve(AcqParams.from_config(cfg), SensorModel.from_config(cfg))
    assert s.ok and s.fps == pytest.approx(40, abs=0.5)  # data sheet


def test_pco_pixel_rate_is_one_that_the_camera_has():
    from pyris.drivers.camera.pco import PcoCamera
    cfg = cfg_with("pco")
    drivers.apply(cfg, "pco-edge-42-clhs")
    cam = PcoCamera(cfg, 0)
    cam._pixel_rates = [100_000_000, 273_900_000]
    assert cam._pixel_rate() == 273_900_000
    cam._pixel_rates = [95_333_333]
    with pytest.raises(RuntimeError, match="no pixel rate near 274.0"):
        cam._pixel_rate()


def test_example_optics_have_only_what_the_setup_has(tmp_path):
    from pyris.engine import optics as om
    def example(name):
        cfg = load_config(name)
        cfg["optics_file"] = str(tmp_path / "none.yaml")
        out = om.load_optics(cfg)
        return out["microscopes"][0], out["sample"]
    folder = rigs.rigs()
    m, sample = example(folder["rig1-wf-1c-4x"].units["A"])
    assert sample == {"fluorophores": {"ch525": "GCaMP6s / 6f (Ca-bound)"}, "opsin": None}
    assert list(m["camera_paths"]) == ["0"] and m["camera_paths"]["0"]["splitter"] is None and m["laser_nm"] is None
    m, _ = example(folder["rig2-wf-1c"].path)
    assert m["led_filters"] == {"0": "ET470/40x", "1": None}  # no filter for 405 nm in the example
    m, sample = example(folder["rig1-wf-2c"].path)
    assert len(m["camera_paths"]) == 2 and sample["opsin"] is None and m["laser_nm"] is None
    _, sample = example(folder["rig1-wf-optostim"].path)
    assert sample["opsin"] == "ChrimsonR"


class FakePrime:
    """What the driver uses of pyvcam.camera.Camera 2.3."""
    names, chip = ["PMPCIECam00"], "GS144BSI"
    stays_on = False

    def __init__(self):
        self.sensor_size, self.serial_no, self.chip_name = (1200, 1200), "A1", FakePrime.chip
        self.calls, self.answers = [], []
        self.post_processing_table = {"DESPECKLE": {"DESPECKLE ENABLED": {}, "THRESHOLD": {}}, "ROI": {"COUNT": {}}}
        self.pp = {"DESPECKLE ENABLED": 1}

    get_available_camera_names = classmethod(lambda cls: list(cls.names))
    select_camera = classmethod(lambda cls, name: cls())
    bit_depth = property(lambda self: 16 if (self.readout_port, self.speed, self.gain) == (0, 1, 1) else 12)

    def open(self): ...

    def close(self):
        self.calls.append("close")

    def set_post_processing_param(self, feature, param, value):
        self.pp[param] = 1 if FakePrime.stays_on else value

    def get_post_processing_param(self, feature, param):
        return self.pp[param]

    def check_param(self, _):
        return False

    def reset_rois(self):
        self.rois = []

    def set_roi(self, *r):
        self.rois.append(r)

    def start_live(self, **k):
        self.calls.append(k)

    def finish(self):
        self.calls.append("finish")

    def poll_frame(self, **_):
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


@pytest.fixture
def prime(monkeypatch):
    pkg, pvc, const, camera = (types.ModuleType(n) for n in
                               ("pyvcam", "pyvcam.pvc", "pyvcam.constants", "pyvcam.camera"))
    pvc.init_pvcam = pvc.uninit_pvcam = lambda: None
    const.PARAM_CENTROIDS_ENABLED, const.EXPOSE_OUT_ANY_ROW, const.EXP_RES_ONE_MICROSEC = 1, 2, 3
    const.EXT_TRIG_INTERNAL, const.EXT_TRIG_EDGE_RISING = 10, 11
    camera.Camera = FakePrime
    pkg.pvc, pkg.constants, pkg.camera = pvc, const, camera
    for m in (pkg, pvc, const, camera):
        monkeypatch.setitem(sys.modules, m.__name__, m)
    monkeypatch.setattr(FakePrime, "stays_on", False)
    cfg = cfg_with("prime-95b")
    return lambda: drivers.connect(cfg, "camera")


def test_cooling_of_the_prime_95b(prime):
    cam, _info, _device = prime()
    assert cam.cooling() == {}  # nothing is claimed that the camera does not answer
    const = cam.const
    const.PARAM_TEMP_SETPOINT, const.ATTR_MIN, const.ATTR_MAX = 7, 1, 2
    cam.cam.get_param = lambda param, which: {1: -2500, 2: 0}[which]
    cam.cam.fan_speed, cam.cam.temp_setpoint, cam.cam.temp = 0, -10, -9.8
    assert cam.cooling() == {"fans": ["High", "Medium", "Low"], "fan": "High", "range_c": (-25.0, 0.0), "setpoint_c": -10.0, "sensor_c": -9.8}
    cam.cam_cfg.update(fan_speed="Low", temperature_c=-20)
    assert cam.cool()["fan"] == "Low" and cam.cam.temp_setpoint == -20
    cam.cam_cfg["fan_speed"] = "Hurricane"
    assert "fan Hurricane: choose" in cam.cool()["problem"] and cam.cam.temp_setpoint == -20


class FakeSdk:
    """The calls of pco.sdk about the cooling."""

    def __init__(self, **description):
        self.description, self.fan, self.setpoint = description, {"mode": "auto", "value": 100}, 7

    def get_camera_description(self):
        return self.description

    def get_fan_control_parameters(self):
        return self.fan

    def set_fan_control_parameters(self, mode, value):
        self.fan = {"mode": mode, "value": value}

    def get_cooling_setpoint_temperature(self):
        return {"cooling setpoint temperature": self.setpoint}

    def set_cooling_setpoint_temperature(self, value):
        self.setpoint = value

    def get_temperature(self):
        return {"sensor temperature": 7.1}


def test_cooling_of_a_pco_camera():
    from pyris.drivers.camera.pco import PcoCamera

    def camera(**description):
        cam = PcoCamera.__new__(PcoCamera)
        cam.cam, cam.cam_cfg = types.SimpleNamespace(sdk=FakeSdk(**description)), {}
        return cam
    cam = camera(**{"Min Cool Set DESC": -10, "Max Cool Set DESC": 20, "Num Cooling Setpoints": 0})
    assert cam.cooling()["range_c"] == (-10, 20) and cam.cooling()["fan"] == "Automatic"
    cam.cam_cfg.update(fan_speed="50 %", temperature_c=5)
    now = cam.cool()
    assert (now["fan"], now["setpoint_c"], now["problem"]) == ("50 %", 5, "")
    with pytest.raises(ValueError, match="-10 to 20"):
        cam.set_temperature(-30)
    assert cam.cam.sdk.setpoint == 5
    cam = camera(**{"Min Cool Set DESC": 0, "Max Cool Set DESC": 0})  # a model without a cooler that can be set
    assert "setpoint_c" not in cam.cooling() and "range_c" not in cam.cooling()
    with pytest.raises(ValueError, match="no setpoint"):
        cam.set_temperature(5)


def test_prime_95b_driver(prime, monkeypatch):
    cam, info, device = prime()
    assert device == "prime-95b" and info["line_time_s"] == pytest.approx(20.56e-6)
    cam.configure([100, 200, 600, 400], 2, 0.0125, "external")
    cam.configure([100, 200, 600, 400], 2, 0.0125, "external")
    assert cam.cam.rois == [(100, 200, 600, 400)] and cam.cam.exp_mode == 11 and cam.cam.pp["DESPECKLE ENABLED"] == 0
    cam.start()
    assert cam.cam.calls[-1]["exp_time"] == 12500  # whole microseconds: PyVCAM ignores anything but an int
    frame = {"pixel_data": np.zeros((200, 300), np.uint16), "meta_data": {"frame_header": {"frameNr": 7}}}
    cam.cam.answers = [RuntimeError("Frame timeout. Verify the timeout exceeds the exposure time."),
                       RuntimeError("Acquisition not active"), (frame, 30.0, 5), RuntimeError("Lost connection")]
    assert cam.read(0.01) is None and cam.read(0.01) is None
    got, counter = cam.read(0.01)
    assert got.shape == cam.frame_shape and counter == 7
    with pytest.raises(RuntimeError, match="Lost connection"):
        cam.read(0.01)
    fake = cam.cam
    cam.close()
    assert fake.calls[-2:] == ["finish", "close"]
    monkeypatch.setattr(FakePrime, "stays_on", True)
    cam, *_ = prime()
    with pytest.raises(RuntimeError, match="DESPECKLE.*not be raw"):
        cam.configure([0, 0, 1200, 1200], 1, 0.01, "external")


def test_another_photometrics_camera_is_refused(prime, monkeypatch):
    monkeypatch.setattr(FakePrime, "chip", "GS2020")
    with pytest.raises(RuntimeError, match="not GS144BSI"):
        prime()
    monkeypatch.setattr(FakePrime, "names", [])
    with pytest.raises(RuntimeError, match="no Photometrics camera"):
        prime()


# ---------------------------------------------------------------------------- units
def test_units_differ_only_in_what_their_file_says():
    rig = rigs.rigs()["rig1-wf-1c-4x"]
    assert list(rig.units) == ["A", "B", "C", "D"] and not rigs.rigs()["rig1-wf-2c"].units
    cfgs = {n: load_config(p) for n, p in rig.units.items()}
    assert {c["hardware"]["usual_camera"] for c in cfgs.values()} == {"pco-panda-42"}
    assert len({c["stack_id_folder"] for c in cfgs.values()}) == 1  # one folder for the numbers
    assert len({c["current_stack_id_file"] for c in cfgs.values()}) == 4  # each its own running number
    for key in ("save_folder", "optics_file"):
        assert len({c[key] for c in cfgs.values()}) == 4
    assert all(len(c["leds"]) == 1 for c in cfgs.values())


def test_units_that_mean_the_same_device_are_refused():
    cfgs = {n: load_config(p) for n, p in rigs.rigs()["rig1-wf-1c-4x"].units.items()}
    assert "No camera serial number for A, B, C, D" in rigs.unit_problems(cfgs)[0]
    for i, c in enumerate(cfgs.values()):
        c["cameras"][0]["serial"] = 100 + i
    assert rigs.unit_problems(cfgs) == []
    cfgs["B"]["cameras"][0]["serial"] = 100
    cfgs["D"]["board"]["device"] = cfgs["C"]["board"]["device"].lower()
    assert [p.split(" have")[0] for p in rigs.unit_problems(cfgs)] == ["A and B", "C and D"]
    for c in cfgs.values():
        c["_simulate"] = True
    assert rigs.unit_problems(cfgs) == []


@pytest.fixture
def four(tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtCore, QtWidgets

    from labstyle import apply_plot_style, apply_style
    from pyris.gui.units_window import UnitsWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    folder = tmp_path / "rig1-wf-1c-4x"
    shutil.copytree(shipped(rigs.rigs()["rig1-wf-1c-4x"].path).parent, folder,
                    ignore=shutil.ignore_patterns("session.yaml", "settings.yaml", "profiles", "optics.yaml"))
    shared = yaml.safe_load((folder / "rig.yaml").read_text(encoding="utf-8"))
    shared.update(test_stack_id_folder=str(tmp_path / "ids"), lost_frames_folder=str(tmp_path / "lost"), records_folder=str(tmp_path / "records"), min_free_disk_gb=0, simulation={"prerendered": True})
    shared.setdefault("storage", {})["save_details"] = True
    shared["acquisition"].update(roi=[896, 960, 256, 128], exposure_ms=5.0, duration_s=1.0)
    (folder / "rig.yaml").write_text(yaml.safe_dump(shared), encoding="utf-8")
    for n in "ABCD":
        own = yaml.safe_load((folder / n / "rig.yaml").read_text(encoding="utf-8"))
        own["save_folder"] = str(tmp_path / n)
        (folder / n / "rig.yaml").write_text(yaml.safe_dump(own), encoding="utf-8")
    w = UnitsWindow(rigs.read(folder / "rig.yaml"), simulate=True)
    w.show()

    def until(done, timeout_s=60):
        end = time.time() + timeout_s
        while not done():
            assert time.time() < end
            app.processEvents()
            time.sleep(0.003)
    w.until = until
    until(lambda: all(x.engine.state == "idle" for x in w.wins.values()))
    for n, x in w.wins.items():
        x.engine.session = {"subject_id": f"M-{n}"}
    yield w, tmp_path
    w.close()
    w.deleteLater()  # PySide6 keeps a window that was only closed, and each one more makes the next slower to open
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def states(w):
    return [x.engine.state for x in w.wins.values()]


def test_chosen_units_record_together_each_with_its_own_stack_id(four):
    w, folder = four
    w.tiles["C"].box.setChecked(False)
    w._record()
    assert states(w) == ["recording", "recording", "idle", "recording"], [x.problem_text() for x in w.wins.values()]
    # C is started by itself while the others run
    w.wins["C"]._record()
    assert states(w)[2] == "recording"
    assert all(x.engine.still_needs()[0][1] > 0 for x in w.wins.values())
    w.until(lambda: set(states(w)) == {"idle"})
    stacks = {}
    for n in "ABCD":
        (acq,) = (folder / n).glob("*_acq.json")
        meta = json.loads(acq.read_text(encoding="utf-8"))
        assert [r["base"] for r in recordings_today(w.wins[n].cfg)] == [meta["base"]]  # only its own
        assert meta["rig"] == f"rig1-wf-1c-4x {n}" and meta["session"]["subject_id"] == f"M-{n}"
        assert w.wins[n].engine.last_result["problems"] == [] and len(list((folder / n).glob("*.wid"))) == 1
        stacks[n] = meta["stack_id"]
    assert sorted(stacks.values()) == [1, 2, 3, 4] and stacks["C"] == 4


def test_together_all_start_or_none(four):
    w, _ = four
    w.wins["B"].engine.cam_info[0] = None  # not connected
    w._record()
    assert set(states(w)) == {"idle"}
    assert "Nothing was started. Setup B: Camera 0" in w.problems._messages[0]
    w.problems.clear()
    w.tiles["B"].box.setChecked(False)
    w._live()
    assert states(w) == ["live", "idle", "live", "live"]
    w.until(lambda: w.wins["A"]._last_frames)
    w._record()  # from live view: stops it first
    w.until(lambda: states(w) == ["recording", "idle", "recording", "recording"])
    w.until(lambda: set(states(w)) == {"idle"})


def test_settings_of_one_unit_are_copied_to_the_ticked_ones(four):
    w, folder = four
    a, b, c, d = w.wins.values()
    before = {n: x.acquire_settings() for n, x in w.wins.items()}
    b.split_folders.setChecked(True)
    b.cam_folders[0].setText(str(folder / "B2"))
    b._folders_changed()

    def places():
        return [(x.cfg["save_folder"], list(x.cfg["camera_folders"]), x.folder.text()) for x in w.wins.values()]
    folders = places()
    assert len({f[0] for f in folders}) == 4 and folders[1][1][0].endswith("B2")
    a.enforce_fps.setChecked(True)
    a.fps.setValue(50)
    a.binning.setCurrentIndex(1)
    a.duration.setValue(2.5)
    a.cfg["acquisition"]["roi"] = [512, 768, 512, 512]
    a._update_timing()
    b.notes.setText("mine")
    w.tiles["C"].box.setChecked(False)
    d._live()
    w._copy_settings("A")
    assert w.move_btn.isChecked()
    w.move_btn.click()
    want = a.acquire_settings()
    assert want != before["A"] and b.acquire_settings() == d.acquire_settings() == want
    assert c.acquire_settings() == before["C"]
    assert abs(b._sched.fps - 50) < 0.1 and b._sched.fps == a._sched.fps and b.engine.params().roi.width == 512
    assert places() == folders and b.notes.text() == "mine"
    assert b.engine.session["subject_id"] == "M-B"
    seen = d._last_frames
    w.until(lambda: d.engine.state == "live" and d._last_frames and d._last_frames is seen
            and next(iter(d._last_frames.values())).shape == (256, 256))  # Live goes on with the new region
    w._undo_copy()
    assert places() == folders
    assert b.acquire_settings() == before["B"] and d.acquire_settings() == before["D"]
    assert a.acquire_settings() == want and not w.undo_action.isEnabled()
    w.until(lambda: d.engine.state == "live")
    d.engine.stop()
    w.until(lambda: d.engine.state == "idle")
    # to all or none
    b._record()
    w._copy_settings("A")
    assert "Setup B is busy" in w.problems._messages[0] and d.acquire_settings() == before["D"]
    w.until(lambda: b.engine.state == "idle")
    assert b.engine.last_result["problems"] == []
    d.cfg["leds"][0]["name"] = "LED 530"
    w._copy_settings("A")
    assert any("Setup D has another camera" in m for m in w.problems._messages)
    assert b.acquire_settings() == before["B"]


def test_regions_are_moved_in_the_overview(four):
    w, _ = four
    a, b, c, d = w.wins.values()
    w.tiles["C"].box.setChecked(False)
    for x in (a, b):  # a rate that the whole sensor cannot reach
        x.enforce_fps.setChecked(True)
        x.fps.setValue(150)
        x._update_timing()
    b._live()
    w._copy_settings("A")
    assert w.move_btn.isChecked() and [t.moving is not None for t in w.tiles.values()] == [True, True, False, True]
    w.until(lambda: b._last_frames and next(iter(b._last_frames.values())).shape == (2048, 2048))
    w.until(lambda: w.tiles["B"]._shown is not None and w.tiles["B"]._shown.shape == (2048, 2048))
    assert b.problem_text() == ""
    # dropped off the grid and over the edge: the size stays, the place is one that the camera accepts
    for tile, at, want in (("B", (101, 203), [96, 200, 256, 128]), ("D", (3000, -50), [1792, 0, 256, 128])):
        w.tiles[tile].panel.draw_roi.setPos(at)
        assert [w.tiles[tile].moving.x0, w.tiles[tile].moving.y0] == want[:2]
    w.move_btn.click()
    assert [x.cfg["acquisition"]["roi"] for x in (a, b, c, d)] == [
        [896, 960, 256, 128], [96, 200, 256, 128], [896, 960, 256, 128], [1792, 0, 256, 128]]
    assert abs(b._sched.fps - 150) < 1 and b.engine.params().enforce == "fps"
    w.until(lambda: b.engine.state == "live" and next(iter(b._last_frames.values())).shape == (128, 256))
    # Record uses the boxes where they are, also from Live
    w.move_btn.click()
    w.until(lambda: b.engine.state == "live")
    w.tiles["B"].panel.draw_roi.setPos((320, 400))
    w._record()
    assert not w.move_btn.isChecked()
    w.until(lambda: states(w) == ["recording", "recording", "idle", "recording"])
    w.until(lambda: set(states(w)) == {"idle"})
    assert all(x.engine.last_result["problems"] == [] and not x.problem_text() for x in (a, b, d))
    assert b.cfg["acquisition"]["roi"] == [320, 400, 256, 128] and b._last_frames[0].shape == (128, 256)
    # full frame: nothing to move; another page ends the moving
    for x in (a, b, d):
        x._full_frame()
    w.move_btn.click()
    assert not w.move_btn.isChecked()
    w.wins["A"].cfg["acquisition"]["roi"] = [896, 960, 256, 128]
    w.move_btn.click()
    w.tabs.setCurrentIndex(1)
    assert not w.move_btn.isChecked() and a.cfg["acquisition"]["roi"] == [896, 960, 256, 128]


def test_contrast_is_the_same_in_the_overview_and_on_the_page(four):
    w, _ = four
    tile, page = w.tiles["B"].panel, w.wins["B"].panels[0]
    assert all(t.panel.auto.isChecked() for t in w.tiles.values()) and page.auto.isChecked()  # at the start
    w._tick()
    w.auto.click()
    assert not any(t.panel.auto.isChecked() for t in w.tiles.values()) and not page.auto.isChecked()
    tile._set_levels(120.0, 900.0)
    tile.set_gamma(0.5)
    w.tabs.setCurrentIndex(2)
    assert page.levels() == (120.0, 900.0) and page.curve.gamma == 0.5
    page.auto.click()
    page.color_chosen.emit(page.channel, "grey")
    w.tabs.setCurrentIndex(0)
    w._tick()
    assert tile.auto.isChecked() and tile.color == page.color == "grey" and not w.auto.isChecked()
    w.auto.click()
    assert all(t.panel.auto.isChecked() for t in w.tiles.values())


def test_contrast_of_a_tile_stands_beside_the_image(four):
    import numpy as np
    from PySide6 import QtCore, QtTest
    w, _ = four

    def pump(seconds):
        QtTest.QTest.qWait(int(seconds * 1000))
    p, page = w.tiles["A"].panel, w.wins["A"].panels[0]
    pump(0.2)
    assert p.hist_view.geometry().left() >= p.glw.geometry().right() and p.hist_view.height() > p.hist_view.width()
    assert page.hist_view.geometry().top() >= page.glw.geometry().bottom()  # as before on the page of a setup
    p.auto.setChecked(False)
    p.show_frame(np.linspace(0, 65535, 256 * 256).reshape(256, 256).astype(np.uint16), (0, 0, 2048, 2048), 8)
    p.full_range()
    pump(0.2)
    port, left = p.hist_view.viewport(), QtCore.Qt.MouseButton.LeftButton

    def drag(start, dx, dy):
        QtTest.QTest.mouseMove(port, start)
        pump(0.05)
        QtTest.QTest.mousePress(port, left, pos=start)
        for k in range(1, 11):
            QtTest.QTest.mouseMove(port, start + QtCore.QPoint(dx * k // 10, dy * k // 10))
            pump(0.03)
        QtTest.QTest.mouseRelease(port, left, pos=start + QtCore.QPoint(dx, dy))
        pump(0.1)
    drag(p.hist_view.mapFromScene(p.curve.mapToScene(p.curve.handle())), 10, 0)  # to the right: brighter
    assert 0.2 < p.curve.gamma < 0.9 and p.levels() == (0.0, 65535.0)
    white = p.hist_view.mapFromScene(p.hist.vb.mapViewToScene(QtCore.QPointF(p.hist.vb.viewRect().center().x(), 65535)))
    drag(white, 0, p.hist_view.height() // 3)  # white down
    assert p.levels()[0] == 0.0 and 20000 < p.levels()[1] < 60000
    assert p.hist.getHistogramRange()[1] < 65535 * 1.1


def test_overview_shows_progress_and_lost_frames(four):
    w, _ = four
    for n in "CD":
        w.tiles[n].box.setChecked(False)
    a, b = w.tiles["A"], w.tiles["B"]
    w._tick()
    assert (a.frames.text(), a.dropped.text(), a.queue.text()) == ("–", "– dropped", "queue –")
    # B is opened again with a camera that loses three images
    path = w.rig.units["B"]
    own = yaml.safe_load(path.read_text(encoding="utf-8"))
    own["simulation"] = {"prerendered": True, "lose_frames": [30, 31, 60]}
    path.write_text(yaml.safe_dump(own), encoding="utf-8")
    old = w.wins["B"]
    old.close()
    w.until(lambda: w.wins.get("B", old) is not old and w.wins["B"].engine.state == "idle")
    win = w.wins["B"]
    win.engine.session = {"subject_id": "M-B"}
    for n in "AB":
        w.wins[n].duration.setValue(3.0)
    w._record()
    w.until(lambda: b.dropped.text() == "3 dropped" and win.engine.state == "recording")  # while it runs
    assert a.dropped.text() == "0 dropped" and 0 < a.progress.value() < a.progress.maximum()
    assert a.name_label.text() == w.wins["A"].recording != ""
    w.until(lambda: set(states(w)) == {"idle"})
    w._tick()
    done, planned = a.frames.text().split(" / ")
    assert done == planned and a.progress.value() == a.progress.maximum()
    assert b.dropped.text() == "3 dropped" and "3 frames lost" in win.state_shown()[1]
    assert win.f_dropped.text() == "3 frames"
    box = win._lost_box  # a warning that holds up nothing, only from the camera that lost some
    assert box.isVisible() and not box.isModal() and box.text().endswith(": 3 frames were lost") and w.wins["A"]._lost_box is None
    folder = path.parents[2]
    (listed,) = folder.rglob("*_frames.csv")
    assert listed.parent == folder / "records" / "0" and (folder / "B" / listed.name.replace("_frames.csv", ".wid")).exists() and not list((folder / "lost").iterdir())
    w.wins["A"]._live()
    w._tick()
    assert a.frames.text() == "–" and a.progress.value() == 0 and a.name_label.text() == ""


def test_overview_shows_the_free_space(four, monkeypatch):
    import types

    from pyris.engine.files import DriveSpace
    w, folder = four
    free = {"gb": 500.0}
    monkeypatch.setattr("pyris.engine.files.shutil.disk_usage", lambda p: types.SimpleNamespace(free=free["gb"] * 1e9))
    monkeypatch.setattr("pyris.engine.files.SPACE", DriveSpace())  # nothing is known from before
    rate = sum(r for x in w.wins.values() for _, r in x._loads.values()) / 1e6
    w._show_disk()
    assert "500 GB free" in w.disk.text() and f"at {rate:,.0f} MB/s" in w.disk.text()  # one drive: rates added
    for n, t in w.tiles.items():
        assert "500 GB free" in t.disk.text() and t.disk.text().endswith(str(folder / n))
    w.tiles["C"].box.setChecked(False)  # not together with the others: its own rate
    assert f"at {rate / 4:,.0f} MB/s" in w.tiles["C"].disk.text() and f"at {rate * 3 / 4:,.0f} MB/s" in w.disk.text()
    monkeypatch.setattr("pyris.engine.files.SPACE", DriveSpace())  # nothing is known from before
    free["gb"] = 0.0
    w._show_disk()
    assert "not enough" in w.disk.text() and "not enough" in w.tiles["A"].disk.text()
    w._record()
    assert set(states(w)) == {"idle"} and "Not enough disk space" in w.problems._messages[0]


def test_binning_can_be_changed_in_live(four):
    w, _ = four
    a = w.wins["A"]
    a._live()
    w.until(lambda: a._last_frames)
    assert a._last_frames[0].shape == (128, 256)
    a.binning.setCurrentIndex(1)
    w.until(lambda: a._last_frames[0].shape == (64, 128))
    assert a.engine.state == "live" and not a.problem_text()


def test_changing_the_profile_of_one_unit_leaves_the_others_running(four):
    from pyris.engine import profiles
    w, _ = four
    a, b = w.wins["A"], w.wins["B"]
    b._store_profile("Test")
    w.tabs.setCurrentIndex(2)
    b._store_profile("Test")
    a._live()
    b.next_profile = ""
    b.close()
    w.until(lambda: w.wins.get("B") not in (None, b) and w.wins["B"].engine.state == "idle")
    assert w.wins["A"] is a and a.engine.state == "live"
    assert w.pages.currentWidget() is w.wins["B"] and not w.wins["B"].cfg.get("_profile")
    assert profiles.names(w.rig.units["B"]) == ["Test"] and profiles.names(w.rig.units["A"]) == []


def test_detached_images_of_several_units(four):
    w, _ = four
    images = {n: x.panels[0] for n, x in w.wins.items()}
    for n in "AB":
        w.wins[n].detach.take_out(images[n])
    a, b = images["A"].window(), images["B"].window()
    assert a.isVisible() and b.isVisible() and w.pages.currentIndex() == 0  # beside the overview
    assert a.windowTitle().endswith(" A") and b.windowTitle().endswith(" B")
    assert set(w.wins["A"].detach.handles(a)) == {int(w.winId()), int(b.winId())}  # to snap to
    images["A"]._set_levels(100.0, 900.0)
    w.tabs.setCurrentIndex(2)
    assert images["A"].levels() == w.tiles["A"].panel.levels() == (100.0, 900.0)
    a.setGeometry(50, 80, 640, 500)
    x = w.wins["A"]
    assert x._store_profile("Anna")
    assert [p["part"] for p in x.cfg["display"]["windows"]] == ["Acquire, Image 1"]  # the main window is of all four
    x.next_profile, x._may_close = "Anna", True
    x.close()  # opens again with this profile
    assert not a.isVisible() and b.isVisible()
    w.until(lambda: w.wins.get("A") not in (None, x) and w.wins["A"].detach.out)
    again = w.wins["A"].panels[0].window()
    g = again.geometry()
    assert again.isVisible() and (g.width(), g.height()) == (640, 500)
    assert abs(g.x() - 50) <= 3 and abs(g.y() - 80) <= 3  # the test screen has frames of 2 px
    assert not w.wins["A"]._profile_changed()


def test_start_dialog_for_several_units():
    from PySide6 import QtWidgets

    from pyris.gui.profile_dialog import ProfileDialog
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    rig = rigs.rigs()["rig1-wf-1c-4x"]
    d = ProfileDialog(rig.path, rigs=[rig], simulate=True)
    assert d.open_btn.isEnabled() and not d.new_btn.isEnabled() and "A, B, C, D" in d.info.text()
    d.deleteLater()


def test_a_recording_is_looked_after_while_another_unit_waits_for_its_folder(four, monkeypatch):
    """All units run in the thread of the window: a slow file server of one must not hold the files of the others."""
    import time

    from pyris.engine import files
    w, _ = four
    polled, real = [], files._try_writing
    monkeypatch.setattr(files, "_try_writing", lambda folder: (time.sleep(0.5), real(folder)))
    a, b = w.wins["A"].engine, w.wins["B"].engine
    a_poll = a.poll
    monkeypatch.setattr(a, "poll", lambda: (polled.append(1), a_poll())[1])
    monkeypatch.setattr(a, "state", "recording")
    b.meanwhile()
    assert polled
    polled.clear()
    assert files.check_disks([(files.camera_folder(b.cfg, 0), 0)], 0, meanwhile=b.meanwhile) is None
    assert len(polled) > 5
    a.state = "idle"
