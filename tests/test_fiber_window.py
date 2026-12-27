"""The window of a fiber photometry setup, with simulated devices."""

import time
from pathlib import Path

import numpy as np
import pytest
import yaml

from pyris.engine.config import REPO_ROOT, load_config
from pyris.engine.fiber import fiberfile
from pyris.engine.fiber.simulation import CENTRES
from pyris.engine.fiber.traces import Roi
from pyris.engine.playback import Movie, Recording, find_recordings


@pytest.fixture
def window(tmp_path, monkeypatch, request):
    """param: settings of the board that are different, or the name of another laser."""
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style
    from pyris.engine.fiber.engine import FiberEngine
    from pyris.gui.fiber.window import FiberWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    cfg = load_config(REPO_ROOT / "rigs" / "rig8-fiber" / "rig.yaml")
    cfg["_simulate"] = True
    cfg["_path"] = str(tmp_path / "rig.yaml")
    for key in ("save_folder", "records_folder", "lost_frames_folder", "test_stack_id_folder"):
        cfg[key] = str(tmp_path / key)
    cfg["optics_file"] = str(tmp_path / "optics.yaml")
    cfg["min_free_disk_gb"] = 0
    cfg["fiber"].update(sets_folder=str(tmp_path / "sets"), protocols_folder=str(tmp_path / "protocols"))
    cfg["fiber"]["scan"].update(points=12, half_width_v=0.6, fine_points=0)
    cfg["fiber"]["aligned"].update(frames_before=10, frames_after=20)
    param = getattr(request, "param", {})
    if isinstance(param, str):
        cfg["hardware"]["laser"] = param
    else:
        cfg["board"].update(param)
    w = FiberWindow(FiberEngine(cfg))
    w.resize(1920, 1010)  # a maximised window on 1920 x 1080, less title and task bar
    w.show()

    def pump(seconds=0.3, until=None):
        end = time.time() + seconds
        while time.time() < end if until is None else not until():
            assert until is None or time.time() < end, w.engine.messages[-3:]
            app.processEvents()
            time.sleep(0.003)
    w.pump = pump
    pump(30, lambda: w.engine.state == "idle")
    w.engine.set_fibers([Roi(f"f{i}", *CENTRES[i], 20, number=i + 1) for i in (0, 4)])
    w.fibers_panel.show_fibers()
    w.fibers_panel.changed.emit()
    w.mouse.id.setText("AB_261224_001")
    pump()
    yield w
    w._may_close = True  # no question when a test has failed during a recording
    w.close()
    pump(0.05)


def page(w, name):
    w.show_page(name)
    w.pump(0.1)


def test_pages_and_column(window):
    w = window
    assert w.pages.count() == len(w.PAGES) == len(w.PAGE_ICONS)
    for name in w.PAGES:
        page(w, name)
    page(w, "Acquire")
    column = w.left_scroll
    w.pump(10, lambda: column.verticalScrollBar().maximum() == 0)  # the top bar gets higher with the first values of CPU and RAM; the column follows
    assert column.widget().minimumSizeHint().width() <= column.viewport().width()
    assert "No stimulation" in w.protocol_words.text()


def test_scan_protocol_and_playback(window, monkeypatch):
    w, e = window, window.engine
    shown = []
    monkeypatch.setattr(w, "_error", lambda error: shown.append(str(error)))
    w._live()
    w.pump(10, lambda: len(w.traces_page.numbers) > 10)
    page(w, "Fiber scan")
    w.scan_page.find_btn.click()
    w.pump(30, lambda: e.scan_result is not None and e.state == "live")  # Live goes on after it
    assert w.fibers_panel.scan_locked and len(w.scan_page.go_btns) == 2
    w.scan_page.go_btns[1].click()
    assert np.allclose(e.hand_volts, e.fiber_volts()[5])

    w.protocol_btn.click()
    p = w.protocol_page
    assert w.pages.currentWidget() is w.stim and p.isVisible() and p.isEnabled()
    p.new()
    p._add_row()
    for key, value in {"baseline_before_ms": 1000, "baseline_after_ms": 1000, "pre_ms": 400, "stim_ms": 200, "post_min_ms": 400,
                       "post_max_ms": 500}.items():
        p.times[key][1].setValue(value)
    p.blocks.setValue(2)
    p.table.item(0, 1).setText("500")
    assert any("mW" in t for t in p.errors)
    p.table.item(0, 1).setText("2")
    assert not p.errors
    w._record()
    assert "not saved" in shown.pop() and e.state == "live"
    p._write("short one")
    assert "short one" in w.protocol_words.text()
    assert p.expected_s() == pytest.approx(2 + 2 * 1.05, abs=0.1)
    w._record()
    w.pump(10, lambda: e.state == "recording" and not w.protocol_page.isEnabled())
    assert not w.exp.isEnabled()
    assert "2 trials" in w.trial_words.text() and w.protocol_words.isHidden()
    pulses, = w.stim_strip.rows  # below the traces, whose axis counts frames; the light is in the gap after the exposure
    assert pulses.name == "Opto" and pulses.nm == 473 and len(pulses.on) == 2 * 10
    assert np.allclose(pulses.on % 1, pulses.on[0] % 1) and 11 / 20 < pulses.on[0] % 1 < pulses.off[0] % 1
    w.pump(20, lambda: e.state == "idle")
    w.pump(0.2)
    assert not shown and not e.last_result["problems"]
    assert w.traces_page.aligned.store.powers() == [2.0] and w.traces_page.aligned.store.trials(2.0).shape[0] == 2

    folder = Path(e.cfg["save_folder"])
    r, = find_recordings([folder])
    movie = fiberfile.read_tif(folder / f"{r['base']}.tif")
    rec = Recording(r)
    assert rec.movies[0].n == len(movie) and rec.movies[0].fps == pytest.approx(50)
    assert np.array_equal(rec.movies[0].frame(7), movie[7]) and not rec.movies[0].problems
    assert np.array_equal(np.stack(list(rec.movies[0].rows([3, 9], 10, 20))), movie[[3, 9], 10:20])
    assert Recording.from_file(folder / f"{r['base']}_config.h5").base == r["base"]
    assert isinstance(rec.movies[0], Movie)
    page(w, "Playback")
    w.pump(10, lambda: w.playback._rec is not None and w.playback._rec.base == r["base"])


def test_opto_is_left_out_on_the_stim_page(window):
    w, e = window, window.engine
    page(w, "Stim")
    w.protocol_page.new()
    w.protocol_page._add_row()
    w.pump(0.2)
    assert w.duration.isHidden() and "new protocol" in w.protocol_words.text()
    w.stim.use_btns["opto"].click()
    w.pump(10, lambda: not w.protocol_page.isEnabled() and not w.duration.isHidden() and "left out" in w.protocol_words.text())
    assert not w.protocol_page.isEnabled() and not w.duration.isHidden() and "left out" in w.protocol_words.text()
    with pytest.raises(RuntimeError, match="Stimulation page"):
        e.start_protocol(w.protocol_page.read())
    w.duration.setValue(0.4)
    w._record()
    w.pump(10, lambda: e.state == "recording")
    w.pump(20, lambda: e.state == "idle")
    assert not e.last_result["problems"] and not w.stim_strip.rows
    w.pump(10, w.stim.use_btns["opto"].isEnabled)  # the window sees the end of the recording a moment later
    w.stim.use_btns["opto"].click()
    w.pump(10, w.duration.isHidden)
    assert w.protocol_page.isEnabled()


def test_whole_sensor(window):
    w, e = window, window.engine
    w.whole.setChecked(True)
    w._live()
    w.pump(10, lambda: w._last_frames)
    w.pump(0.3)
    assert w._last_frames[0].shape == (1200, 1200) and w.recorded.isVisible()
    w.whole.setChecked(False)
    w.pump(10, lambda: e.state == "live" and w._last_frames and w._last_frames[0].shape == (160, 400))
    assert not w.recorded.isVisible()


def test_duration_with_units(window):
    w = window
    d = w.duration
    d.setValue(90)
    d.unit.setCurrentIndex(d.unit.findText("min"))
    assert d.box.value() == 1.5
    d.unit.setCurrentIndex(d.unit.findText("ms"))
    assert d.box.value() == 90000 and d.value() == 90
    d.box.setValue(1500)
    w._update_timing()
    assert w.cfg["acquisition"]["duration_s"] == 1.5 and "until" in w.until.text()


@pytest.mark.parametrize("window", [{"frames_started_by": "camera"}], indirect=True)
def test_camera_at_its_own_rate(window):
    w = window
    assert w.fps.isReadOnly() and w.fps.value() > 60
    w.exp.setValue(20)
    w._timing_changed()
    assert w.fps.value() < 45
    assert "itself" in w.pulse_text.text()
    w.pump()
    assert w.left_scroll.verticalScrollBar().maximum() == 0


def test_settings_and_cooling(window, tmp_path):
    w, e = window, window.engine
    page(w, "Settings")
    names = [s[0] for s in w.settings.sections]
    w.settings.nav.setCurrentRow(names.index("Fibers"))
    fields = {f.path: f.widget for f in w.settings._current()[3]}
    fields["fiber", "scan", "half_width_v"].setValue(9)
    w.settings.apply()
    assert "galvo limits" in w.settings.msg.text()
    fields["fiber", "scan", "half_width_v"].setValue(0.8)
    fields["fiber", "aligned", "frames_before"].setValue(25)
    w.settings.apply()
    assert e.cfg["fiber"]["scan"]["half_width_v"] == 0.8 and w.traces_page.aligned.store.n_before == 25
    page(w, "Devices")
    c = w.devices.cooling.cameras[0]
    assert not c.set_btn.isEnabled()
    c.fan.setCurrentIndex(c.fan.findData("Low"))
    c.temperature.setValue(-5)
    c.set_btn.click()
    w.pump(5, lambda: "-5.0" in c.now.text() and "fan low" in c.now.text())
    w.pump(0.1)
    assert e.cfg["cameras"][0]["fan_speed"] == "Low" and not c.set_btn.isEnabled()
    assert "temperature_c: -5" in (tmp_path / "settings.yaml").read_text()


def test_the_laser_panel_says_which_laser_it_is(window):
    from PySide6 import QtWidgets
    titles = [t.text() for t in window.laser_panel.findChildren(QtWidgets.QLabel) if t.property("kind") == "panel-title"]
    assert titles == ["Laser · Coherent OBIS 473 nm"]
    assert window.optics.laser_nm.value() == 473  # also in the example that is shown until the filters are entered


def test_another_laser_is_chosen_from_its_panel(window, tmp_path):
    w = window
    w.laser_panel.choose_btn.click()
    assert w.PAGES[w.pages.currentIndex()] == "Settings" and w.settings._current()[0] == "General"
    laser = next(f.widget for f in w.settings._current()[3] if f.path == ("hardware", "laser"))
    assert laser.currentData() == "obis-473" and laser.isEnabled()
    laser.setCurrentIndex(laser.findData("obis-637"))
    w.settings.apply()
    saved = yaml.safe_load((tmp_path / "settings.yaml").read_text())
    assert saved["hardware"]["laser"] == "obis-637"
    assert saved["laser"]["name"] == "" and saved["laser"]["wavelength_nm"] is None  # nothing of the 473 nm laser
    assert w.engine.cfg["laser"]["wavelength_nm"] == 473  # the running program keeps its laser


@pytest.mark.parametrize("window, title", [("obis-637", "Laser · OBIS 637 nm"), ("ttl-laser", "Laser")], indirect=["window"])
def test_the_chosen_laser_is_the_one_that_is_named(window, title):
    from PySide6 import QtWidgets
    assert title in [t.text() for t in window.laser_panel.findChildren(QtWidgets.QLabel) if t.property("kind") == "panel-title"]
