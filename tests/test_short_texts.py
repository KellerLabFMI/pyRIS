"""A text takes at most two lines in any width; the symbol "i" shows the rest."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6 import QtCore, QtWidgets
from PySide6.QtTest import QTest

from labstyle import apply_style
from pyris.gui import theme

LONG = "Choose three recordings. They have to be of the same place at the same zoom: before the move, after a move along x, and after a move along y. " \
       "It takes a minute, but it is the exact way."
ONE = "a sentence that does not end " * 12


@pytest.fixture
def show():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    windows = []

    def make(w, width):
        box = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(box)
        lay.addWidget(w)
        lay.addStretch(1)
        box.resize(width, 300)
        box.show()
        app.processEvents()
        windows.append(box)
        return box
    yield make
    for w in windows:
        w.close()
        w.deleteLater()


def shown(label) -> str:
    return QtWidgets.QLabel.text(label)


def lines(label) -> int:
    return label._lines(shown(label), label.contentsRect().width())[0]


@pytest.mark.parametrize("width", [160, 240, 400, 700])
def test_two_lines_and_the_rest_on_hover(show, width):
    for text in (LONG, ONE):
        w = theme.label(text, wrap=True)
        show(w, width)
        assert w.text() == text and lines(w) <= 2
        assert w.height() == w.heightForWidth(w.width()) <= 2 * w.fontMetrics().lineSpacing() + 2
        if w.shortened:
            assert text.strip() in w.toolTip().replace("<p>", "").replace("</p>", "")
            assert shown(w)[-1] in ".…"
    w = theme.label(LONG, wrap=True)
    show(w, 400)
    assert w.shortened and shown(w) == "Choose three recordings. They have to be of the same place at the same zoom: before the move, after a move along x,"[:len(shown(w))] \
        or shown(w).endswith((".", "…"))


def test_whole_sentences_first(show):
    w = theme.label("Two words here are enough for the first sentence of this. " * 4, wrap=True)
    show(w, 420)
    assert w.shortened and shown(w).endswith("of this.")


def test_what_fits_is_not_touched(show):
    w = theme.label("Short.", wrap=True)
    w.setToolTip("mine")
    box = show(w, 300)
    assert not w.shortened and w.toolTip() == "mine" and shown(w) == "Short."
    w.setText(LONG)
    assert w.shortened and "mine" in w.toolTip() and "exact way" in w.toolTip()
    box.resize(2000, 300)
    QtWidgets.QApplication.processEvents()
    assert not w.shortened and shown(w) == LONG and w.toolTip() == "mine"
    w.setText("")
    assert w.text() == "" and not w.shortened


def test_words_in_bold_and_links(show):
    w = theme.label("<b>LED 470</b> goes on. " + LONG, wrap=True)
    show(w, 300)
    assert w.shortened and "<b>" not in shown(w) and "<b>LED 470</b>" in w.toolTip()
    link = theme.label('See <a href="x">the page</a>. ' + LONG, wrap=True)
    show(link, 300)
    assert not link.shortened and "<a " in shown(link)  # it has to be there to be pressed
    signs = theme.label("Below 5 & above <3. " + LONG, wrap=True)
    show(signs, 300)
    assert "&amp;" in signs.toolTip() or "&lt;3" in signs.toolTip()


def test_an_error_is_shown_whole(show):
    s = theme.Status("warning", LONG)
    show(s, 300)
    assert s._label.shortened and s.text() == LONG
    s.set("error", LONG)
    for _ in range(3):  # the layouts, from the outside to the inside
        QtWidgets.QApplication.processEvents()
    assert not s._label.shortened and s._label.height() >= 3 * s.fontMetrics().lineSpacing()
    s.set("ok", LONG)
    assert s._label.shortened


def test_a_click_shows_it_as_well(show):
    w = theme.label(LONG, wrap=True)
    show(w, 300)
    QTest.mouseClick(w, QtCore.Qt.MouseButton.LeftButton)
    assert "exact way" in QtWidgets.QToolTip.text()
    QtWidgets.QToolTip.hideText()


def test_no_other_label_wraps_by_itself():
    """Every text that wraps comes from theme.label, so that none becomes a wall of words."""
    from pathlib import Path
    gui = Path(theme.__file__).parent
    allowed = {"theme.py", "ray_view.py"}  # ray_view: names of parts in a narrow column
    found = [f"{f.name}:{n}" for f in gui.rglob("*.py") if f.name not in allowed
             for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1) if ".setWordWrap(True)" in line]
    assert not found, found
