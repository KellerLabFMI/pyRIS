"""The view Spikes: the units that the spike sorting has found, their numbers, and everything about one of them.

Left the mean waveform of each unit, in the middle every spike as a dot (what looks alike lies together), right the numbers of each unit. A click on a dot shows
the waveform of that spike over the mean of its unit, and below it the signal around it, with all spikes of this unit in its colour; beside that the
intervals between its spikes. A click on a line of the table does the same with the newest spike of that unit. A click beside the dots ends it.
"""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, plot_pen

from ...engine.ephys.detectors import DEFAULTS, channels_of
from ...engine.ephys.units import INTERVALS_MS, NOW_S, SHORT_MS, shape_of
from .. import tables, theme
from ..reset_view import ResetView

NEAR = 12  # pixels from a dot, for a click
AROUND_S = 0.5  # of the signal, before and after a spike
LOWEST = 96  # pixels, of a plot
BAND = 90  # of 255, how the waveforms of the chosen unit vary
FAINT = 70  # of 255, what does not belong to the chosen unit
COLUMNS = {
    "Unit": "",
    "Spikes": "Since the units are known, or since the last Listen",
    "Rate (Hz)": "Spikes per second since the units are known, or since the last Listen",
    f"Last {NOW_S:g} s": f"Spikes per second in the last {NOW_S:g} s",
    "Peak": "The lowest value of the mean waveform, on the electrode where it is largest. Of the filtered signal",
    "Width (ms)": "From the lowest to the highest value after it, in the mean waveform of the filtered signal. –: the waveform is still rising at its end",
    f"< {SHORT_MS:g} ms": f"Intervals between two spikes that are shorter than {SHORT_MS:g} ms, in % of all. Many mean that the unit has the spikes of several cells. "
                          "The detector itself finds no second spike within its own pause ({:g} ms), so also a few say something",
}


def color(unit: int, faint: bool = False):
    c = plot_pen(unit - 1).color()
    if faint:
        c.setAlpha(FAINT)
    return c


def _plot(x: str, y: str) -> pg.PlotWidget:
    p = pg.PlotWidget()
    p.setMouseEnabled(x=False, y=False)
    p.setMinimumHeight(LOWEST)
    p.setMenuEnabled(False)
    p.hideButtons()
    p.getPlotItem().getAxis("left").setWidth(56)
    p.getPlotItem().getAxis("bottom").enableAutoSIPrefix(False)
    p.setLabel("bottom", x)
    p.setLabel("left", y)
    return p


class UnitsView(QtWidgets.QWidget):
    def __init__(self, engine):
        super().__init__()
        self.engine, self.cfg = engine, engine.cfg
        self.view = self.detector = self.chosen = None  # what the core told; settings of its detector; (sample, unit) of the chosen spike
        self._wave = self._trace = None  # its waveform; (sample at 0 s, s, values, whether no more of it will come, words)
        self.waves, self.space = _plot("Means, time (ms)", ""), _plot("Component 1", "Component 2")
        self.trace, self.intervals = _plot("", ""), _plot("Intervals (ms)", "")
        self.intervals.getPlotItem().getAxis("left").setWidth(36)  # whole numbers
        self.waves.setToolTip("The mean waveform of each unit, of a group its electrodes side by side. White or black: the chosen spike. "
                              "The band around the mean of the chosen unit: one standard deviation of its spikes, up and down")
        self.trace.setToolTip("The filtered signal of the electrode where the unit is largest, its spikes in its colour. The mouse wheel zooms")
        self.intervals.setToolTip("How many intervals there are between two spikes of the unit, by their length")
        self.trace.setMouseEnabled(x=True, y=False)
        self.trace.setLimits(xMin=-AROUND_S, xMax=AROUND_S)
        self.reset = ResetView(self._whole_trace)
        self.reset.add(self.trace)
        self.space.scene().sigMouseClicked.connect(self._clicked)
        self.space.setToolTip("Every dot is a spike. Click on one to see its waveform, and the signal of this unit around it")
        self.table = QtWidgets.QTableWidget()
        tables.set_up(self.table, COLUMNS, numbers=COLUMNS, read_only=True)
        for c, words in enumerate(COLUMNS.values()):
            self.table.horizontalHeaderItem(c).setToolTip(words)
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.table.cellClicked.connect(lambda row, _c: self.choose_unit(int(self.table.item(row, 0).text())))
        top, left, row = QtWidgets.QHBoxLayout(), QtWidgets.QVBoxLayout(), QtWidgets.QHBoxLayout(self)
        top.addWidget(self.waves, 3)
        top.addWidget(self.intervals, 2)
        left.addLayout(top, 1)
        left.addWidget(self.trace, 1)
        row.setContentsMargins(0, 0, 0, 0)
        row.addLayout(left, 4)
        row.addWidget(self.space, 3)
        row.addWidget(self.table, 4)
        for lay in (top, left, row):
            lay.setSpacing(SIZE["gap"])
        self.means, self.wave = {}, self._curve(self.waves)  # unit: its curve; that of the chosen spike
        self.band = QtWidgets.QGraphicsPathItem()  # one standard deviation around the mean of the chosen unit
        self.band.setPen(pg.mkPen(None))
        self.waves.addItem(self.band)
        self.dots, self.ring = pg.ScatterPlotItem(size=4, pen=None), pg.ScatterPlotItem(size=12, brush=None)
        for item in (self.dots, self.ring):
            self.space.addItem(item)
        self._soon = QtCore.QTimer(self, interval=60)  # until everything about the chosen spike is there
        self._soon.timeout.connect(self._complete)
        self._show_more()

    @staticmethod
    def _curve(plot) -> pg.PlotCurveItem:
        """Of several electrodes side by side, with gaps between them."""
        curve = pg.PlotCurveItem(connect="finite")
        curve.setSegmentedLineMode("on")
        plot.addItem(curve)
        return curve

    # ------------------------------------------------------------------ what is there
    def forget(self) -> None:
        """Another detector, or the units are learned again."""
        self.view = self.detector = None
        for curve in self.means.values():
            self.waves.removeItem(curve)
        self.means = {}
        self.band.setPath(QtGui.QPainterPath())
        self.dots.clear()
        self.table.setRowCount(0)
        self.choose(None)

    def draw(self, view: dict) -> None:
        """view: of one detector, as the core tells it."""
        s = view["sorting"]
        detector = next((d for d in self.cfg["event_detectors"] if d["name"] == view["name"]), None)
        if self.view is not None and (detector is None or view["name"] != self.view["name"]
                                      or any(s[k] != self.view["sorting"][k] for k in ("since", "begun"))):
            self.forget()
        if detector is None or view is self.view or not s["means"] or not len(s["points"]):
            return
        self.view, self.detector = view, {**DEFAULTS["spikes"], **detector}
        self._show_waves()
        self._show_dots()
        self._show_numbers()

    @property
    def _channels(self) -> list[str]:
        return channels_of(self.detector)

    @property
    def _units(self) -> str:
        """Of the signal."""
        return next((c["units"] for c in self.cfg["channels"] if c["name"] == self._channels[0]), "").replace("uV", "µV")

    def _mean(self, unit: int) -> np.ndarray | None:
        """[samples x channels]"""
        wave = self.view["sorting"]["means"].get(unit)
        return None if wave is None else wave.reshape(-1, len(self._channels))

    # ------------------------------------------------------------------ one of them
    def _clicked(self, ev) -> None:
        box = self.space.getPlotItem().vb
        if self.view is None or ev.button() != QtCore.Qt.MouseButton.LeftButton or not box.sceneBoundingRect().contains(ev.scenePos()):
            return
        points, at = self.view["sorting"]["points"], box.mapSceneToView(ev.scenePos())
        points = points[points[:, 2] > 0]
        if not len(points):
            return
        far = np.hypot(*((points[:, k] - at_) / size for k, at_, size in zip((0, 1), (at.x(), at.y()), box.viewPixelSize())))
        k = int(np.argmin(far))
        self.choose((int(points[k, 3]), int(points[k, 2])) if far[k] <= NEAR else None)

    def choose_unit(self, unit: int) -> None:
        """Its newest spike."""
        points = self.view["sorting"]["points"] if self.view else np.zeros((0, 4))
        points = points[points[:, 2] == unit]
        if len(points):
            self.choose((int(points[:, 3].max()), unit))

    def choose(self, spike: tuple[int, int] | None) -> None:
        """spike: (sample, unit). None: no one."""
        self.chosen, self._wave, self._trace = spike, None, None
        self._show_more()
        if spike is None:
            self._soon.stop()
            self.ring.clear()
            self.table.clearSelection()
        else:
            try:
                self.engine.look_at_spike(self.view["name"], spike[0])
            except RuntimeError:  # the board is gone: its waveform cannot be shown
                self._wave = np.zeros(0)
            self._soon.start()
            self._complete()
        if self.view is not None:
            self._show_waves()
            self._show_dots()
            self._show_numbers()

    def _show_more(self) -> None:
        for p in (self.trace, self.intervals):
            p.setVisible(self.chosen is not None)

    def _complete(self) -> None:
        """What was still missing of the chosen spike."""
        if self.chosen is None or self.view is None:
            return
        at, unit = self.chosen
        told = self.engine.spike
        if self._wave is None and told is not None and told[:2] == (self.view["name"], at):
            self._wave = np.zeros(0) if told[2] is None else told[2].reshape(-1, len(self._channels))
            self._show_waves()
        if self._trace is None or not self._trace[3]:
            self._show_trace(unit, at)
        if self._wave is not None and self._trace is not None and self._trace[3]:
            self._soon.stop()

    # ------------------------------------------------------------------ display
    def _show_waves(self) -> None:
        """The electrodes of a group side by side."""
        before, chosen = float(self.detector["before_ms"]), self.chosen[1] if self.chosen else None

        def show(curve, wave, pen):
            t = np.arange(len(wave) + 1) / self.engine.rate * 1000 - before
            t = np.concatenate([t + c * (t[-1] - t[0] + 0.2) for c in range(wave.shape[1])])
            y = np.pad(wave, ((0, 1), (0, 0)), constant_values=np.nan).T.ravel()  # not a number: a gap
            curve.setData(t, y, pen=pen, connect="finite")
            return t[0], t[-1], np.nanmin(y), np.nanmax(y)
        ends = []
        for unit in sorted(u for u in self.view["sorting"]["means"] if u):
            if unit not in self.means:
                self.means[unit] = self._curve(self.waves)
            faint = chosen is not None and unit != chosen
            self.means[unit].setZValue(0 if faint else 1)
            ends.append(show(self.means[unit], self._mean(unit), pg.mkPen(color(unit, faint), width=1 if faint else 2)))
        path = QtGui.QPainterPath()
        if chosen in self.means:
            mean, spread = self._mean(chosen), self.view["sorting"]["spreads"][chosen].reshape(-1, len(self._channels))
            x = self.means[chosen].xData.reshape(len(self._channels), -1)
            for c, t in enumerate(x[:, :-1]):  # the last one is the gap
                up, down = mean[:, c] + spread[:, c], mean[:, c] - spread[:, c]
                path.addPolygon(QtGui.QPolygonF([QtCore.QPointF(*p) for p in zip(np.append(t, t[::-1]).tolist(), np.append(up, down[::-1]).tolist())]))
            ends = [(x[0, 0], x[-1, -1], (mean - spread).min(), (mean + spread).max())]  # as large as it can be: the others may go beyond the plot
            shade = color(chosen)
            shade.setAlpha(BAND)
            self.band.setBrush(shade)
        self.band.setPath(path)
        self.waves.setLabel("bottom", "Means ± SD, time (ms)" if chosen in self.means else "Means, time (ms)")
        self.wave.setVisible(self._wave is not None and len(self._wave) > 0)
        if self.wave.isVisible():
            self.wave.setZValue(2)
            ends.append(show(self.wave, self._wave, pg.mkPen(theme.current().text, width=1)))
        if ends:
            first, last, low, top = (float(f(e)) for f, e in zip((min, max, min, max), zip(*ends)))
            room = max(0.05 * (top - low), 1e-9)
            self.waves.setXRange(first, last, padding=0)
            self.waves.setYRange(low - room, top + room, padding=0)
        self.waves.setLabel("left", self._units)

    def _show_dots(self) -> None:
        points, chosen = self.view["sorting"]["points"], self.chosen[1] if self.chosen else None
        points = points[points[:, 2] > 0]
        units = points[:, 2].astype(int)
        brushes = {u: pg.mkBrush(color(u, chosen is not None and u != chosen)) for u in np.unique(units).tolist()}
        self.dots.setData(points[:, 0], points[:, 1], brush=[brushes[u] for u in units.tolist()])
        if self.chosen:
            of = points[points[:, 3] == self.chosen[0]]  # after some time there are newer ones instead
            self.ring.setData(of[:, 0], of[:, 1], pen=pg.mkPen(theme.current().text, width=2))
        self.space.enableAutoRange()

    def _show_numbers(self) -> None:
        numbers, chosen = self.engine.numbers_of_units(self.view["name"]), self.chosen[1] if self.chosen else None
        self.table.setRowCount(len(numbers))
        self.table.horizontalHeaderItem(4).setText(f"Peak ({self._units})")
        self.table.horizontalHeaderItem(6).setToolTip(list(COLUMNS.values())[6].format(float(self.detector["timeout_ms"])))
        for row, n in enumerate(numbers):
            wave = self._mean(n.unit)
            shape = None if wave is None else shape_of(wave, self.engine.rate)
            words = (str(n.unit), f"{n.spikes:,}", f"{n.rate_hz:.2f}", f"{n.now_hz:.1f}", "–" if shape is None else f"{shape.peak:.3g}",
                     "–" if shape is None or shape.width_ms is None else f"{shape.width_ms:.2f}", "–" if n.short_percent is None else f"{n.short_percent:.1f} %")
            for column, text in enumerate(words):
                if (item := self.table.item(row, column)) is None:
                    item = QtWidgets.QTableWidgetItem()
                    self.table.setItem(row, column, item)
                if item.text() != text:
                    item.setText(text)
            self.table.item(row, 0).setForeground(color(n.unit))
            if n.unit == chosen:
                if self.table.currentRow() != row or not self.table.selectedItems():
                    self.table.selectRow(row)
                self._show_intervals(n)

    def _show_intervals(self, n) -> None:
        self.intervals.clear()
        self.intervals.plot(np.arange(INTERVALS_MS + 1), n.intervals, stepMode="center", fillLevel=0, brush=color(n.unit), pen=None)
        self.intervals.addItem(pg.InfiniteLine(SHORT_MS, angle=90, pen=pg.mkPen(theme.current().text2, width=1)), ignoreBounds=True)
        self.intervals.setXRange(0, INTERVALS_MS, padding=0)
        self.intervals.setYRange(0, max(1, 1.05 * int(n.intervals.max())), padding=0)

    def _show_trace(self, unit: int, at: int) -> None:
        """The electrode on which the unit is largest. If the spike came too long ago, the newest one of this unit instead."""
        wave, points = self._mean(unit), self.view["sorting"]["points"]
        channel = self._channels[0 if wave is None else shape_of(wave, self.engine.rate).channel]
        band = self.detector["low_hz"], self.detector["high_hz"]
        words = f"{channel}, time from this spike (s)"
        if self._trace is not None:
            at = self._trace[0]  # the same as before, of which more is there now
        got = self.engine.around_spike(channel, at, AROUND_S, band)
        if got is None and self._trace is None:
            of = points[points[:, 2] == unit]
            at = int(of[:, 3].max()) if len(of) else at
            got = self.engine.around_spike(channel, at, AROUND_S, band)
            words = f"{channel}, time from the newest spike of this unit (s). That around the chosen one is not kept any more"
        elif self._trace is not None:
            words = self._trace[4]
        if got is None:
            self.trace.clear()
            self._trace = at, None, None, True, f"{channel}: the signal around this spike is not kept any more"
            self.trace.setLabel("bottom", self._trace[4])
            return
        t, y, whole = got
        new, self._trace = self._trace is None, (at, t, y, whole, words)
        self.trace.clear()
        if not len(t):
            return
        curve = self.trace.plot(t, y, pen=pg.mkPen(theme.current().text2, width=1))
        curve.setDownsampling(auto=True, method="peak")
        curve.setClipToView(True)
        mine = np.full(len(y), np.nan)  # what belongs to the spikes of this unit
        before, after = (round(float(self.detector[k]) * self.engine.rate / 1000) for k in ("before_ms", "after_ms"))
        first = at + round(t[0] * self.engine.rate)
        for k in points[points[:, 2] == unit, 3].astype(np.int64) - first:
            if 0 <= k < len(y):
                part = slice(max(0, k - before), k + after)
                mine[part] = y[part]
        self.trace.plot(t, mine, pen=pg.mkPen(color(unit), width=2), connect="finite").curve.setSegmentedLineMode("on")
        self.trace.addItem(pg.InfiniteLine(0, angle=90, pen=pg.mkPen(theme.current().text2, width=1, style=QtCore.Qt.PenStyle.DashLine)), ignoreBounds=True)
        self.trace.setLabel("bottom", words)
        self.trace.setLabel("left", self._units)
        low, top = float(y.min()), float(y.max())
        room = max(0.05 * (top - low), 1e-9)
        self.trace.setYRange(low - room, top + room, padding=0)
        if new:
            self.reset.clear()
            self._whole_trace()

    def _whole_trace(self) -> None:
        self.trace.setXRange(-AROUND_S, AROUND_S, padding=0)
