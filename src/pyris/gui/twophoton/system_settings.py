"""The settings of the two-photon system: what is chosen before an experiment, in one list of sections with nothing below them. What is needed while the
animal waits stands on the viewer page (window.py), and what belongs to the whole program or its wiring under Program settings."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, set_kind

from .. import theme
from ..pages import Room, Views

WIDTH = 640  # of a section with fields


def group(title: str, *rows) -> theme.Panel:
    """A panel with these widgets and layouts below each other."""
    p = theme.Panel(title)
    p.body.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
    for row in rows:
        p.body.addLayout(row) if isinstance(row, QtWidgets.QLayout) else p.body.addWidget(row)
    return p


class SystemSettings(QtWidgets.QWidget):
    opened = QtCore.Signal(str)  # a section is on the screen now

    def __init__(self):
        super().__init__()
        self.nav = QtWidgets.QListWidget()
        self.nav.setAccessibleName("Settings of the two-photon system")
        set_kind(self.nav, "sidelist")
        self.nav.setFixedWidth(170)
        self.nav.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.stack = Views()
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SIZE["gap"])
        row.addWidget(self.nav)
        row.addWidget(Room(self.stack), 1)
        self.nav.currentRowChanged.connect(self._show)

    def add(self, name: str, *panels, wide: bool = False) -> None:
        """wide: one page with images, which takes all the room."""
        page = QtWidgets.QWidget()
        column = QtWidgets.QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(SIZE["gap"])
        for p in panels:
            if not wide:
                p.setMaximumWidth(WIDTH)
            column.addWidget(p, int(wide))
        if not wide:
            column.addStretch(1)
        self.stack.addWidget(page)
        self.nav.addItem(name)
        if self.nav.count() == 1:
            self.nav.setCurrentRow(0)

    @property
    def names(self) -> list[str]:
        return [self.nav.item(i).text() for i in range(self.nav.count())]

    @property
    def section(self) -> str:
        return self.nav.currentItem().text()

    def show_section(self, name: str) -> None:
        self.nav.setCurrentRow(self.names.index(name))

    def _show(self, row: int) -> None:
        self.stack.setCurrentIndex(row)
        self.opened.emit(self.names[row])
