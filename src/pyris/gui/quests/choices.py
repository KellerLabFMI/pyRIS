"""One of several answers for the whole image, in a quest that the lab has described itself (engine/quests/own.py): a button for each, with the number key that
gives the same answer, and below them "Cannot tell"."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, set_kind

from .. import theme

SHOWN_MS = 120  # so long a button looks pressed, if its key was pressed


class Choices(QtWidgets.QWidget):
    chosen = QtCore.Signal(str)  # empty: one cannot tell

    def __init__(self):
        super().__init__()
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        self.help = theme.label("", wrap=True)
        self.help.setAlignment(QtCore.Qt.AlignmentFlag.AlignTop | QtCore.Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(self.help)
        self._grid = QtWidgets.QGridLayout()
        self._grid.setSpacing(SIZE["gap"])
        lay.addLayout(self._grid)
        self.unsure = QtWidgets.QPushButton("Cannot tell (D)")
        self.unsure.setToolTip("This image does not say it. Key: D, or arrow down")
        self.unsure.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.unsure.clicked.connect(lambda: self.chosen.emit(""))
        set_kind(self.unsure, "quiet")
        lay.addWidget(self.unsure, 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        lay.addStretch(1)
        self.names: tuple = ()
        self.buttons: list[QtWidgets.QPushButton] = []

    def ask(self, names: tuple, proposed: str) -> None:
        """proposed: what the network says, or nothing."""
        if names != self.names:
            self.names = names
            for b in self.buttons:
                self._grid.removeWidget(b)
                b.deleteLater()
            self.buttons = []
            columns = 2 if len(names) in (2, 4) else 3
            for k, name in enumerate(names):
                b = QtWidgets.QPushButton()
                b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)  # the keys of the keyboard stay with the page
                b.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
                b.clicked.connect(lambda _on=False, name=name: self.chosen.emit(name))
                self._grid.addWidget(b, k // columns, k % columns)
                self.buttons.append(b)
            for c in range(3):
                self._grid.setColumnStretch(c, int(c < columns))
        for k, (b, name) in enumerate(zip(self.buttons, names), 1):
            its = name == proposed
            b.setText(f"{k}  {name}".replace("&", "&&"))
            b.setToolTip(f"Your answer: {name}. Key: {k}" + (", or arrow to the right. The network proposes it" if its else ""))
            b.setAccessibleName(name)
            set_kind(b, "primary" if its else "")

    def press(self, name: str) -> None:
        """Its key was pressed."""
        b = self.buttons[self.names.index(name)] if name in self.names else self.unsure
        b.setDown(True)
        QtCore.QTimer.singleShot(SHOWN_MS, b, lambda: b.setDown(False))
