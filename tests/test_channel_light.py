"""Emission filter and illumination of each channel: what is taken from the name, who has confirmed it, and what the recordings say about it."""

import copy
import os
from pathlib import Path

import pytest
import yaml

from pyris.engine import channel_light
from pyris.engine.channel_light import NONE, channels, confirm, confirmed, for_file
from pyris.engine.config import DEFAULTS, complete, load_config
from pyris.engine.engine import Engine
from pyris.engine.twophoton.engine import TwoPhotonEngine
from pyris.engine.twophoton.binfile import read_ini
from pyris.engine.widfile import read_wii

from test_twophoton_engine import details, light, make as make_twophoton


@pytest.fixture
def cfg(tmp_path):
    """One camera with two LEDs, the second channel named after its light."""
    c = complete(copy.deepcopy(DEFAULTS))
    c.update(_path=str(tmp_path / "rig.yaml"), _simulate=False)
    c["acquisition"]["channel_mode"] = "multiplexed"
    c["leds"][0].update(name="LED 470", suffix="ch525", center_nm=470)
    c["leds"][1].update(name="LED 405", suffix="ch405", center_nm=405)
    return c


def entered(cfg, **more):
    out = copy.deepcopy(channels(cfg))
    for suffix, values in more.items():
        out[suffix].update(values)
    return out


CH405 = {"filter_nm": 525.0, "width_nm": 50.0}


def test_the_filter_is_taken_from_the_name_but_not_from_the_name_of_the_light(cfg):
    now = channels(cfg)
    assert list(now) == ["ch525", "ch405"]
    assert (now["ch525"]["filter_nm"], now["ch525"]["light_nm"], now["ch525"]["width_nm"]) == (525, 470, None)
    assert (now["ch405"]["filter_nm"], now["ch405"]["light_nm"]) == (None, 405)
    assert for_file(cfg, "ch405") == {"emission_filter_nm": "not entered", "emission_filter_width_nm": "not entered", "illumination_nm": "405", "filters_confirmed": "no"}
    assert for_file(cfg, "ch999") == {}


def test_what_is_missing_is_refused_and_nothing_is_kept(cfg, tmp_path):
    with pytest.raises(ValueError, match="emission filter of ch405"):
        confirm(cfg, channels(cfg))
    with pytest.raises(ValueError, match="illumination of ch525"):
        confirm(cfg, entered(cfg, ch405=CH405, ch525={"light_nm": None}))
    assert not confirmed(cfg) and not list(tmp_path.glob("filters*"))


def test_values_hold_for_the_setup_and_each_user_confirms_them_once(cfg):
    cfg["_profile"] = "anna/mice"
    confirm(cfg, entered(cfg, ch405=CH405))
    again = {k: v for k, v in cfg.items() if k != "_filters"}  # the next start
    assert confirmed(again) and channels(again)["ch405"]["filter_nm"] == 525
    assert for_file(again, "ch405") == {"emission_filter_nm": "525", "emission_filter_width_nm": "50", "illumination_nm": "405", "filters_confirmed": "yes"}
    again["_profile"] = "anna/other"  # another profile of the same user
    assert confirmed(again)
    again["_profile"] = "ben/mice"
    assert not confirmed(again) and channels(again)["ch405"]["filter_nm"] == 525
    confirm(again, entered(again, ch525={"filter_nm": 520.0}))
    assert confirmed(again)
    again["_profile"] = "anna/mice"  # somebody else has changed a filter since
    assert not confirmed(again)


def test_another_window_that_wrote_meanwhile_loses_nothing(cfg):
    other = {**cfg, "_profile": "ben/a"}
    cfg["_profile"] = "anna/a"
    assert not confirmed(cfg) and not confirmed(other)  # both have read the file
    confirm(cfg, entered(cfg, ch405=CH405))
    confirm(other, entered(other, ch405=CH405))
    said = yaml.safe_load((Path(cfg["_path"]).parent / "filters.yaml").read_text(encoding="utf-8"))
    assert set(said["confirmed"]) == {"anna", "ben"}


def test_another_led_or_a_new_channel_is_asked_for_again(cfg):
    confirm(cfg, entered(cfg, ch405=CH405, ch525={"light_nm": 472.0}))
    assert channels(cfg)["ch525"]["light_nm"] == 472 and confirmed(cfg)
    cfg["leds"][0]["center_nm"] = 490
    assert channels(cfg)["ch525"]["light_nm"] == 490 and not confirmed(cfg)
    cfg["leds"][0]["center_nm"] = 470
    assert confirmed(cfg)
    cfg["leds"][1]["suffix"] = "ch610"
    assert not confirmed(cfg)


def test_simulated_devices_have_their_own_file_and_a_damaged_one_is_asked_for_again(cfg, tmp_path):
    confirm(cfg, entered(cfg, ch405={"filter_nm": NONE}))
    assert for_file(cfg, "ch405")["emission_filter_nm"] == for_file(cfg, "ch405")["emission_filter_width_nm"] == "none"
    tried = {**{k: v for k, v in cfg.items() if k != "_filters"}, "_simulate": True}
    assert not confirmed(tried)
    for text in ("channels: [1, 2]", "channels: {ch525: 3}\nconfirmed: {'': 5}", "{"):
        (tmp_path / "filters.yaml").write_text(text, encoding="utf-8")
        again = {k: v for k, v in cfg.items() if k != "_filters"}
        assert not confirmed(again) and channels(again)["ch525"]["filter_nm"] == 525


def test_only_setups_whose_files_have_channels_with_filters(cfg):
    assert channel_light.applies(cfg)
    cfg["rig"]["engine"] = "fiber"
    assert not channel_light.applies(cfg)


# ------------------------------------------------------------------ recordings
def wide(tmp_path):
    c = load_config(str(tmp_path / "none.yaml"))
    c.update(_path=str(tmp_path / "widefield.yaml"), save_folder=str(tmp_path / "rec"), test_stack_id_folder=str(tmp_path / "ids"),
             lost_frames_folder=str(tmp_path / "lost"), records_folder=str(tmp_path / "records"), min_free_disk_gb=0, optics_file=str(tmp_path / "optics.yaml"))
    c["calibration"]["file"] = str(tmp_path / "cal.yaml")
    return c


def test_each_wii_says_the_filter_and_whether_it_was_confirmed(tmp_path):
    c = wide(tmp_path)
    e = Engine(c)
    try:
        e.wait_ready()
        suffix = next(iter(channels(c)))
        for said in ("no", "yes"):
            if said == "yes":
                confirm(c, {s: {**of, "filter_nm": 530.0, "width_nm": 43.0} for s, of in channels(c).items()})
            names = e.start_recording(duration_s=0.5)["names"]
            assert not e.wait_idle(30)["problems"]
            wii = read_wii(names["wii0"])
            assert wii["Filters_confirmed"] == said and wii["Illumination_nm"] == f"{channels(c)[suffix]['light_nm']:g}"
        assert (wii["Emission_filter_nm"], wii["Emission_filter_width_nm"]) == ("530", "43")
    finally:
        e.shutdown()


def test_each_ini_says_the_filter_and_nothing_about_an_led(tmp_path):
    c = make_twophoton(tmp_path)
    e = TwoPhotonEngine(c)
    try:
        e.wait_ready()
        light(e)
        confirm(c, {s: {**of, "filter_nm": of["filter_nm"] or 450.0} for s, of in channels(c).items()})
        e.start_recording()
        assert not e.wait_idle(30)["problems"]
        for path, suffix in ((p.replace(".bin", ".ini"), s) for s, p in details(e)["files"].items()):
            ini = read_ini(path)
            assert (ini["pyris.emission_filter_nm"], ini["pyris.filters_confirmed"]) == (suffix.removeprefix("ch"), "yes")
            assert ini["pyris.emission_filter_width_nm"] == "not entered" and "pyris.illumination_nm" not in ini and "pyris.wavelength_nm" in ini
    finally:
        e.shutdown()


# ------------------------------------------------------------------ windows
@pytest.fixture
def app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style
    a = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(a)
    apply_plot_style()
    return a


def check_window(w, part):
    """The line stays until the user has confirmed, and comes back for the next user."""
    notice = w.filters_notice
    assert not notice.isHidden()
    notice.button.click()
    page = part()
    assert page.rows
    row = next(iter(page.rows.values()))
    for r in page.rows.values():
        r.filter.setValue(0)
    page.button.click()
    assert page.state._said[0] == "error" and "Enter the emission filter" in page.state._said[1]
    assert not notice.isHidden()
    row.none.setChecked(True)
    assert not row.filter.isEnabled() and not row.width.isEnabled()
    for r in list(page.rows.values())[1:]:
        r.filter.setValue(610)
    page.button.click()
    assert notice.isHidden() and next(iter(channels(w.cfg).values()))["filter_nm"] == NONE
    w.cfg["_profile"] = "next/one"
    notice.refresh()
    page.refresh()
    assert not notice.isHidden() and "not confirmed" in page.state._said[1]


def test_widefield_window(tmp_path, app):
    from pyris.gui.filters_part import NAME, FiltersPart
    from pyris.gui.main_window import MainWindow
    w = MainWindow(Engine(wide(tmp_path)))
    try:
        w.show()
        w.engine.wait_ready()
        app.processEvents()
        check_window(w, lambda: w.settings.findChild(FiltersPart))
        assert w.settings.sections[w.settings.nav.currentRow()][0] == NAME
        w.cfg["_profile"] = None
    finally:
        w.close()


def test_twophoton_window(tmp_path, app):
    from pyris.gui.twophoton.window import TwoPhotonWindow
    w = TwoPhotonWindow(TwoPhotonEngine(make_twophoton(tmp_path)))
    try:
        w.show()
        w.engine.wait_ready()
        app.processEvents()
        check_window(w, lambda: w.filters)
        assert w.filters.isVisible()
        w.cfg["_profile"] = None
    finally:
        w.close()
