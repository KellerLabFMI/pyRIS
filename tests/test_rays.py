"""The ray diagram of the Optics page: the optics against what a textbook says, and the page with a mouse."""

import copy
import itertools
import math
import os
import time

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_acquire_layout import window  # noqa: F401  (a fixture)

from pyris.engine import rays as rm

RIGHT, LEFT, UP, DOWN = (1, 0, 0), (-1, 0, 0), (0, 0, 1), (0, 0, -1)


def path_of(elements, name):
    return next(p for p in rm.paths(elements) if p.source["name"] == name)


def words(path):
    return " | ".join(text for _, text in path.report())


def named(elements, name):
    return next(e for e in elements if e["name"] == name)


def example(two_photon=False):
    """A usual microscope, not one of the lab."""
    if two_photon:
        return [
            rm.new("laser", (-295, 0, 190), DOWN, "Imaging laser", nm=930, size=4),
            rm.new("scanner", (-295, 0, 130), (1, 0, 1)),
            rm.new("lens", (-255, 0, 130), RIGHT, "Scan lens", f=40, size=30),
            rm.new("lens", (-55, 0, 130), RIGHT, "Tube lens", f=160, size=40),
            rm.new("mirror", (0, 0, 130), (-1, 0, -1), size=50),
            rm.new("dichroic", (0, 0, 65), (1, 0, -1), "Primary dichroic", size=45, edge=700),
            rm.new("objective", (0, 0, 12.5), DOWN, mag=16, na=0.8),
            rm.new("sample", (0, 0, 0), UP, nm=525, size=0.6),
            rm.new("lens", (60, 0, 65), RIGHT, "Collection lens", f=30, size=30),
            rm.new("filter", (80, 0, 65), RIGHT, "Emission filter", size=30, low=500, high=550),
            rm.new("detector", (102.86, 0, 65), LEFT, "PMT", size=12)]
    return [
        rm.new("led", (-175, 0, 75), RIGHT, nm=470, size=2),
        rm.new("lens", (-155, 0, 75), RIGHT, "Collector", f=20, size=25),
        rm.new("iris", (-115, 0, 75), RIGHT, "Field iris", size=8),
        rm.new("filter", (-78, 0, 75), RIGHT, "Excitation filter", low=450, high=490),
        rm.new("lens", (-40, 0, 75), RIGHT, "Condenser lens", f=75, size=30),
        rm.new("dichroic", (0, 0, 75), (-1, 0, -1), size=40, edge=498),
        rm.new("objective", (0, 0, 20), DOWN, mag=10, na=0.5),
        rm.new("sample", (0, 0, 0), UP, nm=525, size=2.4),
        rm.new("filter", (0, 0, 110), UP, "Emission filter", size=36, low=500, high=550),
        rm.new("lens", (0, 0, 140), UP, "Tube lens", f=100, size=40),
        rm.new("camera", (0, 0, 240), DOWN, size=13.3)]


# ---------------------------------------------------------------------------- one lens
def one_lens(camera_at=300.0, f=100.0):
    """A sample 150 mm before a lens of 100 mm: its image is 300 mm behind it and twice as large."""
    return [rm.new("sample", (0, 0, 0), RIGHT, size=2), rm.new("lens", (150, 0, 0), RIGHT, f=f, size=30), rm.new("camera", (150 + camera_at, 0, 0), LEFT)]


def test_thin_lens_image_and_magnification():
    p = rm.paths(one_lens())[0]
    image = next(v for v in p.planes() if v.kind == "image")
    assert image.point[0] == pytest.approx(450) and image.mag == pytest.approx(2)
    assert p.opening == pytest.approx(15 / 150)  # the lens takes a cone of its own size
    assert "2×" in words(p) and "In focus" in words(p)
    # the rays in space meet where the matrices say, and the edge is inverted
    for part, points in p.fans((0, -1, 0)):
        ends = points[-1][points[-1][:, 0] > 200]  # some rays from the edge are drawn although they end at the mount of the lens
        assert len(ends) >= 5 and np.allclose(ends, ends[0], atol=1e-6) and ends[0, 0] == pytest.approx(450)
        assert ends[0] @ points[0, 0] <= 0


def test_a_camera_out_of_focus_is_told():
    text = words(rm.paths(one_lens(camera_at=290.0))[0])
    # cone of 0.1 at the sample is 0.05 at the image: 10 mm away the light is 1 mm wide, 0.5 mm at the sample
    assert "Camera is 10 mm too close" in text and "500 µm wide at the sample" in text
    assert "10 mm too far" in words(rm.paths(one_lens(camera_at=310.0))[0])


def test_concave_lens_gives_no_image():
    assert "No image" in words(rm.paths(one_lens(f=-100.0))[0])


@pytest.mark.parametrize("shape, towards, factor", [("bi", RIGHT, 5 / 3), ("plano", LEFT, 7 / 6), ("plano", RIGHT, 4.5)])
def test_spherical_aberration_of_a_parallel_beam(monkeypatch, shape, towards, factor):
    """The rays from the edge of the lens meet closer to it by this factor times h² / f: thin lens of index 1.5, Hecht, Optics, and Jenkins and White.
    A plano lens does best with its curved side to the parallel light."""
    monkeypatch.setattr(rm, "GLASS", 1.5)
    lens = rm.new("lens", (0, 0, 0), towards, f=100, size=20, shape=shape, surface="spherical")
    h = np.array([1.0, 2.0, 4.0])
    points = rm.trace([lens], [(-50, 0, v) for v in h], np.tile(RIGHT, (3, 1)), 500).points
    at, end = points[1], points[-1]
    meets = at[:, 0] - at[:, 2] * (end - at)[:, 0] / (end - at)[:, 2]
    assert (100 - meets) / (h ** 2 / 100) == pytest.approx(factor, rel=0.02)


def test_spherical_lenses_and_all_directions():
    """Tilted and seen from the other side it is the same lens, and close to the axis it is the ideal one."""
    for f in (80, -80):
        for shape in ("bi", "plano"):
            bent = []
            for light in (rm.unit((1, 0, 0)), rm.unit((0, 0, -1)), rm.unit((1, 2, 3))):
                side, _ = rm.across(light)
                lens = rm.new("lens", (0, 0, 0), light, f=f, size=30, shape=shape, surface="spherical")
                for h in (0.01, 8.0):
                    p = rm.trace([lens], [h * side - 40 * light], [light], 500).points[:, 0]
                    d = p[-1] - p[1]
                    bent.append((d @ side) / (d @ light) / h * f)
            assert bent[0::2] == pytest.approx([-1] * 3, rel=1e-3)
            assert bent[1::2] == pytest.approx([bent[1]] * 3, rel=1e-3) and abs(bent[1]) > 1.005


def test_spherical_aberration_in_words():
    e = example(two_photon=True)
    lens = named(e, "Scan lens")
    assert "In focus, about" in words(path_of(e, "Imaging laser"))
    lens["surface"] = "spherical"
    named(e, "Tube lens")["surface"] = "spherical"
    lens["f"], named(e, "Scan mirror")["pos"][0], named(e, "Imaging laser")["pos"][0], lens["pos"][0] = 10, -235, -235, -225
    named(e, "Imaging laser")["size"] = 1
    assert "spherical lenses make it" in words(path_of(e, "Imaging laser"))
    e = example()
    named(e, "Collector").update(surface="spherical", shape="plano")  # 20 mm focal length and 25 mm wide
    assert "Collector cannot be 25 mm wide" in words(path_of(e, "LED"))


# ---------------------------------------------------------------------------- the two examples
def test_widefield_example():
    e = example()
    p = path_of(e, "Sample")
    assert p.opening == pytest.approx(0.5) and e[p.limited_by]["name"] == "Objective"
    text = words(p)
    assert "5×" in text and "In focus" in text and "NA 0.50" in text  # 10x with a tube lens of 100 instead of 200 mm
    pupils = {tuple(v.point.round(1) + 0.0) for v in rm.planes(rm.paths(e)) if v.kind == "pupil"}
    assert pupils == {(0, 0, 40), (-175, 0, 75)}  # behind the objective, and the LED (Köhler)
    images = [v for v in rm.planes(rm.paths(e)) if v.kind == "image"]
    assert {tuple(v.point.round(1) + 0.0) for v in images} == {(0, 0, 240), (-115, 0, 75)}  # camera and field iris
    led = path_of(e, "LED")
    assert "Even light" in words(led) and "2.13 mm" in words(led)  # iris 8 mm, 75 and 20 mm


def test_two_photon_example():
    e = example(two_photon=True)
    p = path_of(e, "Imaging laser")
    text = words(p)
    assert "16 mm wide at the pupil and fills 80 %" in text and "In focus" in text and "stays on the pupil" in text  # 4 mm, 4 times larger, on 2 x 12.5 x 0.8 mm
    assert f"Scans {2 * 12.5 * math.tan(math.radians(5)) / 4:.3g} mm" in text
    # in space: at both ends of the scan the beam goes through the middle of the pupil and comes to a point on the sample
    for part, points in p.fans((0, -1, 0)):
        end = points[-1]
        assert np.allclose(end, end[0], atol=2e-3)
        assert abs(end[0, 0]) == pytest.approx(abs(part) * 12.5 * math.tan(math.radians(5)) / 4, rel=0.02, abs=1e-4)
    assert "100 %" in words(path_of(e, "Sample"))
    e2 = example(two_photon=True)
    for name in ("Imaging laser", "Scan mirror"):
        named(e2, name)["pos"][0] -= 10  # no longer in the focus of the scan lens
    assert "Scan mirror moves the beam" in words(path_of(e2, "Imaging laser"))


def with_scan_head():
    """The two-photon example with an XY head in place of its one scan mirror; the scan lens looks at the middle between both mirrors."""
    e = [v for v in example(two_photon=True) if v["name"] not in ("Imaging laser", "Scan mirror")]
    head = rm.scan_head(e, (-289, 0, 118))
    return [rm.new("laser", (-289, -80, 118), (0, 1, 0), "Imaging laser", nm=930, size=4), *head, *e]


def test_xy_scan_head():
    e = with_scan_head()
    p = path_of(e, "Imaging laser")
    text = words(p)
    one = 2 * 12.5 * math.tan(math.radians(5)) / 4
    assert p.length == pytest.approx(80 + 12 + 34 + 200 + 185) and "In focus" in text
    assert f"Scans {one:.3g} × {one:.3g} mm" in text  # across each other, not one behind the other
    # 6 mm in front of and behind the focus of the scan lens: 6 mm x tan 5 deg x 4 on the pupil
    assert f"Each galvo moves the beam by {6 * math.tan(math.radians(5)) * 4:.3g} mm" in text
    nearer = with_scan_head()
    for name in ("Imaging laser", "X galvo", "Y galvo"):
        named(nearer, name)["pos"][0] -= 6  # now the first one is not where it should be
    assert "X galvo moves the beam" in words(path_of(nearer, "Imaging laser"))
    a, b = (named(e, n) for n in ("X galvo", "Y galvo"))
    assert a["group"] == b["group"] and rm.read(copy.deepcopy(e)) == e
    more = rm.scan_head(e, (0, 0, 0))
    assert more[0]["group"] != a["group"] and more[0]["name"] == "X galvo 2"


@pytest.mark.parametrize("light", [RIGHT, LEFT, UP, DOWN, (0, 1, 0), (0, -1, 0), (1, 1, 0)])
def test_a_scan_head_takes_light_from_everywhere(light):
    head = rm.scan_head([], (0, 0, 0), light)
    p = rm.paths([rm.new("laser", -50 * rm.unit(light), light), *head])[0]
    assert [j for _, j, _ in p.stations] == [1, 2] and p.scanners == [1, 2]
    way = p.at(p.length)[1]
    assert abs(way @ rm.unit(light)) < 1e-6
    moved = [rm.trace(p.elements, p.source["pos"], p.source["dir"], 488, 1.0, only=j).points[-1, 0] - p.corners[-1] for j in (1, 2)]
    sideways = [m - (m @ way) * way for m in moved]
    assert min(np.linalg.norm(m) for m in sideways) > 5 and abs(sideways[0] @ sideways[1]) < 1e-3


def test_beam_expander_and_condenser():
    laser = rm.new("laser", (0, 0, 0), RIGHT, size=3)
    wide, narrow = (rm.beam_expander([], (50, 0, 0), RIGHT, condenses=c) for c in (False, True))
    for pair, times in ((wide, 3), (narrow, 1 / 3)):
        e = [laser, *copy.deepcopy(pair)]
        for f in (None, 25.0):  # as it is, and with a convex lens in place of the concave one
            if f:
                rm.edited(e, next(i for i, v in enumerate(e) if v.get("f", 0) < 0), "f", f)
                assert abs(e[2]["pos"][0] - e[1]["pos"][0]) == pytest.approx(100)
            points = rm.paths(e)[0].fans((0, -1, 0))[0][1]
            assert np.ptp(points[-1][:, 2]) == pytest.approx(3 * times) == pytest.approx(np.ptp(points[-2][:, 2]))  # parallel again


def test_an_assembly_turns_as_one():
    e = rm.beam_expander([], (50, 0, 0), RIGHT)
    rm.turn_to(e, 0, (10, 0, 0), UP)
    assert np.allclose(e[1]["pos"], (10, 0, 50)) and np.allclose(e[1]["dir"], UP)
    rm.move(e, 1, (0, 0, 0), (0, 1, 0), math.pi / 2)  # up becomes right
    assert np.allclose(e[0]["pos"], (-50, 0, 0), atol=1e-3) and np.allclose(e[0]["dir"], RIGHT, atol=1e-5)


def test_known_objectives_and_focus():
    o = rm.new("objective", mag=20, na=1.0, tube=180)
    assert rm.focal_length(o) == 9  # its back aperture is 18 mm
    assert rm.radii(o)[0] == pytest.approx(9 + 25 / 20 / 2)
    wide, deep = rm.two_photon_focus(920, 1.0, 1.33)
    assert wide == pytest.approx(0.352, abs=0.005) and deep == pytest.approx(1.27, abs=0.03)  # Zipfel et al. 2003


# ---------------------------------------------------------------------------- filters, mirrors, apertures
def test_colour_decides_the_way():
    e = example()
    named(e, "Dichroic")["edge"] = 450
    assert "Leaves after Dichroic" in words(path_of(e, "LED"))
    named(e, "LED")["nm"] = 600
    assert "Excitation filter stops 600 nm" in words(path_of(e, "LED"))


def test_iris_in_the_detection_lowers_the_na():
    e = example()
    e.append(rm.new("iris", (0, 0, 60), UP, size=10))
    p = path_of(e, "Sample")
    assert p.opening == pytest.approx(0.25) and "limited by Iris" in words(p)
    edge = p.at_the_edge()  # 20 mm behind the pupil, seen from the edge 1.2 mm away, the opening is 1.2 mm off: other rays, as many
    assert edge == pytest.approx(1, abs=0.05)
    named(e, "Tube lens")["size"] = 12
    assert path_of(e, "Sample").at_the_edge() < 0.9


def test_an_element_off_the_axis_is_told():
    e = example()
    named(e, "Tube lens")["pos"][0] = 3
    assert "Tube lens is 3 mm off the axis" in words(path_of(e, "Sample"))


def test_folds_out_of_the_plane():
    """From the table (x, y) up: a mirror at 45 degrees sends the light to the ceiling."""
    e = [rm.new("laser", (0, 0, 0), (0, 1, 0)), rm.new("mirror", (0, 100, 0), (0, -1, 1)), rm.new("camera", (0, 100, 80), DOWN)]
    p = rm.paths(e)[0]
    assert p.arrived and np.allclose(p.corners[-1], (0, 100, 80)) and p.length == pytest.approx(180)


def test_a_new_objective_stays_in_focus():
    e = example()
    i = e.index(named(e, "Objective"))
    rm.edited(e, i, "mag", 20.0)
    assert e[i]["pos"] == [0, 0, 10] and "In focus" in words(path_of(e, "Sample"))
    named(e, "Sample")["pos"][2] = 1  # not in focus before: it stays where it is
    rm.edited(e, i, "mag", 10.0)
    assert e[i]["pos"] == [0, 0, 10]


def test_broken_files():
    e = example()
    assert rm.read(copy.deepcopy(e)) == e
    bad = [*e, {"kind": "telescope"}, 5, {"kind": "lens", "pos": [1, 2], "dir": [1, 0, 0]}, {"kind": "lens", "pos": [0, 0, 0], "dir": [0, 0, 0]},
           {"kind": "lens", "pos": [0, 0, float("nan")], "dir": [1, 0, 0]}, {"kind": "iris", "pos": [0, 0, 0], "dir": [1, 0, 0], "size": 1e9}]
    got = rm.read(bad)
    assert got[:-1] == e and got[-1]["size"] == 100
    assert rm.read([{**rm.new("lens"), "shape": "round", "surface": 3}])[0] == rm.new("lens")
    assert rm.read("nonsense") == [] and rm.paths([]) == []


@pytest.mark.parametrize("seed", range(20))
def test_any_layout_can_be_drawn(seed):
    rng = np.random.default_rng(seed)
    e = [rm.new(str(k), rng.integers(-4, 5, 3) * 25, rng.integers(-1, 2, 3) + (0.0, 0.0, 1e-3)) for k in rng.choice(list(rm.KINDS), 12)]
    for p in rm.paths(e):
        assert p.report()
        for _, points in p.fans((0, 0, 1)):
            assert np.isfinite(points).all()
        assert all(np.isfinite(v.point).all() for v in p.planes())


# ---------------------------------------------------------------------------- latching
def test_latches_onto_the_axis():
    e = example()
    i = e.index(named(e, "Emission filter"))
    got = rm.Latches(e, i).at((3, 0, 118), (0, 2), 5)
    assert np.allclose(got.pos, (0, 0, 118)) and "axis" in got.words
    assert np.allclose(np.abs(got.towards), (0, 0, 1))
    assert rm.Latches(e, i).at((9, 0, 118), (0, 2), 5) is None  # too far from it


def test_turns_with_the_axis_it_latches_onto():
    e = example()
    i = e.index(named(e, "Emission filter"))
    got = rm.Latches(e, i).at((-60, 0, 73), (0, 2), 5)
    assert np.allclose(got.pos, (-60, 0, 75)) and np.allclose(np.abs(got.towards), (1, 0, 0))


def test_latches_onto_planes_and_foci():
    e = example()
    camera = rm.Latches(e, e.index(named(e, "Camera"))).at((2, 0, 237), (0, 2), 5)
    assert np.allclose(camera.pos, (0, 0, 240)) and np.allclose(camera.towards, DOWN)
    led = rm.Latches(e, e.index(named(e, "LED"))).at((-177, 0, 77), (0, 2), 5)
    assert np.allclose(led.pos, (-175, 0, 75)) and "focus of Collector" in led.words and np.allclose(led.towards, RIGHT)
    mirror = rm.Latches(e, e.index(named(e, "Dichroic"))).at((3, 0, 72), (0, 2), 5)
    assert np.allclose(mirror.pos, (0, 0, 75)) and mirror.towards is None  # where both axes meet; it keeps its angle


def test_latches_onto_the_grid_from_above():
    got = rm.Latches([rm.new("lens")], 0).at((48, 77, 12), (0, 1), 4)
    assert np.allclose(got.pos, (50, 75, 12)) and got.words == "on the grid"
    assert rm.Latches([rm.new("lens")], 0).at((40, 62, 12), (0, 1), 4) is None


def test_from_above_the_height_comes_from_the_axis():
    e = example()
    e.append(rm.new("lens", (0, 0, 0), RIGHT))
    got = rm.Latches(e, len(e) - 1).at((-60, 2, 0), (0, 1), 4)
    assert np.allclose(got.pos, (-60, 0, 75))


# ---------------------------------------------------------------------------- the page
@pytest.fixture
def page():
    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style
    from pyris.gui.ray_view import RayDiagram
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    w = RayDiagram()
    w.kept = []
    w.changed.connect(w.kept.append)
    w.resize(1300, 560)
    w.show_setup(None, example())
    w.show()

    def pump(s=0.05):
        end = time.time() + s
        while time.time() < end:
            app.processEvents()
            time.sleep(0.003)
    w.pump = pump
    pump()
    yield w
    w.close()


def mouse(page, *places):
    """Press at the first place, move over the others, let go at the last. Places in mm of the plot."""
    from PySide6 import QtCore, QtGui, QtWidgets
    view, box = page.plot, page.plot.getPlotItem().vb
    left, no, kind = QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.MouseButton.NoButton, QtCore.QEvent.Type

    def send(what, at, button, held):
        spot = QtCore.QPointF(view.mapFromScene(box.mapViewToScene(QtCore.QPointF(*at))))
        QtWidgets.QApplication.sendEvent(view.viewport(), QtGui.QMouseEvent(what, spot, view.viewport().mapToGlobal(spot), button, held,
                                                                            QtCore.Qt.KeyboardModifier.NoModifier))
        page.pump(0.06)
    send(kind.MouseMove, places[0], no, no)
    send(kind.MouseButtonPress, places[0], left, left)
    for at in places[1:]:
        send(kind.MouseMove, at, no, left)
    send(kind.MouseButtonRelease, places[-1], left, no)


def test_drag_latch_and_undo(page):
    camera = named(page.elements, "Camera")
    i = page.elements.index(camera)
    mouse(page, (0, 240), (30, 215), (60, 190))
    assert page.selected == i and page.elements[i]["pos"][0] == pytest.approx(60, abs=2)
    assert page.kept and named(page.kept[-1], "Camera") == page.elements[i]
    at = page.elements[i]["pos"]
    mouse(page, (at[0], at[2]), (30, 215), (2, 238))
    assert page.elements[i]["pos"] == [0, 0, 240]  # back on its axis, and in the image plane
    page.undo()
    assert page.elements[i]["pos"][0] == pytest.approx(60, abs=2)
    page.undo()
    assert page.elements == example() and page.kept[-1] is None  # nothing to keep: the example again


def test_place_from_above(page):
    page.view_box.setCurrentText("From above")
    page.pump()
    n = len(page.elements)
    page.place("mirror")
    mouse(page, (-99, 26))
    assert len(page.elements) == n + 1 and page.elements[-1]["kind"] == "mirror"
    assert page.elements[-1]["pos"][:2] == [-100, 25]  # latched to the grid of the table
    assert page.which.currentText() == "Mirror"
    page.place("lens")
    page._stop_placing()
    mouse(page, (-150, 26))
    assert len(page.elements) == n + 1


def test_scan_head_moves_as_one(page):
    page.view_box.setCurrentText("From above")
    page.pump()
    n = len(page.elements)
    page.place("head")
    mouse(page, (-99, 26))
    x, y = page.elements[-2:]
    assert len(page.elements) == n + 2 and x["pos"][:2] == [-100, 25] and page.which.currentText() == "X galvo"
    apart = np.array(y["pos"]) - x["pos"]
    page.which.setCurrentIndex(0)
    mouse(page, (-100, 25), (-80, 10), (-60, -20))
    x, y = page.elements[-2:]
    assert abs(x["pos"][0] + 60) < 3 and np.allclose(np.array(y["pos"]) - x["pos"], apart)
    page._delete()
    assert len(page.elements) == n
    page.undo()
    assert len(page.elements) == n + 2


def test_expander_in_the_beam(page):
    page.show_setup(None, example(two_photon=True))
    page.pump()
    page.place("expander")
    mouse(page, (-293, 183))  # beside the laser, which looks down
    first, second = page.elements[-2:]
    assert first["pos"][0] == second["pos"][0] == -295 and second["pos"][2] == pytest.approx(first["pos"][2] - 50)
    assert "48 mm wide at the pupil" in words(path_of(page.elements, "Imaging laser"))
    page.fields["angle"].setValue(0)
    page.pump()
    assert np.allclose(np.array(page.elements[-1]["pos"]) - page.elements[-2]["pos"], (50, 0, 0))


def test_laid_out_flat(page):
    """The first view: what lies in the depth is seen apart, light turns by 90 degrees, and an element is dragged at its own depth or along its axis."""
    assert page.view_box.currentText() == "Laid out flat"
    page.show_setup(with_scan_head(), example(two_photon=True))
    page.pump()
    look = page.view[3]
    laser, galvo = named(page.elements, "Imaging laser"), named(page.elements, "X galvo")
    assert np.linalg.norm(look @ laser["pos"] - look @ galvo["pos"]) > 40
    corners = path_of(page.elements, "Imaging laser").corners @ look.T
    legs = [rm.unit(b - a) for a, b in itertools.pairwise(corners[:4])]
    assert np.allclose(legs, [(1, 0), (0, 1), (1, 0)], atol=1e-6)
    assert {0, 1, 2} <= set(page.fields) and page.fields["angle"].value() == 0
    lens = named(page.elements, "Tube lens")
    lens["pos"][1] = 50.0
    page.refresh()
    page.pump()
    start = look @ lens["pos"]
    mouse(page, start, start + (-28, -30))
    lens = named(page.elements, "Tube lens")
    assert lens["pos"][1] == pytest.approx(50) and lens["pos"][2] == pytest.approx(100, abs=2)  # the grid
    start = look @ named(page.elements, "Imaging laser")["pos"]
    mouse(page, start, start + (30, 2))
    laser = named(page.elements, "Imaging laser")
    assert np.allclose(laser["pos"], (-289, -50, 118), atol=1) and laser["dir"] == [0, 1, 0]  # along its own beam


def test_light_follows_the_mouse(page):
    page.show_setup(None, example())
    page.pump()
    i = next(k for k, e in enumerate(page.elements) if e["kind"] == "led")
    before = [points.copy() for *_, points in page.drawing.fans]
    page.take(i)
    page.drag_to(page.view[3] @ page.elements[i]["pos"] + (3, 9))
    after = [points for *_, points in page.drawing.fans]
    assert any(a.shape != b.shape or not np.allclose(a, b) for a, b in zip(before, after))
    page.drop()


def test_fields(page):
    page.which.setCurrentIndex(page.which.findText("Objective"))
    page.fields["mag"].setValue(20)
    page.pump()
    o = named(page.elements, "Objective")
    assert o["mag"] == 20 and o["pos"] == [0, 0, 10]
    page.which.setCurrentIndex(page.which.findText("Dichroic"))
    page.fields["angle"].setValue(45)
    page.pump()
    assert np.allclose(named(page.elements, "Dichroic")["dir"], (math.sqrt(0.5), 0, math.sqrt(0.5)))


def test_shape_of_a_lens(page):
    page.which.setCurrentIndex(page.which.findText("Tube lens"))
    page.fields["shape"].setCurrentIndex(1)
    page.pump()
    page.fields["surface"].setCurrentIndex(1)
    page.pump()
    lens = named(page.elements, "Tube lens")
    assert (lens["shape"], lens["surface"]) == ("plano", "spherical") and page.kept[-1] == page.elements
    page.fields["f"].setValue(-50)
    page.pump()


def test_an_empty_page(page):
    while page.elements:
        page._delete()
    page.pump()
    page.view_box.setCurrentText("From above")
    page.pump()
    page.place("led")
    mouse(page, (50, 50))
    assert [e["name"] for e in page.elements] == ["LED"]


def test_kept_with_the_microscope(window):  # noqa: F811
    w = window
    w.show_page("Optics")
    tab = w.optics
    names = [tab.view_bar.tabText(i) for i in range(tab.view_bar.count())]
    assert names.index("Ray diagram") == names.index("Spectrum explorer") - 1
    tab.show_view(names.index("Ray diagram"))
    w.pump()
    assert "rays" not in tab.scope  # looking at it keeps nothing
    tab.rays.which.setCurrentIndex(tab.rays.which.findText("Tube lens"))
    tab.rays.fields["f"].setValue(200)
    w.pump()
    from pyris.engine.optics import load_optics, microscope
    assert named(microscope(load_optics(w.cfg))["rays"], "Tube lens")["f"] == 200
    first = tab.scope["name"]
    tab._copy_scope()  # a copy has a diagram of its own
    tab.rays._start_again()
    assert "rays" not in tab.scope
    tab.scope_box.setCurrentText(first)
    w.pump()
    assert named(tab.rays.elements, "Tube lens")["f"] == 200
    tab._element_clicked("led:0")
    assert tab.view_stack.currentWidget() is tab.explorer
