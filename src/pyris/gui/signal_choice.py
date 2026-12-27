"""A button that opens the list of all signals of a recording, under the device that has them, to choose which are drawn."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from . import theme
from .detach import on_screen

CHECKED, UNCHECKED = QtCore.Qt.CheckState.Checked, QtCore.Qt.CheckState.Unchecked
ROLE = QtCore.Qt.ItemDataRole.UserRole


class SignalChoice(QtWidgets.QPushButton):
    changed = QtCore.Signal(list)  # keys of the chosen ones, in the order of the list

    def __init__(self, words: str):
        super().__init__()
        self.setAccessibleName(words)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
        self.list = QtWidgets.QFrame(self, QtCore.Qt.WindowType.Popup)
        theme.set_kind(self.list, "bar")
        lay = QtWidgets.QVBoxLayout(self.list)
        lay.setContentsMargins(*4 * (SIZE["gap"],))
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setAccessibleName(words)
        self.tree.itemChanged.connect(self._ticked)
        lay.addWidget(self.tree)
        self._soon = QtCore.QTimer(self, singleShot=True, interval=0)  # a tick at a device changes all of its signals: told once
        self._soon.timeout.connect(self._tell)
        self.clicked.connect(self._open)
        self._names = {}
        self._words()

    def set_groups(self, groups) -> None:
        """[(name of the device, [(key, name of the signal), ...]), ...]"""
        self.tree.blockSignals(True)
        self.tree.clear()
        self._names = {}
        for words, signals in groups:
            top = QtWidgets.QTreeWidgetItem([words])
            top.setFlags(top.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable | QtCore.Qt.ItemFlag.ItemIsAutoTristate)
            self.tree.addTopLevelItem(top)
            for key, name in signals:
                it = QtWidgets.QTreeWidgetItem([name])
                it.setData(0, ROLE, key)
                it.setFlags(it.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(0, UNCHECKED)
                top.addChild(it)
                self._names[key] = name
            top.setExpanded(True)
        self.tree.blockSignals(False)
        self._words()

    def _items(self):
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            yield from (top.child(k) for k in range(top.childCount()))

    @property
    def chosen(self) -> list:
        return [it.data(0, ROLE) for it in self._items() if it.checkState(0) == CHECKED]

    def choose(self, keys) -> None:
        """Without a signal."""
        self.tree.blockSignals(True)
        for it in self._items():
            it.setCheckState(0, CHECKED if it.data(0, ROLE) in keys else UNCHECKED)
        self.tree.blockSignals(False)
        self._words()

    def _ticked(self, *_) -> None:
        self._soon.start()

    def _tell(self) -> None:
        self._words()
        self.changed.emit(self.chosen)

    def _words(self) -> None:
        chosen = self.chosen
        self.setText(self._names[chosen[0]] if len(chosen) == 1 else f"{len(chosen)} of {len(self._names)}" if self._names else "None")
        self.setToolTip("Signals to draw. " + ("Several stand under each other." if len(chosen) < 2 else self._list(chosen)))

    def _list(self, chosen) -> str:
        """The first of them: a probe has hundreds."""
        first = ", ".join(self._names[k] for k in chosen[:12])
        return first if len(chosen) <= 12 else f"{first} and {len(chosen) - 12} more"

    def _open(self) -> None:
        rows = min(18, self.tree.topLevelItemCount() + len(self._names))
        height = max(self.tree.sizeHintForRow(0), self.fontMetrics().height() + 4)
        at = QtCore.QRect(self.mapToGlobal(QtCore.QPoint(0, self.height())), QtCore.QSize(280, rows * height + 2 * SIZE["gap"] + 8))
        self.list.setGeometry(on_screen(at, [self.screen().availableGeometry()]))
        self.list.show()
