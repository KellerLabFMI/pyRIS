"""The protocols, on the Stim page as the module opto: what a recording does. Without stimulation it lasts as long as the duration on the Acquire page; with a protocol
chosen fibers are stimulated at chosen powers, trial by trial. The page only edits protocol files (engine/fiber/protocol.py).
"""

from __future__ import annotations

import math

from PySide6 import QtCore, QtGui, QtWidgets

from ...engine.fiber import protocol as protocols
from labstyle import SIZE, icon, set_kind

from .. import tables, theme
from ..borders import SIDE, Borders
from ..regions import go_on

NONE, NEW = "No stimulation", "(new protocol)"


class _Choice(QtWidgets.QComboBox):
    """In a table: the wheel scrolls the table, not the choice."""

    def wheelEvent(self, ev):
        ev.ignore()


class ProtocolPage(QtWidgets.QWidget):
    changed = QtCore.Signal()  # what the next recording does

    def __init__(self, engine):
        super().__init__()
        self.engine = engine
        self.name = ""  # of the saved protocol, "" for a new one
        self.stimulates = False  # a protocol is shown
        self.modified = False
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self._filling = True
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        columns = Borders(SIDE, "columns")
        lay.addWidget(columns)
        self.table_panel = self._build_table()
        self.no_table = theme.Panel("Conditions")
        self.no_table.body.addWidget(theme.label("No stimulation: a recording lasts as long as the duration on the Imaging page. "
                                                 "Press New to write a stimulation protocol.", wrap=True))
        self.no_table.body.addStretch(1)
        columns.add(self.table_panel, share=1)
        columns.add(self.no_table, share=1)  # one of the two is shown
        side = QtWidgets.QWidget()
        sl = QtWidgets.QVBoxLayout(side)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(SIZE["gap"])
        sl.addWidget(self._build_settings())
        sl.addWidget(self._build_checks())
        sl.addStretch(1)
        columns.add(side, 400)
        self._filling = False
        name = engine.cfg["fiber"]["protocol"]
        if not (name in self._saved() and self._open(name)):
            self._show_none()

    # ------------------------------------------------------------------ building
    def _build_table(self):
        p = theme.Panel("Conditions")
        p.body.addWidget(theme.label("Each condition is stimulated once in every block."))
        self.table = QtWidgets.QTableWidget()
        tables.set_up(self.table, ("Fiber", "Power (mW)"), ("Power (mW)",), count=True)
        head = self.table.horizontalHeader()
        for c in (0, 1):
            head.setSectionResizeMode(c, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setDefaultSectionSize(SIZE["control_height"])
        self.table.setSelectionBehavior(self.table.SelectionBehavior.SelectRows)
        self.table.itemChanged.connect(self._edited)
        self.table.itemSelectionChanged.connect(self._show_remove)
        p.body.addWidget(self.table, 1)
        add = QtWidgets.QPushButton("Add condition")
        add.setToolTip("A new row in the table: a fiber with a power")
        add.setIcon(theme.own_icon("plus"))
        add.clicked.connect(lambda _=False: self._add_row())
        every = QtWidgets.QPushButton("Every fiber")
        every.setToolTip("One condition for every fiber with every power that is in the table")
        every.clicked.connect(lambda _=False: self._every_fiber())
        self.remove_btn = QtWidgets.QPushButton("Remove")
        self.remove_btn.setIcon(icon("trash"))
        self.remove_btn.setToolTip("Remove the selected conditions (Delete key)")
        self.remove_btn.clicked.connect(lambda _=False: self._remove_rows())
        key = QtGui.QShortcut(QtGui.QKeySequence.StandardKey.Delete, self.table)
        key.setContext(QtCore.Qt.ShortcutContext.WidgetWithChildrenShortcut)
        key.activated.connect(self._remove_rows)
        row = theme.side_by_side((add, 0), (every, 0), (self.remove_btn, 0))
        row.addStretch(1)
        p.body.addLayout(row)
        return p

    def _build_settings(self):
        p = theme.Panel("Protocol")
        self.choice = theme.ShortCombo()
        self.choice.help = "The protocol that the next recording gives"
        self.choice.setAccessibleName("Protocol")
        self.choice.activated.connect(self._chosen)
        p.body.addWidget(self.choice)
        self.buttons = {}
        for words, tip, clicked in (("New", "New empty protocol", self.new), ("Copy", "Save it under another name", self.save_as),
                                    ("Save", "Save this protocol", self.save), ("Delete", "Delete this protocol", self.delete)):
            b = self.buttons[words] = QtWidgets.QPushButton(words)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, f=clicked: f())
        set_kind(self.buttons["Delete"], "danger")
        p.body.addLayout(theme.side_by_side(*self.buttons.values()))
        self.not_saved = theme.Status("warning", "Changed, not saved")
        p.body.addWidget(self.not_saved)

        def ms(tip):
            w = QtWidgets.QDoubleSpinBox()
            w.setRange(0, 3_600_000)
            w.setDecimals(0)
            w.setSingleStep(100)
            w.setSuffix(" ms")
            w.setToolTip(tip)
            w.valueChanged.connect(self._edited)
            return w
        self.times = {"baseline_before_ms": ("Baseline before", ms("Recording before the first trial")),
                      "baseline_after_ms": ("Baseline after", ms("Recording after the last trial")),
                      "pre_ms": ("Before the stimulation", ms("From the start of a trial to its first pulse. The laser gets its power in this time.")),
                      "stim_ms": ("Stimulation", ms("One laser pulse in the dark gap of every frame for this long, the same in every trial")),
                      "post_min_ms": ("After it, shortest", ms("Every trial gets a random time between the shortest and the longest")),
                      "post_max_ms": ("After it, longest", ms("Every trial gets a random time between the shortest and the longest"))}
        self.blocks = QtWidgets.QSpinBox()
        self.blocks.setRange(1, 10000)
        self.blocks.setToolTip("Every block has each condition once, in a new random order")
        self.blocks.valueChanged.connect(self._edited)
        self.fields = QtWidgets.QWidget()
        fl = QtWidgets.QVBoxLayout(self.fields)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(SIZE["gap"])
        cells = [theme.form_field(words, w) for words, w in self.times.values()]
        for a, b in zip(cells[::2], cells[1::2]):
            fl.addLayout(theme.side_by_side(a, b))
        fl.addLayout(theme.side_by_side(theme.form_field("Blocks", self.blocks), QtWidgets.QWidget()))
        self.never_twice = QtWidgets.QCheckBox("Never the same fiber twice in a row")
        self.never_twice.setToolTip("The random order is drawn so that no fiber is stimulated in two trials that follow each other")
        self.never_twice.toggled.connect(self._edited)
        fl.addWidget(self.never_twice)
        p.body.addWidget(self.fields)
        return p

    def _build_checks(self):
        p = self.checks = theme.Panel("Checks")
        self.size = theme.label("", "numbers", wrap=True)
        p.body.addWidget(self.size)
        self.found = theme.StatusList()
        p.body.addWidget(self.found)
        self.names_btn = QtWidgets.QPushButton("Use the present fiber names")
        self.names_btn.setToolTip("Write the names that the fibers have now into the protocol, once you have checked that the numbers still "
                                  "mean the same fibers")
        self.names_btn.clicked.connect(lambda _=False: self._use_names())
        p.body.addWidget(self.names_btn)
        return p

    # ------------------------------------------------------------------ conditions
    def _fibers(self) -> dict:
        return {r.number: r.name for r in self.engine.fibers if not r.is_background}

    def _add_row(self, c=None):
        fibers = self._fibers()
        if c is None:
            number = min(fibers, default=1)
            c = protocols.Condition(number, fibers.get(number, ""), 1.0)
        filling, self._filling = self._filling, True
        row = self.table.rowCount()
        self.table.insertRow(row)
        box = _Choice()
        for number, name in sorted(fibers.items()):
            if number == c.fiber and name != c.name:  # the protocol keeps its own name until the user decides
                box.addItem(f"{number}  {name}  (protocol: {c.name})", (number, c.name))
            else:
                box.addItem(f"{number}  {name}", (number, name))
        if c.fiber not in fibers:
            box.addItem(f"{c.fiber}  {c.name}  (not in the fiber set)", (c.fiber, c.name))
        box.setCurrentIndex(next(i for i in range(box.count()) if box.itemData(i)[0] == c.fiber))
        box.activated.connect(self._edited)
        self.table.setCellWidget(row, 0, box)
        self.table.setItem(row, 1, QtWidgets.QTableWidgetItem(f"{c.power_mw:g}"))
        self._filling = filling
        self._edited()

    def _remove_rows(self):
        rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()}, reverse=True)
        for r in rows:
            self.table.removeRow(r)
        if rows:
            self._edited()

    def _show_remove(self):
        self.remove_btn.setEnabled(bool(self.table.selectionModel().selectedRows()))

    def _every_fiber(self):
        p = self.read()
        powers = sorted({c.power_mw for c in p.conditions}) or [1.0]
        p.conditions = protocols.fill_combinations(sorted(self._fibers().items()), powers)
        self._show(p, modified=True)

    def _use_names(self):
        p, fibers = self.read(), self._fibers()
        for c in p.conditions:
            c.name = fibers.get(c.fiber, c.name)
        self._show(p, modified=True)

    # ------------------------------------------------------------------ protocol in and out of the fields
    def _show(self, p, modified: bool = False) -> None:
        self._filling = True
        for key, (_, w) in self.times.items():
            w.setValue(getattr(p, key))
        self.blocks.setValue(p.blocks)
        self.never_twice.setChecked(p.never_same_fiber_twice)
        self.table.setRowCount(0)
        for c in p.conditions:
            self._add_row(c)
        self._filling = False
        self.modified = modified
        self.check()

    def read(self) -> protocols.Protocol:
        """As the fields show it. A power that is no number counts as 0, which the checks refuse."""
        def number(row):
            try:
                mw = float(self.table.item(row, 1).text().replace(",", "."))
            except (AttributeError, ValueError):
                return 0.0
            return mw if math.isfinite(mw) else 0.0
        conditions = [protocols.Condition(*self.table.cellWidget(r, 0).currentData(), number(r)) for r in range(self.table.rowCount())]
        return protocols.Protocol(name=self.name, blocks=self.blocks.value(), never_same_fiber_twice=self.never_twice.isChecked(),
                                  conditions=conditions, **{k: w.value() for k, (_, w) in self.times.items()})

    def _edited(self, *_):
        if not self._filling:
            self.modified = True
            self.check()

    def fibers_changed(self) -> None:
        """Other fibers, or other names: the rows offer them."""
        if self.stimulates:
            self._show(self.read(), self.modified)

    # ------------------------------------------------------------------ checks
    def words(self) -> str:
        """What the next recording does."""
        if not self.stimulates:
            return NONE
        return f"{self.name or 'new protocol'} (not saved)" if self.modified or not self.name else self.name

    def expected_s(self) -> float:
        """How long the protocol takes; exactly only when it starts, as the times after the stimulation are random."""
        s = self.engine.plan().cycle_s
        return protocols.expected_frames(self.read(), 1000 * s) * s

    def check(self) -> None:
        if self._filling:
            return
        on = self.stimulates
        for w, show in ((self.table_panel, on), (self.no_table, not on), (self.fields, on), (self.checks, on),
                        (self.not_saved, on and self.modified)):
            w.setVisible(show)
        self.buttons["Copy"].setEnabled(on)
        self.buttons["Save"].setEnabled(on and (self.modified or not self.name))
        self.buttons["Delete"].setEnabled(on and bool(self.name))
        self._show_remove()
        self.errors, self.warnings = [], []
        if on:
            p = self.read()
            for problem in self.engine.protocol_problems(p):
                (self.errors if problem.is_error else self.warnings).append(problem.text)
            short, long = ((p.pre_ms + p.stim_ms + x) / 1000 for x in (p.post_min_ms, p.post_max_ms))
            self.size.setText(f"{p.blocks * len(p.conditions)} trials, {len(p.conditions)} in each of {p.blocks} blocks\n"
                              f"One trial {short:g} to {long:g} s, together about {self.expected_s() / 60:.1f} min")
            self.found.set_rows([("ok", "Ready to run") if not self.errors else ("error", "Cannot run yet")]
                                + [("error", t) for t in self.errors] + [("warning", t) for t in self.warnings])
            self.names_btn.setVisible(bool(self.warnings))
        self.changed.emit()

    # ------------------------------------------------------------------ files
    def _folder(self):
        return self.engine._folder("protocols_folder")

    def _saved(self) -> list:
        return protocols.list_protocols(self._folder())

    def refresh(self) -> None:
        """The list of saved protocols."""
        self.choice.blockSignals(True)
        self.choice.clear()
        self.choice.addItem(NONE, None)
        for name in self._saved():
            self.choice.addItem(name, name)
        if self.stimulates and self.choice.findData(self.name) < 0:
            self.choice.addItem(self.name or NEW, self.name)
        self.choice.setCurrentIndex(self.choice.findData(self.name) if self.stimulates else 0)
        self.choice.blockSignals(False)

    def _may_leave(self) -> bool:
        return not (self.stimulates and self.modified) or go_on(self, "Protocol", "The changes of this protocol are not saved.", "Drop them")

    def _chosen(self, _i):
        name = self.choice.currentData()
        if name == (self.name if self.stimulates else None):
            return
        if self._may_leave():
            if name is None:
                self._show_none()
            else:
                self._open(name)
        self.refresh()

    def _use(self, name: str, stimulates: bool) -> None:
        self.name, self.stimulates = name, stimulates
        self.engine.cfg["fiber"]["protocol"] = name

    def _show_none(self):
        self._use("", False)
        self.modified = False
        self.check()
        self.refresh()

    def _open(self, name) -> bool:
        try:
            p = protocols.load_protocol(self._folder(), name)
        except (OSError, ValueError) as error:
            QtWidgets.QMessageBox.warning(self, "Protocol", f"The protocol {name} could not be read: {error}")
            return False
        self._use(name, True)
        self._show(p)
        self.refresh()
        return True

    def new(self) -> None:
        if self._may_leave():
            self._use("", True)
            self._show(protocols.Protocol())
            self.refresh()

    def save(self) -> None:
        if self.name:
            self._write(self.name)
        else:
            self.save_as()

    def save_as(self) -> None:
        name, ok = QtWidgets.QInputDialog.getText(self, "Protocol", "Name of the protocol")
        if not ok:
            return
        try:
            name = protocols.check_name(name)
        except ValueError as error:
            QtWidgets.QMessageBox.warning(self, "Protocol", str(error))
            return
        if name in self._saved() and name != self.name and not go_on(self, "Protocol", f"There is a protocol {name} already.", "Replace it"):
            return
        self._write(name)

    def _write(self, name):
        p = self.read()
        p.name = name
        try:
            protocols.save_protocol(self._folder(), p)
        except OSError as error:
            QtWidgets.QMessageBox.warning(self, "Protocol", f"The protocol {name} could not be saved: {error}")
            return
        self._use(name, True)
        self.modified = False
        self.check()
        self.refresh()

    def delete(self) -> None:
        if not go_on(self, "Delete protocol", f"Delete the protocol {self.name}? This cannot be undone. Recordings keep their own copy.", "Delete"):
            return
        try:
            protocols.delete_protocol(self._folder(), self.name)
        except OSError as error:
            QtWidgets.QMessageBox.warning(self, "Delete protocol", str(error))
            return
        self._show_none()

    def folder_changed(self) -> None:
        self.modified = self.modified or self.stimulates and self.name not in self._saved()
        self.check()
        self.refresh()
