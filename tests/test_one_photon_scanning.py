"""A scan head with a laser that excites with one photon, with a pinhole or without one: optics, size of the focus, limits, files. Simulated devices only."""

import copy
import os
import time

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyris import drivers  # noqa: E402
from pyris.drivers import needs  # noqa: E402
from pyris.engine import newrig, ray_start, rays  # noqa: E402
from pyris.engine.confocal.pinhole import OUT  # noqa: E402
from pyris.engine.twophoton import devices, optics as tp  # noqa: E402
from pyris.engine.twophoton.settings import TWOPHOTON, many_photons  # noqa: E402


@pytest.fixture
def cfg():
    c = copy.deepcopy(TWOPHOTON)
    c["imaging_laser"].update(photons=1, fixed_nm=488)
    return c


def until(e, done, seconds=60):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end
        e.poll()
        time.sleep(0.02)


def said(res):
    return [text for _, text in res["notes"]]


def test_the_optics_page_uses_the_spectra_for_one_photon(cfg):
    optics = tp.example(cfg)
    optics["sample"]["fluorophores"] = {"ch525": "EGFP", "ch610": "mCherry"}
    res = tp.evaluate(cfg, optics, 488)
    green, red = res["channels"]
    assert many_photons(cfg) == "One-photon" and green["excitation"] > 0.9 and red["excitation"] < 0.3
    assert any(t.startswith("One-photon excitation") for _, t in green["items"])
    assert any("Primary dichroic: 9" in t and "488 nm" in t for t in said(res))  # it reflects the laser to the sample
    assert green["laser_leak_od"] > 5 and green["collection"] > 0.3 and tp.reaches(res, 488)[0]
    everything = " ".join([*said(res), *(t for c in res["channels"] for _, t in c["items"])]).lower()
    assert "two-photon" not in everything and "harmonic" not in everything


def test_with_and_without_a_pinhole(cfg):
    assert any("no optical sections" in t for t in said(tp.evaluate(cfg, tp.example(cfg), 488)))
    cfg["hardware"]["pinhole"] = "pinhole-by-hand"
    words = said(tp.evaluate(cfg, tp.example(cfg), 488))
    assert any("back over the scan mirrors" in t for t in words) and not any("no optical sections" in t for t in words)


def test_the_size_of_the_focus(cfg):
    one, two = rays.two_photon_focus(488, 0.8, 1.33, 1), rays.two_photon_focus(488, 0.8, 1.33)
    assert np.divide(one, two) == pytest.approx([2 ** 0.5] * 2)
    assert one[0] == pytest.approx(0.51 * 0.488 / 0.8, rel=0.08)  # the usual formulas for a confocal microscope with a pinhole that is not very small
    assert one[1] == pytest.approx(0.88 * 0.488 / (1.33 - (1.33 ** 2 - 0.8 ** 2) ** 0.5), rel=0.02)
    for pinhole in ("none", "pinhole-by-hand"):
        cfg["hardware"]["pinhole"] = pinhole
        elements, _ = ray_start.two_photon(cfg, tp.example(cfg), 0)
        laser = next(e for e in elements if e["kind"] == "laser")
        assert laser["nm"] == 488 and laser["photons"] == 1 and laser["pinhole"] == (pinhole != "none")
        assert rays.read([laser])[0]["pinhole"] == laser["pinhole"]
        words = [text for path in rays.paths(elements) for _, text in path.report()]
        assert any("no optical sections" in t for t in words) == (pinhole == "none") and not any("two-photon" in t for t in words)


def test_no_light_without_a_limit_of_its_own_and_a_measured_power(cfg):
    devices.check_light(cfg, 0, 488)  # no light: always
    with pytest.raises(ValueError, match="Enter the highest power"):
        devices.check_light(cfg, 1, 488)
    cfg["power"]["max_one_photon_mw"] = 0.5
    with pytest.raises(ValueError, match="never measured"):
        devices.check_light(cfg, 1, 488)
    cfg["power"]["mw_at_full"] = {488: 10.0}
    devices.check_light(cfg, 5, 488)
    with pytest.raises(ValueError, match="0.6 mW at 488 nm, more than the 0.5 mW"):
        devices.check_light(cfg, 6, 488)
    with pytest.raises(ValueError, match="one-photon"):
        devices.check_light(cfg, 6, 0)  # the laser does not answer: the highest that was measured counts
    assert devices.limit_mw(cfg) == 0.5


def test_visible_light_is_never_taken_for_two_photons(cfg):
    cfg["imaging_laser"]["photons"] = 2  # somebody forgot it
    with pytest.raises(ValueError, match="Enter the highest power"):
        devices.check_light(cfg, 1, 488)
    devices.check_light(cfg, 100, 920)  # as before
    assert devices.limit_mw(cfg) == 75


def test_the_second_laser_has_the_same_limit(cfg):
    power = drivers.load("power", "simulated")(cfg)
    cfg["second_laser"].update(present=True, nm=561, mw_at_full=10.0)
    with pytest.raises(ValueError, match="Enter the highest power"):
        power.check_second(1)
    cfg["power"]["max_one_photon_mw"] = 0.5
    power.check_second(5)
    with pytest.raises(ValueError, match="0.5 mW are allowed"):
        power.check_second(6)


def test_a_new_setup_asks_for_it():
    cfg = newrig.empty("twophoton")
    for kind, device in (("scanner", "ni-galvos"), ("digitizer", "ni-analog-pmts"), ("detector", "pmt-h7422"), ("power", "aom"), ("imaging_laser", "fixed-laser")):
        newrig.choose(cfg, kind, device)
    cfg["imaging_laser"]["fixed_nm"] = 488

    def asked():
        return [m for m in needs.missing(cfg) if "one photon" in m.words]
    limit = "Highest power at the sample with one photon"
    assert asked()[0].fix[1] == 1 and any(limit in t for t in newrig.not_ready(cfg))
    cfg["imaging_laser"]["photons"] = 1
    assert not asked() and not any("inhole" in t for t in newrig.not_ready(cfg))  # it is not necessary
    cfg["power"]["max_one_photon_mw"] = 1.0
    assert not any(limit in t for t in newrig.not_ready(cfg))
    cfg["imaging_laser"].update(fixed_nm=920, photons=2)
    cfg["power"]["max_one_photon_mw"] = None
    assert not asked() and not any(limit in t for t in newrig.not_ready(cfg))


@pytest.mark.parametrize("nwb", [False, True])
def test_a_recording_and_the_window(tmp_path, nwb):
    from PySide6 import QtWidgets
    from test_twophoton_engine import make

    from pyris.engine.twophoton.binfile import read_ini
    from pyris.engine.twophoton.engine import TwoPhotonEngine
    from pyris.gui.twophoton.optics_page import OpticsPage
    from pyris.gui.twophoton.pinhole_panel import PinholePanel
    _app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cfg = make(tmp_path)
    cfg["hardware"].update(pinhole="pinhole-by-hand", imaging_laser="fixed-laser")
    cfg["pinhole"].update(sizes_um=[25, 50])
    cfg["imaging_laser"].update(photons=1, fixed_nm=488)
    cfg["power"].update(max_one_photon_mw=0.5, mw_at_full={488: 10.0})
    cfg["storage"]["record_nwb"] = nwb
    e = TwoPhotonEngine(cfg)
    try:
        e.wait_ready()
        until(e, lambda: e.links["pinhole"].connected)
        with pytest.raises(ValueError, match="more than the 0.5 mW"):
            e.set_power(20)
        panel = PinholePanel(e)
        panel.update_state()
        assert [panel.size.itemText(k) for k in range(panel.size.count())] == ["25 µm", "50 µm", "No pinhole"]
        e.set_pinhole(OUT)
        until(e, lambda: e.links["pinhole"].state.get("um") == OUT)
        panel.update_state()
        assert panel.size.currentText() == "No pinhole"
        page = OpticsPage(e)
        page._seen = True
        page.scope["imaging_nm"] = 561
        page.refresh()
        assert page.nm.value() == 561 and page.explorer.photons == 1 and page.nm.maximum() == 800
        e.start_recording()
        until(e, lambda: e.recordings and e.state == "idle")
    finally:
        e.shutdown()
    if nwb:
        import h5py
        file = next(tmp_path.rglob("*.nwb"))
        with h5py.File(file) as f:
            series = next(iter(f["acquisition"].values()))
            assert series.attrs["neurodata_type"] == "OnePhotonSeries"
    else:
        values = read_ini(next(tmp_path.rglob("*.ini")))
        assert values["pyris.excitation_photons"] == "1" and values["pyris.pinhole_um"] == "none"


def test_the_power_of_another_laser_says_nothing(cfg):
    """Measured with 561 nm: nobody knows how much light the 488 nm laser gives."""
    cfg["imaging_laser"].update(photons=1, fixed_nm=488)
    cfg["power"].update(max_one_photon_mw=0.5)
    for measured in ({561: 1.0}, {405: 0.1, 640: 0.1}):
        cfg["power"]["mw_at_full"] = measured
        with pytest.raises(ValueError, match="never measured at 488 nm"):
            devices.check_light(cfg, 5, 488)
    cfg["power"]["mw_at_full"] = {561: 1.0, 488: 5.0}
    devices.check_light(cfg, 5, 488)
    with pytest.raises(ValueError, match="more than the 0.5 mW"):
        devices.check_light(cfg, 20, 488)


def test_another_laser_takes_nothing_over():
    c = newrig.empty("twophoton")
    newrig.choose(c, "imaging_laser", "fixed-laser")
    c["imaging_laser"].update(photons=1, fixed_nm=488)
    c["power"]["max_one_photon_mw"] = 0.5
    newrig.choose(c, "imaging_laser", "fixed-laser")  # the same: nothing changes
    assert c["imaging_laser"]["fixed_nm"] == 488
    newrig.choose(c, "imaging_laser", "chameleon")
    assert c["imaging_laser"]["fixed_nm"] is None and c["imaging_laser"]["photons"] == 2 and c["power"]["max_one_photon_mw"] is None
    c["imaging_laser"]["fixed_nm"] = 488  # left in an older file
    assert not needs._visible(c)


def test_a_recording_waits_for_the_light(tmp_path):
    """One that another program has started already goes on, with a warning."""
    from test_twophoton_engine import make

    from pyris.engine.twophoton.engine import TwoPhotonEngine
    e = TwoPhotonEngine(make(tmp_path))
    try:
        e.wait_ready()
        e.links["power"].driver.still_dark = lambda: "The laser still starts"
        with pytest.raises(RuntimeError, match="first images are dark"):
            e.start_recording()
        assert e.state == "idle" and not e.recordings
        e.start_recording(stack=350123)
        assert any(kind == "WARN" and "first images are dark" in " ".join(map(str, line)) for line in e.log for kind in line[1:2])
        until(e, lambda: e.recordings and e.state == "idle")
    finally:
        e.shutdown()


def test_a_z_series_with_a_power_that_the_laser_does_not_take_is_not_started(tmp_path):
    from test_twophoton_engine import make

    from pyris.engine.twophoton.acquisition import Acquisition, Segment
    from pyris.engine.twophoton.engine import TwoPhotonEngine
    e = TwoPhotonEngine(make(tmp_path))
    try:
        e.wait_ready()
        driver, seen = e.links["power"].driver, []

        def check(percent):
            seen.append(percent)
            if percent < 10:
                raise ValueError("this laser gives at least 10 %")
        driver.check = check
        plan = Acquisition("time")
        plan.segments = [Segment(1, 0.0, 0, 0, power=20.0), Segment(1, 5.0, 1, 0, power=5.0)]
        with pytest.raises(ValueError, match="at least 10 %"):
            e.check_depths(plan, e.position())
    finally:
        e.shutdown()
