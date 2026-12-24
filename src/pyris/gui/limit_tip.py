"""The tip "What to know at the limit", for whoever asks for steps below 0.1 ms (engine/sampling.py)."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon

from . import theme


class LimitTip(QtWidgets.QWidget):
    """An info sign, a heading and one line for each thing to know. Without lines it is hidden."""

    def __init__(self, title: str = "What to know at the limit"):
        super().__init__()
        sign = QtWidgets.QLabel()
        sign.setPixmap(icon("info", "text_secondary").pixmap(16, 16))
        self.title, self.words = theme.label(title, ""), theme.label("", wrap=True)
        column = QtWidgets.QVBoxLayout()
        column.setSpacing(4)
        column.addWidget(self.title)
        column.addWidget(self.words)
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SIZE["gap"])
        row.addWidget(sign, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        row.addLayout(column, 1)
        self.set(())

    def set(self, lines, title: str = "") -> None:
        if title:
            self.title.setText(title)
        self.words.setText("\n".join(f"\u2022 {line}" for line in lines))
        self.setVisible(bool(lines))
        self._fit()

    def _fit(self) -> None:
        """As high as the wrapped lines: not every layout around it asks for that."""
        self.words.setMinimumHeight(self.words.heightForWidth(self.words.width()) if self.words.text() else 0)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()
