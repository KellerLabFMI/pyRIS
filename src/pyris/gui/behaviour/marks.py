"""How a body part is marked: the same symbol and colour in the image, live and in the data viewer, in the lists and in the window with the still images."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6 import QtGui, QtWidgets
from pyqtgraph.graphicsItems.ScatterPlotItem import renderSymbol

from .. import theme

SYMBOLS = ("o", "s", "t", "d", "star")  # after the last colour the next symbol
SIZE_PX = 12


def mark_of(k: int) -> tuple[str, str]:
    """(symbol, colour) of the point number k."""
    return SYMBOLS[k // len(theme.SET2) % len(SYMBOLS)], theme.SET2[k % len(theme.SET2)]


def mark_icon(k: int) -> QtGui.QIcon:
    symbol, color = mark_of(k)
    return QtGui.QIcon(QtGui.QPixmap.fromImage(renderSymbol(symbol, SIZE_PX, pg.mkPen(color), pg.mkBrush(color))))


def words_of(part: str) -> str:
    return part.replace("_", " ")


class Marks:
    """The body parts in an image, and the outline of the pupil."""

    def __init__(self, view: pg.ViewBox, size: int):
        """view: of the image, in pixels of the camera. size: of a mark, in pixels of the screen."""
        self.pupil = QtWidgets.QGraphicsEllipseItem()
        self.pupil.setPen(pg.mkPen(theme.SET2[0], width=2))
        self.points = pg.ScatterPlotItem(size=size, hoverable=True, tip=lambda x, y, data: data)
        self.lines = pg.PlotCurveItem(pen=pg.mkPen(theme.SET2[1], width=2), connect="pairs")  # between the joints of a person
        for item in (self.pupil, self.lines, self.points):
            view.addItem(item, ignoreBounds=True)

    def show(self, parts, places, outline: tuple | None = None, joints=()) -> None:
        """places: x and y of each part, the middle of the first pixel is 0. NaN: it has no mark. outline: x, y, long axis, short axis, angle of the pupil.
        joints: pairs of parts (their numbers) with a line between them."""
        spots = []
        for k in np.flatnonzero(np.isfinite(places[:, 0])).tolist():
            symbol, color = mark_of(k)
            x, y = places[k, :2] + 0.5  # the middle of a pixel, which is drawn half a pixel from its corner
            spots.append({"pos": (x, y), "symbol": symbol, "brush": pg.mkBrush(color), "pen": pg.mkPen(theme.current().window), "data": words_of(parts[k])})
        self.points.setData(spots)
        ends = [k for pair in joints for k in pair if np.isfinite(places[list(pair), 0]).all()]
        self.lines.setData(*(places[ends, :2].T + 0.5 if ends else np.zeros((2, 0))))
        self.pupil.setVisible(outline is not None)
        if outline:
            x, y, long, short, angle = outline
            self.pupil.setRect(-long / 2, -short / 2, long, short)
            self.pupil.setPos(x + 0.5, y + 0.5)
            self.pupil.setRotation(angle)
