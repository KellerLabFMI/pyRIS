"""The solid brain that is turned with the mouse, and the three planes through the images of the scanner. What they show is drawn by engine/human/surface.py and fmri.py."""

from __future__ import annotations

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE

from .. import theme

Qt = QtCore.Qt
SIDES = {"Left": (-90, 0), "Right": (90, 0), "Top": (0, 89.9), "Front": (180, 0), "Back": (0, 0), "Below": (0, -89.9)}  # turn, tilt
SIDE_TIP = "Looks at the brain from this side"
AT_FIRST = -40.0, 35.0
PLANES = ("From the left", "From behind", "From above")


def turn_of(around: float, tilt: float) -> np.ndarray:
    """[3 x 3]: from right, front, top of the person to right, down and away on the screen."""
    a, e = np.deg2rad([around, tilt])
    right = np.array([np.cos(a), np.sin(a), 0.0])
    away = np.array([-np.sin(a) * np.cos(e), np.cos(a) * np.cos(e), -np.sin(e)])
    return np.stack([right, np.cross(away, right), away])


class BrainView(QtWidgets.QWidget):
    turned = QtCore.Signal()
    clicked = QtCore.Signal(int)  # the corner of the surface
    drew = QtCore.Signal(object)  # the corners inside a line that was drawn around them

    def __init__(self):
        super().__init__()
        self.setMinimumSize(360, 300)
        self.setAccessibleName("Brain in 3D")
        self.setToolTip("Drag: turn. Wheel: zoom. Double click: back to the first view. Click: take this area")
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.around, self.tilt = AT_FIRST
        self.zoom, self.still = 1.0, False  # still: dragging draws a line around an area
        self.picture = self.scale = None  # surface.Picture; (colours, words at the top, words at the bottom)
        self.wide = 180.0  # mm
        self._press = self._begin = None
        self._went = False  # the mouse was moved since it was pressed: also a line that ends where it began is no click
        self._line: list = []
        self._numbers = theme.label("", "numbers")
        self._numbers.setParent(self)
        self._numbers.hide()

    @property
    def held(self) -> bool:
        return self._press is not None and not self.still

    def turn(self) -> np.ndarray:
        return turn_of(self.around, self.tilt)

    def px_mm(self) -> float:
        return self.zoom * 0.98 * min(self.width(), self.height()) / self.wide

    def look(self, around: float, tilt: float) -> None:
        self.around, self.tilt = around, tilt
        self.turned.emit()

    def set_picture(self, picture) -> None:
        self.picture = picture
        self._data = np.ascontiguousarray(picture.rgb)
        h, w = self._data.shape[:2]
        self._image = QtGui.QImage(self._data.data, w, h, 3 * w, QtGui.QImage.Format.Format_RGB888)
        self.update()

    def paintEvent(self, _ev):
        p, t = QtGui.QPainter(self), theme.current()
        p.fillRect(self.rect(), QtGui.QColor(theme.COLOR["image_background"]))
        if self.picture is None:
            return
        p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(QtCore.QRectF(self.rect()), self._image)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        self._numbers.ensurePolished()
        p.setFont(self._numbers.font())
        p.setPen(QtGui.QColor(t.text))
        x, y, px = SIZE["padding"], self.height() - SIZE["padding"], self.px_mm()
        bar = 50 if 50 * px < self.width() / 3 else 10
        p.fillRect(QtCore.QRectF(x, y - 3, bar * px, 3), QtGui.QColor(t.text))
        p.drawText(QtCore.QPointF(x, y - 8), f"{bar} mm")
        if self.scale is not None:
            colors, top, bottom = self.scale
            for k in range(120):
                p.fillRect(QtCore.QRectF(x, x + k, 10, 1), QtGui.QColor(*(int(v) for v in colors[len(colors) - 1 - k * (len(colors) - 1) // 119])))
            p.drawText(QtCore.QPointF(x + 16, x + 10), top)
            p.drawText(QtCore.QPointF(x + 16, x + 120), bottom)
        middle, turn = QtCore.QPointF(self.width() - 55, self.height() - 50), self.turn()
        for axis, name in enumerate(("R", "Front", "Top")):
            way = QtCore.QPointF(float(turn[0, axis]), float(turn[1, axis]))
            p.drawLine(middle, middle + way * 22)
            if np.hypot(way.x(), way.y()) > 0.3:
                p.drawText(middle + way * 34 + QtCore.QPointF(-4 * len(name), 4), name)
        if len(self._line) > 1:
            p.setPen(QtGui.QPen(QtGui.QColor(t.accent), 2, Qt.PenStyle.DashLine))
            p.drawPolygon(QtGui.QPolygonF(self._line))

    def _corner(self, at: QtCore.QPointF) -> int:
        """Of the surface, at this place of the widget or a few pixels beside it. -1: none."""
        seen = self.picture.seen
        h, w = seen.shape
        x, y = int(at.x() * w / max(self.width(), 1)), int(at.y() * h / max(self.height(), 1))
        return int(seen[y, x]) if 0 <= x < w and 0 <= y < h else -1

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self._press = self._begin = ev.position()
            self._went = False
            self._line = [ev.position()] if self.still else []

    def mouseMoveEvent(self, ev):
        if self._press is None:
            return
        by, self._press = ev.position() - self._press, ev.position()
        self._went = self._went or (ev.position() - self._begin).manhattanLength() > 4
        if self.still:
            self._line.append(ev.position())
            self.update()
        elif self._went:
            self.look((self.around - 0.4 * by.x() + 180) % 360 - 180, float(np.clip(self.tilt + 0.4 * by.y(), -89.9, 89.9)))

    def mouseReleaseEvent(self, ev):
        if self._press is None or self.picture is None:
            self._press = None
            return
        self._press = None
        line, self._line = self._line, []
        if not self._went:
            if (corner := self._corner(ev.position())) >= 0:
                self.clicked.emit(corner)
        elif self.still and len(line) > 3:
            h, w = self.picture.seen.shape
            shape = QtGui.QPainterPath()
            shape.addPolygon(QtGui.QPolygonF([QtCore.QPointF(p.x() * w / self.width(), p.y() * h / self.height()) for p in line]))
            shape.closeSubpath()
            mask = QtGui.QImage(w, h, QtGui.QImage.Format.Format_Grayscale8)
            mask.fill(0)
            q = QtGui.QPainter(mask)
            q.fillPath(shape, QtGui.QColor(Qt.GlobalColor.white))
            q.end()
            inside = np.frombuffer(mask.constBits(), np.uint8).reshape(h, mask.bytesPerLine())[:, :w] > 0
            self.drew.emit(np.unique(self.picture.seen[inside & (self.picture.seen >= 0)]))
        self.turned.emit()
        self.update()

    def mouseDoubleClickEvent(self, _ev):
        self.zoom = 1.0
        self.look(*AT_FIRST)

    def wheelEvent(self, ev):
        self.zoom = float(np.clip(self.zoom * 1.0015 ** ev.angleDelta().y(), 0.4, 6))
        self.turned.emit()
        ev.accept()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self.turned.emit()


class Plane(QtWidgets.QWidget):
    """One slice, with lines where the other two are."""

    moved = QtCore.Signal(int, float, float)  # which plane, mm to the right and up in it

    def __init__(self, axis: int):
        super().__init__()
        self.axis = axis
        self.setMinimumSize(130, 130)
        self.setAccessibleName(f"Slice, seen {PLANES[axis].lower()}")
        self.setToolTip(f"Slice seen {PLANES[axis].lower()}. Click or drag: the other two slices go to this place")
        self.setCursor(Qt.CursorShape.CrossCursor)
        self._image = None

    def set_picture(self, rgb: np.ndarray, low, high, at) -> None:
        """low, high: mm of its edges, across and up. at: mm of the lines."""
        self._data, self.low, self.high, self.at = np.ascontiguousarray(rgb), low, high, at
        h, w = rgb.shape[:2]
        self._image = QtGui.QImage(self._data.data, w, h, 3 * w, QtGui.QImage.Format.Format_RGB888)
        self.update()

    def _rect(self) -> QtCore.QRectF:
        wide, tall = self.high[0] - self.low[0], self.high[1] - self.low[1]
        s = min(self.width() / wide, self.height() / tall)
        return QtCore.QRectF((self.width() - s * wide) / 2, (self.height() - s * tall) / 2, s * wide, s * tall)

    def paintEvent(self, _ev):
        p, t = QtGui.QPainter(self), theme.current()
        p.fillRect(self.rect(), QtGui.QColor(theme.COLOR["image_background"]))
        if self._image is None:
            return
        p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        r = self._rect()
        p.drawImage(r, self._image)
        x = r.left() + (self.at[0] - self.low[0]) / (self.high[0] - self.low[0]) * r.width()
        y = r.bottom() - (self.at[1] - self.low[1]) / (self.high[1] - self.low[1]) * r.height()
        color = QtGui.QColor(t.accent)
        color.setAlphaF(0.7)
        p.setPen(QtGui.QPen(color, 1))
        p.drawLine(QtCore.QPointF(x, r.top()), QtCore.QPointF(x, r.bottom()))
        p.drawLine(QtCore.QPointF(r.left(), y), QtCore.QPointF(r.right(), y))
        p.setPen(QtGui.QColor(t.text))
        p.drawText(QtCore.QPointF(6, 16), PLANES[self.axis])
        if self.axis:
            p.drawText(QtCore.QPointF(self.width() - 16, self.height() - 6), "R")

    def _go(self, ev):
        if self._image is not None and ev.buttons() & Qt.MouseButton.LeftButton:
            r = self._rect()
            across = self.low[0] + (ev.position().x() - r.left()) / r.width() * (self.high[0] - self.low[0])
            up = self.low[1] + (r.bottom() - ev.position().y()) / r.height() * (self.high[1] - self.low[1])
            self.moved.emit(self.axis, float(np.clip(across, self.low[0], self.high[0])), float(np.clip(up, self.low[1], self.high[1])))

    mousePressEvent = mouseMoveEvent = _go
