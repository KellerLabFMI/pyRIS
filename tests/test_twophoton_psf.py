"""Point spread function: the fit with known beads, the measurement with simulated devices, its log and its page."""

import csv
import json
import time
from types import SimpleNamespace

import numpy as np
import pytest
import tifffile

from pyris.engine.twophoton import beads
from pyris.engine.twophoton.binfile import BinReader, read_ini
from pyris.engine.twophoton.engine import TwoPhotonEngine
from pyris.engine.twophoton.psf import PsfLog
from pyris.engine.twophoton.scan import make_plan, waveforms, zoomed_plan
from pyris.engine.twophoton.stagejob import StageJob
from test_twophoton_engine import details, light, make

UM, Z = (0.09, 0.06), np.arange(-8, 8.1, 0.5) + 150


def stack(places, diameter, width=(0.55, 0.62, 3.4), noise=5.0, seed=3):
    """Beads (z µm, line, pixel, brightness) made without the functions that are tested."""
    rng = np.random.default_rng(seed)
    q = rng.uniform(-1, 1, (1500, 3))
    q = q[(q ** 2).sum(1) < 1] * diameter / 2
    sx, sy, sz = (w / 2.35482 for w in width)
    y, x = np.arange(260) * UM[0], np.arange(400) * UM[1]
    out = np.full((len(Z), len(y), len(x)), 50.0)
    for z0, line, pixel, bright in places:
        ys, xs = np.abs(y - line * UM[0]) < 2, np.abs(x - pixel * UM[1]) < 2
        a, b, c = (np.exp(-((grid - at - q[:, k, None]) / s) ** 2 / 2)
                   for k, (grid, at, s) in enumerate(((Z, z0, sz), (y[ys], line * UM[0], sy), (x[xs], pixel * UM[1], sx))))
        out[np.ix_(np.arange(len(Z)), ys, xs)] += bright * np.tensordot(a[:, :, None] * b[:, None], c, (0, 0)) / len(q)
    return out + noise * rng.standard_normal(out.shape)


ALONE = [(150.3, 60.4, 70.7, 400), (149.6, 70.1, 200.2, 300), (150.0, 190.5, 90.3, 500), (150.8, 180.0, 300.6, 350)]


@pytest.mark.parametrize("diameter", (0.1, 0.5))
def test_the_width_is_that_of_the_psf_and_not_of_the_bead(diameter):
    f = beads.find(stack(ALONE, diameter), Z, UM, diameter)
    assert len(f.beads) == 4 and not f.left_out
    assert np.allclose(f.fwhm, (0.55, 0.62, 3.4), rtol=0.02)
    for (z, y, x, bright), b in zip(sorted(ALONE, key=lambda p: -p[3]), sorted(f.beads, key=lambda b: -b.peak)):
        assert abs(b.at[0] - z) < 0.05 and abs(b.at[1] - y) < 0.2 and abs(b.at[2] - x) < 0.2
    if diameter == 0.5:  # the bead widens its image, and the average keeps that
        assert beads.find(stack(ALONE, 0.5), Z, UM, 0.001).fwhm[0] > 0.6


def test_average_is_centred_and_has_the_right_width():
    f = beads.find(stack(ALONE, 0.1), Z, UM, 0.1)
    assert abs(f.psf.sum() - 1) < 1e-3 and abs(f.fitted.sum() - 1) < 1e-3
    assert np.unravel_index(f.psf.argmax(), f.psf.shape) == tuple(n // 2 for n in f.psf.shape)
    for axis, (step, wide) in enumerate(zip(f.grid_um, (3.4, 0.62, 0.55))):
        cut = [n // 2 for n in f.psf.shape]
        cut[axis] = slice(None)
        line = f.psf[tuple(cut)] / f.psf.max()
        at = np.flatnonzero(line >= 0.5)
        a, b = at[0], at[-1]
        found = (b - a + (line[a] - 0.5) / (line[a] - line[a - 1]) + (line[b] - 0.5) / (line[b] - line[b + 1])) * step
        assert abs(found / wide - 1) < 0.06


def test_what_is_no_single_bead_is_left_out():
    s = stack(ALONE + [(150, 120.0, 100, 300), (150, 120.0, 130, 300),  # 1.8 µm apart
                       (150, 6.0, 250, 300), (156.9, 120.0, 230, 300), (150, 60, 330, 300), (150, 64.5, 334, 300)], 0.1)
    f = beads.find(s, Z, UM, 0.1)
    assert len(f.beads) == 4 and np.allclose(f.fwhm, (0.55, 0.62, 3.4), rtol=0.02)
    assert f.left_out.pop("another bead beside it") == 2 and f.left_out.pop("at the edge of the image") == 1
    assert f.left_out.pop("not inside the depth range") == 1 and sum(f.left_out.values()) == 1  # two that touch
    assert "too bright" in beads.find(stack([(150, 130, 200, 30000)], 0.1), Z, UM, 0.1).left_out
    assert len(beads.find(stack(ALONE, 0.1), Z, UM, 0.1, middle=0.4).beads) == 1
    empty = beads.find(stack([], 0.1), Z, UM, 0.1)
    assert not empty.beads and empty.fwhm is None and empty.psf is None
    with pytest.raises(ValueError, match="increase"):
        beads.find(s, Z[::-1], UM, 0.1)


def test_zoom_makes_both_scanners_move_less(tmp_path):
    cfg = make(tmp_path)
    cfg["piezo"]["layers"] = 1
    plain, small = make_plan({**cfg, "acquisition": {**cfg["acquisition"], "roi": None}}), zoomed_plan(cfg, 8)
    assert small.shape == plain.shape == (400, 750) and small.layers == 1 and small.frame_rate_hz == plain.frame_rate_hz
    a, b = (waveforms(p, cfg["scanner"], cfg["piezo"])["galvo_y"] for p in (plain, small))
    middle = sum(cfg["scanner"]["galvo_v"]) / 2
    assert np.ptp(a) > 0.4 and np.allclose(b - middle, (a - middle) / 8)
    for wrong in (1, 0.5, 50):
        with pytest.raises(ValueError, match="zoom"):
            zoomed_plan(cfg, wrong)


def test_a_step_shorter_than_the_tolerance_is_waited_for():
    """A slow stage that begins late: the position is read when it has come to rest, not before it moved."""
    class Slow:
        t0 = time.monotonic()

        def do(self, what, quiet=False):
            at = float(np.clip((time.monotonic() - self.t0 - 0.15) * 2.5, 0, 0.5))
            return SimpleNamespace(result=lambda timeout: {"z_fine": at})
    job = StageJob(SimpleNamespace(links={"stage": Slow()}, cfg={"stage": {"timeout_s": 5}}))
    job._job = {"stop": job._cancel}
    assert job._still({"z_fine": 0.5})["z_fine"] == pytest.approx(0.5, abs=0.02)


@pytest.fixture
def engine(tmp_path):
    cfg = make(tmp_path, speed=3.0)
    cfg["psf"].update(folder=str(tmp_path / "psf"), bead_um=0.2, range_um=8, step_um=1.0, average=6)
    e = TwoPhotonEngine(cfg)
    e.wait_ready()
    light(e)
    yield e
    e.shutdown()


def done(e, seconds=300):  # on a busy computer it took more than 60
    end = time.time() + seconds
    while e.psf.busy:
        e.poll()
        assert time.time() < end
        time.sleep(0.01)
    e.poll()


def test_measurement_log_and_recording(engine, tmp_path):
    e = engine
    e.cfg["psf"]["bead_um"] = None
    with pytest.raises(ValueError, match="diameter"):
        e.psf.measure()
    e.cfg["psf"].update(bead_um=0.2, objective="16x", bead_name="lot 7")
    home = e.position()
    e.psf.measure("first")
    assert e.state == "live" and e.psf.shown and e.busy_with
    for refused in (lambda: e.go({"x": 5.0}), lambda: e.psf.measure(), e.finder.calibrate, e.start_recording):
        with pytest.raises(RuntimeError):
            refused()
    done(e)
    assert e.psf.error == "" and all(abs(e.position()[a] - v) < 0.1 for a, v in home.items())
    r = e.psf.result
    assert np.allclose(r["fwhm_um"], e.cfg["simulation"]["psf_um"], rtol=0.04) and len(r["beads"]) >= 3
    assert np.allclose(r["um_per_px"], [0.5 / 8, 0.75 / 8], rtol=0.02) and r["um_per_px_from"] == "measured at this zoom"
    with pytest.raises(RuntimeError, match="Settings, PSF"):  # the reference cannot be looked for in the small field
        e.finder.calibrate()
    e.stop()
    e.wait_idle(20)

    folder = tmp_path / "psf" / "simulated" / r["id"]  # apart from measurements with real devices
    d = json.loads((folder / "psf.json").read_text(encoding="utf-8"))
    assert d["objective"] == "16x" and d["note"] == "first" and d["wavelength_nm"] == 930 and len(d["z_um"]) == 17
    for name in ("psf_measured", "psf_fitted"):  # the .bin holds the same as the TIFF
        ini, b, want = read_ini(folder / f"{name}.ini"), BinReader(folder / f"{name}.bin"), tifffile.imread(folder / f"{name}.tif")
        got = np.stack([b.frame(i) for i in range(b.n)]) / float(ini["pyris.scale"])
        assert got.shape == want.shape and np.abs(got - want).max() < 2e-5 * want.max()
        assert [float(ini[f"pyris.{k}"]) for k in ("z_step_um", "um_per_px_y", "um_per_px_x")] == pytest.approx(d["psf_grid_um"])
    with tifffile.TiffFile(folder / "psf_measured.tif") as t:
        assert t.asarray().shape == e.psf.images["measured"].shape and t.imagej_metadata["spacing"] == pytest.approx(1, abs=0.05)
        assert t.imagej_metadata["unit"] == "um"
        assert t.pages[0].tags["XResolution"].value[1] / t.pages[0].tags["XResolution"].value[0] == pytest.approx(0.0625, rel=0.03)
    assert {tifffile.imread(folder / f"stack_{s}.tif").shape for s in e.channels} == {(17, 386, 750)}
    row, = csv.DictReader(open(tmp_path / "psf" / "simulated" / "psf_log.csv", encoding="utf-8"))
    assert row["id"] == r["id"] and row["bead_um"] == "0.2" and float(row["fwhm_z_um"]) == pytest.approx(3.5, rel=0.04)
    assert np.allclose(e.psf.load(r["id"])["fitted"], e.psf.images["fitted"])

    e.start_recording()
    assert e.wait_idle(30)["problems"] == []
    named = details(e)["psf"]
    assert named["id"] == r["id"] and named["fwhm_um"] == d["fwhm_um"] and named["days_before"] == 0 and details(e)["scan"]["zoom"] == 1
    e.psf.log.set_usable(r["id"], False, "slide was tilted")
    assert e.psf.log.last() is None and PsfLog(folder.parent, r["rig"]).entries[0]["why_not"] == "slide was tilted"


def test_stop_and_a_place_without_beads(engine):
    e = engine
    e.psf.measure()
    time.sleep(0.5)
    e.stop()
    done(e)
    e.wait_idle(20)
    assert e.psf.error == "Stopped." and e.psf.result is None and not e.psf.log.entries
    e.set_power(0)
    e.cfg["psf"].update(measure_pixels=False, range_um=4)
    e.psf.measure()
    done(e)
    r = e.psf.result
    assert e.psf.error == "" and not r["usable"] and r["fwhm_um"] is None and e.psf.log.last() is None
    assert r["um_per_px_from"] == "calculated from the settings" and len(e.psf.log.entries) == 1
    with pytest.raises(ValueError):
        e.psf.log.set_usable(r["id"], True)


def test_which_measurement_a_recording_names(tmp_path):
    def entry(name, day, nm, usable=True, rig="rig2-2p"):
        (tmp_path / name).mkdir()
        d = {"id": name, "measured": f"2026-01-{day:02d} 10:00:00", "rig": rig, "usable": usable, "wavelength_nm": nm, "fwhm_um": [0.5, 0.5, 3],
             "objective": "", "bead_um": 0.2, "simulated": [], "beads": [], "um_per_px": [0.1, 0.1]}
        (tmp_path / name / "psf.json").write_text(json.dumps(d), encoding="utf-8")
    entry("a", 1, 930)
    entry("b", 2, 1040)
    entry("c", 3, 930, usable=False)
    entry("d", 4, 930, rig="rig4-2p")
    (tmp_path / "e").mkdir()
    (tmp_path / "e" / "psf.json").write_text("{", encoding="utf-8")
    log = PsfLog(tmp_path, "rig2-2p")
    assert [d["id"] for d in log.entries] == ["c", "b", "a"] and log.unreadable == ["e"]
    assert log.last()["id"] == "b" and log.last(940)["id"] == "a" and log.for_recording(800)["id"] == "b"


def test_page(tmp_path):
    from PySide6 import QtWidgets
    from labstyle import apply_plot_style, apply_style
    from pyris.gui.twophoton.window import TwoPhotonWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    cfg = make(tmp_path, speed=3.0)
    cfg["psf"].update(folder=str(tmp_path / "psf"), range_um=8, step_um=1.0, average=6)
    e = TwoPhotonEngine(cfg)
    w = TwoPhotonWindow(e)
    w.show()

    def until(cond, seconds=40):
        end = time.time() + seconds
        while not cond():
            app.processEvents()
            time.sleep(0.005)
            assert time.time() < end
    try:
        until(lambda: e.state == "idle")
        light(e)
        p = w.psf
        w.show_page("PSF")
        until(lambda: p.stage.buttons[0].isEnabled())
        until(lambda: not p.measure.isEnabled())
        assert "diameter" in p.words.text() and "No PSF" in p.last.text()
        p.bead.setValue(0.2)
        until(p.measure.isEnabled)
        w._live()  # the full field first
        until(lambda: p.image._frame is not None)
        before = w.panels[0].live[0]
        p.live.click()
        until(lambda: e.psf.shown and p.live.isChecked())
        until(lambda: p.state.text() == "Live, zoom 8 x")
        until(lambda: p.image._frame.shape == (386, 750))
        assert w.panels[0].live[0].shape == before.shape  # the Acquire page does not get images of the small field
        w._settings_changed()
        assert not w._live_pending
        p.measure.click()
        until(lambda: e.psf.busy and not w.rec_btn.isEnabled() and not p.bead.isEnabled())
        until(lambda: not e.psf.busy and p.table.rowCount() == 1)
        assert w.problems.isHidden() and p.values[2].text().startswith("3.") and "today" in p.last.text() and not p.view.isHidden()
        assert len(p.marks.data) == len(e.psf.result["beads"]) and p.table.item(0, 9).text() == "In use"
        w.view_btns["Viewer"].setChecked(True)
        until(lambda: e.state == "idle")  # nobody looks at the beads any more
        e.psf.log.set_usable(e.psf.result["id"], False, "test")
        w.show_page("PSF")
        assert p.table.item(0, 9).text() == "Not used: test" and p.use.text() == "Use again"
        p.use.click()
        assert e.psf.log.last() is not None
    finally:
        w.close()
        app.processEvents()
