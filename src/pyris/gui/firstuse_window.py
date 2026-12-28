"""The checklist for a device or driver that pyRIS has never run (engine/firstuse.py): what its driver needs, what to confirm before anything moves or
lights, the checks one by one, and a report for GitHub.

It moves, lights and switches nothing. The one thing that it sends to a device is Stop: with the red button, and when a check with a risk is said to fail.
"""

from __future__ import annotations

import threading
import time

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon, set_kind

from ..drivers import catalogue, untested
from ..engine import alone, firstuse, helpers, journal, report
from ..engine.firstuse import FAILS, SKIPPED, WORKS
from . import theme

ANSWERS = (("", "Not done"), (WORKS, "Works"), (FAILS, "Does not work"), (SKIPPED, "Cannot be checked"))
DOTS = {"": "idle", WORKS: "ok", FAILS: "error", SKIPPED: "warning"}


class _Answer(QtWidgets.QComboBox):
    def wheelEvent(self, ev):  # the list is scrolled, no answer is changed
        ev.ignore()


class _Row(QtWidgets.QWidget):
    """One check: what to do, what should happen, the answer, and what was seen."""

    said = QtCore.Signal(object)  # the check

    def __init__(self, number: int, trial, check):
        super().__init__()
        self.trial, self.check, self.number = trial, check, str(number)
        g = QtWidgets.QGridLayout(self)
        g.setContentsMargins(0, 0, 0, SIZE["gap"])
        g.setHorizontalSpacing(SIZE["gap"])
        g.setVerticalSpacing(2)
        g.setColumnStretch(1, 1)
        self.dot = theme.StateDot("idle", self.number)
        self.dot.setMinimumWidth(44)
        self.do = theme.label(check.do, "", wrap=True, whole=True)
        self.see = theme.label(f"Should be: {check.see}", wrap=True, whole=True)
        self.answer = _Answer()
        self.answer.setToolTip("What came out when you did this check at the device")
        self.answer.setAccessibleName(f"Check {number}")
        for value, words in ANSWERS:
            self.answer.addItem(words, value)
        self.text = QtWidgets.QLineEdit(trial.text(check))
        self.text.setToolTip("What you saw or measured. It goes into the report")
        self.text.setAccessibleName(f"What was seen in check {number}")
        self.lock = theme.label("", wrap=True, whole=True)
        g.addWidget(self.dot, 0, 0)
        g.addWidget(self.do, 0, 1)
        g.addWidget(self.answer, 0, 2)
        g.addWidget(self.see, 1, 1)
        g.addWidget(self.text, 2, 1)
        g.addWidget(self.lock, 3, 1)
        self.answer.activated.connect(self._answered)
        self.text.editingFinished.connect(self._noted)
        self.show_state("")

    def _answered(self, _i) -> None:
        self.trial.set(self.check, self.answer.currentData(), self.text.text().strip())
        self.said.emit(self.check)

    def _noted(self) -> None:
        if self.text.text().strip() != self.trial.text(self.check):
            self.trial.set(self.check, self.trial.answer(self.check), self.text.text().strip())

    def show_state(self, why: str) -> None:
        """why: it is locked. An answer that was given can still be taken back."""
        now = self.trial.answer(self.check)
        if not self.answer.view().isVisible():
            self.answer.setCurrentIndex(self.answer.findData(now))
        self.dot.set_status(DOTS[now], self.number)
        self.answer.setEnabled(not why or bool(now))
        self.text.setVisible(not why and bool(self.check.ask) or bool(now) or bool(self.text.text()))
        self.text.setPlaceholderText("What happened instead?" if now == FAILS else self.check.ask or "Notes")
        self.lock.setText("" if now else why)
        self.lock.setVisible(bool(why) and not now)


class FirstUseWindow(QtWidgets.QDialog):
    CONFIRMED_S = 15 * 60  # so long the ticks hold without an answer: then somebody else may be at the setup

    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("pyRIS: try untested devices")
        self.resize(860, 860)
        self.engine = engine
        self.trials = firstuse.trials(engine.cfg)
        self.trial = None
        self.found: list = []  # the state of the driver, by a thread
        self.report_window = None
        self.rows: list[_Row] = []
        self.ticks: list[QtWidgets.QCheckBox] = []
        self._confirmed_at = 0.0
        self._recording, self._looked = True, 0.0
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(*4 * (SIZE["padding"],))
        lay.setSpacing(SIZE["gap"])
        self.choice = QtWidgets.QComboBox()
        self.choice.setAccessibleName("Device")
        self.choice.setToolTip("Which device is checked. Those that pyRIS has never been used with are in this list")
        self.choice.addItems([f"{catalogue.kind_name(t.kind)}: {t.name}" for t in self.trials])
        self.head = theme.Status()
        lay.addWidget(self.choice)
        lay.addWidget(self.head)
        self.area = QtWidgets.QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.area.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        lay.addWidget(self.area, 1)
        row = QtWidgets.QHBoxLayout()
        self.stop_btn = theme.stop_motion_button("Stop", "Stops this device: a stage or manipulator stands still, lights and lasers go off")
        self.stop_btn.setAutoDefault(False)
        self.stop_btn.clicked.connect(self._stop)
        self.close_btn = QtWidgets.QPushButton("Close")
        self.close_btn.setToolTip("Closes this window. Your answers are kept")
        self.close_btn.clicked.connect(self.close)
        self.report_btn = QtWidgets.QPushButton("Report…")
        self.report_btn.setToolTip("Make an issue for pyRIS on GitHub from this checklist. You see and change the text first")
        self.report_btn.clicked.connect(self._report)
        set_kind(self.report_btn, "primary")
        for b in (self.close_btn, self.report_btn):
            b.setAutoDefault(False)
        row.addWidget(self.stop_btn)
        row.addStretch(1)
        row.addWidget(self.close_btn)
        row.addWidget(self.report_btn)
        lay.addLayout(row)
        self.choice.currentIndexChanged.connect(self._open)
        self._open(0)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(250)

    # ------------------------------------------------------------------ one device
    def _open(self, i: int) -> None:
        self.trial = t = self.trials[i] if 0 <= i < len(self.trials) else None
        self.rows, self.ticks, self.found, self._confirmed_at = [], [], [], 0.0
        self.report_btn.setEnabled(t is not None)
        self.choice.setVisible(t is not None)
        inside = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(inside)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(SIZE["gap"])
        self.area.setWidget(inside)
        self.stop = None if t is None else firstuse.stopper(self.engine, t.kind)
        self.stop_btn.setVisible(self.stop is not None)
        if t is None:
            self.head.set("ok", "pyRIS has been used with every device of this setup before.")
            return
        panel = theme.Panel("1  Driver")
        self.driver_rows = QtWidgets.QVBoxLayout()
        body = theme.body_layout(panel)
        body.addLayout(self.driver_rows)
        self.device_row = theme.Status("busy", "Device")
        body.addWidget(self.device_row)
        if t.note:
            body.addWidget(theme.Status("warning", t.note))
        self._looking = theme.Status("busy", "Looking for the driver")
        self.driver_rows.addWidget(self._looking)
        v.addWidget(panel)
        words, missing = firstuse.limits(t.cfg, t.kind)
        if t.before:
            panel = theme.Panel("2  Before you go on")
            body = theme.body_layout(panel)
            if words:
                body.addWidget(theme.Status("error" if missing else "", f"{words}." + (f" Enter in Settings first: {missing}." if missing else "")))
            for text in t.before:
                box = QtWidgets.QCheckBox(text)
                box.setToolTip(f"Tick it when it is so. The ticks go off after {self.CONFIRMED_S // 60} minutes without an answer")
                box.toggled.connect(self._ticked)
                self.ticks.append(box)
                body.addWidget(box)
            v.addWidget(panel)
        panel = theme.Panel(f"{3 if t.before else 2}  Checks")
        body = theme.body_layout(panel)
        body.addWidget(theme.label("Do each one in the pages of pyRIS, then say here what came out. This list moves and switches nothing.", wrap=True))
        for n, c in enumerate(t.checks, 1):
            r = _Row(n, t, c)
            r.said.connect(self._said)
            self.rows.append(r)
            body.addWidget(r)
        v.addWidget(panel)
        v.addStretch(1)
        made: list = []
        self._made = made

        def look():
            try:
                made.append(firstuse.driver_state(t))
            except Exception as error:
                made.append([firstuse.Found("Driver", "error", f"{type(error).__name__}: {error}")])
        threading.Thread(target=look, name="driver state", daemon=True).start()
        self.refresh()

    def _other_device(self) -> None:
        """With `auto`: the checklist of the one that has answered."""
        kind = self.trial.kind
        self.trials = firstuse.trials(self.engine.cfg)
        at = next((i for i, t in enumerate(self.trials) if t.kind == kind), 0)
        self.choice.blockSignals(True)
        self.choice.clear()
        self.choice.addItems([f"{catalogue.kind_name(t.kind)}: {t.name}" for t in self.trials])
        self.choice.setCurrentIndex(at)
        self.choice.blockSignals(False)
        self._open(at)

    def _ticked(self, on: bool) -> None:
        if on:
            self._confirmed_at = time.monotonic()
        self.refresh()

    def confirmed(self) -> bool:
        if self._confirmed_at and time.monotonic() - self._confirmed_at > self.CONFIRMED_S:
            self._confirmed_at = 0.0
            for box in self.ticks:
                box.setChecked(False)
        return all(box.isChecked() for box in self.ticks)

    def _said(self, check) -> None:
        if self.trial.answer(check) == FAILS and check.risk and self.stop is not None:
            self._stop()
        if self._confirmed_at:
            self._confirmed_at = time.monotonic()
        self.refresh()

    def _stop(self) -> None:
        try:
            self.stop()
        except Exception as error:
            self.engine._msg(f"Stop was not confirmed: {error}. Switch the device off by hand.", "ERROR")

    # ------------------------------------------------------------------ what is seen
    def refresh(self) -> None:
        t = self.trial
        if t is None:
            return
        if self._made and self._looking is not None:
            self.found = self._made[0]
            self._looking.deleteLater()
            self._looking = None
            for f in self.found:
                self.driver_rows.addWidget(theme.Status(f.state, f"{f.name}: {f.text}"))
        if time.monotonic() - self._looked > 0.5:
            self._looked = time.monotonic()
            if firstuse.changed(self.engine.cfg, t):
                self._other_device()
                return
            self._recording = helpers.recording() or bool(alone.running())
        there, label = self.device_now = firstuse.device_state(self.engine, t.kind)
        self.device_row.set("busy" if there is None else "ok" if there else "error",
                            "The device is starting" if there is None else f"The device answers{': ' + label if label else ''}" if there else
                            f"The device does not answer{': ' + label if label else ''}. Press Connect all on the page Devices after a change")
        confirmed = self.confirmed()
        for r in self.rows:
            r.show_state(t.locked(r.check, confirmed, bool(there), self._recording))
        most = t.most()
        until = " Until the first checks work: at most " + " or ".join(f"{v:g} {firstuse.UNITS[u]}" for u, v in most.items()) + "." if most else ""
        if t.failed:
            self.head.set("error", f"{len(t.failed)} of {len(t.checks)} checks failed. Do not go on with this device: report it.{until}")
        elif t.all_work:
            self.head.set("ok", "Everything works. Please report that too: then this device is no longer called untested, for everybody.")
        elif t.done == 0 and t.outdated():
            self.head.set("warning", f"The driver or its settings have changed since the last checks. Please do them again.{until}")
        else:
            self.head.set("active", f"{t.done} of {len(t.checks)} checks done.{until}")

    def _report(self) -> None:
        from .report_window import ReportWindow
        if self.report_window is None:
            t, found, (there, label) = self.trial, list(self.found), self.device_now
            self.report_window = ReportWindow(self, make=lambda names: report.of_device(t, found, there, label, journal.log_file(), names))
            self.report_window.finished.connect(self._reported)
        self.report_window.show()
        self.report_window.raise_()
        self.report_window.activateWindow()

    def _reported(self, _result) -> None:
        self.report_window = None

    def done(self, result: int) -> None:
        """Enter in a field must not close it, and what was written last is kept."""
        for r in self.rows:
            r._noted()
        self.timer.stop()
        super().done(result)


class TryButton(QtWidgets.QPushButton):
    """For the page Devices of every program. Hidden where pyRIS has been used with every device, or with simulated ones."""

    def __init__(self, engine):
        super().__init__("Try untested devices…")
        self.engine, self.window_ = engine, None
        self.setIcon(icon("check"))
        self.setToolTip("A checklist for devices that pyRIS has never been used with: what to look at first, and a report if something does not work")
        self.clicked.connect(self._open)
        if not untested(engine.cfg):
            self.hide()

    def _open(self) -> None:
        if self.window_ is None:
            self.window_ = FirstUseWindow(self.engine, self.window())
            self.window_.finished.connect(self._closed)
        self.window_.show()
        self.window_.raise_()
        self.window_.activateWindow()

    def _closed(self, _result) -> None:
        self.window_ = None
