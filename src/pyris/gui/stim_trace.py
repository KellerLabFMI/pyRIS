"""The stimulation in line with the traces of a recording: below the images, in Playback and in the ephys window.

A strip below a plot whose x axis is s from the start of the recording, with one line for each line of the stimulation. It follows the x axis of
that plot. One switch per window shows or hides all of its strips; it is kept in display.stim_trace.

    switch = StimSwitch(cfg)
    layout.addWidget(switch.button())
    layout.addWidget(strip := StimStrip(plot, switch))
    strip.set_rows(rows_of_run(engine))      # or rows_of_files(...), see engine/stim/rows.py
"""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from ..engine.optics import wavelength_color
from ..engine.stim.rows import Row
from . import theme
from .stim_generator import outline

DRAWN = 2000  # pulses of one line in a plot; if there are more, those that lie too close to be told apart are drawn as one
ROW_PX = 20


def _seen(row: Row, first: float, last: float) -> tuple[np.ndarray, np.ndarray, tuple]:
    """begin, end and forms of the pulses between two times."""
    on, off = np.asarray(row.on, float), np.asarray(row.off, float)
    a, b = int(np.searchsorted(off, first)), int(np.searchsorted(on, last, side="right"))
    forms, k = [], 0
    for count, shape, volts in row.forms:
        n = min(k + count, b) - max(k, a)
        if n > 0:
            forms.append((n, shape, volts))
        k += count
    on, off = on[a:b], off[a:b]
    if len(on) > DRAWN:
        begins = np.flatnonzero(np.r_[True, on[1:] - off[:-1] > (last - first) / DRAWN])
        on, off, forms = on[begins], off[np.r_[begins[1:] - 1, len(off) - 1]], []
    return on, off, tuple(forms)


def color_of(row: Row, place: int = 0) -> str:
    """Light has the colour of its wavelength, everything else that of its place in the plot."""
    return wavelength_color(row.nm) if row.nm else theme.SET2[place % len(theme.SET2)]


def draw(plot, rows, first: float, last: float) -> None:
    """All rows between two times into a plot, one below the other. 0 V of an analog line is where its lowest and
    highest volts put it."""
    plot.clear()
    plot.setYRange(-max(1, len(rows)), 0.1, padding=0)
    for k, row in enumerate(rows):
        every = [outline(shape, volts)[1] for _, shape, volts in row.forms] or [np.array([0.0, 1.0])]
        low, high = min(0.0, *(y.min() for y in every)), max(0.0, *(y.max() for y in every))
        on, off, forms = _seen(row, first, last)
        xs, ys, n = [[first]], [[0.0]], 0
        for count, shape, volts in forms or ((len(on), "square", high or low),):
            x, y = outline(shape, volts)
            a, b = on[n:n + count, None], off[n:n + count, None]
            xs.append((a + (b - a) * x).ravel())
            ys.append(np.tile(y, len(a)))
            n += count
        x, y = np.concatenate([*xs, [last]]), np.concatenate([*ys, [0.0]])
        x[0], x[-1] = min(x[0], x[1]), max(x[-1], x[-2])
        plot.plot(x, 0.8 * (y - low) / ((high - low) or 1.0) - k - 1, pen=pg.mkPen(color_of(row, k), width=1.5))


class StimSwitch(QtCore.QObject):
    """Are the strips of this window shown? All of its buttons say the same."""
    changed = QtCore.Signal(bool)

    def __init__(self, cfg: dict, parent=None):
        super().__init__(parent)
        self.cfg = cfg

    @property
    def on(self) -> bool:
        return bool(self.cfg["display"].get("stim_trace", True))

    def set(self, on: bool) -> None:
        self.cfg["display"]["stim_trace"] = bool(on)
        self.changed.emit(bool(on))

    def button(self) -> QtWidgets.QPushButton:
        b = theme.icon_button("lightning", "Stimulation in line with the traces. Shows or hides the pulses of all modules that this computer gives.",
                              lambda: None)
        b.setCheckable(True)
        b.setChecked(self.on)
        b.clicked.connect(self.set)
        self.changed.connect(b.setChecked)
        return b


class StimStrip(pg.PlotWidget):
    """The stimulation below a plot. It takes no room while there is none."""

    def __init__(self, plot, switch: StimSwitch):
        super().__init__()
        self.above, self.switch, self.rows, self._allowed = plot, switch, [], True
        self.hideAxis("bottom")
        self.setMouseEnabled(x=False, y=False)
        self.setMenuEnabled(False)
        self.hideButtons()
        self.getAxis("left").setStyle(tickLength=0)
        plot.getPlotItem().getViewBox().sigXRangeChanged.connect(self._follow)
        switch.changed.connect(self._show)
        self._show()

    def set_rows(self, rows) -> None:
        """Rows without a pulse are left out."""
        self.rows = [r for r in rows if len(r.on)]
        axis, above = self.getAxis("left"), self.above.getPlotItem().getAxis("left")
        width = int(above.fixedWidth or above.width())
        axis.setWidth(width)
        short = self.fontMetrics().elidedText
        axis.setTicks([[(-k - 0.6, short(r.name, QtCore.Qt.TextElideMode.ElideRight, width - 6)) for k, r in enumerate(self.rows)]])
        self.setToolTip("\n".join(["Stimulation", *(r.name for r in self.rows)]))
        self.setFixedHeight(ROW_PX * max(1, len(self.rows)) + 6)
        self._show()

    def allowed(self, on: bool) -> None:
        """Off while the plot above it is hidden."""
        self._allowed = bool(on)
        self._show()

    def _show(self, _on=None) -> None:
        self.setVisible(self.switch.on and self._allowed and bool(self.rows))
        self._follow()

    def _follow(self, *_) -> None:
        if self.rows and self.switch.on and self._allowed:
            first, last = self.above.getPlotItem().getViewBox().viewRange()[0]
            self.setXRange(first, last, padding=0)
            draw(self, self.rows, first, last)
