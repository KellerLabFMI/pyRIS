"""The pages of a window, one at a time.

A window has to fit on the screen of a laptop, or of a computer where Windows shows everything larger: 1920 x 1080 pixels at 125 % are only
1536 x 864. So it never asks for more room than its bars need. A page that needs more than is left gets scroll bars, and only this page.
"""

from __future__ import annotations

import time

from PySide6 import QtCore, QtGui, QtWidgets
from shiboken6 import invalidate


class _Inside(QtWidgets.QWidget):
    """What is scrolled: as large as the open page needs, or as large as there is room. It has no layout on purpose: with one Qt takes the height
    that the longest text of all pages would like, and scrolls although everything fits."""

    def __init__(self, pages: QtWidgets.QStackedWidget):
        super().__init__()
        self.pages = pages
        pages.setParent(self)
        pages.currentChanged.connect(self.updateGeometry)

    def minimumSizeHint(self) -> QtCore.QSize:
        page = self.pages.currentWidget()
        return QtCore.QSize(0, 0) if page is None else page.minimumSizeHint().expandedTo(page.minimumSize())

    def sizeHint(self) -> QtCore.QSize:
        return self.pages.sizeHint()  # the same for all pages, so that nothing jumps when another one is opened

    def event(self, ev) -> bool:
        if ev.type() == QtCore.QEvent.Type.LayoutRequest:  # something in the open page needs more or less than before
            self.updateGeometry()
        return super().event(ev)

    def resizeEvent(self, ev) -> None:
        self.pages.setGeometry(self.rect())


class Views(QtWidgets.QStackedWidget):
    """The views of one page. It needs as much room as the open one: with that of Qt a page scrolls because of a view that is not seen."""

    def __init__(self):
        super().__init__()
        self.currentChanged.connect(self.updateGeometry)

    def minimumSizeHint(self) -> QtCore.QSize:
        view = self.currentWidget()
        return QtCore.QSize(0, 0) if view is None else view.minimumSizeHint().expandedTo(view.minimumSize())


class Room(QtWidgets.QScrollArea):
    """The place of the pages in the window."""

    def __init__(self, pages: QtWidgets.QStackedWidget):
        super().__init__()
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.setSizePolicy(pages.sizePolicy())
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)  # a click beside the fields leaves the cursor where it is, as without scrolling
        self.setWidgetResizable(True)
        self.setWidget(_Inside(pages))
        for w in (self.viewport(), self.widget()):
            w.setAutoFillBackground(False)  # that of the window is enough

    def sizeHint(self) -> QtCore.QSize:
        return self.widget().sizeHint()  # Qt would ask for a few hundred pixels only

    def event(self, ev) -> bool:
        done = super().event(ev)
        if ev.type() == QtCore.QEvent.Type.LayoutRequest:  # Qt adapts the scroll bars, and forgets that this place may want to be larger
            self.updateGeometry()
        return done

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        Wheel.watch(self.window())

    def keyPressEvent(self, ev) -> None:
        ev.ignore()  # the arrows are for the page or the window


class Wheel(QtCore.QObject):
    """The mouse wheel scrolls wherever there is something to scroll. By itself Qt changes the value of whatever field comes under the mouse
    meanwhile, also the power of a laser or a holding current. Here only the field that was clicked last takes the wheel. Where nothing can be
    scrolled every field does, as always."""

    FIELDS = (QtWidgets.QAbstractSpinBox, QtWidgets.QComboBox, QtWidgets.QSlider, QtWidgets.QTabBar)
    PAUSE_S = 0.5  # a shorter one belongs to the same turn of the wheel, which ends where it began, as in a browser

    @classmethod
    def watch(cls, window: QtWidgets.QWidget) -> None:
        """Call it whenever the window is shown: only then there is something to watch, and it can be another one than before."""
        wheel = window.findChild(cls, options=QtCore.Qt.FindChildOption.FindDirectChildrenOnly) or cls(window)
        handle = window.windowHandle()
        if not isinstance(handle, QtGui.QWindow):  # what Python remembers of an item of a layout that Qt has deleted, and whose memory this window got
            invalidate(handle)
            handle = window.windowHandle()
        handle.installEventFilter(wheel)

    def __init__(self, window: QtWidgets.QWidget):
        super().__init__(window)
        self.clicked = None  # the field where a mouse button was pressed last. The focus alone says nothing: Qt also gives it by itself
        self.last, self.taken_by = -self.PAUSE_S, None  # when the wheel was turned, and the field that took it

    def _under(self, ev) -> tuple:
        """The field under the mouse, and the scroll bars that can move it, from the inside to the outside."""
        w, field, bars = self.parent().childAt(ev.position().toPoint()), None, []
        while w is not None:
            if field is None and isinstance(w, self.FIELDS):
                field = w
            elif field is not None and isinstance(w, QtWidgets.QAbstractScrollArea) and w.verticalScrollBar().maximum() > 0:
                bars.append(w.verticalScrollBar())
            w = w.parentWidget()
        return field, bars

    def eventFilter(self, _handle, ev) -> bool:
        kind = ev.type()
        if kind == QtCore.QEvent.Type.MouseButtonPress:
            self.clicked = self._under(ev)[0]
        elif kind == QtCore.QEvent.Type.Wheel and QtWidgets.QApplication.activePopupWidget() is None:
            field, bars = self._under(ev)
            now, before = time.monotonic(), self.taken_by
            same_turn, self.last = now - self.last < self.PAUSE_S, now
            if bars and not (field is self.clicked and field.hasFocus() and (field is before or not same_turn)):
                self.taken_by = None
                for bar in bars:  # until one of them is not at its end
                    QtWidgets.QApplication.sendEvent(bar, ev)
                    if ev.isAccepted():
                        break
                return True
            self.taken_by = field
        return False
