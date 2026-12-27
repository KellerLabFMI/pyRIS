"""The window for a trigger that a user writes: the script, all data that it can use with their names, and a try with what was just recorded."""

from __future__ import annotations

import threading
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon, set_kind

from ...engine.stim.base import Field
from ...engine.triggers.live import hub
from ...engine.triggers.script import data_of, look_at, names_in_script, needed, tried
from ...engine.triggers.settings import LINK, SCRIPT, in_ms
from ...engine.triggers.sources import absent
from .. import tables, theme
from ..stim_generator import number_box

HEADERS = ("Name in the script", "What it is", "Unit", "Now")
ALL, MISSING = "All sources", "Not connected"
LAST = Field("", "", " s", lo=1, hi=60, decimals=0, start=20)
BLOCK_S = 0.005
MOST_BYTES = 200_000
CONNECT = "Its values can be used here too. Switch on Give the data on {} (Settings, Triggers), and enter the name of that computer here (Settings, Triggers)"
INFO = "pyRIS calls trigger() whenever new samples were read, every few ms. The trigger comes when its answer changes from False to True.\n" \
       "Name in the brackets of trigger(...) what you need. Each trace is a numpy array with its last second, the newest sample last; " \
       "SECONDS in the script changes how much.\nValues of the other sources come less often than the samples of the recorder, and later: each stays until the next one is there. nan: there was none yet, "\
       "or the camera found nothing.\nThe script can import what is installed with pyRIS. It runs in a process of its own: an error or a slow script ends " \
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
        self.resize(1280, 800)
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
        self.plot.setMenuEnabled(False)
        self.plot.setMouseEnabled(x=True, y=False)
        self.plot.setMinimumHeight(150)
        self.plot.hide()
        script.body.addWidget(self.plot, 2)
        columns.addWidget(script)

        # ---- the data
        data = theme.Panel("Data that you can use")
        self.which = theme.ShortCombo(18)
        self.which.setAccessibleName("Source")
        self.which.help = "Only this source in the table"
        self.which.activated.connect(lambda _: self._show_source())
        data.body.addLayout(theme.side_by_side((theme.label("Double-click a name to put it into the script", wrap=True), 1), (self.which, 1)))
        self.table = QtWidgets.QTableWidget()
        tables.set_up(self.table, HEADERS, ("Now",), read_only=True)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        head.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.table.setWordWrap(False)  # one line for each, so that all sources are seen; all of the words are in the tooltip
        self.table.setTextElideMode(QtCore.Qt.TextElideMode.ElideRight)
        self.table.cellDoubleClicked.connect(lambda r, _: self._insert(self.rows[r].name if self.rows[r] is not None else ""))
        data.body.addWidget(self.table, 1)
        columns.addWidget(data)
        columns.setSizes([590, 690])

        self.cancel_btn, self.use_btn = QtWidgets.QPushButton("Cancel"), QtWidgets.QPushButton("Use this script")
        self.cancel_btn.setToolTip("Closes the window. The script that was used before stays")
        self.use_btn.setToolTip("Closes the window. From now on this script decides when it is given")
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

    @property
    def recorded(self) -> set:
        """Those of the recorder."""
        return {c["name"] for c in self.channels if not c.get("group")}

    def load(self) -> None:
        """The script and the data as they are now."""
        self.setWindowTitle(f"Trigger script of {self.fields.name}")
        self.edit.setPlainText(self.fields.t["script"])
        free = self.fields.starts.isEnabled()
        self.edit.setReadOnly(not free)
        self.load_btn.setEnabled(free)
        self.use_btn.setVisible(free)
        self.cancel_btn.setText("Cancel" if free else "Close")
        self._fill()
        self.plot.hide()
        self.tried.clear()
        self._show_values()

    def _fill(self) -> None:
        """All data, one source after the other, each below a line that says where it comes from."""
        self._listed = self._there()
        data, groups = data_of(self.channels), {}
        for d in data:
            groups.setdefault(d.group if d.trace else None, []).append(d)
        self.rows: list = []  # Data of each row, None: it is a line about a source
        self.heads: list = []  # (label, title of its source)
        self._part: list = []  # of each row, the words of the source that it belongs to
        table = self.table
        table.setUpdatesEnabled(False)
        table.clearSpans()
        table.setRowCount(0)
        for title in [*(g for g in groups if g is not None), None]:
            self._part_now = "Given by pyRIS" if title is None else self._where(title)
            self._head(title)
            for d in groups[title]:
                r = self._row(d)
                for c, text in enumerate((d.name, d.what, d.unit, "")):
                    item = QtWidgets.QTableWidgetItem(text)
                    item.setToolTip(f"{d.trace}: {d.what}" if d.trace else d.what)
                    table.setItem(r, c, item)
        self._part_now = MISSING
        for s in hub.series():
            if not s.signals:
                self._head(None, f"{self._where(s.title)}: no values yet", "They are listed here once there are some: fibers that were found, or a network that tracks body parts, for example")
        for title, place in absent(self.fields.engine.cfg, {s.kind for s in hub.series()}):
            self._head(None, f"{title}, on {place}: not connected" if place else f"{title}: not open", CONNECT.format(place) if place else
                       "Open its page on this computer, then its values are listed here")
        chosen = self.which.currentText()
        self.which.clear()
        self.which.addItems([ALL, *dict.fromkeys(self._part)])
        self.which.setCurrentIndex(max(0, self.which.findText(chosen)))
        self._show_source()
        table.setUpdatesEnabled(True)

    def _show_source(self) -> None:
        """The rows of the chosen source."""
        only = self.which.currentText()
        for r, part in enumerate(self._part):
            self.table.setRowHidden(r, only != ALL and part != only)

    def _there(self) -> tuple:
        return self.names, tuple(s.title for s in hub.series())

    def _row(self, d) -> int:
        self.rows.append(d)
        self._part.append(self._part_now)
        self.table.insertRow(len(self.rows) - 1)
        return len(self.rows) - 1

    def _head(self, title, words: str = "", more: str = "") -> None:
        r = self._row(None)
        line = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(line)
        lay.setContentsMargins(SIZE["gap"], 0, SIZE["gap"], 0)
        label = theme.label(words or "Given by pyRIS")
        lay.addWidget(label)
        if more:
            lay.addWidget(theme.info_sign(more))
        lay.addStretch(1)
        self.table.setSpan(r, 0, 1, self.table.columnCount())
        self.table.setCellWidget(r, 0, line)
        if title is not None:
            self.heads.append((label, title))

    def _where(self, title: str) -> str:
        """The source and its computer. Without a title: the recorder."""
        if not title:
            link = self.fields.engine.link if self.fields.t["source"] == LINK else None
            return f"Auxiliary recorder, on {link.words() if link is not None else 'this computer'}"
        return f"{title}, on {next((s.place for s in hub.series() if s.title == title), '') or 'this computer'}"

    def _source(self, title: str) -> str:
        """Where the values of this source come from, and how late."""
        s, where = next((s for s in hub.series() if s.title == title), None), self._where(title)
        return where if s is None else f"{where}: does not answer" if not s.there else f"{where}: about {in_ms(s.late[0])} later" if s.late else where

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._timer.start()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._timer.stop()

    def _latest(self, names, seconds):
        """(rate, samples) of these traces."""
        t, v = self.fields.stim.latest(names, seconds, self.fields.t["source"])
        return 1 / (t[1] - t[0]) if len(t) > 1 else 0.0, v

    def _show_values(self) -> None:
        if self._there() != self._listed:  # a source has come, or has other signals
            at = self.table.verticalScrollBar().value()
            self._fill()
            self._typed()
            self.table.verticalScrollBar().setValue(at)
        names = [d.trace for d in self.rows if d is not None and d.trace]
        _, v = self._latest(names, 0.1)
        now = dict(zip(names, v[-1])) if len(v) else {}
        for r, d in enumerate(self.rows):
            if d is not None and d.trace:
                self.table.item(r, 3).setText(f"{now[d.trace]:.2f}" if np.isfinite(now.get(d.trace, np.nan)) else "\u2013")
        for label, title in self.heads:
            label.setText(self._source(title))
        reads = self.fields.stim.reads(self.fields.t["source"])
        self.try_btn.setEnabled(not self._trying and reads)
        if not reads and not self._trying:
            self.tried.set("idle", "Listen first (Auxiliary recorder)")
        elif self.tried.text().startswith("Listen first"):
            self.tried.clear()

    def _typed(self) -> None:
        look = look_at(self.edit.toPlainText(), self.names)
        self.status.set("error" if look.problems else "ok", " ".join(look.problems) or f"Can be used. It needs {', '.join(look.uses) or 'none of the data'}")

    def _insert(self, name: str) -> None:
        if name and not self.edit.isReadOnly():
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
        text, names = self.edit.toPlainText(), self.names
        look = look_at(text, names)
        if self._trying or look.problems or not self.fields.stim.reads(self.fields.t["source"]):
            return
        uses = [names[k] for k in needed(text, names)]
        rate, v = self._latest(uses, self.last.value())
        if not uses:  # it needs only the time
            rate, v = self._latest(names[:1], self.last.value())
            v = v[:, :0]
        v = v[np.isfinite(v[:, [n in self.recorded for n in uses]]).all(axis=1)]  # from the start of listening on
        if not rate or not len(v):
            return self.tried.set("idle", "No samples yet: try again in some seconds")
        self._trying = True
        self.try_btn.setEnabled(False)
        self.tried.set("busy", "The script runs with these samples")

        def work():
            said = []
            try:
                at = tried(text, names, rate, v, max(1, round(BLOCK_S * rate)), said=said.append)
                self._done.emit((rate, v, uses, at, said), None)
            except (Exception, SystemExit) as error:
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
        units = {c["name"]: c.get("unit", "V") for c in self.channels}
        same = len({units.get(u) for u in uses}) < 2
        self.plot.clear()
        self.plot.setLabel("left", units.get(uses[0], "") if uses and same else "" if same else "Each in its own range")
        t = (np.arange(len(v)) - len(v) + 1) / rate
        for k in range(len(uses)):
            y = v[:, k]
            if not same and np.isfinite(y).any():
                low, high = np.nanmin(y), np.nanmax(y)
                y = (y - low) / (high - low or 1)
            theme.add_trace(self.plot, theme.signal_pen(k)).setData(t, y)
        for i in at:
            self.plot.addItem(pg.InfiniteLine(t[min(i, len(t) - 1)], pen=pg.mkPen(theme.COLOR["accent"], width=1.5)))
        self.plot.setXRange(t[0], 0, padding=0)
        self.plot.show()

    def keyPressEvent(self, event) -> None:
        """Enter in the script is a new line, not a button."""
        if event.key() not in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter):
            super().keyPressEvent(event)

