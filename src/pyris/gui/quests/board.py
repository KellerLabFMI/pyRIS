"""The pictures of a question with its marks, and what is clicked in them.

Everything stands in three columns of the same width. Above three pictures of the same size; below them a smaller one that shows what is around, the question
(`ask`), and under the picture on the right the trace and the contrast and colours of all pictures (`lut`), exactly as wide as that picture. While a mark is
asked about, the three are close-ups of it, always in the middle:

  spines      from above, along its dendrite and across it (engine/twophoton/sideviews.py), over two columns, and one depth, which the wheel changes. The place is
              marked in all of them. Or in 3D, to turn with the mouse (`round.py`). Older questions have no such views: the depth before, that of the mark, the one after
  cells       mean; these three pictures in one, or the maximum projection of the time series, as one chooses in the line below it (`Middle`); activity
  templates   only two, as below, with all ROIs of the template on them. A drag moves it, a drag at one of its corners turns it and makes it larger, and so does the wheel
  body parts  only two, as wide as the three: the image of the camera, and a close-up

Is one missing? Then the three show the whole image with all marks. How bright they are drawn at first: engine/quests/look.py.

With `tools`, an outline or the place of a spine can be put right: a click, a drag and the wheel say how, and `Play` does it.
"""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, set_kind

from ...engine.quests import look, template
from ...engine.quests import play as p
from ...engine.quests.files import NO, UNSURE, YES
from ...engine.twophoton import sideviews
from ...engine.twophoton.render import Z_DRAWN
from .. import theme
from ..behaviour.marks import mark_of, words_of
from ..image_panel import _DrawBox
from ..lut_strip import LutStrip
from .keyboard import KeyboardPicture

WORDS = 22  # pixels: the line below a picture
LOW = 0.75  # height of what is below the pictures, in heights of a picture
ASK = 310  # pixels: so wide are the buttons of the question
TRACE = 0.4  # its largest height, in widths of a column
CLOSE_UM = 8.0  # width of the close-up of a spine
CLOSE_PX = 60  # the same if the size of a pixel is not known
ALONG = 45, 110  # pixels of the views from above and along the dendrite, to each side of the place
SPAN = 2.0  # the brightest value in 3D, in units of what is white at first: so far the contrast can be turned down
Z_BAR = 20  # µm: the bar along z in the view along the dendrite
CLOSE, WIDER = 2.6, 3.4  # width of the close-up of a cell, in widths of its outline; with the tools, so that there is room to draw
GRIP = 14  # pixels of the screen around a corner of a template at which it can be turned
LARGER, DEGREES = 1.02, 1.0  # a template, with each step of the wheel; the same with Shift
NOTCH = 120  # one step of the wheel. Some mice and touch pads tell many small parts of one
KINDS = {"mean": "Mean", "max": "Maximum projection of the time series", "activity": "Activity"}
Rect = QtCore.QRectF


class Contrast(LutStrip):
    """The strip with the histogram and the colours. Its own image is lent to the middle picture."""

    def __init__(self):
        self.own: dict[str, float] = {}  # {game: gamma that the person chose}
        super().__init__("int16")
        self.full_btn.setToolTip("Darker: the brightest places are not plain white either")
        self.auto.setToolTip("Each picture is so bright that what is asked about can be seen. Off: the limits stay where you put them")
        self.game = ""
        self.curve.changed.connect(lambda gamma: self.own.update({self.game: gamma}))
        self.auto.clicked.connect(lambda on: on and self.own.pop(self.game, None))
        self.color_chosen.connect(lambda _channel, name: self.set_color(name))

    def offer(self, game: str, gamma: float) -> None:
        """A gamma for this picture, unless the person has chosen one in this game."""
        self.game = game
        self.set_gamma(self.own.get(game, gamma))

    def best(self):
        return 0.0, look.WHITE


class _Scale(QtWidgets.QWidget):
    """At the right end of the line below a picture, so that it covers nothing of it: a line as long as some µm are in the picture."""

    LENGTHS, MOST = (1, 2, 5, 10, 20, 50, 100, 200, 500), 110  # µm; pixels of the screen, and not more than a third of the picture

    def __init__(self):
        super().__init__()
        self.words, self.long = "", 0
        self.setFixedHeight(WORDS)

    def set(self, px_per_um: float) -> None:
        """Pixels of the screen for one µm. 0: not known."""
        most = min(self.MOST, self.parentWidget().width() / 3)
        um = max((v for v in self.LENGTHS if v * px_per_um <= most), default=0) if px_per_um > 0 else 0
        self.words, self.long = f"{um} µm" if um else "", round(um * px_per_um)
        self.setFixedWidth(self.fontMetrics().horizontalAdvance(self.words) + SIZE["gap"] + self.long if um else 0)
        self.update()

    def paintEvent(self, _ev) -> None:
        painter = QtGui.QPainter(self)
        painter.setPen(pg.mkPen(theme.current().text2, width=2))
        y = self.height() // 2
        painter.drawLine(self.width() - self.long, y, self.width(), y)
        painter.drawText(self.rect(), QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter, self.words)


class Middle(QtWidgets.QWidget):
    """cells: what the picture in the middle shows. In the line below it, so that the pictures lose no room and one sees at once what it does."""

    changed = QtCore.Signal()
    WORDS = ("Mean, maximum and activity:", "All three:")

    def __init__(self):
        super().__init__()
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(SIZE["gap"], 0, 0, 0)
        row.setSpacing(SIZE["padding"])
        self.choices = {"sum": QtWidgets.QRadioButton("Together"), "max": QtWidgets.QRadioButton("Only maximum")}
        self.choices["sum"].setToolTip("Mean, maximum projection and activity in one picture, each compared with its surroundings, so that dim and "
                                       "silent cells are seen too (3: the other one)")
        self.choices["max"].setToolTip("The maximum projection of the time series: the brightest moment of each pixel, as it is (3: the other one)")
        self.kind = "sum"
        for kind, b in self.choices.items():
            b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)  # Space and the arrow keys stay with the page
            b.setChecked(kind == self.kind)
            b.toggled.connect(lambda on, kind=kind: on and self._choose(kind))
            row.addWidget(b)

    def _choose(self, kind: str) -> None:
        self.kind = kind
        self.changed.emit()

    def words(self, width: int) -> str:
        """What stands before the choices, in a line that is so wide: the longest that fits."""
        room = width - self.sizeHint().width()
        return next((words for words in self.WORDS if self.fontMetrics().horizontalAdvance(words) < room), "")

    def turn(self) -> None:
        self.choices["max" if self.kind == "sum" else "sum"].setChecked(True)


class Switches(QtWidgets.QWidget):
    """spines: what the views from the side are made of."""

    changed = QtCore.Signal()
    to_headset = QtCore.Signal(bool)

    def __init__(self):
        super().__init__()
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        self.three, self.solid = QtWidgets.QRadioButton("Three views"), QtWidgets.QRadioButton("3D")
        self.three.setChecked(True)
        self.three.setToolTip("The image from above and from two sides")
        self.solid.setToolTip("What is around the mark, to turn with the mouse (3)")
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(0)
        self.vr = QtWidgets.QRadioButton("VR")
        self.vr.setToolTip("In a VR headset (Meta Quest 3): all marks of a dendrite at once, to answer, move and add spines with your hands")
        self.vr.toggled.connect(self.to_headset)
        for b in (self.three, self.solid, self.vr):
            b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            row.addWidget(b)
            row.addSpacerItem(QtWidgets.QSpacerItem(2 * SIZE["gap"], 0, QtWidgets.QSizePolicy.Policy.Maximum))  # less in a small window
        row.addStretch(1)
        lay.addLayout(row)
        self.solid.toggled.connect(self._other_view)
        self.short_z = QtWidgets.QCheckBox("Control the z-spread")
        self.short_z.setToolTip(f"Only for viewing: z is drawn at {100 * Z_DRAWN:.3g}\u00a0% of its length. The data really have a larger spread in z, from the blur of the "
                                "microscope, and are not changed")
        self.sharp, self.flat = QtWidgets.QCheckBox("Deconvolved"), QtWidgets.QCheckBox("Background removed")
        self.sharp.setToolTip("What the microscope has blurred is put back, as well as the noise allows")
        self.flat.setToolTip("What lies between the bright structures of a depth is taken away, so that the dendrite and its spines stay bright on a dark ground")
        for b in (self.sharp, self.flat, self.short_z):
            b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)  # Space and the arrow keys stay with the page
            b.setChecked(True)
            b.toggled.connect(lambda _on: self.changed.emit())
            lay.addWidget(b)
        lay.addStretch(1)
        self.short_z.hide()

    def _other_view(self, solid: bool) -> None:
        self.short_z.setVisible(solid)  # the views from the side always have it short
        self.changed.emit()

    def turn(self) -> None:
        """The other one of the two that are on the screen."""
        (self.three if self.solid.isChecked() else self.solid).setChecked(True)

    def offer(self, views, made: str) -> None:
        there = "deconvolved" in views.images
        self.sharp.setEnabled(there)
        self.sharp.setToolTip(f"What the microscope has blurred is put back, as well as the noise allows. {made}" if there else f"Not possible here. {made}")

    @property
    def name(self) -> str:
        return "deconvolved" if self.sharp.isChecked() and self.sharp.isEnabled() else "averaged"


class View(QtWidgets.QWidget):
    """One picture and the words below it. It shows what it is told: the mouse clicks in it, and does not zoom."""

    clicked = QtCore.Signal(float, float)  # x, y in pixels of the image, the first one from 0 to 1
    moved = QtCore.Signal(float, float)  # the same, of the mouse
    drawn = QtCore.Signal(object)  # corners of a polygon
    turned = QtCore.Signal(int)  # the wheel: 1 down, -1 up

    def __init__(self, contrast: Contrast | None = None):
        """contrast: the one whose own image this is."""
        super().__init__()
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.contrast = contrast
        if contrast is not None:
            contrast.put_image(lay)
            self.glw, self.vb, self.img = contrast.glw, contrast.vb, contrast.img
        else:
            self.glw, self.vb, self.img = pg.GraphicsLayoutWidget(), _DrawBox(), pg.ImageItem()
            self.glw.addItem(self.vb)
            self.vb.addItem(self.img)
            self.vb.invertY(True)
            self.vb.scene().sigMouseMoved.connect(self.vb.mouse_moved)
            lay.addWidget(self.glw, 1)
        self.glw.setBackground(None)  # beside the image, at its edge: as the window, not black
        self.vb.setMouseEnabled(False, False)
        self.vb.setMenuEnabled(False)
        self.glw.ci.layout.setContentsMargins(0, 0, 0, 0)
        self.glw.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        self.glw.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)  # the arrow keys are for the answers
        self.glw.viewport().installEventFilter(self)
        self.below = QtWidgets.QHBoxLayout()
        self.words, self.scale, self.um_per_px = theme.ElidedLabel(), _Scale(), 0.0
        self.words.setFixedHeight(WORDS)
        self.below.addWidget(self.words, 1)
        self.below.addWidget(self.scale)
        lay.addLayout(self.below)
        self.picture = -1  # which of the question it shows
        self.shape, self.rect, self._image = (1, 1), Rect(0, 0, 1, 1), None
        self._angle = 0  # of the wheel, since the last whole step
        self.vb.scene().sigMouseClicked.connect(self._on_click)
        self.vb.scene().sigMouseMoved.connect(lambda at: self._tell(self.moved, at))
        self.vb.polygon_drawn.connect(self.drawn)
        self.vb.sigResized.connect(lambda *_: self._fit())

    def show_image(self, image: np.ndarray, words: str, picture: int, rect: Rect | None = None, aspect: float = 1.0, important: bool = False) -> None:
        """rect: the part of it that is seen; None: all."""
        h, w = self.shape = image.shape
        self.picture = picture
        self.vb.aspect = aspect
        self.vb.setAspectLocked(True, aspect)
        if self.contrast is not None:
            self.contrast.sensor_size = (w, h)
            self.contrast.show_frame(image, (0, 0, w, h), 1)
        else:
            self.img.setImage(image, autoLevels=False)
            self.img.setRect(0, 0, w, h)
        set_kind(self.words, "" if important else "secondary")
        self.words.setText(words)
        self.look_at(rect)

    def look_at(self, rect: Rect | None) -> None:
        self.rect = Rect(0, 0, *self.shape[::-1]) if rect is None else rect
        self._fit()

    def _fit(self) -> None:
        self.vb.setRange(self.rect, padding=0)
        self.scale.set(1 / (self.um_per_px * max(self.vb.viewPixelSize()[0], 1e-9)) if self.um_per_px > 0 and self.picture >= 0 else 0.0)

    def show_nothing(self, words: str) -> None:
        self.img.clear()
        self.picture = -1
        set_kind(self.words, "secondary")
        self.words.setText(words)
        self._fit()

    def _tell(self, signal, scene_pos) -> None:
        at = self.vb.mapSceneToView(scene_pos)
        if self.picture >= 0 and 0 <= at.x() < self.shape[1] and 0 <= at.y() < self.shape[0]:
            signal.emit(at.x(), at.y())

    def _on_click(self, ev) -> None:
        if ev.button() == QtCore.Qt.MouseButton.LeftButton and self.vb.shape_to_draw is None and not ev.double():  # that one ends a drawing
            self._tell(self.clicked, ev.scenePos())

    def eventFilter(self, _viewport, ev) -> bool:
        if ev.type() == QtCore.QEvent.Type.Wheel:
            self._angle += ev.angleDelta().y()
            steps = int(self._angle / NOTCH)  # towards 0
            self._angle -= steps * NOTCH
            for _ in range(abs(steps)):
                self.turned.emit(-1 if steps > 0 else 1)
            return True
        return False


def edges_of(mask: np.ndarray, dashed: bool = False) -> np.ndarray:
    """[piece, both ends, (x, y)] of the edge of a mask, along the edges of its pixels."""
    ys, xs = np.nonzero(mask)
    if not len(ys):
        return np.zeros((0, 2, 2))
    y0, x0 = ys.min(), xs.min()
    m = np.pad(mask[y0:ys.max() + 1, x0:xs.max() + 1], 1)
    lines = []
    j, i = np.nonzero(m[1:] != m[:-1])  # between line j and j + 1: a horizontal piece
    lines.append(np.stack([i, j + 1, i + 1, j + 1], 1))
    j, i = np.nonzero(m[:, 1:] != m[:, :-1])
    lines.append(np.stack([i + 1, j, i + 1, j + 1], 1))
    pieces = np.concatenate(lines).reshape(-1, 2, 2) + (x0 - 1, y0 - 1)
    if dashed:  # twelve parts of the way around its middle
        x, y = (pieces.mean(1) - pieces.mean((0, 1))).T
        pieces = pieces[np.floor(np.arctan2(y, x) * 12 / np.pi) % 2 == 0]
    return pieces


class Board(QtWidgets.QWidget):
    clicked = QtCore.Signal(int, float, float)  # picture, line, pixel, all as in the question
    drawn = QtCore.Signal(object, int)  # mask [line, pixel], picture
    dragged = QtCore.Signal(int, int, int)  # lines and pixels by which a mark was moved, and its number
    resized = QtCore.Signal(int)  # by the wheel: 1 larger, -1 smaller
    laid = QtCore.Signal(object, str)  # where the template lies now (template.py), and what is taken back as one

    def __init__(self, ask: QtWidgets.QWidget, trace: QtWidgets.QWidget):
        super().__init__()
        self.play: p.Play | None = None
        self.rois: template.Template | None = None  # place: what is placed
        self._path: tuple = ()  # its outlines: (template, QPainterPath)
        self._now: np.ndarray | None = None  # where the mouse holds it
        self._grip: tuple = ()  # where it was when the drag began, and whether it is turned
        self.hidden = False  # the marks
        self.tools = False  # marks can be put right
        self._held: int | None = None  # number of the mark that the mouse holds; -1: it began where none is
        self._off = (0, 0)  # lines and pixels by which it was dragged so far
        self.lut, self.ask, self.trace = Contrast(), ask, trace
        self.keyboard, self.with_keyboard = KeyboardPicture(), False  # above the contrast, if somebody wants it and there is room
        self.keys_btn = theme.icon_button("keyboard", "What each key does. Click again to hide it", self._show_keys)
        self.keys_btn.setCheckable(True)
        self.left, self.middle, self.right, self.around = self.views = View(), View(self.lut), View(), View()
        for w in (*self.views, self.lut, ask, trace, self.keyboard, self.keys_btn):
            w.setParent(self)
        for v in self.views:
            v.clicked.connect(lambda x, y, v=v: self._clicked(v, x, y))
            v.moved.connect(lambda x, y, v=v: self._mouse(v, x, y))
            v.drawn.connect(lambda corners, v=v: self._polygon(v, corners))
            v.turned.connect(self._turned)
        self.lut.changed.connect(self._recolor)
        self.which = Middle()
        self.which.changed.connect(self.show_marks)
        self.middle.below.insertWidget(1, self.which)
        self.vessels = QtWidgets.QCheckBox("Vessels")
        self.vessels.setToolTip("Brings out hazy blood vessels: each place is compared with its surroundings. Only the picture changes (W)")
        self.vessels.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)  # Space and the arrow keys stay with the page
        self.middle.below.insertWidget(2, self.vessels)
        self.vessels.toggled.connect(self.show_marks)
        self.vessels.hide()
        self.switches = Switches()
        self.switches.setParent(self)
        self.switches.changed.connect(self.show_marks)
        self.switches.hide()
        self.round = None  # RoundView, once somebody wants to see it in 3D
        self.model = None  # ModelView, beside it: the same as solid shapes
        self.model_words, self.round_words = theme.label("", "secondary"), theme.label("", "secondary")
        for label in (self.model_words, self.round_words):
            label.setParent(self)
            label.hide()
        self.turn: sideviews.Turn | None = None  # of the views from the side; None: they are not shown
        self._three = None  # these views, on one scale
        self._kind = None  # what the pictures of the depths are made of, while one looks for a spine that is missing
        self._items: list = []
        self.ask_width = ASK
        self.apart = 2 * SIZE["padding"]  # pixels between two pictures
        self._images = self._seen = None  # of this question, on one scale; for which mark
        self._laid = None  # for what the pictures are arranged: whether there are switches, and views from the side
        self._depth = 0  # spines: the one in the middle

    # ------------------------------------------------------------------ places
    def room_for(self, width: int, height: int) -> int:
        """Side of a large picture, so that all has room."""
        rest = height - 2 * WORDS - self.apart
        return max(80, min((width - 2 * self.apart) // 3, int(rest / (1 + LOW)), rest - self.need()))

    def width_for(self, side: int) -> int:
        return 3 * side + 2 * self.apart

    def need(self) -> int:
        """Height of the question, with what is in it now, and at least what the trace or the keyboard and the contrast beside it
        need: also while the keyboard is hidden, so that the pictures stay as they are when it comes."""
        self.ask.layout().activate()  # Qt does it later, and gives the height of the question before until then
        keys = self._beside()[1] >= self.lut.minimumSizeHint().width()
        return max(self.ask.sizeHint().height(), (self.keyboard.least_height() if keys else self.trace.minimumHeight()) + self.apart + self.lut.sizeHint().height())

    def _beside(self) -> tuple[int, int]:
        """How far the question reaches over its column on each side, and the width that is left to its right."""
        column = (self.width() - 2 * self.apart) // 3
        more = max(0, self.ask_width - column + 1) // 2  # in a small window: beside the small picture there is room, and the contrast gives some
        return more, column - max(0, more - self.apart)

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self.lay_out()
        if self.turn is not None and self._held is None and self._half(self.play.q.views) != self.turn.half:
            self.show_marks()
            self.lay_out()

    @property
    def _in_two(self) -> bool:
        """The whole image and a close-up of it, instead of three pictures and what is around: there is only one image."""
        return self.play is not None and (self.play.pose or self.play.q.own)

    def lay_out(self) -> None:
        w, h, apart = self.width(), self.height(), self.apart
        column = (w - 2 * apart) // 3
        rest, need = h - 2 * WORDS - apart, self.need()
        if self._in_two:
            q = self.play.q
            wide = (w - apart) // 2
            high = max(60, min(int(wide * q.image.shape[1] / (q.image.shape[2] * q.aspect)), h - WORDS - apart - need))
            self.middle.setGeometry(0, 0, wide, high + WORDS)
            self.right.setGeometry(w - wide, 0, wide, high + WORDS)
        else:
            high = min(column, max(80, min(int(rest / (1 + LOW)), rest - need)))  # squares, or wider in a low window
            for k, v in enumerate((self.left, self.middle, self.right)):
                v.setGeometry(k * (column + apart), 0, column, high + WORDS)
            if self.turn is not None:
                self._lay_out_views(2 * column + apart, high + WORDS)
        top = high + WORDS + apart
        low = max(need, min(column, h - top - WORDS, round(LOW * high)))
        small = min(column, low, column - max(0, ASK - column + 1) // 2)  # beside the question, whichever it is
        (self.switches if self.switches.isVisibleTo(self) else self.around).setGeometry(0, top, small, small + WORDS)
        more, right = self._beside()
        lut = self.lut.sizeHint().height()
        x = w - right
        beside = small + apart
        alone = self.ask_width > ASK and (column + apart - more < beside or right < self.lut.minimumSizeHint().width())  # a narrow window
        self.lut.setVisible(not alone)  # the contrast stays as it is
        self.ask.setGeometry(*(beside, top, w - beside, low) if alone else (column + apart - more, top, column + 2 * more, low))
        self.lut.setGeometry(x, top + low - lut, right, lut)
        button = self.keys_btn.sizeHint()  # in the corner that the picture of the keyboard leaves free
        self.keys_btn.setGeometry(w - button.width(), top + low - lut - apart - button.height(), button.width(), button.height())
        self.trace.setGeometry(x, top, right - button.width(), min(low - lut - apart, round(TRACE * column)))
        size = self.keyboard.size_in(right, low - lut - apart) if self.lut.isVisibleTo(self) else None
        self.keys_btn.setVisible(size is not None)
        self.keyboard.setVisible(size is not None and self.with_keyboard)
        self.show_trace()
        if size is not None:
            self.keyboard.setGeometry(QtCore.QRect(QtCore.QPoint(x + (right - size.width()) // 2, top + low - lut - apart - size.height()), size))
        if self.which.isVisible():
            self.middle.words.setText(self.which.words(column))

    def _show_keys(self) -> None:
        self.show_keyboard(self.keys_btn.isChecked())

    def show_keyboard(self, on: bool) -> None:
        self.with_keyboard = on
        self.keys_btn.setChecked(on)
        self.lay_out()

    def show_trace(self) -> None:
        """cells: the keyboard takes its place while it is there."""
        play = self.play
        self.trace.setVisible(play is not None and play.stage == p.MARK and 0 <= play.at < len(play.q.traces) and self.keyboard.isHidden())

    def _lay_out_views(self, width: int, height: int) -> None:
        """From above, below it along the dendrite, beside it across: all with the same scale."""
        gap, (high, wide), deep = self.apart // 2, self._three[0].shape, len(self._three[1])
        px = min((width - gap) / (wide + deep), (height - 2 * WORDS - gap) / (high + deep))
        x = max(0, round((width - gap - px * (wide + deep)) / 2))
        wide, high, deep = (max(1, round(px * n)) for n in (wide, high, deep))
        self.middle.setGeometry(x, 0, wide, high + WORDS)
        self.left.setGeometry(x + wide + gap, 0, deep, high + WORDS)
        self.around.setGeometry(x, high + WORDS + gap, wide, deep + WORDS)
        if self.round is not None:
            each = (width - self.apart) // 2
            for k, (view, words) in enumerate(((self.model, self.model_words), (self.round, self.round_words))):
                view.setGeometry(k * (each + self.apart), 0, each, height - WORDS)
                words.setGeometry(k * (each + self.apart), height - WORDS, each, WORDS)

    # ------------------------------------------------------------------ the pictures
    def set_play(self, play: p.Play | None, rois: template.Template | None = None) -> None:
        """rois: the template of a quest in which one is placed."""
        self.stop_drawing()
        self.play, self.rois, self._now, self._grip = play, rois, None, ()
        self._take_drags()
        if play is None:
            self._clear()
            return
        q = play.q
        self._images = self._seen = self._kind = self._laid = None
        self._depth = len(q.image) // 2
        self.turn = None
        self.lay_out()
        self.show_marks()

    def _put_on_scale(self) -> None:
        play, q = self.play, self.play.q
        fine = play.place and self.vessels.isChecked()
        now = fine if play.pose or play.one else (play.stage, play.at)
        views = q.look_from_the_side() if q.game == "spines" else None
        new = self._images is None or now != self._seen
        if new:
            self._depth = len(q.image) // 2  # all depths with marks are seen then
            if play.stage == p.MARK and q.game == "spines":
                self._depth = int(np.clip(round(play.place_of(play.at)[0]), 0, len(q.image) - 1))
            self._seen = now
        if views is not None and play.stage == p.MISSING:
            self._look_for_missing(views, new)
        elif views is not None:
            self._look_from_the_side(views)
        elif new and fine:
            self._images = np.stack([look.of_vessels(picture) for picture in q.image])
            self.lut.offer(f"{q.game} vessels", 1.0)
        elif new:
            ends, gamma = look.limits(play)
            self._images = look.on_scale(q.image, ends)
            self.lut.offer(q.game, gamma)
        if views is None:
            self.turn = None
        now = views is not None, self.turn is not None
        if now != self._laid:
            self._laid = now
            self.switches.setVisible(views is not None)
            self.lay_out()

    def _look_for_missing(self, views, new: bool) -> None:
        """The whole image in three pictures, or what is around the spine that was clicked last in 3D, with one picture of a depth beside it to click in."""
        q, kind = self.play.q, (self.switches.name, self.switches.flat.isChecked())
        self.switches.offer(views, q.sides_made)
        if new or self._kind != kind:
            self._kind, step = kind, (self._step_um(), *q.um)
            depths = views.depths(*kind, q.image.shape, step, q.sides_from)
            self._images = look.on_scale(depths, look.depth_limits(depths))
            self.lut.offer(q.game, look.LOOK_FOR)
        self.turn = None
        if self.switches.solid.isChecked():
            self.turn = views.turn(self._in_um(*self._middle()), self._half(views))
            self._three = views.three(self.turn, *kind)
            self._three = [self._three.above, self._three.along, self._three.across]
            self._ends = tuple(float(v) for v in look.side_limits(self._three[0], kind[1], q.image, 1)[0][0])

    def _number(self) -> int:
        """Of the mark that is seen in 3D: the one that is asked about, or that was clicked last. -1: none yet."""
        return self.play.at if self.play.stage == p.MARK else self.play.corrected

    def _middle(self) -> tuple:
        """Depth, line and pixel that are in the middle of the 3D view."""
        play, number = self.play, self._number()
        if play.stage == p.MISSING:
            return play.place_of(number) if number >= 0 else tuple((n - 1) / 2 for n in play.q.image.shape)
        return tuple(play.q.places[number])

    def _half(self, views) -> tuple:
        """Pixels of the views to each side of the place: so many along the dendrite that they are as wide as the two columns."""
        (_, to_side), deep = sideviews.HALF, round(sideviews.deep(views.deep_um) + 0.5)
        width, height = self.right.x() - self.apart - self.apart // 2, self.right.height() - 2 * WORDS - self.apart // 2
        along = width * (2 * to_side + 1 + deep) / max(1, height) - deep
        return int(np.clip(along / 2, *ALONG)), to_side

    def _look_from_the_side(self, views) -> None:
        q, (d, y, x) = self.play.q, self.play.q.places[self.play.at]  # as it was proposed: the pictures stay where they are while somebody puts it right
        self.switches.offer(views, q.sides_made)
        flat, self.turn = self.switches.flat.isChecked(), views.turn(self._in_um(d, y, x), self._half(views))
        three = views.three(self.turn, self.switches.name, flat)
        close = self._close()
        lines, pixels = (slice(max(0, int(a)), max(1, int(np.ceil(b)))) for a, b in ((close.top(), close.bottom()), (close.left(), close.right())))
        ends, own = look.side_limits(three.above, flat, q.image[max(0, round(d) - 1):round(d) + 2, lines, pixels], len(q.image))
        self._ends = tuple(float(v) for v in ends[0])
        self._three = [look.on_scale(a[None], ends)[0] for a in (three.above, three.along, three.across)]
        self._images = look.on_scale(q.image, own)
        self.lut.offer(q.game, 1.0)

    def _show_round(self) -> None:
        """In 3D, in place of the views from the side."""
        play, on = self.play, self.in_3d
        if on and self.round is None:
            from .round import ModelView, RoundView, together
            self.model, self.round = ModelView(), RoundView(self.lut)
            for view, words in ((self.model, self.model_words), (self.round, self.round_words)):
                view.setParent(self)
                view.failed.connect(lambda why, words=words: words.setText(f"This cannot be shown in 3D: {why}"))
            self.model.found.connect(lambda n: self.model_words.setText("Reconstruction" if n > 0 else "Following the dendrites ..." if n < 0 else "Reconstruction: no dendrite was found here"))
            together(self.model, self.round)
            self.lay_out()
        at_end = self.switches.isVisibleTo(self) and play.stage == p.MISSING  # the switches are where the picture of all depths was: it is one of the three above
        for v in (self.left, self.middle, self.around):
            v.setVisible(not on and (v is self.middle or not self._in_two) and not (at_end and v is self.around))
        for w in (self.model, self.model_words, self.round, self.round_words):
            if w is not None:
                w.setVisible(on)
        if on:
            q, s = play.q, self.switches
            views, name, flat, short = q.views, s.name, s.flat.isChecked(), s.short_z.isChecked()
            number, (black, white) = self._number(), self._ends
            at = self._in_um(*self._middle())
            self.model.plain = self.round.plain = self.hidden or number < 0
            self.model.chosen = number + 1
            self.round_words.setText("Hologram")
            mark, now = (q.name, number), self._in_um(*(self._place_now(number) if number >= 0 else self._middle()))
            ones = [k for k in play.numbers if k == number or k >= len(play.said) or play.said[k] != NO]
            shapes = [(k + 1, play.outline_of(k), (self._step_um(), *q.um), q.sides_from) for k in ones]
            self.model.show_place((mark, short, tuple((k, hash(play.outline_of(k).tobytes()) if play.is_changed(k) else 0) for k in ones)), (views, at, short, shapes), self.turn.angle, now)
            self.round.show_place((mark, name, flat, short), (lambda: views.scene(at, name, flat, short, (black, black + SPAN * (white - black))),), self.turn.angle, now)

    @property
    def in_3d(self) -> bool:
        return self.turn is not None and self.switches.solid.isChecked()

    def turn_view(self) -> None:
        """spines: between the views from the side and 3D. cells: the other picture in the middle."""
        if self.switches.isVisibleTo(self):
            self.switches.turn()
        elif self.which.isVisible():
            self.which.turn()

    def close_3d(self) -> None:
        if self.round is not None:
            self.model.close_painter()
            self.round.close_painter()

    def _in_um(self, d: float, y: float, x: float) -> tuple:
        """z, y, x of a place of the question, from the corner of what is around it."""
        q = self.play.q
        return tuple((v + 0.5) * n + first for v, n, first in zip((d, y, x), (self._step_um(), *q.um), q.sides_from))

    def _step_um(self) -> float:
        """Between two depths of the question."""
        z = self.play.q.z_um
        return float(np.ptp(z)) / max(1, len(z) - 1)

    def _recolor(self) -> None:
        for v in self.views:
            if v.contrast is None:
                v.img.setLookupTable(self.lut.hist.getLookupTable)
                v.img.setLevels(self.lut.levels())

    def turn_depth(self, by: int) -> None:
        """spines: another depth, while something is looked for that is missing, or beside the views from the side."""
        if self.play is not None and self.play.q.game == "spines" and (self.play.stage != p.MARK or self.turn is not None):
            self._depth = min(max(self._depth + by, 0), len(self._images) - 1)
            self.show_marks()

    def _turned(self, by: int) -> None:
        if self.play is not None and self.play.place:
            if self.play.placed and self._now is None:
                turn = bool(QtWidgets.QApplication.keyboardModifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier)
                self.laid.emit(template.turned(self.play.placed, by * DEGREES) if turn else template.turned(self.play.placed, 0, LARGER ** -by), "turn" if turn else "size")
        elif self.tools and self.play is not None and self.play.q.like == "cells":
            self.resized.emit(-by)
        else:
            self.turn_depth(by)

    def _asked_places(self) -> np.ndarray:
        """Body parts: [line, pixel] of what is asked about. Empty: it has no place yet."""
        play = self.play
        if play.stage not in (p.MARK, p.CLICK) or play.stage == p.CLICK and not play.pupil:
            return np.zeros((0, 2))
        at = play.q.places[list(play.asked)][:, 1:]
        if play.edge:
            at = np.vstack([at, np.array(play.edge, float)])
        return at[np.isfinite(at).all(1)]

    def _close(self) -> Rect | None:
        """What the close-ups show. None: all."""
        play, q = self.play, self.play.q
        h, w = q.image.shape[1:]
        if q.game == "spines":
            y, x = q.places[play.at, 1:] + 0.5
            wide = CLOSE_UM / q.um[1] if min(q.um) > 0 else CLOSE_PX
        elif play.one:
            return None
        elif q.like == "cells":
            ys, xs = np.nonzero(q.marks == play.at + 1)  # as it was proposed: the picture stays where it is while somebody puts it right
            if not len(ys):
                return None
            y, x = (ys.min() + ys.max() + 1) / 2, (xs.min() + xs.max() + 1) / 2
            wide = (WIDER if self.tools else CLOSE) * max(np.ptp(xs) + 1, (np.ptp(ys) + 1) / q.aspect, 6)
        else:
            at = self._asked_places() + 0.5
            if not len(at):
                return None
            (y0, x0), (y1, x1) = at.min(0), at.max(0)
            y, x, wide = (y0 + y1) / 2, (x0 + x1) / 2, max(2.2 * (x1 - x0), 2.2 * (y1 - y0) * w / h, 0.25 * w)
            return Rect(x - wide / 2, y - wide * h / w / 2, wide, wide * h / w)
        high = wide * q.aspect  # a square on the screen
        return Rect(x - wide / 2, y - high / 2, wide, high)

    def _lay_pictures(self) -> None:
        play, q, images = self.play, self.play.q, self._images
        asked = play.stage == p.MARK
        close = self._close() if asked or play.pose else None
        choice = q.like == "cells" and not q.own and set(self.which.choices) <= set(q.kinds)  # older questions have the maximum only
        self.which.setVisible(choice)
        self.vessels.setVisible(play.place)
        self.middle.scale.setVisible(not choice)  # the pictures beside it have the same
        for v in self.views:
            v.um_per_px = q.um[1] if min(q.um) > 0 else 0.0
        if q.game == "spines" and not asked and self.switches.isVisibleTo(self):
            self.right.show_image(images[self._depth], f"Depth {self._depth + 1} of {len(images)}. Wheel: the others", self._depth, None, q.aspect)
            if self.turn is None:
                self.left.show_image(images.max(0), "All depths in one", len(images), None, q.aspect)
                self.middle.show_image(images[self._depth], f"Depth {self._depth + 1} of {len(images)}. Wheel: the others", self._depth, None, q.aspect, True)
                if self._depth + 1 < len(images):
                    self.right.show_image(images[self._depth + 1], f"Depth {self._depth + 2} of {len(images)}", self._depth + 1, None, q.aspect)
                else:
                    self.right.show_nothing("No depth after it")
        elif self.turn is not None:
            of = int(np.clip(round(play.place_of(play.at)[0]), 0, len(images) - 1))
            above, along, across = self._three
            self.middle.um_per_px = sideviews.GRID
            self.middle.show_image(above, "From above, all depths", of, important=True)
            self.around.show_image(along, f"Along the dendrite, z at {100 * Z_DRAWN:.3g}\u00a0% of its length", -1)
            self.left.show_image(across, "Across", -1)
            by = self._depth - of
            words = "This depth. Wheel: the others" if not by else f"{abs(by)} depth{'s' * (abs(by) > 1)} {'after' if by > 0 else 'before'}"
            self.right.show_image(images[self._depth], words, self._depth, close, q.aspect)
        elif q.game == "spines":
            if asked:  # it is always in the middle, also after somebody has put it right
                self._depth = int(np.clip(round(play.place_of(play.at)[0]), 0, len(images) - 1))
            for v, by, words in ((self.left, -1, "One depth before"), (self.middle, 0, "This depth"), (self.right, 1, "One depth after")):
                d = self._depth + by
                if 0 <= d < len(images):
                    v.show_image(images[d], words if asked else f"Depth {d + 1} of {len(images)}", d, close, q.aspect, by == 0)
                else:
                    v.show_nothing("No depth before it" if by < 0 else "No depth after it")
            if asked:
                self.around.show_image(images[self._depth], "Around it, this depth", self._depth, None, q.aspect)
            else:
                self.around.show_image(images.max(0), "All depths in one", len(images), None, q.aspect)
        elif q.like == "cells" and not q.own:
            best = self.which.kind if choice else "max"
            named = {**KINDS, best: self.which.words(self.middle.width())} if choice else KINDS
            for v, kind in ((self.left, "mean"), (self.middle, best), (self.right, "activity")):
                if kind in q.kinds:
                    k = q.kinds.index(kind)
                    v.show_image(images[k], named[kind], k, close, q.aspect, kind == best)
                else:
                    v.show_nothing(f"{named[kind]}: not known")
            k = q.kinds.index(best) if best in q.kinds else 0
            self.around.show_image(images[k], "Around it" if asked else "Under the mouse", k, None, q.aspect)
        else:
            self.middle.show_image(images[0], "Image" if q.own else "Image of the camera", 0, None, q.aspect, True)
            self.right.show_image(images[0], "Close-up" if close else "Under the mouse", 0, close, q.aspect)

    def _mouse(self, view: View, x: float, y: float) -> None:
        """Where a click is wanted, one picture shows larger what is under the mouse."""
        play = self.play
        if play is None:
            return
        q = play.q
        glass = self.around if q.like == "cells" and not q.own and play.stage == p.MISSING else \
            self.right if play.one or q.own and play.stage == p.MISSING or play.pose and play.stage == p.CLICK and not len(self._asked_places()) else None
        if glass is None or glass is view:
            return
        h, w = q.image.shape[1:]
        wide = (0.3 if q.like == "cells" else 0.2) * w
        high = wide * q.aspect if q.like == "cells" else wide * h / w
        if glass.picture != view.picture:
            glass.show_image(self._images[view.picture], glass.words.text(), view.picture, None, q.aspect)
        glass.look_at(Rect(x - wide / 2, y - high / 2, wide, high))

    # ------------------------------------------------------------------ the marks
    def _clear(self) -> None:
        for view, item in self._items:
            view.vb.removeItem(item)
        self._items = []

    def _add(self, view: View, item) -> None:
        item.setZValue(10)
        view.vb.addItem(item, ignoreBounds=True)
        self._items.append((view, item))

    def hide_marks(self, on: bool) -> None:
        self.hidden = on
        self.show_marks()

    def set_tools(self, on: bool) -> None:
        self.tools = on
        self.stop_drawing()
        self._take_drags()
        self.show_marks()

    def _take_drags(self) -> None:
        on = self.tools or self.play is not None and self.play.place
        for v in self.views:
            v.vb.on_drag = (lambda start, now, ended, v=v: self._drag(v, start, now, ended)) if on else None

    def show_marks(self) -> None:
        play = self.play
        if play is None or play.stage == p.DONE:
            return
        self._held, self._off = None, (0, 0)
        self._put_on_scale()
        self._lay_pictures()
        self._show_round()
        for v in self.views:
            v.glw.setCursor(QtCore.Qt.CursorShape.SizeAllCursor if play.place else QtCore.Qt.CursorShape.CrossCursor if play.pose or not play.one and play.stage != p.MARK or self.tools else QtCore.Qt.CursorShape.ArrowCursor)
        self._mark()

    def _mark(self) -> None:
        self._clear()
        play = self.play
        if self._in_two:
            if play.stage == p.MARK and not play.pose and not play.one:
                self._frame(self.middle, self.right.rect)
        elif play.stage == p.MARK and self.turn is None:
            self._frame(self.around, self.middle.rect)
        if self.turn is not None and play.stage == p.MARK:
            self._z_bar()
        if not self.hidden:
            {"spines": self._mark_spines, "cells": self._mark_cells, "pose": self._mark_parts, "choice": lambda: None, "place": self._mark_template}[play.q.like]()

    def _color(self, number: int) -> str:
        """How it was answered; or that it is the one that can be put right now."""
        if self._is_held(number):
            return theme.current().accent
        said = YES if self.play.is_one(number) else self.play.said[number]
        return theme.COLOR[{YES: "ok", NO: "idle", UNSURE: "warning"}.get(said, "text_secondary")]

    def _is_held(self, number: int) -> bool:
        return self.tools and number == (self.play.corrected if self._held is None else self._held)

    def _place_now(self, number: int) -> tuple:
        """Where a mark is, or where it would be if the mouse let go of it."""
        d, y, x = self.play.place_of(number)
        off = self._off if number == self._held else (0, 0)
        return d, y + off[0], x + off[1]

    def _outline_now(self, number: int) -> np.ndarray:
        mask = self.play.outline_of(number)
        return p.shifted(mask, *self._off) if number == self._held and any(self._off) else mask

    def _frame(self, view: View, rect: Rect) -> None:
        item = QtWidgets.QGraphicsRectItem(rect)
        item.setPen(pg.mkPen(theme.current().accent, width=1))
        self._add(view, item)

    def _z_bar(self) -> None:
        """In the view along the dendrite, at the right: real µm in z."""
        h, w = self.around.shape
        long, x = Z_BAR * Z_DRAWN / sideviews.GRID, w - 3.0
        color = theme.current().text
        self._line(self.around, np.array([x, x]), (h + np.array([-long, long])) / 2, color, 2.0)
        words = pg.TextItem(f"{Z_BAR} µm in z", color=color, anchor=(1, 0.5), fill=self._veil())
        words.setPos(x - 1, h / 2)
        self._add(self.around, words)

    def _ticks(self, view: View, x: float, y: float, color: str, width: float, inner: float, outer: float, aspect: float = 0.0) -> None:
        """Four short lines that point at a place and leave it free. inner, outer: their ends, in pixels of the image."""
        k = aspect or self.play.q.aspect  # as long up and down as to the sides
        a = np.array([[-outer, 0], [-inner, 0], [inner, 0], [outer, 0], [0, -outer * k], [0, -inner * k], [0, inner * k], [0, outer * k]], float)
        self._line(view, x + a[:, 0], y + a[:, 1], color, width, "pairs")

    def _line(self, view: View, x, y, color: str, width: float, connect: str = "all") -> None:
        """With a dark edge, so that it is seen on bright images too."""
        item = pg.PlotDataItem(x, y, connect=connect, pen=pg.mkPen(color, width=width))
        item.setShadowPen(pg.mkPen(theme.current().window, width=width + 2))
        self._add(view, item)

    def _mark_spines(self) -> None:
        play = self.play
        if play.stage == p.MARK:
            d, y, x = self._place_now(play.at)
            wide = self.right.rect.width()
            if self.turn is not None:
                z_um, *at = self._in_um(d, y, x)
                (along, side), deep = self.turn.there(*at), sideviews.deep(z_um)
                for v, x_, y_ in ((self.middle, along, side), (self.around, along, deep), (self.left, deep, side)):
                    self._ticks(v, x_ + 0.5, y_ + 0.5, theme.current().accent, 2.0, 0.9 / sideviews.GRID, 1.6 / sideviews.GRID, 1.0)
            for v in (self.left, self.middle, self.right) if self.turn is None else (self.right,):
                if v.picture >= 0:
                    self._ticks(v, x + 0.5, y + 0.5, theme.current().accent, 2.0, 0.09 * wide, 0.15 * wide)
            if self.tools:
                for v in self.views if self.turn is None else (self.middle, self.right):
                    self._outline_spine(v, play.at, theme.current().accent, 1.5)
            return
        for number in play.numbers:
            (d, y, x), color, width = self._place_now(number), self._color(number), 2.0 if self._is_held(number) else 1.5
            outlined = play.is_one(number) and (self.tools or number >= len(play.said))
            for v in self.views:
                if outlined:
                    self._outline_spine(v, number, color, width)
                elif v.picture in (round(d), len(self._images)):
                    self._ticks(v, x + 0.5, y + 0.5, color, width, 4.0, 7.0)

    def _outline_spine(self, view: View, number: int, color: str, width: float) -> None:
        """In a picture of one depth: its outline there. In one of all depths: around all of it."""
        mask = self._outline_now(number)
        from_above = self.turn is not None and view is self.middle
        mask = mask.any(0) if from_above or view.picture == len(mask) else mask[view.picture] if 0 <= view.picture < len(mask) else None
        if mask is None or not mask.any():
            return
        edges = np.reshape(edges_of(mask), (-1, 2))
        if from_above:
            edges = np.stack(self.turn.there(*self._in_um(0, edges[:, 1] - 0.5, edges[:, 0] - 0.5)[1:]), 1) + 0.5
        self._add(view, pg.PlotDataItem(*edges.T, connect="pairs", pen=pg.mkPen(color, width=width)))

    def _mark_cells(self) -> None:
        play, q = self.play, self.play.q
        asked, lines = play.stage == p.MARK, {}  # {(colour, width): [edges]}: many outlines drawn as one are quick to draw

        def draw(edges, color, width):
            lines.setdefault((color, width), []).append(edges)
        if not asked:
            for k in np.unique(q.marks[q.marks > len(q.places)]):  # nobody was asked about these
                draw(edges_of(q.marks == k, dashed=True), theme.current().accent, 1.5)
        for number in play.numbers:
            if not asked or number == play.at:
                draw(edges_of(self._outline_now(number)), theme.current().accent if asked else self._color(number), 2.0 if asked or self._is_held(number) else 1.5)
            elif self.tools and play.is_one(number):  # it cannot go there: another cell is there
                draw(edges_of(play.outline_of(number)), self._color(number), 1.0)
        for v in self.views[:3] if asked else self.views:
            for (color, width), edges in lines.items():
                self._add(v, pg.PlotDataItem(*np.concatenate(edges).reshape(-1, 2).T, connect="pairs", pen=pg.mkPen(color, width=width)))

    def _mark_parts(self) -> None:
        play, q = self.play, self.play.q
        if len(self._asked_places()):
            self._frame(self.middle, self.right.rect)
        for number, ask in enumerate(play.asks):
            now = play.stage in (p.MARK, p.CLICK) and ask[0] == play.at
            symbol, color = mark_of(number)
            color = theme.current().accent if now else color
            if len(ask) > 1:
                self._mark_edge(ask, now, color)
                continue
            if now and play.stage == p.CLICK:
                continue  # it is not where it was proposed
            y, x = q.places[ask[0], 1:] if now else play.places[ask[0]]
            if not np.isfinite([y, x]).all():
                continue
            if now:
                for v in (self.middle, self.right):
                    wide = v.rect.width()
                    self._ticks(v, x + 0.5, y + 0.5, color, 2.0, 0.03 * wide, 0.06 * wide)
            else:
                self._name(self.middle, x + 0.5, y + 0.5, symbol, color, words_of(q.parts[ask[0]]))

    def _mark_template(self) -> None:
        """All of its outlines as one: a grid of many hundred ROIs follows the mouse."""
        placed = self.play.placed if self._now is None else self._now
        if self.rois is None or not len(placed):
            return
        if not self._path or self._path[0] is not self.rois:
            path = QtGui.QPainterPath()
            for shape in self.rois.shapes:
                path.addPolygon(QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in (*shape, shape[0])]))
            self._path = self.rois, path
        color, (ax, ay, bx, by, flip) = theme.current().accent, placed
        side = -1 if flip else 1
        for v in (self.middle, self.right):
            item = QtWidgets.QGraphicsPathItem(self._path[1])
            item.setTransform(QtGui.QTransform(side * ax, side * ay, -ay, ax, bx + 0.5, by + 0.5))
            item.setPen(pg.mkPen(color, width=1))
            self._add(v, item)
            for name, at in self.rois.marks:
                here = template.on_image(complex(*at), placed)
                if 0 <= here.real < v.shape[1] and 0 <= here.imag < v.shape[0]:
                    self._name(v, here.real + 0.5, here.imag + 0.5, "+", theme.current().text, name)
        corners = self._corners(placed) + 0.5
        self._line(self.middle, *np.vstack([corners, corners[:1]]).T, color, 1.5)
        self._add(self.middle, pg.ScatterPlotItem(*corners.T, size=9, symbol="o", pen=pg.mkPen(color, width=2), brush=pg.mkBrush(theme.current().window)))

    def _corners(self, placed) -> np.ndarray:
        """[corner, (x, y)] of the frame around the template"""
        w, h = self.rois.half
        z = template.on_image(np.array([-w - 1j * h, w - 1j * h, w + 1j * h, -w + 1j * h]), placed)
        return np.stack([z.real, z.imag], 1)

    def _drag_template(self, view: View, start, now, ended: bool) -> None:
        """Near a corner of its frame: it turns about its middle, and gets larger or smaller. Else it goes with the mouse."""
        if self.rois is None or not self.play.placed or view.picture < 0:
            return
        a, b = (np.array([v.x(), v.y()]) - 0.5 for v in (start, now))
        if not self._grip:
            away = np.hypot(*((self._corners(self.play.placed) - a) / np.array(view.vb.viewPixelSize())).T).min()
            self._grip = self.play.placed, away <= GRIP
        placed, turns = self._grip
        if turns:
            middle = complex(placed[2], placed[3])
            by = (complex(*b) - middle) / (complex(*a) - middle or 1)
            self._now = template.turned(placed, float(np.degrees(np.angle(by))), abs(by)) if abs(by) > 0.02 else self._now
        else:
            self._now = template.moved(placed, *(b - a))
        if not ended:
            self._mark()
            return
        placed, self._now, self._grip = self._now, None, ()
        if placed is not None:
            self.laid.emit(placed, "")

    def _mark_edge(self, ask, now: bool, color: str) -> None:
        """The edge of the pupil: a line through its points; while it is clicked, the clicks and the ellipse through them."""
        play, q = self.play, self.play.q
        clicks = now and play.stage == p.CLICK
        at = np.array(play.edge if clicks else q.places[list(ask)][:, 1:] if now else [play.places[k] for k in ask], float).reshape(-1, 2)
        at = at[np.isfinite(at).all(1)] + 0.5
        ring = np.vstack([at, at[:1]])[:, ::-1] if len(at) > 2 and not clicks else None
        if clicks and (found := play.ellipse()) is not None:
            ring = p.on_ellipse(*found, 60) + 0.5
            ring = np.vstack([ring, ring[:1]])
        for v in (self.middle, self.right):
            if ring is not None:
                self._line(v, ring[:, 0], ring[:, 1], color, 2 if now else 1.5)
            if len(at) and now:
                self._add(v, pg.ScatterPlotItem(at[:, 1], at[:, 0], size=6, symbol="o", pen=pg.mkPen(color), brush=pg.mkBrush(color)))

    def _name(self, view: View, x: float, y: float, symbol: str, color: str, words: str) -> None:
        left = x > 0.8 * view.shape[1]
        self._add(view, pg.TargetItem((x, y), size=13, symbol=symbol, movable=False, pen=pg.mkPen(color, width=2), brush=pg.mkBrush(color), label=words,
                                      labelOpts={"offset": (-10 if left else 10, 0), "anchor": (float(left), 0.5), "color": color, "fill": self._veil()}))

    @staticmethod
    def _veil() -> QtGui.QColor:
        """Behind words in a picture."""
        ground = pg.mkColor(theme.current().window)
        ground.setAlpha(150)
        return ground

    # ------------------------------------------------------------------ clicks
    def _at(self, view: View, x: float, y: float) -> tuple:
        """Picture, line and pixel of a place on the screen, as in the question."""
        picture, at = view.picture, (y - 0.5, x - 0.5)
        if self.turn is not None and view is self.middle:
            q = self.play.q
            return picture, *((v - first) / n - 0.5 for v, first, n in zip(self.turn.back(x - 0.5, y - 0.5), q.sides_from[1:], q.um))
        if picture == len(self._images):  # all depths in one: the depth in which it is brightest there
            j, i = (int(np.clip(round(v), 0, n - 1)) for v, n in zip(at, self._images.shape[1:]))
            picture = int(self._images[:, max(0, j - 1):j + 2, max(0, i - 1):i + 2].mean((1, 2)).argmax())
        return picture, *at

    def _clicked(self, view: View, x: float, y: float) -> None:
        if self.play is not None:
            picture, y, x = self._at(view, x, y)
            h, w = self.play.q.image.shape[1:]
            if -0.5 <= y < h - 0.5 and -0.5 <= x < w - 0.5:  # the views from the side show more than the question
                self.clicked.emit(picture, y, x)

    def _drag(self, view: View, start, now, ended: bool) -> None:
        """The mark that is asked about goes with the mouse; while one looks for missing ones, the mark at which the drag began."""
        play = self.play
        if play is not None and play.place and play.stage == p.MARK:
            self._drag_template(view, start, now, ended)
            return
        if play is None or play.pose or play.one or play.stage == p.DONE or view.picture < 0:
            return
        if self._held is None:
            self._held = play.at if play.stage == p.MARK else play.near(*self._at(view, start.x(), start.y()))
        (_, y0, x0), (_, y1, x1) = (self._at(view, v.x(), v.y()) for v in (start, now))
        number, self._off = self._held, (round(y1 - y0), round(x1 - x0))
        if number >= 0 and not ended:
            self._mark()
        if ended:
            off = self._off
            self._held, self._off = None, (0, 0)
            if number >= 0:
                self.dragged.emit(*off, number)

    def start_drawing(self) -> None:
        for v in self.views:
            v.vb.set_shape("outline")

    def stop_drawing(self) -> None:
        for v in self.views:
            v.vb.set_shape(None)

    @property
    def drawing(self) -> bool:
        return self.middle.vb.shape_to_draw is not None

    def _polygon(self, view: View, corners) -> None:
        self.stop_drawing()
        if self.play is None or len(corners) < 3 or view.picture < 0:  # a view from the side shows no lines and pixels
            return
        if self.play.q.game == "spines":
            picture = self._at(view, *np.mean(corners, 0))[0]
            corners = [(x + 0.5, y + 0.5) for _, y, x in (self._at(view, *at) for at in corners)]
        else:
            picture = view.picture
        h, w = self.play.q.image.shape[1:]
        area = QtGui.QImage(w, h, QtGui.QImage.Format.Format_Grayscale8)
        area.fill(0)
        paint = QtGui.QPainter(area)
        paint.setPen(QtCore.Qt.PenStyle.NoPen)
        paint.setBrush(QtCore.Qt.GlobalColor.white)
        paint.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in corners]))
        paint.end()
        mask = np.frombuffer(area.constBits(), np.uint8).reshape(h, area.bytesPerLine())[:, :w] > 127
        if mask.any():
            self.drawn.emit(mask.copy(), picture)
