"""Lifetimes in the data viewer: files of PicoQuant, Becker & Hickl and FLIMage, recordings of pyRIS with their photons, and the window. The .ptu are written with ptufile and
the .flim with tifffile. A .sdt cannot be written, so sdtfile has a stand-in that says what the real package says. Real files of all three were tried by hand."""

import csv
import io
import os
import time
from types import SimpleNamespace as Some

import numpy as np
import pytest
import tifffile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_flim import engine, until  # noqa: F401
from test_playback import _wait
from test_twophoton_engine import light

from pyris.drivers.lifetime import simulated as sim
from pyris.engine import formats, helpers
from pyris.engine.playback import Recording, Region
from pyris.engine.twophoton.flim import decay, offline, ptu, saved
from pyris.engine.twophoton.zlayout import layout_of
from pyris.engine.viewer import Viewer

LEFT, RIGHT = 1.0, 3.0  # ns, lifetimes in the two halves of all images here
T0, SIGMA = 1.5, 0.1
ROIS = [Region("L", "rect", 3.5, 7.5, width=6, height=12), Region("R", "rect", 11.5, 7.5, width=6, height=12)]


@pytest.fixture(autouse=True)
def nobody_records(monkeypatch):
    monkeypatch.setattr(helpers, "recording", lambda: False)


def photons(*first, steps=125, ps=100.0, period=12.5, window=None, most=200, dtype=np.uint16):
    """[*first, 16 lines, 16 pixels, steps]. Image k has k+1 times the photons of the first one."""
    clock, rng = decay.Clock(ps, period, bins=steps), np.random.default_rng(1)
    shares = [decay._in_channels(clock, [tau], [1.0], T0, SIGMA)[:steps] for tau in (LEFT, RIGHT)]
    rows = np.stack([shares[x >= 8] / shares[x >= 8].sum() for x in range(16)])
    if window:
        rows[:, :window[0]] = rows[:, window[1]:] = 0
    n = int(np.prod(first, dtype=int))
    out = rng.poisson(np.arange(1, n + 1)[:, None, None, None] * most * np.broadcast_to(rows, (16, 16, steps)))
    return out.reshape(*first, 16, 16, steps).astype(dtype)


def lifetimes(view, k=0, response=None):
    """Of the whole image, L and R, by the phasor."""
    scale = decay.Scale(view.clock, response or decay.Response(T0, SIGMA))
    return [float(scale.tau(z.real, z.imag)) for z, _ in (view.phasor_of(k, r) for r in range(len(view.names)))]


def right(view, k=0, **kw):
    _, left, other = lifetimes(view, k, **kw)
    return left == pytest.approx(LEFT, rel=0.05) and other == pytest.approx(RIGHT, rel=0.05)


# ---------------------------------------------------------------------- a part of the period
@pytest.mark.parametrize("window", [None, (12, 246), (30, 200)])
@pytest.mark.parametrize("background", [0.0, 0.2])
def test_lifetimes_when_only_a_part_of_the_period_was_seen(window, background):
    clock, response = decay.Clock(48.86, 12.49, window=window), decay.Response(1.6, 0.12)
    assert clock.whole == (window is None) and clock.width.sum() == (256 if window is None else window[1] - window[0])
    scale, wave = decay.Scale(clock, response), (clock.cos + 1j * clock.sin)[clock.seen]
    for tau in (0.3, 1.0, 2.5, 5.0):
        share = decay._in_channels(clock, [tau], [1.0], 1.6, 0.12)
        z = ((1 - background) * share / share.sum() + background / len(share)) @ wave
        assert float(scale.tau(z.real, z.imag)) == pytest.approx(tau, rel=0.01)
        f = decay.fit(np.random.default_rng(2).poisson(1e6 * decay.curve(clock, [tau], [1.0], 1.6, 0.12, background)), clock)
        assert f.taus[0] == pytest.approx(tau, rel=0.03) and f.t0 == pytest.approx(1.6, abs=0.02) and f.chi2 < 2


def test_the_part_that_was_seen_is_found():
    d = photons(1).sum(axis=(0, 1, 2)) + 50
    assert saved.clock_for(100, 12.5, 1, d[None]).window is None
    d[:7] = d[118:] = 0
    d[117] //= 5  # only partly measured
    assert saved.clock_for(100, 12.5, 1, d[None]).window == (7, 117)
    assert saved.clock_for(100, 12.5, 1, 0 * d[None]).window is None


def test_too_few_photons_for_a_response():
    clock = decay.Clock(100, 12.5)
    assert saved.response_of(np.ones(clock.bins), clock) is None
    r = saved.response_of(1e5 * decay.curve(clock, [2.0], [1.0], T0, SIGMA), clock)
    assert r.t0_ns == pytest.approx(T0, abs=0.02) and r.sigma_ns == pytest.approx(SIGMA, abs=0.03)


# ---------------------------------------------------------------------- PicoQuant
def write_ptu(path, data, dims, ps=100.0):
    import ptufile
    ptufile.imwrite(path, np.ascontiguousarray(data), 12.5e-9, ps * 1e-12, dims=dims, pixel_time=1e-4)  # 8,000 laser pulses for a pixel
    return path


def counts(data):
    return data.sum(axis=-1)


def test_ptu_time_series_with_two_channels(tmp_path):
    data = photons(6, 2)
    path = write_ptu(tmp_path / "a.ptu", np.moveaxis(data, 1, 3), "TYXCH")
    movies = formats.movies_of(path)
    assert [m.suffix for m in movies] == ["channel 1", "channel 2"] and movies[0].n == 6 and movies[0].layout is None
    for c, m in enumerate(movies):
        for i in (5, 0, 3):
            assert np.array_equal(m.frame(i), counts(data)[i, c]), (c, i)
    view = saved.load(movies[0], ROIS)
    assert np.array_equal(view.counts, counts(data).sum(axis=0)) and view.names == ["Whole image", "L", "R"]
    assert right(view) and right(view, 1) and view.info["laser_said"] and view.info["laser_mhz"] == pytest.approx(80)
    course = view.info["course"]
    assert course.across == saved.TIME and np.allclose(np.diff(course.x), 1 / movies[0].fps)
    assert np.allclose(course.photons[:, 1, 0], counts(data)[:, 1].sum(axis=(1, 2)), rtol=1e-3)
    one = saved.load(movies[0], ROIS, range(3, 4))
    assert np.array_equal(one.counts, counts(data)[3]) and one.info["course"] is None and right(one)


def test_ptu_z_series(tmp_path):
    data = photons(2, 3)
    m = formats.movies_of(write_ptu(tmp_path / "a.ptu", data[:, :, :, :, None], "TZYXCH"))[0]
    assert m.n == 6 and m.layout.stacks == 2 and len(m.layout.z_um) == 3
    assert all(np.array_equal(m.frame(i), counts(data).reshape(6, 16, 16)[i]) for i in range(6))
    assert np.array_equal(saved.load(m, (), range(4, 5)).counts[0], counts(data)[1, 1])
    assert np.array_equal(saved.load(m).counts[0], counts(data).sum(axis=(0, 1)))


def test_ptu_with_many_steps_of_time(tmp_path):
    data = photons(1, steps=1250, ps=10.0)
    m = formats.movies_of(write_ptu(tmp_path / "a.ptu", data[:, :, :, None], "TYXCH", 10.0))[0]
    view = saved.load(m, ROIS)
    assert view.clock.resolution == pytest.approx(0.04) and right(view) and np.array_equal(view.counts[0], counts(data)[0])


def test_only_ptu_with_images_are_listed(tmp_path):
    write_ptu(tmp_path / "a.ptu", photons(1)[:, :, :, None], "TYXCH")
    text = (tmp_path / "a.ptu").read_bytes()
    at = text.index(b"Measurement_SubMode") + 40
    (tmp_path / "point.ptu").write_bytes(text[:at] + (1).to_bytes(8, "little") + text[at + 8:])
    (tmp_path / "damaged.ptu").write_bytes(b"PQTTTR\0\0")
    assert [e["base"] for e in formats.found_in(tmp_path, os.listdir(tmp_path))] == ["a.ptu"]
    with pytest.raises(ValueError):
        formats.movies_of(tmp_path / "damaged.ptu")


# ---------------------------------------------------------------------- Becker & Hickl
def block(data, board=0, rate=80e6, dims="YXH"):
    info = np.zeros((), [("mod_type", "S16"), ("syn_fd", "i2"), ("scan_rx", "i4"), ("scan_ry", "i4"), ("StopInfo", [("max_sync_rate", "f4")])])
    info["mod_type"], info["syn_fd"], info["scan_rx"], info["scan_ry"] = b"SPC-150", 1, 1, 1
    info["StopInfo"]["max_sync_rate"] = rate
    info = info.view(np.recarray)
    return Some(dims=tuple(dims), shape=data.shape, asarray=lambda: data, header=Some(lblock_no=board << 24), measure_info=info, tcspc_resolution=1e-10)


@pytest.fixture
def sdt(tmp_path, monkeypatch):
    from pyris.engine.formats import sdt as module

    def make(*blocks):
        monkeypatch.setattr(module, "SdtFile", lambda path: Some(blocks=blocks, close=lambda: None))
        (tmp_path / "a.sdt").write_bytes(b"")
        return tmp_path / "a.sdt"
    return make


def test_sdt_with_two_boards(sdt):
    data = photons(2, window=(8, 118))
    movies = formats.movies_of(sdt(*(block(d, k) for k, d in enumerate(data))))
    assert [m.suffix for m in movies] == ["channel 1", "channel 2"] and movies[0].n == 1 and np.array_equal(movies[1].frame(0), counts(data)[1])
    view = saved.load(movies[0], ROIS)
    assert view.clock.window == (8, 118) and right(view) and right(view, 1) and view.info["unit"] == "SPC-150"


def test_sdt_with_several_images_of_a_board(sdt):
    data = photons(3)
    m, = formats.movies_of(sdt(*(block(d) for d in data)))
    assert m.n == 3 and np.array_equal(m.frame(2), counts(data)[2])
    view = saved.load(m, ROIS)
    assert view.info["course"].across == saved.NUMBER and right(view)


def test_sdt_that_does_not_say_the_laser(sdt):
    m, = formats.movies_of(sdt(block(photons(1)[0], rate=0)))
    view = saved.load(m, ROIS, laser_mhz=80)
    assert not view.info["laser_said"] and right(view)
    assert saved.load(m, ROIS, laser_mhz=40).clock.period == 25


def test_sdt_without_images(sdt):
    with pytest.raises(ValueError, match="no images"):
        formats.movies_of(sdt(block(np.zeros(256, np.uint16), dims="H")))


# ---------------------------------------------------------------------- FLIMage
def write_flim(path, pages, seconds=0.0, step_s=2.0, more="", form="Linear", dtype=np.uint8):
    """pages: [page, channel, line, pixel, step]"""
    c, h, w, steps = pages.shape[1:]
    with tifffile.TiffWriter(path) as f:
        for k, page in enumerate(pages):
            when = np.datetime64("2026-12-27T10:00:00.000") + np.timedelta64(int(1000 * (seconds + k * step_s)), "ms")
            text = "\r\n".join(["FLIMimage parameters", f"State.Acq.pixelsPerLine = {w};", f"State.Acq.linesPerFrame = {h};", f"State.Acq.nChannels = {c};", "State.Acq.zoom = 10;",
                                "State.Acq.field_of_view = [320, 320];", "State.Acq.scanVoltageMultiplier = [1, 0.5];", "State.Acq.acqFLIMA = [True, True];",
                                f"State.Spc.spcData.n_dataPoint = {steps};", "State.Spc.spcData.resolution = [100, 100];", "State.Spc.datainfo.syncRate = [80000000, 0];",
                                "SaveChannels = [True, True];", f"Acquired_Time = {when};", f"Format = {form};", *more.split("|")])
            f.write(page.astype(dtype).reshape(1, -1), description=text, compression="lzw", metadata=None, contiguous=False)
    return path


def test_flim_time_series(tmp_path):
    data = photons(5, 2, most=60)
    movies = formats.movies_of(write_flim(tmp_path / "a.flim", data))
    assert len(movies) == 2 and movies[0].n == 5 and movies[0].fps == pytest.approx(0.5) and movies[0].info["pyris.scan.um_per_px"] == "2 1"
    assert all(np.array_equal(movies[c].frame(i), counts(data)[i, c]) for i in range(5) for c in (0, 1))
    view = saved.load(movies[1], ROIS)
    assert right(view) and right(view, 1) and np.array_equal(view.counts, counts(data).sum(axis=0)) and list(view.info["course"].x) == [0, 2, 4, 6, 8]


def test_flim_files_with_one_image_each_are_one_time_series(tmp_path):
    data = photons(12, 1, most=20)
    for k in range(12):
        write_flim(tmp_path / f"cell{k + 1:03d}.flim", data[k:k + 1], 30.0 * k)
    write_flim(tmp_path / "other001.flim", data[:1])
    assert [e["base"] for e in formats.found_in(tmp_path, os.listdir(tmp_path))] == ["cell001.flim", "other001.flim"]
    m, = formats.movies_of(tmp_path / "cell001.flim")
    assert m.n == 12 and m.fps == pytest.approx(1 / 30) and np.array_equal(m.frame(11), counts(data)[11, 0]) and "12 files" in m.notes[0]
    assert formats.movies_of(tmp_path / "other001.flim")[0].n == 1
    write_flim(tmp_path / "cell005.flim", photons(1, 1, steps=64))
    with pytest.raises(ValueError, match="cell005.flim has another size"):
        saved.load(m)


def test_flim_z_series(tmp_path):
    data = photons(4, 1, most=30)
    m, = formats.movies_of(write_flim(tmp_path / "a.flim", data, more="State.Acq.ZStack = True;|State.Acq.nSlices = 4;|State.Acq.sliceStep = 1.5;"))
    assert m.layout.z_um == (0, 1.5, 3, 4.5) and np.array_equal(m.frame(2), counts(data)[2, 0])
    course = saved.load(m, ROIS).info["course"]
    assert course.across == saved.DEPTH and list(course.x) == [0, 1.5, 3, 4.5]


@pytest.mark.parametrize("form, order", [("ChTime_YX", (0, 3, 1, 2)), ("Time_ChYX", (3, 0, 1, 2))])
def test_flim_with_other_orders(tmp_path, form, order):
    data = photons(1, 2)
    path = write_flim(tmp_path / "a.flim", data, form=form, dtype=np.uint16)
    with tifffile.TiffFile(path) as f:
        text = f.pages[0].description
    tifffile.imwrite(path, data[0].transpose(order).reshape(1, -1), description=text, metadata=None)
    movies = formats.movies_of(path)
    assert all(np.array_equal(m.frame(0), counts(data)[0, c]) for c, m in enumerate(movies)) and right(saved.load(movies[0], ROIS), 1) and "by hand" in movies[0].notes[0]


def test_flim_with_a_channel_without_times(tmp_path):
    data = photons(1, 2)[0]
    path = write_flim(tmp_path / "a.flim", data[None], more="", dtype=np.uint16)
    with tifffile.TiffFile(path) as f:
        text = f.pages[0].description.replace("acqFLIMA = [True, True]", "acqFLIMA = [False, True]")
    tifffile.imwrite(path, np.concatenate([counts(data)[0].ravel(), data[1].ravel()]).astype(np.uint16)[None], description=text, metadata=None)
    movies = formats.movies_of(path)
    assert np.array_equal(movies[0].frame(0), counts(data)[0]) and np.array_equal(movies[1].frame(0), counts(data)[1])
    view = saved.load(movies[0], ROIS)
    assert view.detectors == [1] and right(view)


def test_flim_that_does_not_fit_its_settings(tmp_path):
    path = write_flim(tmp_path / "a.flim", photons(1, 1), more="State.Acq.linesPerFrame = 17;")
    with pytest.raises(ValueError, match="does not fit"):
        formats.movies_of(path)
    with pytest.raises(ValueError, match="which pyRIS does not know"):
        formats.movies_of(write_flim(tmp_path / "b.flim", photons(1, 1), form="Upside_Down"))


# ---------------------------------------------------------------------- what is read and kept
def test_reading_stops(tmp_path):
    m = formats.movies_of(write_flim(tmp_path / "a.flim", photons(5, 1, most=20)))[0]
    parts = []
    with pytest.raises(InterruptedError):
        saved.load(m, progress=lambda part: parts.append(part) or len(parts) < 3)
    assert parts == pytest.approx([0.2, 0.4, 0.6])


def test_a_dye_is_kept_for_files_of_the_same_kind(tmp_path):
    view = saved.load(formats.movies_of(write_flim(tmp_path / "a.flim", photons(1, 2)))[0])
    kept = saved.keep([{"unit": "from a hand edit"}], view, 0, decay.Response(1.5, 0.1, "dye of 4 ns"))
    assert saved.kept_for(kept, view, 0).t0_ns == 1.5 and saved.kept_for(kept, view, 1) is None
    again = saved.keep(kept, view, 0, decay.Response(1.6, 0.1, "dye of 4 ns"))
    assert len(again) == len(kept) == 2 and saved.kept_for(again, view, 0).t0_ns == 1.6
    assert saved.kept_for(saved.keep(again, view, 0, None), view, 0) is None
    slower = saved.load(formats.movies_of(write_flim(tmp_path / "b.flim", photons(1, 2), more="State.Spc.spcData.resolution = [50, 50];"))[0])
    assert saved.kept_for(again, slower, 0) is None


def test_values_as_a_table(tmp_path):
    view = saved.load(formats.movies_of(write_flim(tmp_path / "a.flim", photons(3, 1, most=100)))[0], ROIS)
    response = decay.Response(T0, SIGMA)
    fits = {(0, "L"): decay.fit(view.decays[0, 1], view.clock, 1, start=response)}
    saved.save_table(tmp_path / "t.csv", view, [response], fits)
    rows = list(csv.DictReader(io.StringIO((tmp_path / "t.csv").read_text(encoding="utf-8"))))
    assert len(rows) == 3 * 4 and [r["time_s"] for r in rows[:4]] == ["all", "0.0000", "2.0000", "4.0000"]
    left = [r for r in rows if r["roi"] == "L"]
    assert all(float(r["lifetime_ns"]) == pytest.approx(LEFT, rel=0.1) for r in left) and float(left[0]["fit_ns"]) == pytest.approx(LEFT, rel=0.05)
    assert sum(int(r["photons"]) for r in left[1:]) == int(left[0]["photons"])


# ---------------------------------------------------------------------- recordings of pyRIS
def recorded(e, kind):
    """The images and photons of a recording with the simulated unit."""
    light(e)
    e.cfg["acquisition"]["type"] = kind
    if kind == "z":
        e.cfg["zseries"].update(start_um=150.0, stop_um=210.0, step_um=30.0, frames=20)
    [e.flim.calibrate(k, decay.Response(sim.T0_NS, sim.SIGMA_NS, "known")) for k in (0, 1)]
    e.start_recording()
    assert e.wait_idle(60)["problems"] == []
    until(e, lambda: e.flim.finished)
    return e.flim.finished["path"]


def test_a_recording_over_time(engine):  # noqa: F811
    path = recorded(engine, "time")
    rec = Recording.from_file(path)  # the images that belong to it
    assert rec.movies[0].format == ".bin" and str(rec.photons) == path
    folder = rec.movies[0].path.parent
    assert not [e for e in formats.found_in(folder, os.listdir(folder)) if "photons" in e["base"]]
    everything = offline.load(path)[0]  # the unit measures a little longer than images are saved
    whole, known = offline.load(path, only_saved=True)
    course = whole.info["course"]
    assert whole.scans == 100 < everything.scans and np.array_equal(course.photons, everything.info["course"].photons)
    assert course.across == saved.TIME and len(course.x) == 100 and np.allclose(np.diff(course.x), 1 / rec.fps, rtol=0.01) and known[0].source == "known"
    assert course.photons[:, 0, 0].sum() == whole.decays[0, 0].sum() and course.photons[5:, 0, 0].min() > 0
    taus = course.tau(0, 0, decay.Scale(whole.clock, known[0]))
    assert sim.BOUND_NS < np.nanmedian(taus) < sim.FREE_NS + 0.1
    for file in folder.glob("*.bin"):  # they are gone: the photons still make an image
        file.unlink()
    m = formats.movies_of(path)[0]
    assert m.n == 1 and "the first" in m.notes[0] and m.frame(0).sum() > 0.5 * whole.counts[0].sum()
    assert Recording.from_file(path).photons and [e["base"] for e in formats.found_in(folder, os.listdir(folder))] == [os.path.basename(path)]


def test_a_z_series(engine):  # noqa: F811
    path = recorded(engine, "z")
    rec = Recording.from_file(path)
    pieces = ptu.details_of(path)["segments"]
    layout = layout_of(rec.movies[0])
    assert [p[1] for p in pieces] == [20] * 3 and len(layout.z_um) == 3
    whole = offline.load(path, only_saved=True)[0]
    assert whole.scans == 60
    course = whole.info["course"]
    assert course.across == saved.DEPTH and [p[2] for p in pieces] == list(course.x)
    for k in range(3):
        one = offline.load(path, piece=k)[0]
        assert one.scans == pytest.approx(20, abs=0.6) and one.decays[0, 0].sum() == course.photons[k, 0, 0]
    with pytest.raises(ValueError, match="does not say where"):
        offline.load(path, piece=3)


# ---------------------------------------------------------------------- the window
@pytest.fixture
def page(tmp_path):
    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style
    from pyris.gui.playback_page import PlaybackPage
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    v = Viewer(kept=tmp_path / "viewer")
    w = PlaybackPage(v)
    w.show()
    w.until = lambda done: _wait(lambda: app.processEvents() or done())

    def lifetimes_of(path, regions=ROIS):
        w.open(path)
        w.until(lambda: w._rec is not None and str(w._rec.photons) == str(path))
        w.regions = list(regions)
        w._regions_changed()
        w.until(w.lifetimes_btn.isEnabled)
        w.lifetimes_btn.click()
        w.until(lambda: w.lifetimes_window.saved and settled(w.lifetimes_window))
        return w.lifetimes_window
    w.lifetimes_of = lifetimes_of
    yield w
    w.close()
    v.shutdown()
    app.processEvents()


def settled(f):
    return f._wanted == f._asked and f._job is None and f._left is False and f._choice() == f._wanted


def column(f, c):
    return [f.table.item(r, c).text() for r in range(f.table.rowCount())]


def test_the_window(page, tmp_path, monkeypatch):
    from PySide6 import QtWidgets
    f = page.lifetimes_of(write_flim(tmp_path / "a.flim", photons(5, 2)))
    assert f.isVisible() and f.detector.count() == 2 and column(f, 0) == ["Whole image", "L", "R"] and "from the photons of this file" in f.calibration.text()
    assert [float(x) for x in column(f, 3)[1:]] == pytest.approx([LEFT, RIGHT], rel=0.1) and f.picture.image.shape == (16, 16, 3)
    assert f.course_panel.isVisible() and len(f.course.xData) == 5
    f.which.setCurrentIndex(1)  # only the image on screen
    page._go(2)
    page.until(lambda: settled(f) and f.saved[0].scans == 1)
    assert not f.course_panel.isVisible() and f.saved[0].counts[0].sum() == page._rec.movies[0].frame(2).sum()
    f.which.setCurrentIndex(0)
    page.regions = page.regions[:1]
    page._regions_changed()
    page.until(lambda: settled(f) and column(f, 0) == ["Whole image", "L"])
    f.dye.setValue(2.0)
    f.dye_btn.click()
    page.until(lambda: settled(f) and "dye of 2 ns" in f.calibration.text())
    assert f.forget_btn.isEnabled() and len(page.engine.cfg["saved_lifetimes"]["calibration"]) == 1
    f.forget_btn.click()
    page.until(lambda: settled(f) and "from the photons" in f.calibration.text())
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *_: (str(tmp_path / "t.csv"), ""))
    page.until(f.csv_btn.isEnabled)
    f.csv_btn.click()
    assert (tmp_path / "t.csv").read_text(encoding="utf-8").count("\n") == 1 + 2 * 2 * 6
    page.open(write_flim(tmp_path / "b.flim", photons(1, 1)))
    page.until(lambda: page.lifetimes_window is None)  # it belongs to one recording


def test_a_recording_in_the_window(engine, page):  # noqa: F811
    path = recorded(engine, "z")
    drawn = Region("A", "rect", 40, 30, width=30, height=20)
    f = page.lifetimes_of(path, [drawn])
    movie = page._rec.movies[0]
    x, y = movie.sensor_region()[:2]
    place = Region("A", "rect", 40 + x, 30 + y, width=30, height=20)
    assert f.own and f.which.currentText() == "This depth" and f.saved[0].scans == pytest.approx(20, abs=0.6) and "(known)" in f.calibration.text() and not f.dye_btn.isEnabled()
    assert f.picture.image.shape == (movie.height, movie.width, 3) and not f.laser.isEnabled()
    assert np.array_equal(f.saved[0].decays, offline.load(path, [place], piece=0)[0].decays)
    page._go(45)  # in the third depth
    page.until(lambda: settled(f) and np.array_equal(f.saved[0].decays, offline.load(path, [place], piece=2)[0].decays))
    f.which.setCurrentIndex(0)
    page.until(lambda: settled(f) and f.saved[0].scans == 60 and len(f.course.xData) == 3)


def test_the_window_waits_while_something_is_recorded(page, tmp_path, monkeypatch):
    f = page.lifetimes_of(write_flim(tmp_path / "a.flim", photons(5, 1)))
    records = True
    monkeypatch.setattr(page.player, "gentle", lambda: records)
    view = f.saved[0]
    page.regions = page.regions[:1]
    page._regions_changed()
    end = time.monotonic() + 0.8
    page.until(lambda: time.monotonic() > end)
    assert f.saved[0] is view and f._job is None and "Waits" in f.status.text()
    records = False
    page.until(lambda: settled(f) and column(f, 0) == ["Whole image", "L"])


def test_the_window_asks_for_the_laser(page, tmp_path):
    text = "State.Spc.datainfo.syncRate = [0, 0];"
    f = page.lifetimes_of(write_flim(tmp_path / "a.flim", photons(1, 1), more=text))
    assert f.laser.isEnabled() and "does not say how often" in f.status.text() and not f.which.isEnabled()
    f.laser.setValue(76)
    page.until(lambda: settled(f) and f.saved[0].clock.period == pytest.approx(1e3 / 76))
    again = saved.response_of(f.saved[0].decays[0, 0], f.saved[0].clock)
    assert f.saved[1][0] == again and "76 MHz" in f.status.text()  # found anew for this laser


def test_another_recording_while_one_is_read(page, tmp_path, monkeypatch):
    slow, ended = saved.load, []

    def load(*a):
        time.sleep(0.5)
        try:
            return slow(*a)
        finally:
            ended.append(True)
    f = page.lifetimes_of(write_flim(tmp_path / "a.flim", photons(5, 1)))
    monkeypatch.setattr(saved, "load", load)
    page.regions = page.regions[:1]
    page._regions_changed()
    page.until(lambda: f._job is not None)
    page.open(write_flim(tmp_path / "b.flim", photons(1, 1)))
    page.until(lambda: page.lifetimes_window is None and ended)
    page.until(page.lifetimes_btn.isEnabled)


def test_other_files_have_no_button(page, tmp_path):
    tifffile.imwrite(tmp_path / "a.tif", np.zeros((3, 8, 8), np.uint16))
    page.open(tmp_path / "a.tif")
    page.until(lambda: page._rec is not None)
    assert not page.lifetimes_btn.isVisible()
