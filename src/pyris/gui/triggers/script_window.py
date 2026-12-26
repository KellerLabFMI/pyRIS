"""The window for a trigger that a user writes: the script, all data that it can use with their names, and a try with what was just recorded."""

from __future__ import annotations

import threading
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon, set_kind

from ...engine.stim.base import Field
from ...engine.triggers.script import data_of, look_at, names_in_script, tried
from ...engine.triggers.settings import SCRIPT
from .. import tables, theme
from ..stim_generator import number_box

HEADERS = ("Name in the script", "What it is", "Unit", "Now")
LAST = Field("", "", " s", lo=1, hi=60, decimals=0, start=20)
BLOCK_S = 0.005
MOST_BYTES = 200_000
INFO = "pyRIS calls trigger() whenever new samples were read, every few ms. The trigger comes when its answer changes from False to True.\n" \
       "Name in the brackets of trigger(...) what you need. Each trace is a numpy array with its last second, in volts, the newest sample last; " \
       "SECONDS in the script changes how much.\nThe script can import what is installed with pyRIS. It runs in a process of its own: an error or a slow script ends " \
       "the script, never the recording."


class ScriptEdit(QtWidgets.QPlainTextEdit):
    """A file that is dropped here is loaded, not named."""
    dropped = QtCore.Signal(str)

    def canInsertFromMimeData(self, source) -> bool:
        return source.hasUrls() or super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source) -> None:
        files = [u.toLocalFile() for u in source.urls() if u.isLocalFile()]
        if files:
            self.dropped.emit(files[0])
        else:
            super().insertFromMimeData(source)


class ScriptWindow(QtWidgets.QDialog):
    _done = QtCore.Signal(object, object)

    def __init__(self, fields):
        """fields: the TriggerFields that it belongs to."""
        super().__init__(fields)
        self.fields = fields
        self.setModal(False)
        self.resize(1180, 720)
        self._trying = False
        lay = QtWidgets.QVBoxLayout(self)
        lay.setSpacing(SIZE["gap"])
        columns = QtWidgets.QSplitter()
        columns.setChildrenCollapsible(False)
        lay.addWidget(columns, 1)

        # ---- the script
        script = theme.Panel("Script")
        self.load_btn, self.save_btn = QtWidgets.QPushButton("Load file…"), QtWidgets.QPushButton("Save as…")
        self.load_btn.setIcon(icon("folder-open"))
        self.load_btn.setToolTip("A Python file with a function trigger(...). It can also be dropped into the script below")
        self.load_btn.clicked.connect(self._choose)
        self.save_btn.clicked.connect(self._save)
        script.body.addLayout(theme.side_by_side((theme.label("Drop a .py file here, or write it below"), 1), (theme.info_sign(INFO), 0), (self.load_btn, 0), (self.save_btn, 0)))
        self.edit = ScriptEdit()
        set_kind(self.edit, "log")
        self.edit.setLineWrapMode(QtWidgets.QPlainTextEdit.LineWrapMode.NoWrap)
        self.edit.setTabStopDistance(4 * self.edit.fontMetrics().horizontalAdvance(" "))
        self.edit.dropped.connect(self.load_file)
        self.edit.textChanged.connect(self._typed)
        script.body.addWidget(self.edit, 3)
        self.status = theme.Status()
        script.body.addWidget(self.status)
        self.last = number_box(LAST)
        self.last.setValue(LAST.start)
        self.try_btn = QtWidgets.QPushButton("Try it")
        self.try_btn.setToolTip("Would the trigger have come in what was just recorded? Nothing is given")
        self.try_btn.clicked.connect(self.try_it)
        self.tried = theme.Status()
        script.body.addLayout(theme.side_by_side((theme.label("Try it with the last"), 0), (self.last, 0), (self.try_btn, 0), (self.tried, 1)))
        self.plot = pg.PlotWidget()
        self.plot.setLabel("bottom", "Time (s), now at the right. Lines: here the trigger would have come")
        self.plot.setLabel("left", "V")
        self.plot.setMenuEnabled(False)
        self.plot.setMouseEnabled(x=True, y=False)
        self.plot.setMinimumHeight(150)
        self.plot.hide()
        script.body.addWidget(self.plot, 2)
        columns.addWidget(script)

        # ---- the data
        data = theme.Panel("Data that you can use")
        data.body.addWidget(theme.label("Double-click a name to put it into the script", wrap=True))
        self.table = QtWidgets.QTableWidget()
        tables.set_up(self.table, HEADERS, ("Now",), read_only=True)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        head.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.table.setWordWrap(True)
        self.table.cellDoubleClicked.connect(lambda r, _: self._insert(self.table.item(r, 0).text()))
        data.body.addWidget(self.table, 1)
        columns.addWidget(data)
        columns.setSizes([640, 540])

        self.cancel_btn, self.use_btn = QtWidgets.QPushButton("Cancel"), QtWidgets.QPushButton("Use this script")
        set_kind(self.use_btn, "primary")
        self.cancel_btn.clicked.connect(self.close)
        self.use_btn.clicked.connect(self._use)
        for b in (self.load_btn, self.save_btn, self.try_btn, self.cancel_btn, self.use_btn):
            b.setAutoDefault(False)
        lay.addLayout(theme.side_by_side((QtWidgets.QWidget(), 1), (self.cancel_btn, 0), (self.use_btn, 0)))
        self._done.connect(self._show_tried)
        self._timer = QtCore.QTimer(self, interval=300)
        self._timer.timeout.connect(self._show_values)

    # ------------------------------------------------------------------ what it shows
    @property
    def channels(self) -> list[dict]:
        return self.fields.traces(self.fields.t["source"])

    @property
    def names(self) -> tuple:
        return tuple(c["name"] for c in self.channels)

    def load(self) -> None:
        """The script and the data as they are now."""
        self.setWindowTitle(f"Trigger script of {self.fields.name}")
        self.edit.setPlainText(self.fields.t["script"])
        free = self.fields.starts.isEnabled()
        self.edit.setReadOnly(not free)
        self.load_btn.setEnabled(free)
        self.use_btn.setVisible(free)
        self.cancel_btn.setText("Cancel" if free else "Close")
        self.data = data_of(self.channels)
        self.table.setRowCount(len(self.data))
        for r, d in enumerate(self.data):
            for c, text in enumerate((d.name, d.what, d.unit, "")):
                item = QtWidgets.QTableWidgetItem(text)
                item.setToolTip(f"Trace {d.trace}. {d.what}" if d.trace else d.what)
                self.table.setItem(r, c, item)
        self.table.resizeRowsToContents()
        self.plot.hide()
        self.tried.clear()
        self._show_values()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._timer.start()
        QtCore.QTimer.singleShot(0, self.table.resizeRowsToContents)  # the words wrap in the width that the column has now

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._timer.stop()

    def _latest(self, seconds):
        """(rate, samples) of the traces, or None if nothing is read."""
        latest = self.fields.latest()
        if latest is None:
            return None
        t, v = latest(seconds)
        if len(t) < 2 or v.shape[1] != len(self.names):
            return None
        whole = np.isfinite(v).all(axis=1)
        return 1 / (t[1] - t[0]), v[whole]

    def _show_values(self) -> None:
        got = self._latest(0.1)
        for r, d in enumerate(self.data):
            if d.trace:
                value = f"{got[1][-1, self.names.index(d.trace)]:.2f}" if got is not None and len(got[1]) and d.trace in self.names else "\u2013"
                self.table.item(r, 3).setText(value)
        self.try_btn.setEnabled(not self._trying and got is not None)
        if got is None and not self._trying:
            self.tried.set("idle", "Listen first (Auxiliary recorder)")
        elif self.tried.text().startswith("Listen first"):
            self.tried.clear()

    def _typed(self) -> None:
        look = look_at(self.edit.toPlainText(), self.names)
        self.status.set("error" if look.problems else "ok", " ".join(look.problems) or f"Can be used. It needs {', '.join(look.uses) or 'none of the data'}")

    def _insert(self, name: str) -> None:
        if not self.edit.isReadOnly():
            self.edit.insertPlainText(name)
            self.edit.setFocus()

    # ------------------------------------------------------------------ files
    def _choose(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Load a trigger script", "", "Python (*.py)")
        if path:
            self.load_file(path)

    def load_file(self, path: str) -> None:
        try:
            with open(path, "rb") as f:
                raw = f.read(MOST_BYTES + 1)
            if len(raw) > MOST_BYTES:
                raise ValueError("it is too large for a script.")
            self.edit.setPlainText(raw.decode("utf-8-sig"))
        except Exception as error:
            self.status.set("error", f"{Path(path).name} cannot be loaded: {error}")

    def _save(self) -> None:
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save the trigger script", "trigger.py", "Python (*.py)")
        if path:
            try:
                Path(path).write_text(self.edit.toPlainText(), encoding="utf-8")
                self.status.set("ok", f"Saved as {Path(path).name}")
            except OSError as error:
                self.status.set("error", f"It cannot be saved: {error}")

    def _use(self) -> None:
        self.fields._put(starts=SCRIPT, script=self.edit.toPlainText())
        if self.fields.t["script"] == self.edit.toPlainText():
            self.close()
        else:
            self.status.set("error", "It cannot be changed now.")

    # ------------------------------------------------------------------ a try
    def try_it(self) -> None:
        got = self._latest(self.last.value())
        text, names = self.edit.toPlainText(), self.names
        look = look_at(text, names)
        if self._trying or got is None or look.problems:
            return
        rate, v = got
        self._trying = True
        self.try_btn.setEnabled(False)
        self.tried.set("busy", "The script runs with these samples")

        def work():
            said = []
            try:
                at = tried(text, names, rate, v, max(1, round(BLOCK_S * rate)), said=said.append)
                self._done.emit((rate, v, look.uses, at, said), None)
            except Exception as error:
                self._done.emit(None, str(error) or type(error).__name__)
        threading.Thread(target=work, name="try trigger script", daemon=True).start()

    def _show_tried(self, got, error) -> None:
        self._trying = False
        self.try_btn.setEnabled(True)
        if error is not None:
            self.tried.set("error", error[0].upper() + error[1:])
            self.plot.hide()
            return
        rate, v, uses, at, said = got
        n = len(at)
        self.tried.set("ok", (f"It would have come {n} time{'s' * (n != 1)} in {len(v) / rate:.0f} s" if n else f"It would not have come in these {len(v) / rate:.0f} s")
                       + (f". It says: {said[-1]}" if said else ""))
        known = names_in_script(self.names)
        self.plot.clear()
        t = (np.arange(len(v)) - len(v) + 1) / rate
        for k, name in enumerate(u for u in uses if u in known and known[u] in self.names):
            theme.add_trace(self.plot, theme.signal_pen(k)).setData(t, v[:, self.names.index(known[name])])
        for i in at:
            self.plot.addItem(pg.InfiniteLine(t[min(i, len(t) - 1)], pen=pg.mkPen(theme.COLOR["accent"], width=1.5)))
        self.plot.setXRange(t[0], 0, padding=0)
        self.plot.show()

    def keyPressEvent(self, event) -> None:
        """Enter in the script is a new line, not a button."""
        if event.key() not in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter):
            super().keyPressEvent(event)

