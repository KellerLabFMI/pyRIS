"""The pyRIS logo as an iris that opens when the program starts, and closes when it ends.

It works as the iris of a camera. Behind the inner ends of the fibres is a ring of stiff curved blades, each on a pin and each
lying over the next. Closed, they meet in the middle; to open they swing out until they are behind the fibres. The ring with
the pins and the fibres turns with them: counter-clockwise to open, clockwise to close, as a lid or a valve.
Nothing changes its length or shape. Fully open it is exactly the logo. Closing is the same film backwards.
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

BLADES = 10
PINS = 47  # radius on which the blades have their pins
SWING = 2 * math.asin(PUPIL / 2 / PINS)  # angle that a blade turns about its pin: closed, its edge goes through the middle
BEHIND = 44  # the blades are seen up to this radius, from there on they are behind the fibres
EDGE = 1.6  # dark line along each blade and around each fibre

TURN = 90  # degrees, from closed to open
SIDE = 320  # px on the screen
FADE, SHUT, OPENING, OPEN = 120, 100, 700, 300  # ms: comes up closed, stays so, opens, stays open, goes


def _trace() -> list[float]:
    at = [i / FIBRES for i in range(FIBRES)]
    return [min(1.05, 0.2 + sum(a * math.exp(-((x - t) % 1) / 0.075) for t, a in TRANSIENTS)) for x in at]


def fibres() -> list[tuple[float, float, bool]]:
    """(angle in degrees, radius of the outer end, bright) of each fibre; the inner ends are on the edge of the open pupil."""
    return [(360 * i / FIBRES - 90, PUPIL + (TIP - PUPIL) * v / 1.05, v > 0.62) for i, v in enumerate(_trace())]


def blades(opening: float) -> list[list]:
    """The outline of the opening, then the edges of the blades as far as they are seen, as points around the middle. The edge
    of a blade is a part of a circle as large as the open pupil: around the middle when the iris is open, and it swings about the
    pin as it closes."""
    swing, step = SWING * (1 - opening), 2 * math.pi / BLADES
    x, y = PINS * (1 - math.cos(swing)), -PINS * math.sin(swing)  # middle of the circle, for a pin at the right
    away, towards = math.hypot(x, y), math.atan2(y, x)

    def arc(start, end):
        """Along the edge, clockwise, between two points given as (radius, angle)."""
        a, b = (math.atan2(r * math.sin(t) - y, r * math.cos(t) - x) for r, t in (start, end))
        turn = (b - a) % (2 * math.pi)
        return [(x + PUPIL * math.cos(a + turn * i / 16), y + PUPIL * math.sin(a + turn * i / 16)) for i in range(17)]

    def all_round(points):
        return [[(px * math.cos(k * step) - py * math.sin(k * step), px * math.sin(k * step) + py * math.cos(k * step))
                 for px, py in points] for k in range(BLADES)]
    # where the edge meets that of the blade on either side: the corners of the opening
    corner = max(0.0, math.sqrt(PUPIL ** 2 - (away * math.sin(step / 2)) ** 2) - away * math.cos(step / 2))
    before, after = (corner, towards + math.pi - step / 2), (corner, towards + math.pi + step / 2)
    outline = [point for part in all_round(arc(before, after)) for point in part] if corner > 0.01 else []
    if away <= BEHIND - PUPIL:
        return [outline]
    ring = (BEHIND, towards + math.acos((BEHIND ** 2 + away ** 2 - PUPIL ** 2) / (2 * BEHIND * away)))
    return [outline, *all_round(arc(ring, after))]


def paint_logo(p: QtGui.QPainter, opening: float) -> None:
    """The logo on its tile, in units of the tile. opening: 0 closed, 1 the logo."""
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    p.setPen(QtCore.Qt.PenStyle.NoPen)
    p.setBrush(QtGui.QColor(COLOR["window"]))
    p.drawRoundedRect(QtCore.QRectF(0, 0, TILE, TILE), CORNER, CORNER)
    p.translate(TILE / 2, TILE / 2)
    p.rotate(TURN * (1 - opening))
    # at the very end the dark lines and what is seen of the blades between the fibres fade away: the logo has neither
    shut = min(1.0, 8 * (1 - opening))
    if shut:
        outline, *edges = (QtGui.QPolygonF([QtCore.QPointF(*at) for at in points]) for points in blades(opening))
        shape = QtGui.QPainterPath()  # odd-even: the opening stays free
        shape.addEllipse(QtCore.QPointF(0, 0), BEHIND, BEHIND)
        shape.addPolygon(outline)
        p.setOpacity(shut)
        p.fillPath(shape, QtGui.QColor(COLOR["accent_pressed"]))
        p.setOpacity(1.0)
        p.setPen(QtGui.QPen(QtGui.QColor(COLOR["window"]), EDGE * shut))
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        for edge in edges:
            p.drawPolyline(edge)
    half = WIDTH / 2
    for only_line in (True, False) if shut else (False,):  # all lines first: they part the fibres from the blades, not from each other
        for angle, tip, bright in fibres():
            colour = QtGui.QColor(COLOR["accent" if bright else "accent_pressed"])
            p.save()
            p.rotate(angle)
            p.setPen(QtGui.QPen(QtGui.QColor(COLOR["window"]), 2 * EDGE * shut) if only_line else QtCore.Qt.PenStyle.NoPen)
            p.setBrush(QtCore.Qt.BrushStyle.NoBrush if only_line else colour)
            p.drawRoundedRect(QtCore.QRectF(PUPIL - half, -half, tip - PUPIL + WIDTH, WIDTH), half, half)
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
        self.closing, self.opening = closing, 0.0
        # From one picture to the next, at 60 per second, never more than half the distance between two fibres (4.5 degrees):
        # otherwise it seems to turn the other way.
        self.curve = QtCore.QEasingCurve(QtCore.QEasingCurve.Type.InOutSine)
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
        paint_logo(p, self.opening)


def play(closing: bool = False) -> None:
    """Show the film and return when it is over."""
    iris, loop = Iris(closing), QtCore.QEventLoop()
    iris.finished.connect(loop.quit)
    iris.play()
    loop.exec()
    iris.deleteLater()
