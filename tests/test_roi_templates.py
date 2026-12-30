"""Templates of ROIs that a lab makes itself: from numbers (recipe.py, the window), or drawn as an SVG. And those that come with pyRIS."""

from dataclasses import replace

import numpy as np
import pytest
import yaml
from PySide6 import QtCore, QtWidgets

from pyris.engine import brainmap
from pyris.engine.config import REPO_ROOT
from pyris.engine.quests import recipe, svg, template
from pyris.engine.quests.recipe import Grid, Places, Recipe


def area(corners) -> float:
    c = np.asarray(corners) @ [1, 1j]
    return abs((c.conj() * np.roll(c, -1)).imag.sum() / 2)


def test_those_of_pyris():
    ready = recipe.ready()
    count = {p.name: len(template.read(p).names) for p in ready.values() if p.is_relative_to(REPO_ROOT)}
    assert count == {"14_regions.yaml": 14, "cortex_grid.yaml": 818, "eeg_electrodes.yaml": 30, "eeg_rings.yaml": 120, "round_window.yaml": 284}
    places = recipe.read(REPO_ROOT / recipe.FOLDER / "14_regions.yaml").places
    assert {n: (x, y) for n, x, y in places.at} == {p.name: (p.ml, p.ap) for p in brainmap.places_of(brainmap.FOURTEEN)}
    grid = template.read(REPO_ROOT / recipe.FOLDER / "cortex_grid.yaml")
    lam, bregma = (dict(grid.marks)[n] for n in ("Lambda", "Bregma"))
    assert (lam[1] - bregma[1]) * grid.mm / 2 == pytest.approx(4.2, abs=0.01)  # bregma is above, at its real distance


def test_grid():
    g = Grid(3, 2, 0.8, 0.2)
    cells = recipe.cells(g)
    assert list(cells) == [f"{c} row {r}" for r in (1, 2) for c in ("L1", "M", "R1")] and cells["R1 row 1"] == 1 - 0.5j
    assert recipe.partner("L1 row 2") == "R1 row 2" and recipe.partner("M row 1") == "M row 1"
    assert list(recipe.cells(Grid(2, 1, 0.8, 0.2))) == ["L1 row 1", "R1 row 1"]
    assert len(recipe.cells(Grid(0.4, 0.4, 0.1, 0))) == 16  # 0.4 / 0.1 is not quite 4 for a computer
    for shape in recipe.SHAPES:
        round_ = Recipe(grid=Grid(10, 6, 0.4, 0.1, shape, "round"))
        c = np.concatenate([c for _, c in recipe.rois(round_)])
        assert np.hypot(c[:, 0] / 5, c[:, 1] / 3).max() <= 1 + 1e-6 and len(recipe.rois(round_)) > 100
    with pytest.raises(ValueError, match="too many"):
        recipe.cells(Grid(1000, 1000, 0.1, 0))


def test_a_grid_keeps_its_form_when_its_rois_get_another_size():
    coarse = Grid(8, 8, 0.8, 0.2)
    coarse = replace(coarse, without=tuple(n for n, z in recipe.cells(coarse).items() if z.real > 2))
    fine = recipe.moved_to(coarse, Grid(8, 8, 0.4, 0.1))
    left = [z for n, z in recipe.cells(fine).items() if n not in fine.without]
    assert max(z.real for z in left) == pytest.approx(1.75) and len(left) == 16 * 12


def test_places():
    one = Recipe(places=Places((("E1", 1, 2),), 1.0, "square"))
    assert np.array(recipe.rois(one)[0][1]).mean(0).tolist() == [1, -2]  # upwards is up
    for shape, whole in (("square", 1.0), ("circle", np.pi / 4)):
        parts = recipe.rois(Recipe(places=Places((("E1", 0, 0),), 1.0, shape, 0.5, 4)))
        ring = recipe.rois(Recipe(places=Places((("E1", 0, 0),), 1.0, shape, 0.5)))
        assert [n for n, _ in parts] == [f"E1 part {k}" for k in (1, 2, 3, 4)] and [n for n, _ in ring] == ["E1"]
        assert sum(area(c) for _, c in parts) == pytest.approx(0.75 * whole, rel=0.02) == pytest.approx(area(ring[0][1]), rel=0.02)
        assert (np.mean(parts[0][1], 0) * [1, -1] > 0).all()  # clockwise from the top
    t = template.made(recipe.rois(Recipe(places=Places((("E1", 0, 0),), 1.0, inner=0.5))))
    y0, y1, inside = t.regions([50, 0, 60, 60, 0])[0].mask(121, 121, 0)
    image = np.zeros((121, 121), bool)
    image[y0:y1] = inside
    assert not image[60, 60] and image[60, 97] and not image[60, 115]  # the hole is a hole


def test_what_is_entered():
    assert recipe.places_in("E1, -1.5, 2\n\nE 2\t0,5\t1\nE3; 0,5; 1") == (("E1", -1.5, 2), ("E 2", 0.5, 1), ("E3", 0.5, 1))
    assert recipe.places_in(recipe.in_lines((("a", 0.25, -1),))) == (("a", 0.25, -1),)
    with pytest.raises(ValueError, match="Line 2"):
        recipe.places_in("E1, 1, 2\nE2, 1")


def test_file(tmp_path):
    r = recipe.checked(Recipe("Ours", "", Grid(without=("L1 row 1",)), Places((("no", 1, 2),), parts=2), (("Lambda", 0, -4),), "um"))
    recipe.write(tmp_path / "a.yaml", r)
    assert recipe.read(tmp_path / "a.yaml") == r
    t = template.read(tmp_path / "a.yaml")
    assert len(t.names) == 12 * 12 - 1 + 2 and t.marks[0][0] == "Lambda" and t.mm == pytest.approx(5.9e-3)
    for wrong in ({}, {"grid": {"width": -1}}, {"grid": {"wide": 1}}, {"grid": 3}, {"grid": {}, "more": 1}, {"grid": {"gap": "x"}}, {"places": {"at": [["a", 1]]}}, {"grid": {}, "unit": "km"},
                  {"places": {"at": [["a", 1, 1]], "size": 1, "inner": 1}}, {"places": {"at": [["a", 1, float("nan")]]}}, [1]):
        (tmp_path / "b.yaml").write_text(yaml.safe_dump(wrong))
        with pytest.raises(ValueError, match="b.yaml"):
            template.read(tmp_path / "b.yaml")


def test_real_size():
    t = template.made([("a", [(0, 0), (8, 0), (8, 4), (0, 4)])], 1.0)
    assert t.mm == 8 and template.from_bytes(template.to_bytes(t)) == t
    c = t.corners(t.start(400, 1000, 10))[0]
    assert np.ptp(c, 0).tolist() == [800, 400]  # 8 mm with 10 µm for a pixel
    assert np.ptp(t.corners(t.start(400, 1000))[0], 0).tolist() == [640, 320] and np.ptp(t.corners(t.start(400, 500))[0], 0).tolist() == [400, 200]  # not known: it fits


# ------------------------------------------------------------------ SVG
def drawn(inside: str, head: str = "") -> list:
    return svg.shapes(f'{head}<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" viewBox="0 0 100 100">{inside}</svg>'.encode())


def box(corners) -> list:
    c = np.asarray(corners)
    return [*c.min(0).round(3).tolist(), *c.max(0).round(3).tolist()]


def test_svg_shapes():
    got = drawn("""<rect width="100" height="100"/>
        <g transform="translate(10 10) rotate(90)"><rect id="V1" width="20" height="10"/></g>
        <path id="a_x0020_b" inkscape:label="S1 left" d="M10,60 C10 50 30 50 30 60 S 10 70 10 60"/>
        <polygon id="p" points="50,10 60,10 60,20"/><ellipse cx="50" cy="90" rx="6" ry="3"><title>M1</title></ellipse>
        <path d="M0 0L5 5"/><polyline points="1,1 2,2 3,1"/><rect id="off" display="none" width="5" height="5"/><defs><rect id="d" width="5" height="5"/></defs>
        <circle id="Bregma" cx="50" cy="50" r="1"/><circle id="point_ICV" cx="50" cy="70" r="2"/><text>words</text>""")
    assert [n for n, _ in got] == ["V1", "S1 left", "p", "M1", "Bregma", "ICV"]
    shapes = dict(got)
    assert box(shapes["V1"]) == [0, 10, 10, 30] and box(shapes["M1"]) == [44, 87, 56, 93]
    assert np.allclose(shapes["Bregma"], [(50, 50)]) and np.allclose(shapes["ICV"], [(50, 70)])


@pytest.mark.parametrize("d, there", [
    ("M10 10h20v10h-20z", [10, 10, 30, 20]), ("m10 10 20 0 0 10z", [10, 10, 30, 20]), ("M10 10H30V20L10 10", [10, 10, 30, 20]),
    ("M10 50a10 10 0 1 0 20 0a10 10 0 10-20 0z", [10, 40, 30, 60]),  # flags without spaces, as programs write them
    ("M0 0Q10 20 20 0T40 0Z", [0, -10, 40, 10]), ("M10-5.5.5 3 4 4z", [0.5, -5.5, 10, 4])])
def test_svg_paths(d, there):
    assert box(drawn(f'<path id="a" d="{d}"/>')[0][1]) == pytest.approx(there, abs=0.2)


def test_svg_with_a_hole():
    (_, ring), = drawn('<path id="a" d="M0 0H10V10H0z M2 2H8V8H2z"/>')
    assert area(ring) == pytest.approx(100 - 36)
    beside = drawn('<path id="a" d="M0 0H4V4H0z M6 6H8V8H6z"/>')
    assert template.made(beside).names == ("a", "a 2")


@pytest.mark.parametrize("inside, head, why", [
    ('<use href="#a"/>', "", "clones"), ('<path d="M1 x"/>', "", "damaged"), ('<path d="L1 1"/>', "", "damaged"), ('<rect width="50%" height="1"/>', "", "not a number"),
    ("", '<!DOCTYPE svg [<!ENTITY a "aaaa">]>', "plain SVG"), ("", '<!DOCTYPE svg [<!ENTITY a SYSTEM "file:///etc/hosts">]>', "plain SVG"), ("<g>" * 200, "", "too large"), ("<g>", "", "damaged")])
def test_svg_that_cannot_be_used(inside, head, why):
    with pytest.raises(svg.NotDrawn, match=why):
        drawn(inside, head)


def test_svg_as_a_file(tmp_path):
    (tmp_path / "a.svg").write_text('<svg><path d="M0 0L5 5"/></svg>')
    with pytest.raises(ValueError, match=r"a.svg: It has no ROIs with a closed outline"):
        template.read(tmp_path / "a.svg")


# ------------------------------------------------------------------ the window
@pytest.fixture
def maker():
    from pyris.gui.quests.template_maker import TemplateMaker
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    w = TemplateMaker()
    w.resize(1000, 760)
    w.show()
    QtWidgets.QApplication.processEvents()
    yield w
    w.close()
    w.deleteLater()


def test_window(maker, tmp_path, monkeypatch):
    m = maker
    assert m.state._label.text() == "144 ROIs"
    m.width_.setValue(3)
    m.height_.setValue(3)
    m._make()
    at = m.picture._to_screen().map(QtCore.QPointF(m.picture.cells["L3 row 1"].real, m.picture.cells["L3 row 1"].imag))
    from PySide6.QtTest import QTest
    QTest.mouseClick(m.picture, QtCore.Qt.MouseButton.LeftButton, pos=at.toPoint())
    assert set(m.recipe.grid.without) == {"L3 row 1", "R3 row 1"}  # both sides
    QTest.mouseClick(m.picture, QtCore.Qt.MouseButton.LeftButton, pos=at.toPoint())
    assert not m.recipe.grid.without
    m.both_sides.setChecked(False)
    QTest.mouseClick(m.picture, QtCore.Qt.MouseButton.LeftButton, pos=at.toPoint())
    assert m.recipe.grid.without == ("L3 row 1",)
    m.ways.setCurrentIndex(1)
    assert m.with_grid.isChecked()  # it has been worked on
    m.places.setPlainText("E1, 1")
    m._make()
    assert "Line 1" in m.state._label.text() and not m.save_btn.isEnabled()
    m.places.setPlainText("E1, 1, 5")
    m.p_parts.setValue(2)
    m.name.setText("Our grid")
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / "ours"), ""))
    m._save()
    assert m.saved == tmp_path / "ours.yaml" and len(template.read(m.saved).names) == 6 * 6 - 1 + 2


def test_window_begins_with_a_file(maker):
    for path in recipe.ready().values():
        if path.suffix == ".yaml":
            maker.open(path)
            assert maker.entered() == recipe.read(path)
    maker.open(REPO_ROOT / "roi_templates" / "missing.yaml")
    assert "missing.yaml" in maker.state._label.text()


def drag(w, *places, step=None):
    from PySide6.QtTest import QTest
    t = w._to_screen()
    at = [t.map(QtCore.QPointF(z.real, z.imag)).toPoint() for z in map(complex, places)]
    QTest.mousePress(w, QtCore.Qt.MouseButton.LeftButton, pos=at[0])
    for p in at[1:]:
        QTest.mouseMove(w, p)
    QTest.mouseRelease(w, QtCore.Qt.MouseButton.LeftButton, pos=at[-1])


def test_drawing_on_an_image(maker, tmp_path):
    m, rng = maker, np.random.default_rng(1)
    m.show_image(rng.random((300, 400), np.float32))
    assert m.ways.currentIndex() == 2 and not m.with_grid.isChecked() and m.light.isVisible()  # the grid was only there to begin with
    assert m.picture.of_image.width() == 10
    m.pixel.setValue(20)
    assert m.picture.of_image.width() == pytest.approx(8) and m.unit.currentData() == "mm"
    m.tools["square"].setChecked(True)
    drag(m.picture, -2 - 1j, 0, 1 + 1j)
    m.tools["free"].setChecked(True)
    drag(m.picture, *(2 + np.exp(2j * np.pi * np.arange(30) / 30)))
    m.tools["polygon"].setChecked(True)
    for z in (-3, -3 + 1j, -2 + 1j, -3):  # the last one closes it
        drag(m.picture, z)
    m.tools["mark"].setChecked(True)
    drag(m.picture, 1j)
    (_, square), (_, free), (_, poly) = m.recipe.drawn
    assert np.allclose(sorted(square), [(-2, -1), (-2, 1), (1, -1), (1, 1)], atol=0.03)
    assert area(free) == pytest.approx(np.pi, rel=0.05) and len(poly) == 3 and m.recipe.marks[0][0] == "Mark 1" and m.recipe.marks[0][2] == pytest.approx(-1, abs=0.03)
    m.pixel.setValue(40)  # all stays where it is on the image
    assert np.allclose(sorted(m.recipe.drawn[0][1]), [(-4, -2), (-4, 2), (2, -2), (2, 2)], atol=0.06) and m.recipe.marks[0][2] == pytest.approx(-2, abs=0.06)
    m.tools["change"].setChecked(True)
    drag(m.picture, 1.9 + 1.9j, 2.9 + 1.9j)  # inside of it, not at a corner
    assert max(x for x, _ in m.recipe.drawn[0][1]) == pytest.approx(3, abs=0.1)
    m._take_back()
    assert max(x for x, _ in m.recipe.drawn[0][1]) == pytest.approx(2, abs=0.06)
    m.list.item(0).setText("left V1")
    m.list.setCurrentRow(1)
    m._delete()
    assert [n for n, _ in m.recipe.drawn] == ["left V1", "ROI 3"]
    recipe.write(tmp_path / "a.yaml", m.entered())
    t = template.read(tmp_path / "a.yaml")
    assert t.names == ("left V1", "ROI 3") and t.mm == pytest.approx(8, abs=0.1) and (tmp_path / "a.yaml").stat().st_size < 1000  # no image in it


def test_reference(maker, tmp_path):
    from PySide6 import QtGui
    m = maker
    picture = QtGui.QImage(200, 100, QtGui.QImage.Format.Format_RGB32)
    picture.fill(QtGui.QColor(60, 90, 120))
    picture.save(str(tmp_path / "map.png"))
    from pyris.gui.quests import template_maker as tm
    m.show_image(np.random.default_rng(1).random((300, 300), np.float32))
    m.show_reference(tm._of_reference(tmp_path / "map.png"))
    p = m.picture
    assert p.placed[0] == pytest.approx(10 / 200) and p.tool == tm.REFERENCE
    drag(p, 0, 2 + 1j)
    assert p.placed[2:4] == pytest.approx([2, 1], abs=0.05)

    def wheel(modifier):
        at = QtCore.QPointF(50, 50)
        p.wheelEvent(QtGui.QWheelEvent(at, at, QtCore.QPoint(), QtCore.QPoint(0, 1200), QtCore.Qt.MouseButton.NoButton, modifier, QtCore.Qt.ScrollPhase.NoScrollPhase, False))
    before = abs(complex(*p.placed[:2]))
    wheel(QtCore.Qt.KeyboardModifier.NoModifier)
    assert abs(complex(*p.placed[:2])) == pytest.approx(before * 1.02 ** 10)
    wheel(QtCore.Qt.KeyboardModifier.ShiftModifier)
    assert np.degrees(np.angle(complex(*p.placed[:2]))) == pytest.approx(10)
    # each picture has its own contrast; a picture with colours keeps them
    light = m.reference_light
    assert light.isVisible() and p.reference.pixelColor(2, 2).getRgb() == (60, 90, 120, 255)
    at, before = p.placed.copy(), m.light.levels()
    light.auto.setChecked(False)
    light._set_levels(30, 150)
    assert p.reference.pixelColor(2, 2).getRgb() == (64, 128, 191, 255)
    assert (p.placed == at).all() and m.light.levels() == before
    m.ways.setCurrentIndex(0)
    assert not light.isVisible()
    m.ways.setCurrentIndex(2)
    m.see_reference.setValue(30)
    assert p.reference_seen == 0.3
    (tmp_path / "no.png").write_text("x")
    m.read(tmp_path / "no.png", tm._of_reference, m.show_reference)
    import time
    end = time.monotonic() + 10
    while m._reads is not None and time.monotonic() < end:
        QtWidgets.QApplication.processEvents()
        time.sleep(0.01)
    assert "no.png cannot be read" in m.state._label.text()


def test_a_warning_is_not_replaced_by_what_still_waits(maker, tmp_path, monkeypatch):
    from pyris.gui.quests import template_maker as tm
    m = maker

    class AtOnce:  # a thread that is done before the window looks at it, which happens now and then
        def __init__(self, target, **_):
            self.start = target
    monkeypatch.setattr(tm.threading, "Thread", AtOnce)
    (tmp_path / "no.png").write_text("x")
    m.with_grid.setChecked(False)
    assert m.timer.isActive()
    m.read(tmp_path / "no.png", tm._of_reference, m.show_reference)
    from PySide6.QtTest import QTest
    QTest.qWait(2 * tm.WAIT_MS)
    assert "no.png cannot be read" in m.state._label.text() and not m.save_btn.isEnabled()
