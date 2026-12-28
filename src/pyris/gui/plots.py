"""The axis of every plot of pyRIS. detach.py, which all windows load, calls use_axis().

pyqtgraph draws the numbers of a vertical axis up to 15 px beyond its plot: with several low plots below each other they are written over
those of the next one, or cut at the edge of the picture.
"""

from __future__ import annotations

import importlib
import time

import pyqtgraph as pg


def placed(spans, low: float, high: float) -> list[float | None]:
    """By how much each (start, end) is moved so that it is between low and high. None: it would be on another one. The two outermost come first,
    because they tell the range, then the others in their order."""
    spans = list(spans)
    ends = [f(range(len(spans)), key=lambda k: spans[k][0]) for f in (min, max)] if spans else []
    taken, moves = [], [None] * len(spans)
    for k in dict.fromkeys((*ends, *range(len(spans)))):
        a, b = spans[k]
        move = max(low - a, min(0.0, high - b))
        a, b = a + move, b + move
        free = all(b <= c or a >= d for c, d in taken)
        if free:
            moves[k] = move
            taken.append((a, b))
    return moves


class Axis(pg.AxisItem):
    """Its numbers stay beside its own plot, and none is written over another one. They are what they say: pyqtgraph writes 0.4 as 400 and "(x0.001)"."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.enableAutoSIPrefix(False)

    def generateDrawSpecs(self, p):
        specs = super().generateDrawSpecs(p)
        if specs is None or self.orientation not in ("left", "right"):
            return specs
        line, ticks, texts = specs
        here = self.mapRectFromParent(self.geometry())
        moves = placed([(r.top(), r.bottom()) for r, *_ in texts], here.top(), here.bottom())
        return line, ticks, [(r.translated(0, move), *rest) for (r, *rest), move in zip(texts, moves) if move is not None]


class TimedGraphs(pg.GraphicsLayoutWidget):
    """Plots below each other that know how long they took to paint."""

    took = 0.0

    def paintEvent(self, ev):
        start = time.perf_counter()
        super().paintEvent(ev)
        self.took = time.perf_counter() - start


def name_beside(graphs: pg.GraphicsLayoutWidget, row: int, words: str, tip: str = "") -> None:
    """The name of a signal, in the first column of a layout: beside its plot, which is in the second one, or in a row above it."""
    name = graphs.addLabel(words, row=row, col=0, justify="left")
    name.item.document().setDocumentMargin(1)  # Qt leaves 4 px around a text: with many low plots there is no room for that
    name.updateMin()
    name.setToolTip(tip)


def use_axis() -> None:
    """For all plots that are made from now on."""
    importlib.import_module("pyqtgraph.graphicsItems.PlotItem.PlotItem").AxisItem = Axis
