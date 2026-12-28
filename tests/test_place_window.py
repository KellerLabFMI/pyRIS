"""Auto ROIs of a widefield recording: a template on its mean image, by a network or by hand, and its ROIs in the data viewer."""

import time

import numpy as np
import pytest

from pyris.engine.playback import Region
from pyris.engine.quests import auto_rois, networks, own, placing, recipe, sources, template
from pyris.engine.widfile import WidWriter

GRID = recipe.Recipe("Grid", grid=recipe.Grid(4, 4, 0.4, 0.1), marks=(("Bregma", 0, 0),))
TRUE = np.array([60, 10, 110, 95, 0.0])  # on the image, as the network says it


def until(what, seconds=30):
    from PySide6 import QtWidgets
    end = time.monotonic() + seconds
    while not (got := what()):
        assert time.monotonic() < end
        QtWidgets.QApplication.processEvents()
        time.sleep(0.01)
    return got


@pytest.fixture
def lab(tmp_path, monkeypatch):
    """A lab with one quest, and a network for it."""
    shared = tmp_path / "shared"
    shared.mkdir()
    rois = template.made(recipe.rois(GRID))
    folder = own.folder_of(shared, "place-map")
    folder.mkdir(parents=True)
    (folder / own.ABOUT).write_text(own.as_text(own.Quest("place-map", "Mind the map", images=own.WIDEFIELD, template=template.to_bytes(rois))), encoding="utf-8")
    (folder / own.TEMPLATE).write_bytes(template.to_bytes(rois))
    (tmp_path / "n.onnx").write_bytes(b"network")
    networks.put(shared, "place-map", tmp_path / "n.onnx", {})
    monkeypatch.setattr(sources, "shared_folder", lambda: (shared, False))
    monkeypatch.setattr(networks, "COPIES", tmp_path / "copies")
    monkeypatch.setattr(auto_rois.find, "__defaults__", (auto_rois.find.__defaults__[0], tmp_path / "copies"))

    class Network:
        good = True

        def __init__(self, path, threads):
            assert path.read_bytes() == b"network"

        def __call__(self, image):
            assert image.dtype == np.uint8
            return placing.Found(TRUE, 0.02, self.good)
    monkeypatch.setattr(placing, "Network", Network)
    return shared, Network


@pytest.fixture
def opened(tmp_path):
    from PySide6 import QtWidgets
    from pyris.engine.viewer import Viewer
    from pyris.gui.viewer_window import ViewerWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    y, x = np.mgrid[:200, :240]
    w = WidWriter(tmp_path / "S1-T1_ch525.wid")
    for _ in range(3):
        w.write((1000 + 5 * x + 3 * y).astype(np.uint16))
    w.close()
    window = ViewerWindow("Anna", Viewer("Anna", tmp_path / "viewer"))
    window.show()
    page = window.playback
    page.open({"base": "S1-T1", "folder": str(tmp_path), "channels": {"ch525": str(tmp_path / "S1-T1_ch525.wid")}})
    until(lambda: page._rec is not None and page.place_btn.isVisible() and page.place_btn.isEnabled())
    yield page
    window.close()
    app.processEvents()


def ready(page):
    page.place_btn.click()
    w = page.place_window
    until(lambda: w._images and w._work is None and w._looks is None)
    return w


def test_place_in_pixels_of_the_recording():
    """The middle of a pixel of a binned image is not that of a pixel of the recording."""
    t = template.made(recipe.rois(GRID))
    lies = auto_rois.on_recording(TRUE, 4)
    for a, b in zip(auto_rois.regions(t, lies), t.regions(TRUE, 4)):
        assert np.allclose(a.corners, b.corners)


def test_the_network_places_it(lab, opened):
    page = opened
    page._add_region(Region("R1", "circle", 30, 30, radius=5))
    w = ready(page)
    assert w.choice.title == "Mind the map" and w.which.currentText() == "Mind the map" and "by the network" in w.status._label.text()
    assert not page.has_placed and not w.remove_btn.isEnabled()  # it is only a proposal
    w.use_btn.click()
    names = [r.name for r in page.regions]
    true = {r.name: r for r in w.rois.regions(TRUE)}
    assert names[0] == "R1" and len(names) == 1 + sum(bool(page._n_pixels(r)) for r in true.values())
    assert all(np.allclose(r.corners, true[r.name].corners) for r in page.regions[1:])
    w._arrow(1 + 0j)  # moved, used again: in place of those before
    w.use_btn.click()
    assert abs(len(page.regions) - len(names)) < 10 and page.regions[0].name == "R1"
    w.remove_btn.click()
    assert [r.name for r in page.regions] == ["R1"] and not w.remove_btn.isEnabled()


def test_not_sure_nothing_moves(lab, opened):
    lab[1].good = False
    w = ready(opened)
    assert "not sure" in w.status._label.text() and np.allclose(w.lies, w.choice.start((200, 240)))


def test_by_hand(monkeypatch, opened, tmp_path):
    from PySide6 import QtCore, QtWidgets
    monkeypatch.setattr(sources, "shared_folder", lambda: (None, False))
    w = ready(opened)
    assert not w.find_btn.isEnabled() and "no network" in w.find_btn.toolTip() and "Drag" in w.status._label.text()
    recipe.write(tmp_path / "own.yaml", GRID)
    monkeypatch.setattr(QtWidgets.QFileDialog, "getOpenFileName", staticmethod(lambda *a: (str(tmp_path / "own.yaml"), "")))
    w.file_btn.click()
    assert w.which.currentText() == "own.yaml" and len(w.rois.names) == len(recipe.cells(GRID.grid))
    at = w.lies
    w._drag(QtCore.QPointF(100, 100), QtCore.QPointF(110, 95), True)
    assert np.allclose(w.lies - at, [0, 0, 10, -5, 0])
    w.tools["Mirror"].click()
    w.tools["Turn left"].click()
    w.tools["Turn left"].click()
    # each ROI is where the picture shows it
    for name, corners in zip(w.rois.names, w.rois.shapes):
        shown = [w.outlines.mapToParent(QtCore.QPointF(x, y)) for x, y in corners]
        region = next(r for r in auto_rois.regions(w.rois, w.lies) if r.name == name)
        assert np.allclose(region.corners, [(p.x(), p.y()) for p in shown])
    middle = np.mean(w.rois.shapes[3], axis=0)
    assert w.outlines.name_at(QtCore.QPointF(*middle)) == w.rois.names[3]
    w.back_btn.click()
    w.back_btn.click()
    assert np.allclose(w.lies - at, [0, 0, 10, -5, 0])  # two small turns were one step
    (tmp_path / "bad.csv").write_text("x")
    monkeypatch.setattr(QtWidgets.QFileDialog, "getOpenFileName", staticmethod(lambda *a: (str(tmp_path / "bad.csv"), "")))
    w.file_btn.click()
    assert "bad.csv cannot be used" in w.status._label.text() and w.which.currentText() == "own.yaml"
    w.show_box.click()
    assert not w.outlines.isVisible()


def test_shared_folder_away_and_recording(monkeypatch, opened):
    def away():
        raise OSError("away")
    monkeypatch.setattr(sources, "shared_folder", away)
    w = ready(opened)
    assert "cannot be reached" in w.status._label.text() and w.use_btn.isEnabled()
    monkeypatch.setattr(w.player, "busy", lambda: True)
    w._look()
    assert w._looks is None
