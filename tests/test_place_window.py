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
    rois = template.made(recipe.rois(GRID), 1.0)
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


@pytest.fixture
def areas(private_settings):
    """A made-up map: two areas beside the midline, 2.5 mm wide each and 5 mm long, another one over the midline in front of them, and one that nobody has named."""
    folder, lines = private_settings / "pyris" / "brain-map", np.ones((528, 456))
    folder.mkdir(parents=True)
    lines[100:301, [128, 228, 328]] = 0
    lines[[100, 300], 128:329] = 0
    lines[60:101, [128, 328]] = 0
    lines[60, 128:329] = 0
    lines[100:301, 368] = 0
    lines[[100, 300], 328:369] = 0
    np.savetxt(folder / "cortex_outlines.csv", lines, fmt="%d", delimiter=",")
    (folder / "regions_grid.csv").write_text("name,ml_mm,ap_mm,size_mm,shape\nBack R1 +1,1,3,0.3,square\nBack L1 +1,-1,3,0.3,square\nBack L1 +2,-1,4,0.3,square\nFront L1 +1,-1,7.3,0.3,square\n"
                                             "Other L1 +1,-1,5,0.3,square\n", encoding="utf-8")
    return folder


def test_areas_of_the_cortex(areas):
    from pyris.engine.brainmap import named_areas
    a = named_areas()
    assert a.name_at([-2, 2, 0.5, -0.5, 3, 9, -1], [3, 3, 7, 7, 3, 3, 5]) == ["Back L", "Back R", "Front R", "Front L", "", "", "Other L"]
    choice = auto_rois.ready()[-1]
    t = choice.rois()
    assert choice.title == auto_rois.AREAS and t.names == ("Back L", "Back R", "Front L", "Front R") and t.mm == pytest.approx(6, abs=0.05)
    left = np.array(t.shapes[0])
    assert np.ptp(left, 0) * t.mm / 2 == pytest.approx((2.5, 5), abs=0.06) and (left[:, 0] < 0.02).all()
    grid = template.made(recipe.rois(GRID), 1.0)
    named = template.with_areas(grid)
    assert named.shapes == grid.shapes and any(n.startswith("Back R, ") for n in named.names) and all(n.endswith(m) for n, m in zip(named.names, grid.names))


@pytest.mark.parametrize("mirrored", (0, 1))
def test_another_template_goes_to_the_same_place(mirrored):
    ready = {c.title: c.rois() for c in auto_rois.ready()}
    grid, window = (next(t for title, t in ready.items() if word in title) for word in ("818", "window"))
    lies = np.array([60, 25, 110, 95, mirrored])
    for title, t in ready.items():
        there = template.carried(lies, grid, t)
        if t is window:  # nobody knows where it is on the brain
            assert there is None
            continue
        a, b = (template.on_image(complex(*dict(x.marks)["Bregma"]), at) for x, at in ((grid, lies), (t, there)))
        assert abs(a - b) < 1e-3 and np.hypot(*there[:2]) / t.mm == pytest.approx(np.hypot(60, 25) / grid.mm) and there[4] == mirrored


def test_names_of_areas_and_the_next_template(areas, lab, opened):
    page = opened
    w = ready(page)
    assert w.areas_box.isVisible() and w.areas_box.isEnabled() and any(n.startswith("Back ") for n in w.named.names)
    at = template.on_image(complex(*w.rois.marks[0][1]), w.lies)
    w.which.setCurrentIndex(w.which.findText(auto_rois.AREAS))
    w._chosen_by_hand()
    assert "same place" in w.status._label.text() and not w.areas_box.isEnabled()
    assert abs(template.on_image(complex(*dict(w.rois.marks)["Bregma"]), w.lies) - at) < 1e-3
    w.which.setCurrentIndex(w.which.findText("Mind the map"))
    w._chosen_by_hand()
    assert np.allclose(w.lies, TRUE + auto_rois.CORNER) and w._work is None  # the network is not asked again
    w.areas_box.click()
    assert w.named.names == w.rois.names
    w.areas_box.click()
    w.use_btn.click()
    assert any(r.name.startswith("Back ") for r in page.regions)


def test_without_a_map(lab, opened):
    w = ready(opened)
    assert not w.areas_box.isVisible() and w.named is w.rois and auto_rois.AREAS not in [c.title for c in auto_rois.ready()]


def test_not_sure_nothing_moves(lab, opened):
    lab[1].good = False
    w = ready(opened)
    assert "not sure" in w.status._label.text() and np.allclose(w.lies, w.choice.start((200, 240)))


def test_the_network_that_comes_with_pyris(monkeypatch, lab, opened):
    """The ready-made grid is placed without a quest. A quest with the same ROIs uses it too, until there is a network of its own."""
    shared = lab[0]
    file = networks.MODELS / "widefield" / "cortex_grid.onnx"
    file.parent.mkdir()
    file.write_bytes(b"network")
    grid = template.read(recipe.REPO_ROOT / recipe.FOLDER / "cortex_grid.yaml")
    own.write(shared, own.Quest("place-same", "The same grid", images=own.WIDEFIELD, template=template.to_bytes(grid)), new=True)
    same = next(c for c in auto_rois.of_lab(shared) if c.quest.game == "place-same")
    assert same.trained and same.network == file and auto_rois.find(np.zeros((200, 240)), same, shared).good
    other = next(c for c in auto_rois.of_lab(shared) if c.quest.game == "place-map")
    assert other.trained and other.network is None
    monkeypatch.setattr(sources, "shared_folder", lambda: (None, False))
    w = ready(opened)
    assert "818" in w.choice.title and [c.trained for c in w._choices()].count(True) == 1
    assert "Placed by the network" in w.status._label.text() and np.allclose(w.lies, TRUE + auto_rois.CORNER)


@pytest.mark.parametrize("trained", (True, False))
def test_electrodes_come_first(monkeypatch, lab, opened, trained):
    from pyris.engine.quests import electrodes
    if not trained:
        monkeypatch.setattr(sources, "shared_folder", lambda: (None, False))
    monkeypatch.setattr(electrodes, "find", lambda image, at, stop, step: electrodes.Place(20 + 1j, 120 + 90j, 30, 0.01))
    w = ready(opened)
    assert w.choice.file == electrodes.PROBE and "on the electrodes" in w.status._label.text() and "Left and right" in w.status._label.text()  # the ROIs made for them, also if the lab has a network
    assert np.allclose(w.lies, electrodes.on(np.zeros((9, 9)), w.rois))
    first = 0 if trained else [c.title for c in w._choices()].index(next(c.title for c in auto_rois.ready() if "818" in c.title))
    w.which.setCurrentIndex(first)
    w._chosen_by_hand()
    until(lambda: w._work is None)
    assert w.choice is w._choices()[first]  # it stays what was chosen
    if trained:  # the probe often lies beside the midline
        assert "less exact under electrodes" in w.status._label.text() and np.allclose(w.lies, TRUE + auto_rois.CORNER)
    else:
        assert "proposal, by the electrodes" in w.status._label.text() and np.allclose(w.lies, electrodes.on(np.zeros((9, 9)), w.rois))
    monkeypatch.setattr(electrodes, "find", lambda *a: None)  # as if they were not seen
    w.find_btn.click()
    until(lambda: w._work is None)
    assert ("Placed by the network" if trained else "No electrodes are seen") in w.status._label.text()


def test_the_next_recording_has_no_electrodes(monkeypatch, lab, opened):
    from pyris.engine.quests import electrodes
    monkeypatch.setattr(electrodes, "find", lambda image, at, stop, step: electrodes.Place(20 + 1j, 120 + 90j, 30, 0.01))
    w = ready(opened)
    assert w.choice.file == electrodes.PROBE
    monkeypatch.setattr(electrodes, "find", lambda *a: None)
    w.close()
    opened.open(opened._rec.entry)
    until(lambda: opened._rec is not None and opened.place_btn.isEnabled())
    w = ready(opened)
    assert "Placed by the network" in w.status._label.text()
    assert w.choice.trained


def test_by_hand(monkeypatch, opened, tmp_path):
    from PySide6 import QtCore, QtWidgets
    monkeypatch.setattr(sources, "shared_folder", lambda: (None, False))
    w = ready(opened)
    assert w.find_btn.isEnabled() and "no network" in w.find_btn.toolTip() and "Drag" in w.status._label.text()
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


# ------------------------------------------------------------------ the same animal on another day
def test_the_same_animal_again(monkeypatch):
    from test_coregister import SIZE, brain, move
    from pyris.engine import coregister
    from pyris.engine.quests import placed_before as before
    grid, other = (template.made(recipe.rois(r), 1.0) for r in (GRID, recipe.Recipe("Other", grid=recipe.Grid(2, 2, 0.4, 0.1), marks=(("Lambda", 0.3, -1),))))
    plain = template.made(recipe.rois(GRID))  # its size is not known, so it has no place on the brain
    lies, day = np.array([70, 12, 170, 190, 1.0]), move(4, 1.02, 9, -7)
    before.keep("rig", "M1", "S1-T1", brain(), "Grid", grid, lies)
    assert before.of("rig", "M2", "Grid", grid) == before.of("rig2", "M1", "Grid", grid) == before.of("rig", "", "Grid", grid) == []
    (found,) = before.of("rig", "M1", "Grid", grid)
    now = found.on(brain(day), "Grid", grid)
    z = np.array([1 + 1j, -1 + 1j, -1 - 1j])
    assert np.abs(template.on_image(z, now) - coregister.moved(template.on_image(z, lies), day)).max() < 2.5
    real = coregister.find
    for like, ahead, good, there in ((0.5, 0.15, True, False), (0.6, 0.15, True, True), (0.5, 0.3, True, True), (0.6, 0.3, False, False)):  # two animals can look alike by chance
        monkeypatch.setattr(coregister, "find", lambda *a: coregister.Found(day, like, ahead, good))
        assert (found.on(brain(day), "Grid", grid) is not None) == there
    monkeypatch.setattr(coregister, "find", real)
    # another template at the same place of the brain, and none that has no place there
    there = before.of("rig", "M1", "Other", other)[0].on(brain(day), "Other", other)
    assert np.allclose(there, template.carried(now, grid, other), atol=1e-3)
    assert before.of("rig", "M1", "Plain", plain) == []
    assert found.on(brain(seed=5), "Grid", grid) is None and found.on(np.zeros((SIZE, SIZE)), "Grid", grid) is None
    # a large image is kept smaller; the oldest go; a damaged file is as none
    before.keep("rig", "M3", "S1-T5", np.kron(brain(), np.ones((4, 4))), "Plain", plain, lies * (4, 4, 4, 4, 1))
    (large,) = before.of("rig", "M3", "Plain", plain)
    assert max(large.image.shape) <= 1024 and np.allclose(large.on(np.kron(brain(day), np.ones((4, 4))), "Plain", plain) / (4, 4, 4, 4, 1), now, atol=1.5)
    before.keep("rig", "", "S1-T9", brain(), "Grid", grid, lies)  # without a name: neither kept nor compared
    assert not list(before.FOLDER.glob("*S1-T9*")) and before.of("rig", "", "Grid", grid) == []
    for k in range(2, 7):
        before.keep("rig", "M1", f"S1-T{k}", brain(), "Grid", grid, lies)
        time.sleep(0.02)
    assert [b.base for b in before.of("rig", "M1", "Grid", grid)] == ["S1-T6", "S1-T5", "S1-T4"]
    next(before.FOLDER.glob("*S1-T6.npz")).write_bytes(b"x")
    assert [b.base for b in before.of("rig", "M1", "Grid", grid)] == ["S1-T5", "S1-T4"]


def test_the_window_puts_it_there_again(monkeypatch, opened):
    from pyris.engine import coregister
    from pyris.engine.quests import placed_before as before
    monkeypatch.setattr(sources, "shared_folder", lambda: (None, False))
    shift = np.array([1, 0, 6, -4, 0.0])
    monkeypatch.setattr(coregister, "find", lambda first, other, stop, step: coregister.Found(shift, 0.8, 0.5, True))
    page = opened
    w = ready(page)
    assert w.find_btn.isEnabled() and "subject ID" in w.find_btn.toolTip()
    w.use_btn.click()
    assert not list(before.FOLDER.glob("*.npz"))  # nobody knows whose brain it is
    monkeypatch.setattr(type(page._rec), "mouse", property(lambda self: "M1"))
    grid = [c.title for c in w._choices()].index(next(c.title for c in auto_rois.ready() if "818" in c.title))
    w.which.setCurrentIndex(grid)
    w._chosen_by_hand()
    w._turn(3, 0.9)
    lies = w.lies
    w.use_btn.click()
    assert len(list(before.FOLDER.glob("*.npz"))) == 1
    w.close()
    page.open(page._rec.entry)
    until(lambda: page._rec is not None and page.place_btn.isEnabled())
    w = ready(page)
    until(lambda: w._work is None)
    assert "by the blood vessels" in w.status._label.text() and "S1-T1" in w.status._label.text() and w.find_btn.isEnabled()
    assert np.allclose(w.lies - lies, (0, 0, 6, -4, 0), atol=0.01)
    kept = [p.read_bytes() for p in before.FOLDER.glob("*.npz")]
    w.which.setCurrentIndex(w.which.findText(next(c.title for c in auto_rois.ready() if "EEG electrodes" in c.title and "Rings" not in c.title)))
    w._chosen_by_hand()
    w.use_btn.click()
    assert [p.read_bytes() for p in before.FOLDER.glob("*.npz")] == kept  # only carried over
    w._arrow(1 + 0j)
    w.use_btn.click()
    assert [p.read_bytes() for p in before.FOLDER.glob("*.npz")] != kept


def test_the_network_comes_before_the_earlier_recording(monkeypatch, opened):
    from dataclasses import replace
    from pyris.engine.quests import placed_before as before, placing
    monkeypatch.setattr(sources, "shared_folder", lambda: (None, False))
    w = ready(opened)
    asked, sure, usable = [], [True], [True]
    there, by_network = w.lies + (0, 0, 9, 9, 0), w.lies + (0, 0, -5, 3, 0)

    class Earlier:
        base = "S1-T9"

        def on(self, image, title, rois, stop, step):
            asked.append(title)
            return there

    def find(image, choice, folder, stop):
        if not usable[0]:
            raise RuntimeError("There is no network")
        return placing.Found(by_network, 0.0, sure[0])
    monkeypatch.setattr(before, "of", lambda *a: [Earlier()])
    monkeypatch.setattr(auto_rois, "find", find)

    def place():
        w._find()
        until(lambda: w._work is None)
        return w.lies
    w.choice, w._earlier = replace(w.choice, trained=True), [Earlier()]
    assert np.allclose(place(), by_network) and not asked and w._carried is None and "by the network" in w.status._label.text()
    sure[0] = False
    assert np.allclose(place(), there) and len(asked) == 1 and "not sure" in w.status._label.text()
    usable[0] = False
    assert np.allclose(place(), there) and len(asked) == 2
    w._earlier = []
    place()
    assert "There is no network" in w.status._label.text()
