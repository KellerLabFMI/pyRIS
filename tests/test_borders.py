"""Borders between panels: dragged with the mouse, kept in the profile, and every part comes back to its old place and size."""

import pytest
from test_detach import start  # noqa: F401

from pyris.gui.borders import SIDE, UP, Borders, shared


def test_the_rest_is_shared_in_proportion_within_the_limits():
    big = 10000
    assert shared(900, [(1, 0, big), (1, 0, big)]) == [450, 450]
    assert shared(901, [(3, 0, big), (2, 0, big)]) == [541, 360]
    assert shared(900, [(1, 500, big), (1, 0, big), (1, 0, big)]) == [500, 200, 200]  # one needs more than its share
    assert shared(900, [(1, 0, 100), (1, 0, big), (1, 0, big)]) == [100, 400, 400]  # one may not have it
    assert shared(100, [(1, 80, big), (1, 80, big)]) == [80, 80]  # too little for both: Qt decides


def _drag(b, i, by):
    """The mouse takes the border before widget i."""
    from PySide6 import QtCore
    from PySide6.QtTest import QTest
    h = b.handle(i)
    at = h.rect().center()
    left = QtCore.Qt.MouseButton.LeftButton
    QTest.mousePress(h, left, pos=at)
    # a line follows the mouse; the panels change once it is let go
    to = h.mapToParent(at) + (QtCore.QPoint(by, 0) if b.orientation() == SIDE else QtCore.QPoint(0, by))
    QTest.mouseMove(h, h.mapFromParent(to))
    QTest.mouseRelease(h, left, pos=h.mapFromParent(to))


def _places(w):
    """Where every part is on its page, of those on the screen. The bars above the page may change their height at any time."""
    return {k: (*p.mapTo(p.part_page, p.rect().topLeft()).toTuple(), p.width(), p.height()) for k, p in w.detach.keys.items() if p.isVisibleTo(w)}


def _settled(w, want=None):
    """The places once nothing moves any more, or once they are what they should be. On a busy computer that takes longer than any fixed time."""
    last, same = None, 0
    for _ in range(400):
        w.pump(0.025)
        now = _places(w)
        same = same + 1 if now == last else 0
        if now == want or want is None and same >= 24 or same >= 80:
            break
        last = now
    return now


def _borders(page):
    """Those that are on the screen: (Borders, number of the widget behind it)."""
    all_ = page.findChildren(Borders) + [page] * isinstance(page, Borders)
    return [(b, i) for b in all_ for i in range(1, b.count()) if b.isVisible() and b.handle(i).isVisible()]


@pytest.mark.parametrize("two_photon", [False, True])
def test_every_part_comes_back_to_its_place_and_size(start, two_photon):
    w = start(two_photon=two_photon)
    w.detach.find()
    dragged = 0
    for i, page in enumerate(list(w.detach.page_parts)):
        if w.PAGES[i] in w.page_list.locked:
            continue
        w.show_page(w.PAGES[i])
        _settled(w)  # some panels get other words, and with them another height
        for n, (b, k) in enumerate(_borders(page)):
            _drag(b, k, 37 if n % 2 else -29)
            dragged += bool(b.moved())
        before = _settled(w)
        parts = [p for p in w.detach.keys.values() if p.part_page is page and p is not page and p.isVisibleTo(w)]
        for part in parts:  # one after the other
            w.detach.take_out(part)
            win = part.window()
            win.resize(win.width() + 150, win.height() + 80)
            w.pump(0.03)
            w.detach.put_back(part)
            assert _settled(w, before) == before, part.part_key
        for part in parts:  # all at once, back in the same order, and the main window has another size meanwhile
            w.detach.take_out(part)
        w.resize(1800, 1050)
        w.pump(0.05)
        w.resize(1700, 1000)
        for part in parts:
            w.detach.put_back(part)
        assert _settled(w, before) == before, w.PAGES[i]
    assert dragged > 5


def test_a_border_moves_with_the_mouse_and_a_double_click_brings_it_back(start):
    from PySide6 import QtCore
    from PySide6.QtTest import QTest
    w = start()
    columns = w.pages.widget(0)
    usual = columns.sizes()
    assert usual[0] == 490
    _drag(columns, 1, 110)
    w.pump(0.05)
    assert columns.sizes() == [600, usual[1] - 110] and columns.moved() == [600, 0]
    w.resize(1800, 1000)  # a column keeps its size, the images get the rest
    w.pump(0.05)
    assert columns.sizes() == [600, usual[1] - 10]
    w.resize(1700, 1000)
    images = w.panels[0].parentWidget()
    assert images.sizes()[0] == images.sizes()[1]
    _drag(images, 1, 80)
    one, two = images.sizes()
    assert one - two == 160
    _drag(columns, 1, -3000)  # not narrower than what is in it
    assert columns.sizes()[0] == 490
    for b in (columns, images):
        QTest.mouseDClick(b.handle(1), QtCore.Qt.MouseButton.LeftButton)
        assert b.moved() == []
    w.pump(0.05)
    assert columns.sizes() == usual and images.sizes()[0] == images.sizes()[1]


def test_the_others_get_the_space_of_a_part_that_is_out_or_hidden(start):
    w = start()
    w.detach.find()
    images = w.panels[0].parentWidget()
    _drag(images, 1, 100)
    before = images.sizes()
    w.detach.take_out(w.panels[0])
    w.pump(0.05)
    assert images.sizes()[0] == 150 and sum(images.sizes()) == sum(before)
    w.detach.take_out(w.panels[1])
    w.pump(0.05)
    assert sum(images.sizes()) == sum(before), images.sizes()  # with both out there is no hole
    w.detach.all_back()
    w.pump(0.05)
    assert images.sizes() == before
    w.panels[0].hide()
    w.pump(0.05)
    assert images.sizes()[1] == images.width()
    w.panels[0].show()
    w.pump(0.05)
    assert images.sizes() == before


def test_a_size_that_the_page_changes_while_a_part_is_out_stays(start):
    w = start(two_photon=True)
    w.detach.find()
    tour = w.tour
    tour.show()
    w.pump(0.05)
    w.detach.take_out(tour)
    tour.setFixedHeight(190)
    w.detach.put_back(tour)
    assert (tour.minimumHeight(), tour.maximumHeight()) == (190, 190) and tour.maximumWidth() > 10000


def test_the_profile_keeps_the_borders(start):
    from pyris.engine import profiles
    w = start()
    kept = profiles.comparable(profiles.snapshot(w.cfg))
    w.detach.store()
    assert w.cfg["display"]["borders"] == [] and profiles.comparable(profiles.snapshot(w.cfg)) == kept
    columns, images = w.pages.widget(0), w.panels[0].parentWidget()
    _drag(columns, 1, 60)
    _drag(images, 1, 90)
    w.pump(0.05)
    sizes = columns.sizes(), images.sizes()
    w.detach.store()
    assert [x["border"] for x in w.cfg["display"]["borders"]] == ["Acquire, columns", "Acquire, images"]
    # of a page that this setup has not: stays as it is. Spoiled by hand: does no harm
    w.cfg["display"]["borders"] += [{"border": "Other, columns", "sizes": [300, 0]}, {"border": "Optics, columns", "sizes": "x"}, 5]
    profiles.save("borders", w.cfg, {})
    w._may_close = True
    w.close()
    w = start("borders")
    assert (w.pages.widget(0).sizes(), w.panels[0].parentWidget().sizes()) == sizes
    w.detach.store()
    assert [x["border"] for x in w.cfg["display"]["borders"]] == ["Acquire, columns", "Acquire, images", "Other, columns"]


def test_the_profile_keeps_the_borders_of_a_page_that_is_made_when_it_is_opened(start):
    from pyris.engine import profiles
    w = start()
    w.show_page("Stim")
    w.pump(0.1)
    usual = w.stim.columns.sizes()
    _drag(w.stim.columns, 1, 70)
    w.pump(0.05)
    sizes = w.stim.columns.sizes()
    assert sizes[0] == usual[0] + 70 == 370
    w.detach.store()
    profiles.save("stim", w.cfg, {})
    w._may_close = True
    w.close()
    w = start("stim")
    assert not w.stim.made
    w.detach.store()  # not lost while the page was not opened
    assert [x["border"] for x in w.cfg["display"]["borders"]] == ["Stim, columns"]
    w.show_page("Stim")
    w.pump(0.1)
    assert w.stim.columns.sizes() == sizes


def test_a_low_window_takes_from_the_fixed_ones_first():
    from test_detach import _app
    app = _app()
    from PySide6 import QtWidgets
    b = Borders(UP, "rows")
    images = b.add(QtWidgets.QWidget(), share=1)
    b.add(QtWidgets.QWidget(), 200, least=80)
    images.setMinimumHeight(300)
    b.resize(400, 700)
    b.show()
    app.processEvents()
    assert b.sizes() == [492, 200]
    b.resize(400, 440)
    assert b.sizes() == [300, 132]
    b.resize(400, 700)
    assert b.sizes() == [492, 200]
    b.close()
