"""Choosing another camera, light source or laser in the running program."""

import time

import pytest
import yaml

from pyris.drivers import catalogue, devices
from pyris.engine import newrig
from pyris.engine.config import REPO_ROOT, complete, load_config


@pytest.fixture
def window(tmp_path, monkeypatch, request):
    """param: the setup, and settings that are different."""
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style
    from pyris import rigs
    rig, more = getattr(request, "param", ("rig1-wf-2c", {}))
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    cfg = load_config(REPO_ROOT / "rigs" / rig / "rig.yaml")
    cfg["_simulate"], cfg["_path"], cfg["min_free_disk_gb"] = True, str(tmp_path / "rig.yaml"), 0
    for key in ("save_folder", "records_folder", "lost_frames_folder", "test_stack_id_folder"):
        cfg[key] = str(tmp_path / key)
    cfg["optics_file"] = str(tmp_path / "optics.yaml")
    for section, values in more.items():
        cfg[section].update(values)
    engine = cfg["rig"].get("engine", "widefield")
    w = rigs.load_class(engine, window=True)(rigs.load_class(engine)(complete(cfg)))
    w.resize(1920, 1010)
    w.show()
    end = time.time() + 30
    while w.engine.state != "idle":
        assert time.time() < end, w.engine.messages[-3:]
        app.processEvents()
        time.sleep(0.003)
    yield w
    w._may_close = True
    w.close()
    app.processEvents()


def _field(w, path):
    return next(f for f in w.settings._current()[3] if tuple(f.path) == path)


def _choose(w, path, device):
    """As with the mouse: the menu on Acquire, then the list in Settings."""
    w.device_menu.fill()
    w.nav.setCurrentRow(0)
    from pyris.gui.device_menu import named
    k = [p for _words, p in named(w.engine)].index(path)
    w.device_menu.names.actions()[k].trigger()
    assert w.PAGES[w.pages.currentIndex()] == "Settings"
    box = _field(w, path).widget
    assert box.findData(device) >= 0
    box.setCurrentIndex(box.findData(device))
    box.activated.emit(box.currentIndex())


def _saved(tmp_path):
    return yaml.safe_load((tmp_path / "settings.yaml").read_text())


def test_the_menu_names_what_the_setup_has(window):
    from pyris.gui.device_menu import named
    words = [t for t, _ in named(window.engine)]
    assert words[0].startswith("Camera 0: ") and "not found" not in words[0] and any(t.startswith("Light source 0: LED 470") for t in words)
    assert not any("Laser" in t for t in words)  # not on this setup now


def test_another_light_source_fills_in_its_led(window, tmp_path):
    w, before = window, window.engine.cfg["leds"][0].copy()
    _choose(w, ("leds", 0), "led-405")
    assert _field(w, ("leds", 0, "name")).value() == "LED 405" and _field(w, ("leds", 0, "center_nm")).value() == 405
    w.settings.apply()
    led = _saved(tmp_path)["leds"][0]
    assert (led["name"], led["center_nm"], led["do_line"]) == ("LED 405", 405, before["do_line"])  # the line stays
    assert len(_saved(tmp_path)["leds"]) == len(w.engine.cfg["leds"])
    assert w.engine.cfg["leds"][0] == before  # until the restart
    assert "Restart" in w.settings.msg.text()


def test_a_light_source_with_a_driver_and_one_of_any_wavelength(window, tmp_path):
    w = window
    _choose(w, ("leds", 0), "led-565-dc22")  # the setup has this wavelength already
    assert _field(w, ("leds", 0, "driver")).value() == "dc22" and _field(w, ("leds", 0, "current_percent")).value() == 80
    assert not _field(w, ("leds", 0, "current_percent")).box.isHidden()
    suffixes = [_field(w, ("leds", j, "suffix")).value() for j in (0, 1)]
    assert len(set(suffixes)) == 2, suffixes  # two channels never write into one file
    _choose(w, ("leds", 0), "led-other")
    assert _field(w, ("leds", 0, "current_percent")).box.isHidden() and _field(w, ("leds", 0, "driver")).value() == ""
    _field(w, ("leds", 0, "center_nm")).widget.setValue(625)
    assert _field(w, ("leds", 0, "name")).value() == "LED 625" and _field(w, ("leds", 0, "suffix")).value() == "led625"
    _field(w, ("leds", 0, "center_nm")).widget.setValue(530)
    assert _field(w, ("leds", 0)).value() == "led-530"  # found by its wavelength
    _field(w, ("leds", 1, "suffix")).widget.setText("led530")
    w.settings.apply()
    assert "another LED" in w.settings.msg.text() and not (tmp_path / "settings.yaml").exists()


@pytest.mark.parametrize("window", [("rig1-wf-2c", {"sensor": {"trigger_delay_us": 40}})], indirect=True)
def test_another_camera_takes_nothing_from_the_one_before(window, tmp_path):
    w = window
    w.engine.cfg["cameras"][0].update(serial=4711, temperature_c=5)
    _choose(w, ("hardware", "camera"), "pco-panda-42")
    w.settings.apply()
    saved = _saved(tmp_path)
    assert saved["hardware"]["camera"] == "pco-panda-42" and saved["sensor"]["trigger_delay_us"] == 0
    assert saved["cameras"][0]["serial"] == 0 and saved["cameras"][0]["temperature_c"] == ""
    assert saved["cameras"][0]["suffix"] == w.engine.cfg["cameras"][0]["suffix"]


def test_naming_the_camera_that_is_there_changes_nothing_else(window, tmp_path):
    w = window
    w.engine.cfg["cameras"][0]["serial"] = 4711
    w.engine.cfg["_devices"] = {"camera 0": "pco-edge-42-cl"}  # it was found automatically before
    _choose(w, ("hardware", "camera"), "pco-edge-42-cl")
    w.settings.apply()
    assert _saved(tmp_path)["hardware"]["camera"] == "pco-edge-42-cl" and "cameras" not in _saved(tmp_path)


@pytest.mark.parametrize("window", [("rig8-fiber", {})], indirect=True)
def test_fiber_photometry(window, tmp_path):
    w = window
    _choose(w, ("leds", 0), "led-470")
    assert _field(w, ("leds", 0, "suffix")).value() == "fibers"  # the setup's own
    w.settings.apply()
    assert _saved(tmp_path)["leds"][0]["center_nm"] == 470
    _choose(w, ("hardware", "camera"), "pco-edge-42-cl")
    w.settings.apply()
    assert _saved(tmp_path)["hardware"]["camera"] == "pco-edge-42-cl"


@pytest.mark.parametrize("window", [("rig8-fiber", {"acquisition": {"roi": [1300, 520, 400, 160]}})], indirect=True)
def test_a_region_outside_a_smaller_sensor_becomes_the_full_frame(window):
    s = window.engine.sensor
    assert window.engine.cfg["acquisition"]["roi"] == [0, 0, s.width, s.height]


def test_which_light_an_led_is():
    assert catalogue.light({"center_nm": 470}) == "led-470" and catalogue.light({"center_nm": 565, "driver": "dc22"}) == "led-565-dc22"
    assert devices()[catalogue.light({"center_nm": 611})].entry["leds"]["center_nm"] is None


def test_a_setup_from_the_window_does_not_use_a_device_that_nobody_has_wired(tmp_path):
    cfg = newrig.empty("widefield")
    newrig.choose(cfg, "camera", "pco-edge-42-cl")
    newrig.choose(cfg, "board", "ni-board")
    newrig.add(cfg, devices()["led-470"])
    path = tmp_path / "rig9-wf" / "rig.yaml"
    path.parent.mkdir()
    for k, p in enumerate(catalogue.places(cfg)):
        if p.needed and p.value(cfg) is None:
            newrig.enter(cfg, p, f"port0/line{k}" if p.wire.kind.startswith("do") else p.wire.example)
    assert not newrig.not_ready(cfg)
    path.write_text(yaml.safe_dump(newrig.rig_file(cfg)))
    now = load_config(path)
    now["_simulate"] = False
    now["leds"][0]["do_line"] = ""
    assert "LED 470" in newrig.refusal(now)
    assert not newrig.refusal({**now, "_simulate": True})  # simulated only when it was chosen
    now["hardware"]["camera"] = "pco-panda-42"
    assert newrig.not_checked(now) == ["Camera"]
