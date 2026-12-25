"""The pictures of a question with its marks, and what is clicked in them.

Three pictures of the same size stand side by side, and at their right, as in the other windows, the contrast and the colours of all of them (`lut`). Below
them, in the same three columns: a small one that shows what is around, the question (`ask`), and the trace. While a mark is asked about, the three are
close-ups of it, always in the middle:

  spines      the depth before, that of the mark, the one after
  cells       mean, maximum projection of the time series, activity
  body parts  only two, as wide as the three: the image of the camera, and a close-up

Is one missing? Then the three show the whole image with all marks. How bright they are drawn at first: engine/quests/look.py.
"""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, set_kind

from ...engine.quests import look
from ...engine.quests import play as p
from ...engine.quests.files import NO, UNSURE, YES
from .. import theme
from ..behaviour.marks import mark_of, words_of
from ..image_panel import ImagePanel, _DrawBox

WORDS = 22  # pixels: the line below a picture
CLOSE_UM = 8.0  # width of the close-up of a spine
CLOSE_PX = 60  # the same if the size of a pixel is not known
KINDS = {"mean": "Mean", "max": "Maximum projection of the time series", "activity": "Activity"}
Rect = QtCore.QRectF


class Contrast(ImagePanel):
    """The column with histogram, colours and buttons, as in the other windows. Its own image is lent to the middle picture."""

    changed = QtCore.Signal()  # contrast or colours
    detachable = False

    def __init__(self):
        self.own: dict[str, float] = {}  # {game: gamma that the person chose}
        super().__init__("", (100, 100), kind="int16", vertical_lut=True)
        self.title.hide()
        self.info.hide()
        self.sensor_rect.hide()
        self.hist.axis.hide()  # the values of the common scale mean nothing to anybody
        bar = self.hist.gradient
        bar.setMaxDim(bar.rectSize)  # without the room for its handles, which are not used
        for w in (self.hist.vb, self.hist_view):  # as wide as the buttons
            w.setMinimumWidth(0)
            w.setMaximumWidth(16777215)
        self.hist_view.ci.layout.setContentsMargins(0, 0, 0, 0)
        self.hist_view.setBackground(None)  # as the window: it is not one more picture
        self.full_btn.setToolTip("Darker: the brightest places are not plain white either")
        self.auto.setToolTip("Each picture is so bright that what is asked about can be seen. Off: the limits stay where you put them")
        self.game = ""
        self.curve.changed.connect(lambda gamma: self.own.update({self.game: gamma}))
        self.auto.clicked.connect(lambda on: on and self.own.pop(self.game, None))
        self.color_chosen.connect(lambda _channel, name: self.set_color(name))
        self.hist.sigLookupTableChanged.connect(lambda *_: self.changed.emit())

    def offer(self, game: str, gamma: float) -> None:
        """A gamma for this picture, unless the person has chosen one in this game."""
        self.game = game
        self.set_gamma(self.own.get(game, gamma))

    def _aim_at(self, _frame):
        """Auto contrast: the pictures have been put on a scale on which these are the best limits."""
        self._follower.start(0.0, look.WHITE)
        self._set_levels(0.0, look.WHITE)

    def _set_levels(self, lo, hi, drawn=None):
        super()._set_levels(lo, hi, drawn)
        self.changed.emit()

    def _region_changed(self):
        super()._region_changed()
        self.changed.emit()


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
        below = QtWidgets.QHBoxLayout()
        self.words, self.scale, self.um_per_px = theme.ElidedLabel(), _Scale(), 0.0
        self.words.setFixedHeight(WORDS)
        below.addWidget(self.words, 1)
        below.addWidget(self.scale)
        lay.addLayout(below)
        self.picture = -1  # which of the question it shows
        self.shape, self.rect, self._image = (1, 1), Rect(0, 0, 1, 1), None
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
        if ev.button() == QtCore.Qt.MouseButton.LeftButton and self.vb.shape_to_draw is None:
            self._tell(self.clicked, ev.scenePos())

    def eventFilter(self, _viewport, ev) -> bool:
        if ev.type() == QtCore.QEvent.Type.Wheel:
            if ev.angleDelta().y():
                self.turned.emit(-1 if ev.angleDelta().y() > 0 else 1)
            return True
        return False


class Board(QtWidgets.QWidget):
    clicked = QtCore.Signal(int, float, float)  # picture, line, pixel, all as in the question
    drawn = QtCore.Signal(object)  # mask [line, pixel]

    def __init__(self, ask: QtWidgets.QWidget, trace: QtWidgets.QWidget):
        super().__init__()
        self.play: p.Play | None = None
        self.hidden = False  # the marks
        self.lut, self.ask, self.trace = Contrast(), ask, trace
        self.left, self.middle, self.right, self.around = self.views = View(), View(self.lut), View(), View()
        for w in (*self.views, self.lut, ask, trace):
            w.setParent(self)
        for v in self.views:
            v.clicked.connect(lambda x, y, v=v: self._clicked(v, x, y))
            v.moved.connect(lambda x, y, v=v: self._mouse(v, x, y))
            v.drawn.connect(self._polygon)
            v.turned.connect(self.turn_depth)
        self.lut.changed.connect(self._recolor)
        self._items: list = []
        self.apart = 2 * SIZE["padding"]  # pixels between two pictures
        self._images = self._seen = None  # of this question, on one scale; for which mark
        self._depth = 0  # spines: the one in the middle

    # ------------------------------------------------------------------ places
    def room_for(self, width: int, height: int) -> int:
        """Side of a large picture, so that all has room."""
        return max(80, min((width - self.lut.minimumSizeHint().width() - 3 * self.apart) // 3, height - 2 * WORDS - self.apart - self.need()))

    def width_for(self, side: int) -> int:
        return 3 * (side + self.apart) + self.lut.minimumSizeHint().width()

    def need(self) -> int:
        """Height of the question, with what is in it now."""
        self.ask.layout().activate()  # Qt does it later, and gives the height of the question before until then
        return self.ask.sizeHint().height()

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self.lay_out()

    def lay_out(self) -> None:
        h, apart, lut = self.height(), self.apart, self.lut.minimumSizeHint().width()
        w = self.width() - lut - apart  # of the pictures
        column = (w - 2 * apart) // 3
        if self.play is not None and self.play.pose:
            q = self.play.q
            wide = (w - apart) // 2
            high = max(60, min(int(wide * q.image.shape[1] / (q.image.shape[2] * q.aspect)), h - WORDS - apart - self.need()))
            self.middle.setGeometry(0, 0, wide, high + WORDS)
            self.right.setGeometry(w - wide, 0, wide, high + WORDS)
        else:
            high = min(column, max(80, h - 2 * WORDS - apart - self.need()))  # squares, or wider in a low window
            for k, v in enumerate((self.left, self.middle, self.right)):
                v.setGeometry(k * (column + apart), 0, column, high + WORDS)
        self.lut.setGeometry(self.width() - lut, 0, lut, high)
        top = high + WORDS + apart
        low = min(column, h - top - WORDS)
        self.around.setGeometry(0, top, low, low + WORDS)
        ask = max(column, self.ask.minimumSizeHint().width())  # in a small window its buttons need more: beside the small picture there is room
        self.ask.setGeometry(column + apart + (column - ask) // 2, top, ask, low)
        self.trace.setGeometry(2 * (column + apart), top, column, low)

    # ------------------------------------------------------------------ the pictures
    def set_play(self, play: p.Play | None) -> None:
        self.stop_drawing()
        self.play = play
        if play is None:
            self._clear()
            return
        q = play.q
        self._images = self._seen = None
        self._depth = len(q.image) // 2
        for v in (self.left, self.around):
            v.setVisible(not play.pose)
        for v in self.views:
            v.um_per_px = q.um[1] if min(q.um) > 0 else 0.0
        self.lay_out()
        self.show_marks()

    def _put_on_scale(self) -> None:
        now = None if self.play.pose else (self.play.stage, self.play.at)
        if self._images is None or now != self._seen:
            if self.play.stage == p.MISSING:  # all depths with marks are seen then
                self._depth = len(self.play.q.image) // 2
            self._seen = now
            ends, gamma = look.limits(self.play)
            self._images = look.on_scale(self.play.q.image, ends)
            self.lut.offer(self.play.q.game, gamma)

    def _recolor(self) -> None:
        for v in self.views:
            if v.contrast is None:
                v.img.setLookupTable(self.lut.hist.getLookupTable)
                v.img.setLevels(self.lut.levels())

    def turn_depth(self, by: int) -> None:
        """spines: another depth, while something is looked for that is missing."""
        if self.play is not None and self.play.q.game == "spines" and self.play.stage != p.MARK:
            self._depth = min(max(self._depth + by, 0), len(self._images) - 1)
            self.show_marks()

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
        elif q.game == "cells":
            mask = play.outline_of(play.at)
            ys, xs = np.nonzero(q.marks == play.at + 1 if mask is None else mask)
            if not len(ys):
                return None
            y, x = (ys.min() + ys.max() + 1) / 2, (xs.min() + xs.max() + 1) / 2
            wide = 2.6 * max(np.ptp(xs) + 1, (np.ptp(ys) + 1) / q.aspect, 6)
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
        if q.game == "spines":
            if asked:
                self._depth = int(np.clip(round(float(q.places[play.at, 0])), 0, len(images) - 1))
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
        elif q.game == "cells":
            for v, kind in ((self.left, "mean"), (self.middle, "max"), (self.right, "activity")):
                if kind in q.kinds:
                    k = q.kinds.index(kind)
                    v.show_image(images[k], KINDS[kind], k, close, q.aspect, kind == "max")
                else:
                    v.show_nothing(f"{KINDS[kind]}: not known")
            best = q.kinds.index("max") if "max" in q.kinds else 0
            self.around.show_image(images[best], "Around it" if asked else "Under the mouse", best, None, q.aspect)
        else:
            self.middle.show_image(images[0], "Image of the camera", 0, None, q.aspect, True)
            self.right.show_image(images[0], "Close-up" if close else "Under the mouse", 0, close, q.aspect)

    def _mouse(self, view: View, x: float, y: float) -> None:
        """Where a click is wanted, one picture shows larger what is under the mouse."""
        play = self.play
        if play is None:
            return
        q = play.q
        glass = self.around if q.game == "cells" and play.stage == p.MISSING else \
            self.right if play.pose and play.stage == p.CLICK and not len(self._asked_places()) else None
        if glass is None or glass is view:
            return
        h, w = q.image.shape[1:]
        wide = (0.3 if q.game == "cells" else 0.2) * w
        high = wide * q.aspect if q.game == "cells" else wide * h / w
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

    def show_marks(self) -> None:
        play = self.play
        if play is None or play.stage == p.DONE:
            return
        self._clear()
        self._put_on_scale()
        self._lay_pictures()
        for v in self.views:
            v.glw.setCursor(QtCore.Qt.CursorShape.CrossCursor if play.pose or play.stage != p.MARK else QtCore.Qt.CursorShape.ArrowCursor)
        if play.stage == p.MARK and not play.pose:
            self._frame(self.around, self.middle.rect)
        if not self.hidden:
            {"spines": self._mark_spines, "cells": self._mark_cells, "pose": self._mark_parts}[play.q.game]()

    def _color(self, number: int) -> str:
        """How it was answered."""
        return theme.COLOR[{YES: "ok", NO: "idle", UNSURE: "warning"}.get(self.play.said[number], "text_secondary")]

    def _frame(self, view: View, rect: Rect) -> None:
        item = QtWidgets.QGraphicsRectItem(rect)
        item.setPen(pg.mkPen(theme.current().accent, width=1))
        self._add(view, item)

    def _ticks(self, view: View, x: float, y: float, color: str, width: float, inner: float, outer: float) -> None:
        """Four short lines that point at a place and leave it free. inner, outer: their ends, in pixels of the image."""
        k = self.play.q.aspect  # as long up and down as to the sides
        a = np.array([[-outer, 0], [-inner, 0], [inner, 0], [outer, 0], [0, -outer * k], [0, -inner * k], [0, inner * k], [0, outer * k]], float)
        self._line(view, x + a[:, 0], y + a[:, 1], color, width, "pairs")

    def _line(self, view: View, x, y, color: str, width: float, connect: str = "all") -> None:
        """With a dark edge, so that it is seen on bright images too."""
        item = pg.PlotDataItem(x, y, connect=connect, pen=pg.mkPen(color, width=width))
        item.setShadowPen(pg.mkPen(theme.current().window, width=width + 2))
        self._add(view, item)

    def _mark_spines(self) -> None:
        play, q = self.play, self.play.q
        if play.stage == p.MARK:
            y, x = q.places[play.at, 1:] + 0.5
            wide = self.middle.rect.width()
            for v in (self.left, self.middle, self.right):
                if v.picture >= 0:
                    self._ticks(v, x, y, theme.current().accent, 2.0, 0.09 * wide, 0.15 * wide)
            return
        marks = [(at, self._color(k)) for k, at in enumerate(q.places)] + [(at, theme.COLOR["ok"]) for at, _ in play.added]
        for v in self.views:
            for (d, y, x), color in marks:
                if v is self.around or round(float(d)) == v.picture:
                    self._ticks(v, x + 0.5, y + 0.5, color, 1.5, 4.0, 7.0)

    def _outline(self, view: View, mask: np.ndarray, color: str, width: float, dashed: bool = False) -> None:
        """The edge of a mask, along the edges of its pixels."""
        ys, xs = np.nonzero(mask)
        if not len(ys):
            return
        y0, x0 = ys.min(), xs.min()
        m = np.pad(mask[y0:ys.max() + 1, x0:xs.max() + 1], 1)
        lines = []
        j, i = np.nonzero(m[1:] != m[:-1])  # between line j and j + 1: a horizontal piece
        lines.append(np.stack([i, j + 1, i + 1, j + 1], 1))
        j, i = np.nonzero(m[:, 1:] != m[:, :-1])
        lines.append(np.stack([i + 1, j, i + 1, j + 1], 1))
        pieces = np.concatenate(lines).reshape(-1, 2, 2) + (x0 - 1, y0 - 1)  # [piece, both ends, (x, y)]
        if dashed:  # twelve parts of the way around its middle
            x, y = (pieces.mean(1) - pieces.mean((0, 1))).T
            pieces = pieces[np.floor(np.arctan2(y, x) * 12 / np.pi) % 2 == 0]
        self._add(view, pg.PlotDataItem(*pieces.reshape(-1, 2).T, connect="pairs", pen=pg.mkPen(color, width=width)))

    def _mark_cells(self) -> None:
        play, q = self.play, self.play.q

        def mask_of(k):
            mask = play.outline_of(k)
            return q.marks == k + 1 if mask is None else mask
        if play.stage == p.MARK:
            for v in (self.left, self.middle, self.right):
                self._outline(v, mask_of(play.at), theme.current().accent, 2.0)
            return
        marks = [(mask_of(k), self._color(k)) for k in range(len(q.places))] + [(mask, theme.COLOR["ok"]) for _, mask in play.added]
        for k in np.unique(q.marks[q.marks > len(q.places)]):  # nobody was asked about these
            for v in self.views:
                self._outline(v, q.marks == k, theme.current().accent, 1.5, dashed=True)
        for v in self.views:
            for mask, color in marks:
                self._outline(v, mask, color, 1.5)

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
        ground = pg.mkColor(theme.current().window)
        ground.setAlpha(150)
        left = x > 0.8 * view.shape[1]
        self._add(view, pg.TargetItem((x, y), size=13, symbol=symbol, movable=False, pen=pg.mkPen(color, width=2), brush=pg.mkBrush(color), label=words,
                                      labelOpts={"offset": (-10 if left else 10, 0), "anchor": (float(left), 0.5), "color": color, "fill": ground}))

    # ------------------------------------------------------------------ clicks
    def _clicked(self, view: View, x: float, y: float) -> None:
        if self.play is None:
            return
        picture, at = view.picture, (y - 0.5, x - 0.5)
        if picture == len(self._images):  # all depths in one: the depth in which it is brightest there
            j, i = (int(np.clip(round(v), 0, n - 1)) for v, n in zip(at, self._images.shape[1:]))
            picture = int(self._images[:, max(0, j - 1):j + 2, max(0, i - 1):i + 2].mean((1, 2)).argmax())
        self.clicked.emit(picture, *at)

    def start_drawing(self) -> None:
        for v in self.views:
            v.vb.set_shape("polygon")

    def stop_drawing(self) -> None:
        for v in self.views:
            v.vb.set_shape(None)

    @property
    def drawing(self) -> bool:
        return self.middle.vb.shape_to_draw is not None

    def _polygon(self, corners) -> None:
        self.stop_drawing()
        if self.play is None or len(corners) < 3:
            return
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
            self.drawn.emit(mask.copy())
