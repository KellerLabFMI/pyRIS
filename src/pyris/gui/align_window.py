"""Aligns the cameras of a widefield recording: the image of one channel is put over that of the first one. Opened from the data viewer (engine: coregister.py).

pyRIS proposes how they fit, by the blood vessels, and says if it is not sure. The user always sees both images over each other, and can move, turn and enlarge the second
one by hand, with contrast, gamma and colours for each channel, because vessels are often hazy in one of them. "Improve" goes from there to the best place near it.

Only the pictures of this window move. The recording is not changed: what is kept is a small file beside it, and with it an ROI lies at the same place of the brain in every channel.

The images are read and compared in a thread that ends as soon as something is recorded.
"""

from __future__ import annotations

import threading

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, set_kind

from ..engine import coregister
from ..engine.coregister import SAME, after, back
from ..engine.quests import look
from ..engine.quests.own_making import mean_of_movie
from . import theme
from .image_panel import _DrawBox, view_flip
from .lut_strip import LutStrip

LOOK_MS = 60
DEGREES, LARGER, PIXELS = 0.5, 1.005, 1.0  # one click, or one press of a key
SIDE = 340  # pixels: width of the controls
TWO = ("green", "magenta")  # if both channels have the same colour
STOPPED = "Stopped, because something is recorded. Try again afterwards"


class ChannelLut(LutStrip):
    """Contrast, gamma and colours of one channel. Its picture is drawn by the window."""

    def __init__(self, words: str, color: str):
        super().__init__("int16")
        self.glw.hide()
        self.title.setText(words)
        self.title.show()
        self.auto.setToolTip("Limits that suit most images. Off: they stay where you put them")
        self.color_chosen.connect(lambda _channel, name: self.set_color(name))
        self.set_color(color)
        self.auto.setChecked(True)

    def best(self):
        return 0.0, float(look.WHITE)

    def show(self, image: np.ndarray | None = None) -> None:
        if image is not None:
            h, w = image.shape
            self.sensor_size = (w, h)
            self.show_frame(image, (0, 0, w, h), 1)
        super().show()

    def paint(self, item: pg.ImageItem) -> None:
        item.setLookupTable(self.hist.getLookupTable)
        item.setLevels(self.levels())


def transform(placed) -> QtGui.QTransform:
    p, q, x, y, mirrored = (float(v) for v in placed)
    side = -1 if mirrored else 1
    return QtGui.QTransform(side * p, side * q, -q, p, x, y)


class AlignWindow(QtWidgets.QWidget):
    aligned = QtCore.Signal(object, str)  # {channel: placed}, in pixels of the sensor; who or what has placed them

    def __init__(self, page):
        super().__init__(page, QtCore.Qt.WindowType.Window)
        self.setWindowTitle("Align channels")
        self.page, self.player, self.cfg = page, page.player, page.engine.cfg
        self._rec, self._images, self._pictures = None, {}, {}  # {channel number: mean image}, {(number, vessels): on one scale}
        self.placed: dict[int, np.ndarray] = {}  # {channel number: from pixels of the first image to those of this one}
        self._by: dict[int, str] = {}
        self._before: list = []  # (channel number, placed, by, what was done), to take back
        self._work = None
        self._grip = None  # where the picture was when the drag began
        self.pin: complex | None = None  # around this place of the first image it is turned and made larger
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
        self.glw.setAccessibleName("Both channels over each other")
        self.items = [pg.ImageItem(), pg.ImageItem()]
        for item in self.items:
            item.setCompositionMode(QtGui.QPainter.CompositionMode.CompositionMode_Plus)
            self.vb.addItem(item)
        self.mark = pg.ScatterPlotItem(symbol="+", size=22)
        self.mark.setToolTip("It is turned and made larger around this place")
        self.vb.addItem(self.mark, ignoreBounds=True)
        left.addWidget(self.glw, 1)
        self.hint = theme.label("Drag: move. Then Shift and drag: turn and enlarge around the cross. Put one crossing of vessels in place, then pull another one with Shift. "
                                "Wheel: zoom. Arrow keys: one pixel", "secondary", wrap=True)
        left.addWidget(self.hint)
        lay.addLayout(left, 1)

        side = QtWidgets.QWidget()
        side.setFixedWidth(SIDE)
        right = QtWidgets.QVBoxLayout(side)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(SIZE["gap"])
        panel = theme.Panel("Position")
        body = theme.body_layout(panel)
        self.channel = QtWidgets.QComboBox()
        self.channel.setAccessibleName("Channel that is moved")
        self.channel.setToolTip("The channel that is put over the first one")
        self.channel.currentIndexChanged.connect(lambda _i: self._channel_chosen())
        body.addWidget(self.channel)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        self.find_btn = QtWidgets.QPushButton("Align automatically")
        self.find_btn.setToolTip("Looks for the position in which the blood vessels of both channels fit, also turned and mirrored. Check it afterwards")
        self.find_btn.clicked.connect(self._find)
        self.improve_btn = QtWidgets.QPushButton("Improve")
        self.improve_btn.setToolTip("From where it is now to the best place near it. For hazy or few vessels: put it roughly in place first")
        self.improve_btn.clicked.connect(self._improve)
        row.addWidget(self.find_btn, 1)
        row.addWidget(self.improve_btn)
        body.addLayout(row)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(0)
        self.tools = {}
        for icon, name, tip, do in (("rotate-left", "Turn left", "Turn it to the left", lambda: self._turn(-DEGREES)), ("rotate-right", "Turn right", "Turn it to the right", lambda: self._turn(DEGREES)),
                                    ("minus", "Smaller", "Make it smaller", lambda: self._turn(0, 1 / LARGER)), ("plus", "Larger", "Make it larger", lambda: self._turn(0, LARGER)),
                                    ("flip-horizontal", "Mirror", "Mirror it, left to right: one camera sees the brain in a mirror", self._mirror),
                                    ("put-back", "Reset", "As recorded: pixel on pixel", lambda: self._put(SAME.copy(), "by hand"))):
            b = theme.icon_button(icon, tip, do)
            b.setAccessibleName(name)
            b.setAutoRepeat(name in ("Turn left", "Turn right", "Smaller", "Larger"))
            self.tools[name] = b
            row.addWidget(b)
        row.addStretch(1)
        self.back_btn = QtWidgets.QPushButton("Take back")
        self.back_btn.setToolTip("The last step (Backspace)")
        self.back_btn.clicked.connect(self._take_back)
        row.addWidget(self.back_btn)
        body.addLayout(row)
        self.where = theme.label("", "numbers")
        body.addWidget(self.where)
        right.addWidget(panel)
        panel = theme.Panel("View")
        body = theme.body_layout(panel)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        self.which = [QtWidgets.QRadioButton(words) for words in ("Both", "First", "Second")]
        for b, tip in zip(self.which, ("Both over each other", "Only the first channel", "Only the channel that is moved")):
            b.setToolTip(f"{tip}. Space goes to the next one")
            b.toggled.connect(lambda on: on and self._show_which())
            row.addWidget(b)
        row.addStretch(1)
        self.vessels = QtWidgets.QCheckBox("Vessels")
        self.vessels.setToolTip("Brings out hazy blood vessels: each place is compared with its surroundings. Off: the images as they are")
        self.vessels.setChecked(True)
        self.vessels.toggled.connect(lambda _on: self._draw())
        row.addWidget(self.vessels)
        body.addLayout(row)
        self.luts: list[ChannelLut] = []
        self._luts = body
        right.addWidget(panel)
        right.addStretch(1)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        self.use_btn, self.remove_btn = QtWidgets.QPushButton("Use"), QtWidgets.QPushButton("Remove")
        set_kind(self.use_btn, "primary")
        self.use_btn.setToolTip("ROIs then lie at the same place of the brain in each channel. It is saved beside the recording, which is not changed")
        self.remove_btn.setToolTip("ROIs lie at the same pixels in each channel again")
        self.use_btn.clicked.connect(self._use)
        self.remove_btn.clicked.connect(self._remove)
        row.addStretch(1)
        row.addWidget(self.remove_btn)
        row.addWidget(self.use_btn)
        right.addLayout(row)
        lay.addWidget(side)
        self.which[0].setChecked(True)
        key, ways = QtCore.Qt.Key, {"Left": -1, "Right": 1, "Up": -1j, "Down": 1j}
        for keys, do in ((key.Key_Backspace, self._take_back), (key.Key_Space, self._next_view), *((key[f"Key_{name}"], lambda way=way: self._arrow(way)) for name, way in ways.items())):
            QtGui.QShortcut(QtGui.QKeySequence(keys), self, do).setContext(QtCore.Qt.ShortcutContext.WindowShortcut)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.resize(1200, 800)

    # ------------------------------------------------------------------ the recording
    def open(self, rec) -> None:
        self.setVisible(True)
        self.raise_()
        self.activateWindow()
        if rec is not self._rec:
            self._take(rec)
        self.timer.start(LOOK_MS)

    def _take(self, rec) -> None:
        self._stop()
        self._rec, self._images, self._pictures, self._before, self.pin = rec, {}, {}, [], None
        for lut in self.luts:
            self._luts.removeWidget(lut)
            lut.hide()
            lut.deleteLater()
        self.luts = []
        self.name = rec.movies[0].suffix
        start, self.guess = rec.alignment, ""
        if not start:
            start = coregister.seen_from(self.name, *coregister.last_of(self._setup()))
            self.guess = "As this setup was aligned last. Check whether it still fits, or align it automatically" if start else ""
        self.placed, self._by = {}, {}
        for k, m in enumerate(rec.movies[1:], 1):
            self.placed[k] = SAME.copy() if m.suffix not in start else coregister.on_images(start[m.suffix], self._of(rec.movies[0]), self._of(m))
            self._by[k] = "" if m.suffix not in start or rec.alignment else "as before"
        self.channel.blockSignals(True)
        self.channel.clear()
        for m in rec.movies[1:]:
            self.channel.addItem(self.page.words_of(m.suffix))
        self.channel.setVisible(len(rec.movies) > 2)
        self.channel.blockSignals(False)
        self.vb.invertX(view_flip(self.cfg)[0])
        self.vb.invertY(not view_flip(self.cfg)[1])
        for item in self.items:
            item.clear()
        colors = [theme.channel_color(self.cfg, m.suffix) for m in rec.movies]
        for k, m in enumerate(rec.movies):
            color = TWO[min(k, 1)] if len(set(colors)) < len(colors) else colors[k]
            lut = ChannelLut(self.page.words_of(m.suffix), color)
            lut.setAccessibleName(f"Contrast of {self.page.words_of(m.suffix)}")
            lut.changed.connect(self._repaint)
            self._luts.addWidget(lut)
            self.luts.append(lut)
        self._channel_chosen()
        self._read()

    @property
    def recording(self):
        return self._rec

    def _setup(self) -> str:
        return str(self._rec.meta.get("rig") or "")

    @staticmethod
    def _of(movie) -> tuple:
        return movie.sensor_region(), movie.width

    @property
    def number(self) -> int:
        return self.channel.currentIndex() + 1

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
        work["thread"] = threading.Thread(target=run, name="align channels", daemon=True)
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
        if isinstance(error, coregister.Stopped):
            self.status.set("warning", STOPPED if self._busy() else "Stopped")
        elif error is not None:
            self.status.set("error", str(error) or type(error).__name__)
        else:
            work["then"](work["value"])
        self._enable()

    def _read(self) -> None:
        rec = self._rec

        def do(work, stop):
            work["rec"], out = rec, {}
            for k, m in enumerate(rec.movies):
                def step(done, of, k=k):
                    if stop():
                        raise coregister.Stopped("a recording has started")
                    work["share"] = (k + done / of) / len(rec.movies)
                image = mean_of_movie(m, step)
                ends = np.percentile(image, (0.5, 99.8))
                scaled = look.on_scale(image[None], np.array([[ends[0], max(ends[1], ends[0] + 1)]]))[0]
                out[k] = image, scaled, look.of_vessels(image)
            return out
        self._do("Reading the images", do, self._have_images)

    def _have_images(self, out) -> None:
        for k, (image, scaled, vessels) in out.items():
            self._images[k], self._pictures[k, False], self._pictures[k, True] = image, scaled, vessels
        self._draw()
        self.vb.autoRange(padding=0.02)
        if self._rec.alignment:
            self.status.set("ok", "Aligned. Check whether the vessels lie on each other")
        elif self.guess:
            self.status.set("idle", self.guess)
        else:
            self._find()

    def _find(self) -> None:
        if not self._images:
            self._read()
            return
        k = self.number
        first, other = self._images[0], self._images[k]

        def do(work, stop):
            return coregister.find(first, other, stop, lambda share: work.__setitem__("share", share))

        def then(found):
            if found.good:
                self._put(found.placed, "automatic", k)
                self.status.set("ok", f"Found (likeness of the vessels {found.likeness:.2f}). Check whether they lie on each other")
            else:
                self.status.set("warning", "pyRIS is not sure where it fits, so nothing was moved. Put it roughly in place by hand, then press Improve")
        self._do("Comparing the blood vessels", do, then)

    def _improve(self) -> None:
        k = self.number
        if k not in self._images:
            return
        first, other, start = self._images[0], self._images[k], self.placed[k]

        def then(found):
            if found.clear:
                self._put(found.placed, "by hand, improved", k)
                self.status.set("ok" if found.good else "warning", f"Improved (likeness of the vessels {found.likeness:.2f}). " +
                                ("Check whether they lie on each other" if found.good else "They agree only a little: look closely, or take it back"))
            else:
                self.status.set("warning", "No better place was found near it, so nothing was moved")
        self._do("Looking for the best place near it", lambda work, stop: coregister.improve(first, other, start, stop), then)

    # ------------------------------------------------------------------ by hand
    def _put(self, placed, by: str, k: int | None = None, again: str = "") -> None:
        """again: what is done many times in a row is taken back as one."""
        k = k or self.number
        if not (again and self._before and self._before[-1][0] == k and self._before[-1][3] == again):
            self._before.append((k, self.placed[k], self._by[k], again))
        self.placed[k], self._by[k] = np.asarray(placed, float), by
        self._place()
        self._enable()

    def _take_back(self) -> None:
        if self._before and self._work is None:
            k, self.placed[k], self._by[k], _ = self._before.pop()
            self.channel.setCurrentIndex(k - 1)
            self._place()
            self._enable()

    def _by_move(self, move, again: str = "") -> None:
        """move: of the picture on the screen, five numbers in pixels of the first image."""
        if self._images and self._work is None:
            self._put(back(after(back(self.placed[self.number]), move)), "by hand", again=again)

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
            self._grip = back(self.placed[self.number]), bool(QtWidgets.QApplication.keyboardModifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier)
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
            self._put(back(lies), "by hand")
        else:
            self.items[1].setTransform(transform(lies))

    # ------------------------------------------------------------------ what is seen
    def _channel_chosen(self) -> None:
        if self._rec is None:
            return
        for k, lut in enumerate(self.luts):
            lut.setVisible(k in (0, self.number))
        self._draw()
        self._enable()

    def _draw(self) -> None:
        fine = self.vessels.isChecked()
        if (0, fine) in self._pictures:
            if self.pin is None:
                h, w = self._images[0].shape
                self.pin = complex(w / 2, h / 2)
            for item, k in zip(self.items, (0, self.number)):
                self.luts[k].show(self._pictures[k, fine])
                item.setImage(self._pictures[k, fine], autoLevels=False)
            self._repaint()
        self._place()

    def _repaint(self) -> None:
        for item, k in zip(self.items, (0, self.number)):
            if item.image is not None and k < len(self.luts):
                self.luts[k].paint(item)

    def _place(self) -> None:
        if not self.placed:
            return
        lies = back(self.placed[self.number])
        self.items[1].setTransform(transform(lies))
        self.mark.setPen(pg.mkPen(theme.current().accent, width=2))
        self.mark.setData([] if self.pin is None else [self.pin.real], [] if self.pin is None else [self.pin.imag])
        angle, by = np.degrees(np.arctan2(lies[1], lies[0])), np.hypot(*lies[:2])
        middle = complex(coregister.moved(self.pin or 0, self.placed[self.number])) - (self.pin or 0)
        self.where.setText(f"{angle:+.1f}°, {100 * by:.1f} %" + (", mirrored" if lies[4] else f", {-middle.real:+.0f}, {-middle.imag:+.0f} px"))

    def _show_which(self) -> None:
        both, first, second = (b.isChecked() for b in self.which)
        self.items[0].setVisible(both or first)
        self.items[1].setVisible(both or second)

    def _next_view(self) -> None:
        at = next(k for k, b in enumerate(self.which) if b.isChecked())
        self.which[(at + 1) % len(self.which)].setChecked(True)

    def _enable(self) -> None:
        ready = self._work is None and bool(self._images)
        self.find_btn.setEnabled(self._work is None and self._rec is not None)
        for b in (self.improve_btn, self.use_btn, self.channel, *self.tools.values()):
            b.setEnabled(ready)
        self.back_btn.setEnabled(ready and bool(self._before))
        self.remove_btn.setEnabled(self._work is None and self._rec is not None and bool(self._rec.alignment))

    # ------------------------------------------------------------------ in use
    def _use(self) -> None:
        first = self._rec.movies[0]
        channels = {m.suffix: after(after(back(coregister.of_pixels(*self._of(first))), self.placed[k]), coregister.of_pixels(*self._of(m)))
                    for k, m in enumerate(self._rec.movies[1:], 1)}
        by = ", ".join(dict.fromkeys(words for words in self._by.values() if words)) or "by hand"
        self.aligned.emit(channels, by)
        self._enable()

    def _remove(self) -> None:
        self.aligned.emit({}, "")
        self._enable()

    def said(self, kind: str, words: str) -> None:
        self.status.set(kind, words)

    def closeEvent(self, ev) -> None:
        self._stop()
        self.timer.stop()
        super().closeEvent(ev)
