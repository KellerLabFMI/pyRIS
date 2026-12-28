"""What the windows have in common in which something is laid over an image of the brain by hand (align_window.py: another channel; place_window.py: a template of ROIs).

A drag moves it. Shift and a drag turn it and make it larger around the cross, which is where it was let go last: so one place is put right first, then a second one.
Work that takes a moment is done in a thread, which ends as soon as something is recorded.
"""

from __future__ import annotations

import threading

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE

from ..engine.coregister import Stopped, after
from ..engine.quests import look
from . import theme
from .image_panel import _DrawBox, view_flip
from .lut_strip import LutStrip

LOOK_MS = 60
DEGREES, LARGER, PIXELS = 0.5, 1.005, 1.0  # one click, or one press of a key
SIDE = 340  # pixels: width of the controls
STOPPED = "Stopped, because something is recorded. Try again afterwards"


class Light(LutStrip):
    """Contrast, gamma and colours of one image, which is drawn by the window."""

    def __init__(self, words: str = "", kind: str = "int16", white: float = look.WHITE):
        self.white = float(white)
        super().__init__(kind)
        self.glw.hide()
        self.title.setText(words)
        self.title.setVisible(bool(words))
        self.auto.setToolTip("Limits that suit most images. Off: they stay where you put them")
        self.color_chosen.connect(lambda _channel, name: self.set_color(name))
        self.auto.setChecked(True)

    def best(self):
        return 0.0, self.white

    def take(self, image: np.ndarray) -> None:
        """What the histogram is made from."""
        h, w = image.shape
        self.sensor_size = w, h
        self.show_frame(image, (0, 0, w, h), 1)

    def paint(self, item: pg.ImageItem) -> None:
        item.setLookupTable(self.hist.getLookupTable)
        item.setLevels(self.levels())


def transform(placed) -> QtGui.QTransform:
    p, q, x, y, mirrored = (float(v) for v in placed)
    side = -1 if mirrored else 1
    return QtGui.QTransform(side * p, side * q, -q, p, x, y)


class LayWindow(QtWidgets.QWidget):
    """How it lies are five numbers (engine/coregister.py), in pixels of the image, counted from the corner of the first one. A window has _lies(), _lay(), _preview(),
    _take_back(), _read(), _enable() and the mean images (_images)."""

    def __init__(self, page, title: str, seen: str, hint: str):
        super().__init__(page, QtCore.Qt.WindowType.Window)
        self.setWindowTitle(title)
        self.page, self.player, self.cfg = page, page.player, page.engine.cfg
        self._rec, self._images = None, {}
        self._work = None
        self._grip = None  # where it was when the drag began
        self.pin: complex | None = None  # around this place of the image it is turned and made larger
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(*[SIZE["padding"]] * 4)
        lay.setSpacing(SIZE["padding"])
        left = QtWidgets.QVBoxLayout()
        left.setSpacing(SIZE["gap"])
        self.status, self.working = theme.Status(), theme.Working()
        self.working.stopped.connect(self._stop)
        left.addLayout(self.working.beside(self.status))
        self.glw, self.vb = pg.GraphicsLayoutWidget(), _DrawBox()
        self.glw.ci.layout.setContentsMargins(0, 0, 0, 0)
        self.glw.addItem(self.vb)
        self.vb.invertY(True)
        self.vb.setAspectLocked(True)
        self.vb.setMenuEnabled(False)
        self.vb.on_drag = self._drag
        self.glw.setAccessibleName(seen)
        self.mark = pg.ScatterPlotItem(symbol="+", size=22)
        self.mark.setToolTip("It is turned and made larger around this place")
        self.mark.setZValue(10)
        self.vb.addItem(self.mark, ignoreBounds=True)
        left.addWidget(self.glw, 1)
        self.hint = theme.label(hint, "secondary", wrap=True)
        left.addWidget(self.hint)
        lay.addLayout(left, 1)
        side = QtWidgets.QWidget()
        side.setFixedWidth(SIDE)
        self.side = QtWidgets.QVBoxLayout(side)
        self.side.setContentsMargins(0, 0, 0, 0)
        self.side.setSpacing(SIZE["gap"])
        lay.addWidget(side)
        key, ways = QtCore.Qt.Key, {"Left": -1, "Right": 1, "Up": -1j, "Down": 1j}
        for keys, do in ((key.Key_Backspace, lambda: self._take_back()), *((key[f"Key_{name}"], lambda way=way: self._arrow(way)) for name, way in ways.items())):
            QtGui.QShortcut(QtGui.QKeySequence(keys), self, do).setContext(QtCore.Qt.ShortcutContext.WindowShortcut)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.resize(1200, 800)

    def _hand_tools(self, body, mirror: str, reset: str, do_reset) -> None:
        """The row with the buttons, and the line that says how it lies."""
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(0)
        self.tools = {}
        for icon, name, tip, do in (("rotate-left", "Turn left", "Turn it to the left", lambda: self._turn(-DEGREES)), ("rotate-right", "Turn right", "Turn it to the right", lambda: self._turn(DEGREES)),
                                    ("minus", "Smaller", "Make it smaller", lambda: self._turn(0, 1 / LARGER)), ("plus", "Larger", "Make it larger", lambda: self._turn(0, LARGER)),
                                    ("flip-horizontal", "Mirror", mirror, self._mirror), ("put-back", "Reset", reset, do_reset)):
            b = theme.icon_button(icon, tip, do)
            b.setAccessibleName(name)
            b.setAutoRepeat(name in ("Turn left", "Turn right", "Smaller", "Larger"))
            self.tools[name] = b
            row.addWidget(b)
        row.addStretch(1)
        body.addLayout(row)
        self.where = theme.label("", "numbers")
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        row.addWidget(self.where, 1)
        self.back_btn = QtWidgets.QPushButton("Take back")
        self.back_btn.setToolTip("The last step (Backspace)")
        self.back_btn.clicked.connect(lambda: self._take_back())
        row.addWidget(self.back_btn)
        body.addLayout(row)

    def open(self, rec) -> None:
        self.setVisible(True)
        self.raise_()
        self.activateWindow()
        if rec is not self._rec:
            self._take(rec)
        self.timer.start(LOOK_MS)

    @property
    def recording(self):
        return self._rec

    def _setup(self) -> str:
        return str(self._rec.meta.get("rig") or "")

    def _look_as_page(self) -> None:
        """Up is where it is up in the data viewer."""
        self.vb.invertX(view_flip(self.cfg)[0])
        self.vb.invertY(not view_flip(self.cfg)[1])

    def _put_mark(self) -> None:
        self.mark.setPen(pg.mkPen(theme.current().accent, width=2))
        self.mark.setData([] if self.pin is None else [self.pin.real], [] if self.pin is None else [self.pin.imag])

    # ------------------------------------------------------------------ work in a thread
    def _busy(self) -> bool:
        return self.player.busy() or self.player.gentle()

    def _do(self, words: str, do, then) -> None:
        if self._work is not None:
            return
        if self._busy():
            self.status.set("warning", STOPPED)
            return
        work = self._work = {"then": then, "share": 0.0, "stop": False}

        def stop():
            return work["stop"] or self._busy()

        def run():
            try:
                work["value"] = do(work, stop)
            except Exception as error:
                work["error"] = error
        work["thread"] = threading.Thread(target=run, name="lay over an image", daemon=True)
        work["thread"].start()
        self.status.set("busy", words)
        self.working.set(0.0)
        self._enable()

    def _stop(self) -> None:
        if self._work is not None:
            self._work["stop"] = True

    def _tick(self) -> None:
        work = self._work
        if work is None:
            return
        self.working.set(work["share"])
        if work["thread"].is_alive():
            return
        self._work = None
        self.working.set(None)
        if work.get("rec", self._rec) is not self._rec:  # another recording was opened meanwhile
            self._read()
            return
        error = work.get("error")
        if isinstance(error, Stopped):
            self.status.set("warning", STOPPED if self._busy() else "Stopped")
        elif error is not None:
            self.status.set("error", str(error) or type(error).__name__)
        else:
            work["then"](work["value"])
        self._enable()

    # ------------------------------------------------------------------ by hand
    def _by_move(self, move, again: str = "") -> None:
        """move: of the picture on the screen, five numbers in pixels of the first image."""
        if self._images and self._work is None:
            self._lay(after(self._lies(), move), again)

    def _around(self, factor: complex) -> np.ndarray:
        shift = self.pin - factor * self.pin
        return np.array([factor.real, factor.imag, shift.real, shift.imag, 0.0])

    def _turn(self, degrees: float, by: float = 1.0) -> None:
        if self.pin is not None:
            self._by_move(self._around(complex(by * np.exp(1j * np.radians(degrees)))), "turn" if degrees else "size")

    def _mirror(self) -> None:
        if self.pin is not None:
            self._by_move(np.array([1.0, 0.0, 2 * self.pin.real, 0.0, 1.0]))

    def _arrow(self, way: complex) -> None:
        flip = view_flip(self.cfg)
        way = complex(-way.real if flip[0] else way.real, -way.imag if flip[1] else way.imag) * PIXELS
        self._by_move(np.array([1.0, 0.0, way.real, way.imag, 0.0]), "arrow")

    def _drag(self, start, now, ended: bool) -> None:
        if not self._images or self._work is not None:
            self._grip = None
            return
        if self._grip is None:
            self._grip = self._lies(), bool(QtWidgets.QApplication.keyboardModifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier)
        a, b = complex(start.x(), start.y()), complex(now.x(), now.y())
        lies, turns = self._grip
        if turns and abs(a - self.pin) > 1e-6:
            move = self._around((b - self.pin) / (a - self.pin) if abs(b - self.pin) > 1e-6 else 1 + 0j)
        else:
            move = np.array([1.0, 0.0, (b - a).real, (b - a).imag, 0.0])
        lies = after(lies, move)
        if ended:
            self._grip = None
            if not turns:
                self.pin = b
            self._lay(lies)
        else:
            self._preview(lies)

    def said(self, kind: str, words: str) -> None:
        self.status.set(kind, words)

    def closeEvent(self, ev) -> None:
        self._stop()
        self.timer.stop()
        super().closeEvent(ev)
