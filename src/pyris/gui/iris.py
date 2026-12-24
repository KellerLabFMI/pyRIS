"""The pyRIS logo as an iris that opens when the program starts, and closes when it ends.

The pupil opens as that of an eye does: the inner ends of the fibres move outwards, and the fibres are pushed outwards with them.
Meanwhile the iris turns: counter-clockwise to open, clockwise to close, as a lid or a valve.
Fully open it is exactly the logo. Closing is the same film backwards.
"""

from __future__ import annotations

import math

from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import COLOR

# The logo (docs/logo/pyris-icon.svg), in units of its 256 x 256 tile
TILE, CORNER = 256, 54
FIBRES, WIDTH = 40, 7
PUPIL, TIP = 42, 102  # radii: edge of the open pupil, end of the longest fibre
TRANSIENTS = ((0.02, 1), (0.27, 0.62), (0.42, 0.95), (0.68, 0.75), (0.84, 0.45))  # of the trace around the pupil: place, height
CLOSED = 0.8  # length to the tips while the pupil is closed, as a part of that in the logo

TURN = 90  # degrees, from closed to open

SIDE = 320  # px on the screen
FADE, SHUT, OPENING, OPEN = 120, 100, 700, 300  # ms: comes up closed, stays so, opens, stays open, goes


def _trace() -> list[float]:
    at = [i / FIBRES for i in range(FIBRES)]
    return [min(1.05, 0.2 + sum(a * math.exp(-((x - t) % 1) / 0.075) for t, a in TRANSIENTS)) for x in at]


def fibres(opening: float) -> list[tuple[float, float, float, bool]]:
    """(angle, radius of the inner end, of the outer end, bright) of each fibre. opening: 0 closed, 1 the logo."""
    out = CLOSED + (1 - CLOSED) * opening
    return [(2 * math.pi * i / FIBRES - math.pi / 2, PUPIL * max(0.0, opening), out * (PUPIL + (TIP - PUPIL) * v / 1.05), v > 0.62)
            for i, v in enumerate(_trace())]


def paint_logo(p: QtGui.QPainter, opening: float, turned: float = 0.0) -> None:
    """The logo on its tile, in units of the tile. turned: the iris on it, in degrees clockwise."""
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    p.setPen(QtCore.Qt.PenStyle.NoPen)
    p.setBrush(QtGui.QColor(COLOR["window"]))
    p.drawRoundedRect(QtCore.QRectF(0, 0, TILE, TILE), CORNER, CORNER)
    for angle, inner, outer, bright in fibres(opening):
        # towards the centre the fibres become thinner, so that all of them have room there
        ends = [(r, WIDTH / 2 * min(1.0, r / PUPIL)) for r in sorted({inner, max(inner, PUPIL), outer})]
        shape = QtGui.QPainterPath()
        shape.setFillRule(QtCore.Qt.FillRule.WindingFill)
        shape.addPolygon(QtGui.QPolygonF([QtCore.QPointF(r, -w) for r, w in ends] + [QtCore.QPointF(r, w) for r, w in reversed(ends)]))
        shape.closeSubpath()
        for r, w in (ends[0], ends[-1]):
            shape.addEllipse(QtCore.QPointF(r, 0), w, w)
        p.save()
        p.translate(TILE / 2, TILE / 2)
        p.rotate(math.degrees(angle) + turned)
        p.fillPath(shape, QtGui.QColor(COLOR["accent" if bright else "accent_pressed"]))
        p.restore()


class Iris(QtWidgets.QWidget):
    """The film, in a small window without a frame. A click ends it."""

    LASTS = FADE + SHUT + OPENING + OPEN + FADE

    finished = QtCore.Signal()

    def __init__(self, closing: bool = False):
        super().__init__(None, QtCore.Qt.WindowType.SplashScreen | QtCore.Qt.WindowType.FramelessWindowHint)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_QuitOnClose, False)  # the program goes on after it
        self.setWindowTitle("pyRIS")
        self.closing, self.opening, self.turned = closing, 0.0, 0.0
        self.curve = QtCore.QEasingCurve(QtCore.QEasingCurve.Type.OutBack)  # a little too far, and back
        self.curve.setOvershoot(1.2)
        # never more than half the distance between two fibres (4.5 degrees) from one picture to the next, at 60 per second:
        # otherwise it seems to turn the other way
        self.turning = QtCore.QEasingCurve(QtCore.QEasingCurve.Type.OutSine)
        self.resize(SIDE, SIDE)
        screen = QtGui.QGuiApplication.screenAt(QtGui.QCursor.pos()) or QtGui.QGuiApplication.primaryScreen()
        self.move(screen.availableGeometry().center() - self.rect().center())
        self.clock = QtCore.QElapsedTimer()
        self.timer = QtCore.QTimer(self)
        self.timer.setTimerType(QtCore.Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._next)
        self.show_at(0)

    def show_at(self, ms: float) -> None:
        """The picture at this time of the film."""
        ms = min(max(ms, 0), self.LASTS)
        if self.closing:
            ms = self.LASTS - ms
        progress = min(max((ms - FADE - SHUT) / OPENING, 0.0), 1.0)
        self.opening = self.curve.valueForProgress(progress)
        self.turned = TURN * (1 - self.turning.valueForProgress(progress))
        self.setWindowOpacity(min(1.0, ms / FADE, (self.LASTS - ms) / FADE))
        self.update()

    def play(self) -> None:
        self.show()
        self.raise_()
        self.clock.start()
        self.timer.start(16)

    def _next(self) -> None:
        self.show_at(self.clock.elapsed())  # by the clock: a slow computer shows fewer pictures, not a longer film
        if self.clock.elapsed() >= self.LASTS:
            self._end()

    def _end(self) -> None:
        if self.timer.isActive():
            self.timer.stop()
            self.hide()
            self.finished.emit()

    def mousePressEvent(self, ev) -> None:
        self._end()

    def paintEvent(self, _ev) -> None:
        p = QtGui.QPainter(self)
        p.scale(self.width() / TILE, self.height() / TILE)
        paint_logo(p, self.opening, self.turned)


def play(closing: bool = False) -> None:
    """Show the film and return when it is over."""
    iris, loop = Iris(closing), QtCore.QEventLoop()
    iris.finished.connect(loop.quit)
    iris.play()
    loop.exec()
    iris.deleteLater()
