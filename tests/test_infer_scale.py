"""The size of a pixel and the focus from recordings, for a microscope that nobody has measured. All images are made up."""

import time

import numpy as np
import pytest
from scipy import ndimage

from pyris.engine.twophoton import infer
from pyris.engine.twophoton.binfile import BinWriter, write_ini
from pyris.engine.twophoton.scale_job import Finding, Moves, Series, find
from test_psf_guess import tissue


def test_the_width_of_a_focus_follows_from_its_length():
    long_, wide = infer.focus(0.6)
    assert infer.width_for(long_) == pytest.approx(wide, rel=1e-3) and 3.5 < long_ < 4.5 and 0.5 < wide < 0.65
    assert infer.width_for(0.1) == pytest.approx(infer.focus(infer.WATER)[1], rel=1e-3)


@pytest.fixture(scope="module")
def field():
    rng = np.random.default_rng(2)
    a = np.zeros((240, 400), np.float32)
    a[rng.integers(0, 240, 150), rng.integers(0, 400, 150)] = 1
    a = ndimage.gaussian_filter(a, 2)
    return a / a.max() * 300 + 100


NOISE = np.random.default_rng(5)


def cut(field, x=0, y=0, noise=0.0):
    a = ndimage.shift(field, (y, x), order=1)[60:180, 100:300]
    return a + NOISE.normal(0, noise, a.shape)


@pytest.mark.parametrize("x,y", [(40, 0), (0, -31), (22.4, 9.7)])
def test_how_far_an_image_has_moved(field, x, y):
    assert np.allclose(infer.shift_between(cut(field, noise=15), cut(field, x, y, 15)), (x, y), atol=0.5)
    dirt = 60.0 * (NOISE.random((120, 200)) > 0.995)  # on a detector or a mirror: it stays where it is
    assert np.allclose(infer.shift_between(cut(field, noise=15) + dirt, cut(field, x, y, 15) + dirt), (x, y), atol=0.5)


def test_another_place_is_not_taken_for_the_same(field):
    with pytest.raises(ValueError, match="same place"):
        infer.shift_between(cut(field, noise=15), cut(np.random.default_rng(1).permutation(field.ravel()).reshape(field.shape), noise=15))


def test_two_moves_of_the_stage_give_the_size():
    turn = np.radians(8)  # of the image against the stage
    along_x, along_y = ((20 * np.cos(turn) / 0.27, 20 * np.sin(turn) / 0.54), (-15 * np.sin(turn) / 0.27, 15 * np.cos(turn) / 0.54))
    scale = infer.from_moves(along_x, along_y, 20, 15)
    assert scale and np.allclose(scale.um_per_px, (0.27, 0.54), rtol=1e-6) and scale.how == "stage" and scale.error < 0.05
    one = infer.from_moves(along_x, None, 20, 0, shape_xy=(0.5, 1.0))
    assert np.allclose(one.um_per_px, (0.27, 0.54), rtol=1e-6)
    assert not infer.from_moves(along_x, None, 20, 0) and not infer.from_moves(along_x, along_x, 20, 20) and not infer.from_moves(None, None, 0, 0)


def test_what_to_record():
    series, stage = infer.Scale((0.3, 0.5), 0.2, (7.0, 0.8), "z series"), infer.Scale((0.3, 0.5), 0.02, how="stage")
    assert infer.advice(None) == ["stage", "series", "beads"] and infer.advice(series) == ["stage", "beads"] and infer.advice(stage, True) == ["series"]
    assert "0.3 µm wide and 0.5 µm high, right within about 20 %" in infer.words(series) and "7.0 µm long" in infer.words(series)
    assert infer.words(infer.Scale(why="No.")) == "No."


def recording(folder, name, frames, **says):
    folder.mkdir(exist_ok=True)
    w = BinWriter(folder / f"{name}.bin", frames[0].shape)
    for f in frames:
        w.write(np.round(f).astype(np.int16))
    w.close()
    write_ini(folder / f"{name}.ini", {"piezo.nbrlayers": 1, "pyris.flyback_lines": 0, **says})
    return folder / f"{name}.bin"


def until(done, *things):
    end = time.monotonic() + 100
    while not done():
        for one in things:
            one()
        assert time.monotonic() < end
        time.sleep(0.02)


def test_the_moves_are_measured_in_the_files_and_wait_for_a_recording(field, tmp_path):
    def frames(x, y):
        return [cut(field, x, y, 30) for _ in range(12)]
    before, x, y = (recording(tmp_path, name, frames(*move)) for name, move in (("1001", (0, 0)), ("1004", (40, 0)), ("1009", (0, 25))))
    records = [True]
    job = Finding(lambda: records[0])
    job.start(Moves(str(before), (str(x), 20.0), (str(y), 20.0)))
    assert job.state == "waits" and job._process is None
    records[0] = False
    until(lambda: job.state == "working", job.poll)
    records[0] = True
    job.poll()
    assert job.state == "waits" and job._process is None  # ended at once
    records[0] = False
    until(lambda: job.state == "idle", job.poll)
    assert not job.error and np.allclose(job.scale.um_per_px, (0.5, 0.8), rtol=0.02)
    job.start(Moves(str(before), (str(tmp_path / "gone.bin"), 20.0), None))
    until(lambda: job.state == "idle", job.poll)
    assert job.error and job.scale is None and job._folder is None


@pytest.fixture(scope="module")
def series(tmp_path_factory):
    """A z series that does not say the size of a pixel, as Iris writes it. (file, true size)"""
    length, width = infer.focus(0.5)
    images, size = tissue(1.0, processes=60, psf=(length, width), extent=(30, 80, 80))
    file = recording(tmp_path_factory.mktemp("series"), "1001", images, **{"FPGA.framesperzstep": 1, "FPGA.framesperlayer": 1, "FPGA.zstep": 1})
    return file, (size[2], size[1])


def test_a_z_series_alone_gives_an_estimate(series, tmp_path):
    from pyris.engine.playback import open_movie
    from pyris.engine.twophoton.zlayout import layout_of
    file, um = series
    layout = layout_of(open_movie(file))
    assert min(layout.um_per_px) == 0 and layout.step_um == 1
    parts = []
    scale = find(Series(str(file), "", layout), tmp_path, lambda done, of: parts.append(done / of))
    assert scale and np.allclose(scale.um_per_px, um, rtol=0.2) and scale.how == "z series" and scale.error > infer.OPTICS and "least sure" in infer.words(scale)
    assert parts == sorted(parts) and parts[-1] <= 1
    known = find(Series(str(file), "", layout, aspect=um[0] / um[1]), tmp_path)
    assert np.allclose(known.um_per_px, um, rtol=0.15) and known.um_per_px[0] / known.um_per_px[1] == pytest.approx(um[0] / um[1])
    assert known.error == infer.OPTICS and "taken for a square" in infer.words(known)
    few = infer.from_series(np.random.default_rng(0).normal(100, 5, (20, 60, 60)), 1.0)
    assert not few and "too few" in few.why and not infer.from_series(np.zeros((4, 60, 60)), 1.0) and not infer.from_series(np.zeros((20, 60, 60)), 0.0)


def test_the_window(series, field, tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6 import QtWidgets
    from labstyle import apply_style
    from pyris.engine.playback import open_movie
    from pyris.engine.twophoton.zlayout import layout_of
    from pyris.gui.twophoton import scale_window
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    movie, got = open_movie(series[0]), []
    w = scale_window.show(None, None, movie, 0, layout_of(movie), 0, lambda: False)
    try:
        assert "does not say" in w.known.text() and not w.use.isEnabled() and not w.compare.isEnabled() and w.step.value() == 1
        assert [k for k, b in w.advice.items() if b.isVisibleTo(w)] == ["stage", "series", "beads"]
        w.found.connect(lambda *um: got.append(um))
        for key, move in (("before", (0, 0)), ("x", (40, 0)), ("y", (0, 25))):
            file = recording(tmp_path, f"100{len(key)}{key}", [cut(field, *move)] * 3)
            monkeypatch.setattr(QtWidgets.QFileDialog, "getOpenFileName", lambda *_a, file=file: (str(file), ""))
            w._choose(w.files[key])
        with monkeypatch.context() as m:
            asked = []
            m.setattr(w.job, "start", asked.append)
            w.estimate.click()
            w.square.setChecked(False)
            w.estimate.click()
        assert [a.aspect for a in asked] == [movie.aspect, 0]
        w.compare.click()
        assert w.working.isVisible() and not w.estimate.isEnabled()
        until(lambda: w.job.state == "idle" and w.use.isEnabled(), app.processEvents)
        assert "It comes from how far the image moved" in w.status.text() and [k for k, b in w.advice.items() if b.isVisibleTo(w)] == ["series", "beads"]
        w.files["x"].setText("nowhere.bin")
        w.compare.click()
        until(lambda: w.job.error, app.processEvents)
        app.processEvents()
        w.use.click()
        assert np.allclose(got, [(0.5, 0.8)], rtol=0.02) and not w.isVisible()
    finally:
        w.close()
        w.deleteLater()


def test_each_zoom_has_its_own_size():
    from types import SimpleNamespace

    from pyris.engine.twophoton import zlayout

    def iris(along, across, width=750, height=400):
        return SimpleNamespace(info={"CRS.amplitude": str(along), "CRS.FrameGalvoAmp": str(across)}, width=width, height=height)
    settings, other = {}, SimpleNamespace(info={}, width=750, height=400)
    assert zlayout.um_for(settings, iris(3.5, 2.0)) == zlayout.um_for(settings, other) == (0.0, 0.0)
    zlayout.keep_um(settings, iris(3.5, 2.0), (0.27, 0.54))
    assert zlayout.um_for(settings, iris(3.5, 2.0)) == zlayout.um_for(settings, other) == (0.27, 0.54)
    assert np.allclose(zlayout.um_for(settings, iris(1.75, 1.0)), (0.135, 0.27))  # half the field: from the voltage
    assert np.allclose(zlayout.um_for(settings, iris(3.5, 2.0, 375, 400)), (0.54, 0.54))
    zlayout.keep_um(settings, iris(1.75, 1.0), (0.14, 0.28))  # found there, too: this counts, and the first stays
    assert zlayout.um_for(settings, iris(1.75, 1.0)) == (0.14, 0.28) and zlayout.um_for(settings, iris(3.5, 2.0)) == (0.27, 0.54)
    zlayout.keep_um(settings, iris(1.75, 1.0), (0.0, 0.0))
    assert len(settings["um_by_zoom"]) == 1
    before = zlayout.zoom_of(iris("no", 2.0))
    assert before is None
