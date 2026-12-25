"""How a body part is marked: the same symbol and colour in the image, in the lists and in the window with the still images."""

from __future__ import annotations

import pyqtgraph as pg
from PySide6 import QtGui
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
