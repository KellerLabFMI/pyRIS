"""The start of the page Quests: one large button for each quest, in the middle, and below them smaller ones for those that the lab has described itself. Nothing is looked up or made before one is chosen."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, set_kind

from ...engine.quests.files import like
from .. import theme

WIDE = 220  # pixels of a button
DRAWN = 56  # pixels: height of its drawing
ACROSS, SMALL, ROWS = 3, 22, 4  # quests of the lab itself: in a row; pixels of their drawings; rows that are seen at once
OWN_ICONS = {"choice": "clipboard", "pose": "locations", "cells": "cells", "place": "overlay"}
ICONS = {"spines": "spine-mushroom", "cells": "cells", "pose": "mouse"}


class Start(QtWidgets.QWidget):
    chosen = QtCore.Signal(str)
    wanted = QtCore.Signal()  # a new quest

    def __init__(self, titles: dict, about: dict):
        """titles, about: {game: words}"""
        super().__init__()
        whole = QtWidgets.QVBoxLayout(self)
        whole.setContentsMargins(0, 0, 0, 0)
        whole.setSpacing(2 * SIZE["padding"])
        whole.addStretch(1)
        row = QtWidgets.QHBoxLayout()
        whole.addLayout(row)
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
        self.games = tuple(titles)
        self._own = QtWidgets.QScrollArea()
        self._own.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self._own.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._own.setFixedWidth(ACROSS * WIDE + (ACROSS - 1) * 2 * SIZE["padding"])
        self._own.hide()
        whole.addWidget(self._own, 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        self.new_btn = QtWidgets.QPushButton("New quest")
        self.new_btn.setIcon(theme.own_icon("plus"))
        self.new_btn.clicked.connect(self.wanted)
        set_kind(self.new_btn, "quiet")
        whole.addWidget(self.new_btn, 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        whole.addStretch(1)
        self.show_own({}, {}, "")

    def show_own(self, quests: dict, wrong: dict, why_not: str) -> None:
        """The quests that the lab has described itself. quests: {game: (title, about)}; wrong: {folder: why it cannot be used}; why_not: why none can be made now."""
        self.new_btn.setEnabled(not why_not)
        self.new_btn.setToolTip(why_not or "A quest of your own: your images, your question, and a network that learns from the answers")
        for game in [g for g in self.buttons if g not in self.games]:
            del self.buttons[game], self.begun[game]
        inside = QtWidgets.QWidget()
        grid = QtWidgets.QGridLayout(inside)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(2 * SIZE["padding"])
        grid.setVerticalSpacing(SIZE["gap"])
        cells = []
        for game, (title, about) in sorted(quests.items(), key=lambda q: q[1][0].lower()):
            b = self.buttons[game] = QtWidgets.QPushButton(theme.own_icon(OWN_ICONS[like(game)]), "")
            b.setIconSize(QtCore.QSize(SMALL, SMALL))
            b.setText(b.fontMetrics().elidedText(title, QtCore.Qt.TextElideMode.ElideRight, WIDE - SMALL - 4 * SIZE["padding"]).replace("&", "&&"))
            b.setAccessibleName(title)
            b.setAccessibleDescription(about)
            b.setToolTip(f"Starts this quest: {title}\n{about}")
            b.clicked.connect(lambda _on=False, game=game: self.chosen.emit(game))
            self.begun[game] = theme.label("")
            self.begun[game].setAlignment(QtCore.Qt.AlignmentFlag.AlignHCenter)
            self.begun[game].hide()
            cell = QtWidgets.QVBoxLayout()
            cell.setSpacing(0)
            cell.addWidget(b)
            cell.addWidget(self.begun[game])
            cells.append(cell)
        for folder, why in sorted(wrong.items()):
            b = QtWidgets.QPushButton(theme.own_icon("pencil-simple"), folder.replace("&", "&&"))
            b.setEnabled(False)
            b.setToolTip(f"It cannot be used: {why}")
            cell = QtWidgets.QVBoxLayout()
            cell.addWidget(b)
            cells.append(cell)
        for k, cell in enumerate(cells):
            cell.addStretch(1)
            for i in range(cell.count()):
                if w := cell.itemAt(i).widget():
                    w.setFixedWidth(WIDE)
            grid.addLayout(cell, k // ACROSS, k % ACROSS)
        for c in range(ACROSS):
            grid.setColumnMinimumWidth(c, WIDE)
        self._own.setWidget(inside)
        self._own.setVisible(bool(cells))
        rows = -(-len(cells) // ACROSS)
        high = inside.sizeHint().height()
        self._own.setFixedHeight(high + self._room() if rows <= ROWS else round(high * ROWS / rows))

    def _room(self) -> int:
        """For the words below a button that says that a round goes on."""
        return self.new_btn.fontMetrics().lineSpacing()

    def say_begun(self, game: str, words: str) -> None:
        """Which quest was left in the middle of a round. Empty: none."""
        for g, w in self.begun.items():
            w.setText(words if g == game else "")
            if g not in self.games:
                w.setVisible(bool(w.text()))
