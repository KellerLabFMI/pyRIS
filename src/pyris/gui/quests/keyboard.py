"""Spine by me: a small keyboard that shows what each key does now. Only the left half, because all keys but the arrows and Backspace are there.

Its keys can be clicked as well, so what they do needs no buttons beside it. A key without a function has only a faint edge.
"""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE

from .. import theme

BACK, SPACE = "Bksp", "Space"
ROWS = ((0.0, ("1", "2", "3", "4", "5", BACK)), (0.25, tuple("QWERT")), (0.5, tuple("ASDFG")), (0.75, tuple("ZXCVB")), (1.5, (SPACE,)))  # how far each row is to the right, in keys
ACROSS, SPACE_WIDE = 6.0, 3.5  # keys
CLOSE = 3  # pixels between two keys
LEAST, MOST = 46, 66  # pixels: width of a key
LOWEST, HIGHEST = 27, 36  # its height


class KeyboardPicture(QtWidgets.QWidget):
    clicked = QtCore.Signal(str)  # the key

    def __init__(self):
        super().__init__()
        self.names: dict[str, str] = {}
        self._styled = [theme.label("", kind) for kind in ("numbers", "secondary")]  # never seen: they have the two fonts of the style
        for w in self._styled:
            w.setParent(self)
            w.hide()
        self.setAccessibleName("Keys")
        self.setMouseTracking(True)
        self._below: str | None = None  # the key below the mouse

    def set_names(self, names: dict[str, str]) -> None:
        """What each key does now."""
        if names != self.names:
            self.names = dict(names)
            self.setAccessibleDescription(", ".join(f"{key}: {name}" for key, name in names.items()))
            self.update()

    def key_at(self, at: QtCore.QPointF) -> str | None:
        """Only one that does something."""
        return next((key for key, r in self.places().items() if key in self.names and r.contains(at)), None)

    def _point_at(self, key: str | None) -> None:
        if key != self._below:
            self._below = key
            self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor if key else QtCore.Qt.CursorShape.ArrowCursor)
            self.update()

    def mouseMoveEvent(self, ev) -> None:
        self._point_at(self.key_at(ev.position()))

    def leaveEvent(self, ev) -> None:
        self._point_at(None)

    def mousePressEvent(self, ev) -> None:
        key = self.key_at(ev.position())
        if key and ev.button() == QtCore.Qt.MouseButton.LeftButton:
            self.clicked.emit(key)

    @staticmethod
    def least_height() -> int:
        return LOWEST * len(ROWS)

    @staticmethod
    def size_in(width: int, height: int) -> QtCore.QSize | None:
        """As large as this room allows, and always narrower than it. None: too small to read."""
        wide, high = min(MOST, int(0.94 * width / ACROSS)), min(HIGHEST, height // len(ROWS))
        return QtCore.QSize(round(wide * ACROSS), high * len(ROWS)) if wide >= LEAST and high >= LOWEST else None

    def places(self) -> dict[str, QtCore.QRectF]:
        wide, high = self.width() / ACROSS, self.height() / len(ROWS)
        return {key: QtCore.QRectF((first + k) * wide, r * high, (SPACE_WIDE if key == SPACE else 1) * wide - CLOSE, high - CLOSE).translated(0.5, 0.5)
                for r, (first, keys) in enumerate(ROWS) for k, key in enumerate(keys)}

    def paintEvent(self, _ev) -> None:
        p, c, middle = QtGui.QPainter(self), theme.COLOR, QtCore.Qt.AlignmentFlag.AlignCenter
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        for w in self._styled:
            w.ensurePolished()
        letters, words = (w.font() for w in self._styled)
        for key, r in self.places().items():
            name = self.names.get(key, "")
            p.setPen(QtGui.QPen(QtGui.QColor(c["accent" if name else "border"]), 1))
            p.setBrush(QtGui.QColor(c["border" if key == self._below else "control"]) if name else QtCore.Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r, SIZE["radius"], SIZE["radius"])
            p.setFont(letters)
            p.setPen(QtGui.QColor(c["accent" if name else "text_disabled"]))
            if key == SPACE:
                p.setFont(words)
                p.setPen(QtGui.QColor(c["text" if name else "text_disabled"]))
                p.drawText(r, middle, f"{SPACE}: {name}" if name else SPACE)
                continue
            if not name:
                p.drawText(r, middle, key)
                continue
            above, below = QtCore.QRectF(r), QtCore.QRectF(r)
            above.setBottom(r.center().y() + 1)
            below.setTop(r.center().y() - 1)
            p.drawText(above, middle, key)
            p.setPen(QtGui.QColor(c["text"]))
            self._write(p, below.adjusted(2, 0, -2, 0), words, name)
        p.end()

    @staticmethod
    def _write(p: QtGui.QPainter, r: QtCore.QRectF, font: QtGui.QFont, text: str) -> None:
        """Narrower letters if it is too long."""
        p.setFont(font)
        font = p.font()
        wide = QtGui.QFontMetricsF(font).horizontalAdvance(text)
        if wide > r.width():
            font.setPixelSize(max(9, int(QtGui.QFontInfo(font).pixelSize() * r.width() / wide)))
        p.setFont(font)
        p.drawText(r, QtCore.Qt.AlignmentFlag.AlignCenter, text)
