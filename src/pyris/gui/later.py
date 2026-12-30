"""A page that is built when it is opened for the first time.

A window with several setups has every page once for each of them, and most are not looked at in a session. Until then only its place is there.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6 import QtCore, QtWidgets


class Later(QtWidgets.QWidget):
    """The place of a page in the window. build() gives the page; it is called once, before the place comes on the screen or when `page` is asked for."""

    built = QtCore.Signal()

    def __init__(self, build: Callable[[], QtWidgets.QWidget], by_time: bool = True):
        """by_time: the window calls refresh() twice per second while the page is on the screen. False: the page knows by itself when something has changed."""
        super().__init__()
        self.by_time = by_time
        self._build, self._page = build, None
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

    @property
    def made(self) -> bool:
        return self._page is not None

    @property
    def page(self) -> QtWidgets.QWidget:
        self.make()
        return self._page

    def make(self) -> None:
        """Also called by the Detacher (detach.py)."""
        if self.made:
            return
        self._page = self._build()
        self.layout().addWidget(self._page)
        self.built.emit()

    def refresh(self) -> None:
        """For the pages of all_pages.py that are brought up to date while they are on the screen."""
        if self.made and hasattr(self._page, "refresh"):
            self._page.refresh()

    def setVisible(self, on: bool) -> None:
        if on:
            self.make()  # before it is on the screen
        super().setVisible(on)
