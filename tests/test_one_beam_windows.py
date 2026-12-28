"""Two lasers in turn, and stimulation with the imaging beam, in the program with simulated devices: from the panels to the data viewer."""

import csv
import json
import os
import time
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from PySide6 import QtWidgets

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_fret_frap_windows import on_brightest, opened  # noqa: E402
from test_twophoton_engine import details, light  # noqa: E402
from test_twophoton_mirrors import new_setup  # noqa: E402

from pyris.engine.opto import OptoTarget, StimEvent  # noqa: E402
from pyris.engine.playback import BinMovie, Region  # noqa: E402
from pyris.engine.twophoton import fret  # noqa: E402
from pyris.engine.twophoton.engine import TwoPhotonEngine  # noqa: E402


@pytest.fixture(params=[False, True], ids=["bin", "nwb"])  # nwb: as new setups record
def start(request, tmp_path, monkeypatch):
    """start(change of the settings, simulation) gives (window, engine, wait): two galvos and a modulator that is switched with them."""
    from labstyle import apply_plot_style, apply_style
    from pyris.gui.twophoton.window import TwoPhotonWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    monkeypatch.setattr(QtWidgets.QMessageBox, "question", staticmethod(lambda *a, **k: QtWidgets.QMessageBox.StandardButton.Yes))
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", staticmethod(lambda *a, **k: pytest.fail(a[2])))
    open_ones, nwb = [], request.param

    def wait(true, seconds=40):
        end = time.monotonic() + seconds
        while not true():
            assert time.monotonic() < end
            app.processEvents()
            time.sleep(0.005)

    def make_one(change, **simulation):
        cfg = new_setup(tmp_path, pixel_us=2.0)
        cfg["rig"]["made_in_pyris"] = True
        cfg["hardware"]["power"] = "conoptics-pockels"
        cfg["power"].update(timed=True, mw_at_full={930: 100.0})
        cfg["power"]["analog_line"] = "Dev1/ao3"
        cfg["storage"].update(record_nwb=nwb, frame_details=True)
        change(cfg)
        cfg["simulation"].update(**{"noise": 1, "zero": [120.0, 35.0], **simulation})
        e = TwoPhotonEngine(cfg)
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


def movie(path, layer=0):
    """One channel as the data viewer reads it, .bin or .nwb."""
    if path.endswith(".nwb"):
        from pyris.engine.nwbmovie import Images
        return BinMovie(path, layer, images=Images(path))
    return BinMovie(path, layer)


def table(e):
    """The details of each frame."""
    file = max(Path(e.cfg["records_folder"]).rglob("*_framelog.csv"), key=lambda f: f.name)
    return list(csv.DictReader(open(file, encoding="utf-8")))


def two(cfg):
    cfg["second_laser"].update(present=True, nm=1040, mw_at_full=50.0, analog_line="Dev1/ao4")
    cfg["fret"]["offered"] = True


def test_two_lasers_from_the_panel_to_the_ratio(start, monkeypatch):
    w, e, wait = start(two, fret=0.4, leak=0.15, direct=0.25)
    panel = w.laser
    assert not panel.turns.isChecked() and e.plan()[0].layers == 1
    panel.turns.click()
    assert e.plan()[0].lasers == 2 and [w.rois.layer.itemText(k) for k in range(2)] == ["930 nm", "1040 nm"] and "per laser" in w.f_rate.text()
    panel.second.value_changed.emit(15.0)
    wait(lambda: e.links["power"].state.get("second") == 15)
    panel.update_state()
    assert "7.5 mW" in panel.second_words.toolTip() + panel.second_words.text()
    e.start_live()
    wait(lambda: all(p.live is not None for p in w.panels))
    panel.turns.click()  # the live view starts again with one laser, but not after Stop
    w._stop()
    end = time.monotonic() + 1
    wait(lambda: time.monotonic() > end)
    assert e.state == "idle"
    panel.turns.click()
    light(e)
    e.set_second_power(15)
    e.start_live()
    wait(lambda: e.state == "live" and e.traces is not None and all(p.live is not None for p in w.panels))
    e.fret.measure("zero")
    wait(lambda: e.fret.said or e.fret.error)
    assert not e.fret.error, e.fret.error
    now = {**{"gains": e.fret.now()[0], "nm": e.fret.now()[1]}, "donor": 0, "acceptor": 1}
    e.cfg["fret"].update(leak={"value": 0.15, **now}, back={"value": 0.0, **now}, direct={"value": 0.25, "powers": e.fret.powers(), **now})
    regions = on_brightest(w, n=2)
    e.stop()
    wait(lambda: e.state == "idle")
    e.cfg["acquisition"]["duration_s"] = 3.0
    monkeypatch.setattr(w, "_error", lambda error: pytest.fail(f"The recording was refused: {error}"))
    w._record(asked=True)
    assert e.state == "recording", f"not started: {w._last_problem}"
    wait(lambda: e.state == "idle")
    m = details(e)
    ini = movie(m["files"]["ch525"]).info
    assert (ini["piezo.nbrlayers"], ini["pyris.scan.lasers"], ini["pyris.scan.second_wavelength_nm"], ini["pyris.scan.second_power_mw"]) == ("2", "2", "1040", "7.5")
    assert ini["pyris.fret_direct"] == "0.25" and ini["pyris.piezo_movement"] == "none"
    first, second = (movie(m["files"]["ch525"], k)._bin.frame(3).astype(float) for k in (0, 1))
    rows = table(e)
    assert {(x["layer"], x["laser_nm"], x["power_percent"], x["power_mw"]) for x in rows} == {("1", "930", "15", "15"), ("2", "1040", "15", "7.5")}
    assert first[10:].mean() > second[10:].mean() + 10  # the donor is dark with the second laser
    page = opened(w, wait)
    assert [page.layer.itemText(k) for k in range(2)] == ["930 nm", "1040 nm"]
    x0, y0 = page._rec.movies[0].sensor_region()[:2]
    page.regions = [Region(r.name, r.shape, r.x - x0, r.y - y0, radius=r.radius) for r in regions]
    page._regions_changed()
    page.fret_btn.click()
    g = page.fret_window
    wait(lambda: g._values is not None and np.isfinite(g._values[2]).all() and g.picture.image is not None)
    corrected = np.nanmedian(g._values[2])
    assert 0.55 < corrected < 1.2, corrected  # 0.4 / 0.6 at rest; with the light of the direct excitation 0.4 more
    g.close()
    own = g.source._numbers
    monkeypatch.setattr(fret, "of_recording", lambda rec: ("ch525", "ch610", replace(own, direct=0.0)))
    page.fret_window.source.__init__(page)
    g.open()
    g._values = None
    g._again()
    wait(lambda: g._values is not None and np.isfinite(g._values[2]).all())
    assert np.nanmedian(g._values[2]) > corrected + 0.25
    page.layer.setCurrentIndex(1)
    wait(lambda: page._rec is not None and page._rec.layer == 1 and page._frames)
    page.fret_btn.click()
    page.fret_window.tick()
    assert "choose the layer of the imaging laser" in page.fret_window.status._label.text()


def test_the_acceptor_alone_with_both_lasers(start):
    w, e, wait = start(two, fret=0.0, donor=0.0, direct=0.2)
    with pytest.raises(RuntimeError, match="live view"):
        e.fret.measure("direct")
    e.set_lasers(2)
    e.set_second_power(15)
    wait(lambda: e.links["power"].state.get("second") == 15)
    e.start_live()
    wait(lambda: all(p.live is not None for p in w.panels))
    e.fret.measure("zero")
    wait(lambda: not e.fret.busy)
    e.fret.measure("direct")
    wait(lambda: (e.fret.said and "excites" in e.fret.said) or e.fret.error)
    m = e.cfg["fret"]["direct"]
    assert not e.fret.error and m["value"] == pytest.approx(0.2, abs=0.03) and m["powers"] == [15, 15]


def imaging_beam(cfg):
    cfg["hardware"].update(laser="imaging-beam", opto=True, opto_from="imaging")
    cfg["laser"].update(max_power_mw=40.0, beam="imaging", power_control="analog", min_pulse_us=10)
    cfg["frap"]["offered"] = True
    cfg["detectors"][0].update(gate_line="port0/line3", gate_closed="high")


def test_stimulation_and_frap_with_the_imaging_beam(start):
    w, e, wait = start(imaging_beam)
    assert e.same_beam and e.has_scan_head and w.laser.opto is None
    page = w.opto
    assert page.turn.isHidden() and page.calib_btn.isHidden() and not page.frap_btn.isHidden()
    with pytest.raises(RuntimeError, match="Nothing to calibrate"):
        e.head.calibrate()
    e.set_wavelength(930)
    wait(lambda: abs(e.wavelength_nm - 930) < 0.5)
    targets = [OptoTarget("Spine", "point", 40, 30)]
    page.plan.targets, page.plan.events = targets, [StimEvent(0.5, ["Spine"], pulse_ms=2, freq_hz=20, n_pulses=4, power_mw=20)]
    page.refresh()
    page.update_state()
    assert "goes to the targets itself" in page.head_state._label.text()
    p = e.stim.precision("opto")
    assert p.step_us == 2 and "pixel" in p.limit and e.stim.rate() == pytest.approx(e.plan()[0].line_rate_hz)
    e.cfg["acquisition"]["duration_s"] = 2.0
    w._record(asked=True)
    assert e.state == "recording", f"not started: {w._last_problem}"
    with pytest.raises((RuntimeError, ValueError)):
        e.set_wavelength(900)
    wait(lambda: e.state == "idle")
    assert e.last_result["problems"] == []
    m = details(e)
    stim = next(p for p in Path(e.cfg["records_folder"]).rglob("*_stim.csv"))
    rows = list(csv.DictReader(open(stim, encoding="utf-8")))
    assert len(rows) == 4 and float(rows[0]["on_s"]) == pytest.approx(0.5, abs=1e-5) and m["opto"]["with_imaging_beam"] and m["opto"]["wavelength_nm"] == 930
    json.dumps(m["opto"])
    b = movie(m["files"]["ch525"])._bin
    lit = [float(x["opto_ms"]) for x in table(e)]
    assert sum(lit) == pytest.approx(4 * 2, abs=0.02) and 0 < sum(v > 0 for v in lit) <= 8
    r, lines = rows[0], b.shape[0]
    frame, line = int(r["on_frame"]), int(r["on_line"])
    image = b.frame(frame)
    assert line >= lines or abs(np.median(image[line]) - 120) < 12 and np.median(image[(line + 40) % lines]) > np.median(image[line])  # dark, and light again


def test_a_bleach_with_the_imaging_beam_recovers(start, monkeypatch):
    from pyris.engine import frap
    from pyris.gui.twophoton import frap_window
    w, e, wait = start(imaging_beam, bleach_per_mj=1.0, mobile=0.7, recovery_s=1.0)
    e.start_live()
    wait(lambda: all(p.live is not None for p in w.panels))
    cell, = on_brightest(w)
    e.stop()
    wait(lambda: e.state == "idle")
    page = w.opto
    page.plan.targets = [OptoTarget("T1", "circle", cell.x, cell.y, radius=4, fill="spiral", spacing_px=3)]
    page.refresh()

    def accept(dialog):
        for key, value in {"before_s": 1, "after_s": 5, "pulse_ms": 50, "passes": 3, "power_mw": 15}.items():
            dialog.fields[key].setValue(value)
        dialog.accept()
        return True
    monkeypatch.setattr(frap_window.FrapDialog, "exec", accept)
    page.frap_btn.click()
    w._record(asked=True)
    assert e.state == "recording", f"not started: {w._last_problem}"
    wait(lambda: e.state == "idle", 60)
    assert e.last_result["problems"] == []
    view = opened(w, wait)
    b, = frap.bleaches(frap.stim_file(view._rec))
    assert b.start_s == pytest.approx(1, abs=0.01)
    x0, y0 = view._rec.movies[0].sensor_region()[:2]
    view.regions = [Region("cell", "circle", cell.x - x0, cell.y - y0, radius=4.0)]
    view._regions_changed()
    view.frap_btn.click()
    f = view.frap_window
    f.reference.setCurrentIndex(0)
    f.zero.setValue(120)
    wait(lambda: 0 in f.fits)
    fit = f.fits[0][1]
    assert isinstance(fit, frap.Fit), fit
    assert fit.half_s == pytest.approx(np.log(2), rel=0.2) and 0.55 < fit.mobile < 0.8
