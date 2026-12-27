"""The look of every table: no lines between the cells, text under its header, numbers at the right with their header."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from . import theme


def _side(number: bool):
    side = QtCore.Qt.AlignmentFlag.AlignRight if number else QtCore.Qt.AlignmentFlag.AlignLeft
    return side | QtCore.Qt.AlignmentFlag.AlignVCenter


class _Cells(QtWidgets.QStyledItemDelegate):
    """Space at both sides of the text: it stands under its header, and a number does not touch the text of the next column."""

    SPACE = 5  # with the margin that Qt leaves (3), that of the headers (8)

    def __init__(self, table, numbers):
        super().__init__(table)
        self.numbers = numbers

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        option.displayAlignment = _side(index.column() in self.numbers)

    def sizeHint(self, option, index):
        return super().sizeHint(option, index) + QtCore.QSize(2 * self.SPACE, 0)

    def paint(self, painter, option, index, room: int = 0):
        """room: kept free at the right end, for a button of the cell."""
        whole = QtWidgets.QStyleOptionViewItem(option)
        self.initStyleOption(whole, index)
        whole.text = ""
        whole.widget.style().drawControl(QtWidgets.QStyle.ControlElement.CE_ItemViewItem, whole, painter, whole.widget)
        text = QtWidgets.QStyleOptionViewItem(option)
        text.rect = option.rect.adjusted(self.SPACE, 0, -self.SPACE - room, 0)
        super().paint(painter, text, index)


class Typed(_Cells):
    """Cells with text, and a pencil beside it while the mouse is on this column or its header: a click on that, or a double click on the text, opens a field to
    type in."""

    SIZE_PX, GAP = 16, 8

    def __init__(self, table):
        super().__init__(table, ())
        self.pencil = theme.own_icon("pencil", "text_secondary")
        self.under_mouse = -1  # column
        self._parts = table.viewport(), table.horizontalHeader().viewport()
        for part in self._parts:
            part.setMouseTracking(True)
            part.installEventFilter(self)

    def eventFilter(self, watched, event):
        if watched in self._parts:
            if event.type() in (QtCore.QEvent.Type.MouseMove, QtCore.QEvent.Type.HoverMove):
                x = int(event.position().x())
                self._point_at(self.parent().columnAt(x) if watched is self._parts[0] else self.parent().horizontalHeader().logicalIndexAt(x))
            elif event.type() == QtCore.QEvent.Type.Leave:
                self._point_at(-1)
            return False
        return super().eventFilter(watched, event)

    def _point_at(self, column: int) -> None:
        if column != self.under_mouse:
            self.under_mouse = column
            self._parts[0].update()

    def pencil_at(self, option, index) -> QtCore.QRect:
        """Behind the text, or at the right end of the cell where the text is longer."""
        cell, words = option.rect, option.fontMetrics.horizontalAdvance(index.data() or "")
        x = min(cell.left() + 8 + (words + self.GAP if words else 0), cell.right() - self.SPACE - self.SIZE_PX)
        return QtCore.QRect(x, cell.center().y() - self.SIZE_PX // 2 + 1, self.SIZE_PX, self.SIZE_PX)

    def paint(self, painter, option, index):
        at = self.pencil_at(option, index)
        text = QtWidgets.QStyleOptionViewItem(option)
        super().paint(painter, text, index, room=self.SIZE_PX + self.GAP)
        if index.column() == self.under_mouse:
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


SPACE = _Cells.SPACE


def set_up(table: QtWidgets.QTableWidget, headers, numbers=(), read_only: bool = False, count: bool = False) -> None:
    """headers: of all columns; numbers: those of them with numbers. count: with the number of each row, only where messages name a
    row by it. read_only: rows are chosen one at a time, nothing is typed."""
    headers = list(headers)
    table.setColumnCount(len(headers))
    columns = {c for c, words in enumerate(headers) if words in numbers}
    for c, words in enumerate(headers):
        head = QtWidgets.QTableWidgetItem(words)
        head.setTextAlignment(_side(c in columns))
        table.setHorizontalHeaderItem(c, head)
    table.setItemDelegate(_Cells(table, columns))
    table.verticalHeader().setVisible(count)
    table.setShowGrid(False)
    if read_only:
        table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
