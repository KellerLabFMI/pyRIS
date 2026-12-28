"""The panel "Test inputs" of the Channels pages: what each input reads now, to check a wire while it is being entered.

It only looks at what the program reads anyway. Nothing is started, saved or changed by it.
"""

from __future__ import annotations

import time

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from labstyle import plot_pen

from . import tables, theme

HEADERS = ("Name", "Input", "Now", "Lowest", "Highest")
NUMBERS = HEADERS[2:]
ROLE = QtCore.Qt.ItemDataRole.UserRole


class InputTests(theme.Panel):
    SHOWN_S = 5.0  # of the chosen input, in the plot
    RANGE_S = 2.0  # of the lowest and the highest value: long enough to read those of a short pulse
    EVERY_S = 0.25  # numbers that change faster cannot be read

    def __init__(self, engine, read, changes: str):
        """read(seconds, column): (time in s, 0 is now; values in the units of the channels [samples x channels]) of all channels, or with a column
        only of this one, [samples x 1]. changes: when a channel that was changed is read, in words."""
        super().__init__("Test inputs")
        self.engine, self.read, self.changes = engine, read, changes
        self._shown, self._at = None, 0.0
        self.body.addWidget(theme.label(f"What each input reads now, and its range in the last {self.RANGE_S:g} s. Choose one to see its signal.", wrap=True))
        self.table = QtWidgets.QTableWidget()
        self.table.setAccessibleName("Test inputs")
        tables.set_up(self.table, HEADERS, numbers=NUMBERS, read_only=True)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        for c, width in enumerate((64, 92, 80, 80), 1):
            self.table.setColumnWidth(c, width)
        self.table.itemSelectionChanged.connect(self._chosen)
        self.body.addWidget(self.table, 3)
        self.plot = pg.PlotWidget()
        self.plot.setMouseEnabled(x=False, y=False)
        self.plot.setMenuEnabled(False)
        self.plot.hideButtons()
        self.plot.setLabel("bottom", "Time (s)")
        self.plot.setXRange(-self.SHOWN_S, 0, padding=0)
        self.plot.setMinimumHeight(140)
        self.plot.getPlotItem().setLimits(minYRange=0.01)  # an input that stands still is not blown up
        self.curve = self.plot.plot(pen=plot_pen(0), skipFiniteCheck=True)
        self.curve.setDownsampling(auto=True, method="peak")
        self.body.addWidget(self.plot, 2)
        self.status = theme.Status("idle", "")
        self.body.addWidget(self.status)
        self._rows()

    # ------------------------------------------------------------------ rows
    def _channels(self) -> list[tuple]:
        """(name, input, units) of those that are read now, not of those that are being entered."""
        return [(c["name"], str(c.get("input") or ""), c.get("units", "V")) for c in self.engine.cfg["channels"]]

    def _rows(self) -> None:
        """One for each channel, made anew when others are read."""
        channels = self._channels()
        if channels == self._shown:
            return
        chosen = self._input()
        self._shown = channels
        self.table.setRowCount(0)
        self.table.setRowCount(len(channels))
        for r, (name, line, _) in enumerate(channels):
            for c, text in enumerate((name, line, "–", "–", "–")):
                self.table.setItem(r, c, QtWidgets.QTableWidgetItem(text))
            for c, text in enumerate((name, line)):
                self.table.item(r, c).setToolTip(text)
        self.choose(chosen)
        if self.table.currentRow() < 0 and channels:
            self.table.selectRow(0)

    def _input(self) -> str:
        r = self.table.currentRow()
        return self._shown[r][1] if self._shown and 0 <= r < len(self._shown) else ""

    def choose(self, line: str) -> None:
        """The input to see, for example that of the row the user is changing. One that is not read yet changes nothing."""
        r = next((r for r, (_, own, _) in enumerate(self._shown) if line and own.lower() == line.strip().lower()), None)
        if r is not None and r != self.table.currentRow():
            self.table.selectRow(r)

    def _chosen(self) -> None:
        r = self.table.currentRow()
        if 0 <= r < len(self._shown):
            name, _, units = self._shown[r]
            self.plot.setLabel("left", f"{name} ({units})")
            self.curve.setData([], [])
            self._at = 0.0  # drawn at the next look

    # ------------------------------------------------------------------ values
    @staticmethod
    def _text(value: float, units: str = "") -> str:
        return "–" if not np.isfinite(value) else f"{value:.3f} {units}".rstrip() if units in ("", "V") else f"{value:.1f} {units}"

    def update_state(self) -> None:
        """Called again and again while the page is open."""
        now = time.monotonic()
        if now - self._at < self.EVERY_S:
            return
        self._at = now
        self._rows()
        if self.engine.state not in ("live", "recording"):
            self._nothing("Nothing is read now. Press Listen to see the inputs.")
            return
        _, v = self.read(self.RANGE_S, None)
        if not len(v) or v.shape[1] != len(self._shown):  # it has just begun, or other channels have just been taken
            self._nothing("No values yet")
            return
        last, low, high = v[-1], v.min(axis=0), v.max(axis=0)
        for r, (_, _, units) in enumerate(self._shown):
            for c, text in ((2, self._text(last[r], units)), (3, self._number(low[r], units)), (4, self._number(high[r], units))):
                self.table.item(r, c).setText(text)
        self.status.set("active", f"Listening. {self.changes}")
        r = self.table.currentRow()
        if r >= 0:
            t, trace = self.read(self.SHOWN_S, r)
            self.curve.setData(t, trace[:, 0])

    def _number(self, value: float, units: str) -> str:
        """Without the units, which stand in the column before."""
        return self._text(value, units).split(" ")[0]

    def _nothing(self, words: str) -> None:
        self.status.set("idle", words)
        for r in range(self.table.rowCount()):
            for c in range(2, len(HEADERS)):
                if self.table.item(r, c).text() != "–":
                    self.table.item(r, c).setText("–")
        self.curve.setData([], [])
