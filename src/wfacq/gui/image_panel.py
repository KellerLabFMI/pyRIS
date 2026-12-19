"""One camera view in sensor coordinates, with the recording ROI and opto targets drawn on it."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PyQt6 import QtCore, QtGui, QtWidgets

from . import theme

pg.setConfigOptions(imageAxisOrder="row-major", antialias=True)

TARGET_COLORS = theme.SET2


class ImagePanel(QtWidgets.QWidget):
    """Shows frames placed at their sensor position (so overlays are in sensor pixels).

    Signals: clicked(x, y) in sensor pixels.
    """

    clicked = QtCore.pyqtSignal(float, float)

    def __init__(self, title: str, sensor_size=(2048, 2048), parent=None):
        super().__init__(parent)
        self.sensor_size = sensor_size
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        top = QtWidgets.QHBoxLayout()
        self.title = QtWidgets.QLabel(title)
        self.title.setProperty("role", "title")
        self.info = QtWidgets.QLabel("")
        self.info.setProperty("role", "mono")
        self.info.setTextFormat(QtCore.Qt.TextFormat.RichText)
        self.auto = QtWidgets.QCheckBox("Auto contrast")
        self.auto.setChecked(True)
        top.addWidget(self.title)
        top.addWidget(self.info, 1)
        top.addWidget(self.auto)
        lay.addLayout(top)
        self.glw = pg.GraphicsLayoutWidget()
        self.glw.setStyleSheet(f"border: 1px solid {theme.current().border}; border-radius: 4px;")
        self.vb = self.glw.addViewBox()
        self.vb.setAspectLocked(True)
        self.vb.invertY(True)
        self.img = pg.ImageItem()
        self.vb.addItem(self.img)
        self.hist = pg.HistogramLUTItem(image=self.img)
        self.glw.addItem(self.hist)
        lay.addWidget(self.glw, 1)
        theme.register_plot(self.glw, background="#000000")
        self.sensor_rect = QtWidgets.QGraphicsRectItem(0, 0, *sensor_size)
        self.sensor_rect.setPen(pg.mkPen("#666", width=1, style=QtCore.Qt.PenStyle.DotLine))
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
        theme.on_change(self._theme_changed)

    def _theme_changed(self, t):
        self.roi_rect.setPen(pg.mkPen(t.accent, width=2, style=QtCore.Qt.PenStyle.DashLine))
        self.aim.setPen(pg.mkPen(t.accent, width=2))
        self.glw.setStyleSheet(f"border: 1px solid {t.border}; border-radius: 4px;")

    def set_colormap(self, cmap):
        self.hist.gradient.setColorMap(cmap)

    def _on_click(self, ev):
        if ev.button() != QtCore.Qt.MouseButton.LeftButton:
            return
        p = self.vb.mapSceneToView(ev.scenePos())
        if 0 <= p.x() <= self.sensor_size[0] and 0 <= p.y() <= self.sensor_size[1]:
            self.clicked.emit(float(p.x()), float(p.y()))

    def show_frame(self, frame: np.ndarray, roi, binning: int, info: dict | None = None):
        if self.auto.isChecked():
            sub = frame[::4, ::4]
            lo, hi = np.percentile(sub, (0.5, 99.8))
            levels = (float(lo), float(max(hi, lo + 1)))
            self.img.setImage(frame, autoLevels=False, levels=levels)
            self.hist.setLevels(*levels)
        else:
            self.img.setImage(frame, autoLevels=False)
        rect = QtCore.QRectF(roi[0], roi[1], frame.shape[1] * binning, frame.shape[0] * binning)
        if rect != self._frame_rect:
            self.img.setRect(rect)
            self._frame_rect = rect
        if info is not None:
            sat = info.get("saturated", 0)
            txt = theme.secondary(f"frame {info.get('frame', 0)}&nbsp;&nbsp;counter {info.get('counter', 0)}")
            if sat:
                txt += "&nbsp;&nbsp;" + theme.span("warning", f"{sat} saturated px")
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
        self.draw_roi = pg.RectROI([x0, y0], [w, h], pen=pg.mkPen(theme.current().ok, width=2))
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
