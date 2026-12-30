"""A system: one entry of the page list with two views and nothing below them. Viewer: what is needed while the animal waits. Settings: what is chosen
before an experiment, in one list of sections. What belongs to the whole program or its wiring stands under Devices and in the settings of the program.
ViewSwitch, above the pages, changes between the two."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets
from shiboken6 import isValid

from labstyle import SIZE, set_kind

from . import theme
from .pages import Room, Views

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

    def __init__(self, system: str):
        """system: its name, for a screen reader."""
        super().__init__()
        self.nav = QtWidgets.QListWidget()
        self.nav.setAccessibleName(f"Settings: {system}")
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

    def hide_section(self, name: str, hidden: bool) -> None:
        """What this setup does not have."""
        row = self.names.index(name)
        self.nav.item(row).setHidden(hidden)
        if hidden and self.nav.currentRow() == row:
            self.nav.setCurrentRow(next((i for i in range(self.nav.count()) if not self.nav.item(i).isHidden()), row))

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


class System(QtWidgets.QWidget):
    """viewer: a widget. settings: a SystemSettings, or another widget."""

    changed = QtCore.Signal()  # the other view is open now
    NAMES = (("Viewer", "What is needed during an experiment"), ("Settings", "What is chosen before an experiment"))

    def __init__(self, viewer: QtWidgets.QWidget, settings: QtWidgets.QWidget, names=NAMES):
        super().__init__()
        self.viewer, self.settings, self.names = viewer, settings, names
        self.views = Views()
        self.views.addWidget(viewer)
        self.views.addWidget(settings)
        self.views.currentChanged.connect(self.changed)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.views)

    @property
    def view(self) -> str:
        return self.names[self.views.currentIndex()][0]

    def show_view(self, name: str) -> None:
        self.views.setCurrentIndex([n for n, _tip in self.names].index(name))


class ViewSwitch(QtWidgets.QWidget):
    """One button for each view of the system that is open. Only the chosen one has a frame. Not there on a page that is no system."""

    def __init__(self, window: QtWidgets.QWidget):
        """window: that it is in. Without it, it would be a small window of its own for a moment."""
        super().__init__(window)
        self.system: System | None = None
        self.buttons: dict[str, QtWidgets.QPushButton] = {}
        self._row = QtWidgets.QHBoxLayout(self)
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.setSpacing(0)
        self.hide()

    def follow(self, system) -> None:
        """system: the open page, or None if it has no views."""
        if system is not self.system:
            if self.system is not None and isValid(self.system):
                self.system.changed.disconnect(self._show)
            self.system = system
            if system is not None:
                system.changed.connect(self._show)
                self._make(system.names)
        self.setVisible(system is not None)

    def _make(self, names) -> None:
        for b in self.buttons.values():
            self._row.removeWidget(b)
            b.hide()
            b.deleteLater()
        self.buttons = {}
        for name, tip in names:
            b = self.buttons[name] = QtWidgets.QPushButton(name)
            b.setCheckable(True)
            b.setToolTip(tip)
            b.clicked.connect(lambda _on, name=name: self._chosen(name))
            self._row.addWidget(b)
        self._show()

    def _chosen(self, name: str) -> None:
        self.system.show_view(name)
        self._show()  # a click on the open one must not take its frame away

    def _show(self, *_) -> None:
        for name, b in self.buttons.items():
            on = name == self.system.view
            b.setChecked(on)
            set_kind(b, "" if on else "quiet")
