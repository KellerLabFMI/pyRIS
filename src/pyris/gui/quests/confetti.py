"""Confetti when a round of a game is finished.

The lab's guidelines for GUIs have no animations (5.6). People asked for this one: it is a thank-you, tells nothing that the page does not say in words,
takes no click, and is over after a few seconds. While something is recorded there is none (page.py).
"""

from __future__ import annotations

import math
import random
import time
from typing import NamedTuple

from PySide6 import QtCore, QtGui, QtWidgets

from .. import theme

PIECES = 180
LASTS, FADES = 3.4, 0.6  # s: from the first piece to the last, and how long they fade at the end
PICTURE = 16  # ms from one to the next
SLOWS = 3.0  # per s: so quickly the air stops a piece, which then only falls


class Piece(NamedTuple):
    """Lengths are in heights of the page, so that it looks the same in all windows, times in s, angles in radians."""

    aim: float  # where it is thrown to: 0 straight up
    speed: float
    falls: float  # speed
    sways: tuple[float, float, float]  # how far, how often, and where in this it starts
    spins: tuple[float, float]  # about itself, and where it starts
    tumbles: tuple[float, float]  # so that one sees more or less of it
    size: tuple[float, float]  # pixels

    @classmethod
    def thrown(cls) -> Piece:
        r, whole = random.uniform, 2 * math.pi
        return cls(r(-1.3, 1.3), r(0.6, 3.0), r(0.3, 0.55), (r(0.005, 0.02), r(3, 7), r(0, whole)), (r(-5, 5), r(0, whole)), (r(6, 14), r(0, whole)),
                   (r(8, 13), r(5, 8)))

    def place(self, t: float) -> tuple[float, float, float, float]:
        """After so many s: how far to the right of where it was thrown, how far below, its angle, and how much of its height one sees."""
        flown = (1 - math.exp(-SLOWS * t)) / SLOWS
        far, often, first = self.sways
        return (math.sin(self.aim) * self.speed * flown + far * (math.sin(often * t + first) - math.sin(first)),
                self.falls * (t - flown) - math.cos(self.aim) * self.speed * flown,
                self.spins[0] * t + self.spins[1], math.cos(self.tumbles[0] * t + self.tumbles[1]))


class Confetti(QtWidgets.QWidget):
    """Lies over all of its parent, and lets the mouse through. Its colours are those of the lines in plots, which mean nothing."""

    def __init__(self, parent: QtWidgets.QWidget, clock=time.monotonic):
        super().__init__(parent)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._clock, self._since, self._from = clock, 0.0, QtCore.QPoint()
        self.pieces: list[Piece] = []
        self.timer = QtCore.QTimer(self, interval=PICTURE)
        self.timer.timeout.connect(self._go_on)
        self.hide()

    def start(self, at: QtCore.QPoint) -> None:
        """All of it is thrown up from there."""
        self.pieces = [Piece.thrown() for _ in range(PIECES)]
        self._from, self._since = at, self._clock()
        self.show()
        self.raise_()
        self.timer.start()

    def stop(self) -> None:
        self.timer.stop()
        self.hide()

    def _go_on(self) -> None:
        if self._clock() - self._since < LASTS:
            self.update()
        else:
            self.stop()

    def paintEvent(self, _ev) -> None:
        t, high = self._clock() - self._since, self.height()
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setOpacity(min(1.0, max(0.0, (LASTS - t) / FADES)))
        colors = [QtGui.QColor(c) for c in theme.SET2]
        for k, piece in enumerate(self.pieces):
            x, y, angle, seen = piece.place(t)
            w, h = piece.size
            p.setTransform(QtGui.QTransform().translate(self._from.x() + x * high, self._from.y() + y * high).rotateRadians(angle).scale(1, seen))
            p.fillRect(QtCore.QRectF(-w / 2, -h / 2, w, h), colors[k % len(colors)])
