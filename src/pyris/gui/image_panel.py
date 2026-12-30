"""One camera view in sensor coordinates, with the recording ROI and opto targets drawn on it."""

from __future__ import annotations

import time

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from ..engine.widfile import MAX_COUNTS
from . import theme
from .reset_view import ResetView

pg.setConfigOptions(imageAxisOrder="row-major", antialias=True)

TARGET_COLORS = theme.SET2
HEX = r"\s*#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})\s*"  # an own colour as it is typed or pasted
MANY = 40  # ROIs: from here on only the selected one has an item and a curve of its own


FLIP_NOTE = ("Only the view is flipped, with everything that is drawn on it, the map of the locations and the arrows of the stage. "
             "The saved .bin files, reference images and snapshots stay as they were scanned.")


def view_flip(cfg) -> tuple[bool, bool]:
    """Left to right, top to bottom."""
    d = cfg["display"]
    return bool(d.get("flip_x")), bool(d.get("flip_y"))


class _HexEdit(QtWidgets.QLineEdit):
    """The hex code of an own colour, in a menu. Enter with a part of a code marks it as wrong; the menu, which would close, does not get the key."""

    def __init__(self):
        super().__init__()
        self.setPlaceholderText("#rrggbb")
        self.setAccessibleName("Hex code of an own colour")
        self.setToolTip("Hex code of a colour of your own: # and two digits each for red, green and blue. Press Enter to use it")
        self.setValidator(QtGui.QRegularExpressionValidator(HEX, self))
        self.textChanged.connect(lambda: theme.set_error(self, False))

    def keyPressEvent(self, ev):
        super().keyPressEvent(ev)
        if ev.key() in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter):
            if not self.hasAcceptableInput():
                theme.set_error(self, True)
            ev.accept()


class _DrawBox(pg.ViewBox):
    """The image area. While a shape is chosen, a left drag draws it instead of moving the view.
    A polygon is clicked corner by corner: double click finishes it, right click takes the last corner
    back; dragging moves the view as usual. An "outline" is the same, or it is drawn in one stroke."""

    drawn = QtCore.Signal(str, float, float, float, float)  # shape, start x, y, end x, y
    polygon_drawn = QtCore.Signal(object)  # [(x, y), ...]

    aspect = 1.0  # width / height of an image pixel on the screen

    def __init__(self):
        super().__init__()
        self.shape_to_draw = None
        self.on_drag = None  # (start, now, whether it has ended) of a left drag, both as QPointF: instead of moving the view
        self._outline = None
        self._corners: list[tuple] = []

    def set_shape(self, shape):
        self.shape_to_draw = shape
        self._corners = []
        self._clear()
        self.setCursor(QtCore.Qt.CursorShape.CrossCursor if shape else QtCore.Qt.CursorShape.ArrowCursor)

    def _clear(self):
        if self._outline is not None:
            self.removeItem(self._outline)
            self._outline = None

    def mouseClickEvent(self, ev):
        left = ev.button() == QtCore.Qt.MouseButton.LeftButton
        right = ev.button() == QtCore.Qt.MouseButton.RightButton
        if self.shape_to_draw not in ("polygon", "outline") or not (left or right and self._corners):
            return super().mouseClickEvent(ev)
        ev.accept()
        p = self.mapToView(ev.pos())
        if right:
            self._corners.pop()
        elif ev.double():  # its first click has already set the last corner
            self._finish_polygon()
            return
        else:
            self._corners.append((p.x(), p.y()))
        self._draw_polygon(p)

    def _finish_polygon(self):
        corners, self._corners = self._corners, []
        self._clear()
        self.polygon_drawn.emit(corners)

    def mouse_moved(self, scene_pos):
        if self._corners:
            self._draw_polygon(self.mapSceneToView(scene_pos))

    def _draw_polygon(self, mouse):
        """The corners so far, with a line to the mouse."""
        self._clear()
        if not self._corners:
            return
        path = QtGui.QPainterPath(QtCore.QPointF(*self._corners[0]))
        for c in self._corners[1:]:
            path.lineTo(*c)
        path.lineTo(mouse)
        self._outline = QtWidgets.QGraphicsPathItem(path)
        self._outline.setPen(pg.mkPen(theme.current().accent, width=2))
        self.addItem(self._outline, ignoreBounds=True)

    def mouseDragEvent(self, ev, axis=None):
        drags = self.on_drag is not None and self.shape_to_draw is None
        if self.shape_to_draw in (None, "polygon") and not drags or ev.button() != QtCore.Qt.MouseButton.LeftButton:
            return super().mouseDragEvent(ev, axis)
        ev.accept()
        a, b = self.mapToView(ev.buttonDownPos()), self.mapToView(ev.pos())
        if drags:
            self.on_drag(a, b, ev.isFinish())
            return
        if self.shape_to_draw == "outline":
            self._corners += [(a.x(), a.y())] * ev.isStart() + [(b.x(), b.y())]
            if ev.isFinish():
                self._finish_polygon()
            else:
                self._draw_polygon(b)
            return
        self._clear()
        if ev.isFinish():
            self.drawn.emit(self.shape_to_draw, a.x(), a.y(), b.x(), b.y())
            return
        if self.shape_to_draw == "circle":
            k = self.aspect
            r = float(np.hypot(b.x() - a.x(), (b.y() - a.y()) / k))
            self._outline = QtWidgets.QGraphicsEllipseItem(a.x() - r, a.y() - r * k, 2 * r, 2 * r * k)
        else:
            self._outline = QtWidgets.QGraphicsRectItem(QtCore.QRectF(a, b).normalized())
        self._outline.setPen(pg.mkPen(theme.current().accent, width=2))
        self.addItem(self._outline, ignoreBounds=True)


def _countable(image) -> bool:
    return image.dtype.kind in "iu" and image.dtype.itemsize <= 2 and image.size > 0


def _counts(image) -> tuple[int, np.ndarray]:
    """The lowest value of a _countable image, and how many pixels have it, the next one, and so on."""
    v = image.ravel().astype(np.intp)
    low = int(v.min())
    return low, np.bincount(v - low)


def limits_of(image, shares) -> tuple[float, float]:
    """np.percentile(image, shares), which would sort the values: whole numbers are only counted."""
    if not _countable(image):
        return tuple(map(float, np.percentile(image, shares)))
    low, counts = _counts(image)
    up_to = np.cumsum(counts)

    def nth(k):
        return low + int(np.searchsorted(up_to, k, side="right"))
    out = []
    for share in shares:
        at = share / 100 * (image.size - 1)
        k = int(at)
        a = nth(k)
        out.append(float(a + (nth(min(k + 1, image.size - 1)) - a) * (at - k)))
    return tuple(out)


def part_of(roi, sensor):
    """roi as a tuple, or None when it is the whole sensor (or not known)."""
    return None if roi is None or tuple(roi) == (0, 0, *sensor) else tuple(roi)


class _RoundRoi(pg.EllipseROI):
    """A circle also where pixels are not shown as squares: its handle keeps the proportions."""

    def _addHandles(self):
        self.addScaleHandle([0.5 * 2 ** -0.5 + 0.5] * 2, [0.5, 0.5], lockAspect=True)


class _PolygonRoi(pg.PolyLineROI):
    """A click on an edge adds a corner, but not the second one of a double click. pyqtgraph also takes clicks inside for one on an edge, which would bend the
    outline to there."""

    NEAR = 6  # pixels on the screen
    MANY, SMALL = 12, 2  # with more corners than that, those of a cell, they are smaller: they would hide the cell

    def setPoints(self, points, closed=None):
        self.handleSize = self.SMALL if len(points) > self.MANY else self.handleSize
        super().setPoints(points, closed)

    def segmentClicked(self, segment, ev=None, pos=None):
        if ev.double():
            return
        def on_screen(at):
            at = self.mapToScene(at)
            return np.array((at.x(), at.y()))
        pos = segment.mapToParent(ev.pos())
        here, far = on_screen(pos), []
        for s in self.segments:
            a, b = (on_screen(h["item"].pos()) for h in s.handles)
            along = np.clip(np.dot(here - a, b - a) / max(np.dot(b - a, b - a), 1e-9), 0, 1)
            far.append(np.hypot(*(a + along * (b - a) - here)))
        nearest = int(np.argmin(far))
        if far[nearest] <= self.NEAR:
            super().segmentClicked(self.segments[nearest], None, pos)


class RoiThumbnail(QtWidgets.QWidget):
    """Small map of the whole sensor with the recorded region on it, always in grey: the region is the same
    for every channel. One for all images of a page (feed_from), or in the corner of a single image.

    The region shows the current image; around it, dimmed, is the last full-frame image if there was
    one."""

    SIDE = 130

    def __init__(self, sensor=(1, 1), parent=None, words="The recorded region on the whole sensor, the same for all channels"):
        super().__init__(parent)
        self.setToolTip(words)
        self.sensor, self.roi, self.aspect = (1, 1), None, 1.0
        self.flip = (False, False)
        self._inset = self._full = None  # QImage, 8 bit grey
        self._t = 0.0
        self.set_roi(None, sensor)

    def set_flip(self, left_right, top_bottom):
        self.flip = (bool(left_right), bool(top_bottom))
        self.update()

    def feed_from(self, panel, panels):
        """Show the image of this one of the panels."""
        if panel.thumb is self:
            return
        for p in panels:
            p.thumb = self if p is panel else None
        panel.draw_thumb()

    def clear(self):
        """Forget the images (another recording)."""
        self._inset = self._full = None
        self.update()

    def set_roi(self, roi, sensor, aspect: float = 1.0):
        """roi: [x0, y0, width, height] on the sensor, None for the whole sensor. aspect: as of the images."""
        roi, sensor = part_of(roi, sensor), tuple(sensor)
        if (roi, sensor, aspect) == (self.roi, self.sensor, self.aspect) and self.width() == self.minimumWidth() > 1:
            return
        self.sensor, self.roi, self.aspect, self._inset, self._t = sensor, roi, aspect, None, 0.0
        w, h = sensor[0], sensor[1] / aspect
        k = self.SIDE / max(w, h)
        self.setFixedSize(max(1, round(w * k)), max(1, round(h * k)))
        self.update()

    def due(self) -> bool:
        """At most two new images per second."""
        return time.perf_counter() - self._t > 0.5

    def set_image(self, frame, levels, full: bool, gamma: float = 1.0):
        self._t = time.perf_counter()
        step = max(1, max(frame.shape) // (2 * self.SIDE))
        lo, hi = levels
        v = np.clip((np.asarray(frame[::step, ::step], dtype=np.float32) - lo) / max(hi - lo, 1e-9), 0, 1)
        v = np.ascontiguousarray((v ** gamma * 255).astype(np.uint8))
        h, w = v.shape
        img = QtGui.QImage(v.data, w, h, w, QtGui.QImage.Format.Format_Grayscale8).copy()
        if full:
            self._full = img
        else:
            self._inset = img
        self.update()

    def paintEvent(self, _ev):
        t = theme.current()
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        area = QtCore.QRectF(self.rect())
        p.fillRect(area, pg.mkColor(t.panel))
        p.save()
        p.translate(area.width() * self.flip[0], area.height() * self.flip[1])
        p.scale(-1 if self.flip[0] else 1, -1 if self.flip[1] else 1)
        if self._full is not None:
            p.setOpacity(1.0 if self.roi is None else 0.45)
            p.drawImage(area, self._full)
            p.setOpacity(1.0)
        if self.roi is not None:
            kx, ky = area.width() / self.sensor[0], area.height() / self.sensor[1]
            x, y, w, h = self.roi
            box = QtCore.QRectF(x * kx, y * ky, w * kx, h * ky)
            if self._inset is not None:
                p.drawImage(box, self._inset)
            p.setPen(pg.mkPen(t.accent, width=1))
            p.drawRect(box)
        p.restore()
        p.setPen(pg.mkPen(t.text2, width=1))
        p.drawRect(area.adjusted(0, 0, -1, -1))


class _Scale:
    """What the contrast of one kind of image looks like, and the user's present choice of it."""

    def __init__(self, full, bounds, gap):
        self.full = full  # shown by "Full range" and at the start
        self.bounds = bounds  # the handles stay inside
        self.gap = gap  # smallest distance from black to white
        self.levels = full
        self.auto = self.zoom = False


class _Follower:
    """Auto contrast. The image follows the limits of its frames (aim), averaged a little against flicker. The limits drawn in the
    histogram (drawn) stand still until they are off by more than a share of its axis, then they glide there."""

    SMOOTH_S = 0.5  # the limits of single frames are averaged over about this time
    GLIDE_S = 0.35
    HOLD = 0.08  # share of the axis of the histogram

    def __init__(self):
        self.reset()

    def reset(self):
        """The next limits are taken as they are."""
        self.drawn = self.aim = self.target = None
        self.moving = False

    def start(self, lo, hi):
        self.drawn = self.aim = self.target = np.array((lo, hi), dtype=float)
        self.moving = False

    def step(self, dt: float, axis: float, hold: bool = False) -> bool:
        """Go on by dt seconds. axis: length of the axis of the histogram; hold: the drawn limits must not move now.
        False once nothing would change any more."""
        self.aim = self.aim + (self.target - self.aim) * (1 - np.exp(-dt / self.SMOOTH_S))
        self.moving = np.abs(self.aim - self.drawn).max() > (0.002 if self.moving else self.HOLD) * axis
        if self.moving and not hold:
            self.drawn = self.drawn + (self.aim - self.drawn) * (1 - np.exp(-dt / self.GLIDE_S))
        return bool(self.moving or np.abs(self.target - self.aim).max() > 0.01 * np.ptp(self.aim))


class _Image(pg.ImageItem):
    """Images of the two-photon can be below 0 (int16). For those pyqtgraph has only its slow way, twice as slow as for counts from 0:
    so it gets the image and its limits, both shifted by the same number."""

    def render(self):
        image, levels = self.image, self.levels
        if image is None or image.dtype != np.int16 or levels is None:
            return super().render()
        self.image, self.levels = image.view(np.uint16) ^ np.uint16(0x8000), np.asarray(levels, float) + 0x8000
        try:
            super().render()
        finally:
            self.image, self.levels = image, levels


class _LutItem(pg.HistogramLUTItem):
    """The histogram with its colour bar; the colours follow the gamma curve between the two limits."""

    gamma = 1.0
    cmap = None
    STOPS = 17  # of the bar; pyqtgraph makes a movable tick for each, and 256 of them slowed the opening of a window
    BLEND_S = 0.3  # the heights follow new images over about this time
    COUNTED_S = 0.1  # not every image is counted, the last one always is

    _counted, _waits = 0.0, False

    def __init__(self, *args, **kwargs):
        self._bins = None  # first value, width of a bin, number of bins
        self._heights = self._new = None
        super().__init__(*args, **kwargs)
        self.vb.setMouseEnabled(False, False)  # the axis shows all values, or with the zoom button the limits
        self.vb.setMenuEnabled(False)
        if self.orientation == "vertical":  # the highest bin is 1
            self.vb.setXRange(-1.05, 0, padding=0)
        else:
            self.vb.setYRange(0, 1.05, padding=0)

    def set_gamma(self, gamma):
        self.gamma = float(gamma)
        self.gradientChanged()

    def set_colormap(self, cmap: pg.ColorMap):
        """The image gets all its colours, the bar beside it only STOPS of them."""
        self.cmap = cmap
        if len(cmap.pos) > self.STOPS:
            at = np.linspace(0, 1, self.STOPS)
            cmap = pg.ColorMap(at, cmap.map(at, mode="byte"))
        self.gradient.setColorMap(cmap)
        self.gradient.showTicks(False)

    def set_axis(self, lo, hi, whole_numbers):
        """The values from lo to hi, in bins that are the same for every image: otherwise the curve would jump."""
        self.setHistogramRange(lo, hi, padding=0.02)
        width = max(1, int(np.ceil((hi - lo) / 500))) if whole_numbers else (hi - lo) / 300
        first = np.floor(lo) if whole_numbers else lo
        self._bins = (first, width, int(np.ceil((hi - first) / width)) + 1)
        self._heights = None
        self.imageChanged()

    @QtCore.Slot()
    def imageChanged(self, autoLevel=False, autoRange=False):
        """Only the curve: the limits are set by the panel."""
        self._waits = self._heights is not None and time.perf_counter() - self._counted < self.COUNTED_S
        if not self._waits:
            self._count()

    def _count(self):
        self._counted, self._waits = time.perf_counter(), False
        item = self.imageItem()
        if item is None or item.image is None or self._bins is None:
            return
        first, width, n = self._bins
        v = item.image
        step = max(1, int(np.sqrt(v.size / 100_000)))
        v = v[::step, ::step]
        if _countable(v) and isinstance(width, int):
            low, pixels = _counts(v)
            at = (np.arange(len(pixels)) + low - int(first)) // width
        else:
            at, pixels = np.floor((v.astype(np.float32) - first) / width).ravel(), None
        inside = (at >= 0) & (at < n)
        h = np.bincount(at[inside].astype(np.intp), None if pixels is None else pixels[inside], minlength=n).astype(float)
        self._new = h / max(h.max(), 1)
        if self._heights is None:
            self.blend(np.inf)

    def blend(self, dt: float) -> bool:
        """Go on by dt seconds towards the histogram of the newest image. False once it is reached."""
        if self._waits and time.perf_counter() - self._counted >= self.COUNTED_S:
            self._count()
        if self._new is None or self._heights is self._new:
            return self._waits
        if self._heights is None or np.abs(self._new - self._heights).max() < 0.01:
            self._heights = self._new
        else:
            self._heights = self._heights + (self._new - self._heights) * (1 - np.exp(-dt / self.BLEND_S))
        first, width, n = self._bins
        self.plot.setData(first + (np.arange(n) + 0.5) * width, self._heights)
        return self._waits or self._heights is not self._new

    def clear_curve(self):
        self._waits = False
        self._heights = self._new = None
        self.plot.setData([], [])

    def _setImageLookupTable(self):
        if self.gamma == 1.0:
            return super()._setImageLookupTable()
        self.imageItem().setLookupTable(self.getLookupTable)

    def getLookupTable(self, img=None, n=None, alpha=None):
        if self.cmap is None:
            return super().getLookupTable(img, n, alpha)
        if self.lut is None:
            if self.gamma == 1.0:
                self.lut = self.cmap.getLookupTable(0, 1, 256)  # with more, pyqtgraph draws an image in another way that takes longer
            else:  # fine steps: a low gamma stretches the dark end
                at = np.linspace(0, 1, 4096) ** self.gamma
                self.lut = self.cmap.getLookupTable(0, 1, 1024)[np.rint(at * 1023).astype(int)]
        return self.lut


class _GammaCurve(pg.GraphicsObject):
    """The curve from black to white over the histogram, with a handle in the middle that sets the gamma.

    Along the values the curve follows the histogram; brightness goes up, or to the right if the histogram is vertical."""

    LIMITS = (0.1, 5.0)
    changed = QtCore.Signal(float)
    finished = QtCore.Signal()

    def __init__(self, vb, vertical=False):
        super().__init__(vb)
        self.vb = vb
        self.vertical = vertical
        self.gamma, self.levels = 1.0, (0.0, 1.0)
        self._hover = False
        self.setZValue(1000)  # above the contrast region, which would take the drag
        self.setCursor(QtCore.Qt.CursorShape.SizeHorCursor if vertical else QtCore.Qt.CursorShape.SizeVerCursor)
        vb.sigRangeChanged.connect(self._moved)
        vb.sigResized.connect(self._moved)
        self._say()

    def _moved(self, *_):
        self.prepareGeometryChange()
        self.update()

    def set(self, gamma=None, levels=None):
        if gamma is not None:
            self.gamma = float(gamma)
            self._say()
        if levels is not None:
            self.levels = levels
        self._moved()

    def _say(self):
        more, less = ("right", "left") if self.vertical else ("up", "down")
        self.setToolTip(f"Gamma {self.gamma:.2f}. Drag {more} to brighten dark parts, {less} to darken them; "
                        "double click for 1 (straight). Display only.")

    def _along(self, value):
        """Place of a value on the axis of the histogram."""
        if self.vertical:
            return self.vb.mapFromView(QtCore.QPointF(0, value)).y()
        return self.vb.mapFromView(QtCore.QPointF(value, 0)).x()

    def _point(self, along, share) -> QtCore.QPointF:
        r = self.vb.rect()
        if self.vertical:
            return QtCore.QPointF(4 + share * (r.width() - 8), along)
        return QtCore.QPointF(along, r.height() - 4 - share * (r.height() - 8))

    def handle(self) -> QtCore.QPointF:
        return self._point((self._along(self.levels[0]) + self._along(self.levels[1])) / 2, 0.5 ** self.gamma)

    def _room(self) -> bool:
        """Between limits that are close together there is no handle: it would cover them."""
        return abs(self._along(self.levels[1]) - self._along(self.levels[0])) > 40

    def boundingRect(self):
        return self.vb.rect()

    def shape(self):
        """Only the handle takes the mouse; around it the limits can be dragged as before."""
        p = QtGui.QPainterPath()
        if self._room():
            p.addEllipse(self.handle(), 9, 9)
        return p

    def paint(self, p, *_):
        t = theme.current()
        x0, x1 = self._along(self.levels[0]), self._along(self.levels[1])
        s = np.linspace(0, 1, 65)
        curve = QtGui.QPolygonF([self._point(x0 + a * (x1 - x0), b) for a, b in zip(s, s ** self.gamma)])
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setClipRect(self.vb.rect())
        p.setPen(pg.mkPen(t.text, width=1.5))
        p.drawPolyline(curve)
        if not self._room():
            return
        p.setBrush(pg.mkBrush(t.accent if self._hover else t.panel))
        p.drawEllipse(self.handle(), 5, 5)

    def hoverEvent(self, ev):
        on = not ev.isExit() and ev.acceptDrags(QtCore.Qt.MouseButton.LeftButton)
        if on:
            ev.acceptClicks(QtCore.Qt.MouseButton.LeftButton)
        if on != self._hover:
            self._hover = on
            self.update()

    def mouseDragEvent(self, ev):
        if ev.button() != QtCore.Qt.MouseButton.LeftButton:
            return ev.ignore()
        ev.accept()
        r = self.vb.rect()
        share = (ev.pos().x() - 4) / (r.width() - 8) if self.vertical else \
            (r.height() - 4 - ev.pos().y()) / (r.height() - 8)
        share = float(np.clip(share, 0.001, 0.999))
        self.changed.emit(float(np.clip(np.log(share) / np.log(0.5), *self.LIMITS)))
        if ev.isFinish():
            self.finished.emit()

    def mouseClickEvent(self, ev):
        if ev.button() != QtCore.Qt.MouseButton.LeftButton:
            return ev.ignore()
        ev.accept()
        if ev.double():
            self.changed.emit(1.0)
            self.finished.emit()


def transform(placed) -> QtGui.QTransform:
    """Of five numbers as in engine/coregister.py."""
    p, q, x, y, mirrored = (float(v) for v in placed)
    side = -1 if mirrored else 1
    return QtGui.QTransform(side * p, side * q, -q, p, x, y)


class ImagePanel(QtWidgets.QWidget):
    """Shows frames placed at their sensor position (so overlays are in sensor pixels).

    Contrast, at the start Auto contrast with the whole axis (histogram, colour and buttons in a strip under the image, or with vertical_lut=True in a column to its
    right, which leaves a low and wide panel more height for the image): black to white is 0 to the sensor maximum. The histogram always
    shows all possible values, or with the zoom button the part around the limits.
    With "Auto contrast" the image follows its own brightness, the limits in the histogram only larger changes (_Follower); dragging a handle of the histogram switches it off and sets the
    contrast by hand. "Full range" goes back. The curve over the histogram
    shows how brightness follows the values; its handle sets the gamma (black and white stay where they are).
    A float image is ΔF/F (baseline 1); it has limits of its own, and those of the counts come back after it.

    set_region(): the view is filled with the recorded region. Where it lies on the sensor is shown by a
    RoiThumbnail: the page's own one (feed_from), or with corner_thumbnail=True one in the corner of this
    image. set_channel(): name and pseudocolour, also of the histogram bar.

    Signals: clicked(x, y) in sensor pixels; roi_drawn(shape, x0, y0, x1, y1) and polygon_drawn(corners)
    after start_drawing();
    color_chosen(channel, colour); flyback_wanted(on) of the button that offer_flyback() shows; flip_wanted(left to right, top to bottom) of those of offer_flips().
    """

    clicked = QtCore.Signal(float, float)
    roi_drawn = QtCore.Signal(str, float, float, float, float)
    polygon_drawn = QtCore.Signal(object)
    color_chosen = QtCore.Signal(str, str)
    flyback_wanted = QtCore.Signal(bool)
    flip_wanted = QtCore.Signal(bool, bool)

    PLAIN = False  # True, for live images whose contrast is changed all the time: a low histogram around the limits, their values in numbers, and Auto to the brightest pixel

    def __init__(self, title: str, sensor_size=(2048, 2048), parent=None, corner_thumbnail=False,
                 vertical_lut=False, kind="counts"):
        super().__init__(parent)
        self.sensor_size = sensor_size
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        top = QtWidgets.QHBoxLayout()
        self.title = QtWidgets.QLabel(title)
        self.info = QtWidgets.QLabel("")
        self.info.setProperty("kind", "numbers")
        self.auto = QtWidgets.QCheckBox("Auto" if self.PLAIN else "Auto contrast")
        self.auto.clicked.connect(self._auto_clicked)
        self.full_btn = QtWidgets.QPushButton("Full range")
        self.full_btn.clicked.connect(self.full_range)
        self.zoom_btn = theme.icon_button("zoom-to-limits", "Zoom the histogram to the limits. Off: it shows all values",
                                          self._zoom_clicked)
        self.zoom_btn.setCheckable(True)
        self.flipped = theme.label("View flipped")
        self.flipped.hide()
        top.addWidget(self.title)
        top.addWidget(self.flipped)
        top.addWidget(self.info, 1)
        self.title_row = top  # a page can add buttons to it
        self.flyback_btn = self._small_button("flyback", "Show the flyback lines")
        self.flyback_btn.clicked.connect(self.flyback_wanted)
        self.flip_btns: tuple = ()  # offer_flips()
        self.channel, self.color = "", ""
        self.color_btn = QtWidgets.QPushButton()
        self.color_btn.setAccessibleName("Image colour")
        menu = QtWidgets.QMenu(self.color_btn)
        for name, (words, _rgb) in theme.PSEUDOCOLORS.items():
            menu.addAction(theme.swatch(name), words, lambda n=name: self.color_chosen.emit(self.channel, n))
        self.hex_edit = _HexEdit()
        self.hex_edit.returnPressed.connect(self._hex_entered)
        line = QtWidgets.QWidget()
        lay_hex = QtWidgets.QHBoxLayout(line)
        lay_hex.setContentsMargins(theme.SIZE["gap"], 4, theme.SIZE["gap"], 4)
        lay_hex.addWidget(QtWidgets.QLabel("Hex"))
        lay_hex.addWidget(self.hex_edit, 1)
        action = QtWidgets.QWidgetAction(menu)
        action.setDefaultWidget(line)
        menu.addAction(action)
        menu.aboutToShow.connect(self._show_hex)
        menu.addSeparator()
        menu.addAction("Other colour…", self._other_color)
        self.color_btn.setMenu(menu)
        lay.addLayout(top)
        self.glw = pg.GraphicsLayoutWidget()
        self.vb = _DrawBox()
        self.vb.drawn.connect(self.roi_drawn)
        self.vb.polygon_drawn.connect(self.polygon_drawn)
        self.glw.addItem(self.vb, row=1, col=0)  # above it: set_mark
        self.vb.scene().sigMouseMoved.connect(self.vb.mouse_moved)
        self.vb.setAspectLocked(True)
        self.vb.invertY(True)
        self.img = _Image()
        self.vb.addItem(self.img)
        self.mark = None  # set_mark
        self._mark_words = None
        self.flip = (False, False)
        self._lies = None  # lay()
        self._shown_in = self.vb  # another panel's after lay_over
        # contrast: a low strip under the image, so that the image keeps the whole width, or a column beside it
        self.vertical_lut = vertical_lut
        self.hist = _LutItem(image=self.img, orientation="vertical" if vertical_lut else "horizontal",
                             gradientPosition="right" if vertical_lut else "bottom")
        self.hist_view = pg.GraphicsLayoutWidget()
        self.hist_view.addItem(self.hist)
        controls = QtWidgets.QVBoxLayout()
        range_row = QtWidgets.QHBoxLayout()
        range_row.setSpacing(4)
        range_row.addWidget(self.full_btn, 1)
        range_row.addWidget(self.zoom_btn)
        if vertical_lut:
            self.hist.vb.setFixedWidth(62)
            self.hist_view.ci.layout.setContentsMargins(0, 4, 0, 4)
            self.hist_view.setFixedWidth(120)
            controls.setSpacing(theme.SIZE["gap"])
            controls.addWidget(self.color_btn)
            controls.addWidget(self.hist_view, 1)
            controls.addLayout(range_row)
            controls.addWidget(self.auto)
        elif self.PLAIN:
            controls = self._plain_strip()
        else:
            self.hist.vb.setFixedHeight(48)
            self.hist_view.ci.layout.setContentsMargins(4, 0, 4, 0)
            self.hist_view.setFixedHeight(92)
            controls.setSpacing(0)  # one column, as high as the strip
            controls.addWidget(self.color_btn)
            controls.addStretch(1)
            controls.addLayout(range_row)
            controls.addStretch(1)
            controls.addWidget(self.auto)
        g = self.hist.gradient  # the bar only shows the colours; they are chosen with the colour button
        g.allowAdd = False
        g.showMenu = lambda _ev: None
        t = theme.current()  # histogram in the style's colours instead of pyqtgraph's own
        fill = pg.mkColor(t.accent)
        fill.setAlpha(60)
        self.hist.plot.setPen(pg.mkPen(t.text2))
        self.hist.plot.setBrush(fill)
        self.hist.region.setBrush(pg.mkBrush(None))  # only the two limits, no shaded area between them
        self.hist.region.setHoverBrush(pg.mkBrush(None))
        for line in self.hist.region.lines:
            line.setPen(pg.mkPen(t.accent, width=2))
            line.setHoverPen(pg.mkPen(t.text, width=2))
        self.curve = _GammaCurve(self.hist.vb, vertical_lut)
        self.curve.changed.connect(self.set_gamma)
        self.curve.finished.connect(self.draw_thumb)
        self.curve.setVisible(not self.PLAIN)
        top_count = float(MAX_COUNTS)
        self._scales = {"counts": _Scale((0.0, top_count), (0.0, top_count), 1.0),
                        "int16": _Scale((0.0, 32767.0), (-4000.0, 32767.0), 1.0),  # two-photon: can be below 0
                        "bytes": _Scale((0.0, 255.0), (0.0, 255.0), 1.0),  # behaviour camera
                        "dff": _Scale((0.9, 1.1), (0.0, 3.0), 0.001)}
        if self.PLAIN:
            for s in self._scales.values():
                s.zoom = True
            self.zoom_btn.setChecked(True)
        self._scales["counts"].auto = self._scales["int16"].auto = self._scales["bytes"].auto = True  # signals are a small part of the range
        self.kind = kind
        self._follower = _Follower()
        self._axis = self._axis_aim = None
        self._stepped = 0.0
        self._settle = QtCore.QTimer(self)  # finishes the movement when no more frames come, for example in a paused playback
        self._settle.setSingleShot(True)
        self._settle.setInterval(50)
        self._settle.timeout.connect(self._settled_more)
        self._use_scale()
        self._frame, self._rect, self._step = None, None, 1  # newest frame in full, its place on the sensor
        self._skip = 0  # its first lines that are not part of the image, see show_frame
        self._levels = (0.0, float(MAX_COUNTS))
        self._dragged = False
        values = self._values_row() if self.PLAIN else None
        self.hist.region.sigRegionChanged.connect(self._region_changed)
        self.hist.region.sigRegionChangeFinished.connect(self._region_finished)
        self.full_range()
        self.auto.setChecked(self._scale.auto)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(theme.SIZE["gap"])
        row.addWidget(self.glw if vertical_lut else self.hist_view, 1)
        row.addLayout(controls)
        if not vertical_lut:
            lay.addWidget(self.glw, 1)
        lay.addLayout(row, int(vertical_lut))
        if self.PLAIN:
            lay.addLayout(values)
        self.sensor_rect = QtWidgets.QGraphicsRectItem(0, 0, *sensor_size)
        self.sensor_rect.setPen(pg.mkPen(theme.current().idle, width=1, style=QtCore.Qt.PenStyle.DotLine))
        self.vb.addItem(self.sensor_rect)
        self.region = None  # recorded region in sensor pixels, None = the whole sensor
        self.field = None  # set_field
        self.corner = self.thumb = None  # thumb: gets the frames of this panel
        if corner_thumbnail:
            self.corner = self.thumb = RoiThumbnail(sensor_size, self.glw)
            self.corner.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self.corner.hide()
            self.vb.sigResized.connect(self._place_corner)
            self.vb.scene().sigMouseMoved.connect(self._show_corner)
        self.draw_roi = None
        self.overlays, self._following, self.followed = [], [], 0  # set_targets(), follow()
        self.twice = False  # whether the last click was the second one of a double click
        self.aim = pg.ScatterPlotItem(size=18, pen=pg.mkPen(theme.current().accent, width=2), brush=None,
                                      symbol="o")
        self.vb.addItem(self.aim)
        self.vb.setRange(QtCore.QRectF(0, 0, *sensor_size))
        self.vb.scene().sigMouseClicked.connect(self._on_click)
        self._frame_rect = None  # where the image item is, and its size
        self.vb.sigRangeChanged.connect(self._view_changed)
        self.vb.sigResized.connect(self._view_changed)
        self.reset = ResetView(self._fit)
        self.reset.add(self.glw, self.vb)
        self.set_color("grey")

    def _plain_strip(self) -> QtWidgets.QHBoxLayout:
        """Only the histogram with the two limits. Its axis is not needed, because the values of the limits stand below it."""
        for part in (self.hist.axis, self.hist.gradient):
            self.hist.layout.removeItem(part)
            part.hide()
        self.hist.vb.setFixedHeight(40)
        self.hist_view.ci.layout.setContentsMargins(0, 2, 0, 2)
        self.hist_view.setFixedHeight(46)
        for w in (self.zoom_btn, self.color_btn):  # the histogram always follows the limits; the colour is chosen in the settings
            w.setParent(self)
            w.hide()
        controls = QtWidgets.QHBoxLayout()
        controls.setSpacing(theme.SIZE["gap"])
        controls.addWidget(self.auto)
        controls.addWidget(self.full_btn)
        return controls

    def _values_row(self) -> QtWidgets.QHBoxLayout:
        self.black, self.white = theme.label("", "numbers"), theme.label("", "numbers")
        self.black.setToolTip("Pixels with this value or less are black. Drag the left line in the histogram to change it")
        self.white.setToolTip("Pixels with this value or more have the full colour. Drag the right line in the histogram to change it")
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.black)
        row.addStretch(1)
        row.addWidget(self.white)
        self._say_values()
        return row

    def _say_values(self) -> None:
        if not self.PLAIN:
            return
        for label, words, v in zip((self.black, self.white), ("Black", "White"), self._levels):
            text = f"{words} {v:.2f}" if self.kind == "dff" else f"{words} {v:,.0f}"
            if label.text() != text:
                label.setText(text)

    def _small_button(self, icon: str, name: str) -> QtWidgets.QToolButton:
        """At the end of the title, hidden. As small as the copy button of a stack ID: the row stays as high as its text."""
        b = QtWidgets.QToolButton()
        b.setAutoRaise(True)
        b.setCheckable(True)
        b.setIcon(theme.own_icon(icon))
        b.setIconSize(QtCore.QSize(theme.SIZE["icon"], theme.SIZE["icon"]))
        b.setFixedSize(theme.SIZE["icon"] + 8, theme.SIZE["icon"] + 8)
        b.setAccessibleName(name)
        b.hide()
        self.title_row.addWidget(b)
        return b

    def offer_flips(self) -> None:
        """Buttons that turn the view over, for a camera that sees the brain in a mirror."""
        self.flip_btns = tuple(self._small_button(f"flip-{way}", f"Flip {words}") for way, words in (("horizontal", "left to right"), ("vertical", "top to bottom")))
        for b, words in zip(self.flip_btns, ("left to right", "top to bottom")):
            b.setToolTip(f"Flip {words}. Highlighted: shown the other way round than recorded.\nOnly the view: the files and the traces stay as they are")
            b.clicked.connect(lambda _on: self.flip_wanted.emit(*(x.isChecked() for x in self.flip_btns)))
            b.show()

    def offer_flyback(self, lines: int, on: bool = False):
        """The button that shows the lines in which the galvo flies back, which are otherwise left out. lines 0: no button."""
        self.flyback_btn.setVisible(lines > 0)
        self.flyback_btn.setChecked(on)
        self.flyback_btn.setToolTip(f"Show the {lines} lines at the top of every frame in which the galvo flies back. Off: they are left out of "
                                    "the image. Display only: the files always have them.")

    def set_sensor_size(self, width, height):
        self.sensor_size = (width, height)
        self.sensor_rect.setRect(0, 0, width, height)
        self._fit()

    @property
    def aspect(self) -> float:
        return self.vb.aspect

    def set_aspect(self, aspect: float):
        """Width / height of an image pixel on the screen. Only how it looks: all places stay in image pixels."""
        if aspect != self.vb.aspect:
            self.vb.aspect = aspect
            self.vb.setAspectLocked(True, aspect)
            self._fit()

    def set_flip(self, left_right: bool, top_bottom: bool, marked=None):
        """Show the image mirrored. Only how it looks: the frames and all places stay in image pixels. marked: which of the buttons are highlighted, if lay() flips it as well."""
        self.flip = (bool(left_right), bool(top_bottom))
        for b, on in zip(self.flip_btns, marked or self.flip):
            b.setChecked(on)
        self.vb.invertX(self.flip[0])
        self.vb.invertY(not self.flip[1])  # rows are counted from the top
        self._say_view()
        if self.corner is not None:
            self.corner.set_flip(*self.flip)
        self._place_labels()

    def lay(self, lies):
        """Show the image of another camera as that of the first one lies: its place there, five numbers as in engine/coregister.py. All places are those of the first
        one then. Only how it looks. None: as it was recorded."""
        if (None if lies is None else tuple(lies)) == self._lies:
            return
        self._lies = None if lies is None else tuple(lies)
        self._frame_rect = None
        self._say_view()
        if self._frame is not None:
            self._draw()

    def _say_view(self):
        words = " and ".join(w for w, on in zip(("left to right", "top to bottom"), self.flip) if on)
        said = [f"Flipped {words}. {FLIP_NOTE}"] if words else []
        if self._lies is not None:
            said.append("Turned, moved and mirrored so that it lies as the first channel. Only the view: the file has it as the camera sees it")
        self.flipped.setText("View aligned" if self._lies is not None else "View flipped")
        self.flipped.setToolTip("\n".join(said))
        self.flipped.setVisible(self._lies is not None or bool(said) and not self.flip_btns)  # the buttons say it

    def set_mark(self, words: str | None = None):
        """Grey words in the middle of a strip of their own above the image, which they never cover, in the font of the title.
        "": the empty strip, so that images side by side stay equally large; None: no strip."""
        if words == self._mark_words:
            return
        self._mark_words = words
        if self.mark is not None:
            self.glw.removeItem(self.mark)
            self.mark = None
        if words is not None:
            self.mark = pg.LabelItem(color=theme.current().text2)
            self.title.ensurePolished()
            self.mark.item.setFont(self.title.font())
            self.mark.setText(words or "&nbsp;")
            self.glw.addItem(self.mark, row=0, col=0)

    def set_field(self, field):
        """(x0, y0, width, height): all that can be seen, if that is less than the sensor_size."""
        self.field = tuple(field)
        self.sensor_rect.setRect(*self.field)

    def set_region(self, roi, keep_view: bool = False):
        """Fill the view with the recorded region [x0, y0, width, height] (None: the whole sensor). keep_view: not after a zoom by the user."""
        region = part_of(roi, self.sensor_size)
        if region != self.region:
            self.region = region
            if self.corner is not None:
                fx, fy, fw, fh = self.field or (0, 0, *self.sensor_size)
                x, y, w, h = region or (fx, fy, fw, fh)
                self.corner.set_roi((x - fx, y - fy, w, h), (fw, fh), self.aspect)
                self._place_corner()
            if not (keep_view and self.reset.changed):
                self._fit()

    def _fit(self):
        """The recorded region fills the view; the whole sensor while a new region is being drawn."""
        self.reset.clear()
        whole = self.region is None or self.draw_roi is not None
        self._show_corner()
        self.vb.setRange(QtCore.QRectF(*((self.field or (0, 0, *self.sensor_size)) if whole else self.region)), padding=0.02)

    def _show_corner(self, scene_pos=None):
        """Not while something is drawn, nor under the mouse: it would cover the image there."""
        c = self.corner
        if c is None:
            return
        under = scene_pos is not None and c.geometry().contains(self.glw.mapFromScene(scene_pos))
        c.setVisible(c.roi is not None and self.draw_roi is None and self.vb.shape_to_draw is None and not under)

    def _place_corner(self, *_):
        r = self.vb.sceneBoundingRect()
        at = self.glw.mapFromScene(r.bottomRight())
        self.corner.move(at.x() - self.corner.width() - 8, at.y() - self.corner.height() - 8)

    def start_drawing(self, shape):
        """Left drags on the image draw a "rect" or "circle", clicks a "polygon" (roi_drawn, polygon_drawn)."""
        self.vb.set_shape(shape)
        self._show_corner()

    def stop_drawing(self):
        self.vb.set_shape(None)
        self._show_corner()

    def lay_over(self, other: ImagePanel):
        """Show this image on top of the other panel's: their colours add up. Here only colour and contrast stay."""
        if self._shown_in is other.vb:
            return
        self.vb.removeItem(self.img)
        self.glw.hide()
        self._shown_in = other.vb
        other.vb.addItem(self.img)
        other.img.setZValue(-2)  # both under what is drawn on the image
        self.img.setZValue(-1)
        self.img.setCompositionMode(QtGui.QPainter.CompositionMode.CompositionMode_Plus)
        other.vb.sigRangeChanged.connect(self._view_changed)
        other.vb.sigResized.connect(self._view_changed)
        self._view_changed()

    def take_back(self):
        """Show the image in its own place again."""
        there = self._shown_in
        if there is self.vb:
            return
        there.sigRangeChanged.disconnect(self._view_changed)
        there.sigResized.disconnect(self._view_changed)
        there.removeItem(self.img)
        self.img.setCompositionMode(QtGui.QPainter.CompositionMode.CompositionMode_SourceOver)
        self.vb.addItem(self.img)
        self._shown_in = self.vb
        self.glw.show()
        self._view_changed()

    def put_image(self, layout=None):
        """Move the image into another layout, for example to use the width of several panels; None: back into the panel. Title,
        colour and contrast stay in the panel."""
        if layout is None:
            self.layout().insertWidget(1, self.glw, 1)
        else:
            layout.addWidget(self.glw, 1)

    def set_channel(self, suffix: str, color: str):
        self.channel = suffix
        self.set_color(color)

    def set_color(self, name: str):
        """Pseudocolour of the image and the bar under the histogram."""
        if name == self.color:
            return
        self.color = name
        self.hist.set_colormap(theme.colormap(name))
        self.color_btn.setIcon(theme.swatch(name))
        self.color_btn.setToolTip(f"Image colour: {theme.color_name(name)}. Display only, files keep the counts.")

    def _show_hex(self):
        """The code of the colour in use, if it is an own one."""
        own = self.color and self.color not in theme.PSEUDOCOLORS
        self.hex_edit.setText(QtGui.QColor(self.color).name() if own else "")
        theme.set_error(self.hex_edit, False)

    def _hex_entered(self):
        """Only a whole code gets here (HEX)."""
        self.color_btn.menu().close()
        self.color_chosen.emit(self.channel, QtGui.QColor("#" + self.hex_edit.text().strip().lstrip("#")).name())

    def _other_color(self):
        c = QtWidgets.QColorDialog.getColor(parent=self, title=f"Colour of {self.channel}")
        if c.isValid():
            self.color_chosen.emit(self.channel, c.name())

    def _on_click(self, ev):
        if ev.button() != QtCore.Qt.MouseButton.LeftButton:
            return
        p = self.vb.mapSceneToView(ev.scenePos())
        if 0 <= p.x() <= self.sensor_size[0] and 0 <= p.y() <= self.sensor_size[1]:
            self.twice = ev.double()
            self.clicked.emit(float(p.x()), float(p.y()))

    # ------------------------------------------------------------------ contrast
    def full_range(self):
        self.auto.setChecked(False)
        self._follower.reset()
        self._set_levels(*self._scale.full)
        self._place_axis()
        self.draw_thumb()

    def set_top_count(self, top: int) -> None:
        """The largest count that the camera can report: less than 16 bits allow, if it reads with fewer."""
        s, top = self._scales["counts"], float(top)
        if s.full[1] == top:
            return
        s.full, s.bounds, s.levels = (0.0, top), (0.0, top), (0.0, top)
        if self.kind == "counts":
            self._use_scale()
            self._follower.reset()
            self._set_levels(*s.levels)
            self._place_axis()

    def _use_scale(self):
        self._scale = s = self._scales[self.kind]
        lo, hi = s.bounds
        self.hist.region.setBounds((lo, hi))
        low, high = ("yMin", "yMax") if self.vertical_lut else ("xMin", "xMax")
        self.hist.vb.setLimits(**{low: lo - 0.03 * (hi - lo), high: hi + 0.03 * (hi - lo)})
        a, b = s.full
        words = f"{a:g} to {b:g} ΔF/F (baseline 1)" if self.kind == "dff" else \
            "0 to 32,767, the largest value of the digitizer" if self.kind == "int16" else \
            "0 to 255, the largest value of these images" if self.kind == "bytes" else \
            f"0 to {b:,.0f} counts, the largest value the camera can report"
        self.full_btn.setText(f"{a:g} to {b:g}" if self.kind == "dff" else "Full range")
        self.full_btn.setToolTip(f"Show {words}")
        self.auto.setToolTip("From the darkest to the brightest pixel. A few very bright ones make the image dark, which shows that the PMTs are on. "
                             "Off: the limits stay. Dragging one switches it off" if self.PLAIN else
                             f"Follow the brightness of the image. Off: {words}. Dragging a limit in the histogram switches it off too.")

    def _set_kind(self, kind):
        """Counts or ΔF/F: each keeps its own limits."""
        old = self._scale
        old.levels, old.auto, old.zoom = self._levels, self.auto.isChecked(), self.zoom_btn.isChecked()
        self.kind = kind
        self._use_scale()
        self.auto.setChecked(self._scale.auto)
        self.zoom_btn.setChecked(self._scale.zoom)
        self._follower.reset()
        self._set_levels(*self._scale.levels)
        self._place_axis()

    def set_gamma(self, gamma: float):
        self.curve.set(gamma=gamma)
        self.hist.set_gamma(gamma)

    def _auto_clicked(self, on):
        if not on and self.PLAIN:
            self._follower.reset()
            self._place_axis()
        elif not on:
            self.full_range()
        elif self._frame is not None:
            self._follower.reset()
            self._aim_at(self._frame[self._skip:])
            self._place_axis()
            self.draw_thumb()

    def _zoom_clicked(self):
        self._place_axis()

    def _aim_at(self, frame):
        """Auto contrast: where the limits should go for this frame."""
        if self.PLAIN:
            lo, hi = float(frame.min()), float(frame.max())  # of all pixels: a single bright one counts
        else:
            step = max(4, int(np.sqrt(frame.size / 65_000)))  # enough pixels for two limits, also of a large camera
            lo, hi = limits_of(frame[::step, ::step], (0.5, 99.8))
        hi = max(hi, lo + self._scale.gap)
        if self._follower.aim is None:
            self._follower.start(lo, hi)
            self._set_levels(lo, hi)
        else:
            self._follower.target = np.array((lo, hi))

    def _step_contrast(self) -> bool:
        """Move the limits, the axis and the histogram on a little, with each frame and after the last one until all stand still."""
        now = time.perf_counter()
        dt, self._stepped = min(now - self._stepped, 0.1), now
        busy = self.hist.blend(dt)
        f = self._follower
        if self.auto.isChecked() and f.aim is not None:
            # a limit does not move away from under the mouse
            busy |= f.step(dt, self._axis[1] - self._axis[0], hold=any(line.mouseHovering for line in self.hist.region.lines))
            self._set_levels(*map(float, f.aim), drawn=tuple(map(float, f.drawn)))
            if self.zoom_btn.isChecked():
                self._aim_axis(*f.aim)
        if self._axis != self._axis_aim and not self._dragged:
            busy = True
            old, aim = np.array(self._axis), np.array(self._axis_aim)
            new = old + (aim - old) * (1 - np.exp(-dt / f.GLIDE_S))
            near = self.PLAIN or np.abs(aim - new).max() < 0.01 * np.ptp(aim)  # each step on the way counts the pixels again: a plain one goes there at once
            self._show_axis(*(self._axis_aim if near else map(float, new)))
        if busy:
            self._settle.start()
        else:
            self._settle.stop()
        return bool(busy)

    def _settled_more(self):
        if not self._step_contrast():
            self.draw_thumb()

    def levels(self) -> tuple[float, float]:
        return self._levels

    def copy_contrast(self, other: ImagePanel) -> None:
        """Limits, gamma and Auto contrast as on another panel that shows the same images."""
        if self.kind != other.kind:
            return
        self.auto.setChecked(other.auto.isChecked())
        self.zoom_btn.setChecked(other.zoom_btn.isChecked())
        self.set_gamma(other.curve.gamma)
        self._set_levels(*other.levels())
        self._follower.reset()
        if other._follower.aim is not None:  # goes on from there
            self._follower.start(*other.levels())
        self._place_axis()
        self.draw_thumb()

    def _set_levels(self, lo, hi, drawn=None):
        """drawn: the limits in the histogram, if they are not those of the image."""
        self._levels = (lo, hi)
        drawn = drawn or (lo, hi)
        if self.curve.levels != drawn or self.hist.getLevels() != drawn:
            self.curve.set(levels=drawn)
            self.hist.setLevels(*drawn)
        self.img.setLevels((lo, hi))  # after the histogram, which gives the image its own limits
        self._say_values()

    def _around(self, lo, hi) -> tuple[float, float]:
        margin = 0.25 * max(hi - lo, self._scale.gap)
        a, b = self._scale.bounds
        return float(max(a, lo - margin)), float(min(b, hi + margin))

    def _place_axis(self):
        """All values, or the part around the limits, at once."""
        if self._follower.aim is not None:
            self._follower.start(*self._levels)
            self._set_levels(*self._levels)
        self._axis_aim = self._around(*self._levels) if self.zoom_btn.isChecked() else self._scale.bounds
        self._show_axis(*self._axis_aim)

    def _aim_axis(self, lo, hi):
        """While zoomed: glide to these limits if they are outside or only a small part; otherwise the axis stays still."""
        a, b = self._axis_aim
        if lo < a or hi > b or hi - lo < 0.4 * (b - a):
            self._axis_aim = self._around(lo, hi)

    def _show_axis(self, lo, hi):
        self._axis = (lo, hi)
        self.hist.set_axis(lo, hi, self.kind != "dff")

    def _region_changed(self):
        r = self.hist.region
        if r.moving or any(line.moving for line in r.lines):  # the user, not a new image
            self._dragged = True
            if self.auto.isChecked():
                self.auto.setChecked(False)
                self._follower.reset()
                if not r.moving:  # the other limit was drawn only about where that of the image is
                    k = int(r.lines[0].moving)
                    r.blockSignals(True)
                    r.lines[k].setValue(self._levels[k])
                    r.blockSignals(False)
            self._levels = tuple(float(v) for v in r.getRegion())
            self.curve.set(levels=self._levels)
            self.img.setLevels(self._levels)
            self._say_values()

    def _region_finished(self):
        if self._dragged and not any(line.moving for line in self.hist.region.lines):
            self._dragged = False
            lo, hi = self._levels
            if self.zoom_btn.isChecked():
                self._aim_axis(lo, max(hi, lo + self._scale.gap))
                self._step_contrast()
            self.draw_thumb()

    def show_frame(self, frame: np.ndarray, roi, binning: int, info: dict | None = None, skip: int = 0):
        """skip: that many lines at the top are drawn, but are not part of the image (flyback): the contrast does not follow them."""
        kind = {"f": "dff", "i": "int16"}.get(frame.dtype.kind, "bytes" if frame.dtype == np.uint8 else "counts")
        if kind != self.kind:
            self._set_kind(kind)
        if self.auto.isChecked():
            self._aim_at(frame[skip:])
        self._frame, self._skip = frame, skip
        rect = QtCore.QRectF(roi[0], roi[1], frame.shape[1] * binning, frame.shape[0] * binning)
        self._rect = rect
        self._draw()
        self._step_contrast()
        if self.thumb is not None and self.thumb.due():
            self.draw_thumb()
        if info is not None:
            sat = info.get("saturated", 0)
            txt = f"frame {info.get('frame', 0)}"
            if self.kind == "counts":
                self.info.setToolTip(f"Camera image counter {info.get('counter', 0)}")
            if info.get("size"):  # of the raw frames, if the image shows less of them
                txt += "  {} x {} px".format(*info["size"])
            if sat:
                txt += f"  {sat} saturated px"
            if "moved" in info:  # registered: how far the animal is from where it was at first
                txt += "  moved {:+d}, {:+d} px".format(*info["moved"]) if info["moved"] else "  not registered: too little to see"
            self.info.setText(txt)

    def clear_frame(self):
        """No image until the next frame."""
        self._frame = self._rect = self._frame_rect = None
        self.img.clear()
        self._settle.stop()  # it would bring the histogram back
        self._follower.reset()
        self.hist.clear_curve()
        self.info.setText("")
        if self.thumb is not None:
            self.thumb.clear()

    def draw_thumb(self):
        if self._frame is None or self.thumb is None:
            return
        whole = self._rect == QtCore.QRectF(*(self.field or (0, 0, *self.sensor_size)))
        if whole or self.thumb.roi is not None:
            self.thumb.set_image(self._frame[self._skip:], self._levels, full=whole and self.thumb.roi is None,
                                 gamma=self.curve.gamma)

    def _screen_step(self) -> int:
        """Image pixels for one screen pixel: more would be coloured in only to be thrown away."""
        px = min(self._shown_in.viewPixelSize()) * self._frame.shape[1] / max(self._rect.width(), 1e-9)
        return max(1, min(int(px / self.devicePixelRatioF()), 16))

    def _draw(self):
        self._step = self._screen_step()
        shown = self._frame[::self._step, ::self._step]
        self.img.setImage(shown, autoLevels=False, levels=self._levels)
        # every step-th pixel stands for a whole step, also at the right and lower edge
        k = self._rect.width() / self._frame.shape[1] * self._step
        rect = QtCore.QRectF(self._rect.x(), self._rect.y(), shown.shape[1] * k, shown.shape[0] * k)
        if (rect, shown.shape) != self._frame_rect:
            self.img.setRect(rect)
            if self._lies is not None:
                self.img.setTransform(self.img.transform() * transform(self._lies))
            self._frame_rect = (rect, shown.shape)

    def _view_changed(self, *_):
        """Zoomed in or out: draw the frame again if it needs more or fewer pixels."""
        if self._frame is not None and self._screen_step() != self._step:
            self._draw()

    def start_roi_drawing(self, roi=None):
        self.stop_roi_drawing()
        x0, y0, w, h = roi or (self.sensor_size[0] / 4, self.sensor_size[1] / 4, self.sensor_size[0] / 2,
                               self.sensor_size[1] / 2)
        self.draw_roi = pg.RectROI([x0, y0], [w, h], pen=pg.mkPen(theme.current().accent, width=2))
        self.draw_roi.addScaleHandle([0, 0], [1, 1])
        self.draw_roi.addScaleHandle([1, 0], [0, 1])
        self.draw_roi.addScaleHandle([0, 1], [1, 0])
        self.vb.addItem(self.draw_roi)
        self._fit()

    def start_region_move(self, roi, place):
        """A box of fixed size to drag. place(x, y): where a box that was dropped at x, y goes."""
        self.stop_roi_drawing()
        self.draw_roi = pg.ROI(roi[:2], roi[2:], pen=pg.mkPen(theme.current().accent, width=2), resizable=False,
                               rotatable=False, maxBounds=QtCore.QRectF(0, 0, *self.sensor_size))
        self.draw_roi.setCursor(QtCore.Qt.CursorShape.SizeAllCursor)
        self.draw_roi.sigRegionChangeFinished.connect(
            lambda box: box.setPos(place(box.pos().x(), box.pos().y()), finish=False))
        self.vb.addItem(self.draw_roi)
        self._fit()

    def drawn_roi(self):
        if self.draw_roi is None:
            return None
        pos, size = self.draw_roi.pos(), self.draw_roi.size()
        return float(pos.x()), float(pos.y()), float(size.x()), float(size.y())

    def stop_roi_drawing(self):
        if self.draw_roi is not None:
            self.vb.removeItem(self.draw_roi)
            self.draw_roi = None
            self._fit()

    def set_targets(self, targets, selected=None, editable=False, on_moved=None):
        """Draw opto targets or playback ROIs. on_moved(index, x, y, size) is called after a drag; for a
        polygon size is the list of its corners. Only the selected polygon has corners to drag: with those of 40 cells the window stood still for
        2 s at every click. Of many ROIs only the selected one has a name, too."""
        for item in self.overlays:
            self.vb.removeItem(item)
        self.overlays, self._following = [], []
        together = {}
        for i, t in enumerate(targets):
            color = TARGET_COLORS[i % len(TARGET_COLORS)]
            follows = getattr(t, "moved", None) is not None
            if len(targets) > MANY and t.shape == "polygon" and selected != i:
                way = id(t.moved) if follows else 0
                _, _, path = together.setdefault((color, way), (color, t if follows else None, QtGui.QPainterPath()))
                path.addPolygon(QtGui.QPolygonF([QtCore.QPointF(*c) for c in (*t.corners, t.corners[0])]))
                continue
            width = 3 if selected == i else 1.5
            pen, drag = pg.mkPen(color, width=width), editable and (selected == i or t.shape != "polygon")
            if t.shape == "circle":
                r = max(t.radius, 1)
                k = getattr(t, "aspect", 1.0)
                make = pg.CircleROI if k == 1 else _RoundRoi
                item = make([t.x - r, t.y - r * k], [2 * r, 2 * r * k], pen=pen, movable=editable, resizable=editable,
                            removable=False)
            elif t.shape == "rect":
                item = pg.RectROI([t.x - t.width / 2, t.y - t.height / 2], [t.width, t.height], pen=pen,
                                  movable=editable, resizable=editable)
            elif t.shape == "polygon" and drag:
                item = _PolygonRoi(t.corners, closed=True, pen=pen)
            elif t.shape == "polygon":
                item = QtWidgets.QGraphicsPolygonItem(QtGui.QPolygonF([QtCore.QPointF(*c) for c in t.corners]))
                item.setPen(pen)
            else:
                item = pg.TargetItem(pos=(t.x, t.y), size=14, pen=pen, movable=editable)
            if drag and on_moved is not None:
                if isinstance(item, pg.TargetItem):
                    item.sigPositionChangeFinished.connect(
                        lambda it, i=i: on_moved(i, it.pos().x(), it.pos().y(), None))
                else:
                    item.sigRegionChangeFinished.connect(lambda it, i=i: self._roi_moved(it, i, on_moved))
            self.vb.addItem(item)
            self.overlays.append(item)
            label = pg.TextItem(t.name, color=color, anchor=(0, 1))
            label.beside, label.off = (t.x, t.y, max(t.radius, t.width / 2, 8), max(t.radius * getattr(t, "aspect", 1.0), t.height / 2, 8)), (0, 0)
            self.vb.addItem(label)
            self.overlays.append(label)
            if follows:
                self._following += [(item, t), (label, t)]
            pts = t.points()
            if len(pts) > 1:
                sp = pg.ScatterPlotItem([p[0] for p in pts], [p[1] for p in pts], size=3, pen=None, brush=color)
                self.vb.addItem(sp)
                self.overlays.append(sp)
        for color, t, path in together.values():
            item = QtWidgets.QGraphicsPathItem(path)
            item.setPen(pg.mkPen(color, width=1.5))
            self.vb.addItem(item)
            self.overlays.append(item)
            if t is not None:
                self._following.append((item, t))
        self.follow(self.followed)

    def follow(self, frame: int | None):
        """The images are shown as recorded. ROIs that follow the movement of the animal are drawn where they are in this frame (Region.moved). None: in an
        image of all frames."""
        self.followed = frame
        for item, t in self._following:
            y, x = t.beside(frame)
            if isinstance(item, pg.TextItem):
                item.off = y, x
            else:
                item.setTransform(QtGui.QTransform.fromTranslate(x, y))  # not setPos: by that it is told that it was dragged
        self._place_labels()

    def _place_labels(self):
        """Names to the right of and above their shapes on the screen, also in a flipped view."""
        for item in self.overlays:
            if isinstance(item, pg.TextItem):
                x, y, right, up = item.beside
                y, x = y + item.off[0], x + item.off[1]
                item.setPos(x - right if self.flip[0] else x + right, y + up if self.flip[1] else y - up)

    @staticmethod
    def _roi_moved(item, i, on_moved):
        pos, size = item.pos(), item.size()
        if isinstance(item, pg.PolyLineROI):
            corners = [(pos.x() + p.x(), pos.y() + p.y()) for _, p in item.getLocalHandlePositions()]
            on_moved(i, pos.x(), pos.y(), corners)
            return
        on_moved(i, pos.x() + size.x() / 2, pos.y() + size.y() / 2, (size.x(), size.y()))

    def set_aim(self, xy):
        if xy is None:
            self.aim.setData([], [])
        else:
            self.aim.setData([xy[0]], [xy[1]])
