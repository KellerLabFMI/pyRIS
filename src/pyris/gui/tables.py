"""The look of every table: no lines between the cells, text under its header, numbers at the right with their header."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets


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
