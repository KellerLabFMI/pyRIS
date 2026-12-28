"""Inputs and outputs of the page Channels, each on a tab: a table with all of them, their boards and the parts of the setup that they belong to, and beside it what
tests them. A filter above each tab leaves the lines of one board or one part."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ..drivers import catalogue
from ..engine import line_edits
from ..engine.config import save_overrides
from . import tables, theme
from .borders import SIDE, UP, Borders
from .output_dialog import OutputDialog, sure_to_remove

DEVICE_TIP = "The board with this line, by its name in NI MAX. It is changed in Settings, or in the start window with Change setup"
CHANGED = "Point at a name, a line, a board or a description and click its pencil to change it, then press Apply."
ELSEWHERE = "What an auxiliary recorder on another computer records is on the page Channels there."
BOARD_TIP = "The board with this line, by its name in NI MAX. Another board counts for all lines of the same device"
INPUTS, OUTPUTS = range(2)  # the tabs
NAME, LINE, DEVICE, MODULE, WHAT = range(5)
ENTERED = {"name": NAME, "line": LINE, "device": DEVICE, "what": WHAT}
NONE_ENTERED = "not entered"


class _Entered(tables.Typed):
    """What is not entered is said in the cell, but not in the field in which it is typed; of a board only its name is changed, the model comes by itself."""

    def setEditorData(self, editor, index):
        text = str(index.data() or "")
        editor.setText(catalogue.board_name(text) if index.column() == DEVICE else "" if text == NONE_ENTERED else text)

    def paint(self, painter, option, index):
        if index.flags() & QtCore.Qt.ItemFlag.ItemIsEditable:
            super().paint(painter, option, index)
        else:
            tables._Cells.paint(self, painter, option, index)

    def editorEvent(self, event, model, option, index):
        return bool(index.flags() & QtCore.Qt.ItemFlag.ItemIsEditable) and super().editorEvent(event, model, option, index)


class LinesPanel(theme.Panel):
    """Names, lines, boards and descriptions as they are in the settings, to be changed here."""

    filled = QtCore.Signal()
    applied = QtCore.Signal()

    def __init__(self, title: str, column: str, about: str, none: str = ""):
        """column: header of the lines. none: said in place of an empty table."""
        super().__init__(title)
        self.about, self.none = about, none
        self.lines: list = []  # (engine, catalogue.Line) of each row
        self.read = lambda: []  # reads them again
        self.words = theme.label(about, wrap=True)
        self.body.addWidget(self.words)
        self.table = QtWidgets.QTableWidget()
        self.table.setAccessibleName(title)
        tables.set_up(self.table, ("Name", column, "Device", "Module", "Description"))
        self.typed = _Entered(self.table)
        self.table.setItemDelegate(self.typed)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setWordWrap(False)
        self.table.horizontalHeaderItem(DEVICE).setToolTip(BOARD_TIP)
        self.table.horizontalHeaderItem(MODULE).setToolTip("The part of the setup that the line belongs to")
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemChanged.connect(self._changed)
        self.body.addWidget(self.table, 1)
        self.msg = theme.Status()
        self.cancel_btn, self.apply_btn = QtWidgets.QPushButton("Cancel"), QtWidgets.QPushButton("Apply")
        self.cancel_btn.setToolTip(theme.CANCEL)
        self.apply_btn.setToolTip("Saves the changes. Names and descriptions count at once, lines and boards of devices after a restart of the program")
        self.cancel_btn.clicked.connect(self.load)
        self.apply_btn.clicked.connect(self.apply)
        self.buttons = QtWidgets.QWidget()
        self.add_btn, self.remove_btn = QtWidgets.QPushButton("Add output"), QtWidgets.QPushButton("Remove")
        self.add_btn.setToolTip("A new output, or one that has no line yet")
        self.remove_btn.setToolTip("Takes the chosen output out of the settings, after a question")
        self.add_btn.clicked.connect(self._add)
        self.remove_btn.clicked.connect(self._remove)
        self.engines = ()  # those whose outputs can be added and removed
        self.table.itemSelectionChanged.connect(self._can_remove)
        self.buttons.setLayout(theme.side_by_side((self.add_btn, 0), (self.remove_btn, 0), (self.msg, 1), (self.cancel_btn, 0), (self.apply_btn, 0)))
        self.buttons.layout().setContentsMargins(0, 0, 0, 0)
        self.body.addWidget(self.buttons)
        self._enable(False)

    def change_with(self, engines) -> None:
        """Outputs can be added to these programs and removed from them."""
        self.engines = tuple(e for e in engines if line_edits.addable(e))
        self.add_btn.setVisible(bool(self.engines))
        self.remove_btn.setVisible(bool(self.engines))

    def _can_remove(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        self.remove_btn.setEnabled(bool(rows) and not self.apply_btn.isEnabled())

    def _add(self) -> None:
        dialog = OutputDialog(self, self.engines)
        if dialog.exec():
            self._done(dialog.said)

    def _remove(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        engine, x = self.lines[rows[0].row()]
        try:
            if why := line_edits.cannot_remove(engine, x):
                raise ValueError(why)
            if sure_to_remove(self, x.name, x.line):
                self._done(line_edits.remove(engine, x))
        except (ValueError, RuntimeError, OSError) as error:
            self.msg.set("error", str(error))

    def _done(self, said: str) -> None:
        self.load()
        self.msg.set("warning" if "estart" in said else "ok", said)
        self.applied.emit()

    def _enable(self, on: bool) -> None:
        self.add_btn.setEnabled(not on)  # it reads the table again, without what is not applied
        self.cancel_btn.setEnabled(on)
        self.apply_btn.setEnabled(on)
        self._can_remove()

    def load(self) -> None:
        self.fill(self.read())

    def fill(self, lines: list) -> None:
        """lines: (engine, catalogue.Line)"""
        self.lines = lines
        self.words.setText(self.about if lines else self.none)
        self.buttons.setVisible(bool(lines or self.engines))
        self.cancel_btn.setVisible(bool(lines))
        self.apply_btn.setVisible(bool(lines))
        self.table.blockSignals(True)
        self.table.setRowCount(len(lines))
        for r, (_, x) in enumerate(lines):
            for c, text in enumerate((x.name, x.line or NONE_ENTERED, x.device or NONE_ENTERED, x.module, x.what)):
                item = QtWidgets.QTableWidgetItem(text)
                item.setToolTip(text)
                if c == MODULE or c in (LINE, DEVICE) and not x.path:
                    item.setFlags(item.flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(r, c, item)
        self.table.resizeColumnsToContents()
        for c in range(WHAT):  # room for the pencil
            self.table.setColumnWidth(c, self.table.columnWidth(c) + (0 if c == MODULE else tables.Typed.SIZE_PX + tables.Typed.GAP))
        self.table.blockSignals(False)
        self.msg.clear()
        self._enable(False)
        self.filled.emit()

    def rows(self) -> list[tuple]:
        """(board, module) of each row, for the filter."""
        return [(x.device or NONE_ENTERED, x.module) for _, x in self.lines]

    def _changed(self, item) -> None:
        """The other lines of a device follow its board."""
        r, c, text = item.row(), item.column(), item.text().strip()
        self.table.blockSignals(True)
        if c in (LINE, DEVICE) and not text:
            item.setText(NONE_ENTERED)
        engine, x = self.lines[r]
        if c == DEVICE and catalogue.shared_board(x):
            for k, (other, y) in enumerate(self.lines):
                if other is engine and y.kind == x.kind and catalogue.shared_board(y) and y.path:
                    self.table.item(k, DEVICE).setText(item.text())
        item.setToolTip(item.text())
        self.table.blockSignals(False)
        self.msg.set("", "Not applied yet.")
        self._enable(True)

    def _entered(self, r: int) -> dict:
        x, out = self.lines[r][1], {}
        for key, c in ENTERED.items():
            text = self.table.item(r, c).text().strip()
            out[key] = "" if text == NONE_ENTERED else catalogue.board_name(text) or text if c == DEVICE else text
        if not x.path:
            out.update(line=x.line, device=catalogue.board_name(x.device))
        return out

    def apply(self) -> None:
        said, entered = [], [self._entered(r) for r in range(len(self.lines))]
        try:
            for engine in dict.fromkeys(e for e, _ in self.lines):
                its = [r for r, (e, _) in enumerate(self.lines) if e is engine]
                said.append(line_edits.save(engine, [self.lines[r][1] for r in its], [entered[r] for r in its]))
        except (ValueError, RuntimeError, OSError) as error:
            self.msg.set("error", str(error))
            return
        self._done(next((s for s in said if "Restart" in s), "") or next((s for s in said if s.startswith("Applied")), said[0]))


class _Filter(QtWidgets.QWidget):
    """Leaves the rows of one board and of one part of the setup."""

    def __init__(self, what: str, cfg: dict):
        """cfg: settings of the program in which the choice is kept."""
        super().__init__()
        self.what, self.cfg, self.tables = what, cfg, []  # (table, rows())
        self.kept = dict((cfg.get("channels_shown") or {}).get(what) or {})  # chosen last time; used once the rows are known
        self.device, self.module = QtWidgets.QComboBox(), QtWidgets.QComboBox()
        for box, words, tip in ((self.device, "Device", f"Shows only the {what} of this board"), (self.module, "Module", f"Shows only the {what} of this part of the setup")):
            box.setAccessibleName(f"{words} of the {what}")
            box.setToolTip(tip)
            box.setMinimumWidth(200)
            box.activated.connect(lambda _: self._chosen())
        self.count = theme.label("")
        lay = theme.side_by_side((theme.form_field("Device", self.device), 0), (theme.form_field("Module", self.module), 0), (self.count, 1))
        lay.setContentsMargins(0, 0, 0, 0)
        self.setLayout(lay)

    def add(self, table, rows) -> None:
        self.tables.append((table, rows))

    def _chosen(self) -> None:
        """Kept for this user on this setup."""
        self.kept = {k: box.currentData() for k, box in (("device", self.device), ("module", self.module)) if box.currentData()}
        self.apply()
        shown = {**(self.cfg.get("channels_shown") or {}), self.what: self.kept}
        self.cfg["channels_shown"] = shown
        try:
            save_overrides(self.cfg, {"channels_shown": shown})
        except OSError:  # it counts until the program ends
            pass

    def refill(self) -> None:
        """What there is to choose, after the tables were filled again."""
        rows = [row for _, get in self.tables for row in get()]
        for box, words, k in ((self.device, "All devices", 0), (self.module, "All modules", 1)):
            now = self.kept.get("module" if k else "device")
            box.clear()
            box.addItem(words, None)
            for text in sorted({row[k] for row in rows if row[k]}, key=str.lower):
                box.addItem(text, text)
            box.setCurrentIndex(max(0, box.findData(now)))
        self.apply()

    def apply(self) -> None:
        device, module, seen, n = self.device.currentData(), self.module.currentData(), 0, 0
        for table, get in self.tables:
            for r, (d, m) in enumerate(get()):
                shown = device in (None, d) and module in (None, m)
                table.setRowHidden(r, not shown)
                seen, n = seen + shown, n + 1
        self.count.setText(f"{seen} of {n} {self.what}" if seen < n else "")


class InOut(QtWidgets.QWidget):
    """The two tabs."""

    OTHERS = 210  # px of the inputs that are not recorded, below the table of a recorder

    def __init__(self, engines, recorded: QtWidgets.QWidget | None = None, tests: QtWidgets.QWidget | None = None, width: int = 660, panels: tuple = (), recorder=None):
        """engines: those that run in this window. recorded: the table of a recorder with what tests its inputs. tests: what switches outputs by
        hand, width px wide. panels: the TestPanels in it. recorder: the page with the table of a recorder, for the filter. Without a recorder the outputs are open at first."""
        super().__init__()
        self._engines, self._panels, self._filled = engines, panels or ((tests,) if tests is not None else ()), False
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        # Every widget gets its place before it is filled: Qt goes through all that is in a widget again each time it is put into another one,
        # and this page is built with every window.
        self.tabs, stack = theme.Tabs("Inputs", "Outputs"), QtWidgets.QStackedWidget()
        lay.addWidget(self.tabs)
        lay.addWidget(stack, 1)
        self.filters = _Filter("inputs", engines[0].cfg), _Filter("outputs", engines[0].cfg)
        columns = []
        for f in self.filters:
            page = QtWidgets.QWidget()
            stack.addWidget(page)
            column = QtWidgets.QVBoxLayout(page)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(SIZE["gap"])
            column.addWidget(f)
            columns.append(column)
        if recorded is None:
            self.inputs = LinesPanel("Inputs", "Input", f"Signals that the devices of this program read. {CHANGED} {ELSEWHERE}",
                                     f"This program reads no inputs. {ELSEWHERE}")
            columns[INPUTS].addWidget(self.inputs, 1)
        else:
            inputs = Borders(UP, "inputs")
            columns[INPUTS].addWidget(inputs, 1)
            inputs.add(recorded, share=1)
            self.inputs = inputs.add(LinesPanel("Other inputs", "Input", f"Read by the devices and not recorded. {CHANGED}"), self.OTHERS)
            self.inputs.hide()
        self.outputs = LinesPanel("Outputs", "Output", f"Signals that the boards give. {CHANGED}", "No output is entered for this setup yet.")
        outputs = Borders(SIDE, "outputs")
        columns[OUTPUTS].addWidget(outputs, 1)
        outputs.add(self.outputs, share=1)
        if tests is not None:
            room = QtWidgets.QScrollArea()  # a long list scrolls by itself, and the buttons below the table stay in sight
            room.setWidgetResizable(True)
            room.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
            room.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            room.setMinimumWidth(tests.minimumSizeHint().width())
            outputs.add(room, width)
            holder = QtWidgets.QWidget()  # keeps the place of a panel that is taken into a window of its own
            column = QtWidgets.QVBoxLayout(holder)
            column.setContentsMargins(0, 0, 0, 0)
            room.setWidget(holder)
            column.addWidget(tests)
        if recorder is not None:
            self.filters[INPUTS].add(recorder.table, recorder.rows)
            recorder.filled.connect(self.filters[INPUTS].refill)
        for f, panel, k in zip(self.filters, (self.inputs, self.outputs), (INPUTS, OUTPUTS)):
            f.add(panel.table, panel.rows)
            panel.filled.connect(f.refill)
            panel.read = lambda k=k: lines_of(*self._engines)[k]
            panel.applied.connect(self._changed)
            f.refill()
        self.outputs.change_with(engines)
        self.inputs.change_with(())
        self.tabs.currentChanged.connect(stack.setCurrentIndex)
        self.tabs.setCurrentIndex(OUTPUTS if recorded is None else INPUTS)
        self._recorded = recorded is not None

    def showEvent(self, ev) -> None:
        """What a device has for lines is in its driver, which is not loaded only to open the window."""
        super().showEvent(ev)
        if not self._filled:
            self._filled = True
            self.inputs.load()
            self.outputs.load()
            self.inputs.setVisible(bool(self.inputs.lines) or not self._recorded)
            self._renamed()

    def _changed(self) -> None:
        for panel in self._panels:
            panel.rebuild()
        self._renamed()

    def _renamed(self) -> None:
        """The panels that test the outputs call them as the user does."""
        for panel in self._panels:
            panel.rename({x.test: x.name for e, x in self.outputs.lines if e is panel.engine and x.test and (e.cfg.get("line_notes") or {}).get(x.key, {}).get("name")})


def lines_of(*programs) -> tuple[list, list]:
    """(inputs, outputs) of engines that run in one window: (engine, catalogue.Line)"""
    inputs, outputs = [], []
    for engine in programs:
        try:
            switched = engine.outputs() if callable(getattr(engine, "outputs", None)) else ()  # that of the VR controller is its board
        except ValueError:  # two outputs on one line: told by the panel Test outputs
            switched = ()
        i, o = catalogue.in_and_out(engine.cfg, switched)
        inputs += [(engine, x) for x in i]
        outputs += [(engine, x) for x in o]
    return inputs, outputs
