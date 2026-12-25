"""The way back after a zoom or pan: one small button, the same in every image and graph.

It stands in the upper left corner of the image or graph, and only while the user has changed the view. Every graph that the mouse can zoom or
move gets one (tests/test_reset_view.py looks for those that have none):

    self.reset = ResetView(home)   # home() shows everything again
    self.reset.add(self.plot)      # several graphs that move together share one ResetView
"""

from __future__ import annotations

import weakref

import pyqtgraph as pg
from PySide6 import QtCore

from . import theme

WORDS = "Reset the view. Shows all again after a zoom or pan"


class ResetView(QtCore.QObject):
    """changed: the user has zoomed or moved the view, and it was not reset since."""

    def __init__(self, home):
        super().__init__()
        self._home = home
        self.changed = False
        self._places = []  # (button, view, box)

    def add(self, view: pg.GraphicsView, box: pg.ViewBox | None = None, follow=()):
        """view: the widget; box: the image area in it (of a PlotWidget its own). follow: more areas of that widget that move together with this one,
        also when the mouse is over them. They get no button of their own."""
        if box is None:
            box = view.getPlotItem().vb
            view.hideButtons()  # pyqtgraph's own "A" fits the curves, which is not the view it had at first
        button = theme.icon_button("reset-view", WORDS, self.reset)
        button.setParent(view)
        button.setFixedSize(28, 28)
        button.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)  # the arrow keys stay with the image
        button.setCursor(QtCore.Qt.CursorShape.ArrowCursor)
        button.setVisible(self.changed)
        view.reset_view = self
        place = (button, view, box)
        self._places.append(place)
        for b in (box, *follow):
            b.sigRangeChangedManually.connect(self._by_hand)
        box.sigResized.connect(lambda *_: self._put(place))
        if box.menu is not None:  # ranges can be typed there, too
            me, seen_in = weakref.ref(self), weakref.ref(box)  # a menu belongs to no window and must not keep one, see Detacher._hook
            box.menu.aboutToShow.connect(lambda: setattr(seen_in(), "range_before", seen_in().viewRange()))
            box.menu.aboutToHide.connect(lambda: QtCore.QTimer.singleShot(0, lambda: me() and seen_in() and me()._menu_closed(seen_in())))
        self._put(place)

    @staticmethod
    def _put(place):
        button, view, box = place
        at = view.mapFromScene(box.sceneBoundingRect().topLeft())
        button.move(at.x() + 6, at.y() + 6)

    def _by_hand(self, *_):
        self._show(True)

    def _menu_closed(self, box):
        if box.viewRange() != getattr(box, "range_before", None):
            self._show(True)

    def _show(self, on: bool):
        if on != self.changed:
            self.changed = on
            for place in self._places:
                self._put(place)
                place[0].setVisible(on)
                place[0].raise_()

    def clear(self):
        """The program itself has just shown everything."""
        self._show(False)

    def reset(self):
        self.clear()
        self._home()
