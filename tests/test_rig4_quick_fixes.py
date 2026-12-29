"""What a test at a two-photon setup of the lab asked for: fewer things on the screen, and defaults for users who start for the first time."""

import copy

import pytest
from test_twophoton_engine import make, until

from pyris import drivers, rigs
from pyris.engine import profiles, server
from pyris.engine.config import defaults, load_config
from pyris.engine.twophoton.engine import TwoPhotonEngine


def test_a_new_user_starts_with_the_defaults_of_the_lab(tmp_path, monkeypatch):
    monkeypatch.setattr(profiles.users, "folder", lambda cfg_path=None: tmp_path)
    path = rigs.rigs()["rig4-2p"].path
    cfg = profiles.load(profiles.create("anna", path), path)
    assert cfg["acquisition"]["average"] == 1 and cfg["acquisition"]["piezo_amplitude_v"] == 9.0
    assert set(cfg["display"]["channel_colors"].values()) == {"grey"}
    cfg["acquisition"]["average"] = 8  # their own choice stays
    profiles.save("anna", cfg, None)
    assert profiles.load("anna", path)["acquisition"]["average"] == 8


def by_hand(tmp_path, nm=None, **scanner):
    tmp_path.mkdir(exist_ok=True)
    cfg = make(tmp_path)
    drivers.apply(cfg, "laser-by-hand")
    cfg["hardware"]["imaging_laser"], cfg["imaging_laser"]["fixed_nm"] = "laser-by-hand", nm
    cfg["scanner"].update({"shutter_line": "port0/line0", **scanner})
    return cfg


def test_the_laser_that_is_run_by_hand_has_the_wavelength_that_was_typed(tmp_path):
    laser, _, _ = drivers.connect({**by_hand(tmp_path), "_simulate": False}, "imaging_laser")
    assert laser.connected and "wavelength_nm" not in laser.status() and laser.status()["shutter"] is None
    laser.set_wavelength(920)
    assert laser.status()["wavelength_nm"] == 920
    with pytest.raises(ValueError, match="outside 690 to 1040 nm"):
        laser.set_wavelength(1300)
    laser.close()
    known = drivers.connect({**by_hand(tmp_path / "b", 910), "_simulate": False}, "imaging_laser")[0]
    assert known.status()["wavelength_nm"] == 910


def test_the_panel_of_a_laser_that_is_run_by_hand(tmp_path):
    pytest.importorskip("PySide6")
    from PySide6 import QtWidgets

    from pyris.gui.twophoton.window import TwoPhotonWindow
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    e = TwoPhotonEngine(by_hand(tmp_path))
    e.wait_ready()
    w = TwoPhotonWindow(e)
    panel = w.laser

    def look():
        w._tick()
        panel.update_state()
        return panel.scan_shutter.text()
    try:
        until(e, lambda: e.links["imaging_laser"].state and e.shutter_open is not None)
        assert look() == "Shutter closed" and panel.shutter.isHidden() and panel.laser_state.isHidden()
        assert panel.nm.text() == "Not entered" and panel.nm.isEnabled() and e.wavelength_nm == 0
        panel._wavelength()  # nothing was typed
        assert panel.status.isHidden()
        panel.nm.setValue(920)
        panel._wavelength()
        until(e, lambda: e.wavelength_nm == 920)
        w._live()
        until(e, lambda: e.shutter_open)
        assert look() == "Shutter open" and panel.nm.value() == 920 and panel.scan_shutter.lit
        panel.scan_shutter.click()
        until(e, lambda: not e.shutter_open)
        assert look() == "Shutter closed" and not panel.scan_shutter.lit and e.state == "live"
        panel.scan_shutter.click()
        until(e, lambda: e.shutter_open)
        e.stop()
        until(e, lambda: e.state == "idle" and not e.shutter_open)
        assert look() == "Shutter closed"
        panel.scan_shutter.click()  # the beam would stand still
        assert "Press Live first" in panel.status.text() and not panel.scan_shutter.isChecked()
        e.start_recording()
        with pytest.raises(RuntimeError, match="stays open during a recording"):
            e.set_scan_shutter(False)
        e.wait_idle(30)
        assert not e.last_result["problems"]
        assert "920" in str(e.recordings[-1]) or e.light_state()["nm"] == 920
    finally:
        assert w.close()


def test_help_of_the_lab_when_its_server_cannot_be_reached(monkeypatch):
    from pyris.engine import config
    monkeypatch.setattr(config, "read_yaml", lambda p: {"server_help": "Please log in to the drive with the data."})
    assert server.help_for(r"\\server\share\ids") == ". Please log in to the drive with the data."
    assert server.help_for("D:\\data") == ""  # a drive of this computer
    monkeypatch.setattr(config, "read_yaml", lambda p: {})
    assert server.help_for(r"\\server\share\ids") == ""


def test_the_choices_for_nwb_are_hidden_unless_they_are_on():
    pytest.importorskip("PySide6")
    from PySide6 import QtWidgets

    from pyris.gui.settings_page import nwb_file, record_nwb
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cfg = copy.deepcopy(load_config(rigs.rigs()["rig1-wf-2c"].path, session=False))
    assert nwb_file(cfg) == [] == record_nwb(cfg, ".wid")
    cfg["nwb"] = cfg["storage"]["record_nwb"] = True
    assert len(nwb_file(cfg)) == 1 == len(record_nwb(cfg, ".wid"))


def test_what_computes_a_lot_is_not_called_by_the_clock():
    from pyris.gui.later import Later
    assert Later(lambda: None).by_time and not Later(lambda: None, by_time=False).by_time


def test_average_is_one_for_every_two_photon_setup():
    assert defaults("twophoton")["acquisition"]["average"] == 1


def test_only_the_present_file_is_in_the_top_bar(tmp_path):
    pytest.importorskip("PySide6")
    from types import SimpleNamespace

    from pyris.gui.base_window import BaseWindow
    said = []
    w = SimpleNamespace(_rec_base="S1-T350002", _show_name=lambda text, bases: said.append((text, bases)),
                        engine=SimpleNamespace(job={"parts": [{"names": {"base": f"S1-T35000{n}"}, "started": n < 4} for n in (2, 3, 4)]}))
    BaseWindow._show_running(w, " (file 2 of 3)")
    w.engine.job["parts"][0]["started"] = w.engine.job["parts"][1]["started"] = None
    BaseWindow._show_running(w, "")
    assert said == [("S1-T350003 (file 2 of 3)", ["S1-T350003"]), ("S1-T350002", ["S1-T350002"])]


def test_the_vr_controller_writes_its_settings_every_ten_seconds():
    from pyris.engine.vrcontrol import status
    assert status.EVERY_S == 10 and status.FRESH_S >= 3 * status.EVERY_S  # one that comes late is not taken for the end


def test_the_window_draws_the_traces_less_often_only_while_it_is_late_again_and_again():
    pytest.importorskip("PySide6")
    from collections import deque
    from types import SimpleNamespace

    from pyris.gui.twophoton.window import TwoPhotonWindow as Window
    w = SimpleNamespace(_late=deque([0.0] * Window.LATE, Window.LATE), _traces_t=99.9, WITHIN_S=Window.WITHIN_S, TRACES_AT_LEAST_S=Window.TRACES_AT_LEAST_S)
    assert Window._traces_may(w, 100.0)
    w._late.append(99.9)  # once, as at the start of a scan
    assert Window._traces_may(w, 100.0)
    w._late.extend([99.95, 100.0])
    assert not Window._traces_may(w, 100.0) and Window._traces_may(w, 101.2)  # it keeps up again
    w._late.extend([101.8, 101.9, 102.0])
    assert Window._traces_may(w, 102.0)  # now and then also while it does not
