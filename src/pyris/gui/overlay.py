"""Other traces over a plot, with an axis of their own at the right: an EEG trace over the image traces, the injected current over the membrane
potential. They are drawn behind the traces of the plot, and share its x axis."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore

from . import theme

WIDTH = 64


def reserve(item: pg.PlotItem, on: bool) -> None:
    """Room for the axis at the right, so that plots above each other stay in line when only one of them needs it."""
    item.showAxis("right", on)
    axis = item.getAxis("right")
    axis.setWidth(WIDTH if on else None)
    axis.setStyle(showValues=False, tickLength=0)
    axis.setLabel("")
    axis.setPen(pg.mkPen(None))


class Overlay:
    """show([(x, y, pen), ...], words) draws; clear() takes it away. The room at the right stays until reserve(item, False)."""

    def __init__(self, item: pg.PlotItem):
        self.item, self.lines, self.view = item, [], None

    def _make(self) -> None:
        self.view = pg.ViewBox(enableMenu=False)
        self.view.setMouseEnabled(x=False, y=False)
        self.view.setAcceptedMouseButtons(QtCore.Qt.MouseButton.NoButton)
        self.view.setZValue(-5)
        self.item.scene().addItem(self.view)
        self.view.setXLink(self.item.vb)
        self.item.vb.sigResized.connect(self._fit)

    def _fit(self, *_) -> None:
        self.view.setGeometry(self.item.vb.sceneBoundingRect())
        self.view.linkedViewChanged(self.item.vb, self.view.XAxis)

    def show(self, lines, words: str) -> None:
        if self.view is None:
            self._make()
        while len(self.lines) > len(lines):
            self.view.removeItem(self.lines.pop())
        while len(self.lines) < len(lines):
            line = pg.PlotDataItem(connect="finite")
            line.curve.setSegmentedLineMode("on")
            self.view.addItem(line, ignoreBounds=True)
            self.lines.append(line)
        low, high = np.inf, -np.inf
        for line, (x, y, pen) in zip(self.lines, lines):
            line.setPen(pen)
            line.setData(x, y)
            if len(y) and np.isfinite(y).any():
                low, high = min(low, float(np.nanmin(y))), max(high, float(np.nanmax(y)))
        if low <= high:
            room = max(0.05 * (high - low), 1e-3 * max(abs(low), abs(high)), 1e-9)
            self.view.setYRange(low - room, high + room, padding=0)
        self.item.showAxis("right")
        axis = self.item.getAxis("right")
        if axis.linkedView() is not self.view:
            axis.linkToView(self.view)
        axis.setWidth(WIDTH)
        axis.setStyle(showValues=True, tickLength=-5)
        axis.setPen(pg.mkPen(theme.current().text2))
        axis.setLabel(words)
        self._fit()

    def clear(self) -> None:
        for line in self.lines:
            self.view.removeItem(line)
        self.lines = []
