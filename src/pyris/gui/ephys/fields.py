"""Inputs for a list of settings that are all of the same few kinds, used for the cell, the detectors and the rules."""

from __future__ import annotations

from dataclasses import dataclass, field

from PySide6 import QtCore, QtWidgets

from .. import theme


@dataclass(frozen=True)
class Item:
    key: str
    words: str
    kind: str = "number"  # number | whole | choice | text | tick
    low: float = 0.0
    high: float = 1e6
    suffix: str = ""
    decimals: int = 1
    options: tuple = field(default=())  # of a choice: (value, words)
    tip: str = ""


class Fields(QtWidgets.QWidget):
    """Two inputs in a row. changed(key, value) comes once for each change by the user, not while a number is typed."""

    changed = QtCore.Signal(str, object)

    def __init__(self, items, columns: int = 2):
        super().__init__()
        self.items = {i.key: i for i in items}
        self.inputs, self.cells = {}, {}
        self.columns, self._placed = columns, tuple(self.items)
        lay = QtWidgets.QGridLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        for n, i in enumerate(items):
            w = self.inputs[i.key] = self._input(i)
            w.setToolTip(i.tip)
            w.setAccessibleName(i.words)
            cell = self.cells[i.key] = w if i.kind == "tick" else theme.form_field(i.words, w)
            lay.addWidget(cell, n // columns, n % columns, QtCore.Qt.AlignmentFlag.AlignBottom)
        for c in range(columns):
            lay.setColumnStretch(c, 1)

    def show_only(self, keys) -> None:
        """Those of the inputs that count now, without holes where the others were."""
        keys = set(keys)
        shown = tuple(k for k in self.items if k in keys)
        if shown == self._placed:
            return
        self._placed = shown
        for key, cell in self.cells.items():
            self.layout().removeWidget(cell)
            cell.setVisible(key in shown)
        for n, key in enumerate(shown):
            self.layout().addWidget(self.cells[key], n // self.columns, n % self.columns, QtCore.Qt.AlignmentFlag.AlignBottom)

    def _input(self, i: Item):
        if i.kind == "tick":
            w = QtWidgets.QCheckBox(i.words)
            w.clicked.connect(lambda on, key=i.key: self.changed.emit(key, on))
        elif i.kind == "choice":
            w = theme.ShortCombo()
            for value, words in i.options:
                w.addItem(words, value)
            w.activated.connect(lambda _, w=w, key=i.key: self.changed.emit(key, w.currentData()))
        elif i.kind == "text":
            w = QtWidgets.QLineEdit()
            w.editingFinished.connect(lambda w=w, key=i.key: self.changed.emit(key, w.text().strip()))
        else:
            w = QtWidgets.QSpinBox() if i.kind == "whole" else QtWidgets.QDoubleSpinBox()
            if i.kind == "number":
                w.setDecimals(i.decimals)
            w.setRange(int(i.low) if i.kind == "whole" else i.low, int(i.high) if i.kind == "whole" else i.high)
            w.setSuffix(i.suffix)
            w.setKeyboardTracking(False)
            w.valueChanged.connect(lambda value, key=i.key: self.changed.emit(key, value))
        return w

    def show_values(self, values: dict) -> None:
        """Without `changed`."""
        for key, w in self.inputs.items():
            if key not in values:
                continue
            w.blockSignals(True)
            kind, value = self.items[key].kind, values[key]
            if kind == "tick":
                w.setChecked(bool(value))
            elif kind == "choice":
                w.setCurrentIndex(w.findData(value))
            elif kind == "text":
                w.setText(str(value))
            else:
                w.setValue(int(value) if kind == "whole" else float(value))
            w.blockSignals(False)

    def set_choices(self, key: str, options) -> None:
        w = self.inputs[key]
        now = w.currentData()
        w.blockSignals(True)
        w.clear()
        for value, words in options:
            w.addItem(words, value)
        w.setCurrentIndex(w.findData(now))
        w.blockSignals(False)
