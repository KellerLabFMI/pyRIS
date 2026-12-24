"""Channels page of the auxiliary recorder: which inputs are sampled, which of them are shown and saved, and what they are."""

from __future__ import annotations

import copy

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ...engine.auxrec.settings import ABOUT, START_IN, always_saved, known_signals, saves, with_new_names
from ...engine import profiles
from ...engine.config import save_overrides
from .. import tables, theme

COLUMNS = ("show", "save", "name", "input", *ABOUT)
HEADERS = ("Show", "Save", "Name", "Input", "Values", "Key", "Description")
TIPS = {"show": "Draw this channel on the Record page", "save": "Write this channel to the .lvd and .ach files",
        "name": "Choose a known signal, or type a new name: it stays in the list", "input": "Input of the board, for example ai5",
        "values": "Only written to the .ach file", "key": "Only written to the .ach file",
        "description": "Only written to the .ach file"}
SHOW, SAVE, NAME, INPUT = range(4)


class _Choice(QtWidgets.QComboBox):
    """One of the choices, or anything else that is typed."""

    def __init__(self, choices, text: str):
        """choices: called each time the list opens, gives {text: tooltip}."""
        super().__init__()
        self.choices = choices
        self.setEditable(True)
        self.setInsertPolicy(QtWidgets.QComboBox.InsertPolicy.NoInsert)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self.fill()
        # suggestions in a list below, never typed into the field: "Laser" must not become "Laser405"
        self.completer().setCompletionMode(QtWidgets.QCompleter.CompletionMode.PopupCompletion)
        self.completer().setFilterMode(QtCore.Qt.MatchFlag.MatchContains)
        self._put(text)
        self.lineEdit().setPlaceholderText("Choose or type")

    def _put(self, text: str) -> None:
        self.setCurrentIndex(self.findText(text, QtCore.Qt.MatchFlag.MatchExactly | QtCore.Qt.MatchFlag.MatchCaseSensitive))
        self.setEditText(text)

    def fill(self) -> None:
        new = self.choices()
        if list(new) == [self.itemText(i) for i in range(self.count())]:
            return
        text = self.currentText()
        self.blockSignals(True)
        self.clear()
        for words, tip in new.items():
            self.addItem(words)
            self.setItemData(self.count() - 1, tip, QtCore.Qt.ItemDataRole.ToolTipRole)
        self._put(text)
        self.blockSignals(False)

    def showPopup(self):
        self.fill()
        super().showPopup()

    def wheelEvent(self, ev):
        ev.ignore()  # it scrolls the table


class ChannelsPage(QtWidgets.QWidget):
    def __init__(self, engine, changed=lambda sections: None):
        """changed: called when the engine uses other channels, with the sections of the settings that were saved."""
        super().__init__()
        self.cfg, self.engine, self.changed = engine.cfg, engine, changed
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        panel = theme.Panel("Channels")
        lay.addWidget(panel)
        panel.body.addWidget(theme.label(
            "Every field can be changed here; Apply uses the changes. The order is that in the file. Values, key and description are only written to the .ach file.", wrap=True))
        self.table = QtWidgets.QTableWidget()
        tables.set_up(self.table, HEADERS)
        for c, key in enumerate(COLUMNS):
            self.table.horizontalHeaderItem(c).setToolTip(TIPS[key])
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setDefaultSectionSize(SIZE["control_height"] + 4)
        head = self.table.horizontalHeader()
        for c, width in enumerate((62, 62, 210, 130, 150, 260)):
            self.table.setColumnWidth(c, width)
        head.setStretchLastSection(True)
        panel.body.addWidget(self.table, 1)
        trigger = QtWidgets.QHBoxLayout()
        trigger.setSpacing(SIZE["gap"])
        self.trigger = QtWidgets.QComboBox()
        self.trigger.setMinimumWidth(170)
        self.trigger.currentTextChanged.connect(self._trigger_is_saved)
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
        self.load()

    # ------------------------------------------------------------------ table
    def load(self) -> None:
        """What the engine uses now."""
        self.table.setRowCount(0)
        for c in self.cfg["channels"]:
            self._add(c)
        self._names()
        self.trigger.setCurrentText(self.cfg["trigger"]["channel"])
        self.threshold.setValue(float(self.cfg["trigger"]["threshold_v"]))
        self.msg.clear()

    def _add(self, channel: dict | None = None) -> None:
        r, c = self.table.rowCount(), channel or {}
        self.table.insertRow(r)
        for col, on in ((SHOW, c.get("show", True)), (SAVE, not c or saves(self.cfg, c))):
            tick = QtWidgets.QCheckBox()
            tick.setChecked(bool(on))
            tick.setAccessibleName(HEADERS[col])
            cell = QtWidgets.QWidget()
            lay = QtWidgets.QHBoxLayout(cell)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.addWidget(tick, 0, QtCore.Qt.AlignmentFlag.AlignCenter)
            cell.tick = tick
            tick.installEventFilter(self)
            self.table.setCellWidget(r, col, cell)
        known = known_signals(self.cfg)
        name = _Choice(lambda: {n: about.get("what") or about["description"] for n, about in known.items()}, c.get("name", ""))
        name.setAccessibleName("Name")
        name.last = name.currentText()
        name.activated.connect(lambda _=0, n=name: self._chosen(n, known))
        name.editTextChanged.connect(lambda _="": self._names())
        self.table.setCellWidget(r, NAME, name)
        plug = _Choice(self._inputs, str(c.get("input") or ""))
        plug.setAccessibleName("Input")
        self.table.setCellWidget(r, INPUT, plug)
        for col in range(INPUT + 1, len(COLUMNS)):
            field = theme.PathEdit(str(c.get(COLUMNS[col]) or ""))
            field.setAccessibleName(HEADERS[col])
            field.installEventFilter(self)
            self.table.setCellWidget(r, col, field)
        for box in (name, plug):
            box.lineEdit().installEventFilter(self)
        if channel is None:
            self.table.setCurrentCell(r, NAME)
            self.table.scrollToBottom()
            name.setFocus()

    def _inputs(self) -> dict:
        """Those of the board, once it is connected."""
        return dict.fromkeys(self.engine.device.inputs if self.engine.device is not None else (), "")

    def eventFilter(self, w, ev):
        """The row in which something is changed is the chosen one: Remove channel takes that."""
        if ev.type() == QtCore.QEvent.Type.FocusIn:
            for r in range(self.table.rowCount()):
                if any(cell is not None and (cell is w or cell.isAncestorOf(w)) for cell in
                       (self.table.cellWidget(r, c) for c in range(len(COLUMNS)))):
                    self.table.selectRow(r)
                    break
        return super().eventFilter(w, ev)

    def _chosen(self, name: _Choice, known: dict) -> None:
        """A known signal brings along what is known about it."""
        text = name.currentText()
        row = next((r for r in range(self.table.rowCount()) if self.table.cellWidget(r, NAME) is name), None)
        if row is None or text not in known or text == name.last:
            return
        name.last = text
        for key in ABOUT:
            self.table.cellWidget(row, COLUMNS.index(key)).setText(str(known[text][key]))

    def _remove(self) -> None:
        for r in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(r)
        self._names()

    def _text(self, r: int, c: int) -> str:
        cell = self.table.cellWidget(r, c)
        return (cell.currentText() if c in (NAME, INPUT) else cell.text()).strip()

    def _names(self) -> None:
        """The trigger is one of the channels, and follows it when it gets another name."""
        now, at = self.trigger.currentText(), self.trigger.currentIndex()
        names = [self._text(r, NAME) for r in range(self.table.rowCount()) if self.table.cellWidget(r, NAME)]
        same = len(names) == self.trigger.count()
        self.trigger.blockSignals(True)
        self.trigger.clear()
        self.trigger.addItems(names)
        self.trigger.setCurrentIndex(at if same else names.index(now) if now in names else -1)
        self.trigger.blockSignals(False)
        self._trigger_is_saved()

    def _trigger_is_saved(self, _="") -> None:
        needed = always_saved(self.cfg) - {self.cfg["trigger"]["channel"]}
        for r in range(self.table.rowCount()):
            cell = self.table.cellWidget(r, SAVE)
            if cell is None:
                continue
            trigger = r == self.trigger.currentIndex()
            always = trigger or self._text(r, NAME) in needed
            if always:
                cell.tick.setChecked(True)
            cell.tick.setEnabled(not always)
            cell.setToolTip("Always saved: the analysis programs look for the trigger channel" if trigger
                            else "Always saved: the traces of the lights are made from it" if always else TIPS["save"])

    # ------------------------------------------------------------------ apply
    def _entered(self) -> list:
        return [{key: self.table.cellWidget(r, c).tick.isChecked() if c in (SHOW, SAVE) else self._text(r, c)
                 for c, key in enumerate(COLUMNS)} for r in range(self.table.rowCount())]

    def apply(self) -> None:
        if self.trigger.currentIndex() < 0:
            self.msg.set("error", f"Choose the channel of {START_IN}.")
            return
        channels = self._entered()
        trigger = {**self.cfg["trigger"], "channel": self.trigger.currentText(), "threshold_v": self.threshold.value()}
        try:
            self.engine.use_channels(channels, trigger)
        except (ValueError, RuntimeError) as error:
            self.msg.set("error", str(error))
            return
        self.cfg["own_signals"] = with_new_names(self.cfg, channels)
        sections = {k: copy.deepcopy(self.cfg[k]) for k in ("channels", "trigger", "own_signals")}
        try:
            path = save_overrides(self.cfg, sections)
        except OSError as error:
            self.changed(None)
            self.msg.set("error", f"In use now, but not saved for the next start: {error}")
            return
        self.changed(sections)
        self.load()
        profile = self.cfg.get("_profile")
        self.msg.set("ok", f"In use, and saved in {f'the profile {profiles.title(profile)}' if profile else path.name}.")
