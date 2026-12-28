"""Measuring the laser power at the sample, usually once on a day of recordings, and the log of it (engine: powerlog.py)."""

from __future__ import annotations

import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, icon

from ...engine.twophoton.devices import limit_mw
from ...engine.twophoton.powerlog import SILICON_NM, is_today
from .. import tables, theme
from ..borders import SIDE, UP, Borders
from ..detach import seen
from .laser_panel import LaserPanel
from .psf_page import ago

COLUMNS = ("Measured", "Laser", "Steps", "Highest", "mW per %", "Reading", "Note", "State")


class PowerPage(QtWidgets.QWidget):
    changed = QtCore.Signal()  # another curve holds now

    def __init__(self, engine, problem):
        super().__init__()
        self.engine, self.power, self.problem = engine, engine.sample_power, problem
        self._then = None  # what to do once live view has stopped
        self._stored = self._points = self._was = None
        self._entries = []
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        columns = Borders(SIDE, "columns")
        row.addWidget(columns)
        self.laser = LaserPanel(engine)
        left = QtWidgets.QVBoxLayout()
        left.setSpacing(SIZE["gap"])
        left.addWidget(self._build_settings())
        left.addWidget(self.laser)
        left.addStretch(1)
        side = QtWidgets.QWidget()
        left.setContentsMargins(0, 0, 0, 0)
        side.setLayout(left)
        columns.add(side, 400)
        rows = columns.add(Borders(UP, "rows"), share=1)
        rows.add(self._build_readings(), share=3)
        rows.add(self._build_log(), share=2)
        self.fill_log()

    @property
    def cfg(self) -> dict:
        return self.engine.cfg["power_meter"]

    # ------------------------------------------------------------------ building
    def _spin(self, key, low, high, decimals, step, unit, tip, words=""):
        w = QtWidgets.QDoubleSpinBox()
        w.setRange(low, high)
        w.setDecimals(decimals)
        w.setSingleStep(step)
        w.setSuffix(unit)
        w.setToolTip(tip)
        w.setKeyboardTracking(False)
        theme.word_at_lowest(w, words)
        w.setValue(float(self.cfg[key] or 0))
        w.valueChanged.connect(lambda v: self.cfg.__setitem__(key, v or None if words else v))
        return w

    def _nm_spin(self, i):
        w = QtWidgets.QSpinBox()
        w.setRange(0, 30000)
        w.setSuffix(" nm")
        w.setToolTip("The wavelengths on the data sheet of the sensor. Outside of them it shows too little light.")
        w.setAccessibleName(f"Sensor measures {('from', 'to')[i]}")
        w.setKeyboardTracking(False)
        theme.word_at_lowest(w, "enter it")
        w.setValue(round((self.cfg.get("sensor_nm") or (0, 0))[i]))
        w.valueChanged.connect(self._covers)
        return w

    def _covers(self, *_):
        ends = [float(w.value()) for w in self.covers]
        self.cfg["sensor_nm"] = ends if all(ends) else None

    def _build_settings(self):
        p = theme.Panel("Measure the laser power")
        v = p.body
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.meter_btn = QtWidgets.QPushButton("Connect meter")
        self.meter_btn.setIcon(icon("plug"))
        self.meter_btn.setToolTip("Read a Thorlabs power meter directly. It needs their program Optical Power Monitor on this computer, closed while "
                                  "the meter is used here. Without a meter you type the readings.")
        self.meter_btn.clicked.connect(self._meter)
        self.meter_state = theme.Status(short=True)
        v.addLayout(theme.side_by_side((self.meter_btn, 0), (self.meter_state, 1)))
        top = float(self.engine.cfg["power"]["max_percent"])
        self.first = self._spin("from_percent", 0, top, 1, 5, " %", "First step")
        self.last = self._spin("to_percent", 0, top, 1, 5, " %", "Last step. The limit in mW for animals does not hold during the measurement")
        self.step = self._spin("step_percent", 0.5, 50, 1, 1, " %", "Between two steps")
        self.sensor = self._spin("sensor_max_mw", 0, 100000, 0, 50, " mW", "The most that the sensor takes, as written on it. The measurement ends "
                                 "before a step that would be above it.", "enter it")
        self.settle = self._spin("settle_s", 0.1, 60, 1, 0.5, " s", "Wait after each step before the meter is read: a thermal sensor needs a few "
                                 "seconds")
        self.note = QtWidgets.QLineEdit()
        self.note.setToolTip("Anything to remember about this measurement, for example the objective")
        self.note.setPlaceholderText("saved with it")
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(SIZE["gap"])
        grid.setVerticalSpacing(SIZE["gap"])
        for i, (words, w) in enumerate((("From", self.first), ("To", self.last), ("Step", self.step), ("Sensor takes at most", self.sensor),
                                        ("Wait at each step", self.settle), ("Note", self.note))):
            grid.addWidget(theme.form_field(words, w), i // 2, i % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        v.addLayout(grid)
        self.covers = [self._nm_spin(i) for i in (0, 1)]
        self.covers_row = theme.form_field("Sensor measures from, to", theme.side_by_side(*((w, 1) for w in self.covers)))
        v.addWidget(self.covers_row)
        self.there = QtWidgets.QCheckBox("The sensor is under the objective, no animal" + (", detectors switched off" if self.engine.pmts_by_hand else ""))
        self.there.setToolTip("Asked for each measurement, because the power goes above the limit for animals")
        v.addWidget(self.there)
        self.go = QtWidgets.QPushButton("Measure")
        self.go.setIcon(theme.own_icon("power-meter"))
        self.go.setToolTip("The scanner runs as in a recording and the power goes up in steps. PMTs are off meanwhile. At the end the shutter "
                           "closes and the power goes back.")
        self.go.clicked.connect(self._measure)
        self.enough = QtWidgets.QPushButton("Finish here")
        self.enough.setToolTip("Store the steps so far. Stop, in the top row, ends it without storing anything.")
        self.enough.clicked.connect(self.power.finish)
        v.addLayout(theme.side_by_side((self.go, 1), (self.enough, 1)))
        # ---- typed readings
        self.typing = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(self.typing)
        lay.setContentsMargins(0, 0, 0, 0)
        self.ask = theme.label("Reading")
        self.reading = QtWidgets.QDoubleSpinBox()
        self.reading.setToolTip("Type what the power meter shows for this step, then press Enter")
        self.reading.setRange(-1, 100000)
        self.reading.setDecimals(2)
        self.reading.setSuffix(" mW")
        self.reading.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.reading.setAccessibleName("Reading of the power meter")
        self.reading.lineEdit().returnPressed.connect(self._enter)
        self.next = QtWidgets.QPushButton("Next step")
        self.next.setToolTip("Store this reading and go to the next step (Enter)")
        self.next.clicked.connect(self._enter)
        self.again = QtWidgets.QPushButton("Back")
        self.again.setToolTip("The reading before was wrong: go back to that step")
        self.again.clicked.connect(self.power.back)
        lay.addWidget(self.ask)
        lay.addLayout(theme.side_by_side((self.reading, 1), (self.next, 0), (self.again, 0)))
        v.addWidget(self.typing)
        self.state = theme.Status()
        v.addWidget(self.state)
        return p

    def _build_readings(self):
        p = theme.Panel("Readings")
        v = p.body
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.about = theme.ElidedLabel()
        v.addWidget(self.about)
        self.values = QtWidgets.QTableWidget()
        tables.set_up(self.values, ("Laser power", "At the sample"), ("Laser power", "At the sample"), read_only=True)
        self.values.setFixedWidth(250)
        self.values.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.plot = pg.PlotWidget()
        self.plot.setMouseEnabled(x=False, y=False)
        self.plot.setMenuEnabled(False)
        self.plot.hideButtons()
        self.plot.setLabel("bottom", "Laser power (%)")
        self.plot.setLabel("left", "At the sample (mW)")
        t = theme.current()
        self.curve = self.plot.plot(pen=pg.mkPen(t.accent, width=2), symbol="o", symbolSize=7, symbolPen=None, symbolBrush=pg.mkBrush(t.accent))
        self.limit = pg.InfiniteLine(angle=0, pen=pg.mkPen(t.text, width=1, style=QtCore.Qt.PenStyle.DashLine),
                                     label="Limit for animals: {value:g} mW", labelOpts={"position": 0.2, "color": t.text})
        self.limit.setValue(limit_mw(self.engine.cfg))
        self.plot.addItem(self.limit, ignoreBounds=True)
        self._range([])
        both = QtWidgets.QHBoxLayout()
        both.setSpacing(SIZE["gap"])
        both.addWidget(self.values)
        both.addWidget(self.plot, 1)
        v.addLayout(both, 1)
        return p

    def _build_log(self):
        p = theme.Panel("Measurements")
        p.part_kind = "Log"  # its first name: user profiles keep its own window under it
        v = p.body
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.latest = theme.Status()
        self.use = QtWidgets.QPushButton("Do not use")
        self.use.setToolTip("Keep the selected measurement in the list, but do not calculate mW with it")
        self.use.clicked.connect(self._use)
        self.folder = QtWidgets.QPushButton("Open folder")
        self.folder.setIcon(icon("folder-open"))
        self.folder.setToolTip("laser_power_log.csv has a line for every reading, with date and time")
        self.folder.clicked.connect(lambda: QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(self.power.log.folder.resolve()))))
        v.addLayout(theme.side_by_side((self.latest, 1), (self.use, 0), (self.folder, 0)))
        self.table = QtWidgets.QTableWidget()
        tables.set_up(self.table, COLUMNS, ("Laser", "Steps", "mW per %"), read_only=True)
        for c, w in enumerate((150, 80, 60, 150, 90, 190, 0, 200)):
            self.table.setColumnWidth(c, w)
        self.table.horizontalHeader().setSectionResizeMode(COLUMNS.index("Note"), QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._selected)
        v.addWidget(self.table, 1)
        return p

    # ------------------------------------------------------------------ run
    def _try(self, do, *args):
        try:
            do(*args)
        except Exception as error:
            self.problem(str(error))

    def _meter(self):
        self._try(self.power.disconnect if self.power.connected else self.power.connect)

    def _measure(self):
        if self.engine.state == "live":  # it starts once live view has stopped
            self._then = self._measure
            self.engine.stop()
            return
        self.table.clearSelection()
        self._try(self.power.start, self.note.text().strip())
        if self.power.busy:
            self.there.setChecked(False)  # holds for one measurement, also for one that is stopped: during it the limit for animals does not count

    def _enter(self):
        if self.power.waits_for is not None:
            self.reading.interpretText()
            self._try(self.power.enter, self.reading.value())

    def update_state(self):
        e, m = self.engine, self.power
        if self._then and e.state == "idle":
            do, self._then = self._then, None
            do()
        if m.result is not None and m.result is not self._stored and not m.busy:
            self._stored = m.result
            self.there.setChecked(False)
            self.fill_log(select=m.result["id"])
            self.changed.emit()
        if not seen(self):
            return
        self.laser.update_state()
        self.laser.setEnabled(not m.busy)
        link = m.meter
        self.meter_btn.setEnabled(not m.busy and (link is None or link.answered))
        self.meter_btn.setText("Disconnect meter" if m.connected else "Connect meter")
        shown = ("idle", "Readings are typed") if link is None else \
            ("ok", f"{link.state.get('mw', 0):.2f} mW, {link.label}") if m.connected else \
            ("error", link.error) if link.answered else ("busy", "Connecting")
        self._set(self.meter_state, *shown)
        free = not e.busy_with and e.state in ("idle", "live")
        for w in (self.first, self.last, self.step, self.sensor, self.settle, self.note, self.there):
            w.setEnabled(free)
        told, nm = m.connected and m.meter.driver.nm_range, e.wavelength_nm or 0
        self.covers_row.setVisible(not told and (nm > SILICON_NM or any(w.value() for w in self.covers)))
        for w in self.covers:
            w.setEnabled(free)
        wrong = m.problems()
        self.go.setEnabled(free and not wrong and self.there.isChecked() and self._then is None)
        self.enough.setEnabled(bool(m.busy) and len(m.points) > 1)
        self.typing.setVisible(bool(m.busy) and not m.with_meter)
        for w in (self.reading, self.next):
            w.setEnabled(m.waits_for is not None)
        self.again.setEnabled(m.waits_for is not None and bool(m.points))
        if m.waits_for != self._was:
            self._was = m.waits_for
            if m.waits_for is not None:
                self.ask.setText(f"Reading of the meter at {m.waits_for:g} %")
                self.reading.setFocus()
                self.reading.selectAll()
        if m.busy:
            shown = ("busy" if m.waits_for is None else "active", m.busy)
        elif m.error:
            shown = ("warning" if m.error == "Stopped." else "error", m.error)
        elif wrong:
            shown = ("warning", " ".join(wrong))
        else:
            n = len(m.plan())
            shown = ("", f"{n} steps" + ("" if self.there.isChecked() else ". Put the sensor under the objective and tick the box."))
        self._set(self.state, *shown)
        if m.busy and m.points is not self._points:
            self._points = m.points
            self._show(m.points, f"At {e.wavelength_nm:.0f} nm, now")

    @staticmethod
    def _set(status, *shown):
        if getattr(status, "shown", None) != shown:
            status.shown = shown
            status.set(*shown)

    # ------------------------------------------------------------------ log
    def _show(self, points, about):
        self.about.setText(about)
        self.values.setRowCount(len(points))
        for r, p in enumerate(points):
            for c, text in enumerate((f"{p['percent']:g} %", f"{p['mw']:.2f} mW")):
                item = QtWidgets.QTableWidgetItem(text)
                self.values.setItem(r, c, item)
        self.values.scrollToBottom()
        self.curve.setData([p["percent"] for p in points], [p["mw"] for p in points])
        self._range(points)

    def _range(self, points) -> None:
        """From 0, and always with the limit: how near the readings come to it is what counts."""
        self.plot.setXRange(0, max([100.0, *(p["percent"] for p in points)]), padding=0.02)
        self.plot.setYRange(0, 1.1 * max([self.limit.value(), *(p["mw"] for p in points)]), padding=0)

    def _entry(self) -> dict | None:
        rows = self.table.selectionModel().selectedRows()
        return self._entries[rows[0].row()] if rows else None

    def fill_log(self, select=None):
        log = self.power.log
        self._entries = list(log.entries)
        used = set(map(id, (log.last(d["wavelength_nm"]) for d in log.entries)))
        self.table.blockSignals(True)
        self.table.setRowCount(len(self._entries))
        chosen = 0 if self._entries else None
        for r, d in enumerate(self._entries):
            top = d["points"][-1]
            state = "In use" if id(d) in used else "Can be used" if d["usable"] else "Not used" + (f": {d['why_not']}" if d["why_not"] else "")
            how = "typed" if d["source"] == "typed" else d["meter"] or d["source"]
            for c, text in enumerate((d["measured"][:16], f"{d['wavelength_nm']:.0f} nm", len(d["points"]),
                                      f"{top['mw']:.1f} mW at {top['percent']:g} %", f"{top['mw'] / top['percent']:.2f}" if top["percent"] else "–",
                                      how, d["note"], state)):
                item = QtWidgets.QTableWidgetItem(str(text))
                item.setToolTip(str(text))
                self.table.setItem(r, c, item)
            if d["id"] == select:
                chosen = r
        self.table.blockSignals(False)
        last = log.last()
        if last is None:
            self.latest.set("warning", "The laser power at the sample was not measured yet")
        else:
            self.latest.set("ok" if is_today(last["measured"]) else "warning",
                            f"Last measured {ago(last['measured'])} ({last['measured'][:16]}) at {last['wavelength_nm']:.0f} nm")
        self.table.clearSelection()
        if chosen is not None:
            self.table.selectRow(chosen)
        self._selected()

    def _selected(self):
        d = self._entry()
        self.use.setEnabled(d is not None)
        self.folder.setEnabled(bool(self._entries))
        if self.power.busy:
            return  # the running one is shown
        if d is None:
            self._show([], "Measure, or select a line of the list")
            return
        self.use.setText("Do not use" if d["usable"] else "Use again")
        off = f". Up to {100 * d['off_line']:.1f} % off a straight line" if d.get("off_line") is not None else ""
        self._show(d["points"], f"{d['measured'][:16]}, {d['wavelength_nm']:.0f} nm{off}" + (f". {d['ended']}" if d.get("ended") else ""))

    def _use(self):
        d, why = self._entry(), ""
        if d["usable"]:
            why, ok = QtWidgets.QInputDialog.getText(self, "Do not use this measurement", "Reason (kept with it):")
            if not ok:
                return
        self._try(self.power.set_usable, d["id"], not d["usable"], why.strip())
        self.fill_log(select=d["id"])
        self.changed.emit()

    def refresh(self):
        d = self._entry()
        self.limit.setValue(limit_mw(self.engine.cfg))
        self.fill_log(select=d["id"] if d else None)
