"""The window of a miniscope setup that was made in the start window, with simulated devices."""

import time

import pytest
import yaml

from pyris import rigs
from pyris.engine import computer, newrig
from pyris.engine.config import load_config, top_count
from pyris.engine.miniscope import corrected
from pyris.engine.playback import open_movie


@pytest.fixture
def window(request, tmp_path, monkeypatch):
    camera = getattr(request, "param", "miniscope-v4-bno")
    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style
    monkeypatch.setattr(rigs, "RIG_FOLDER", tmp_path / "rigs")
    cfg = newrig.empty("miniscope")
    for kind, device in (("camera", camera), ("board", "no-board"), ("commutator", "open-ephys-commutator")):
        newrig.choose(cfg, kind, device)
    path = tmp_path / "rigs" / "rig9-miniscope" / "rig.yaml"
    newrig.write(path, cfg)
    cfg = load_config(path)
    cfg.update(_simulate=True, save_folder=str(tmp_path / "raw"), records_folder=str(tmp_path / "records"), test_stack_id_folder=str(tmp_path / "ids"),
               lost_frames_folder=str(tmp_path / "lost"), optics_file=str(tmp_path / "optics.yaml"), min_free_disk_gb=0)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    w = rigs.load_class("miniscope", window=True)(rigs.load_class("miniscope")(cfg))

    def until(done, seconds=30):
        end = time.monotonic() + seconds
        while not done():
            assert time.monotonic() < end, "took too long"
            app.processEvents()
            time.sleep(0.003)
    w.until = until
    w.show()
    until(lambda: w.engine.state != "starting")
    yield w
    w._may_close = True
    w.close()
    app.processEvents()


def test_a_recording_with_light_focus_and_commutator(window, tmp_path):
    from pyris.gui.commutator_panel import CommutatorPanel
    w, e = window, window.engine
    assert top_count(w.cfg) == 255
    panel, = w.findChildren(CommutatorPanel)
    w._live()
    w.until(lambda: e.state == "live" and e.latest_frame(0) is not None)
    w.light._box.setValue(20)
    w.background_btn.setChecked(True)
    w.register_btn.setChecked(True)
    w.until(lambda: panel.follow_btn.isEnabled())
    panel.follow_btn.click()
    w.until(lambda: e.commutator.device.orders)  # the simulated head turns
    e.stop()
    w.until(lambda: e.state == "idle")
    assert e.commutator.following
    e.start_recording(duration_s=1.0)
    w.until(lambda: e.state == "idle" and e.recordings)
    assert e.recordings[-1]["status"] == "Saved", e.messages
    file, = (tmp_path / "raw").rglob("*_ch*")  # a new setup records straight into NWB
    movie = open_movie(file)
    assert file.suffix == ".nwb" and str(movie.info["Bits_per_pixel"]) == "8" and corrected.fits(movie)
    assert list((tmp_path / "records").rglob("*_miniscope.csv")), e.messages


@pytest.mark.parametrize("window", ["miniscope-v3", "miniscope-v4-two-leds", "miniscope-lfov"], indirect=True)
def test_a_model_shows_only_what_it_has(window, tmp_path):
    w, e = window, window.engine
    model = w.cfg["hardware"]["camera"]
    assert w.focus.isVisibleTo(w) == (model != "miniscope-v3") and w.light2.isVisibleTo(w) == (model == "miniscope-v4-two-leds")
    assert (e.commutator is None) == (model == "miniscope-v3") == (not w.head.isVisibleTo(w))
    w.light._box.setValue(20)
    w.light2._box.setValue(30)
    w._send()
    e.start_recording(duration_s=1.0)
    w.until(lambda: e.state == "idle" and e.recordings)
    assert e.recordings[-1]["status"] == "Saved", e.messages
    file, = (tmp_path / "raw").rglob("*_ch*.nwb")
    about = {k: str(v) for k, v in open_movie(file).info.items()}
    assert about["LED_percent"] == "20" and about.get("LED2_percent") == ("30" if model == "miniscope-v4-two-leds" else None)
    table, = (tmp_path / "records").rglob("*_miniscope.csv")
    head = table.read_text(encoding="utf-8").splitlines()[0].split(",")
    assert ("qw" in head) == (model != "miniscope-v3") and ("led2_percent" in head) == (model == "miniscope-v4-two-leds")


def test_level_and_nose_down_make_the_angles_those_of_the_head(window):
    w, e = window, window.engine
    from pyris.engine.miniscope.orientation import _times, from_angles
    built_in = from_angles(90, 10, 0)  # the nose is at the side of the sensor
    assert not w.head.nose_btn.isEnabled() and "mixed up" in w.head.nose_state.text()
    e.pose = tuple(_times(from_angles(50, 0, 0), built_in))
    w.head.level_btn.click()
    w.head.nose_btn.click()  # not tilted
    assert not w.cfg["miniscope"]["nose"]
    tilted = tuple(_times(from_angles(50, -40, 0), built_in))
    e.pose = tilted
    w.head.nose_btn.click()
    assert len(w.cfg["miniscope"]["nose"]) == 3 and "mixed up" not in w.head.nose_state.text()
    assert e.angles([tilted])[0][1:] == pytest.approx((-40, 0), abs=1e-6)
    w.head.sensor_btn.click()
    assert not w.cfg["miniscope"]["held_level"] and not w.cfg["miniscope"]["nose"]


def test_a_camera_process_that_dies_says_that_the_light_may_be_on(window):
    w, e = window, window.engine
    w._live()
    w.until(lambda: e.state == "live" and e.latest_frame(0) is not None)
    e.cam_proc[0].kill()
    w.until(lambda: any("may still be on" in str(m) for m in e.messages))


def test_the_commutator_is_chosen_in_the_settings(window):
    w = window
    w.show_page("Settings")
    page = w.settings
    names = [name for name, *_ in page.sections]
    page.nav.setCurrentRow(names.index("Commutator"))
    fields = {tuple(f.path): f for f in page._current()[3]}
    fields["hardware", "commutator"].widget.setCurrentIndex(fields["hardware", "commutator"].widget.findData("ezstepper-commutator"))
    page.apply()
    text = page.msg.text()
    assert "Restart the program" in text and "Turns of the motor" in text, text
    saved = yaml.safe_load((rigs.RIG_FOLDER / "rig9-miniscope" / "settings.yaml").read_text(encoding="utf-8"))
    assert saved["hardware"]["commutator"] == "ezstepper-commutator"


def test_the_recommended_computer_counts_what_a_miniscope_gives():
    cfg = newrig.empty("miniscope")
    newrig.choose(cfg, "camera", "miniscope-v4")
    assert computer.wanted(cfg).rate == pytest.approx(2 * 608 * 608 * 30)
