"""Channels page of the auxiliary recorder: which inputs are sampled, which of them are shown and saved, and what they are."""

from __future__ import annotations

import copy

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ...engine.auxrec.settings import ABOUT, START_IN, always_saved, known_signals, saves, with_new_names
from ...engine import profiles
from ...engine.config import save_overrides
from ...engine.sampling import n_channels, whole
from ...drivers import catalogue
from .. import tables, theme
from ..borders import SIDE, Borders
from ..in_out import DEVICE_TIP, InOut
from ..input_tests import InputTests

COLUMNS = ("show", "save", "name", "input", *ABOUT)
HEADERS = ("Show", "Save", "Name", "Input", "Values", "Key", "Description", "Device")  # the device is shown beside the input
TIPS = {"show": "Draw this channel on the Record page", "save": "Write this channel to the .lvd and .ach files. Ticking it also ticks Show",
        "name": "Choose a known signal, or type a new name: it stays in the list", "input": "Input of the board, for example ai5",
        "values": "Limits and steps of the signal, for example [0 5] or [-10:0.1:10]. Only written to the .ach file", "key": "Only written to the .ach file",
        "description": "Only written to the .ach file"}
SHOW, SAVE, NAME, INPUT = range(4)
DEVICE = len(COLUMNS)


class _Name(QtWidgets.QComboBox):
    """The name of a channel: one of the known signals, or anything else that is typed."""

    def __init__(self, known: dict, name: str):
        super().__init__()
        self.setEditable(True)
        self.setInsertPolicy(QtWidgets.QComboBox.InsertPolicy.NoInsert)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        for n, about in known.items():
            self.addItem(n)
            self.setItemData(self.count() - 1, about.get("what") or about["description"], QtCore.Qt.ItemDataRole.ToolTipRole)
        # suggestions in a list below, never typed into the field: "Laser" must not become "Laser405"
        self.completer().setCompletionMode(QtWidgets.QCompleter.CompletionMode.PopupCompletion)
        self.completer().setFilterMode(QtCore.Qt.MatchFlag.MatchContains)
        self.setCurrentIndex(self.findText(name, QtCore.Qt.MatchFlag.MatchExactly | QtCore.Qt.MatchFlag.MatchCaseSensitive))
        self.setEditText(name)
        self.lineEdit().setPlaceholderText("Choose or type")

    def wheelEvent(self, ev):
        ev.ignore()  # it scrolls the table


class _Typed(tables._Cells):
    """Cells with text, and a pencil beside it: a click on that, or a double click on the text, opens a field to type in."""

    SIZE_PX, GAP = 16, 8

    def __init__(self, table):
        super().__init__(table, ())
        self.pencil = theme.own_icon("pencil", "text_secondary")

    def pencil_at(self, option, index) -> QtCore.QRect:
        """Behind the text, or at the right end of the cell where the text is longer."""
        cell, words = option.rect, option.fontMetrics.horizontalAdvance(index.data() or "")
        x = min(cell.left() + 8 + (words + self.GAP if words else 0), cell.right() - self.SPACE - self.SIZE_PX)
        return QtCore.QRect(x, cell.center().y() - self.SIZE_PX // 2 + 1, self.SIZE_PX, self.SIZE_PX)

    def paint(self, painter, option, index):
        at = self.pencil_at(option, index)
        text = QtWidgets.QStyleOptionViewItem(option)
        super().paint(painter, text, index, room=self.SIZE_PX + self.GAP)
        self.pencil.paint(painter, at)

    def editorEvent(self, event, model, option, index):
        if event.type() == QtCore.QEvent.Type.MouseButtonRelease and event.button() == QtCore.Qt.MouseButton.LeftButton and \
                self.pencil_at(option, index).adjusted(-4, -6, 4, 6).contains(event.position().toPoint()):
            QtCore.QTimer.singleShot(0, self.parent(), lambda at=QtCore.QPersistentModelIndex(index): self.open(at))  # after the click is over
            return True
        return super().editorEvent(event, model, option, index)

    def open(self, at) -> None:
        if at.isValid():
            self.parent().setCurrentCell(at.row(), at.column())
            self.parent().editItem(self.parent().item(at.row(), at.column()))


class ChannelsPage(QtWidgets.QWidget):
    def __init__(self, engine, changed=lambda sections: None, own_page: bool = True):
        """own_page: with the tabs Inputs and Outputs. Without: the inputs only, for the page of the window around it (all_pages.py).
        changed: called when the engine uses other channels, with the sections of the settings that were saved."""
        super().__init__()
        self.cfg, self.engine, self.changed = engine.cfg, engine, changed
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        columns = Borders(SIDE, "columns")
        if own_page:
            self.parts = InOut((engine,), columns)
            lay.addWidget(self.parts)
        else:
            lay.addWidget(columns)
        panel = columns.add(theme.Panel("Channels"), share=1)
        self.inputs = columns.add(InputTests(engine, self._read, "Changed channels: after Apply."), 460)
        panel.body.addWidget(theme.label(
            "In the order in which they are in the file. Values, key and description are only written to the .ach file.", wrap=True))
        self.table = QtWidgets.QTableWidget()
        tables.set_up(self.table, HEADERS)
        for c, key in enumerate(COLUMNS):
            self.table.horizontalHeaderItem(c).setToolTip(TIPS[key])
        self.table.horizontalHeaderItem(DEVICE).setToolTip(DEVICE_TIP)
        self.device = catalogue.device_of(self.cfg, "analog_in") or "not entered"
        self.typed = _Typed(self.table)
        for c in range(INPUT, len(COLUMNS)):
            self.table.setItemDelegateForColumn(c, self.typed)
        self.table.itemChanged.connect(self._typed)
        self.table.setWordWrap(False)  # the whole text is in the tooltip
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setDefaultSectionSize(SIZE["control_height"] + 4)
        head = self.table.horizontalHeader()
        for c, width in enumerate((62, 62, 210, 90, 130, 180)):
            self.table.setColumnWidth(c, width)
        head.moveSection(DEVICE, INPUT + 1)
        self.table.setColumnWidth(DEVICE, 170)
        head.setStretchLastSection(True)
        panel.body.addWidget(self.table, 1)
        self.fastest = theme.Status()
        self.fastest.setToolTip("Every channel in the table is read, also one that is neither shown nor saved")
        panel.body.addWidget(self.fastest)
        for rows in (self.table.model().rowsInserted, self.table.model().rowsRemoved):
            rows.connect(lambda *_: self.show_fastest())
        trigger = QtWidgets.QHBoxLayout()
        trigger.setSpacing(SIZE["gap"])
        self.trigger = QtWidgets.QComboBox()
        self.trigger.setToolTip("The channel with the start trigger of the Main. A recording runs while it is high")
        self.trigger.setMinimumWidth(170)
        self.trigger.currentTextChanged.connect(self._trigger_is_saved)
        self.threshold = QtWidgets.QDoubleSpinBox()
        self.threshold.setToolTip("Above this voltage the trigger counts as high. About half of its height")
        self.threshold.setRange(-10, 10)
        self.threshold.setSuffix(" V")
        trigger.addWidget(theme.form_field(START_IN, self.trigger))
        trigger.addWidget(theme.form_field("High above", self.threshold))
        trigger.addStretch(1)
        panel.body.addLayout(trigger)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        self.msg = theme.Status()
        for words, do, tip in (("Add channel", self._add, "A new row at the end of the table. It is recorded after Apply"),
                               ("Remove channel", self._remove, "Takes the chosen row out of the table. Files that were recorded keep it")):
            b = QtWidgets.QPushButton(words)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, do=do: do())
            row.addWidget(b)
        row.addWidget(self.msg, 1)
        for words, do, tip in (("Cancel", self.load, theme.CANCEL), ("Apply", self.apply, theme.APPLY)):
            b = QtWidgets.QPushButton(words)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, do=do: do())
            row.addWidget(b)
        panel.body.addLayout(row)
        self.table.currentCellChanged.connect(lambda r, *_: self.inputs.choose(self._text(r, INPUT)))
        self.load()

    def _read(self, seconds: float, column: int | None):
        t, v = self.engine.latest(seconds)
        return t, v if column is None else v[:, column:column + 1]

    def update_state(self) -> None:
        self.inputs.update_state()

    def showEvent(self, ev):
        super().showEvent(ev)
        self.show_fastest()  # the board may have been connected since

    def show_fastest(self) -> None:
        """How fast the board can sample the channels that are in the table now."""
        n, limits = self.table.rowCount(), self.engine.limits
        rates = [float(c["analog_in"]["sample_rate_hz"]) for c in (self.cfg, self.cfg.get("_pending") or {}) if "analog_in" in c]  # and after a restart
        problem = next((p for hz in rates if (p := self.engine.rate_problem(n, hz))), "") if n else ""
        if problem:
            self.fastest.set("warning", f"{problem} The rate is in Settings, Board.")
        elif limits is None or not n:
            self.fastest.set("", "Highest sampling rate: known once the board is connected and there is a channel.")
        else:
            self.fastest.set("", f"Highest sampling rate with {n_channels(n)}: {whole(limits.fastest(n))} for each. Now {rates[0]:,.0f} Hz (Settings, Board).")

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
            tick.setToolTip("Draws this channel on the Record page" if col == SHOW else "Saves this channel in the files")
            cell = QtWidgets.QWidget()
            lay = QtWidgets.QHBoxLayout(cell)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.addWidget(tick, 0, QtCore.Qt.AlignmentFlag.AlignCenter)
            cell.tick = tick
            tick.installEventFilter(self)
            if col == SAVE:  # what is saved is also seen, unless Show is taken off again
                tick.clicked.connect(lambda on, show=self.table.cellWidget(r, SHOW).tick: show.setChecked(True) if on else None)
            self.table.setCellWidget(r, col, cell)
        known = known_signals(self.cfg)
        name = _Name(known, c.get("name", ""))
        name.setAccessibleName("Name")
        name.setToolTip("Choose a signal that pyRIS knows, which fills in the row, or type a name of your own")
        name.last = name.currentText()
        name.activated.connect(lambda _=0, n=name: self._chosen(n, known))
        name.editTextChanged.connect(lambda _="": self._names())
        name.lineEdit().installEventFilter(self)
        self.table.setCellWidget(r, NAME, name)
        self.table.blockSignals(True)
        for col in range(INPUT, len(COLUMNS)):
            item = QtWidgets.QTableWidgetItem(str(c.get(COLUMNS[col]) or ""))
            item.setToolTip(f"{item.text()}\nClick the pencil to change it".strip())
            self.table.setItem(r, col, item)
        device = QtWidgets.QTableWidgetItem(self.device)
        device.setFlags(device.flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable)
        device.setToolTip(f"{self.device}\n{DEVICE_TIP}")
        self.table.setItem(r, DEVICE, device)
        self.table.blockSignals(False)
        if channel is None:
            self.table.setCurrentCell(r, NAME)
            self.table.scrollToBottom()
            name.setFocus()

    def _typed(self, item) -> None:
        """An input that the board does not have is said at once, not only by Apply."""
        self.table.blockSignals(True)
        if item.column() == INPUT:
            item.setText(item.text().strip().lower())
        item.setToolTip(f"{item.text()}\nClick the pencil to change it".strip())
        self.table.blockSignals(False)
        if item.column() == INPUT:
            why = self.engine.input_problem(item.text())
            self.msg.set("error", why) if why else self.msg.clear()

    def eventFilter(self, w, ev):
        """The row in which something is changed is the chosen one: Remove channel takes that."""
        if ev.type() == QtCore.QEvent.Type.FocusIn:
            for r in range(self.table.rowCount()):
                if any(cell is not None and cell.isAncestorOf(w) for cell in (self.table.cellWidget(r, c) for c in (SHOW, SAVE, NAME))):
                    self.table.selectRow(r)
                    break
        return super().eventFilter(w, ev)

    def _chosen(self, name: _Name, known: dict) -> None:
        """A known signal brings along what is known about it."""
        text = name.currentText()
        row = next((r for r in range(self.table.rowCount()) if self.table.cellWidget(r, NAME) is name), None)
        if row is None or text not in known or text == name.last:
            return
        name.last = text
        for key in ABOUT:
            self.table.item(row, COLUMNS.index(key)).setText(str(known[text][key]))

    def _remove(self) -> None:
        for r in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(r)
        self._names()

    def _text(self, r: int, c: int) -> str:
        if c == NAME:
            return self.table.cellWidget(r, c).currentText().strip()
        item = self.table.item(r, c)
        return item.text().strip() if item is not None else ""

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
