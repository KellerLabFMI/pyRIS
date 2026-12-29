"""Quests in which a template of ROIs is placed on an image: how the template is read and kept, where it lies, how it is played, and where its images come from."""

import json
import struct
import time
import zipfile
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
import tifffile

from pyris.engine.quests import files, look, own, own_making, placing, play, sources, template
from pyris.engine.quests.desk import Desk
from pyris.engine.quests.files import UNSURE, YES
from pyris.engine.quests.own import Quest
from pyris.engine.widfile import WidWriter

GRID = "name,x,y,size,shape\na,0,0,8,square\nb,10,0,8,circle\nc,0,10,8,square\nd,30,10,8,square\nhere,15,5,,point\n"


def until(what, seconds=60):
    end = time.monotonic() + seconds
    while not (got := what()):
        assert time.monotonic() < end
        time.sleep(0.02)
    return got


def table(folder, text=GRID, name="grid.csv") -> Path:
    file = Path(folder) / name
    file.write_text(text, encoding="utf-8")
    return file


@pytest.fixture
def grid(tmp_path) -> template.Template:
    return template.read(table(tmp_path))


def quest(images, grid, **more) -> Quest:
    return Quest("place-grid", "Lay the grid", images=str(images), template=template.to_bytes(grid), **more)


# ------------------------------------------------------------------ where it lies
def test_moves_and_turns():
    placed = np.array([50, 0, 100, 80, 0], float)
    assert template.on_image(1 + 0j, placed) == 150 + 80j
    assert template.on_image(1 + 0j, template.turned(placed, 90)) == pytest.approx(100 + 130j)  # clockwise, as it is seen
    assert template.on_image(1 + 0j, template.turned(placed, 0, 2)) == 200 + 80j
    assert template.on_image(1 + 0j, template.moved(placed, 5, -3)) == 155 + 77j
    flipped = template.mirrored(placed)
    assert template.on_image(1 + 0.5j, flipped) == 50 + 105j and (template.mirrored(flipped) == placed).all()
    assert template.apart(placed, placed) == 0 and template.apart(template.moved(placed, 5, 0), placed) == pytest.approx(0.1)
    assert not template.is_place([0, 0, 1, 1, 0]) and not template.is_place([1, 2]) and not template.is_place([np.nan, 0, 1, 1, 0]) and template.is_place(placed)


@pytest.mark.parametrize("flip", [0, 1])
def test_points_say_where_it_lies(flip):
    placed = np.array([40, 12, 100, 80, flip], float)
    there = template.on_image(template.POINTS, placed)
    found, off = template.fitted(there)
    assert found == pytest.approx(placed) and off < 1e-9
    rng, n = np.random.default_rng(0), len(there)
    near, off = template.fitted(there + rng.normal(0, 1, n) + 1j * rng.normal(0, 1, n))
    assert template.apart(near, placed) < 0.04 and 0 < off < 0.08
    there[:5] += 60  # some are wrong: they are left aside, but it is said that they do not fit
    found, off = template.fitted(there)
    assert template.apart(found, placed) < 0.01 and off > placing.MOST_OFF
    assert template.fitted(there, sure=np.r_[np.zeros(5), np.ones(n - 5)])[1] < 1e-9


def said(*places, sure=1.0):
    """As networks say it that lay the template there, on an image of 200 x 300."""
    return np.stack([np.c_[placing.to_network(template.on_image(template.POINTS, p), (200, 300)), np.full(len(template.POINTS), sure)] for p in places])


def test_the_networks_have_to_agree():
    placed = np.array([80, 5, 150, 100, 0], float)
    near, round_ = template.moved(placed, 4, 0), template.turned(placed, 180)
    found, off = placing.laid(said(placed, near), (200, 300))
    assert found == pytest.approx(template.moved(placed, 2, 0), abs=1e-2) and off == pytest.approx(4 / np.hypot(80, 5), abs=1e-3) and off < placing.MOST_OFF
    assert placing.laid(said(placed, round_), (200, 300))[1] > 1  # one has it back to front
    assert placing.laid(said(placed, template.mirrored(placed)), (200, 300))[1] > placing.MOST_OFF


def test_the_network_that_comes_with_pyris():
    from scipy.ndimage import gaussian_filter

    from pyris.engine.config import REPO_ROOT
    network = placing.Network(REPO_ROOT / "models" / "widefield" / "cortex_grid.onnx", 2)
    middles = np.array([complex(*np.mean(s, 0)) for s in template.read(REPO_ROOT / "roi_templates" / "cortex_grid.yaml").shapes])
    placed = np.array([100, 5, 150, 125, 0], float)
    y, x = np.mgrid[:250, :300]
    z = (x + 1j * y - complex(*placed[2:4])) / complex(*placed[:2])
    # a drawing of a window with vessels: it is like no recording, so the network may say that it is not sure, but it has to see where the window is
    image = np.where(np.abs(z[..., None] - middles).min(-1) < 0.06, 150.0, 215.0) - 80 * np.exp(-(z.real / 0.025) ** 2) * (np.abs(z.imag) < 1)
    for down, way in ((-0.55, 1), (-0.2, 1), (0.1, -1), (0.4, -1)):
        image -= 45 * np.exp(-((z.imag - down - 0.25 * way * np.abs(z.real) ** 1.5) / 0.018) ** 2) * (np.abs(z.real) < 0.7)
    found = network(gaussian_filter(image, 0.8).clip(0, 255).astype(np.uint8))
    assert template.apart(found.placed, placed) < 0.2
    assert not network(np.zeros((250, 300), np.uint8)).good


def test_whether_both_sides_are_the_same(grid, tmp_path):
    from pyris.engine.config import REPO_ROOT
    folder = REPO_ROOT / "roi_templates"
    assert template.read(folder / "cortex_grid.yaml").even and not grid.even
    q = quest(tmp_path, template.read(folder / "round_window.yaml"))
    assert q.both_sides and not q.even and "even" not in own.as_text(q)
    away = own.from_text(q.game, own.as_text(replace(q, even=q.both_sides)))  # as in a zip, without the template
    assert away.both_sides and away.rois is None and not own.from_text(q.game, own.as_text(quest(tmp_path, grid))).both_sides


def test_places_of_the_network_and_back():
    points = np.array([0 + 0j, 299 + 199j, 100 - 20j])
    there = placing.to_network(points, (200, 300))
    assert placing.from_network(there, (200, 300)) == pytest.approx(points, abs=1e-3)
    image = np.zeros((200, 300), np.uint8)
    image[95:106, 195:206] = 255  # a spot, whose place is known
    ready = placing.prepared(image)
    y, x = np.unravel_index(ready.argmax(), ready.shape)
    at = (placing.to_network(np.array([200 + 100j]), image.shape)[0] + 1) * placing.WHOLE / 2 - 0.5
    assert abs(at - (x, y)).max() < 4


# ------------------------------------------------------------------ files
def test_a_table(grid):
    assert grid.names == ("a", "b", "c", "d") and [n for n, _ in grid.marks] == ["here"]
    assert grid.half == pytest.approx((1, 18 / 38)) and len(grid.shapes[1]) == template.ROUND
    assert grid.marks[0][1] == pytest.approx((0, 0))
    assert template.from_bytes(template.to_bytes(grid)).names == grid.names
    placed = grid.start(100, 200)
    corners = np.concatenate(grid.corners(placed))
    assert corners[:, 0].min() >= 0 and corners[:, 0].max() <= 199 and np.ptp(corners[:, 0]) == pytest.approx(160)
    region = grid.regions(placed, 2)[0]
    assert region.name == "a" and region.width == pytest.approx(2 * 8 * 160 / 38)


def test_a_table_of_brain_areas(tmp_path):
    t = template.read(table(tmp_path, "name;ml_mm;ap_mm;size_mm;shape\nV1;2;0;1;circle\nM2;-1;5;1;square\n"))
    assert [n for n, _ in t.marks] == ["Lambda", "Bregma", "ICV"]
    (lx, ly), (bx, by) = t.marks[0][1], t.marks[1][1]
    assert bx == lx and by < ly  # bregma is in front of lambda: further up


@pytest.mark.parametrize("text, words", [("a,b\n1,2\n", "columns"), ("name,x,y,size,shape\na,1,2,3,star\n", "circle, square or point"), ("name,x,y,size\na,1,two,3\n", "Line 2"),
                                         ("name,x,y,size\n", "no ROIs")])
def test_what_is_wrong_with_a_table(tmp_path, text, words):
    with pytest.raises(ValueError, match=words):
        template.read(table(tmp_path, text))


def test_other_files(tmp_path):
    from scipy.io import savemat
    labels = np.zeros((40, 60), np.uint8)
    labels[5:15, 5:15], labels[20:30, 40:50] = 1, 7
    tifffile.imwrite(tmp_path / "labels.tif", labels)
    assert template.read(tmp_path / "labels.tif").names == ("ROI 1", "ROI 7")

    def indices(y, x):  # as MATLAB counts them
        return (y + 40 * x + 1).ravel()
    y, x = np.mgrid[5:15, 5:15]
    rois = np.zeros(3, [("indices", "O"), ("name", "O")])
    rois[0], rois[1], rois[2] = (indices(y, x), "V1"), (indices(y, x + 30), "M2"), (np.array([1.0]), "lambda")
    savemat(tmp_path / "grid.mat", {"ROIs": rois, "borders": np.zeros((40, 60))})
    t = template.read(tmp_path / "grid.mat")
    assert t.names == ("V1", "M2") and t.marks[0][0] == "lambda" and t.shapes[0][0][0] < t.shapes[1][0][0]

    many = np.zeros(4, [(k, "O") for k in ("indices", "name", "ML_index", "AP_index", "Allen_acronym")])  # as in the templates of calliope
    for k in range(4):
        many[k] = indices(y, x + 12 * k), "right hemisphere" if k < 2 else np.zeros((0, 0)), k, -1, "VISp" if k < 2 else np.zeros((0, 0))
    savemat(tmp_path / "many.mat", {"struct_ROIs": {"ROIs": many, "parameters": {"SIZE_TEMPLATE": [40, 60]}}})
    assert template.read(tmp_path / "many.mat").names == ("VISp ML0 AP-1", "VISp ML1 AP-1", "ROI 3", "ROI 4")

    def roi(kind, top, left, bottom, right, corners=()):
        head = bytearray(64)
        head[:4], head[4:6], head[6] = b"Iout", struct.pack(">H", 227), kind
        head[8:18] = struct.pack(">4hH", top, left, bottom, right, len(corners))
        return bytes(head) + b"".join(struct.pack(f">{len(corners)}h", *v) for v in zip(*corners))
    with zipfile.ZipFile(tmp_path / "ij.zip", "w") as z:
        z.writestr("box.roi", roi(1, 10, 10, 20, 30))
        z.writestr("round.roi", roi(2, 10, 40, 20, 50))
        z.writestr("free.roi", roi(0, 30, 10, 40, 20, ((0, 0), (10, 0), (5, 10))))
    t = template.read(tmp_path / "ij.zip")
    assert t.names == ("box", "round", "free") and [len(s) for s in t.shapes] == [4, template.ROUND, 3]
    for name, data in (("bad.roi", b"nothing"), ("bad.mat", b"nothing"), ("v73.mat", b"MATLAB 7.3 MAT-file" + bytes(200)), ("grid.txt", b"")):
        (tmp_path / name).write_bytes(data)
        with pytest.raises(ValueError):
            template.read(tmp_path / name)
    with pytest.raises(ValueError):
        template.read(tmp_path / "missing.csv")


# ------------------------------------------------------------------ the quest
def test_the_quest_keeps_its_template(tmp_path, grid):
    q = quest(tmp_path, grid)
    assert own.write(tmp_path, q, new=True) == q and own.read(tmp_path, "place-grid").rois == grid and "4 ROIs" in q.about
    other = replace(q, title="Another name", template=template.to_bytes(template.made([("only", [(0, 0), (1, 0), (1, 1)])])))
    assert own.write(tmp_path, other, new=False).rois == grid  # the answers belong to it
    (tmp_path / "own" / "place-grid" / own.TEMPLATE).write_text("{}")
    assert "template.json" in own.all_of(tmp_path)[1]["place-grid"]


def test_quests_that_come_with_the_private_settings(tmp_path):
    private, shared = tmp_path / "pyris", tmp_path / "shared"
    folder = private / own.BROUGHT / "place-lab"
    folder.mkdir(parents=True)
    (private / "maps").mkdir()
    table(private / "maps")
    (folder / own.ABOUT).write_text(f"title: Our grid\ntemplate: maps/grid.csv\nimages: {own.WIDEFIELD}\n")
    (private / own.BROUGHT / "place-bad").mkdir()
    (private / own.BROUGHT / "place-bad" / own.ABOUT).write_text("title: Bad\ntemplate: ../outside.csv\nimages: /x\n")
    shelf = own.Shelf(shared, lambda: False, private)
    shelf._look()
    assert not shelf.quests  # no folder is made: the server may be away
    shared.mkdir()
    shelf._look()
    assert shelf.quests["place-lab"].rois.names == ("a", "b", "c", "d") and "outside" in shelf.wrong["place-bad"]
    own.write(shared, replace(shelf.quests["place-lab"], title="Changed"), new=False)
    shelf._look()
    assert shelf.quests["place-lab"].title == "Changed"  # from then on the one in the shared folder counts


def question(**more):
    return files.Question("place-grid", "rig", "a", np.zeros((1, 100, 200), np.uint8), name=files.name_for("a", 0), **more)


def test_play(tmp_path):
    first = (40.0, 0.0, 100.0, 50.0, 0.0)
    p = play.Play(question(), first=first)
    assert p.placed == first and p.progress() == (0, 1)
    p.say(files.NO)
    assert p.stage == play.MARK  # it is put right instead
    for _ in range(5):
        p.lay(template.moved(p.placed, 1, 0), "move")
    p.lay(template.turned(p.placed, 5))
    p.back()
    assert p.placed[2] == 105
    p.back()
    assert p.placed == first and not p.can_go_back  # many small steps are one
    p.lay(template.moved(first, 3, 4))
    p.as_proposed()
    assert p.placed == first
    p.lay(template.moved(first, 3, 4))
    p.say(YES)
    a = p.answer("Anna")
    assert p.stage == play.DONE and a.placed.tolist() == [40, 0, 103, 54, 0]
    file = files.write_answer(tmp_path, p.q, a)
    assert file and next(files.answered(tmp_path, "place-grid"))[1][0].placed.tolist() == [40, 0, 103, 54, 0]
    unsure = play.Play(question(placed=np.array(first)))
    unsure.say(UNSURE)
    assert unsure.answer("Anna").said.tolist() == [UNSURE] and not len(unsure.answer("Anna").placed)
    nowhere = play.Play(question())
    nowhere.say(YES)
    assert nowhere.stage == play.MARK


# ------------------------------------------------------------------ the images
def wid(path: Path, frames=30, size=(60, 80)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    w, rng = WidWriter(path), np.random.default_rng(0)
    for _ in range(frames):
        w.write((np.linspace(100, 3000, size[0] * size[1]).reshape(size) + rng.normal(0, 20, size)).clip(0, 65535).astype(np.uint16))
    w.close()
    return path


def test_widefield_recordings_in_a_folder(tmp_path, grid):
    before = {p: p.read_bytes() for p in (wid(tmp_path / "wide" / "mouse1" / "S1_ch470.wid"), wid(tmp_path / "wide" / "mouse1" / "S2_ch470.wid"))}
    q = quest(tmp_path / "wide", grid)
    found = own_making.recordings(q.images, q)
    assert [s.place for s in found] == ["mouse1", "mouse1"]
    made, = own_making.questions(found[0], (), set(), lambda words: None, q)
    assert made.image.shape == (1, 60, 80) and made.image[0, 50, 40] > made.image[0, 5, 40] and made.place == "mouse1" and not len(made.placed)
    assert not list(own_making.questions(found[0], (), {0}, lambda words: None, q))  # one image of each recording is enough
    assert all(p.read_bytes() == data for p, data in before.items())


def test_each_widefield_recording_gives_an_image(tmp_path, grid, monkeypatch):
    monkeypatch.setattr(sources.Entries, "WAIT_S", 0.01)
    monkeypatch.setattr(sources.Entries, "AGAIN_S", 0.01)
    monkeypatch.setattr(sources.Entries, "PAUSE_S", 0)
    shared, rests = tmp_path / "shared", [True]
    shared.mkdir()
    raw = wid(tmp_path / "raw" / "S7_ch470.wid"), wid(tmp_path / "raw" / "S7_ch565.wid")
    entries = sources.Entries(shared, lambda: rests[0])
    entries.add("rig one", str(tmp_path / "raw"), "S7", "M12")
    time.sleep(0.2)
    assert not list(shared.rglob("*.npy"))  # nothing while something is recorded
    rests[0] = False
    until(lambda: not entries._waiting)
    for path in raw:
        path.unlink()  # wherever the recording goes, its image is there
    q = quest("", grid)
    q = replace(q, images=own.WIDEFIELD)
    source, = own_making.of_quest(shared, q)
    assert source.game == "place-grid" and source.setup == "rig-one" and source.place == "M12"
    made, = own_making.questions(source, (), set(), lambda words: None, q)
    assert made.image.shape == (1, 60, 80) and made.image.max() > 200 and made.place == "M12"


def test_a_recording_that_begins_stops_the_reading(tmp_path):
    raw, looks = wid(tmp_path / "S7_ch470.wid"), []
    entries = sources.Entries(tmp_path, lambda: len(looks) > 3)
    entries.PAUSE_S = 0

    def step(source):
        looks.append(1)
        return len(looks) > 3
    entries.rests = lambda: step(None)
    with pytest.raises(InterruptedError):
        entries._image(sources.Source(sources.WIDEFIELD, "rig", "S7", str(raw)))
    assert len(looks) == 4


def test_what_is_proposed(tmp_path, grid):
    q = quest(tmp_path, grid, code=b"def propose(image, network):\n    return 50, 0, 40, 30, 0\n")
    wid(tmp_path / "wide" / "S1_ch470.wid")
    source, = own_making.recordings(tmp_path / "wide", q)
    made, = own_making.questions(source, (), set(), lambda words: None, q, own.load(q, allowed=True))
    assert made.placed.tolist() == [50, 0, 40, 30, 0]
    bad = replace(q, code=b"def propose(image, network):\n    return 'left'\n")
    with pytest.raises(ValueError, match="five numbers"):
        list(own_making.questions(source, (), set(), lambda words: None, bad, own.load(bad, allowed=True)))


def test_hazy_vessels_are_as_clear_as_sharp_ones():
    y, x = np.mgrid[:128, :160]
    vessel = np.exp(-((x - 40 - y / 4) / 2.5) ** 2)
    light = 200 + 20 * x  # much brighter on one side
    faint = look.vessels(light * (1 - 0.04 * vessel))
    on, off = vessel > 0.8, (np.abs(x - 40 - y / 4) > 8) & (np.abs(x - 40 - y / 4) < 14)
    inside = (y > 10) & (y < 118)
    assert faint[on & inside].mean() < faint[off & inside].mean() - 0.4  # in the image itself 4 % of the light, in which the ramp makes more than that
    assert look.of_vessels(light).dtype == np.int16


# ------------------------------------------------------------------ the page
@pytest.fixture
def page(tmp_path):
    from PySide6 import QtWidgets

    from pyris.gui.quests.page import QuestsPage
    from pyris.gui.theme import wear
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    wear(app, "")
    (tmp_path / "shared").mkdir()
    page = QuestsPage("Anna", Desk(tmp_path / "shared", start=tmp_path / "none", rests=lambda: False))
    page.resize(1300, 850)
    yield page
    page.hide()
    page.end()


def seen(page, what, seconds=60):
    from PySide6 import QtWidgets

    def look():
        QtWidgets.QApplication.processEvents()
        page._tick()
        return what()
    return until(look, seconds)


def opened(page, q):
    own.write(page.desk.folder, q, new=True)
    page.show()
    seen(page, lambda: q.game in page.start.buttons)
    page.start.buttons[q.game].click()
    seen(page, lambda: page.play is not None)


def key(page, name, shift=False):
    from PySide6 import QtCore
    k = QtCore.Qt.Key[f"Key_{name}"]
    page.shortcuts[QtCore.Qt.Modifier.SHIFT | k if shift else k].activated.emit()


def test_page(page, tmp_path, grid):
    from PySide6 import QtCore
    for n in range(3):
        wid(tmp_path / "wide" / f"S{n}_ch470.wid")
    opened(page, quest(tmp_path / "wide", grid))
    first, play_ = page.play.placed, page.play
    assert first == tuple(grid.start(60, 80)) and page.answers.text(YES) == "It fits" and not page.answers.text(files.NO)
    assert page.tools.turn_left_btn.isVisible() and not page.tools.draw_btn.isVisible() and not page.tools.put_back_btn.isEnabled()
    for name, shift in (("E", False), ("V", False), ("X", False), ("Right", True), ("Down", True)):
        before = page.play.placed
        key(page, name, shift)
        assert page.play.placed != before, name
    at = np.array(page.play.placed)
    assert at[4] == 1 and at[2] > first[2] and at[3] > first[3] and np.hypot(*at[:2]) > first[0]
    key(page, "Z")
    assert page.play.placed == first
    b, view = page.board, page.board.middle
    before, limits = b._images.copy(), b.lut.levels()
    key(page, "W")
    assert b.vessels.isChecked() and b.vessels.isVisible() and not np.array_equal(b._images, before) and b._images.shape == before.shape and b.lut.isVisible()
    b.lut._set_levels(2000, 9000)  # by hand: the other pictures get it too
    assert tuple(b.right.img.levels) == (2000, 9000) and page.play.placed == first
    b.lut._set_levels(*limits)
    key(page, "W")
    assert np.array_equal(b._images, before)
    b._drag(view, QtCore.QPointF(first[2], first[3]), QtCore.QPointF(first[2] + 6, first[3] - 4), False)
    assert page.play.placed == first and b._now[2] == first[2] + 6  # not before the mouse lets go
    b._drag(view, QtCore.QPointF(first[2], first[3]), QtCore.QPointF(first[2] + 6, first[3] - 4), True)
    assert page.play.placed == pytest.approx((first[0], 0, first[2] + 6, first[3] - 4, 0))
    page.back()
    corner = b._corners(first)[2] + 0.5
    middle = np.array(first[2:4]) + 0.5
    b._drag(view, QtCore.QPointF(*corner), QtCore.QPointF(*(middle + 1.1 * (corner - middle))), True)
    assert np.hypot(*page.play.placed[:2]) == pytest.approx(1.1 * first[0]) and page.play.placed[2:4] == first[2:4]
    b._turned(-1)
    assert np.hypot(*page.play.placed[:2]) == pytest.approx(1.1 * 1.02 * first[0])
    last = page.play.placed
    key(page, "Right")
    seen(page, lambda: page.play is not None and page.play is not play_)
    assert page.play.placed == last and page.done == 1  # the next image begins where this one ended
    key(page, "Backspace")
    assert page.play.q is play_.q and page.play.placed == last and page.done == 0
    key(page, "Right")
    seen(page, lambda: list(files.answered(page.desk.folder, "place-grid")))


def test_page_without_the_template(page, tmp_path, grid):
    wid(tmp_path / "wide" / "S1_ch470.wid")
    opened(page, replace(quest(tmp_path / "wide", grid), template=b""))
    page.say(YES)
    assert page.play.stage == play.MARK and "does not have the template" in page._question()[1] and not page.answers.text(YES)
    page.say(UNSURE)
    assert page.done == 1


def test_form(page, tmp_path):
    from pyris.gui.quests.own_dialog import OwnDialog
    d = OwnDialog(page, page.desk.shelf)
    d.name.setText("Our grid")
    d.name.clear()
    d.kind.setCurrentIndex(d.kind.findData("place"))
    assert d.name.text() == "Mind the map"
    d.name.setText("Our grid")
    d.long.setValue(8)
    d.pixel.setValue(12)
    d.of_widefield.setChecked(True)
    d._save()
    assert "Choose a file" in d.state._label.text()
    d.template.setText(str(tmp_path / "missing.csv"))
    d._read_template()
    seen(page, lambda: "cannot be read" in d.template_state._label.text())
    d.template.setText(str(table(tmp_path)))
    d._read_template()
    seen(page, lambda: "4 ROIs" in d.template_state._label.text())
    d.long.setValue(8)
    assert "here" in d.template_state._label.text()
    d._save()
    seen(page, lambda: d.saved)
    assert d.saved.game == "place-our-grid" and d.saved.images == own.WIDEFIELD and len(d.saved.rois.names) == 4 and d.saved.rois.mm == 8 and d.saved.px_um == 12
    again = OwnDialog(page, page.desk.shelf, d.saved)
    assert "4 ROIs" in again.template_state._label.text() and again.of_widefield.isChecked() and again.entered() == d.saved
    d.deleteLater()
    again.deleteLater()
