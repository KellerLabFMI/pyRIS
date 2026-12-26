"""Estimated spikes from calcium traces (engine/spikes.py), and how the data viewer shows them."""

import time

import numpy as np
import pytest
from scipy import ndimage, optimize, signal
from test_acquire_layout import window  # noqa: F401
from test_ephys_traces import shown

from pyris.engine.playback import Region
from pyris.engine.spikes import DECAYS_S, SETTINGS, estimate, jumps, lowest_rate
from pyris.engine.widfile import WidWriter

FPS = 20
AT = (100, 104, 260, 500, 740, 743, 746, 1000)  # frames with a spike


def calcium(at, n, fps, decay_s):
    s = np.zeros(n)
    np.add.at(s, list(at), 1.0)
    return signal.lfilter([1], [1, -np.exp(-1 / (fps * decay_s))], s), s


def test_it_is_the_best_fit_without_negative_jumps():
    rng = np.random.default_rng(1)
    for keep in (0.5, 0.9, 0.98):
        y = rng.normal(0, 1, 150) + 3 * (rng.random(150) < 0.1)
        k = np.arange(150)
        best = optimize.nnls(np.tril(keep ** np.maximum(0, k[:, None] - k)), y)[0]
        assert np.allclose(jumps(y, keep)[1:], best[1:], atol=1e-9)
    assert not jumps(np.zeros(10), 0.9).any() and not jumps(-np.ones(10), 0.9).any() and jumps(np.ones(1), 0.9).tolist() == [0]


def test_spikes_are_found_where_they_were():
    c, s = calcium(AT, 1200, FPS, 0.7)
    drift = 1 + 0.1 * np.sin(np.arange(1200) / 400)
    values = 500 * drift * (1 + 0.5 * c)
    out = estimate(values, FPS, 0.7)
    assert out.shape == (1200,) and (out >= 0).all()
    assert set(np.flatnonzero(out > 0.3)) == set(AT) and np.allclose(out[list(AT)], 0.5, rtol=0.2)
    assert out[s == 0].max() < 0.1
    values[[30, 101, 600]] = np.nan  # blank frames
    again = estimate(values, FPS, 0.7)
    assert np.isnan(again[[30, 101, 600]]).all() and np.isfinite(again).sum() == 1197 and set(np.flatnonzero(again > 0.3)) == set(AT)
    for nothing in (np.zeros(50), np.full(50, np.nan), np.zeros(0)):
        assert np.isnan(estimate(nothing, FPS, 0.7)).all()


def test_with_noise_it_is_closer_to_the_spikes_than_the_trace_is():
    """Also with a decay that is wrong by a factor of two, as published for recorded cells."""
    rng = np.random.default_rng(2)

    def like(a, b):
        return np.corrcoef(*(ndimage.gaussian_filter1d(x, 0.1 * 30) for x in (a, b)))[0, 1]
    got = []
    for _ in range(8):
        c, s = calcium(np.flatnonzero(rng.random(6000) < np.repeat(rng.gamma(0.3, 1.0, 200), 30) / 30), 6000, 30, 0.7)
        values = 800 * (1 + 0.15 * c + rng.normal(0, 0.07, 6000))
        got.append([like(values, s), *(like(estimate(values, 30, d), s) for d in (0.35, 0.7, 1.4))])
    trace, half, right, twice = np.mean(got, axis=0)
    assert right > 0.8 and min(half, twice) > trace + 0.2, (trace, half, right, twice)


# ------------------------------------------------------------------ the data viewer
def movie(folder, base="S1-T5", n=1200, fps=FPS):
    w = WidWriter(folder / f"{base}_ch525.wid")
    c, _ = calcium(AT, n, fps, 0.7)
    for k in range(n):
        a = np.full((48, 64), 4000, np.uint16)
        a[18:24, 8:14] = round(4000 * (1 + 0.5 * c[k]))
        w.write(a)
    w.close()
    (folder / f"{base}_ch525.wii").write_text(f"FrameRate = {fps}\n")


def test_the_data_viewer_shows_them(window, tmp_path):  # noqa: F811
    w, page, q = window, window.playback, window.playback.spikes
    movie(tmp_path)
    shown(w, page, lambda: page._frames)
    assert (0, "spikes") not in page.plots and not q.row.isVisible() and page._step > 1  # made when they are wanted, and nothing changes before
    page.regions[:] = [Region("R1", "rect", 10, 20, width=6, height=6), Region("R2", "rect", 45, 20, width=6, height=6)]
    page._regions_changed()
    page.show_kind.setCurrentText("Estimated spikes")

    def until(done):
        end = time.monotonic() + 20
        while not done():
            assert time.monotonic() < end, q.status.text()
            w.pump(0.1)
    until(lambda: q.status.text().startswith("Jumps of ΔF/F"))
    assert page._step == 1 and q.row.isVisible()  # every frame is used
    p = page.plots[0, "spikes"]
    assert p.isVisible() and not page.plots[0, "dff"].isVisible() and p.getPlotItem().getAxis("left").labelText == "ch525 estimated spikes"
    t, y = page.curves[0, 0, "spikes"].xData, page.curves[0, 0, "spikes"].yData
    assert set(np.round(t[y > 0.3] * FPS).astype(int)) == set(AT)
    assert page.curves[0, 1, "spikes"].yData.max() < 0.01  # a place without a cell
    assert np.allclose(p.getPlotItem().vb.viewRange()[0], page.plots[0, "dff"].getPlotItem().vb.viewRange()[0])
    # the decay of another indicator
    assert q.indicator.currentText() == "GCaMP6f" and q.decay.value() == SETTINGS["decay_s"]
    q.indicator.setCurrentText("GCaMP6s")
    q.indicator.activated.emit(q.indicator.currentIndex())
    assert q.decay.value() == DECAYS_S["GCaMP6s"] == w.cfg["display"]["spikes"]["decay_s"]
    until(lambda: not np.array_equal(page.curves[0, 0, "spikes"].yData, y))
    q.decay.setValue(0.9)
    assert q.indicator.currentText() == "Other"
    # too few frames
    page.keep.setCurrentIndex(page.keep.findData(100))
    until(lambda: "Downsample" in q.status.text())
    assert not len(page.curves[0, 0, "spikes"].xData if page.curves[0, 0, "spikes"].xData is not None else ())
    page.keep.setCurrentIndex(0)
    q.decay.setValue(0.05)
    until(lambda: q.status.text().startswith("A decay of 0.05 s needs 40 frames per second"))
    q.decay.setValue(0.7)
    page.show_kind.setCurrentText("ΔF/F and estimated spikes")
    until(lambda: q.status.text().startswith("Jumps of ΔF/F"))
    assert p.isVisible() and page.plots[0, "dff"].isVisible()
    page._delete_all()
    until(lambda: q.status.text().startswith("Draw an ROI"))
    page.show_kind.setCurrentText("ΔF/F")
    assert not q.row.isVisible() and not p.isVisible()


@pytest.mark.parametrize("decay", DECAYS_S.values())
def test_the_rate_that_is_needed(decay):
    assert 1 < lowest_rate(decay) <= 10
