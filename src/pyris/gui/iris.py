"""The pyRIS logo as an iris that opens when the program starts, and closes when it ends.

It works as the iris of a camera, and its blades are the lines of the logo. Each line is straight and stiff and turns about a pin;
the pins are fixed on a ring. Closed, all lines point to the middle and meet there; to open they swing aside, all by the same angle.
What they have outside the pins is the recorded trace. The ring turns meanwhile: counter-clockwise to open, clockwise to close, as
a lid or a valve. Nothing changes its length or shape. Open it is the logo. Closing is the same film backwards.
"""

from __future__ import annotations

import math
import sys
from contextlib import contextmanager
from functools import cache

from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import COLOR

# The logo (docs/logo/pyris-icon.svg), in units of its 256 x 256 tile
TILE, CORNER = 256, 54
LINES, WIDTH = 40, 7
PINS = 50  # radius of the ring with the pins, and length of each line from its pin inwards: so it just reaches the middle
REACH = 58  # length of the longest line from its pin outwards
POINT = 10  # length of the point at the inner end
SLANT = 44  # degrees between each line and the direction to the middle, in the logo
FIRST = -66  # degrees, clockwise from the right: the pin of the first line, in the logo
EDGE = 0.6  # dark line around each line, by which one sees that they lie over each other
TRANSIENTS = ((0.02, 1), (0.27, 0.62), (0.42, 0.95), (0.68, 0.75), (0.84, 0.45))  # of the trace around the pupil: place, height

TURN = 45  # degrees that the ring turns
SIDE = 320  # px on the screen
PICTURE = 16  # ms from one picture to the next
FADE, SHUT, OPENING, OPEN = 120, 100, 700, 300  # ms: comes up closed, stays so, opens, stays open, goes


@cache
def lines() -> list[tuple[float, float, bool]]:
    """(place of the pin on the ring in degrees, length from the pin outwards, bright) of each line, in the logo."""
    out = []
    for i in range(LINES):
        height = min(1.05, 0.2 + sum(a * math.exp(-((i / LINES - t) % 1) / 0.075) for t, a in TRANSIENTS))
        out.append((FIRST + 360 * i / LINES, REACH * height / 1.05, height > 0.62))
    return out


@cache
def _line(outwards: float) -> QtGui.QPainterPath:
    """A line that lies along x with its pin at 0: pointed at the inner end, so that all of them can meet in the middle."""
    path, half = QtGui.QPainterPath(QtCore.QPointF(-PINS, 0)), WIDTH / 2
    path.lineTo(POINT - PINS, -half)
    path.lineTo(outwards, -half)
    path.arcTo(QtCore.QRectF(outwards - half, -half, WIDTH, WIDTH), 90, -180)
    path.lineTo(POINT - PINS, half)
    path.closeSubpath()
    return path


def paint_logo(p: QtGui.QPainter, opening: float) -> None:
    """The logo on its tile, in units of the tile. opening: 0 closed, 1 the logo."""
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    p.setPen(QtCore.Qt.PenStyle.NoPen)
    p.setBrush(QtGui.QColor(COLOR["window"]))
    p.drawRoundedRect(QtCore.QRectF(0, 0, TILE, TILE), CORNER, CORNER)
    p.translate(TILE / 2, TILE / 2)
    slant, turned = SLANT * opening, TURN * (1 - opening)
    p.setPen(QtGui.QPen(QtGui.QColor(COLOR["window"]), EDGE))
    brushes = [QtGui.QBrush(QtGui.QColor(COLOR[role])) for role in ("accent_pressed", "accent")]
    placed = []
    for pin, outwards, bright in lines():
        path = QtGui.QTransform().rotate(pin + turned).translate(PINS, 0).rotate(-slant).map(_line(outwards))
        placed.append((pin + turned - slant / 2, path, path.boundingRect().adjusted(-1, -1, 1, 1), brushes[bright]))
    # Each line lies over the one before it, all the way round. No order of painting does that, so each quarter is painted by itself,
    # beginning with the lines on the opposite side.
    for quarter in range(4):
        middle = 90 * quarter + 45
        part = QtCore.QRectF(0 if quarter in (0, 3) else -TILE, 0 if quarter < 2 else -TILE, TILE, TILE)
        p.setClipRect(part)
        for _, path, where, brush in sorted(placed, key=lambda line: (line[0] - middle + 180) % 360):
            if where.intersects(part):
                p.setBrush(brush)
                p.drawPath(path)


def record(opening: float) -> QtGui.QPicture:
    """The painting of paint_logo, to be repeated by Qt in one go. Each call to Qt gives other threads a turn: with the hundreds of calls
    of paint_logo the film would jerk while modules are loaded, and the loading take three times as long."""
    picture = QtGui.QPicture()
    p = QtGui.QPainter(picture)
    paint_logo(p, opening)
    p.end()
    return picture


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
        self.waiting = False  # stay open, do not end
        self.held = 0  # ms by which the end of the film was put off
        # From one picture to the next, at 60 per second, never more than half the distance between two lines (4.5 degrees):
        # otherwise it seems to turn the other way.
        self.curve = QtCore.QEasingCurve(QtCore.QEasingCurve.Type.InOutSine)
        times = [*range(0, OPENING, PICTURE), OPENING]
        self.pictures = [record(self.curve.valueForProgress(t / OPENING)) for t in times]
        self.shown = 0  # which of the times of the film, one for each PICTURE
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
        self.opening, self.picture = self.curve.valueForProgress(progress), round(progress * (len(self.pictures) - 1))
        self.setWindowOpacity(min(1.0, ms / FADE, (self.LASTS - ms) / FADE))
        self.update()

    def play(self) -> None:
        self.show()
        self.raise_()
        self.clock.start()
        self.timer.start(PICTURE)

    def at(self) -> int:
        """Place in the film, by the clock: a slow computer shows fewer pictures, not a longer film."""
        return self.clock.elapsed() - self.held

    def hold(self) -> None:
        """It has been open until now for another reason; from here it goes on, beginning with what is left of standing still."""
        self.held += max(0, self.at() - (self.LASTS - FADE))

    def _next(self) -> None:
        at = self.at()
        if abs(at / PICTURE - self.shown - 1) < 1:
            self.shown += 1  # a timer that is a little early or late neither repeats a picture nor leaves one out
        else:
            self.shown = round(at / PICTURE)
        self.show_at(min(self.shown * PICTURE, self.LASTS - FADE if self.waiting else self.LASTS))
        if at >= self.LASTS and not self.waiting:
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
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.drawPicture(0, 0, self.pictures[self.picture])


@contextmanager
def _smooth():
    """Another thread that is busy in Python gives way after 0.5 ms instead of 5 ms. On Windows it otherwise costs about five pictures in
    a row now and then."""
    usual = sys.getswitchinterval()
    sys.setswitchinterval(0.0005)
    try:
        yield
    finally:
        sys.setswitchinterval(usual)


def play(closing: bool = False, load=None, prepare=lambda: None) -> None:
    """Show the film and return when it is over.

    load() is called as soon as the logo is there, and gives a function: the logo stays open until that gives True. Then prepare() is called, which may take a moment: the logo stands still. If the
    film was ended by a click, both are still waited for."""
    iris, loop = Iris(closing), QtCore.QEventLoop()
    iris.waiting = load is not None
    iris.play()
    if load:
        iris.repaint()
        ready = load()
        look = QtCore.QTimer()
        look.timeout.connect(lambda: ready() and (iris.opening >= 1 or iris.isHidden()) and loop.quit())
        look.start(5)
        with _smooth():
            loop.exec()
        look.stop()
        iris.repaint()
        prepare()
        iris.hold()
        iris.waiting = False
    if not iris.isHidden():
        iris.finished.connect(loop.quit)
        with _smooth():
            loop.exec()
    iris.deleteLater()
