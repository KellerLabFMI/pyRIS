"""The size of a pixel, from moves of the stage that the user makes (engine/twophoton/pixelsize.py, gui/twophoton/pixel_size.py)."""

import numpy as np
import pytest
import yaml
from test_twophoton_engine import light, make, until

from pyris.engine.twophoton.engine import TwoPhotonEngine
from pyris.engine.twophoton.pixelsize import ENTERED, MEASURED, SETUP, Shot, work_out
from pyris.engine.twophoton.zlayout import keep_for_zoom, um_for

TRUE = (0.5, 0.75)  # of the simulated tissue: scan.um_per_px


@pytest.fixture
def by_hand(tmp_path):
    """The stage is locked for pyRIS, as every setup starts: the user moves it."""
    cfg = make(tmp_path)
    cfg["stage"]["shared_line"] = True
    cfg["acquisition"]["roi"] = None
    e = TwoPhotonEngine(cfg)
    e.wait_ready()
    until(e, lambda: e.position())
    light(e)
    yield e
    e.shutdown()


def move(e, **at):
    e.links["stage"].do(lambda d: d._move(at)).result(timeout=5)
    until(e, lambda: all(abs(e.position()[a] - v) < 0.01 for a, v in at.items()))


def taken(e, do, *args):
    do(*args)
    until(e, lambda: not e.pixel_size.busy)
    return e.pixel_size.error


def test_measured_while_the_stage_is_locked(by_hand):
    e, p = by_hand, by_hand.pixel_size
    assert p.in_use() == ([0.5, 0.75], SETUP)
    assert not taken(e, p.begin, 40.0, 40.0, 6.0) and e.state == "live"
    assert p.wanted == "x" and p.moved() == {"x": 0, "y": 0, "z": 0}
    assert "40 µm are wanted" in taken(e, p.image) and p.wanted == "x"  # forgot to move it
    move(e, x=38.0, y=1.0)  # not quite as asked: what the stage says counts
    assert not taken(e, p.image) and p.wanted == "x back"
    assert "not back yet" in taken(e, p.image)
    move(e, x=1.0, y=0.0)
    assert not taken(e, p.image) and p.wanted == "y"
    move(e, y=-42.0)
    assert not taken(e, p.image) and p.result is None
    move(e, x=0.0, y=0.0)
    assert not taken(e, p.image) and p.wanted == "z"
    assert p.result.um_per_px == pytest.approx(TRUE, rel=0.02) and p.result.apart_um < 0.6 and p.result.good
    move(e, z_fine=144.0)
    assert not taken(e, p.image) and p.wanted == ""
    assert p.result.z_um == pytest.approx(6, abs=0.1) and max(np.abs(p.result.sideways)) < 0.15
    assert "sideways" not in e.map.calibration and p.sideways() == (*p.result.sideways, True)
    e.cfg["scan"]["um_per_px"] = [9.0, 9.0]  # from now on the measured one counts
    p.use()
    assert e.map.calibration["sideways"] == pytest.approx(p.result.sideways, abs=1e-4)
    assert p.used and p.in_use()[1] == MEASURED and e.finder.um_per_px() == pytest.approx(TRUE, rel=0.02)
    assert np.allclose(e.finder.px_per_um, -np.diag([2, 1 / 0.75]), atol=0.05) or np.allclose(e.finder.px_per_um, np.diag([2, 1 / 0.75]), atol=0.05)
    assert "um_by_zoom" not in str(e.cfg["stack3d"].get("um_by_zoom") or "") and not e.cfg["stack3d"]["um_by_zoom"]  # simulated: not for real files
    assert not any(m[1] == "ERROR" for m in e.log if "Size" not in m[2] and "size" not in m[2])


def test_without_a_position_the_distance_is_entered(by_hand, monkeypatch):
    """A real stage is not opened while it is locked."""
    e, p = by_hand, by_hand.pixel_size
    true = e.position
    monkeypatch.setattr(e, "position", lambda: {})
    monkeypatch.setattr(e, "stage_moves", None, raising=False)

    def go(**at):
        e.links["stage"].do(lambda d: d._move(at)).result(timeout=5)
        until(e, lambda: all(abs(true()[a] - v) < 0.01 for a, v in at.items()))
    assert not taken(e, p.begin, 40.0, 40.0) and p.moved() == {}
    with pytest.raises(ValueError, match="how far"):
        p.image()
    go(x=-40.0)
    assert not taken(e, p.image, 40.0)
    assert "not back at the start" in taken(e, p.image)
    go(x=0.0)
    assert not taken(e, p.image)
    go(y=40.0)
    assert not taken(e, p.image, 40.0)
    go(y=0.0)
    assert not taken(e, p.image) and p.wanted == ""
    assert p.result.um_per_px == pytest.approx(TRUE, rel=0.03) and p.result.px_per_um is None
    e.map.set_calibration([[2.0, 0.0], [0.0, 1.0]], 0.0)  # that of Find reference stays
    p.use()
    assert e.finder.um_per_px() == pytest.approx(TRUE, rel=0.03) and e.finder.px_per_um.tolist() == [[2, 0], [0, 1]]
    kept = yaml.safe_load(e.map.path.read_text(encoding="utf-8"))["calibration"]
    assert kept["um_per_px"] == pytest.approx(TRUE, rel=0.03)
    e.map.set_calibration([[2.0, 0.0], [0.0, 1.0]], 0.0)  # measured later: counts
    assert e.finder.um_per_px() == [0.5, 1.0]


def test_given_up_and_refused(by_hand):
    e, p = by_hand, by_hand.pixel_size
    with pytest.raises(RuntimeError, match="First press"):
        p.image()
    with pytest.raises(RuntimeError, match="Nothing was measured"):
        p.use()
    p.begin(40.0, 40.0)
    with pytest.raises(RuntimeError, match="wait, or press Stop"):
        e.finder.calibrate()
    p.give_up()
    until(e, lambda: not p.busy)
    assert not p.wanted and p.error == "Stopped." and p.result is None
    p.give_up()
    assert not p.error
    assert not taken(e, p.begin, 40.0, 40.0)
    e.layer = 1  # another picture than that of the start
    with pytest.raises(RuntimeError, match="Start again"):
        p.image()
    e.layer = 0


def test_pyris_moves_the_stage_itself(tmp_path):
    cfg = make(tmp_path)  # it has control
    cfg["acquisition"]["roi"] = None
    e = TwoPhotonEngine(cfg)
    p = e.pixel_size
    try:
        e.wait_ready()
        until(e, lambda: e.position())
        light(e)
        start, seen = e.position(), []

        def watch(done):
            until(e, lambda: seen.append(e.position()) or done())
        p.alone(40.0, 30.0, 6.0)
        assert not p.wanted
        with pytest.raises(RuntimeError):
            e.go({"x": 100.0})  # nobody else moves it meanwhile
        watch(lambda: not p.busy)
        assert not p.error and p.result.um_per_px == pytest.approx(TRUE, rel=0.02) and p.result.good and p.result.sideways is not None
        assert all(abs(e.position()[a] - v) < 0.2 for a, v in start.items())
        assert max(at["x"] for at in seen) > 39 and 29 < max(at["y"] for at in seen) < 31 and max(at["z_fine"] for at in seen) < start["z_fine"] + 0.2
        assert all(at["z_coarse"] == start["z_coarse"] and at["rotation"] == start["rotation"] for at in seen)
        p.use()
        assert e.finder.um_per_px() == pytest.approx(TRUE, rel=0.02)

        p.alone(40.0, 40.0)  # Stop: it stands where it is
        until(e, lambda: e.position()["x"] > start["x"] + 5)
        p.cancel()
        until(e, lambda: not p.busy)
        assert p.error == "Stopped." and p.result is None
        e.leave_stage()
        until(e, lambda: e.stage_released)
        with pytest.raises(RuntimeError, match="Take control"):
            p.alone(40.0, 40.0)
        e.lock_stage()
        with pytest.raises(RuntimeError, match="physical controller"):
            p.alone(40.0, 40.0)
    finally:
        e.shutdown()


def shots(m, drift=(0.0, 0.0), read=True, z=None):
    """What would be seen with this matrix, if the image also drifts by so many pixels from one image to the next."""
    at = [(0, 0), (50, 0), (0, 0), (0, 40), (0, 0)] + ([(0, 0)] if z else [])
    out = []
    for i, d in enumerate(at):
        px = m @ np.array(d, float) + np.array(drift) * i + (np.array(z) if i == 5 else 0)
        out.append(Shot(None, {"x": 7.0 + d[0], "y": float(d[1]), "z_fine": 10.0 * (i == 5), "rotation": 3.0} if read else {}, max(d) or 10.0, px))
    return out


def test_an_even_drift_does_not_count():
    turn = np.deg2rad(30)  # the image is turned against the stage
    m = np.diag([1 / 0.3, 1 / 0.6]) @ [[np.cos(turn), -np.sin(turn)], [np.sin(turn), np.cos(turn)]]
    r = work_out(shots(m, drift=(0.5, 0.0)))
    assert r.um_per_px == pytest.approx((0.3, 0.6), rel=1e-4) and r.rotation == 3 and r.apart_um == pytest.approx(0.6)
    r = work_out(shots(m, z=(4.0, 0.0)))
    assert np.hypot(*r.sideways) == pytest.approx(4 * 0.3 / 10) and r.z_um == 10
    straight = np.diag([1 / 0.3, 1 / 0.6])
    assert work_out(shots(straight, read=False)).um_per_px == pytest.approx((0.3, 0.6), rel=1e-4)
    assert not work_out(shots(m, drift=(8.0, 0.0))).good
    with pytest.raises(RuntimeError, match="same direction"):
        work_out(shots(np.array([[2.0, 2.0], [1.0, 1.01]])))


def test_files_of_iris_at_the_same_zoom_get_it():
    from types import SimpleNamespace
    s = {}
    keep_for_zoom(s, (4.5, 3.5, 750, 400), (0.5, 1.0))

    def movie(along, across):
        return SimpleNamespace(info={"CRS.amplitude": str(along), "CRS.FrameGalvoAmp": str(across)}, width=750, height=400)
    assert um_for(s, movie(4.5, 3.5)) == (0.5, 1.0)
    assert um_for(s, movie(2.25, 1.75)) == pytest.approx((0.25, 0.5))


def test_who_knows_the_size_enters_it(by_hand):
    e, p = by_hand, by_hand.pixel_size
    e.map.set_calibration([[2.0, 0.0], [0.0, 1.0]], 0.0)
    assert p.in_use() == ([0.5, 1.0], MEASURED)
    with pytest.raises(ValueError, match="width and the height"):
        p.enter(0.3, 0.0)
    p.enter(0.27, 0.506)
    assert p.in_use() == ([0.27, 0.506], ENTERED) and e.finder.px_per_um.tolist() == [[2, 0], [0, 1]]
    kept = yaml.safe_load(e.map.path.read_text(encoding="utf-8"))["calibration"]
    assert kept["um_per_px"] == [0.27, 0.506] and "size_entered" in kept
    e.map.set_sideways((0.13, 0.0))
    e.map.set_pixel_size((0.3, 0.6))
    assert p.in_use() == ([0.3, 0.6], MEASURED)
    e.map.set_calibration([[2.0, 0.0], [0.0, 1.0]], 0.0)
    assert p.sideways() == (0.13, 0.0, True)  # stays until it is measured again
    assert not taken(e, p.begin, 40.0, 40.0)
    with pytest.raises(RuntimeError, match="being measured"):
        p.enter(0.27, 0.506)


def test_the_part_of_the_stage_panel(by_hand, monkeypatch):
    from PySide6 import QtWidgets

    from pyris.gui.twophoton.pixel_size import PixelSizePart
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    e, p, told = by_hand, by_hand.pixel_size, []
    w = PixelSizePart(e, told.append)
    try:
        w.show()
        w.caret.click()
        w.update_state()
        assert (w.title.text(), w.source.text()) == ("Size of a pixel: x 0.500, y 0.750 µm", "estimate")
        assert [b.value() for b in w.size.values()] == [0.5, 0.75] and w.save.isEnabled()
        w.size["x"].setValue(0.27)
        w.update_state()
        assert w.size["x"].value() == 0.27  # what is typed stays
        w.save.click()
        assert (w.title.text(), w.source.text()) == ("Size of a pixel: x 0.270, y 0.750 µm", "entered") and not w.save.isEnabled() and not told
        assert not w.aside.isVisible()
        e.map.set_sideways((0.13, -0.02))
        w.update_state()
        assert w.aside.isVisible() and w.aside.text() == "Sideways shift: x +1.3, y -0.2 µm per 10 µm deeper"
        assert not w.status.isVisible() and w.fields.isVisible() and not w.use.isVisible() and not w.end.isVisible()
        assert not w.alone.isEnabled() and "physical controller" in w.alone.toolTip() and w.go.isEnabled()
        w.x.setValue(40)
        w.y.setValue(30)
        w.z.setValue(0)

        def press():
            w.go.click()
            assert w.status.busy() and not w.go.isEnabled()
            until(e, lambda: not p.busy)
            w.update_state()
            app.processEvents()
        press()
        assert "40 µm along x" in w.status.text() and "Move 1 of 4" in w.status.text() and w.go.text() == "Take image" and w.end.isVisible() and not w.known.isVisible()
        for at in ({"x": 40.0}, {"x": 0.0}, {"y": 30.0}, {"y": 0.0}):
            move(e, **at)
            w.update_state()
            assert f"{next(iter(at))} {next(iter(at.values())):+.1f}" in w.moved.text() and not w.far_field.isVisible()
            press()
        assert "A pixel is 0.5" in w.status.text() and w.use.isVisible() and w.use.isEnabled() and w.fields.isVisible() and not told
        w.use.click()
        assert "In use" in w.status.text() and not w.use.isEnabled() and "x 0.5" in w.title.text() and w.source.text() == "measured"
        assert w.size["x"].value() == pytest.approx(0.5, rel=0.03)
        w.go.click()
        until(e, lambda: not p.busy)
        monkeypatch.setattr(e, "position", lambda: {})
        w.update_state()
        assert w.far_field.isVisible() and w.far.value() == 40 and "no position" in w.more.text()
        w.end.click()
        assert w.known.isVisible() and not w.status.isVisible() and not p.wanted
    finally:
        w.close()
        w.deleteLater()
