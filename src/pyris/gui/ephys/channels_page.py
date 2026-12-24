"""Channels page: which inputs are recorded, in which order, and in what units."""

from __future__ import annotations

import copy

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ...engine.auxrec.settings import START_IN
from ...engine.config import save_overrides
from ...engine.ephys.settings import check
from .. import tables, theme

COLUMNS = (("name", "Name"), ("input", "Input"), ("units", "Units"), ("per_volt", "Units per volt"), ("gain", "Gain"))
NUMBERS = ("per_volt", "gain")


class ChannelsPage(QtWidgets.QWidget):
    def __init__(self, engine):
        super().__init__()
        self.cfg, self.engine = engine.cfg, engine
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        panel = theme.Panel("Channels")
        lay.addWidget(panel)
        panel.body.addWidget(theme.label(
            "In the order in which they are in the file. Units per volt: for 1 V at the input with a gain of 1, as in the manual of the amplifier; "
            "empty if it is not known yet. The gain is what is set at the amplifier.", wrap=True))
        self.table = QtWidgets.QTableWidget()
        tables.set_up(self.table, [words for _, words in COLUMNS], numbers=("Units per volt", "Gain"))
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        for c, width in enumerate((200, 160, 90, 130, 110)):
            self.table.setColumnWidth(c, width)
        panel.body.addWidget(self.table, 1)
        self.boxes = {}
        trigger = QtWidgets.QHBoxLayout()
        trigger.setSpacing(SIZE["gap"])
        for key, words, tip in (("vm", "Membrane potential", "For the seal test and the sweeps"), ("im", "Membrane current", "For the seal test and the sweeps"),
                                ("readback", "Command, read back", "The input that records the command output. Protocols are timed by it"),
                                ("trigger", START_IN, "")):
            box = self.boxes[key] = QtWidgets.QComboBox()
            box.setMinimumWidth(170)
            box.setToolTip(tip)
            trigger.addWidget(theme.form_field(words, box))
        self.threshold = QtWidgets.QDoubleSpinBox()
        self.threshold.setRange(-1e5, 1e5)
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
        for key, box in self.boxes.items():
            box.setCurrentText(cfg["trigger"]["channel"] if key == "trigger" else cfg["patch"][key])
        self.threshold.setValue(float(cfg["trigger"]["threshold"]))
        self.msg.clear()

    def _add(self, channel: dict | None = None) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        for c, (key, _) in enumerate(COLUMNS):
            value = (channel or {"units": "V", "per_volt": 1.0, "gain": 1.0}).get(key)
            self.table.setItem(r, c, QtWidgets.QTableWidgetItem("" if value is None else f"{value:g}" if key in NUMBERS else str(value)))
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
        names = [n for r in range(self.table.rowCount()) if (n := self._text(r, 0))]
        for box in self.boxes.values():
            now = box.currentText()
            box.clear()
            box.addItems(names)
            box.setCurrentIndex(max(0, box.findText(now, QtCore.Qt.MatchFlag.MatchExactly)))

    def _channel(self, r: int) -> dict:
        out = {}
        for c, (key, words) in enumerate(COLUMNS):
            text = self._text(r, c)
            if key in NUMBERS:
                try:
                    out[key] = float(text) if text else None
                except ValueError:
                    raise ValueError(f"{words} of {self._text(r, 0) or f'channel {r + 1}'}: {text} is not a number.") from None
            else:
                out[key] = text
        return out

    def apply(self) -> None:
        if self.engine.state == "recording":
            self.msg.set("error", "Not during a recording.")
            return
        new = copy.deepcopy(self._wanted())
        try:
            new["channels"] = [self._channel(r) for r in range(self.table.rowCount())]
            new["trigger"] = {"channel": self.boxes["trigger"].currentText(), "threshold": self.threshold.value()}
            new["patch"].update({k: b.currentText() for k, b in self.boxes.items() if k != "trigger"})
            check(new)
            changed = {k: new[k] for k in ("channels", "trigger", "patch")}
            path = save_overrides(self.cfg, changed)
        except (ValueError, OSError) as error:
            self.msg.set("error", str(error))
            return
        self.cfg.setdefault("_pending", {}).update(changed)
        self.msg.set("warning", f"Saved to {path.name}. Restart the program to use them.")
