"""The energy of a pulse at the surface of the sample and at the focus: what is shown and written, and what is refused. With simulated devices."""

import copy
import math
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_one_beam import add_second, cfg as one_beam, events, pulses_of  # noqa: E402, F401
from test_twophoton_engine import details, light, make  # noqa: E402

from pyris.engine.twophoton.acquisition import plan_acquisition  # noqa: E402
from pyris.engine.twophoton.binfile import read_ini  # noqa: E402
from pyris.engine.twophoton.devices import check_light, check_pulse, limit_mw, lit_share, pulse_nj, reaches_focus  # noqa: E402
from pyris.engine.twophoton.engine import TwoPhotonEngine  # noqa: E402
from pyris.engine.twophoton.powerlog import PowerLog  # noqa: E402
from pyris.engine.twophoton.scan import make_plan  # noqa: E402
from pyris.engine.twophoton.settings import TWOPHOTON  # noqa: E402

CURVE = {1300.0: [[0, 0.0], [100, 100.0]]}  # mW are %


def few_pulses(c, mhz=1.0, **limits):
    c["imaging_laser"].update(pulse_mhz=mhz, attenuation_um=300.0)
    c["power"].update({"max_power_mw": 1000.0, "max_pulse_nj": 40.0, "mw_at_full": {}, **limits})
    c["_power_curves"] = copy.deepcopy(CURVE)
    return c


@pytest.fixture
def cfg():
    return few_pulses(copy.deepcopy(TWOPHOTON))


# ------------------------------------------------------------------ what is calculated
def test_mw_by_mhz_are_nj(cfg):
    assert pulse_nj(cfg, 40.0) == 40 and pulse_nj(cfg, None) is None and limit_mw(cfg) == 40
    check_light(cfg, 40, 1300)
    with pytest.raises(ValueError, match="41 nJ in each pulse at 1300 nm, more than the allowed 40 nJ"):
        check_light(cfg, 41, 1300)
    cfg["imaging_laser"]["pulse_mhz"] = 0.16  # the same power, and six times as much in each pulse
    assert pulse_nj(cfg, 40.0) == pytest.approx(250) and limit_mw(cfg) == pytest.approx(6.4)
    with pytest.raises(ValueError, match="62.5 nJ"):
        check_light(cfg, 10, 1300)
    cfg["power"]["max_power_mw"] = 5.0
    assert limit_mw(cfg) == 5
    with pytest.raises(ValueError, match="allowed 5 mW"):
        check_light(cfg, 6, 1300)


def test_without_a_limit_nothing_is_new(cfg):
    cfg["power"].update(max_pulse_nj=None)
    cfg["imaging_laser"]["pulse_mhz"] = None
    check_light(cfg, 100, 1300)
    cfg["_power_curves"] = {}
    check_light(cfg, 100, 1300)
    assert pulse_nj(cfg, 10.0) is None and limit_mw(cfg) == 1000


def test_what_nobody_knows_is_refused(cfg):
    check_light(cfg, 0, 1300)
    cfg["imaging_laser"]["pulse_mhz"] = None
    with pytest.raises(ValueError, match="how many pulses"):
        check_light(cfg, 1, 1300)
    check_light(cfg, 0, 1300)
    cfg["imaging_laser"]["pulse_mhz"] = 1.0
    with pytest.raises(ValueError, match="41"):  # measured at another wavelength only: that counts
        check_light(cfg, 41, 900)
    cfg["_power_curves"] = {}
    with pytest.raises(ValueError, match="never measured"):
        check_light(cfg, 1, 1300)
    cfg["power"]["mw_at_full"] = {1300: float("nan")}
    with pytest.raises(ValueError):
        check_light(cfg, 1, 1300)


def test_dark_turns_make_the_mean_power_smaller(cfg, tmp_path):
    """The modulator lets through 70 % of the pulses while the power is measured, so each of them is stronger than mW / MHz says."""
    cfg["_power_lit"] = {1300.0: 0.7, 920.0: 0.9}
    assert lit_share(cfg) == 0.7 and pulse_nj(cfg, 35.0) == pytest.approx(50) and limit_mw(cfg) == pytest.approx(28)
    with pytest.raises(ValueError, match="nJ"):
        check_pulse(cfg, 29, 1300)
    log = PowerLog(tmp_path, "rig")
    entry = {"measured": "2026-01-01 10:00:00", "rig": "rig", "wavelength_nm": 1300, "points": [{"percent": 10, "mw": 1.0}], "usable": True, "why_not": "",
             "source": "typed", "meter": "", "note": ""}
    log.add({**entry, "lit": 0.8})
    log.add({**entry, "wavelength_nm": 920})  # one of before: nobody has written it
    assert log.lit() == {1300: 0.8, 920: 1.0} or log.lit() == {1300: 0.8}


def test_stimulation_with_the_imaging_beam(one_beam):
    assert not pulses_of(one_beam)[1]
    plain = pulses_of(one_beam)[0].visit.percent
    one_beam["_power_lit"] = {920.0: 0.5}  # the beam stands still in the light: twice the mean of the scan at the same %
    assert pulses_of(one_beam)[0].visit.percent == pytest.approx(plain / 2)
    del one_beam["_power_lit"]
    one_beam["imaging_laser"]["pulse_mhz"] = 1.0
    one_beam["power"]["max_pulse_nj"] = 30.0  # 30 mW are planned at most
    assert not pulses_of(one_beam)[1]
    one_beam["power"]["max_pulse_nj"] = 29.0
    assert "30 nJ" in pulses_of(one_beam)[1][0]


def test_the_second_laser_has_its_own(one_beam):
    from pyris import drivers
    add_second(one_beam)
    one_beam["hardware"]["power"] = "simulated"
    d = drivers.connect(one_beam, "power")[0]
    d.check_second(40)
    d.cfg["second_laser"]["max_pulse_nj"] = 10.0
    with pytest.raises(ValueError, match="second_laser.pulse_mhz"):
        d.check_second(10)
    d.check_second(0)
    d.cfg["second_laser"].update(pulse_mhz=2.0, max_power_mw=50.0)
    d.check_second(40)
    with pytest.raises(ValueError, match="allowed .second_laser.max_pulse_nj"):
        d.check_second(41)


def test_the_focus_gets_less_with_depth(cfg):
    cfg["power"].update(max_pulse_nj=None, max_focus_nj=2.0)
    assert reaches_focus(cfg) == 1.0
    with pytest.raises(ValueError, match="Say where the surface is"):  # not known: as at the surface
        check_light(cfg, 10, 1300)
    check_light(cfg, 2, 1300)
    cfg.update(_surface_um=100.0, _z_um=700.0)
    assert reaches_focus(cfg) == pytest.approx(math.exp(-2))
    check_light(cfg, 14, 1300)
    with pytest.raises(ValueError, match="at the focus.*600 µm deep"):
        check_light(cfg, 15, 1300)
    with pytest.raises(ValueError, match="300 µm deep"):  # where the focus will be counts
        check_light(cfg, 14, 1300, z_um=400.0)
    cfg["_z_um"] = 0.0  # above the surface: never more light than there
    assert reaches_focus(cfg) == 1.0
    cfg["imaging_laser"]["attenuation_um"] = None
    cfg["_z_um"] = 700.0
    assert reaches_focus(cfg) == 1.0


def test_every_depth_of_a_z_series_is_checked(cfg):
    cfg["acquisition"]["type"] = "z"
    cfg["power"].update(max_pulse_nj=60.0, max_focus_nj=2.0)
    cfg.update(_surface_um=0.0, _z_um=900.0)
    cfg["zseries"].update(start_um=300.0, stop_um=900.0, step_um=100.0, frames=2, power_on=True, power_percent=[5.0, 36.9])  # e to the 600 / 300
    assert plan_acquisition(cfg, make_plan(cfg), 1300).errors == []
    cfg["zseries"]["power_percent"] = [6.0, 36.9]  # too much at the start, the highest place
    assert "300 µm deep" in plan_acquisition(cfg, make_plan(cfg), 1300).errors[0]
    cfg["zseries"]["power_percent"] = [5.0, 61.0]
    assert "61 nJ" in plan_acquisition(cfg, make_plan(cfg), 1300).errors[0] or "nJ" in plan_acquisition(cfg, make_plan(cfg), 1300).errors[0]


# ------------------------------------------------------------------ the engine and its window
@pytest.fixture
def engine(tmp_path):
    c = make(tmp_path, speed=20)
    c["rig"]["made_in_pyris"] = True
    few_pulses(c, max_power_mw=75.0)
    e = TwoPhotonEngine(c)
    e.wait_ready()
    settle(e, lambda: "z_fine" in e.position())  # the stage says it a moment later
    e.cfg["_power_curves"] = {930.0: [[0, 0.0], [100, 100.0]]}
    yield e
    e.shutdown()


def settle(e, done, seconds=10):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, e.log
        e.poll()
        time.sleep(0.01)


def test_refused_by_the_engine_and_written(engine):
    e = engine
    light(e)
    with pytest.raises(ValueError, match="nJ"):
        e.set_power(45)
    e.set_power(30)
    settle(e, lambda: e.links["power"].state["percent"] == 30)
    assert e.pulse_nj(30) == pytest.approx(30) and e.focus_nj(30) is None and e.light_state()["nj"] == pytest.approx(30)
    z = e.position()["z_fine"]
    e.set_surface()
    assert e.depth_um == 0 and e.focus_nj(30) == pytest.approx(30)
    e.go({"z_fine": z + 30.0})
    settle(e, lambda: abs(e.position()["z_fine"] - z - 30) < 0.5)
    assert e.focus_nj(30) == pytest.approx(30 * math.exp(-e.depth_um / 300)) and e.depth_um == pytest.approx(30, abs=1)
    e.start_recording()
    assert e.wait_idle(30)["problems"] == []
    ini = read_ini(details(e)["files"]["ch525"].replace(".bin", ".ini"))
    assert float(ini["pyris.laser_pulse_nj"]) == pytest.approx(30) and float(ini["pyris.laser_pulse_mhz"]) == 1
    assert float(ini["pyris.laser_pulse_nj_at_focus"]) == pytest.approx(27.1, abs=0.2) and float(ini["pyris.depth_below_surface_um"]) == pytest.approx(30, abs=1)
    e.cfg["power"]["max_pulse_nj"] = 20.0  # lowered while the power stays
    for start in (e.start_live, e.start_recording):
        with pytest.raises(ValueError, match="nJ"):
            start()


def test_the_stage_goes_up_in_the_light(engine):
    e = engine
    light(e)
    z = e.position()["z_fine"]
    e.set_surface()
    e.go({"z_fine": z + 40.0})
    settle(e, lambda: abs(e.position()["z_fine"] - z - 40) < 0.5)
    e.cfg["imaging_laser"]["attenuation_um"] = 20.0
    e.cfg["power"]["max_focus_nj"] = 5.0
    e.set_power(30)  # 4 nJ at 40 µm
    settle(e, lambda: e.links["power"].state["percent"] == 30)
    e.start_live()
    settle(e, lambda: e.progress.get("frames", 0) > 3)
    assert e.state == "live"
    e.go({"z_fine": z + 10.0})  # there it would be 18 nJ
    settle(e, lambda: e.state == "idle")
    assert any("the stage went up" in text for _, _, text in e.log)
    with pytest.raises(ValueError, match="at the focus"):
        e.start_live()


def test_a_z_series_with_the_same_power_everywhere(engine):
    e = engine
    light(e)
    z = e.position()["z_fine"]
    e.set_surface()
    e.go({"z_fine": z + 40.0})
    settle(e, lambda: abs(e.position()["z_fine"] - z - 40) < 0.5)
    e.cfg["imaging_laser"]["attenuation_um"], e.cfg["power"]["max_focus_nj"] = 20.0, 5.0
    e.set_power(30)
    settle(e, lambda: e.links["power"].state["percent"] == 30)
    e.cfg["acquisition"]["type"] = "z"
    e.cfg["zseries"].update(start_um=z + 10.0, stop_um=z + 40.0, step_um=10.0, frames=2, power_on=False)
    with pytest.raises(ValueError, match="10 µm deep"):
        e.start_recording()


def test_the_panel_says_it(engine):
    from PySide6 import QtWidgets

    from pyris.gui.twophoton.laser_panel import LaserPanel
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    e = engine
    e.set_power(30)
    settle(e, lambda: e.links["power"].state["percent"] == 30)
    p = LaserPanel(e)
    p.update_state()
    assert p.power_words.text() == "Laser power, 30.0 mW, 30 nJ per pulse"
    assert p.deep.text() == "Depth not known"
    p.surface.click()
    p.update_state()
    assert p.deep.text() == "0 µm deep, about 30 nJ at the focus"
    e.cfg["imaging_laser"]["pulse_mhz"] = None
    assert LaserPanel(e).surface is None
