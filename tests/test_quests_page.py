"""The page Quests, with made-up images: a round of each game, with the keyboard and the mouse."""

import os
import subprocess
import sys
import time
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pyqtgraph as pg
import pytest
from test_quests import MISSED, cells, pose, spines

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtTest import QTest

from labstyle import apply_style
from pyris.engine.quests import files, look, sources
from pyris.engine.quests.desk import ROUND, Desk
from pyris.engine.quests.files import NO, NOT_ASKED, UNSURE, YES
from pyris.engine.quests.play import Play
from pyris.engine.quests.shapes import SIZES, SPINE_SHAPES
from pyris.engine.twophoton import sideviews
from pyris.gui import theme
from pyris.gui.quests import confetti
from pyris.gui.quests.keyboard import BACK, SPACE
from pyris.gui.quests.page import GAMES, QuestsPage
from pyris.gui.quests.place import Finished, QuestsPlace

Key = QtCore.Qt.Key
MAKE = {"spines": spines, "cells": cells, "pose": pose}


@pytest.fixture
def app():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    return app


@pytest.fixture
def opened(app, tmp_path):
    """open(game, images): the page with so many images of the game. records[0]: this computer records."""
    records, pages = [False], []

    def open_(game="cells", images=2, size=(1500, 900)):
        for k in range(images):
            files.write(tmp_path / "nas", MAKE[game](f"S{k}__000", f"rig-{k % 2}"))
        page = QuestsPage("Anna", Desk(tmp_path / "nas", start=tmp_path / "start", rests=lambda: records[0], networks_here=tmp_path / "networks"))
        pages.append(page)
        page.resize(*size)
        page.show()
        page.choose(game)
        page.wait = lambda done, seconds=20: wait(app, done, seconds)
        if images:
            page.wait(lambda: page.play is not None)
        return page
    open_.records, open_.folder = records, tmp_path / "nas"
    yield open_
    records[0] = False
    for page in pages:
        page.close()
        page.end()


def wait(app, done, seconds=20):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "took too long"
        app.processEvents()
        time.sleep(0.005)


def confirm(page, n, shape=1):
    """The next n marks are spines of this shape."""
    for _ in range(n):
        page.say(YES, shape)


def answers(folder):
    return {f.name.split(".")[0]: files.read_answer(f) for f in folder.rglob("*.Anna.npz")}


# ---------------------------------------------------------------------- answering
def test_a_round_with_the_keyboard(opened):
    page = opened("cells", ROUND + 2)
    said = [YES, NO, UNSURE]
    key = {YES: Key.Key_Right, NO: Key.Key_Left, UNSURE: Key.Key_Down}
    expected = {}
    for k in range(ROUND):
        page.wait(lambda: page.play is not None)
        assert page.count.text() == f"Image {k + 1} of {ROUND}" and page.note.isHidden()
        name, two = page.play.q.name, [said[k % 3], said[(k + 1) % 3]]
        for n, what in enumerate(two):
            assert "Is this a cell?" in page.title.text() and page.which.text() == f"{n + 1} of 2"
            QTest.keyClick(page, key[what])
        assert "missing" in page.title.text() and page.which.isHidden()
        QTest.keyClick(page, key[YES])
        expected[name] = two
    assert page.over and page.note.isVisible() and page.board.isHidden() and page.bar.value() == page.bar.maximum()
    page.wait(lambda: not page.desk.unsaved)
    assert {name: a.said.tolist() for name, a in answers(opened.folder).items()} == expected and all(a.whole for a in answers(opened.folder).values())
    assert "cells" in page.result.text() and "Anna" in page.best.text()
    QTest.keyClick(page, Key.Key_Return)
    page.wait(lambda: page.play is not None)
    assert page.note.isHidden() and page.count.text() == f"Image 1 of {ROUND}" and page.play.q.name not in expected


@pytest.mark.parametrize("game", GAMES)
def test_a_round_ends_with_confetti(opened, monkeypatch, game):
    monkeypatch.setattr("pyris.gui.quests.page.ROUND", 1)
    page, now = opened(game), [0.0]
    monkeypatch.setattr(page.confetti, "_clock", lambda: now[0])
    while not page.over:
        assert page.confetti.isHidden()
        page.say(UNSURE)
    assert page.confetti.isVisible() and page.confetti.geometry() == page.rect()
    assert page.childAt(page.again_btn.mapTo(page, page.again_btn.rect().center())) is page.again_btn  # it can be clicked meanwhile
    now[0] = 0.5
    image = page.grab().toImage().convertToFormat(QtGui.QImage.Format.Format_RGB32)
    pixels = np.frombuffer(image.constBits(), np.uint32).reshape(image.height(), -1) & 0xFFFFFF
    assert all((pixels == int(c[1:], 16)).any() for c in theme.SET2)
    now[0] = confetti.LASTS
    page.wait(lambda: page.confetti.isHidden())
    assert page.over and page.note.isVisible() and not page.confetti.timer.isActive()


@pytest.mark.parametrize("then", ("a recording starts", "another round", "another game", "another page"))
def test_confetti_is_gone_as_soon_as_something_else_begins(opened, monkeypatch, then):
    monkeypatch.setattr("pyris.gui.quests.page.ROUND", 1)
    page = opened("cells", 3)
    monkeypatch.setattr(page.confetti, "_clock", lambda: 0.0)  # it would never end
    while not page.over:
        page.say(UNSURE)
    assert page.confetti.isVisible()
    if then == "a recording starts":
        opened.records[0] = True
        page.wait(lambda: page.resting)
    elif then == "another round":
        QTest.keyClick(page, Key.Key_Return)
    elif then == "another game":
        page.choose("spines")
    else:
        page.hide()
    assert page.confetti.isHidden() and not page.confetti.timer.isActive()


def test_what_was_said_is_taken_back_with_the_backspace_key(opened):
    page = opened("cells")
    QTest.keyClick(page, Key.Key_Left)
    assert page.play.at == 1 and page.back_btn.isEnabled()
    QTest.keyClick(page, Key.Key_Backspace)
    assert page.play.at == 0 and page.play.said == [files.NOT_ASKED] * 2 and not page.back_btn.isEnabled()


def test_the_words_beside_the_keys_are_answers_too(opened):
    page = opened("cells")
    for answer in (UNSURE, NO):
        QTest.mouseClick(page.answers.words[answer], QtCore.Qt.MouseButton.LeftButton)
    assert page.play.said == [UNSURE, NO]
    assert [page.answers.text(a) for a in (NO, UNSURE, YES)] == ["", "Not sure", "No"] and page.answers.keys[NO].isHidden()
    QTest.keyClick(page, Key.Key_Left)  # says nothing now
    assert page.play.stage == "missing"


def test_a_spine_is_answered_with_its_shape(app, opened):
    page = opened("spines")
    shapes, left = page.shapes, QtCore.Qt.MouseButton.LeftButton
    assert page.which.text() == "1 of 3" and shapes.isVisible() and not page.answers.isVisible() and all(not d.pixmap().isNull() for d in shapes.drawings)
    words = {w.text() for w in shapes.findChildren(QtWidgets.QLabel)}
    assert words >= {s.name for s in SPINE_SHAPES} | set(SIZES) | {u for s in SPINE_SHAPES for u in s.usual}
    for key, said, shape in ((Key.Key_Q, YES, 0), (Key.Key_W, YES, 1), (Key.Key_E, YES, 2), (Key.Key_R, YES, 3), (Key.Key_Right, YES, UNSURE),
                             (Key.Key_F, NO, NOT_ASKED), (Key.Key_Left, NO, NOT_ASKED), (Key.Key_D, UNSURE, NOT_ASKED), (Key.Key_Down, UNSURE, NOT_ASKED)):
        QTest.keyClick(page, key)
        assert page.play.at == 1 and page.play.said[0] == said and page.play.answer("Anna").spine_shapes[0] == shape, key
        QTest.keyClick(page, Key.Key_Backspace)
        assert page.play.at == 0 and page.play.said[0] == NOT_ASKED
    QTest.mouseClick(shapes.buttons[2], left), QTest.mouseClick(shapes.others[YES], left), QTest.mouseClick(shapes.others[NO], left)
    assert "missing" in page.title.text() and shapes.isVisible() and shapes.others[NO].isHidden()
    QTest.keyClick(page, Key.Key_Q)  # none was clicked
    assert page.play.stage == "missing"
    QTest.keyClick(page, Key.Key_F)  # none is missing
    page.wait(lambda: not page.desk.unsaved)
    (a,) = answers(opened.folder).values()
    assert a.said.tolist() == [YES, YES, NO] and a.spine_shapes.tolist() == [2, UNSURE, NOT_ASKED]


@pytest.mark.parametrize("game", ("cells", "pose"))
def test_the_keys_of_the_spines_do_the_same_in_the_other_quests(opened, game):
    page = opened(game)
    k = page.board.keyboard
    assert k.isVisible() and k.names["F"] == "No" and k.names["Q"] == "Yes" and k.names["D"] in ("Can't tell", "Can't be seen") and "W" not in k.names and k.names["Space"] == "skip image"
    for key in (Key.Key_W, Key.Key_E, Key.Key_R):  # shapes: only spines have them
        QTest.keyClick(page, key)
    first = list(page.play.asked)[0]
    assert set(page.play.said) == {NOT_ASKED}
    QTest.keyClick(page, Key.Key_Q)
    assert page.play.said[first] == YES
    QTest.keyClick(page, Key.Key_Backspace)
    QTest.keyClick(page, Key.Key_D)
    assert page.play.said[first] == UNSURE
    QTest.keyClick(page, Key.Key_Backspace)
    QTest.keyClick(page, Key.Key_F)
    assert page.play.stage == "click" if game == "pose" else page.play.said[first] == NO


@pytest.mark.parametrize("size", ((1876, 960), (1500, 900), (1228, 688)))
def test_a_small_keyboard_above_the_contrast_shows_what_the_keys_do(opened, size):
    page = opened("spines", 1, size)
    QtWidgets.QApplication.processEvents()
    b, k = page.board, page.board.keyboard
    r, lut = k.geometry(), b.lut.geometry()
    assert k.isVisible() and r.width() < lut.width() and abs(r.center().x() - lut.center().x()) <= 1 and r.bottom() < lut.top() and r.top() >= b.ask.y()
    assert not any(r.intersects(w.geometry()) for w in (*b.views, b.ask) if w.isVisible()) and all(k.rect().toRectF().contains(p) for p in k.places().values())
    assert [k.names[c] for c in "QWERFDT"] == [*(s.name for s in SPINE_SHAPES), "None", "Can't tell", "Hide marks"] and "skip" in k.names["Space"] and "S" not in k.names
    before = k.grab().toImage()
    confirm(page, 3)
    assert "Q" not in k.names and k.names["F"] == "None missing" and k.grab().toImage() != before


def test_the_keys_and_the_sizes_are_shown_for_twenty_seconds_to_somebody_new(opened, monkeypatch):
    page = opened("spines")
    b, k = page.board, page.board.keyboard
    assert k.isVisible() and b.keys_btn.isChecked() and all(w.isVisible() for w in page.shapes.sizes)
    before = [w.geometry() for w in (*b.views, b.ask, b.lut, b.keys_btn)]

    def point(widget, at):
        QtGui.QCursor.setPos(widget.mapToGlobal(at)), QTest.mouseMove(page.window().windowHandle(), widget.mapTo(page.window(), at))
        QtWidgets.QApplication.processEvents()
    point(k, k.rect().center())  # another test may have left it anywhere
    clock = SimpleNamespace(now=time.monotonic())
    monkeypatch.setattr("pyris.gui.quests.page.time", SimpleNamespace(monotonic=lambda: clock.now))
    page._tick()

    def after(seconds):
        for _ in range(round(seconds)):
            clock.now += 1
            page._tick()
    after(18)
    assert k.isVisible()
    page.go_to_start()
    after(10)  # does not count
    page.choose("spines")
    page._tick()
    assert k.isVisible()
    after(3)
    assert k.isVisible() and k.underMouse()  # nothing goes away below the mouse
    point(page, QtCore.QPoint(1, 1))
    after(1)
    assert not k.isVisible() and not b.keys_btn.isChecked() and b.keys_btn.isVisible() and not any(w.isVisible() for w in page.shapes.sizes)
    assert [w.geometry() for w in (*b.views, b.ask, b.lut, b.keys_btn)] == before  # nothing moves
    b.keys_btn.click()
    assert k.isVisible() and not k.geometry().intersects(b.lut.geometry())
    after(30)
    assert k.isVisible()  # asked for: it stays
    b.keys_btn.click()
    assert not k.isVisible()
    again = opened("spines")
    assert not again.board.keyboard.isVisible() and not again.shapes.scale.isVisible()  # not new any more
    assert opened("cells").board.keyboard.isVisible()  # but to this one


def test_the_sizes_of_a_shape_are_shown_below_the_mouse(opened):
    page = opened("spines")
    page.shapes.show_sizes(False)
    for button, shape in zip(page.shapes.buttons, SPINE_SHAPES):
        QtWidgets.QApplication.sendEvent(button, QtGui.QEnterEvent(QtCore.QPointF(5, 5), QtCore.QPointF(5, 5), QtCore.QPointF(button.mapToGlobal(QtCore.QPoint(5, 5)))))
        assert QtWidgets.QToolTip.text() == button.toolTip() and all(u in button.toolTip() for u in shape.usual if u != "–")


def test_the_keyboard_takes_the_place_of_the_trace_while_it_is_there(opened):
    page = opened("cells")
    b = page.board
    assert b.keyboard.isVisible() and not page.trace.isVisible()
    b.keys_btn.click()
    assert page.trace.isVisible() and not b.keyboard.isVisible() and not b.keys_btn.geometry().intersects(page.trace.geometry())


def test_an_image_that_is_left_comes_later(opened):
    page = opened("cells", 3)
    first = page.play.q.name
    QTest.keyClick(page, Key.Key_Space)
    page.wait(lambda: page.play is not None)
    assert page.play.q.name != first and page.done == 0
    page.wait(lambda: not page.desk.unsaved)
    assert not answers(opened.folder)


# ---------------------------------------------------------------------- the pictures
def middle_of(view) -> tuple:
    return view.rect.center().toTuple()


def test_what_the_pictures_show(opened):
    page = opened("spines")
    b, q = page.board, page.play.q
    assert [v.words.text() for v in b.views] == ["One depth before", "This depth", "One depth after", "Around it, this depth"]
    d, y, x = q.places[0]
    assert [v.picture for v in b.views] == [d - 1, d, d + 1, d] and middle_of(b.middle) == pytest.approx((x + 0.5, y + 0.5))
    assert b.middle.rect.width() == pytest.approx(8 / 0.135) and b.around.rect.width() == 128
    confirm(page, 3)
    assert b.middle.rect.width() == 128 and b.middle.words.text() == "Depth 3 of 5"
    b.turn_depth(1)
    assert b.middle.words.text() == "Depth 4 of 5"
    page.choose("cells")
    assert page.play is None  # there are no images of cells
    page.wait(lambda: page.note.isVisible())


@pytest.fixture
def in_one(monkeypatch):
    """The questions about cells have the three images in one too, as `making` makes them now."""
    def with_it(name, setup):
        q = cells(name, setup)
        return replace(q, image=np.concatenate([q.image, q.image[:1] // 2]), kinds=(*q.kinds, "sum"))
    monkeypatch.setitem(MAKE, "cells", with_it)


def test_mean_maximum_and_activity_together_are_in_the_middle(opened, in_one):
    page = opened("cells")
    b, choices = page.board, page.board.which.choices

    def shown():
        return [page.play.q.kinds[v.picture] for v in b.views]
    assert [c.text() for c in choices.values()] == ["Together", "Only maximum"] and b.which.isVisible() and b.middle.scale.isHidden()
    assert shown() == ["mean", "sum", "activity", "sum"] and choices["sum"].isChecked() and b.middle.words.text() == "Mean, maximum and activity:"
    QTest.mouseClick(choices["max"], QtCore.Qt.MouseButton.LeftButton, pos=QtCore.QPoint(8, choices["max"].height() // 2))
    assert shown() == ["mean", "max", "activity", "max"] and choices["max"].isChecked()
    QTest.keyClick(page, Key.Key_N)
    assert shown() == ["mean", "sum", "activity", "sum"] and choices["sum"].isChecked()
    QTest.keyClick(page, Key.Key_N)
    assert page.play.said == [files.NOT_ASKED] * 2  # nothing was answered by it, and the keys still answer
    for _ in page.play.q.places:
        QTest.keyClick(page, Key.Key_Left)
    assert page.play.stage == "missing" and shown()[1] == "max"
    first = page.play.q.name
    page.say(YES)
    page.wait(lambda: page.play is not None)
    assert page.play.q.name != first and shown()[1] == "max"  # it stays as it is for the next image
    page.choose("spines")
    QTest.keyClick(page, Key.Key_N)
    assert b.which.kind == "max"  # there is nothing to choose in the other games


def test_the_choice_takes_no_room_from_the_pictures(opened, in_one):
    page = opened("cells")
    b = page.board
    for size in ((1840, 960), (1200, 640), (840, 560)):
        page.resize(*size)
        QtWidgets.QApplication.processEvents()
        assert all(c.width() >= c.sizeHint().width() for c in b.which.choices.values()) and b.which.geometry().right() < b.middle.width(), size
        assert b.middle.words.fontMetrics().horizontalAdvance(b.middle.words.text()) < b.middle.words.width(), size  # it says less, and is not cut
        assert b.middle.geometry().height() == b.left.geometry().height() and b.middle.glw.height() == b.left.glw.height(), size


def test_older_questions_show_the_maximum_projection(opened):
    page = opened("cells")
    b, q = page.board, page.play.q
    assert [q.kinds[v.picture] for v in b.views] == ["mean", "max", "activity", "max"]
    b.show_keyboard(False)
    assert b.middle.words.text() == "Maximum projection of the time series" and page.trace.isVisible()
    assert b.which.isHidden() and b.middle.scale.isVisible()
    assert middle_of(b.middle) == pytest.approx((30.5, 30.5))


def test_one_contrast_for_all_pictures(opened):
    page = opened("cells")
    b = page.board
    assert b.lut.levels() == (0, look.WHITE)
    b.lut.auto.setChecked(False)
    b.lut._set_levels(1000.0, 9000.0)
    for v in b.views:
        assert tuple(v.img.getLevels()) == (1000, 9000), v.words.text()
    page.say(YES)
    assert tuple(b.left.img.getLevels()) == (1000, 9000)  # they stay where the person put them


def test_a_gamma_that_was_chosen_stays_for_this_game(opened):
    page = opened("cells", 3)
    curve = page.board.lut.curve
    first = curve.gamma
    curve.set(gamma=0.33)
    curve.changed.emit(0.33)  # as the mouse does it
    for _ in range(3):
        page.say(YES)
    page.wait(lambda: page.play is not None)
    assert curve.gamma == 0.33 != first
    page.board.lut.auto.click(), page.board.lut.auto.click()  # Auto contrast again
    page.say(YES)
    assert curve.gamma != 0.33


@pytest.fixture
def sided(monkeypatch):
    """The questions about spines have what is around them, as `making` makes them now: a dendrite that rises to the right, with a spine at the place in question."""
    def with_it(name, setup):
        q, size, first = spines(name, setup), (1.0, 0.2, 0.2), (15.0, 8.0, 8.0)
        z, y, x = np.meshgrid(*((np.arange(n) + 0.5) * d for n, d in zip((40, 166, 166), size)), indexing="ij")
        d0, y0, x0 = ((v + 0.5) * n + f for v, n, f in zip(q.places[0], (1.0, *q.um), first))
        far, up = ((y - y0) * np.cos(TILT) - (x - x0) * np.sin(TILT)) - 2.0, z - d0
        light = 3000 * np.exp(-0.5 * ((far / 0.4) ** 2 + (up / 3) ** 2)) + 2500 * np.exp(-0.5 * (((y - y0) ** 2 + (x - x0) ** 2) / 0.3 ** 2 + (up / 3) ** 2))
        light = light + 200 + np.random.default_rng(2).normal(0, 20, light.shape)
        return replace(q, sides=np.stack([light, light * 1.5]).astype(np.int16), sides_um=size, sides_from=first, sides_made="PSF as made up")
    monkeypatch.setitem(MAKE, "spines", with_it)


TILT = np.deg2rad(30)


def lines_at(page, view) -> tuple:
    """x and y in the middle of the four lines."""
    *_, item = (item for v, item in page.board._items if v is view and isinstance(item, (pg.PlotCurveItem, pg.PlotDataItem)) and len(item.xData) == 8)
    return item.xData.mean(), item.yData.mean()


def test_a_bright_spot_on_a_dendrite_is_asked_about_in_other_words(opened, sided, monkeypatch):
    one = MAKE["spines"]
    monkeypatch.setitem(MAKE, "spines", lambda *a: replace(q := one(*a), upright=np.arange(len(q.places)) == 0))
    page = opened("spines")
    assert "straight up or down" in page.help.text() and "press 3" in page.help.text()
    page.say(YES)
    assert "straight up or down" not in page.help.text()  # the next mark was found by a network


def test_a_spine_from_above_along_its_dendrite_and_across(opened, sided):
    page = opened("spines")
    b, q = page.board, page.play.q
    assert [v.words.text() for v in b.views] == ["Across", "From above, all depths", "This depth. Wheel: the others", "Along the dendrite, z at 10.8\xa0% of its length"]
    assert np.rad2deg(b.turn.angle) == pytest.approx(30, abs=4) and "straight up" in page.help.text()
    for view, image in ((b.middle, b._three[0]), (b.around, b._three[1]), (b.left, b._three[2])):
        x, y = lines_at(page, view)
        near = image[int(y) - 1:int(y) + 2, int(x) - 1:int(x) + 2]
        assert near.mean() > 0.5 * look.WHITE > 5 * np.median(image), view.words.text()  # the spine is there in each
    along, side, across = (v.geometry() for v in (b.middle, b.around, b.left))
    assert along.left() == side.left() and along.width() == side.width() and along.top() == across.top() and along.height() == across.height()
    scales = [v.vb.viewPixelSize() for v in (b.middle, b.around, b.left)]
    assert np.ptp(scales) < 0.03 * np.mean(scales)  # all with the same size of a µm, but for z
    confirm(page, len(q.places))
    assert b.turn is None and b.switches.isVisible() and [v.words.text() for v in b.views[:3]] == ["All depths in one", "Depth 3 of 5. Wheel: the others", "Depth 4 of 5"]
    page.back()
    assert b.turn is not None and b.switches.isVisible()


def test_the_wheel_shows_the_other_depths_beside_the_views(opened, sided):
    page = opened("spines")
    b, first = page.board, page.board.right.picture
    before = b._three[0].copy()
    turn(b.right, -120), turn(b.middle, -120)
    by = b.right.picture - first
    assert abs(by) == 2 and ("2 depths after" if by > 0 else "2 depths before") == b.right.words.text() and np.array_equal(b._three[0], before)
    page.say(YES, 2)
    assert b.right.picture == round(page.play.q.places[1, 0])  # the next one is shown in its own depth


def test_deconvolution_and_background_are_switched(opened, sided):
    page = opened("spines")
    b, s = page.board, page.board.switches
    assert s.isVisible() and s.sharp.isChecked() and s.flat.isChecked() and "PSF as made up" in s.sharp.toolTip()
    seen, at = [b._three[0].copy()], page.play.at
    for box in (s.flat, s.sharp):
        box.click()
        assert not np.array_equal(b._three[0], seen[-1])
        seen.append(b._three[0].copy())
    assert page.play.at == at
    page.say(YES)
    assert not s.sharp.isChecked() and not s.flat.isChecked()  # as the person left them


def test_without_a_psf_there_is_nothing_to_deconvolve(opened, sided, monkeypatch):
    whole = MAKE["spines"]
    monkeypatch.setitem(MAKE, "spines", lambda *a: replace(q := whole(*a), sides=q.sides[:1], sides_made="The PSF could not be found in the images: too dark"))
    s = opened("spines").board.switches
    assert not s.sharp.isEnabled() and "too dark" in s.sharp.toolTip() and s.name == "averaged"


def test_a_spine_is_put_right_in_the_view_from_above(app, opened, sided):
    page = opened("spines")
    page.tools.open(True)
    b, q = page.board, page.play.q
    d, y, x = map(float, q.places[0])
    to = b.turn.there(*b._in_um(d, y + 3, x - 5)[1:])
    click(app, b.middle, to[1], to[0])
    assert page.play.place_of(0) == pytest.approx((d, y + 3, x - 5), abs=0.8)
    assert lines_at(page, b.middle) == pytest.approx((to[0] + 0.5, to[1] + 0.5), abs=1)
    back = b.turn.there(*b._in_um(d, y, x)[1:])
    drag(app, b.middle, (to[1], to[0]), (back[1], back[0]))
    assert page.play.place_of(0) == pytest.approx((d, y, x), abs=1.6)
    before = page.play.place_of(0)
    click(app, b.around, 10, 20), click(app, b.left, 20, 10)  # these two only show
    assert page.play.place_of(0) == before
    outside = b.turn.there(b._in_um(d, y, -20)[1], 1.0)  # what lies beside the image of the question
    if 0 <= outside[0] < b.middle.shape[1] and 0 <= outside[1] < b.middle.shape[0]:
        click(app, b.middle, outside[1], outside[0])
        assert page.play.place_of(0) == before


@pytest.mark.parametrize("size", ((1876, 960), (1228, 688), (760, 520)))
def test_the_views_have_room_in_large_and_small_windows(opened, sided, size):
    page = opened("spines", 1, size)
    b = page.board
    for _ in range(3):  # two marks, and whether one is missing
        QtWidgets.QApplication.processEvents()
        found = [w.geometry() for w in (*b.views, b.switches, b.ask, b.lut, b.keyboard) if w.isVisible()]
        for k, r in enumerate(found):
            assert b.rect().contains(r), (k, r, size)
            assert not any(r.intersects(other) for other in found[k + 1:]), (k, r, found)
        assert b.middle.width() >= 0.9 * (b.right.x() - b.apart - b.left.width() - b.apart // 2) or b.middle.shape[1] in (91, 221), size
        s = b.switches
        assert s.flat.width() >= s.flat.sizeHint().width(), size
        assert page.help.height() >= page.help.heightForWidth(page.help.width()), size
        page.say(YES, 3)
    page.back()
    for solid in (True, False):
        b.switches.turn()
        QtWidgets.QApplication.processEvents()
        assert b.in_3d == solid and page.help.height() >= page.help.heightForWidth(page.help.width()), size
        shown = [w.geometry() for w in ((b.model, b.model_words, b.round, b.round_words, b.right) if solid else b.views) if w.isVisible()] + [w.geometry() for w in (b.switches, b.ask, b.lut, b.keyboard) if w.isVisible()]
        assert not any(r.intersects(other) for k, r in enumerate(shown) for other in shown[k + 1:]) and all(b.rect().contains(r) for r in shown), size
        boxes = [w for w in b.switches.findChildren(QtWidgets.QAbstractButton) if w.isVisible()]
        assert len(boxes) == (6 if solid else 5) and all(w.width() >= w.sizeHint().width() and w.height() >= w.sizeHint().height() for w in boxes), size
    QtWidgets.QApplication.processEvents()
    before = [w.geometry() for w in (*b.views, b.switches, b.ask, b.lut)]
    page.tools.open(True)
    assert [w.geometry() for w in (*b.views, b.switches, b.ask, b.lut)] == before
    page.resize(1500, 900)
    QtWidgets.QApplication.processEvents()
    assert b.middle.shape == b._three[0].shape and b.turn.half == b._half(page.play.q.views)


def bright_at(view, place) -> float:
    """Mean brightness of the picture where this place, in cubes from the middle, is seen."""
    x, y = (view._drawn[:2] @ place + view._image.width() / 2).astype(int)
    return view._data[y - 2:y + 3, x - 2:x + 3].mean()


def test_a_spine_in_3d_can_be_turned_and_answered(opened, sided):
    page = opened("spines")
    b = page.board
    assert not b.in_3d and b.round is None  # nothing of it is loaded before somebody wants it
    QTest.keyClick(page, Key.Key_3)
    r = b.round
    assert b.in_3d and "Turn it" in page.help.text() and not any(v.isVisible() for v in (b.left, b.middle, b.around)) and r.isVisible() and b.right.isVisible()
    page.wait(lambda: r._image is not None)
    assert r.z_drawn == pytest.approx(0.108) and bright_at(r, r.place) > 120 > 3 * np.median(r._data)
    first, turn_ = r._data.copy(), r.turn.copy()
    on, left = r, QtCore.Qt.MouseButton.LeftButton
    QTest.mousePress(on, left, pos=QtCore.QPoint(100, 100)), QTest.mouseMove(on, QtCore.QPoint(160, 130))
    r.mouseMoveEvent(SimpleNamespace(position=lambda: QtCore.QPointF(160, 130), buttons=lambda: left))
    QTest.mouseRelease(on, left, pos=QtCore.QPoint(160, 130))
    page.wait(lambda: not np.array_equal(r._drawn, turn_))
    assert not np.array_equal(r._data[:len(first)], first) and bright_at(r, r.place) > 120  # the marker stays on the spine
    before, turned = r.place, r.turn.copy()
    b.switches.short_z.click()
    page.wait(lambda: r.z_drawn == 1)
    assert np.array_equal(r.turn, turned) and r.place is not before  # from the same side
    QTest.keyClick(page, Key.Key_E)
    assert page.play.at == 1 and b.in_3d and not np.array_equal(r.turn, turned)
    assert r._image is None  # never the marker of this mark on the picture of the one before
    page.wait(lambda: r._image is not None)
    confirm(page, 1), page.say(NO)
    assert b.in_3d and r.isVisible()  # is one missing? No mark is asked about
    page.wait(lambda: r.place is None)
    page.back()
    assert b.in_3d and r.isVisible()
    QTest.keyClick(page, Key.Key_3)
    assert not b.in_3d and not r.isVisible() and b.around.isVisible() and not r.timer.isActive()


def test_3d_has_the_contrast_of_the_page_and_rests_with_it(opened, sided):
    page = opened("spines")
    b = page.board
    b.switches.solid.click()
    page.wait(lambda: b.round._image is not None)
    first = b.round._data.copy()
    b.lut.auto.setChecked(False)
    b.lut._set_levels(0.0, 3.0 * look.WHITE)
    page.wait(lambda: b.round._data.shape == first.shape and b.round._data.mean() < 0.6 * first.mean())
    QTest.keyClick(page, Key.Key_H)
    page.wait(lambda: b.round.place is None)
    opened.records[0] = True
    page.wait(lambda: page.resting)
    page._show()
    assert not b.round.isVisible() and not b.round.timer.isActive()


def test_the_reconstruction_and_the_hologram_move_as_one(opened, sided):
    page = opened("spines")
    b = page.board
    b.switches.solid.click()
    m, r = b.model, b.round
    page.wait(lambda: m._image is not None and r._image is not None and b.model_words.text() == "Reconstruction")

    def same():
        ends = [(v._on_screen(v.turn[:2] @ v.place) - v.rect().center().toPointF()) for v in (m, r)]  # the spine is at the same place of both
        return m.isVisible() and m.size() == r.size() and np.array_equal(m.turn, r.turn) and m.zoom == r.zoom and m.moved == r.moved and (ends[0] - ends[1]).manhattanLength() < 2
    assert same()
    white = QtGui.QColor(theme.current().text).getRgb()[:3]

    def asked_at():
        """The colour of what is asked about, near its place."""
        x, y = m._on_screen(m._drawn[:2] @ m.place).toTuple()
        there = m._data[max(0, int(y) - 12):int(y) + 13, max(0, int(x) - 12):int(x) + 13].astype(int)
        return (np.ptp(there, axis=2) < 25) & (there.max(2) > 0.4 * max(white))
    assert asked_at().any()
    left, right = QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.MouseButton.RightButton
    for one, button in ((m, left), (r, left), (m, right), (r, right)):
        before = m.turn.copy(), QtCore.QPointF(m.moved)
        QTest.mousePress(one, button, pos=QtCore.QPoint(100, 100))
        one.mouseMoveEvent(SimpleNamespace(position=lambda: QtCore.QPointF(130, 112), buttons=lambda button=button: button))
        QTest.mouseRelease(one, button, pos=QtCore.QPoint(130, 112))
        assert same() and (not np.array_equal(m.turn, before[0]) if button == left else m.moved != before[1])
    for one, by in ((m, 240), (r, 360)):
        before = m.zoom
        one.wheelEvent(SimpleNamespace(angleDelta=lambda by=by: QtCore.QPoint(0, by), position=lambda: m._on_screen(m.turn[:2] @ m.place), accept=lambda: None))
        assert same() and m.zoom > before
    page.wait(lambda: np.array_equal(m._drawn, m.turn) and m._fine == pytest.approx(m.zoom * 0.92 * min(m.width() / m.extent[0], m.height() / m.extent[1])))
    assert asked_at().any()  # drawn anew, as fine as the screen shows it
    QTest.mouseDClick(r, left)
    assert same() and m.zoom < 1.5
    b.switches.short_z.click()
    page.wait(lambda: m.z_drawn == r.z_drawn == 1)
    assert same()


def test_an_older_question_and_the_other_games_have_no_3d(opened):
    for game in ("spines", "cells", "pose"):
        page = opened(game)
        QTest.keyClick(page, Key.Key_3)
        assert not page.board.in_3d and page.board.round is None and not page.board.switches.isVisible()


def test_marks_can_be_hidden(opened):
    page = opened("cells")
    many = len(page.board._items)
    QTest.keyClick(page, Key.Key_H)
    assert len(page.board._items) < many and page.hide_btn.isChecked()
    QTest.keyClick(page, Key.Key_H)
    assert len(page.board._items) == many
    QTest.keyClick(page, Key.Key_T)  # pressed shortly: until it is pressed again
    assert len(page.board._items) < many
    QTest.keyClick(page, Key.Key_T)
    assert len(page.board._items) == many
    QTest.keyPress(page, Key.Key_T)
    assert len(page.board._items) < many
    QTest.qWait(450)
    QTest.keyRelease(page, Key.Key_T)  # held down: only as long
    assert len(page.board._items) == many and not page.hide_btn.isChecked()


# ---------------------------------------------------------------------- the mouse
def at_pixel(view, y, x):
    """Where this pixel of the image is in the view."""
    p = view.glw.mapFromScene(view.vb.mapViewToScene(QtCore.QPointF(x + 0.5, y + 0.5)))
    return QtCore.QPoint(round(p.x()), round(p.y()))


def click(app, view, y, x):
    app.processEvents()
    at = at_pixel(view, y, x)
    QTest.mouseMove(view.glw.viewport(), at)
    QTest.mouseClick(view.glw.viewport(), QtCore.Qt.MouseButton.LeftButton, pos=at)


def test_missing_ones_are_clicked(app, opened):
    page = opened("spines")
    click(app, page.board.middle, *page.play.q.places[0, 1:])
    assert not page.play.added  # while it is asked whether a mark is one, a click means nothing
    confirm(page, 3)
    click(app, page.board.middle, 100, 100)
    ((at, mask),) = page.play.added
    assert np.allclose(at, (2, 100, 100), atol=0.6) and mask[2, 100, 100]
    page.back()
    click(app, page.board.around, 95, 30)  # this one has a mark
    assert not page.play.added
    click(app, page.board.around, 100, 100)  # all depths in one: the depth in which it is brightest
    ((at, _),) = page.play.added
    assert np.allclose(at, (2, 100, 100), atol=1.1)
    page.say(YES)
    page.wait(lambda: not page.desk.unsaved)
    (a,) = answers(opened.folder).values()
    assert len(a.added) == 1 and a.marks.max() == 4


def test_marks_that_were_not_asked_about_are_dashed_and_can_be_clicked(app, opened):
    page = opened("cells", images=1)

    def drawn():
        """{colour: corners} of the outlines in one picture."""
        return {item.opts["pen"].color().name().lower(): len(item.xData) for view, item in page.board._items if view is page.board.left}
    accent = theme.current().accent.lower()
    page.say(YES)
    whole = drawn()[accent]  # of the second mark, which is asked about now
    assert "dashed" not in page.help.text()
    page.say(NO)
    assert 0.2 * whole < drawn()[accent] < 0.7 * whole and len(drawn()) == 3 and "dashed" in page.help.text()  # the third one
    click(app, page.board.left, 95, 50)
    page.say(YES)
    page.wait(lambda: not page.desk.unsaved)
    (a,) = answers(opened.folder).values()
    assert np.array_equal(a.marks == 3, cells().marks == 3) and not a.left_out.any()
    page = opened("spines", images=1)
    confirm(page, 3)
    assert "dashed" not in page.help.text()


# ---------------------------------------------------------------------- "Feeling adventurous?"
def drag(app, view, *path):
    """With the left button held down, from one (line, pixel) to the next."""
    app.processEvents()
    on, left = view.glw.viewport(), QtCore.Qt.MouseButton.LeftButton
    QTest.mousePress(on, left, pos=at_pixel(view, *path[0]))
    for a, b in zip(path, path[1:]):
        for t in np.linspace(0.25, 1, 4):
            QTest.qWait(12)  # pyqtgraph leaves out what comes faster than 100 times in a second
            QTest.mouseMove(on, at_pixel(view, *(np.array(a) + t * np.subtract(b, a))))
    QTest.mouseRelease(on, left, pos=at_pixel(view, *path[-1]))
    app.processEvents()


def turn(view, by):
    """The wheel. by: 120 is one step up."""
    at = QtCore.QPointF(view.glw.viewport().rect().center())
    ev = QtGui.QWheelEvent(at, view.glw.viewport().mapToGlobal(at), QtCore.QPoint(), QtCore.QPoint(0, by), QtCore.Qt.MouseButton.NoButton,
                           QtCore.Qt.KeyboardModifier.NoModifier, QtCore.Qt.ScrollPhase.NoScrollPhase, False)
    QtWidgets.QApplication.sendEvent(view.glw.viewport(), ev)


def test_only_who_feels_adventurous_can_change_an_outline(app, opened):
    page = opened("cells")
    left, before = page.board.left, page.play.outline_of(0).copy()
    click(app, left, 30, 30), drag(app, left, (30, 30), (36, 36)), turn(left, 120)
    for key in (Key.Key_B, Key.Key_Plus, Key.Key_Minus, Key.Key_Z):
        QTest.keyClick(page, key)
    assert np.array_equal(page.play.outline_of(0), before) and not page.play.can_go_back and not page.board.drawing
    assert page.tools.open_btn.isVisible() and page.tools.open_btn.text() == "Feeling adventurous?" and not page.tools.draw_btn.isVisible()
    page.tools.open_btn.click()
    click(app, left, 31, 28)
    assert page.play.is_changed(0) and page.play.said[0] < 0 and page.play.at == 0  # this is no answer
    assert page.play.place_of(0)[1:] == pytest.approx((31, 28), abs=0.6) and page.tools.reset_btn.isEnabled()
    QTest.keyClick(page, Key.Key_Z)
    assert not page.play.is_changed(0) and not page.tools.reset_btn.isEnabled()
    page.say(YES), page.say(YES), page.say(YES)
    page.wait(lambda: page.play is not None)
    assert page.tools.is_open  # until somebody closes them
    page.tools.close_btn.click()
    assert not page.tools.is_open and page.board.left.vb.on_drag is None
    page.choose("pose")
    QTest.keyClick(page, Key.Key_A)
    assert not page.tools.is_open and not page.tools.isVisible()  # a click puts a body part right anyway


def test_an_outline_is_moved_and_resized(app, opened):
    page = opened("cells")
    QTest.keyClick(page, Key.Key_A)
    b, play = page.board, page.play
    before = play.outline_of(0).copy()
    drag(app, b.right, (30, 30), (36, 27))
    assert np.array_equal(play.outline_of(0), np.roll(before, (6, -3), (0, 1))) and play.at == 0
    for key in (Key.Key_Left, Key.Key_Left, Key.Key_Up):
        QTest.keyClick(page, key, QtCore.Qt.KeyboardModifier.ShiftModifier)
    moved = np.roll(before, (5, -5), (0, 1))
    assert np.array_equal(play.outline_of(0), moved) and play.at == 0
    turn(b.middle, 60)
    assert np.array_equal(play.outline_of(0), moved)  # half a step of a fine wheel
    turn(b.middle, 60), QTest.keyClick(page, Key.Key_Plus), page.tools.enlarge_btn.click()
    larger = play.outline_of(0).copy()
    assert larger.sum() > 1.5 * moved.sum() and (larger & moved).sum() == moved.sum()
    turn(b.middle, -240), QTest.keyClick(page, Key.Key_Minus)
    assert np.array_equal(play.outline_of(0), moved)
    for _ in range(3):  # the size, the arrow keys, the mouse
        page.back()
    assert np.array_equal(play.outline_of(0), before) and not play.can_go_back
    page.say(YES), page.say(NO)
    click(app, b.left, 32, 32)  # now one of those that were confirmed
    assert play.corrected == 0 and not play.added
    drag(app, b.left, (30, 30), (33, 30)), drag(app, b.left, (5, 5), (15, 15))  # where none is, nothing moves
    assert np.array_equal(play.outline_of(0), np.roll(before, 3, 0)) and not play.added
    page.say(YES)
    page.wait(lambda: not page.desk.unsaved)
    (a,) = answers(opened.folder).values()
    assert np.array_equal(a.marks == 1, np.roll(before, 3, 0)) and a.how.tolist() == [files.MOVED, 0]


def test_a_better_outline_is_drawn(app, opened):
    page = opened("cells")
    page.tools.open(True)
    QTest.keyClick(page, Key.Key_B)
    assert page.tools.draw_btn.isChecked() and page.board.drawing and "one stroke" in page.help.text()
    QTest.keyClick(page, Key.Key_Escape)
    assert not page.tools.draw_btn.isChecked() and not page.board.drawing and "one stroke" not in page.help.text()
    page.tools.draw_btn.click()
    drag(app, page.board.middle, (20, 20), (20, 40), (40, 40), (40, 20), (21, 20))  # in one stroke
    assert not page.tools.draw_btn.isChecked() and page.play.at == 0 and page.play.is_changed(0)
    mask = page.play.outline_of(0)
    assert mask[22:39, 22:39].all() and mask.sum() == pytest.approx(20 * 20, rel=0.12)
    page.tools.draw_btn.click()
    for at in ((25, 25), (25, 35), (35, 35), (35, 25)):  # corner by corner
        click(app, page.board.middle, *at)
    on, left, at = page.board.middle.glw.viewport(), QtCore.Qt.MouseButton.LeftButton, at_pixel(page.board.middle, 35, 25)
    QTest.mouseDClick(on, left, pos=at), QTest.mouseRelease(on, left, pos=at)
    assert page.play.outline_of(0).sum() == pytest.approx(100, rel=0.3) and not page.board.drawing


def test_the_place_of_a_spine_is_put_right_in_the_pictures(app, opened):
    page = opened("spines")
    page.tools.open(True)
    d, y, x = map(float, page.play.q.places[0])
    before = page.play.outline_of(0)
    QTest.keyClick(page, Key.Key_V)
    larger = page.play.outline_of(0).sum()
    QTest.keyClick(page, Key.Key_C)
    assert larger > before.sum() and np.array_equal(page.play.outline_of(0), before)
    assert page.board.middle.picture == d
    click(app, page.board.right, y + 1, x - 2)  # one depth after
    assert page.play.place_of(0) == pytest.approx((d + 1, y + 1, x - 2), abs=0.6) and page.play.at == 0
    assert page.board.middle.picture == d + 1  # it is always shown in the middle
    drag(app, page.board.middle, (y, x), (y + 4, x))
    assert page.play.place_of(0) == pytest.approx((d + 1, y + 5, x - 2), abs=0.6)
    confirm(page, 3)
    drag(app, page.board.around, (y + 5, x - 2), (y + 5, x + 3))  # at the end, any of them
    assert page.play.place_of(0) == pytest.approx((d + 1, y + 5, x + 3), abs=1) and not page.play.added


def outlines(page, view) -> list:
    return [item for v, item in page.board._items if v is view and isinstance(item, pg.PlotDataItem) and item.opts["connect"] == "pairs" and item.opts["shadowPen"] is None]


def test_a_spine_that_is_missing_is_clicked_drawn_and_removed(app, opened):
    page = opened("spines")
    b = page.board
    assert not outlines(page, b.middle)  # nobody has asked for the tools
    page.tools.open(True)
    assert outlines(page, b.middle)
    confirm(page, 3)
    d, y, x = MISSED
    click(app, b.around, y, x)
    assert [abs(at[0] - d) <= 1 for at, _ in page.play.added] == [True] and page.play.corrected == 3 and len(outlines(page, b.around)) == 4
    page.tools.open(False)
    assert len(outlines(page, b.around)) == 1  # what was added keeps its outline
    page.tools.open(True)
    QTest.keyClick(page, Key.Key_X)
    assert not page.play.added and len(outlines(page, b.around)) == 3
    QTest.keyClick(page, Key.Key_B)
    drag(app, b.right, (y - 3, x - 3), (y - 3, x + 3), (y + 3, x + 3), (y + 3, x - 3), (y - 2, x - 3))  # in one stroke, in the next depth
    ((at, mask),) = page.play.added
    assert at == pytest.approx((b.right.picture, y, x), abs=1) and mask[b.right.picture].sum() == pytest.approx(36, rel=0.4)


def test_an_outline_is_put_right_in_the_view_from_above(app, opened, sided):
    page = opened("spines")
    b = page.board
    page.tools.open(True)
    (item,) = outlines(page, b.middle)
    across, along = lines_at(page, b.middle)
    assert abs(item.xData.mean() - across) < 3 and abs(item.yData.mean() - along) < 3  # it is turned with the view
    page.tools.draw_btn.click()
    drag(app, b.middle, *((along + j, across + i) for j, i in ((-6, -6), (-6, 6), (6, 6), (6, -6), (-5, -6))))
    q, (d, y, x) = page.play.q, page.play.place_of(0)
    mask = page.play.outline_of(0)[round(d)]
    assert (y, x) == pytest.approx(q.places[0][1:], abs=1.5) and mask.sum() * q.um[0] * q.um[1] == pytest.approx((12 * sideviews.GRID) ** 2, rel=0.35)


def test_a_recording_that_starts_ends_the_drawing(app, opened):
    page = opened("cells")
    page.tools.open(True)
    page.tools.draw_btn.click()
    opened.records[0] = True
    page.wait(lambda: page.resting)
    before = page.play.outline_of(0).copy()
    page._put_right(lambda play: play.resize(3))
    assert not page.board.drawing and np.array_equal(page.play.outline_of(0), before)


def test_the_edge_of_the_pupil_is_clicked(app, opened):
    page = opened("pose")
    b = page.board
    assert "edge of the pupil" in page.title.text() and b.left.isHidden() and b.around.isHidden() and page.trace.isHidden()
    page.say(NO)
    for to in np.radians((0, 70, 140, 210, 280)):
        assert not page.answers.keys[YES].isVisible() or not page.answers.keys[YES].isEnabled() or page.play.ellipse() is not None
        click(app, b.middle, 90 + 24 * np.sin(to), 160 + 24 * np.cos(to))
    assert page.play.ellipse()[2] == pytest.approx(48, abs=2)
    page.say(YES)
    assert "snout" in page.title.text() and page.play.stage == "click"
    page.say(UNSURE)
    page.wait(lambda: not page.desk.unsaved)
    (a,) = answers(opened.folder).values()
    assert a.said.tolist() == [YES] * 12 + [UNSURE] and np.allclose(a.places[:12].mean(0), (90, 160), atol=1)


# ---------------------------------------------------------------------- the window
def places(page):
    app = QtWidgets.QApplication.instance()
    app.processEvents()
    shown = (*page.board.views[:3], page.board.lut, *page.answers.keys.values(), page.title, page.which, page.back_btn, page.skip_btn)
    return [QtCore.QRect(w.mapTo(page, QtCore.QPoint(0, 0)), w.size()) for w in shown if w.isVisible()]


@pytest.mark.parametrize("size", ((1876, 960), (1228, 688), (760, 520)))
@pytest.mark.parametrize("game", GAMES)
def test_everything_has_room_in_large_and_small_windows(opened, game, size):
    page = opened(game, 1, size)
    for what in (YES, NO):
        found = places(page)
        for r in found:
            assert page.rect().contains(r), (r, size)
        for k, r in enumerate(found):
            assert not any(r.intersects(other) for other in found[k + 1:]), (r, found)
        assert min(r.width() for r in found[:2]) > 100
        words = [*page.answers.words.values(), page.board.lut.auto, page.board.lut.full_btn]
        assert all(b.width() >= b.minimumSizeHint().width() for b in words if b.isVisible()), size
        page.say(what)


def test_the_contrast_stands_below_the_right_picture_and_is_as_wide(opened):
    page = opened("cells", 1, (1876, 960))
    b = page.board
    left, middle, right, around, lut, trace, ask = (w.geometry() for w in (b.left, b.middle, b.right, b.around, b.lut, b.trace, b.ask))
    assert left.width() == middle.width() == ask.width() and abs(right.width() - left.width()) < 3
    assert lut.left() == right.left() == trace.left() and abs(lut.width() - right.width()) < 3 and lut.top() > trace.bottom() > right.bottom()
    assert around.left() == left.left() and 0.6 < around.width() / left.width() < 0.9 and around.top() == ask.top() == trace.top()


def test_nothing_moves_while_the_marks_of_an_image_are_asked(opened):
    page = opened("cells")
    before = places(page)
    page.say(YES)
    assert places(page) == before


@pytest.mark.parametrize("sizes", (False, True))
@pytest.mark.parametrize("size", ((1876, 960), (1500, 900), (1228, 688), (1000, 600)))
def test_there_is_room_for_the_shapes_and_the_pictures_stay_where_they_are(opened, size, sizes):
    page = opened("spines", 1, size)
    sizes = sizes and size[1] >= 800  # in a low window they are only shown below the mouse
    if not sizes:
        assert page.shapes.scale.isVisible() == (size[1] >= 800)
        page.shapes.show_sizes(False)
        page.board.lay_out()
    app, b = QtWidgets.QApplication.instance(), page.board
    app.processEvents()
    before = [v.geometry() for v in b.views]
    page.say(YES, 0), page.say(YES, 0), page.say(YES, 0)
    app.processEvents()
    assert page.play.stage == "missing" and all((v.geometry().topLeft() - r.topLeft()).manhattanLength() <= 1 and abs(v.height() - r.height()) <= 1 for v, r in zip(b.views, before))
    page.back()
    app.processEvents()
    inside = [QtCore.QRect(w.mapTo(b.ask, QtCore.QPoint(0, 0)), w.size()) for w in (*page.shapes.buttons, page.shapes.scale, *page.shapes.others.values(), page.skip_btn, page.title) if w.isVisible()]
    assert page.shapes.scale.isVisible() == sizes
    assert all(b.ask.rect().contains(r) for r in inside) and not any(r.intersects(o) for k, r in enumerate(inside) for o in inside[k + 1:]), inside
    for button, shape in zip(page.shapes.buttons, SPINE_SHAPES):
        assert button.width() >= button.fontMetrics().horizontalAdvance(shape.name) and button.height() >= button.layout().sizeHint().height(), shape.name


@pytest.mark.parametrize("size", ((1876, 960), (1228, 688), (760, 520)))
@pytest.mark.parametrize("game", ("spines", "cells"))
def test_nothing_moves_when_the_tools_open_and_there_is_room_for_them(opened, game, size):
    page = opened(game, 1, size)
    before = places(page)
    page.tools.open(True)
    assert places(page) == before
    tools = [b for b in page.tools.currentWidget().findChildren(QtWidgets.QPushButton) if b.isVisible()]
    assert len(tools) == 6
    rects = [QtCore.QRect(b.mapTo(page, QtCore.QPoint(0, 0)), b.size()) for b in tools]
    for b, r in zip(tools, rects):
        assert page.board.geometry().contains(r) and (not b.text() or b.width() >= b.minimumSizeHint().width()), (b.text(), r, size)
        assert not any(r.intersects(other) for other in before), (b.accessibleName(), r, [o for o in before if r.intersects(o)])
    assert not any(a.intersects(b) for a, b in zip(rects, rects[1:]))


def test_the_page_says_why_there_is_no_image(opened):
    page = opened("cells", 0)
    page.wait(lambda: page.note.isVisible() and page.desk.looked)
    page._show_state()
    assert "0 images are waiting for you" in page.state.text() or "no image" in page.why.text().lower(), (page.state.text(), page.why.text())


def test_while_something_is_recorded_the_game_rests(opened):
    page = opened("cells", 4)
    QTest.keyClick(page, Key.Key_Right)
    play, at = page.play, page.play.at
    opened.records[0] = True
    QTest.keyClick(page, Key.Key_Right)  # before the page has seen it
    page.wait(lambda: page.note.isVisible())
    assert "records" in page.why.text() and not page.board.isVisible() and not page.state.isVisible()
    for key in (Key.Key_Right, Key.Key_Return, Key.Key_S, Key.Key_H):
        QTest.keyClick(page, key)
    assert page.play is play and play.at == at and not page.hide_btn.isChecked()
    page.desk.give(play.q, play.answer("Anna"))  # what was answered just before is saved afterwards
    page.wait(lambda: page.desk.resting)
    assert page.desk.unsaved == 1 and not answers(opened.folder)
    opened.records[0] = False
    page.wait(lambda: page.board.isVisible() and not page.desk.unsaved)
    assert page.play is play and not page.note.isVisible() and len(answers(opened.folder)) == 1  # it goes on where it was
    QTest.keyClick(page, Key.Key_Right)
    assert play.at != at or play.stage != "mark"


def test_behind_another_page_the_game_rests(opened):
    page = opened("cells", 2)
    play = page.play
    page.hide()
    assert not page.desk._shown and not page.timer.isActive()
    page.show()
    assert page.start.isVisible() and not page.desk._shown and not page.board.isVisible()
    assert "image 1 of 20" in page.start.begun["cells"].text()
    page.choose("cells")
    assert page.desk._shown and page.timer.isActive() and page.play is play


def test_quests_opens_with_a_button_for_each_quest(app, tmp_path):
    for game, make in MAKE.items():
        files.write(tmp_path / "nas", make("S0__000", "rig-0"))
    desk = Desk(tmp_path / "nas", start=tmp_path / "start", rests=lambda: False, networks_here=tmp_path / "networks")
    page = QuestsPage("Anna", desk)
    try:
        page.resize(1500, 900)
        page.show()
        app.processEvents()
        buttons = page.start.buttons
        rects = [QtCore.QRect(b.mapTo(page, QtCore.QPoint(0, 0)), b.size()) for b in buttons.values()]
        assert list(buttons) == ["spines", "cells", "pose"] and len({r.y() for r in rects}) == len({r.size().toTuple() for r in rects}) == 1
        assert abs(rects[1].center().x() - page.rect().center().x()) <= 2 and abs(rects[0].left() - (page.width() - rects[2].right())) <= 3
        assert not page.board.isVisible() and page.options_btn.isVisible() and not page.start_btn.isVisible()
        for key in (Key.Key_Right, Key.Key_Q, Key.Key_S):
            QTest.keyClick(page, key)  # there is nothing to answer yet
        page._tick()
        assert desk.game == "" or not desk._shown  # nothing is looked up before a quest is chosen
        assert page.play is None
        QTest.mouseClick(buttons["pose"], QtCore.Qt.MouseButton.LeftButton)
        wait(app, lambda: page.play is not None)
        assert page.play.pose and page.board.isVisible() and buttons["pose"].accessibleName() in page.name.text()
        play = page.play
        page.start_btn.click()
        assert page.start.isVisible() and page.start.begun["pose"].text() and not page.start.begun["cells"].text()
        QTest.mouseClick(buttons["pose"], QtCore.Qt.MouseButton.LeftButton)
        assert page.play is play  # the round goes on
        page.start_btn.click()
        QTest.mouseClick(buttons["spines"], QtCore.Qt.MouseButton.LeftButton)
        wait(app, lambda: page.play is not None)
        assert page.play.q.game == "spines"
    finally:
        page.close()
        page.end()


def test_the_keys_of_the_picture_can_be_clicked(opened):
    page = opened("spines")
    k, left = page.board.keyboard, QtCore.Qt.MouseButton.LeftButton

    def click(key):
        QTest.mouseClick(k, left, pos=k.places()[key].center().toPoint())
    click("E")
    assert page.play.at == 1 and page.play.answer("Anna").spine_shapes[0] == 2
    click(BACK)
    assert page.play.at == 0
    click("T")
    assert page.hide_btn.isChecked()
    click("T")
    assert not page.hide_btn.isChecked()
    click("S")  # has no meaning
    assert page.play.at == 0
    first = page.play.q.name
    click(SPACE)
    page.wait(lambda: page.play is not None and page.play.q.name != first)


def test_the_options_show_everything(opened):
    page = opened("spines")
    page._open_options()
    o = page.options
    page._show_state()  # it comes every second and can bring a longer text: the layout follows a moment later
    page.wait(lambda: o.network.height() >= o.network.heightForWidth(o.network.width()))
    seen = [w for w in (o.who, o.of_all, o.of_mine, o.network) if w.isVisible()]
    rects = [QtCore.QRect(w.mapTo(o, QtCore.QPoint(0, 0)), w.size()) for w in seen]
    assert len(seen) == 4 and all(o.rect().contains(r) for r in rects) and not any(r.intersects(t) for k, r in enumerate(rects) for t in rects[k + 1:])
    o.close()


def test_who_plays_and_whose_images(opened, tmp_path):
    page = opened("cells", 2)
    page.options.who.setText("Bea B.")
    page.options.who.editingFinished.emit()
    page.wait(lambda: page.play is not None and page.desk.me == "Bea-B")
    for _ in range(3):
        page.say(YES)
    page.wait(lambda: not page.desk.unsaved)
    assert len(list(opened.folder.rglob("*.Bea-B.npz"))) == 1
    page.wait(lambda: page.desk.shares())
    page.options.shares.set_shares(page.desk.shares())
    assert page.options.shares.rowCount() == 2
    page.options.of_mine.click()
    page.options.folder.setText(str(tmp_path / "mine"))
    page.options.changed.emit()
    assert page.desk.own_folder == str(tmp_path / "mine") and not page.options.folder_field.isHidden()


# ---------------------------------------------------------------------- in the windows
def test_a_window_opens_without_loading_the_page():
    code = "import sys, pyris.gui.main_window, pyris.gui.twophoton.window; print(*[m for m in sys.modules if m.startswith(('pyris.gui.quests', 'pyris.engine.quests'))])"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0 and done.stdout.split() == ["pyris.gui.quests", "pyris.gui.quests.place"], done.stdout + done.stderr


def test_the_page_is_not_loaded_while_something_is_recorded(app, monkeypatch):
    """That takes a moment, in which the window would not look after the recording."""
    records, ended = [True], []
    monkeypatch.setattr("pyris.gui.quests.place.helpers.recording", lambda: records[0])
    monkeypatch.setattr(QuestsPlace, "AGAIN_MS", 20)
    place = QuestsPlace(SimpleNamespace(cfg={}, engine=SimpleNamespace(_msg=lambda *_: None), closed=SimpleNamespace(connect=ended.append)))
    place.show()
    wait(app, lambda: place.why is not None)
    words = [s.text() for s in place.findChildren(theme.Status)]
    for _ in range(10):
        app.processEvents()
        time.sleep(0.01)
    assert place.page is None and words == ["This computer records: Quests opens when it has ended."]
    place.hide(), place.show()  # another look at the page changes nothing
    records[0] = False
    wait(app, lambda: place.page is not None and place.page.isVisible())
    assert place.why is None and len(ended) == 1
    ended[0]()
    place.close()


@pytest.mark.parametrize("camera, listed", (("simulated", 0), ("pco", 1)))
def test_only_recordings_of_real_devices_come_into_the_list(tmp_path, monkeypatch, camera, listed):
    added = []
    monkeypatch.setattr(sources.Entries, "add", lambda self, *a: added.append(a))
    engine = SimpleNamespace(cfg={"hardware": {"camera": camera}, "_name": "rig-a"}, recordings=[])
    monkeypatch.setattr("pyris.gui.quests.place.rig_name", lambda cfg: "rig-a")
    f = Finished(engine)
    f.look()
    engine.recordings.append({"folder": str(tmp_path), "base": "S1-T1", "mouse": "M1"})
    f.look(), f.look()
    assert added == [("rig-a", str(tmp_path), "S1-T1", "M1")] * listed


# ---------------------------------------------------------------------- is a spine missing?
def test_the_choices_and_the_shapes_stay_when_it_is_asked_what_is_missing(app, opened, sided):
    page = opened("spines")
    b, s = page.board, page.board.switches
    confirm(page, 3)
    assert page.play.stage == "missing" and s.isVisible() and b.around.isHidden() and page.shapes.isVisible()
    assert not any(s.geometry().intersects(v.geometry()) for v in b.views if v.isVisible())
    assert not any(button.isEnabled() for button in page.shapes.buttons) and page.shapes.others[NO].isHidden() and "missing" in page.shapes.others[YES].text()
    before = b._images.copy()
    s.sharp.setChecked(False)
    assert not np.array_equal(before, b._images) and b._images.shape == before.shape
    QTest.keyClick(page, Key.Key_3)
    page.wait(lambda: b.round.isVisible() and b.right.isVisible() and b.left.isHidden())
    d, y, x = MISSED
    b.turn_depth(d - b._depth)
    click(app, b.right, y, x)
    assert len(page.play.added) == 1 and b.model.chosen == 4 and "which shape" in page.which.text() and page.shapes.buttons[0].isEnabled()
    QTest.keyClick(page, Key.Key_3)
    assert b.left.isVisible() and b.round.isHidden() and s.isVisible()


def test_a_missing_spine_gets_its_shape(app, opened):
    page = opened("spines")  # images with nothing around them have it too
    confirm(page, 3)
    QTest.keyClick(page, Key.Key_E)  # of which one?
    assert page.play.stage == "missing" and not page.play.added
    click(app, page.board.around, *MISSED[1:])
    assert page.board.keyboard.names["E"] == "Mushroom" and page.board.keyboard.names["F"] == "None missing"
    QTest.keyClick(page, Key.Key_E)
    QTest.keyClick(page, Key.Key_W)
    assert "thin" in page.which.text() and page.play.shape_of(3) == 1
    QTest.keyClick(page, Key.Key_Backspace)
    assert page.play.shape_of(3) == NOT_ASKED and len(page.play.added) == 1
    page.shapes.buttons[2].click()
    name = page.play.q.name
    QTest.keyClick(page, Key.Key_F)
    page.wait(lambda: name in answers(opened.folder))
    a = answers(opened.folder)[name]
    assert a.spine_shapes.tolist() == [1, 1, 1, 2] and a.whole


def test_the_shape_goes_with_a_spine_that_was_added():
    p = Play(spines(), ask_shape=True)
    for _ in range(3):
        p.say(YES, 0)
    p.name_shape(3)  # none was clicked
    p.click(*MISSED)
    p.name_shape(3)
    p.click(0, 100, 20)
    p.name_shape(2)
    p.put(*MISSED)
    assert p.corrected == 3
    p.remove()
    assert [p.shape_of(k) for k in range(5)] == [0, 0, 0, 2, NOT_ASKED] and len(p.added) == 1
