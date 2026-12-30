"""Optics of a setup for three-photon excitation: wavelengths to 1800 nm, what is known of the fluorophores there, and the size of the focus."""

import copy
import math
import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyris.engine import optics as om, ray_start, rays  # noqa: E402
from pyris.engine.twophoton import infer, optics as tp  # noqa: E402
from pyris.engine.twophoton.settings import TWOPHOTON, many_photons, photons  # noqa: E402


@pytest.fixture
def cfg():
    c = copy.deepcopy(TWOPHOTON)
    c["imaging_laser"]["photons"] = 3
    return c


def words(res, k=0):
    return [text for _, text in res["channels"][k]["items"]]


def test_what_papers_have_used_is_said_and_nothing_is_guessed(cfg):
    optics = tp.example(cfg)
    optics["sample"]["fluorophores"] = {"ch525": "GCaMP6s / 6f (Ca-bound)", "ch610": "tdTomato"}
    res = tp.evaluate(cfg, optics, 1300)
    assert any("papers have used 1300 nm for it (GCaMP6s: Ouzounov 2017" in t for t in words(res)) and res["channels"][0]["excitation"] is None
    assert any(t.startswith("Third harmonic light of the tissue, 433 nm") for t in words(res))
    assert not any("two-photon" in t.lower() for k in (0, 1) for t in words(res, k)) and not any("two-photon" in t.lower() for _, t in res["notes"])
    assert any("1300 to 1360, 1650 to 1700 nm" in t and "not at 1500 nm" in t for t in words(tp.evaluate(cfg, optics, 1500), 1))
    optics["sample"]["fluorophores"]["ch610"] = "jRGECO1a"
    assert any("no data of jRGECO1a" in t for t in words(tp.evaluate(cfg, optics, 1300), 1))
    assert all(tp.reaches(tp.evaluate(cfg, optics, 1300), 1300).values())
    assert tp.evaluate(cfg, optics, 1700)["channels"][0]["laser_leak_od"] > 5  # the curves reach there


def test_a_measured_spectrum_with_three_photons(cfg, tmp_path):
    file = tmp_path / "dye.csv"
    nm = np.arange(400, 1500, 10)
    file.write_text("wavelength,ex,em,2p,3p\n" + "\n".join(
        f"{x},{np.exp(-((x - 490) / 20) ** 2)},{np.exp(-((x - 515) / 20) ** 2)},{np.exp(-((x - 940) / 40) ** 2)},{7 * np.exp(-((x - 1320) / 40) ** 2)}" for x in nm))
    dye = om.dye_from_csv(file, "Mine")
    assert dye.ex2p_peak == 940 and om.WL[int(np.argmax(dye.ex3p))] == 1320 and dye.ex3p.max() == 1 and dye.excited_by(2) is dye.ex2p
    optics = tp.example(cfg)
    optics["imported_spectra"] = [{"name": "Mine", "file": str(file), "kind": "fluorophore"}]
    optics["sample"]["fluorophores"]["ch525"] = "Mine"
    res = tp.evaluate(cfg, optics, 1320)
    assert res["channels"][0]["excitation"] == 1 and any("Three-photon excitation 100 % of peak (1320 nm, peak 1320 nm)" in t for t in words(res))
    cfg["imaging_laser"]["photons"] = 2
    assert tp.evaluate(cfg, optics, 1320)["channels"][0]["excitation"] < 0.01


def test_a_measured_dichroic_that_ends_before_the_laser(cfg):
    optics = tp.example(cfg)
    scope = optics["microscopes"][0]
    scope["components"][0]["measured"] = [[400, 0.0], [690, 0.0], [710, 0.95], [1200, 0.95]]
    assert any("do not reach 1300 nm" in t for _, t in tp.evaluate(cfg, optics, 1300)["notes"])
    assert any("95 % of the 1100 nm light" in t for _, t in tp.evaluate(cfg, optics, 1100)["notes"])


def test_the_focus_of_three_photons_is_narrower(cfg):
    two, three = rays.two_photon_focus(1300, 1.0, 1.33), rays.two_photon_focus(1300, 1.0, 1.33, photons=3)
    assert np.divide(three, two) == pytest.approx([math.sqrt(2 / 3)] * 2)
    assert infer.focus(1.0, 1300, 1.33, 3) == pytest.approx(three[::-1])
    assert infer.width_for(infer.focus(0.8, 1300, photons=3)[0], 1300, photons=3) == pytest.approx(infer.focus(0.8, 1300, photons=3)[1], rel=1e-3)
    elements, _ = ray_start.two_photon(cfg, tp.example(cfg), 1300)
    laser = next(e for e in elements if e["kind"] == "laser")
    assert laser["photons"] == 3 and rays.read([laser])[0]["photons"] == 3
    said = [text for path in rays.paths(elements) for _, text in path.report()]
    assert any("deep (three-photon)" in t or "Not in focus" in t for t in said) and not any("(two-photon)" in t for t in said)


def test_only_two_or_three(cfg):
    assert photons(cfg) == 3 and many_photons(cfg) == "Three-photon"
    assert many_photons({}) == "Two-photon"  # the setups of the lab
    cfg["imaging_laser"]["photons"] = 4
    with pytest.raises(ValueError, match="1, 2 or 3, not 4"):
        photons(cfg)


def test_the_page(tmp_path):
    from PySide6 import QtWidgets
    from test_twophoton_engine import make

    from pyris.engine.twophoton.engine import TwoPhotonEngine
    from pyris.gui.twophoton.optics_page import OpticsPage
    _app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cfg = make(tmp_path)
    cfg["imaging_laser"]["photons"] = 3
    e = TwoPhotonEngine(cfg)
    try:
        page = OpticsPage(e)
        page._seen = True
        page.scope["imaging_nm"] = 1700
        page.refresh()
        assert page.nm.value() == 1700 and page.explorer.photons == 3 and page.explorer.PLOT_NM[1] > 1700
        assert page.plot.getViewBox().viewRange()[0][1] > 1700
    finally:
        e.shutdown()
