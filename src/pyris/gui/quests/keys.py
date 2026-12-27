"""The three answers as the arrow keys of the keyboard: close together, and at the end of each arrow the words for what it says."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import set_kind

from ...engine.quests.files import NO, UNSURE, YES
from .. import theme

Align = QtCore.Qt.AlignmentFlag
KEYS = ((NO, "left", "arrow to the left"), (UNSURE, "down", "arrow down"), (YES, "right", "arrow to the right, or Enter"))
CLOSE = 4  # pixels between two keys
SHOWN_MS = 120  # so long a key looks pressed on the screen, if it was pressed on the keyboard


class ArrowKeys(QtWidgets.QWidget):
    said = QtCore.Signal(int)  # NO | UNSURE | YES

    def __init__(self):
        super().__init__()
        grid = QtWidgets.QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(CLOSE)
        self.keys: dict[int, QtWidgets.QPushButton] = {}
        self.words: dict[int, QtWidgets.QPushButton] = {}
        places = {NO: (0, 0, 1, 1, Align.AlignRight), UNSURE: (1, 0, 1, 5, Align.AlignHCenter), YES: (0, 4, 1, 1, Align.AlignLeft)}
        for column, (answer, arrow, _) in enumerate(KEYS, 1):
            def say(answer=answer):
                self.said.emit(answer)
            key = self.keys[answer] = theme.icon_button(f"arrow-{arrow}", "", say)
            grid.addWidget(key, 0, column)
            words = self.words[answer] = QtWidgets.QPushButton()  # a click on them is an answer, too
            set_kind(words, "quiet")
            words.clicked.connect(lambda _on=False, say=say: say())
            *where, side = places[answer]
            grid.addWidget(words, *where, side)
            for b in (key, words):
                b.setToolTip("Your answer")
                b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)  # the keys of the keyboard stay with the page
                stays = b.sizePolicy()
                stays.setRetainSizeWhenHidden(True)  # nothing moves if there are fewer answers
                b.setSizePolicy(stays)
        for column in (0, 4):
            grid.setColumnStretch(column, 1)  # the keys are in the middle, whatever the words are

    def set_answers(self, left: str, below: str, right: str) -> None:
        """What each key says. Empty: this answer is not possible now."""
        for (answer, _, on_keyboard), text in zip(KEYS, (left, below, right)):
            key, words = self.keys[answer], self.words[answer]
            words.setText(text)
            key.setAccessibleName(text)
            for b in (key, words):
                b.setToolTip(f"Your answer: {text}. Key: {on_keyboard}")
                b.setVisible(bool(text))

    def text(self, answer: int) -> str:
        return self.words[answer].text()

    def allow(self, answer: int, on: bool) -> None:
        self.keys[answer].setEnabled(on)
        self.words[answer].setEnabled(on)

    def press(self, answer: int) -> None:
        """It was pressed on the keyboard."""
        key = self.keys[answer]
        if key.isVisible() and key.isEnabled():
            key.setDown(True)
            QtCore.QTimer.singleShot(SHOWN_MS, key, lambda: key.setDown(False))
