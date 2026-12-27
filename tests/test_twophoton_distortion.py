"""The image distortion of a MEMS mirror: finding the grid, the fit, the corrected images, and all of it with the simulated miniscope."""

import os
import time

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from scipy import ndimage  # noqa: E402
from test_twophoton_engine import details, light  # noqa: E402
from test_twophoton_mems import new_setup  # noqa: E402

from pyris.engine.playback import Region  # noqa: E402
from pyris.engine.twophoton.binfile import read_ini  # noqa: E402
from pyris.engine.twophoton.distortion import Distortion, Measured, bend, find_crossings, fit  # noqa: E402
from pyris.engine.twophoton.engine import TwoPhotonEngine  # noqa: E402

SPACING = 50.0


def slide(w=256, h=256, um=420.0, turn=3.0, noise=60.0, dark=True, line=6.0, tilt=5.0):
    """(image of the grid as the mirror shows it, µm of each pixel)"""
    yy, xx = np.mgrid[:h, :w] + 0.5
    uv = np.stack([2 * xx / w - 1, 2 * yy / h - 1], axis=-1)
    at = (bend(uv, tilt) if tilt else uv) * um / 2
    c, s = np.cos(np.deg2rad(turn)), np.sin(np.deg2rad(turn))
    g = at @ np.array([[c, -s], [s, c]]) + [13, 7]
    lines = np.exp(-((np.abs((g / SPACING + 0.5) % 1 - 0.5) * SPACING / (line / 2)) ** 4)).max(axis=-1)
    image = (1 - lines if dark else lines) * 400 * (1 - 0.25 * (uv ** 2).sum(axis=-1)) + 50
    return image + np.random.default_rng(0).normal(0, noise, image.shape), at


def off(correction, at, w, h):
    """How far places are off that are corrected, but for how the slide lies: µm of each."""
    xy = np.stack(np.meshgrid(np.arange(w)[::8], np.arange(h)[::8]), axis=-1).reshape(-1, 2)
    got, true = correction.um_at(xy + 0.5), at[xy[:, 1], xy[:, 0]]
    got, true = got - got.mean(axis=0), true - true.mean(axis=0)
    u, _, v = np.linalg.svd(got.T @ true)
    return np.linalg.norm(got @ (u @ v) - true, axis=1)


@pytest.mark.parametrize("how", [{}, {"turn": -14, "noise": 150}, {"w": 128, "h": 128, "line": 8}, {"w": 512, "h": 512, "turn": 25, "dark": False, "line": 4, "noise": 150},
                                 {"h": 128}, {"um": 300, "turn": 8, "line": 4}, {"turn": 40, "line": 5}, {"tilt": 0}])
def test_a_bent_grid_is_found_and_put_straight(how):
    image, at = slide(**how)
    h, w = image.shape
    points = find_crossings(image)
    assert len(points) > 0.75 * np.prod(np.ptp(at.reshape(-1, 2), axis=0)) / SPACING ** 2
    m, away, used = fit(points, SPACING, (w, h))
    miss = off(Distortion((w, h), 0, [m]).at(0), at, w, h)
    assert np.sqrt((miss ** 2).mean()) < 0.7 and np.percentile(miss, 95) < 1.5
    assert m.error_um < 0.8 and used.mean() > 0.95 and m.covers > 0.8
    assert m.before_um < 1 if how.get("tilt") == 0 else m.before_um > 5 * m.error_um


@pytest.mark.parametrize("k", range(6))
def test_no_grid_is_said(k):
    noise = np.random.default_rng(k).normal(0, 100, (256, 256))
    image = [noise, np.zeros((256, 256)), slide(tilt=0)[0][:, :60].repeat(4, axis=0)[:256, :60]][k] if k < 3 else ndimage.gaussian_filter(noise, 3 + 2 * (k - 3)) * 50
    with pytest.raises(RuntimeError, match="[Gg]rid"):
        find_crossings(image)


def test_a_wrong_crossing_is_left_out_unless_somebody_put_it_there():
    points = find_crossings(slide()[0])
    points[20]["x"] += 9
    m, away, used = fit(points, SPACING, (256, 256))
    assert not used[20] and used.sum() >= len(points) - 2 and away[20] > 8 and m.error_um < 0.8
    points[20]["hand"] = True
    m, _, used = fit(points, SPACING, (256, 256))
    assert used[20] and m.error_um > 0.8
    with pytest.raises(ValueError, match="at least"):
        fit(points[:8], SPACING, (256, 256))


def measured(focus=0.0, scale=1.0, **how):
    image, _ = slide(noise=20, um=420 * scale, **how)
    return fit(find_crossings(image), SPACING, image.shape[::-1], focus)[0]


def test_places_there_and_back_and_images():
    d = Distortion((256, 256), 0, [measured()])
    c = d.at(0)
    xy = np.random.default_rng(1).uniform(2, 254, (200, 2))
    assert np.allclose(c.to_raw(c.to_corrected(xy)), xy, atol=0.02)
    image, _ = slide(noise=0)
    out, place = c.image(image.astype(np.int16), (0, 0, 256, 256))
    assert out.dtype == np.int16 and place == (0, 0, 256, 256) and out.shape == (256, 256)
    assert out[0, 128] == 0 or out[-1, 128] == 0  # outside of what was scanned
    straight = Distortion((256, 256), 0, [fit(find_crossings(np.where(out == 0, np.median(out), out)), SPACING, (256, 256))[0]])
    assert straight.measured[0].before_um < 1.5  # with pixels of one size the grid is even now
    k = c._map((0, 0, 256, 256))
    assert c._map((0, 0, 256, 256))[0] is k[0]  # calculated once
    part, (x, y, w, h) = c.image(image[40:140, 60:200].astype(np.int16), (60, 40, 140, 100))
    assert part.shape == (h, w)
    both = ndimage.binary_erosion(part > 0, iterations=3)
    assert both.sum() > 8000 and np.abs(part[both] - out[y:y + h, x:x + w][both].astype(float)).max() < 3  # a part of the field is the same part
    m = measured()
    with_flyback = Distortion((256, 270), 14, [m]).at(0)  # the same measurement for images with lines of the flyback above
    assert np.allclose(with_flyback.to_corrected(xy + [0, 14]), c.to_corrected(xy) + [0, 14])
    assert np.allclose(d.sized((512, 512), 0).at(0).to_corrected(2 * xy), 2 * c.to_corrected(xy))


def test_regions_follow():
    c = Distortion((256, 256), 0, [measured()]).at(0)
    for r in (Region("a", "circle", 60, 70, radius=10), Region("b", "rect", 180, 90, width=20, height=30), Region.polygon("c", [(100, 100), (130, 100), (120, 140)], 1)):
        there = c.region(r)
        assert there.shape == "polygon" and there.name == r.name and there.layer == r.layer
        back = c.region(there, back=True)
        assert (back.x, back.y) == pytest.approx((r.x, r.y), abs=0.3)
        assert c.region(there, back=True).mask(256, 256, 0)[2].sum() == pytest.approx(r.mask(256, 256, 0)[2].sum(), rel=0.08)
    assert c.region(Region("far", "rect", 900, 900, width=5, height=5)) is None


def test_between_two_focuses_and_the_ini():
    d = Distortion((256, 256), 0, []).with_one(measured(100.0, 1.05)).with_one(measured(0.0, 0.95))
    assert [m.focus_um for m in d.measured] == [0, 100]
    width = [np.ptp(d.at(f).um_at([[0, 128], [256, 128]])[:, 0]) for f in (-50, 0, 50, 100, 200)]
    assert width[0] == width[1] and width[3] == width[4] and width[2] == pytest.approx((width[1] + width[3]) / 2, rel=1e-3) and width[3] > 1.08 * width[1]
    assert d.at(0).um == d.at(100).um  # nothing on the screen changes its size
    assert len(d.with_one(measured(100.4)).measured) == 2 and len(d.without(0).measured) == 1
    again = Distortion.from_dict(d.to_dict())
    xy = [[20, 30], [200, 210]]
    assert np.allclose(again.at(50).to_corrected(xy), d.at(50).to_corrected(xy))
    text = {k: " ".join(f"{x:.6g}" for x in v) if isinstance(v, list) else str(v) for k, v in d.block().items()}
    assert np.allclose(Distortion.from_block(text, (256, 256), 0).at(50).to_corrected(xy), d.at(50).to_corrected(xy), atol=0.01)
    assert Distortion.from_block({}, (256, 256), 0) is None
    with pytest.raises(ValueError, match="not complete"):
        Distortion.from_block({**text, "distortion_x_um": "1 2"}, (256, 256), 0)


# ------------------------------------------------------------------ with the simulated miniscope
def wait(e, until, seconds=20):
    end = time.monotonic() + seconds
    while not until():
        assert time.monotonic() < end
        e.poll()
        time.sleep(0.02)


def measure(e, frames=30):
    e.distortion.take(0, frames, SPACING)
    wait(e, lambda: not e.distortion.busy)
    assert e.distortion.error == ""


def test_measured_kept_and_used(tmp_path):
    e = TwoPhotonEngine(new_setup(tmp_path))
    g = e.distortion
    try:
        e.wait_ready()
        assert g.there and not g.usable
        with pytest.raises(RuntimeError, match="live view"):
            g.take(0, 10, SPACING)
        light(e)
        e.set_regions([Region("cell", "rect", 30, 40, width=8, height=8)])
        g.slide(True)
        e.start_live()
        wait(e, lambda: e.latest_frame(0) is not None)
        measure(e)
        assert g.now is not None, g.why
        assert g.now.error_um < 2 < g.now.before_um and g.focus == pytest.approx(e.position()["z_fine"])
        n = len(g.points)
        middle = min(range(n), key=lambda k: abs(g.points[k]["x"] - 64) + abs(g.points[k]["y"] - 64))
        gone = dict(g.points[middle])
        g.drop(middle, SPACING)
        g.add(gone["x"] + 0.2, gone["y"], SPACING)
        assert len(g.points) == n and (g.points[-1]["i"], g.points[-1]["j"]) == (gone["i"], gone["j"]) and g.points[-1]["hand"]
        with pytest.raises(RuntimeError, match="there already"):
            g.add(gone["x"], gone["y"], SPACING)
        g.put(n - 1, gone["x"] + 8, gone["y"], SPACING)
        assert g.away[-1] > 3
        g.find(SPACING)  # as it was
        assert len(g.points) == n
        image, d = g.preview()
        assert image.shape == g.image.shape and (d.um[0] > 0)
        assert not e.distortion.on
        g.keep()
        assert g.usable and g.file.name == "distortion_simulated.yaml" and g.file.exists()

        before = e.regions_now()[0]
        e.set_corrected(True)
        assert g.on and e.regions[0].shape == "polygon" and (e.regions[0].x, e.regions[0].y) != (30, 40)
        now = e.regions_now()[0]
        assert (now.x, now.y) == pytest.approx((before.x, before.y), abs=0.2)  # the same pixels of the raw images
        z = e.position()["z_fine"]
        e.go({"z_fine": z + 60 if z < 150 else z - 60})
        wait(e, lambda: abs(e.position()["z_fine"] - z) > 59 and not e.on_the_way)
        measure(e)
        g.keep()
        assert len(g.saved.measured) == 2 and g.on
        now = e.regions_now()[0]
        assert (now.x, now.y) == pytest.approx((before.x, before.y), abs=0.5)
        e.set_corrected(False)
        assert not g.on and (e.regions[0].x, e.regions[0].y) == pytest.approx((30, 40), abs=0.5)
        e.stop()
        e.wait_idle(20)
        g.slide(False)
        light(e)
        e.start_recording()
        assert e.wait_idle(40)["problems"] == []
        m = details(e)
        assert len(m["distortion"]["measured"]) == 2
        ini = read_ini(m["files"]["ch525"].replace(".bin", ".ini"))
        block = {k.removeprefix("pyris.scan."): v for k, v in ini.items() if k.startswith("pyris.scan.")}
        d = Distortion.from_block(block, (128, 128), 8)
        assert np.allclose(d.at(z).to_corrected([[20, 30]]), g.saved.at(z).to_corrected([[20, 30]]), atol=0.05)
        e.cfg["mems"]["fast_v"] = 2.2
        assert g.outdated and not g.usable and g.block() == {}
        e.cfg["mems"]["fast_v"] = 2.0
        path = e.cfg["_path"]
    finally:
        e.shutdown()
    (tmp_path / "again").mkdir()
    again = TwoPhotonEngine({**new_setup(tmp_path / "again"), "_path": path})
    try:
        again.wait_ready()
        assert again.distortion.usable and len(again.distortion.saved.measured) == 2
        again.distortion.delete(again.distortion.saved.measured[0].focus_um)
        assert len(again.distortion.saved.measured) == 1 and again.distortion.file.with_name(again.distortion.file.name + ".old").exists()
    finally:
        again.shutdown()


def test_numbers_of_a_lower_order_are_filled_up():
    assert Measured(0, 1, [0, 1, 0], [0, 0, 1]).coef(2).shape == (2, 6)
