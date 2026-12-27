"""Several setups of one kind on one computer in one window, without images (units_window.py has those): an overview with a tile for each, where
the ticked ones are started and stopped together, and the usual window of each on its own page.

A subclass gives its tile, the button names and new_page(). The engines have to run in processes of their own, so that none can disturb
another one: the VR controllers and the virtual reality do.
"""

from __future__ import annotations

import math

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon, set_kind

from . import theme
from .detach import mark, seen
from .problem_strip import ProblemStrip
from .units_window import UnitsWindow


class Tile(QtWidgets.QFrame):
    """One setup in the overview: chosen or not, its state in words, a picture of what it does, and numbers of its footer."""

    NUMBERS: tuple = ()  # names in the footer of its page

    def __init__(self, name: str):
        super().__init__()
        self.name = name
        set_kind(self, "panel")
        mark(self, f"Setup {name}")
        self.lay = QtWidgets.QVBoxLayout(self)
        self.lay.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.lay.setSpacing(SIZE["gap"])
        self.head = QtWidgets.QHBoxLayout()
        self.head.setSpacing(2 * SIZE["gap"])
        self.box = QtWidgets.QCheckBox(f"Setup {name}")
        self.box.setChecked(True)
        self.box.setToolTip("Included when a button above is pressed")
        self.dot = theme.StateDot("busy", "Starting")
        self.head.addWidget(self.box)
        self.head.addWidget(self.dot)
        self.head.addStretch(1)
        self.lay.addLayout(self.head)
        self.view = None
        self.problem = theme.Status(short=True)
        self.lay.addWidget(self.problem)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(2 * SIZE["gap"])
        self.numbers = {}
        for key in self.NUMBERS:
            row.addWidget(theme.label(key))
            self.numbers[key] = theme.label("–", "numbers")
            row.addWidget(self.numbers[key])
        row.addStretch(1)
        self.lay.addLayout(row)

    def make_view(self, engine) -> QtWidgets.QWidget:
        """What is shown of this engine; it has draw()."""
        raise NotImplementedError

    def show_engine(self, engine) -> None:
        """The one that this setup has now."""
        if self.view is not None:
            self.lay.removeWidget(self.view)
            self.view.deleteLater()
        self.view = self.make_view(engine)
        self.lay.insertWidget(1, self.view, 1)

    def update_from(self, win) -> None:
        self.dot.set_status(*win.state_shown())
        for key, w in self.numbers.items():
            w.setText(win.f[key].text())
            w.setToolTip(win.f[key].toolTip())
        text = win.problem_text()
        self.problem.setVisible(bool(text))
        if text and text != self.problem.text():
            self.problem.set("error", text)
        self.view.draw()


class TogetherWindow(UnitsWindow):
    TILE = Tile
    BUTTONS: tuple = ()  # (button of the page, text, icon, tip); the first one is the primary one and presses only where nothing runs
    CLOSING = ("", "")  # title of the question when something runs, and what closing does then

    def page_made(self, name: str, win) -> None:
        self.tiles[name].show_engine(win.engine)

    def _build_overview(self):
        w = QtWidgets.QWidget()
        gap = SIZE["gap"]
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(gap, gap, gap, gap)
        lay.setSpacing(gap)
        self.problems = ProblemStrip()
        lay.addWidget(self.problems)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(gap)
        self.buttons = {}
        for name, text, picture, tip in self.BUTTONS:
            b = self.buttons[name] = QtWidgets.QPushButton(text)
            first = len(self.buttons) == 1
            if first:
                set_kind(b, "primary")
            b.setIcon(icon(picture, "on_accent") if first else icon(picture))
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, name=name: self._press(name))
            row.addWidget(b)
        self.build_options(row)
        row.addStretch(1)
        lay.addLayout(row)
        grid = QtWidgets.QGridLayout()
        grid.setSpacing(gap)
        columns = math.ceil(math.sqrt(len(self.tiles)))
        for i, tile in enumerate(self.tiles.values()):
            grid.addWidget(tile, i // columns, i % columns)
            grid.setRowStretch(i // columns, 1)  # all the same size, whatever each of them asks for
            grid.setColumnStretch(i % columns, 1)
        lay.addLayout(grid, 1)
        return w

    def as_page(self) -> None:
        """Inside another window (vr/page.py), which has the top bar."""
        self.setWindowFlags(QtCore.Qt.WindowType.Widget)
        for x in (self.resources, self.title):
            x.hide()
        self.tabs.setUsesScrollButtons(False)  # there is room for all

    def end_as_page(self) -> None:
        """The engines have ended."""
        self.timer.stop()

    def build_options(self, row) -> None:
        """A subclass can put more beside the buttons."""

    def _tab_changed(self, i: int) -> None:
        self.pages.setCurrentIndex(i)

    def _regions_done(self, live_again: bool = True) -> None:
        """There are no images."""

    def _ready_for(self, name: str) -> list:
        """The ticked pages where this button can be pressed."""
        first = name == self.BUTTONS[0][0]
        return [w for w in self.chosen().values() if getattr(w, name).isEnabled() and not (first and w.engine.state == "live")]

    def _press(self, name: str) -> None:
        """The same as on each page. What one of them refuses is said on its tile."""
        for w in self._ready_for(name):
            getattr(w, name).click()

    def _tick(self) -> None:
        if seen(self.pages.widget(0)):
            for name, w in self.wins.items():
                self.tiles[name].update_from(w)
        self._show_states()
        for name, b in self.buttons.items():
            b.setEnabled(bool(self._ready_for(name)))

    def ask_before_closing(self):
        running = [n for n, w in self.wins.items() if w.engine.state == "live"]
        title, then = self.CLOSING
        return (title, f"Setup {', '.join(running)}: running. Stop and quit? {then}") if running else None
