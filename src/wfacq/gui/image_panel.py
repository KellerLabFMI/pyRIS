"""One camera view in sensor coordinates, with the recording ROI and opto targets drawn on it."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PyQt6 import QtCore, QtGui, QtWidgets

from ..engine.widfile import MAX_COUNTS
from . import theme

pg.setConfigOptions(imageAxisOrder="row-major", antialias=True)

TARGET_COLORS = theme.SET2


class _DrawBox(pg.ViewBox):
    """The image area. While a shape is chosen, a left drag draws it instead of moving the view."""

    drawn = QtCore.pyqtSignal(str, float, float, float, float)  # shape, start x, y, end x, y

    def __init__(self):
        super().__init__()
        self.shape_to_draw = None
        self._outline = None

    def set_shape(self, shape):
        self.shape_to_draw = shape
        self._clear()
        self.setCursor(QtCore.Qt.CursorShape.CrossCursor if shape else QtCore.Qt.CursorShape.ArrowCursor)

    def _clear(self):
        if self._outline is not None:
            self.removeItem(self._outline)
            self._outline = None

    def mouseDragEvent(self, ev, axis=None):
        if self.shape_to_draw is None or ev.button() != QtCore.Qt.MouseButton.LeftButton:
            return super().mouseDragEvent(ev, axis)
        ev.accept()
        a, b = self.mapToView(ev.buttonDownPos()), self.mapToView(ev.pos())
        self._clear()
        if ev.isFinish():
            self.drawn.emit(self.shape_to_draw, a.x(), a.y(), b.x(), b.y())
            return
        if self.shape_to_draw == "circle":
            r = QtCore.QLineF(a, b).length()
            self._outline = QtWidgets.QGraphicsEllipseItem(a.x() - r, a.y() - r, 2 * r, 2 * r)
        else:
            self._outline = QtWidgets.QGraphicsRectItem(QtCore.QRectF(a, b).normalized())
        self._outline.setPen(pg.mkPen(theme.current().accent, width=2))
        self.addItem(self._outline, ignoreBounds=True)


class ImagePanel(QtWidgets.QWidget):
    """Shows frames placed at their sensor position (so overlays are in sensor pixels).

    Contrast: black to white is 0 to the sensor maximum, and the histogram shows that whole range.
    "Auto contrast" follows the image; dragging the histogram handles sets the contrast by hand. In
    both cases the histogram zooms to the chosen limits. "Full range" goes back.

    Signals: clicked(x, y) in sensor pixels; roi_drawn(shape, x0, y0, x1, y1) after start_drawing().
    """

    clicked = QtCore.pyqtSignal(float, float)
    roi_drawn = QtCore.pyqtSignal(str, float, float, float, float)

    def __init__(self, title: str, sensor_size=(2048, 2048), parent=None):
        super().__init__(parent)
        self.sensor_size = sensor_size
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        top = QtWidgets.QHBoxLayout()
        self.title = QtWidgets.QLabel(title)
        self.info = QtWidgets.QLabel("")
        self.info.setProperty("kind", "numbers")
        self.auto = QtWidgets.QCheckBox("Auto contrast")
        self.auto.setToolTip("Follow the brightness of the image. Off: 0 to the sensor maximum "
                             f"({MAX_COUNTS:,} counts), or drag the handles of the histogram.")
        self.auto.clicked.connect(self._auto_clicked)
        self.full_btn = QtWidgets.QPushButton("Full range")
        self.full_btn.setToolTip(f"Show 0 to {MAX_COUNTS:,} counts, the largest value the camera can report")
        self.full_btn.clicked.connect(self.full_range)
        top.addWidget(self.title)
        top.addWidget(self.info, 1)
        top.addWidget(self.auto)
        top.addWidget(self.full_btn)
        lay.addLayout(top)
        self.glw = pg.GraphicsLayoutWidget()
        self.vb = _DrawBox()
        self.vb.drawn.connect(self.roi_drawn)
        self.glw.addItem(self.vb)
        self.vb.setAspectLocked(True)
        self.vb.invertY(True)
        self.img = pg.ImageItem()
        self.vb.addItem(self.img)
        self.hist = pg.HistogramLUTItem(image=self.img)
        self.glw.addItem(self.hist)
        t = theme.current()  # histogram in the style's colours instead of pyqtgraph's own
        fill = pg.mkColor(t.accent)
        fill.setAlpha(60)
        self.hist.plot.setPen(pg.mkPen(t.text2))
        self.hist.plot.setBrush(fill)
        self.hist.region.setBrush(fill)
        for line in self.hist.region.lines:
            line.setPen(pg.mkPen(t.accent, width=1))
        self.hist.region.setBounds((0, MAX_COUNTS))
        self.hist.vb.setLimits(yMin=-0.03 * MAX_COUNTS, yMax=1.03 * MAX_COUNTS)
        self._levels = (0.0, float(MAX_COUNTS))
        self._axis = None
        self._dragged = False
        self.hist.region.sigRegionChanged.connect(self._region_changed)
        self.hist.region.sigRegionChangeFinished.connect(self._region_finished)
        self.full_range()
        lay.addWidget(self.glw, 1)
        self.sensor_rect = QtWidgets.QGraphicsRectItem(0, 0, *sensor_size)
        self.sensor_rect.setPen(pg.mkPen(theme.current().idle, width=1, style=QtCore.Qt.PenStyle.DotLine))
        self.vb.addItem(self.sensor_rect)
        self.roi_rect = QtWidgets.QGraphicsRectItem(0, 0, 1, 1)
        self.roi_rect.setPen(pg.mkPen(theme.current().accent, width=2, style=QtCore.Qt.PenStyle.DashLine))
        self.roi_rect.setVisible(False)
        self.vb.addItem(self.roi_rect)
        self.draw_roi = None
        self.overlays = []
        self.aim = pg.ScatterPlotItem(size=18, pen=pg.mkPen(theme.current().accent, width=2), brush=None,
                                      symbol="o")
        self.vb.addItem(self.aim)
        self.vb.setRange(QtCore.QRectF(0, 0, *sensor_size))
        self.vb.scene().sigMouseClicked.connect(self._on_click)
        self._frame_rect = None
        self.saturated = 0

    def set_sensor_size(self, width, height):
        self.sensor_size = (width, height)
        self.sensor_rect.setRect(0, 0, width, height)
        self.vb.setRange(QtCore.QRectF(0, 0, width, height))

    def start_drawing(self, shape):
        """The next left drag on the image draws a "rect" or "circle" (see roi_drawn)."""
        self.vb.set_shape(shape)

    def stop_drawing(self):
        self.vb.set_shape(None)

    def set_colormap(self, cmap):
        self.hist.gradient.setColorMap(cmap)

    def _on_click(self, ev):
        if ev.button() != QtCore.Qt.MouseButton.LeftButton:
            return
        p = self.vb.mapSceneToView(ev.scenePos())
        if 0 <= p.x() <= self.sensor_size[0] and 0 <= p.y() <= self.sensor_size[1]:
            self.clicked.emit(float(p.x()), float(p.y()))

    # ------------------------------------------------------------------ contrast
    def full_range(self):
        self.auto.setChecked(False)
        self._set_levels(0.0, float(MAX_COUNTS))
        self._show_axis(0.0, float(MAX_COUNTS))

    def _auto_clicked(self, on):
        if not on:
            self.full_range()
        elif self.img.image is not None:
            self._auto_levels(self.img.image)

    def _auto_levels(self, frame):
        lo, hi = np.percentile(frame[::4, ::4], (0.5, 99.8))
        lo, hi = float(lo), float(max(hi, lo + 1))
        self._set_levels(lo, hi)
        a, b = self._axis
        if lo < a or hi > b or hi - lo < 0.4 * (b - a):  # otherwise the axis stays still
            self._zoom_axis(lo, hi)

    def _set_levels(self, lo, hi):
        self._levels = (lo, hi)
        self.hist.setLevels(lo, hi)
        self.img.setLevels((lo, hi))

    def _zoom_axis(self, lo, hi):
        margin = 0.25 * (hi - lo)
        self._show_axis(max(0.0, lo - margin), min(float(MAX_COUNTS), hi + margin))

    def _show_axis(self, lo, hi):
        self._axis = (lo, hi)
        self.hist.setHistogramRange(lo, hi, padding=0.02)

    def _region_changed(self):
        r = self.hist.region
        if r.moving or any(line.moving for line in r.lines):  # the user, not a new image
            self._dragged = True
            self.auto.setChecked(False)
            self._levels = tuple(float(v) for v in r.getRegion())

    def _region_finished(self):
        if self._dragged and not any(line.moving for line in self.hist.region.lines):
            self._dragged = False
            lo, hi = self._levels
            self._zoom_axis(lo, max(hi, lo + 1))

    def show_frame(self, frame: np.ndarray, roi, binning: int, info: dict | None = None):
        if self.auto.isChecked():
            self._auto_levels(frame)
        self.img.setImage(frame, autoLevels=False, levels=self._levels)
        rect = QtCore.QRectF(roi[0], roi[1], frame.shape[1] * binning, frame.shape[0] * binning)
        if rect != self._frame_rect:
            self.img.setRect(rect)
            self._frame_rect = rect
        if info is not None:
            sat = info.get("saturated", 0)
            txt = f"frame {info.get('frame', 0)}  counter {info.get('counter', 0)}"
            if sat:
                txt += f"  {sat} saturated px"
            self.info.setText(txt)

    def show_roi(self, roi):
        if roi is None:
            self.roi_rect.setVisible(False)
            return
        self.roi_rect.setRect(QtCore.QRectF(*roi))
        self.roi_rect.setVisible(True)

    def start_roi_drawing(self, roi=None):
        self.stop_roi_drawing()
        x0, y0, w, h = roi or (self.sensor_size[0] / 4, self.sensor_size[1] / 4, self.sensor_size[0] / 2,
                               self.sensor_size[1] / 2)
        self.draw_roi = pg.RectROI([x0, y0], [w, h], pen=pg.mkPen(theme.current().accent, width=2))
        self.draw_roi.addScaleHandle([0, 0], [1, 1])
        self.draw_roi.addScaleHandle([1, 0], [0, 1])
        self.draw_roi.addScaleHandle([0, 1], [1, 0])
        self.vb.addItem(self.draw_roi)

    def drawn_roi(self):
        if self.draw_roi is None:
            return None
        pos, size = self.draw_roi.pos(), self.draw_roi.size()
        return float(pos.x()), float(pos.y()), float(size.x()), float(size.y())

    def stop_roi_drawing(self):
        if self.draw_roi is not None:
            self.vb.removeItem(self.draw_roi)
            self.draw_roi = None

    def set_targets(self, targets, selected=None, editable=False, on_moved=None):
        """Draw opto targets. on_moved(index, x, y, size) is called after a drag."""
        for item in self.overlays:
            self.vb.removeItem(item)
        self.overlays = []
        for i, t in enumerate(targets):
            color = TARGET_COLORS[i % len(TARGET_COLORS)]
            width = 3 if selected == i else 1.5
            pen = pg.mkPen(color, width=width)
            if t.shape == "circle":
                r = max(t.radius, 1)
                item = pg.CircleROI([t.x - r, t.y - r], [2 * r, 2 * r], pen=pen, movable=editable,
                                    resizable=editable, removable=False)
            elif t.shape == "rect":
                item = pg.RectROI([t.x - t.width / 2, t.y - t.height / 2], [t.width, t.height], pen=pen,
                                  movable=editable, resizable=editable)
            else:
                item = pg.TargetItem(pos=(t.x, t.y), size=14, pen=pen, movable=editable)
            if editable and on_moved is not None:
                if isinstance(item, pg.TargetItem):
                    item.sigPositionChangeFinished.connect(
                        lambda it, i=i: on_moved(i, it.pos().x(), it.pos().y(), None))
                else:
                    item.sigRegionChangeFinished.connect(lambda it, i=i: self._roi_moved(it, i, on_moved))
            self.vb.addItem(item)
            self.overlays.append(item)
            label = pg.TextItem(t.name, color=color, anchor=(0, 1))
            label.setPos(t.x + max(t.radius, t.width / 2, 8), t.y - max(t.radius, t.height / 2, 8))
            self.vb.addItem(label)
            self.overlays.append(label)
            pts = t.points()
            if len(pts) > 1:
                sp = pg.ScatterPlotItem([p[0] for p in pts], [p[1] for p in pts], size=3, pen=None, brush=color)
                self.vb.addItem(sp)
                self.overlays.append(sp)

    @staticmethod
    def _roi_moved(item, i, on_moved):
        pos, size = item.pos(), item.size()
        on_moved(i, pos.x() + size.x() / 2, pos.y() + size.y() / 2, (size.x(), size.y()))

    def set_aim(self, xy):
        if xy is None:
            self.aim.setData([], [])
        else:
            self.aim.setData([xy[0]], [xy[1]])
