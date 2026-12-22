"""A legend in which every name can be clicked to hide its curve and to show it again."""

from __future__ import annotations

import pyqtgraph as pg
from pyqtgraph.graphicsItems.LegendItem import ItemSample
from PyQt6 import QtCore


class _Sample(ItemSample):
    def mouseClickEvent(self, ev):
        ev.ignore()  # the legend takes clicks on the whole row


class ToggleLegend(pg.LegendItem):
    """What was hidden stays hidden, by its name, when the plot is drawn again."""

    toggled = QtCore.pyqtSignal(str, bool)  # name, shown

    def __init__(self, plot: pg.PlotWidget, offset=(-10, 10)):
        super().__init__(offset=offset, sampleType=_Sample)
        self.hidden: set[str] = set()
        self._also: dict[str, list] = {}
        item = plot.getPlotItem()
        self.setParentItem(item.vb)
        item.legend = self  # plot(name=...) adds itself here
        self.setToolTip("Click a name to hide its curve or show it again")
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)

    def addItem(self, item, name, also=()):
        """also: other plot items that belong to this name."""
        super().addItem(item, name)
        self._also[name] = [item, *also]
        self._apply(name)

    def clear(self):
        super().clear()
        self._also = {}

    def set_shown(self, name: str, on: bool) -> None:
        if on == (name not in self.hidden):
            return
        (self.hidden.discard if on else self.hidden.add)(name)
        self._apply(name)
        self.toggled.emit(name, on)

    def _apply(self, name):
        on = name not in self.hidden
        for item in self._also.get(name, ()):
            item.setVisible(on)
        for sample, label in self.items:
            if label.text == name:
                label.setOpacity(1.0 if on else 0.5)
                sample.update()

    def mouseClickEvent(self, ev):
        if ev.button() != QtCore.Qt.MouseButton.LeftButton:
            return ev.ignore()
        for sample, label in self.items:
            if sample.geometry().united(label.geometry()).contains(ev.pos()):
                ev.accept()
                self.set_shown(label.text, label.text in self.hidden)
                return
        ev.ignore()
