"""FRET and FRAP in the program, with simulated devices: calibration, live ratio, recording, data viewer."""

import csv
import os
import time

import numpy as np
import pytest
from PySide6 import QtWidgets

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_twophoton_engine import light, make  # noqa: E402

from pyris.engine import frap  # noqa: E402
from pyris.engine.playback import Region  # noqa: E402
from pyris.engine.twophoton import fret  # noqa: E402
from pyris.engine.twophoton.engine import TwoPhotonEngine  # noqa: E402
from pyris.engine.twophoton.head import nominal_calibration  # noqa: E402

YES = QtWidgets.QMessageBox.StandardButton.Yes


@pytest.fixture
def start(tmp_path, monkeypatch):
    """start(simulation) gives (window, engine, wait)."""
    from labstyle import apply_plot_style, apply_style
    from pyris.gui.twophoton.window import TwoPhotonWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    monkeypatch.setattr(QtWidgets.QMessageBox, "question", staticmethod(lambda *a, **k: YES))
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", staticmethod(lambda *a, **k: pytest.fail(a[2])))
    open_ones = []

    def wait(true, seconds=40):
        end = time.monotonic() + seconds
        while not true():
            assert time.monotonic() < end
            app.processEvents()
            time.sleep(0.005)

    def make_one(**simulation):
        cfg = make(tmp_path)
        cfg["fret"]["offered"] = cfg["frap"]["offered"] = True
        cfg["hardware"]["opto_scan_head"] = True
        cfg["simulation"].update(**{"noise": 1, "zero": [120.0, 35.0], "fret": 0.4, "leak": 0.15, **simulation})
        e = TwoPhotonEngine(cfg)
        e.calibration = nominal_calibration(cfg)
        w = TwoPhotonWindow(e)
        w.show()
        open_ones.append((w, e))
        wait(lambda: e.state == "idle" and all(link.connected for link in e.links.values()))
        light(e)
        return w, e, wait
    yield make_one
    for w, e in open_ones:
        if e.state != "idle":
            e.stop()
            wait(lambda: e.state == "idle")
        w.close()
    app.processEvents()


def opened(w, wait):
    """The data viewer with the newest recording, which it opens by itself."""
    w.show_page("Playback")
    wait(lambda: w.playback._rec is not None and w.playback._frames)
    return w.playback


def on_brightest(w, radius=6.0, n=1):
    """ROIs on the brightest cells of the first channel."""
    from scipy.ndimage import uniform_filter
    image, (x0, y0, _w, _h) = w.panels[0].live
    left, out = uniform_filter(np.asarray(image, float), 5), []
    m = 12
    left[:m], left[-m:], left[:, :m], left[:, -m:] = -1e9, -1e9, -1e9, -1e9
    for k in range(n):
        y, x = np.unravel_index(left.argmax(), left.shape)
        out.append(Region(f"cell {k + 1}", "circle", float(x + x0), float(y + y0), radius=radius))
        left[max(0, y - 20):y + 20, max(0, x - 20):x + 20] = -1e9
    return out


def test_zero_live_ratio_and_a_recording(start, tmp_path):
    w, e, wait = start()
    w._live()
    wait(lambda: all(p.live is not None for p in w.panels))
    w.fret_btn.click()
    f = w.fret
    f.tick()
    assert f.picture.image is None and "not measured" in f.status._label.text()
    before = e.links["imaging_laser"].state["shutter"]
    f.buttons["zero"].click()
    wait(lambda: not e.fret.busy)  # `said` is there a moment before its end
    assert not e.fret.error and before and e.cfg["fret"]["zero"]["value"] == pytest.approx([119.5, 34.5], abs=0.3)  # the simulation cuts whole counts off
    wait(lambda: e.links["imaging_laser"].state["shutter"])  # open again
    e.cfg["fret"]["leak"] = {**fret.as_measured(0.15, *e.fret.now()), "donor": 0, "acceptor": 1}
    e.cfg["fret"]["back"] = {**fret.as_measured(0.0, *e.fret.now()), "donor": 0, "acceptor": 1}
    e.set_regions(on_brightest(w, n=2))
    wait(lambda: f._values is not None and len(f._values[1]) > 20)
    assert 0.6 < np.nanmedian(f._values[2]) < 1.2  # 0.4 / 0.6 at rest, up to 0.6 / 0.4
    wait(lambda: f.picture.image is not None)
    f.save(tmp_path / "ratio.csv")
    assert next(csv.reader((tmp_path / "ratio.csv").open()))[1:4] == ["cell 1 ratio", "cell 1 donor", "cell 1 acceptor"]
    e.set_gain(0, 41)
    wait(lambda: f.picture.image is None)  # no ratio with a zero of another gain
    assert "gain of" in f.status._label.text()
    e.set_gain(0, e.cfg["fret"]["zero"]["gains"][0])
    wait(lambda: f.picture.image is not None)
    f.low.setValue(0.3)
    f.close()
    assert "colors" in (tmp_path / "rig2-2p" / "settings.yaml").read_text(encoding="utf-8")

    regions = list(e.regions)
    e.stop()
    wait(lambda: e.state == "idle")
    e.cfg["acquisition"]["duration_s"] = 2.0
    e.start_recording()
    wait(lambda: e.state == "idle")
    page = opened(w, wait)
    assert not page.fret_btn.isHidden() and page.frap_btn.isHidden()
    assert fret.of_recording(page._rec)[2] == fret.Numbers(tuple(e.cfg["fret"]["zero"]["value"]), 0.15, 0.0)
    x0, y0 = page._rec.movies[0].sensor_region()[:2]
    page.regions = [Region(r.name, r.shape, r.x - x0, r.y - y0, radius=r.radius) for r in regions]
    page._regions_changed()
    page.fret_btn.click()
    g = page.fret_window
    wait(lambda: g._values is not None and np.isfinite(g._values[2]).any() and g.picture.image is not None)
    assert 0.5 < np.nanmedian(g._values[2]) < 1.3 and "zero" in g.status._label.text().lower()


def test_the_leak_of_a_donor(start):
    w, e, wait = start(fret=0.0)
    e.start_live()
    wait(lambda: all(p.live is not None for p in w.panels))
    with pytest.raises(RuntimeError, match="zero first"):
        e.fret.measure("leak")
    e.fret.measure("zero")
    wait(lambda: not e.fret.busy)
    e.fret.measure("leak")
    with pytest.raises(RuntimeError, match="wait"):
        e.fret.measure("leak")
    with pytest.raises(RuntimeError, match="wait"):
        e.set_wavelength(900)
    wait(lambda: not e.fret.busy)
    assert not e.fret.error and e.cfg["fret"]["leak"]["value"] == pytest.approx(0.15, abs=0.01), e.fret.error


def test_stop_leaves_the_shutter_closed(start):
    w, e, wait = start()
    e.start_live()
    wait(lambda: all(p.live is not None for p in w.panels))
    e.fret.measure("zero")
    wait(lambda: not e.links["imaging_laser"].state["shutter"])
    e.fret.cancel()
    wait(lambda: not e.fret.busy)
    assert e.fret.error == "Stopped." and e.cfg["fret"]["zero"] is None
    time.sleep(0.3)
    assert not e.links["imaging_laser"].state["shutter"]


def test_bleach_and_recovery(start, tmp_path, monkeypatch):
    from pyris.gui.twophoton import frap_window
    w, e, wait = start(fret=None, bleach_per_mj=1.0, mobile=0.7, recovery_s=2.0, scan_head=[0, 1, 0, 0])
    e.start_live()
    wait(lambda: all(p.live is not None for p in w.panels))
    cells = on_brightest(w, n=2)
    e.stop()
    wait(lambda: e.state == "idle")
    page = w.opto
    page.plan.targets = [frap_window_target(cells[0])]
    page.refresh()

    def accept(dialog):
        dialog.fields["before_s"].setValue(2)
        dialog.fields["after_s"].setValue(10)
        dialog.fields["pulse_ms"].setValue(50)
        dialog.fields["passes"].setValue(3)
        dialog.fields["power_mw"].setValue(15)
        dialog.accept()
        return True
    monkeypatch.setattr(frap_window.FrapDialog, "exec", accept)
    page.frap_btn.click()
    page.frap_btn.click()  # planned again, in place of the first
    assert len(page.plan.events) == 1 and page.plan.events[0].label == "FRAP" and page.plan.events[0].n_pulses == 3
    assert e.cfg["acquisition"]["duration_s"] == pytest.approx(12.2, abs=0.1) and not w._plan.errors
    pulses, errors, _ = e.opto_pulses(w._scan, page.plan, w._plan.seconds)
    assert not errors
    e.start_recording()
    wait(lambda: e.state == "idle", 60)
    view = opened(w, wait)
    assert not view.frap_btn.isHidden() and view._step > 1
    b, = frap.bleaches(frap.stim_file(view._rec))
    assert b.start_s == pytest.approx(2, abs=0.01) and b.targets == ("T1",)
    x0, y0 = view._rec.movies[0].sensor_region()[:2]
    view.regions = [Region(r.name, "circle", r.x - x0, r.y - y0, radius=4.0) for r in cells]
    view._regions_changed()
    view.frap_btn.click()
    f = view.frap_window
    f.reference.setCurrentIndex(0)
    f.zero.setValue(120)
    wait(lambda: 0 in f.fits)
    r, fit = f.fits[0]
    assert view._step == 1 and isinstance(fit, frap.Fit), fit
    assert fit.half_s == pytest.approx(2 * np.log(2), rel=0.1) and 0.6 < fit.mobile < 0.75 and 0.2 < fit.first < 0.5
    assert isinstance(f.fits[1][1], str)  # the cell beside it was not bleached
    f.reference.setCurrentIndex(2)
    wait(lambda: list(f.fits) == [0])
    assert "Without a reference" not in f.status._label.text()
    # the acceptor of a sensor bleached by 80 %, in channels that see 15 % of the donor and 5 % of the acceptor
    numbers, t = fret.Numbers((120.0, 35.0), 0.15, 0.05), np.arange(view._rec.movies[0].n) / view._rec.fps
    there = np.where(t > b.start_s, 0.2, 1.0)
    donor, acceptor = 1000 * (1 - 0.4 * there), 700 * there
    monkeypatch.setattr(fret, "of_recording", lambda rec: ("ch525", "ch610", numbers))
    f.kind.setCurrentIndex(1)
    f.reference.setCurrentIndex(0)
    got = f._calculate([120 + donor + 0.05 * acceptor], [35 + acceptor + 0.15 * donor])
    assert got[0][1][0] == pytest.approx(0.4, abs=0.001)
    wait(lambda: isinstance(f.fits.get(0, (0, 0))[1], str))  # here donor and acceptor were bleached together
    f.kind.setCurrentIndex(0)
    wait(lambda: isinstance(f.fits.get(0, (0, 0))[1], frap.Fit))
    f.save(tmp_path / "frap.csv")
    assert next(csv.reader((tmp_path / "frap.csv").open()))[0] == "roi"
    f.close()
    assert view._step > 1


def frap_window_target(cell):
    from pyris.engine.opto import OptoTarget
    return OptoTarget("T1", "circle", cell.x, cell.y, radius=4, fill="spiral", spacing_px=3)


def test_present_setups_have_none_of_it():
    from pyris import rigs
    from pyris.engine import newrig
    from pyris.engine.config import load_config
    from pyris.gui.twophoton.settings import sections
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])  # noqa: F841

    def shown(c):
        return {"FRET", "FRAP"} & {s[0] for s in sections(c)}

    for rig in ("rig2-2p", "rig4-2p"):
        c = load_config(rigs.RIG_FOLDER / rig / "rig.yaml")
        assert not c["fret"]["offered"] and not c["frap"]["offered"] and not shown(c)
    new = newrig.empty("twophoton")
    assert shown(new) == {"FRET", "FRAP"} and not new["fret"]["offered"] and not new["frap"]["offered"]
