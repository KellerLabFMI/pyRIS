"""The start of the page Quests: one large button for each quest, in the middle. Nothing is looked up or made before one is chosen."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from .. import theme

WIDE = 220  # pixels of a button
DRAWN = 56  # pixels: height of its drawing
ICONS = {"spines": "spine-mushroom", "cells": "cells", "pose": "mouse"}


class Start(QtWidgets.QWidget):
    chosen = QtCore.Signal(str)

    def __init__(self, titles: dict, about: dict):
        """titles, about: {game: words}"""
        super().__init__()
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2 * SIZE["padding"])
        row.addStretch(1)
        self.buttons, self.begun = {}, {}
        for game, title in titles.items():
            b = self.buttons[game] = QtWidgets.QPushButton()
            b.setAccessibleName(title)
            b.setAccessibleDescription(about[game])
            b.setToolTip(f"Starts this quest: {about[game]}")
            b.clicked.connect(lambda _on=False, game=game: self.chosen.emit(game))
            lay = QtWidgets.QVBoxLayout(b)
            lay.setContentsMargins(*4 * (2 * SIZE["padding"],))
            lay.setSpacing(SIZE["gap"])
            drawing = QtWidgets.QLabel()
            drawing.setPixmap(theme.own_icon(ICONS[game]).pixmap(QtCore.QSize(DRAWN, DRAWN), self.devicePixelRatioF()))
            drawing.setFixedHeight(DRAWN)
            name, what = QtWidgets.QLabel(f"<b>{title}</b>"), theme.label(about[game], wrap=True)
            self.begun[game] = theme.label("")
            for w in (drawing, name, what, self.begun[game]):
                w.setAlignment(QtCore.Qt.AlignmentFlag.AlignHCenter | QtCore.Qt.AlignmentFlag.AlignTop)
                w.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                w.ensurePolished()
                lay.addWidget(w, int(w is what))
            row.addWidget(b)
        row.addStretch(1)
        high = max(b.layout().totalHeightForWidth(WIDE) for b in self.buttons.values())
        for b in self.buttons.values():
            b.setFixedSize(WIDE, high)  # a button does not ask its layout

    def say_begun(self, game: str, words: str) -> None:
        """Which quest was left in the middle of a round. Empty: none."""
        for g, w in self.begun.items():
            w.setText(words if g == game else "")
