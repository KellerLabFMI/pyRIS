"""Find focus (engine/twophoton/focusfinder.py): the piezo or the fine z motor goes to the best depth around the present one."""

import numpy as np
import pytest
from test_twophoton_engine import light, make, until

from pyris import rigs
from pyris.engine.config import load_config
from pyris.engine.twophoton.devices import WORLD
from pyris.engine.twophoton.engine import TwoPhotonEngine
from pyris.engine.twophoton.focusfinder import CLOSER, DETAIL, REFERENCE, SIGNAL, detail, judge, signal, winding
from pyris.engine.twophoton.scan import piezo_lines, waveforms_of

HOME_V, PER_V = 5.0, 10.0


def test_no_step_is_longer_than_two_depths():
    for n in (5, 6, 13, 21):
        for first in range(n):
            order = winding(n, first)
            assert sorted(order) == list(range(n)) and order[0] == first
            assert max(abs(a - b) for a, b in zip(order, order[1:] + order[:1])) <= 2


def test_noise_is_no_detail_and_blur_takes_it_away():
    from scipy.ndimage import gaussian_filter
    rng = np.random.default_rng(1)
    cells = np.zeros((200, 300))
    cells[rng.integers(5, 195, 60), rng.integers(5, 295, 60)] = 4000
    sharp, blurred = gaussian_filter(cells, 1.5), gaussian_filter(cells, 6)
    pair = [np.stack([[a + rng.normal(0, 20, a.shape)] for _ in range(2)]) for a in (sharp, blurred, 0 * cells)]
    assert detail(pair[0]) > 5 * detail(pair[1]) and detail(pair[2]) < 0.1 * detail(pair[0])
    # one photon without a pinhole: as much light at every depth, so only the detail tells
    assert signal(pair[0]) == pytest.approx(signal(pair[1]), rel=0.02)


def test_what_counts_as_a_best_depth():
    z, rng = np.linspace(-20, 20, 13), np.random.default_rng(2)
    peak = 10 + 5 * np.exp(-((z - 6) / 8) ** 2)
    best, error, clear, end = judge(z, peak + rng.normal(0, 0.1, 13), peak + rng.normal(0, 0.1, 13))
    assert best == pytest.approx(6, abs=1) and error < 1 and clear and not end
    assert sum(judge(z, *(10 + rng.normal(0, 0.1, (2, 13))))[2] for _ in range(200)) <= 2  # noise alone
    assert judge(z, z + 50, z + 50)[2:] == (True, "high") and judge(z, 50 - z, 50 - z)[2:] == (True, "low")
    assert not judge(z, [np.nan] * 13, [np.nan] * 13)[2]


@pytest.fixture
def start(tmp_path):
    engines = []

    def begin(moves="piezo", um_per_v=PER_V, change=None, **simulation):
        cfg = make(tmp_path, **simulation)
        cfg["acquisition"].update(roi=None, piezo_offset_v=HOME_V)
        cfg["focus_finder"].update(offered=True, moves=moves)
        cfg["piezo"]["um_per_v"] = um_per_v
        if change:
            change(cfg)
        e = TwoPhotonEngine(cfg)
        engines.append(e)
        e.wait_ready()
        until(e, lambda: e.position())
        light(e)
        return e
    yield begin
    for e in engines:
        e.shutdown()


def sought(e, kind, reach):
    e.focus_finder.find(kind, reach)
    until(e, lambda: not e.focus_finder.busy, 120)
    return e.focus_finder.result


def offset(e):
    return e.cfg["acquisition"]["piezo_offset_v"]


def saved_here(e):
    """The present place as the reference."""
    e.start_live()
    until(e, lambda: e.state == "live")
    e.place_image.take()
    until(e, lambda: not e.place_image.busy)
    images = e.place_image.images
    e.reference = {"images": images, "roi": e.job["scan"].shown, "name": "here"}
    from pathlib import Path
    e.finder.set_file(Path("here"), {"images": images, "roi": e.job["scan"].shown, "stage": {"position": e.position()}, "saved": "2026-12-28 05:00", "place": None})


def test_the_piezo_finds_the_plane_of_a_saved_image(start):
    e = start()
    saved_here(e)
    at = e.position()
    e.links["stage"].do(lambda d: d._move({"z_fine": at["z_fine"] - 9.0})).result(timeout=5)  # by hand: the saved plane is 9 µm deeper now
    until(e, lambda: abs(e.position()["z_fine"] - at["z_fine"] + 9) < 0.01)
    r = sought(e, REFERENCE, 20.0)
    assert not e.focus_finder.error and r.best is not None, (e.focus_finder.error, r)
    assert r.moved * PER_V == pytest.approx(9, abs=1) and offset(e) == r.best and r.in_words(r.moved).endswith("V")
    assert max(np.abs(r.left_px)) < 2
    assert e.state == "live" and e.job["scan"].layers == 1 and e.job["scan"].piezo_v == (r.best,)  # live view goes on there
    assert e.position()["z_fine"] == pytest.approx(at["z_fine"] - 9, abs=0.01)  # the stage did not move
    e.focus_finder.back()
    assert offset(e) == HOME_V


def test_the_motor_finds_it_too_and_goes_back(start, first_checks_done):
    e = start("stage")
    saved_here(e)
    at = e.position()["z_fine"]
    e.go({"z_fine": at - 7.0})
    until(e, lambda: abs(e.position()["z_fine"] - at + 7) < 0.01 and not e.on_the_way)
    r = sought(e, REFERENCE, 15.0)
    assert not e.focus_finder.error and r.best is not None, (e.focus_finder.error, r)
    assert e.position()["z_fine"] == pytest.approx(at, abs=1) and offset(e) == HOME_V and r.unit == "µm"
    e.focus_finder.back()
    until(e, lambda: not e.focus_finder.busy)
    assert e.position()["z_fine"] == pytest.approx(at - 7, abs=0.1)


@pytest.mark.parametrize("kind", [DETAIL, SIGNAL])
def test_best_depth_of_a_new_place(start, kind):
    """The simulated cells: the search ends where the score of its own table is highest, or says that this is at the end of the range."""
    e = start(change=lambda cfg: cfg["focus_finder"].update(frames=64))  # the cells are active: a few images are not enough to tell
    r = sought(e, kind, 30.0)
    assert not e.focus_finder.error and len(r.table) == 21 and e.state == "live"
    z, s = np.array(r.table).T
    if r.best is None:
        assert " end of the range" in r.words and offset(e) == HOME_V and s.argmax() in (0, len(s) - 1), r
    else:
        assert abs(r.best - z[s.argmax()]) <= 1.5 * (z[1] - z[0]) and offset(e) == r.best


def test_without_light_it_goes_back(start):
    e = start(um_per_v=None)
    e.set_power(0)
    r = sought(e, DETAIL, 0.5)
    assert r.best is None and "clearly better" in r.words and offset(e) == HOME_V and r.unit == "V"
    assert e.job["scan"].piezo_v == (HOME_V,)


def test_stop_brings_the_piezo_back(start):
    e = start()
    e.focus_finder.find(DETAIL, 20.0)
    until(e, lambda: e.job["scan"].layers > 1)
    e.focus_finder.cancel()  # the button of the panel: live view goes on
    until(e, lambda: not e.focus_finder.busy)
    assert e.focus_finder.error == "Stopped." and e.state == "live" and e.job["scan"].piezo_v == (HOME_V,) and offset(e) == HOME_V
    e.focus_finder.find(DETAIL, 20.0)
    until(e, lambda: e.job["scan"].layers > 1)
    assert e.job["scan"].piezo_offset_v == HOME_V  # there the driver leaves it when the scan ends
    with pytest.raises(RuntimeError, match="best depth"):
        e.go({"z_fine": 0.0})
    e.stop()  # everything
    until(e, lambda: e.state == "idle" and not e.focus_finder.busy)
    assert e.focus_finder.error == "Stopped." and offset(e) == HOME_V and e.world[WORLD.index("shutter")] == 0


def test_the_motor_stands_still_after_stop(start, first_checks_done):
    e = start("stage")
    e.focus_finder.find(DETAIL, 20.0)
    until(e, lambda: "2 of" in e.focus_finder.busy)
    e.focus_finder.cancel()
    until(e, lambda: not e.focus_finder.busy)
    assert e.focus_finder.error == "Stopped." and not e.on_the_way


def test_what_is_refused(start):
    e = start()
    f, a = e.focus_finder, e.cfg["acquisition"]
    for reach in (0, -5, 51, float("nan")):
        with pytest.raises(ValueError, match="at most ± 50 µm"):
            f.find(DETAIL, reach)
    with pytest.raises(RuntimeError, match="saved location"):
        f.find(REFERENCE, 10)
    a["layers"] = 3
    with pytest.raises(RuntimeError, match="Piezo layers to 1"):
        f.find(DETAIL, 10)
    a["layers"] = 1
    e.cfg["power"]["max_focus_nj"], e.cfg["piezo"]["um_per_v"] = 2.0, None
    with pytest.raises(RuntimeError, match="max_focus_nj"):
        f.find(DETAIL, 0.5)
    e.cfg["power"]["max_focus_nj"], e.cfg["piezo"]["um_per_v"] = None, PER_V
    a["roi"] = [200, 100, 128, 80]
    with pytest.raises(ValueError, match="lines"):
        f.find(DETAIL, 10)
    a.update(roi=None, duration_s=5.0)
    e.start_recording()
    with pytest.raises(RuntimeError, match="recording"):
        f.find(DETAIL, 10)
    assert not f.busy and e.state == "recording"
    e.stop()
    until(e, lambda: e.state == "idle")


def test_the_motor_needs_the_stage_and_its_first_checks(start):
    e = start("stage")
    if e.links["stage"].driver.first_use is not None and e.links["stage"].driver.first_use.most("um") is not None:
        with pytest.raises(ValueError, match="No search with the stage yet"):
            e.focus_finder.find(DETAIL, 20)
    e.links["stage"].driver.d["axes"]["z_fine"]["max"] = e.position()["z_fine"] + 5
    with pytest.raises(ValueError, match="allowed travel"):
        e.focus_finder.find(DETAIL, 20)
    e.lock_stage()
    with pytest.raises(RuntimeError):
        e.focus_finder.find(DETAIL, 20)


def test_the_voltages_stay_in_the_window_and_begin_where_the_piezo_is(start):
    e = start(change=lambda cfg: cfg["acquisition"].update(piezo_offset_v=0.5))
    f = e.focus_finder
    lo, hi = f.window(20.0)
    assert (lo, hi) == (0.0, 2.5)  # cut to piezo.limit_v below
    plan = f._plan(f._depths(lo, hi))
    v = piezo_lines(plan, e.cfg["piezo"])
    assert v.min() >= 0 and v.max() <= 2.5 and abs(plan.piezo_v[0] - 0.5) <= (hi - lo) / (plan.layers - 1)
    assert np.abs(np.diff(np.append(v, v[0]))).max() < 0.02 and set(waveforms_of(e.cfg, plan)) == {"galvo_y", "piezo"}
    assert CLOSER % 2


def test_no_setup_of_the_lab_has_it():
    for p in sorted(rigs.RIG_FOLDER.glob("*/rig.yaml")):
        cfg = load_config(p)
        assert not cfg.get("focus_finder", {}).get("offered"), p


def test_the_panel(tmp_path, start):
    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style
    from pyris.gui.twophoton.window import TwoPhotonWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    e = start()
    w = TwoPhotonWindow(e)
    w.show()

    def wait(done, seconds=90):
        import time
        end = time.monotonic() + seconds
        while not done():
            assert time.monotonic() < end, (e.log[-5:], w.problem_text())
            app.processEvents()
            time.sleep(0.005)
    try:
        p = w.focus_finder
        wait(lambda: e.state == "idle" and p.find.isEnabled())
        assert not p.back.isEnabled() and not p.stop.isEnabled() and "3.00 to 7.00 V" in p.status.text()
        p.range.setValue(30)
        assert e.cfg["focus_finder"]["range_um"] == 30
        p.find.click()
        wait(lambda: p.stop.isEnabled())
        wait(lambda: not p.find.isEnabled() and not w.scan_box.offset.isEnabled())
        wait(lambda: not e.focus_finder.busy)
        wait(lambda: p.find.isEnabled())
        assert e.state == "live" and w.scan_box.offset.value() == offset(e)
        r = e.focus_finder.result
        r.best = offset(e) if r.best is None else r.best
        run = e.job["run"]
        e.cfg["acquisition"]["piezo_offset_v"] = 5.5  # as after a search that has found something
        r.best = 5.5
        p.update_state()
        assert p.back.isEnabled() and "+5.0 µm, +0.50 V" in p.status.text()
        p.back.click()
        assert offset(e) == HOME_V and w.scan_box.offset.value() == HOME_V
        wait(lambda: e.state == "live" and e.job["scan"].piezo_v == (HOME_V,))
        assert e.job["run"] >= run and not e.focus_finder.busy
        e.stop()
        wait(lambda: e.state == "idle")
    finally:
        w.close()
