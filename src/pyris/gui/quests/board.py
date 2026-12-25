"""The images of a question with its marks, and what is clicked in them.

Spines: large the depth that is asked about, beside it small the one before, the one after and all in one (maximum projection). They stand in one
ImagePanel, so that they have one contrast and zoom together. Cells: the maximum projection of the time series, beside it another picture (mean or
activity). Body parts: the image of the camera.
"""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE

from ...engine.quests import play as p
from ...engine.quests.files import NO, UNSURE, YES
from .. import theme
from ..behaviour.marks import mark_of, words_of
from ..image_panel import ImagePanel

GAP = 3  # pixels between the pictures
LARGE = 3  # so many small pictures stand beside a large one
ALL = -1  # the picture that has all depths in one
KINDS = {"max": "Maximum projection", "mean": "Mean", "activity": "Activity"}


def for_screen(image: np.ndarray) -> np.ndarray:
    """As an ImagePanel takes it: whole numbers. Fractions, such as those of an activity picture, fill the scale."""
    if image.dtype == np.uint8 or image.dtype.kind == "i" and image.dtype.itemsize == 2:
        return image
    image = np.nan_to_num(np.asarray(image, np.float32))
    low, high = np.percentile(image, (0.1, 99.95))
    return np.clip((image - low) * (24000 / max(high - low, 1e-9)), -4000, 32767).astype(np.int16)


class Board(QtWidgets.QWidget):
    clicked = QtCore.Signal(int, float, float)  # picture, line, pixel, all as in the question
    drawn = QtCore.Signal(object)  # mask [line, pixel]

    def __init__(self):
        super().__init__()
        self.play: p.Play | None = None
        self.hidden = False  # the marks
        self._items: list = []
        self._places: list[tuple[int, int, int, int]] = []  # spines: (depth or ALL, x and y of its corner, pixels for one of the image)
        self._around = 1  # spines: the depth that is large
        self._shown = (None, 0)
        self.other_kind = ""
        self.main = ImagePanel("", (100, 100), vertical_lut=True, kind="int16")
        self.other = ImagePanel("", (100, 100), vertical_lut=True, kind="int16")
        for panel in (self.main, self.other):
            panel.detachable = False
            panel.info.hide()
            panel.vb.setCursor(QtCore.Qt.CursorShape.CrossCursor)
            panel.color_chosen.connect(lambda _channel, name, panel=panel: panel.set_color(name))
            panel.sensor_rect.hide()
            panel.zoom_btn.setChecked(True)  # the light of these images is a small part of what the scale holds
        self.main.clicked.connect(lambda x, y: self._clicked(self.main, x, y))
        self.other.clicked.connect(lambda x, y: self._clicked(self.other, x, y))
        self.main.polygon_drawn.connect(self._polygon)
        # the two show the same place at the same zoom, once they are different pictures of it
        self.main.vb.sigRangeChanged.connect(lambda *_: self._follow(self.main, self.other))
        self.other.vb.sigRangeChanged.connect(lambda *_: self._follow(self.other, self.main))
        self._together = self._following = False
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        lay.addWidget(self.main, 1)
        lay.addWidget(self.other, 1)
        self.other.hide()

    # ------------------------------------------------------------------ the images
    def set_play(self, play: p.Play | None) -> None:
        self.stop_drawing()
        self.play = play
        for panel in (self.main, self.other):
            panel.auto.setChecked(True)
            panel._follower.reset()  # another image: its contrast does not come from the one before
        if play is None:
            self.main.clear_frame()
            self.other.clear_frame()
            self._clear()
            return
        q = play.q
        self.other.setVisible(q.game == "cells")
        self._together = q.game == "cells"
        for panel in (self.main, self.other):
            panel.set_aspect(q.aspect)
        if q.game == "cells":
            self.main.title.setText("Maximum projection of the time series")
            self._show(self.main, for_screen(q.picture("max")))
            self.show_other(self.other_kind if self.other_kind in q.kinds else next((k for k in ("mean", "activity") if k in q.kinds), "max"))
        elif q.game == "pose":
            self.main.title.setText("Image of the camera")
            self._show(self.main, q.image[0])
        self.show_marks()

    def show_other(self, kind: str) -> None:
        """cells: which picture is beside the projection."""
        self.other_kind = kind
        if self.play is not None and self.play.q.game == "cells":
            self.other.title.setText(KINDS.get(kind, kind))
            self._show(self.other, for_screen(self.play.q.picture(kind)))
            self.show_marks()

    def _show(self, panel: ImagePanel, image: np.ndarray) -> None:
        h, w = image.shape
        if (w, h) != tuple(panel.sensor_size):
            panel.set_sensor_size(w, h)
        panel.show_frame(image, (0, 0, w, h), 1)

    def _follow(self, one: ImagePanel, two: ImagePanel) -> None:
        if self._together and not self._following and two.isVisible():
            self._following = True
            two.vb.setRange(one.vb.viewRect(), padding=0)
            self._following = False

    def _lay_spines(self) -> None:
        q = self.play.q
        n, h, w = q.image.shape
        at = self.play.at
        if self.play.stage == p.MARK and at >= 0:
            middle = int(round(float(q.places[at, 0])))
        else:
            middle = self._around if self._shown[0] == id(q) else n // 2  # turn_depth
        middle = min(max(middle, 0), n - 1)
        if self._shown == (id(q), middle):
            return
        self._shown, self._around = (id(q), middle), middle
        side = (LARGE * h - 2 * GAP) // 3  # the three small ones are as high as the large one, with the gaps between them
        self._places = [(middle, 0, 0, LARGE)]
        for row, depth in enumerate((middle - 1, middle + 1, ALL)):
            if depth == ALL or 0 <= depth < n:
                self._places.append((depth, LARGE * w + GAP, row * (side + GAP), 1))
        mosaic = np.full((LARGE * h, (LARGE + 1) * w + GAP), int(np.percentile(q.image, 1)), q.image.dtype)
        for depth, x, y, large in self._places:
            picture = q.image.max(0) if depth == ALL else q.image[depth]
            if large > 1:
                picture = picture.repeat(large, 0).repeat(large, 1)
            room = mosaic[y:y + picture.shape[0], x:x + picture.shape[1]]
            room[:] = picture[:room.shape[0], :room.shape[1]]
        self.main.title.setText("The depth that is asked about, at the right the one before it, the one after it, and all in one")
        self._show(self.main, mosaic)

    def _name_depths(self) -> None:
        q, t = self.play.q, theme.current()
        ground = pg.mkColor(t.window)
        ground.setAlpha(150)
        for depth, x, y, _ in self._places:
            words = "All depths" if depth == ALL else f"{q.z_um[depth]:.1f} µm" if len(q.z_um) > depth else f"Image {depth + 1}"
            item = pg.TextItem(words, color=t.text, anchor=(0, 0), fill=ground)
            item.setPos(x, y)
            self._add(self.main, item)

    def turn_depth(self, by: int) -> None:
        """spines: another depth is large, while something is looked for that is missing."""
        if self.play is not None and self.play.q.game == "spines" and self.play.stage != p.MARK:
            self._around = min(max(self._around + by, 0), len(self.play.q.image) - 1)
            self.show_marks()

    # ------------------------------------------------------------------ the marks
    def _clear(self) -> None:
        for panel, item in self._items:
            panel.vb.removeItem(item)
        self._items = []

    def _add(self, panel, item, words: str = "") -> None:
        item.setZValue(10)
        panel.vb.addItem(item, ignoreBounds=True)
        self._items.append((panel, item))

    def hide_marks(self, on: bool) -> None:
        self.hidden = on
        self.show_marks()

    def show_marks(self) -> None:
        play = self.play
        if play is None:
            return
        self._clear()
        if play.q.game == "spines":
            self._lay_spines()
            self._name_depths()
        if self.hidden:
            return
        {"spines": self._mark_spines, "cells": self._mark_cells, "pose": self._mark_parts}[play.q.game]()

    def _color(self, number: int) -> str:
        """The one that is asked about stands out; what was answered shows how."""
        if self.play.stage == p.MARK and number == self.play.at:
            return theme.current().accent
        return theme.COLOR[{YES: "ok", NO: "idle", UNSURE: "warning"}.get(self.play.said[number], "text_secondary")]

    def _ticks(self, panel, x: float, y: float, color: str, width: float = 2.0, inner: float = 5.0, outer: float = 9.0) -> None:
        """Four short lines that point at a place and leave it free."""
        a = np.array([[-outer, 0], [-inner, 0], [inner, 0], [outer, 0], [0, -outer], [0, -inner], [0, inner], [0, outer]], float)
        self._add(panel, pg.PlotDataItem(x + a[:, 0], y + a[:, 1], connect="pairs", pen=pg.mkPen(color, width=width)))

    def _mark_spines(self) -> None:
        play, q = self.play, self.play.q
        marks = [(at, k, play.stage == p.MARK and k == play.at) for k, at in enumerate(q.places)] + [(at, None, False) for at, _ in play.added]
        for depth, x0, y0, large in self._places:
            for (d, y, x), k, asked in marks:
                here = depth == ALL or round(float(d)) == depth
                if asked or here and (k is None or play.said[k] in (YES, NO, UNSURE)):
                    color = theme.COLOR["ok"] if k is None else self._color(k)
                    inner, outer = (5.0, 10.0) if asked else (3.5, 5.5)
                    self._ticks(self.main, x0 + large * (x + 0.5), y0 + large * (y + 0.5), color, 2.0 if asked else 1.0, large * inner, large * outer)

    def _outline(self, panel, mask: np.ndarray, color: str, width: float) -> None:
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
        at = np.concatenate(lines).reshape(-1, 2) + (x0 - 1, y0 - 1)
        self._add(panel, pg.PlotDataItem(at[:, 0], at[:, 1], connect="pairs", pen=pg.mkPen(color, width=width)))

    def _mark_cells(self) -> None:
        play, q = self.play, self.play.q
        for panel in (self.main, self.other):
            for k in range(len(q.places)):
                mask = play.outline_of(k)
                self._outline(panel, q.marks == k + 1 if mask is None else mask, self._color(k), 2.0 if play.stage == p.MARK and k == play.at else 1.0)
            for _, mask in play.added:
                self._outline(panel, mask, theme.COLOR["ok"], 1.0)

    def _mark_parts(self) -> None:
        play, q, t = self.play, self.play.q, theme.current()
        size = 13
        for number, ask in enumerate(play.asks):
            now = play.stage in (p.MARK, p.CLICK) and ask[0] == play.at
            if len(ask) > 1:  # the edge of the pupil
                at = np.array([play.places[k] for k in ask], float) if not now else q.places[list(ask)][:, 1:]
                if now and play.stage == p.CLICK:
                    at = np.array(play.edge, float).reshape(-1, 2)
                    found = play.ellipse()
                    if found is not None:
                        on = p.on_ellipse(*found, 60)
                        on = np.vstack([on, on[:1]])
                        self._add(self.main, pg.PlotDataItem(on[:, 0] + 0.5, on[:, 1] + 0.5, pen=pg.mkPen(t.accent, width=2)))
                at = at[np.isfinite(at).all(1)]
                if len(at):
                    color = t.accent if now else mark_of(number)[1]
                    if len(at) > 4 and not (now and play.stage == p.CLICK):
                        ring = np.vstack([at, at[:1]])
                        self._add(self.main, pg.PlotDataItem(ring[:, 1] + 0.5, ring[:, 0] + 0.5, pen=pg.mkPen(color, width=2 if now else 1)))
                    self._add(self.main, pg.ScatterPlotItem(at[:, 1] + 0.5, at[:, 0] + 0.5, size=6, symbol="o", pen=pg.mkPen(color), brush=pg.mkBrush(color)))
                continue
            k = ask[0]
            y, x = q.places[k, 1:] if now else play.places[k]
            if now and play.stage == p.CLICK or not np.isfinite([y, x]).all():
                continue
            symbol, color = mark_of(number)
            ground = pg.mkColor(t.window)
            ground.setAlpha(150)
            left = x > 0.8 * q.image.shape[2]
            item = pg.TargetItem((x + 0.5, y + 0.5), size=size + 4 if now else size, symbol=symbol, movable=False, pen=pg.mkPen(color, width=2),
                                 brush=pg.mkBrush(None if now else color), label=words_of(q.parts[k]),
                                 labelOpts={"offset": ((-1 if left else 1) * (size // 2 + 3), 0), "anchor": (float(left), 0.5), "color": color, "fill": ground})
            self._add(self.main, item)
            if now:
                self._ticks(self.main, x + 0.5, y + 0.5, t.accent, 2.0, *(np.array([0.02, 0.04]) * max(q.image.shape)))

    # ------------------------------------------------------------------ clicks
    def _clicked(self, panel: ImagePanel, x: float, y: float) -> None:
        """x, y: pixels of the panel, the first one from 0 to 1."""
        if self.play is None or panel.vb.shape_to_draw is not None:
            return
        q = self.play.q
        n, h, w = q.image.shape
        if q.game == "spines":
            for depth, x0, y0, large in self._places:
                if x0 <= x < x0 + large * w and y0 <= y < y0 + large * h:
                    at = (y - y0) / large - 0.5, (x - x0) / large - 0.5
                    if depth == ALL:  # the one in which it is brightest there
                        j, i = (int(np.clip(round(v), 0, m - 1)) for v, m in zip(at, (h, w)))
                        depth = int(q.image[:, max(0, j - 1):j + 2, max(0, i - 1):i + 2].mean((1, 2)).argmax())
                    self.clicked.emit(depth, *at)
                    return
            return
        if 0 <= x < w and 0 <= y < h:
            kind = "max" if panel is self.main else self.other_kind
            self.clicked.emit(q.kinds.index(kind) if kind in q.kinds else 0, y - 0.5, x - 0.5)

    def start_drawing(self) -> None:
        self.main.start_drawing("polygon")

    def stop_drawing(self) -> None:
        self.main.stop_drawing()

    @property
    def drawing(self) -> bool:
        return self.main.vb.shape_to_draw is not None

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
