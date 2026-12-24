"""The list of the fibers: number, name and colour of each, and on the Traces page a button that shows or hides its trace.

It shows what it is given and says what was clicked; the fibers themselves belong to the engine.
"""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE

from .. import tables, theme

NUMBER, NAME = 0, 1


def color_of(roi, index: int = 0) -> str:
    """The colour of a fiber as it was chosen, or one of the plot colours."""
    return roi.color or (theme.current().text2 if roi.is_background else theme.SET2[index % len(theme.SET2)])


def square(color: str) -> QtGui.QIcon:
    pix = QtGui.QPixmap(SIZE["icon"], SIZE["icon"])
    pix.fill(QtGui.QColor(color))
    return QtGui.QIcon(pix)


class RoiTable(QtWidgets.QTableWidget):
    color_picked = QtCore.Signal(int, str)  # row
    shown_changed = QtCore.Signal(int, bool)
    name_typed = QtCore.Signal(int, str)
    row_chosen = QtCore.Signal(int)  # -1: none

    def __init__(self, with_shown: bool = False):
        super().__init__()
        self.with_shown, self.editable = with_shown, not with_shown
        self._filling = False
        tables.set_up(self, ("No.", "Name", *(("Trace",) if with_shown else ()), "Colour"), ("No.",))
        head, mode = self.horizontalHeader(), QtWidgets.QHeaderView.ResizeMode
        for c in range(self.columnCount()):
            head.setSectionResizeMode(c, mode.Stretch if c == NAME else mode.ResizeToContents)
        self.verticalHeader().setDefaultSectionSize(SIZE["control_height"])
        self.setSelectionBehavior(self.SelectionBehavior.SelectRows)
        self.setSelectionMode(self.SelectionMode.NoSelection if with_shown else self.SelectionMode.SingleSelection)
        self.setEditTriggers(self.EditTrigger.DoubleClicked)
        self.itemChanged.connect(self._typed)
        self.currentCellChanged.connect(lambda row, *_: self._filling or self.row_chosen.emit(row))

    def set_rois(self, rois, hidden=()) -> None:
        """hidden: names of the fibers whose trace is not drawn."""
        row = self.currentRow()
        self._filling = True
        self.setRowCount(0)
        self.setRowCount(len(rois))
        for i, roi in enumerate(rois):
            number = QtWidgets.QTableWidgetItem(str(roi.number))
            number.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled | QtCore.Qt.ItemFlag.ItemIsSelectable)
            self.setItem(i, NUMBER, number)
            self.setItem(i, NAME, QtWidgets.QTableWidgetItem(roi.name))
            if self.with_shown:
                self.setCellWidget(i, 2, self._eye(i, roi.name not in hidden))
            color = QtWidgets.QToolButton()
            color.setAutoRaise(True)
            color.setIcon(square(color_of(roi, i)))
            color.setToolTip("Change the colour of this fiber")
            color.setAccessibleName(f"Colour of {roi.name}")
            color.clicked.connect(lambda _=False, i=i, now=color_of(roi, i): self._pick(i, now))
            self.setCellWidget(i, self.columnCount() - 1, color)
        self._set_flags()
        self._filling = False
        self.choose(row if row < len(rois) else -1)

    def _eye(self, row: int, shown: bool) -> QtWidgets.QToolButton:
        b = QtWidgets.QToolButton()
        b.setAutoRaise(True)
        b.setCheckable(True)
        b.setChecked(shown)

        def show(on):
            b.setIcon(theme.own_icon("eye" if on else "eye-slash", "text" if on else "text_secondary"))
            b.setToolTip(("Shown. Click to hide" if on else "Hidden. Click to show") + " the trace of this fiber. It is measured and saved all the same.")
        show(shown)
        b.toggled.connect(show)
        b.toggled.connect(lambda on: self.shown_changed.emit(row, on))
        return b

    def choose(self, row: int) -> None:
        """Without telling anybody."""
        filling, self._filling = self._filling, True
        if row < 0:
            self.setCurrentCell(-1, -1)
            self.clearSelection()
        elif row != self.currentRow():
            self.setCurrentCell(row, NAME)
        self._filling = filling

    def set_editable(self, on: bool) -> None:
        self.editable = on
        self._filling = True
        self._set_flags()
        self._filling = False

    def _set_flags(self):
        f = QtCore.Qt.ItemFlag
        flags = f.ItemIsEnabled | f.ItemIsSelectable | (f.ItemIsEditable if self.editable else f.NoItemFlags)
        for row in range(self.rowCount()):
            self.item(row, NAME).setFlags(flags)

    def type_name(self, row: int) -> None:
        """Open the name for typing. Enter or a click elsewhere ends it."""
        if self.editable and 0 <= row < self.rowCount():
            self.editItem(self.item(row, NAME))

    def _typed(self, item):
        if not self._filling and item.column() == NAME:
            self.name_typed.emit(item.row(), item.text().strip())

    def _pick(self, row, now):
        color = QtWidgets.QColorDialog.getColor(QtGui.QColor(now), self, "Colour of the fiber")
        if color.isValid():
            self.color_picked.emit(row, color.name())
