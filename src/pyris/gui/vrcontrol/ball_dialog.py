"""Calibrate the ball: turn it by hand a known number of times, several times over, and keep the mean
(engine/vrcontrol/calibration.py)."""

from __future__ import annotations

import math

from PySide6 import QtCore, QtWidgets

from labstyle import icon

from ...engine.vrcontrol.calibration import CROSSTALK, FORWARD, ROTATION, SPREAD_PERCENT, measure, together
from .. import tables, theme

UNITS = {FORWARD: "cm", ROTATION: "degrees"}
TITLES = {FORWARD: "Forward", ROTATION: "Rotation"}


class BallDialog(QtWidgets.QDialog):
    WIDTH = 460  # of the text

    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Calibrate the ball")
        self.engine = engine
        self.measured = {FORWARD: [], ROTATION: []}
        self._runs = False
        v = QtWidgets.QVBoxLayout(self)
        v.addWidget(self._text(
            "Without an animal: put a mark on the ball. Press Start, turn the ball by hand as a running animal would, exactly the "
            "number of turns entered here, and press Turned. Turn it slowly and evenly. Do this three times.\n\n"
            "Rotation is optional: turn the ball about its vertical axis, as an animal would that turns.\n\n"
            "The outputs stay at 0 V. Repeat it after a change of the ball, of the sensor or of its place."))
        self.diameter = self._spin(0.1, 1000, float(engine.cfg["ball"]["diameter_cm"]), " cm", 1,
                                   "Measure it: an error of 1 % here is an error of 1 % in every speed")
        self.turns = self._spin(1, 100, 5, "", 0, "More turns make the result more exact")
        self.what = QtWidgets.QComboBox()
        self.what.setToolTip("Which way you turn the ball in this measurement")
        for key, words in TITLES.items():
            self.what.addItem(words, key)
        v.addLayout(theme.side_by_side(theme.form_field("Diameter of the ball", self.diameter), theme.form_field("Turns", self.turns),
                                       theme.form_field("Direction", self.what)))
        self.go = QtWidgets.QPushButton("Start")
        self.go.setIcon(icon("play"))
        self.go.setToolTip("Start, then turn the ball by hand. Press again when it has made all turns")
        self.go.clicked.connect(self._go)
        self.undo = QtWidgets.QPushButton("Remove the last one")
        self.undo.setToolTip("Takes the last measurement out of the table")
        self.undo.clicked.connect(self._undo)
        self.count = theme.label("", "numbers")
        row = QtWidgets.QHBoxLayout()
        for w in (self.go, self.undo, self.count):
            row.addWidget(w)
        row.addStretch(1)
        v.addLayout(row)
        self.table = QtWidgets.QTableWidget()
        tables.set_up(self.table, ("Direction", "Per 1000 counts", "Note"), ("Per 1000 counts",), read_only=True)
        self.table.setSelectionMode(QtWidgets.QTableWidget.SelectionMode.NoSelection)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setMinimumHeight(150)
        v.addWidget(self.table)
        self.result = self._text("")
        v.addWidget(self.result)
        self.problem = theme.Status()
        self.problem.setMinimumWidth(self.WIDTH)
        v.addWidget(self.problem)
        box = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        self.keep = box.addButton("Use this calibration", QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        self.keep.setToolTip("Saves the result for this setup. Speeds are in cm/s from then on")
        box.button(QtWidgets.QDialogButtonBox.StandardButton.Cancel).setToolTip(theme.LEAVE)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        v.addWidget(box)
        self._order: list[str] = []  # directions in the order of the measurements
        self.timer = QtCore.QTimer(self, interval=100)
        self.timer.timeout.connect(self._tick)
        self.timer.start()
        self._problem("")
        self._show()

    def _text(self, words):
        w = theme.label(words, wrap=True)
        w.setMinimumWidth(self.WIDTH)
        return w

    def _spin(self, low, high, value, suffix, decimals, tip):
        w = QtWidgets.QDoubleSpinBox()
        w.setDecimals(decimals)
        w.setRange(low, high)
        w.setValue(value)
        w.setSuffix(suffix)
        w.setToolTip(tip)
        w.valueChanged.connect(self._show)
        return w

    # ------------------------------------------------------------------ measuring
    def _problem(self, words):
        self.problem.set("error" if words else "", str(words))
        self.problem.setVisible(bool(words))
        self._fit()

    def _go(self):
        self._problem("")
        try:
            if not self._runs:
                self.engine.start_calibration()
                self._runs = True
            else:
                self.engine.stop()
                self._runs = False
                what = self.what.currentData()
                self.measured[what].append(measure(what, self.engine.turned, self.turns.value(), math.pi * self.diameter.value(),
                                                   self.engine.ball.LARGEST))
                self._order.append(what)
        except (ValueError, RuntimeError) as error:
            self._problem(str(error))
        self._show()

    def _undo(self):
        self._problem("")
        self.measured[self._order.pop()].pop()
        self._show()

    def _tick(self):
        if self._runs and self.engine.mode != "calibration":  # the sensor is gone; the log says why
            self._runs = False
            self._problem(self.engine.log[-1][2] if self.engine.log else "The measurement has ended.")
            self._show()
        t = self.engine.turned
        self.count.setText(f"{t.forward if self.what.currentData() == FORWARD else t.rotation:.0f} counts" if self._runs else "")

    def _show(self, *_):
        runs = self._runs
        self.go.setText("Turned" if runs else "Start")
        self.go.setIcon(icon("check" if runs else "play"))
        self.what.setEnabled(not runs)
        self.turns.setEnabled(not runs)
        # the values below were made with this diameter
        self.diameter.setEnabled(not runs and not self.measured[FORWARD])
        self.diameter.setToolTip("Remove the measurements to change it" if self.measured[FORWARD] else
                                 "Measure it: an error of 1 % here is an error of 1 % in every speed")
        self.undo.setEnabled(not runs and bool(self._order))
        rows, seen = [], dict.fromkeys(self.measured, 0)
        for what in self._order:
            m = self.measured[what][seen[what]]
            seen[what] += 1
            note = ("Turned the other way" if m.value * self.measured[what][0].value < 0 else f"{100 * m.crosstalk:.0f} % of the other direction: turned askew, or the sensor is at an angle"
                    if m.crosstalk > CROSSTALK else "")
            rows.append((TITLES[what], f"{abs(1000 * m.value):.4g} {UNITS[what]}", note))
        self.table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for k, text in enumerate(row):
                item = QtWidgets.QTableWidgetItem(text)
                item.setToolTip(text)
                self.table.setItem(i, k, item)
        self.table.resizeColumnToContents(0)
        self.table.resizeColumnToContents(1)
        words, usable = [], bool(self.measured[FORWARD])
        for what, values in self.measured.items():
            if not values:
                continue
            try:
                mean, spread = together(values)
            except ValueError as error:
                words.append(f"{TITLES[what]}: {error}")
                usable = False
                continue
            words.append(f"{TITLES[what]}: {abs(1000 * mean):.4g} {UNITS[what]} per 1000 counts, " +
                         (f"measured {len(values)} times, at most {spread:.1f} % from the mean." if len(values) > 1 else "measured once.") +
                         (" Measure again: they differ too much." if spread > SPREAD_PERCENT else ""))
            fastest = min(m.fastest for m in values)
            if what == FORWARD and fastest:
                words.append(f"The sensor is right up to at least {fastest:.0f} cm/s.")
        self.result.setText("\n".join(words) or "Nothing measured yet.")
        self.keep.setEnabled(usable and not runs)
        self._fit()

    def _fit(self):
        """Wrapped texts do not ask for their height by themselves."""
        self.result.setMinimumHeight(self.result.heightForWidth(max(self.WIDTH, self.result.width())))
        self.adjustSize()

    # ------------------------------------------------------------------ the end
    def accept(self):
        try:
            self.engine.calibrate(self.measured[FORWARD], self.measured[ROTATION], self.diameter.value())
        except (OSError, ValueError, RuntimeError) as error:
            self._problem(f"The calibration was not saved: {error}")
            return
        super().accept()

    def done(self, result):
        self.timer.stop()
        if self._runs:
            self._runs = False
            try:
                self.engine.stop()
            except RuntimeError:
                pass  # the log and the window behind say that it does not stop
        super().done(result)
