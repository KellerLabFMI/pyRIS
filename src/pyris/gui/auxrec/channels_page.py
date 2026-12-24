"""Channels page of the auxiliary recorder: which inputs are recorded, in which order, and what they are."""

from __future__ import annotations

import copy

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ...engine.auxrec.settings import START_IN, check
from ...engine.config import save_overrides
from .. import theme

COLUMNS = (("name", "Name"), ("input", "Input"), ("values", "Values"), ("key", "Key"), ("description", "Description"))


class ChannelsPage(QtWidgets.QWidget):
    def __init__(self, engine):
        super().__init__()
        self.cfg, self.engine = engine.cfg, engine
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        panel = theme.Panel("Channels")
        lay.addWidget(panel)
        panel.body.addWidget(theme.label(
            "In the order in which they are in the file. Values, key and description are only written to the .ach file.", wrap=True))
        self.table = QtWidgets.QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels([words for _, words in COLUMNS])
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        head = self.table.horizontalHeader()
        for c, width in enumerate((170, 90, 130, 260)):
            self.table.setColumnWidth(c, width)
        head.setStretchLastSection(True)
        panel.body.addWidget(self.table, 1)
        trigger = QtWidgets.QHBoxLayout()
        trigger.setSpacing(SIZE["gap"])
        self.trigger = QtWidgets.QComboBox()
        self.trigger.setMinimumWidth(170)
        self.threshold = QtWidgets.QDoubleSpinBox()
        self.threshold.setRange(-10, 10)
        self.threshold.setSuffix(" V")
        trigger.addWidget(theme.form_field(START_IN, self.trigger))
        trigger.addWidget(theme.form_field("High above", self.threshold))
        trigger.addStretch(1)
        panel.body.addLayout(trigger)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        self.msg = theme.Status()
        for words, do in (("Add channel", self._add), ("Remove channel", self._remove)):
            b = QtWidgets.QPushButton(words)
            b.clicked.connect(lambda _=False, do=do: do())
            row.addWidget(b)
        row.addWidget(self.msg, 1)
        for words, do in (("Cancel", self.load), ("Apply", self.apply)):
            b = QtWidgets.QPushButton(words)
            b.clicked.connect(lambda _=False, do=do: do())
            row.addWidget(b)
        panel.body.addLayout(row)
        self.table.itemChanged.connect(lambda item: self._names() if item.column() == 0 else None)
        self.load()

    def _wanted(self) -> dict:
        return {**self.cfg, **(self.cfg.get("_pending") or {})}

    def load(self) -> None:
        cfg = self._wanted()
        self.table.setRowCount(0)
        for c in cfg["channels"]:
            self._add(c)
        self._names()
        self.trigger.setCurrentText(cfg["trigger"]["channel"])
        self.threshold.setValue(float(cfg["trigger"]["threshold_v"]))
        self.msg.clear()

    def _add(self, channel: dict | None = None) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        for c, (key, _) in enumerate(COLUMNS):
            self.table.setItem(r, c, QtWidgets.QTableWidgetItem(str((channel or {}).get(key) or "")))
        if channel is None:
            self.table.setCurrentCell(r, 0)

    def _remove(self) -> None:
        for r in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(r)
        self._names()

    def _text(self, r: int, c: int) -> str:
        item = self.table.item(r, c)
        return item.text().strip() if item is not None else ""

    def _names(self) -> None:
        now = self.trigger.currentText()
        self.trigger.clear()
        self.trigger.addItems([n for r in range(self.table.rowCount()) if (n := self._text(r, 0))])
        self.trigger.setCurrentIndex(max(0, self.trigger.findText(now, QtCore.Qt.MatchFlag.MatchExactly)))

    def apply(self) -> None:
        if self.engine.state == "recording":
            self.msg.set("error", "Not during a recording.")
            return
        old = self._wanted()
        new = copy.deepcopy(old)
        new["channels"] = [{key: self._text(r, c) for c, (key, _) in enumerate(COLUMNS)}
                           for r in range(self.table.rowCount())]
        new["trigger"] = {"channel": self.trigger.currentText(), "threshold_v": self.threshold.value()}
        try:
            check(new)
            path = save_overrides(self.cfg, {k: new[k] for k in ("channels", "trigger")})
        except (ValueError, OSError) as error:
            self.msg.set("error", str(error))
            return
        self.cfg.setdefault("_pending", {}).update({k: new[k] for k in ("channels", "trigger")})
        self.msg.set("warning", f"Saved to {path.name}. Restart the program to use them.")
