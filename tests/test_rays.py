"""The ray diagram of the Optics page: the optics against what a textbook says, and the page with a mouse."""

import copy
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


# ---------------------------------------------------------------------------- the two examples
def test_widefield_example():
    e = rm.example()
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
    e = rm.example(two_photon=True)
    p = path_of(e, "Imaging laser")
    text = words(p)
    assert "fills 80 %" in text and "In focus" in text and "stays on the pupil" in text  # 4 mm, 4 times larger, on 2 x 12.5 x 0.8 mm
    assert f"Scans {2 * 12.5 * math.tan(math.radians(5)) / 4:.3g} mm" in text
    # in space: at both ends of the scan the beam goes through the middle of the pupil and comes to a point on the sample
    for part, points in p.fans((0, -1, 0)):
        end = points[-1]
        assert np.allclose(end, end[0], atol=2e-3)
        assert abs(end[0, 0]) == pytest.approx(abs(part) * 12.5 * math.tan(math.radians(5)) / 4, rel=0.02, abs=1e-4)
    assert "100 %" in words(path_of(e, "Sample"))
    e2 = rm.example(two_photon=True)
    for name in ("Imaging laser", "Scan mirror"):
        named(e2, name)["pos"][0] -= 60  # no longer in the focus of the scan lens
    assert "scan moves the beam" in words(path_of(e2, "Imaging laser"))


def test_known_objectives_and_focus():
    o = rm.new("objective", mag=20, na=1.0, tube=180)
    assert rm.focal_length(o) == 9  # its back aperture is 18 mm
    assert rm.radii(o)[0] == pytest.approx(9 + 25 / 20 / 2)
    wide, deep = rm.two_photon_focus(920, 1.0, 1.33)
    assert wide == pytest.approx(0.352, abs=0.005) and deep == pytest.approx(1.27, abs=0.03)  # Zipfel et al. 2003


# ---------------------------------------------------------------------------- filters, mirrors, apertures
def test_colour_decides_the_way():
    e = rm.example()
    named(e, "Dichroic")["edge"] = 450
    assert "Leaves after Dichroic" in words(path_of(e, "LED"))
    named(e, "LED")["nm"] = 600
    assert "Excitation filter stops 600 nm" in words(path_of(e, "LED"))


def test_iris_in_the_detection_lowers_the_na():
    e = rm.example()
    e.append(rm.new("iris", (0, 0, 60), UP, size=10))
    p = path_of(e, "Sample")
    assert p.opening == pytest.approx(0.25) and "limited by Iris" in words(p)
    edge = p.at_the_edge()  # 20 mm behind the pupil, seen from the edge 1.2 mm away, the opening is 1.2 mm off: other rays, as many
    assert edge == pytest.approx(1, abs=0.05)
    named(e, "Tube lens")["size"] = 12
    assert path_of(e, "Sample").at_the_edge() < 0.9


def test_an_element_off_the_axis_is_told():
    e = rm.example()
    named(e, "Tube lens")["pos"][0] = 3
    assert "Tube lens is 3 mm off the axis" in words(path_of(e, "Sample"))


def test_folds_out_of_the_plane():
    """From the table (x, y) up: a mirror at 45 degrees sends the light to the ceiling."""
    e = [rm.new("laser", (0, 0, 0), (0, 1, 0)), rm.new("mirror", (0, 100, 0), (0, -1, 1)), rm.new("camera", (0, 100, 80), DOWN)]
    p = rm.paths(e)[0]
    assert p.arrived and np.allclose(p.corners[-1], (0, 100, 80)) and p.length == pytest.approx(180)


def test_a_new_objective_stays_in_focus():
    e = rm.example()
    i = e.index(named(e, "Objective"))
    rm.edited(e, i, "mag", 20.0)
    assert e[i]["pos"] == [0, 0, 10] and "In focus" in words(path_of(e, "Sample"))
    named(e, "Sample")["pos"][2] = 1  # not in focus before: it stays where it is
    rm.edited(e, i, "mag", 10.0)
    assert e[i]["pos"] == [0, 0, 10]


def test_broken_files():
    e = rm.example()
    assert rm.read(copy.deepcopy(e)) == e
    bad = [*e, {"kind": "telescope"}, 5, {"kind": "lens", "pos": [1, 2], "dir": [1, 0, 0]}, {"kind": "lens", "pos": [0, 0, 0], "dir": [0, 0, 0]},
           {"kind": "lens", "pos": [0, 0, float("nan")], "dir": [1, 0, 0]}, {"kind": "iris", "pos": [0, 0, 0], "dir": [1, 0, 0], "size": 1e9}]
    got = rm.read(bad)
    assert got[:-1] == e and got[-1]["size"] == 100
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
    e = rm.example()
    i = e.index(named(e, "Emission filter"))
    got = rm.Latches(e, i).at((3, 0, 118), (0, 2), 5)
    assert np.allclose(got.pos, (0, 0, 118)) and "axis" in got.words
    assert np.allclose(np.abs(got.towards), (0, 0, 1))
    assert rm.Latches(e, i).at((9, 0, 118), (0, 2), 5) is None  # too far from it


def test_turns_with_the_axis_it_latches_onto():
    e = rm.example()
    i = e.index(named(e, "Emission filter"))
    got = rm.Latches(e, i).at((-60, 0, 73), (0, 2), 5)
    assert np.allclose(got.pos, (-60, 0, 75)) and np.allclose(np.abs(got.towards), (1, 0, 0))


def test_latches_onto_planes_and_foci():
    e = rm.example()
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
    e = rm.example()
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
    w.show_setup(None, rm.example())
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
    assert page.elements == rm.example() and page.kept[-1] is None  # nothing to keep: the example again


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
    w.nav.setCurrentRow(w.PAGES.index("Optics"))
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
