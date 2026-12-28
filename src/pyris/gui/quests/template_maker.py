"""The window in which a template of ROIs is made (engine/quests/recipe.py): a grid, ROIs at places, for example around electrodes, and ROIs drawn on an image of a
recording. ROIs of a grid that are not wanted are taken out in the picture, so that it gets the shape of whatever it lies on. The image is never saved with it."""

from __future__ import annotations

import threading
from dataclasses import replace
from pathlib import Path

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, icon, set_kind

from ...engine import helpers
from ...engine.quests import look, own_making, recipe, template
from .. import theme
from ..lut_strip import LutStrip
from ..pages import Views

WAIT_MS = 150  # after the last key
LEFT, PICTURE = 330, 420  # pixels
EDGE = 24  # pixels around what is drawn
NEAR, SMALL = 8, 4  # pixels: so near is a corner taken; what is smaller was a click
FEW = 40  # corners: with more, only the whole ROI is moved
EMPTY = 10.0  # so wide is the picture without anything, and an image whose size is not known
PLACES, DRAW = 1, 2  # tabs
LARGE = 2048  # pixels of a reference
PICTURES = (".png", ".jpg", ".jpeg")
REFERENCE = "reference"  # the tool that moves the reference
LARGER, DEGREES, NOTCH = 1.02, 1.0, 120  # of the reference, with each step of the wheel; the same with Shift
SPARSE = 2.0  # pixels between the corners of a freehand outline
TOOLS = {"change": ("Change", "Drag a ROI, or one of its corners. Click a ROI of the grid to take it out or put it back. Del deletes a drawn one"),
         "free": ("Freehand", "Hold the button and draw around it"),
         "polygon": ("Polygon", "Click the corners. A double click or Enter ends it, Esc stops it"),
         "square": ("Rectangle", "Drag from corner to corner"), "circle": ("Circle", "Drag from its middle"),
         "mark": ("Mark", "Click a place that helps to put the template right, for example bregma. Change its name under Marks")}
OF_REFERENCE = "Drag the reference. Wheel: larger, smaller. Shift and wheel: turn"
WORDS = {"square": "Squares", "circle": "Circles", "rectangle": "Rectangle", "round": "Round"}
UNITS = {"mm": "mm", "um": "µm", "any": "Not known"}
PLACES_TIP = "One in each line: its name, how far to the right, how far upwards. Lines of a table can be pasted"


class _Number(QtWidgets.QDoubleSpinBox):
    """Without zeros at its end."""

    def textFromValue(self, value: float) -> str:
        point = self.locale().decimalPoint()
        text = super().textFromValue(value)
        return text.rstrip("0").rstrip(point) if point in text else text


def _of_recording(path: Path) -> np.ndarray:
    return own_making.grey(next(own_making.pages(path))[1]) if path.suffix.lower() in PICTURES else own_making.mean_of(path)


def _of_reference(path: Path) -> QtGui.QImage:
    if path.suffix.lower() in (".tif", ".tiff"):
        grey = np.ascontiguousarray(own_making.in_bytes(own_making.grey(next(own_making.pages(path))[1])))
        return QtGui.QImage(grey.data, grey.shape[1], grey.shape[0], grey.shape[1], QtGui.QImage.Format.Format_Grayscale8).copy()
    reader = QtGui.QImageReader(str(path))
    image = reader.read()
    if image.isNull():
        raise ValueError(reader.errorString())
    return image.scaled(LARGE, LARGE, QtCore.Qt.AspectRatioMode.KeepAspectRatio, QtCore.Qt.TransformationMode.SmoothTransformation) if max(image.width(), image.height()) > LARGE else image


class Light(LutStrip):
    """Contrast, gamma and colours of one of the two pictures."""

    def __init__(self, words: str, kind: str = "int16", white: float = look.WHITE):
        self.white = float(white)
        super().__init__(kind)
        self.glw.hide()
        self.title.setText(words)
        self.auto.setToolTip("Limits that suit most images. Off: they stay where you put them")
        self.color_chosen.connect(lambda _channel, name: self.set_color(name))
        self.auto.setChecked(True)

    def best(self):
        return 0.0, self.white

    def painted(self, image: np.ndarray) -> QtGui.QImage:
        table, (low, high) = self.hist.getLookupTable(n=256), self.levels()
        k = np.clip((np.asarray(image, np.float32) - low) * (255 / max(high - low, 1e-6)), 0, 255).astype(np.uint8)
        rgb = np.ascontiguousarray(np.asarray(table)[:, :3].astype(np.uint8)[k])
        h, w = k.shape
        return QtGui.QImage(rgb.data, w, h, 3 * w, QtGui.QImage.Format.Format_RGB888).copy()


class ReferenceLight(Light):
    """A picture with colours of its own keeps them: contrast and gamma count for each of red, green and blue."""

    def __init__(self):
        super().__init__("Reference", "bytes", 255)
        self.values = np.zeros((1, 1, 4), np.uint8)
        self.auto.setToolTip("The picture as it is in its file. Off: the limits stay where you put them")

    def take(self, picture: QtGui.QImage) -> None:
        q = picture.convertToFormat(QtGui.QImage.Format.Format_RGBA8888)
        self.values = np.frombuffer(q.constBits(), np.uint8).reshape(q.height(), q.bytesPerLine())[:, :4 * q.width()].reshape(q.height(), q.width(), 4).copy()
        rgb = self.values[..., :3]
        self.colorful = bool((rgb.max(-1) != rgb.min(-1)).any())
        self.color_btn.setVisible(not self.colorful)
        h, w = rgb.shape[:2]
        self.sensor_size = w, h
        self.show_frame(rgb.max(-1), (0, 0, w, h), 1)

    def painted(self) -> QtGui.QImage:
        low, high = self.levels()
        at = np.clip((np.arange(256) - low) / max(high - low, 1e-6), 0, 1)
        out = self.values.copy()
        if self.colorful:
            out[..., :3] = np.rint(255 * at ** self.curve.gamma).astype(np.uint8)[self.values[..., :3]]
        else:
            table = np.asarray(self.hist.getLookupTable(n=256))[:, :3].astype(np.uint8)
            out[..., :3] = table[np.rint(255 * at).astype(int)][self.values[..., 0]]
        h, w = out.shape[:2]
        return QtGui.QImage(out.data, w, h, 4 * w, QtGui.QImage.Format.Format_RGBA8888).copy()


class Picture(QtWidgets.QWidget):
    """All ROIs, on an image if there is one. Everything is in the unit of the template, y down.

    With "change", a click takes a ROI of the grid out or puts it back, and a drag does the same with all that it touches; a drawn ROI is moved, or one of its
    corners. The other tools draw."""

    taken = QtCore.Signal(object, bool)  # names of ROIs of the grid, whether they are out
    drew = QtCore.Signal(object)  # the corners of a new ROI, complex
    marked = QtCore.Signal(object)  # the place of a new mark
    changed = QtCore.Signal(int, object)  # which drawn ROI, its corners now
    chosen = QtCore.Signal(int)  # a drawn ROI, -1: none
    delete = QtCore.Signal()

    def __init__(self):
        super().__init__()
        self.setMinimumSize(PICTURE, PICTURE)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("The ROIs of the template")
        self.shapes: list = []  # (name, [corner, (x, y)]) of all that are there, and marks with one corner
        self.cells: dict[str, complex] = {}  # of the grid, also those that are out
        self.half, self.gone = 0.0, set()
        self.drawn: list[np.ndarray] = []  # corners of the drawn ones
        self.which, self.tool = -1, "change"
        self.image: QtGui.QImage | None = None
        self.of_image = QtCore.QRectF()
        self.image_seen = self.reference_seen = 1.0  # 0: not at all
        self.reference: QtGui.QImage | None = None
        self.placed = np.zeros(5)  # of the reference: from its pixels, counted from its middle, to the template (template.py)
        self._take: bool | None = None  # while a button is held: out or back
        self._drag: tuple | None = None  # the reference: (where the mouse was, where it lay)
        self._held: tuple | None = None  # (which drawn ROI, which corner or -1, where the mouse was, its corners then)
        self._new: list[complex] = []  # what is being drawn
        self._mouse = 0j
        self._paths = QtGui.QPainterPath(), QtGui.QPainterPath()

    def show_recipe(self, r: recipe.Recipe | None) -> None:
        self.shapes = recipe.rois(r) if r else []
        self.cells = recipe.cells(r.grid) if r and r.grid else {}
        self.half, self.gone = (r.grid.size / 2, set(r.grid.without)) if r and r.grid else (0.0, set())
        self.drawn = [np.array([complex(x, -y) for x, y in corners]) for _, corners in r.drawn] if r else []
        there, out = QtGui.QPainterPath(), QtGui.QPainterPath()
        for _, corners in self.shapes:
            if len(corners) > 1:
                there.addPolygon(QtGui.QPolygonF([QtCore.QPointF(*c) for c in corners.tolist()]))
                there.closeSubpath()
        for name in self.gone & self.cells.keys():
            z = self.cells[name]
            out.addRect(QtCore.QRectF(z.real - self.half, z.imag - self.half, 2 * self.half, 2 * self.half))
        self._paths = there, out
        self.update()

    def show_image(self, image: QtGui.QImage | None, width: float, height: float) -> None:
        """Its middle is that of the template."""
        self.image, self.of_image = image, QtCore.QRectF(-width / 2, -height / 2, width, height) if image else QtCore.QRectF()
        self.update()

    def show_reference(self, image: QtGui.QImage | None) -> None:
        """At first as wide as the image, or as what is there."""
        self.reference = image
        if image is not None:
            room = self.of_image if not self.of_image.isEmpty() else self._to_screen().inverted()[0].mapRect(QtCore.QRectF(self.rect().adjusted(EDGE, EDGE, -EDGE, -EDGE)))
            middle = room.center()
            self.placed = np.array([min(room.width() / image.width(), room.height() / image.height()), 0, middle.x(), middle.y(), 0])
        self.update()

    def use(self, tool: str) -> None:
        self.tool, self._new = tool, []
        self.setCursor(QtCore.Qt.CursorShape.ArrowCursor if tool == "change" else QtCore.Qt.CursorShape.CrossCursor)
        self.update()

    def _to_screen(self) -> QtGui.QTransform:
        if self._held or self._new or self._drag:  # nothing moves away under the mouse
            return self._seen
        all_ = QtCore.QRectF(self.of_image)
        for path in self._paths:
            all_ = all_.united(path.boundingRect())
        for _, corners in self.shapes:
            if len(corners) == 1:
                all_ = all_.united(QtCore.QRectF(*corners[0], 1e-9, 1e-9))
        if all_.isEmpty():
            all_ = QtCore.QRectF(-EMPTY / 2, -EMPTY / 2, EMPTY, EMPTY)
        room = min((self.width() - 2 * EDGE) / max(all_.width(), 1e-9), (self.height() - 2 * EDGE) / max(all_.height(), 1e-9))
        t = QtGui.QTransform()
        t.translate(self.width() / 2, self.height() / 2)
        t.scale(room, room)
        t.translate(-all_.center().x(), -all_.center().y())
        self._seen = t
        return t

    def paintEvent(self, _ev) -> None:
        p, c = QtGui.QPainter(self), theme.current()
        p.fillRect(self.rect(), QtGui.QColor(c.window))
        t = self._to_screen()
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        if self.image is not None:
            p.setOpacity(self.image_seen)
            p.drawImage(t.mapRect(self.of_image), self.image)
        if self.reference is not None:
            a, b, x, y, _ = self.placed
            p.save()
            p.setOpacity(self.reference_seen)
            p.setTransform(QtGui.QTransform(a, b, -b, a, x, y) * t)
            p.drawImage(QtCore.QPointF(-self.reference.width() / 2, -self.reference.height() / 2), self.reference)
            p.restore()
        p.setOpacity(1.0)
        there, out = (t.map(path) for path in self._paths)
        p.setPen(QtGui.QPen(QtGui.QColor(c.border), 1, QtCore.Qt.PenStyle.DotLine))
        p.drawPath(out)
        if self.image is None and self.reference is None:
            fill = QtGui.QColor(c.accent)
            fill.setAlphaF(0.25)
            there.setFillRule(QtCore.Qt.FillRule.OddEvenFill)
            p.fillPath(there, fill)
        p.setPen(QtGui.QPen(QtGui.QColor(c.accent), 1))
        p.drawPath(there)
        if 0 <= self.which < len(self.drawn):  # with its corners
            corners = [t.map(QtCore.QPointF(z.real, z.imag)) for z in self.drawn[self.which].tolist()]
            p.setPen(QtGui.QPen(QtGui.QColor(c.accent), 2))
            p.drawPolygon(QtGui.QPolygonF(corners))
            if len(corners) <= FEW:
                p.setBrush(QtGui.QColor(c.accent))
                for at in corners:
                    p.drawRect(QtCore.QRectF(at.x() - 3, at.y() - 3, 6, 6))
                p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        if self._new:
            line = self._being_drawn()
            p.setPen(QtGui.QPen(QtGui.QColor(c.text), 1.5))
            p.drawPolyline(QtGui.QPolygonF([t.map(QtCore.QPointF(z.real, z.imag)) for z in line]))
        p.setPen(QtGui.QPen(QtGui.QColor(c.text), 2))
        for name, corners in self.shapes:
            if len(corners) == 1:
                at = t.map(QtCore.QPointF(*corners[0]))
                p.drawLine(at + QtCore.QPointF(-5, 0), at + QtCore.QPointF(5, 0))
                p.drawLine(at + QtCore.QPointF(0, -5), at + QtCore.QPointF(0, 5))
                p.drawText(at + QtCore.QPointF(8, -6), name)

    def _being_drawn(self) -> list[complex]:
        a, b = self._new[0], self._mouse
        if self.tool in ("polygon", "free"):
            return [*self._new, b]
        if self.tool == "circle":  # from its middle
            return (a + abs(b - a) * np.exp(2j * np.pi * np.arange(recipe.ROUND + 1) / recipe.ROUND)).tolist()
        return [a, complex(b.real, a.imag), b, complex(a.real, b.imag), a]

    # ------------------------------------------------------------------ mouse and keys
    def _place(self, ev) -> complex:
        at = self._to_screen().inverted()[0].map(ev.position())
        return complex(at.x(), at.y())

    def _px(self) -> float:
        """One pixel of the screen, in the unit of the template."""
        return 1 / max(self._to_screen().m11(), 1e-12)

    def _cell(self, at: complex) -> str:
        """The ROI of the grid at a place."""
        if not self.cells:
            return ""
        names, z = list(self.cells), np.array(list(self.cells.values()))
        off = np.maximum(np.abs(z.real - at.real), np.abs(z.imag - at.imag))
        k = int(off.argmin())
        return names[k] if off[k] <= self.half else ""

    def _grip(self, at: complex) -> tuple[int, int] | None:
        """(which drawn ROI, which of its corners or -1) at a place."""
        if 0 <= self.which < len(self.drawn) and len(self.drawn[self.which]) <= FEW:
            off = np.abs(self.drawn[self.which] - at)
            if off.min() < NEAR * self._px():
                return self.which, int(off.argmin())
        for k in range(len(self.drawn) - 1, -1, -1):
            if QtGui.QPolygonF([QtCore.QPointF(z.real, z.imag) for z in self.drawn[k].tolist()]).containsPoint(QtCore.QPointF(at.real, at.imag), QtCore.Qt.FillRule.OddEvenFill):
                return k, -1
        return None

    def mousePressEvent(self, ev) -> None:
        if ev.button() != QtCore.Qt.MouseButton.LeftButton:
            return
        at = self._mouse = self._place(ev)
        if self.tool == REFERENCE:
            self._drag = at, self.placed.copy()
        elif self.tool == "mark":
            self.marked.emit(at)
        elif self.tool == "polygon":
            if len(self._new) > 2 and abs(at - self._new[0]) < NEAR * self._px():
                self._finish()
                return
            self._to_screen()
            self._new.append(at)
        elif self.tool != "change":
            self._new = [at]
        elif grip := self._grip(at):
            self.chosen.emit(grip[0])
            self._held = (*grip, at, self.drawn[grip[0]].copy())
        elif name := self._cell(at):
            self._take = name not in self.gone
            self.taken.emit([name], self._take)
        else:
            self.chosen.emit(-1)
        self.update()

    def mouseMoveEvent(self, ev) -> None:
        at = self._mouse = self._place(ev)
        if self._drag:
            begin, placed = self._drag
            self.placed = template.moved(placed, (at - begin).real, (at - begin).imag)
            self.update()
        elif self._held:
            k, corner, begin, corners = self._held
            corners = corners.copy()
            corners[corner if corner >= 0 else slice(None)] += at - begin
            self.changed.emit(k, corners)
        elif self._new:
            if self.tool == "free" and abs(at - self._new[-1]) > SPARSE * self._px():
                self._new.append(at)
            self.update()
        elif self.tool == "change":
            name = self._cell(at)
            self.setToolTip(name)
            if self._take is not None and name and (name in self.gone) != self._take:
                self.taken.emit([name], self._take)

    def mouseReleaseEvent(self, _ev) -> None:
        self._take = self._held = self._drag = None
        if self._new and self.tool != "polygon":
            self._finish()
        self.update()

    def mouseDoubleClickEvent(self, ev) -> None:
        if self.tool == "polygon" and len(self._new) > 2:  # the first of the two clicks has set this corner
            self._finish()
        else:
            self.mousePressEvent(ev)

    def wheelEvent(self, ev) -> None:
        if self.tool != REFERENCE or self.reference is None:
            ev.ignore()
            return
        steps = (ev.angleDelta().y() or ev.angleDelta().x()) / NOTCH  # with Shift some systems tell it as sideways
        turn = ev.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier
        self.placed = template.turned(self.placed, steps * DEGREES if turn else 0.0, 1.0 if turn else LARGER ** steps)
        self.update()

    def _finish(self) -> None:
        corners = np.array(self._new if self.tool in ("polygon", "free") else self._being_drawn()[:-1])
        small = SMALL * self._px()
        self._new = []
        self.update()
        if len(corners) > 2 and min(np.ptp(corners.real), np.ptp(corners.imag)) > small:
            self.drew.emit(corners)

    def keyPressEvent(self, ev) -> None:
        key, keys = ev.key(), QtCore.Qt.Key
        if self._new and key == keys.Key_Escape:
            self._new = []
            self.update()
        elif self._new and key in (keys.Key_Return, keys.Key_Enter):
            self._finish()
        elif key in (keys.Key_Delete, keys.Key_Backspace):
            self.delete.emit()
        else:
            super().keyPressEvent(ev)


class TemplateMaker(QtWidgets.QDialog):
    """`saved` is the file, once it was written. On the left one of three ways, each with only what belongs to it; a template may use several of them."""

    def __init__(self, parent=None, path: Path | None = None):
        super().__init__(parent)
        self.setWindowTitle("Make a template of ROIs")
        self.saved: Path | None = None
        self.recipe: recipe.Recipe | None = None
        self._cut = recipe.Grid()  # the grid as it was when a ROI was taken out for the last time: all later sizes are cut like that one
        self._filling, self._touched = False, False  # touched: somebody has worked on the grid with which the window begins
        self._drawn: list[tuple] = []  # as in the recipe
        self._before: list[list] = []  # the same before each change, to take back
        self._mean: np.ndarray | None = None  # the image behind the ROIs
        self._scaled: dict[bool, np.ndarray] = {}  # {as vessels: it on the scale of the contrast}
        self._shown: np.ndarray | None = None
        self._reads: list | None = None
        lay = QtWidgets.QVBoxLayout(self)
        lay.setSpacing(SIZE["gap"])
        both = QtWidgets.QHBoxLayout()
        both.setSpacing(2 * SIZE["gap"])
        lay.addLayout(both, 1)
        left = QtWidgets.QWidget()
        left.setFixedWidth(LEFT)
        form = QtWidgets.QVBoxLayout(left)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(SIZE["gap"])
        both.addWidget(left)
        self.name = QtWidgets.QLineEdit()
        self.name.setPlaceholderText("Grid for our window")
        self.unit = self._combo(UNITS, "In which unit all numbers here are. With mm or µm the template can begin at its real size on an image")
        form.addLayout(theme.side_by_side((theme.form_field("Name", self.name), 2), (theme.form_field("Unit", self.unit), 1)))
        self.ways, self.pages = theme.Tabs(), Views()
        for words, build in (("Grid", self._build_grid), ("Places", self._build_places), ("Draw", self._build_draw)):
            self.ways.addTab(words)
            self.pages.addWidget(build())
        self.ways.currentChanged.connect(self._way)
        form.addWidget(self.ways)
        form.addWidget(self.pages, 1)
        self.marks = self._lines("Bregma, 0, 0\nLambda, 0, -4.2", PLACES_TIP + ".\nMarks are no ROIs: they are shown with their name, and help to put the template at the right place", 3)
        form.addWidget(theme.form_field("Marks: name, right, up (optional)", self.marks))
        right = QtWidgets.QVBoxLayout()
        right.setSpacing(SIZE["gap"])
        both.addLayout(right, 1)
        self.picture = Picture()
        for signal, do in ((self.picture.taken, self._take), (self.picture.drew, self._new_roi), (self.picture.marked, self._new_mark), (self.picture.changed, self._moved),
                           (self.picture.chosen, self._picked), (self.picture.delete, self._delete)):
            signal.connect(do)
        right.addWidget(self.picture, 1)
        self.hint = theme.label("")
        right.addWidget(self.hint)
        self.light, self.reference_light = Light("Recording"), ReferenceLight()
        self.light.changed.connect(self._draw_image)
        self.reference_light.changed.connect(self._draw_reference)
        lights = QtWidgets.QHBoxLayout()
        lights.setSpacing(2 * SIZE["gap"])
        for light in (self.light, self.reference_light):
            light.title.show()
            light.setAccessibleName(f"Contrast of the {light.title.text().lower()}")
            lights.addWidget(light, 1)
            light.hide()
        right.addLayout(lights)
        self.state = theme.Status()
        lay.addWidget(self.state)
        self.open_btn, self.cancel_btn, self.save_btn = (QtWidgets.QPushButton(t) for t in ("Open", "Cancel", "Save"))
        self.open_btn.setIcon(icon("folder-open"))
        self.open_btn.setToolTip("Begin with a template that was made here, or that comes with pyRIS")
        self.open_btn.clicked.connect(self._open)
        self.cancel_btn.clicked.connect(self.reject)
        self.save_btn.clicked.connect(self._save)
        set_kind(self.save_btn, "primary")
        lay.addLayout(theme.side_by_side((self.open_btn, 0), (QtWidgets.QWidget(), 1), (self.cancel_btn, 0), (self.save_btn, 0)))
        for b in self.findChildren(QtWidgets.QPushButton):
            b.setAutoDefault(b is self.save_btn)
        self.save_btn.setDefault(True)
        QtGui.QShortcut(QtGui.QKeySequence.StandardKey.Undo, self, self._take_back)
        self.timer = QtCore.QTimer(self, interval=WAIT_MS, singleShot=True)
        self.timer.timeout.connect(self._make)
        self.tools["change"].setChecked(True)
        self._use("change")
        self._make()
        if path is not None:
            self.open(path)

    def _build_grid(self) -> QtWidgets.QWidget:
        self.with_grid = QtWidgets.QCheckBox("Use a grid")
        self.with_grid.setChecked(True)
        self.width_, self.height_ = self._number(6.0, 1e-3), self._number(6.0, 1e-3)
        self.size, self.gap = self._number(0.4, 1e-3), self._number(0.1, 0)
        self.gap.setToolTip("Between two ROIs")
        self.shape, self.area = self._combo({s: WORDS[s] for s in recipe.SHAPES}), self._combo({a: WORDS[a] for a in recipe.AREAS}, "Which area is filled. Round: also as an ellipse")
        self.both_sides = QtWidgets.QCheckBox("Left and right alike")
        self.both_sides.setChecked(True)
        self.both_sides.setToolTip("A ROI that is taken out on one side is taken out on the other side too")
        self.all_btn = QtWidgets.QPushButton("Put all back")
        self.all_btn.clicked.connect(self._all_back)
        rows = QtWidgets.QWidget()
        self._column(rows, theme.side_by_side(theme.form_field("Width", self.width_), theme.form_field("Height", self.height_)),
                     theme.side_by_side(theme.form_field("Size of a ROI", self.size), theme.form_field("Gap", self.gap)),
                     theme.side_by_side(theme.form_field("ROIs", self.shape), theme.form_field("Area", self.area)), theme.side_by_side(self.both_sides, self.all_btn))
        self.with_grid.toggled.connect(rows.setEnabled)
        self.with_grid.toggled.connect(self._later)
        return self._column(QtWidgets.QWidget(), self.with_grid, rows, None)

    def _build_places(self) -> QtWidgets.QWidget:
        self.places = self._lines("E1, -1.5, 2.3\nE2, 1.5, 2.3", PLACES_TIP, 8)
        self.p_size, self.p_inner = self._number(0.8, 1e-3), self._number(0.0, 0)
        theme.word_at_lowest(self.p_inner, "none")
        self.p_inner.setToolTip("How wide the hole in each of them is: makes rings")
        self.p_parts = QtWidgets.QSpinBox()
        self.p_parts.setRange(1, recipe.ROUND)
        self.p_parts.setToolTip("Each one is cut into so many ROIs, like a cake")
        self.p_parts.valueChanged.connect(self._later)
        self.p_shape = self._combo({s: WORDS[s] for s in reversed(recipe.SHAPES)})
        return self._column(QtWidgets.QWidget(), theme.form_field("One ROI at each place: name, right, up", self.places),
                            theme.side_by_side(theme.form_field("ROIs", self.p_shape), theme.form_field("Size", self.p_size)),
                            theme.side_by_side(theme.form_field("Hole", self.p_inner), theme.form_field("Parts", self.p_parts)), None)

    def _build_draw(self) -> QtWidgets.QWidget:
        self.image_btn, self.reference_btn = QtWidgets.QPushButton("Recording"), QtWidgets.QPushButton("Reference")
        self.image_btn.setToolTip("The mean image of a recording, or a picture of the brain, on which you draw. It is not saved with the template")
        self.reference_btn.setToolTip("A picture to trace, for example a map. It lies over the recording, and is not saved with the template")
        for b, do in ((self.image_btn, self._choose_image), (self.reference_btn, self._choose_reference)):
            b.setIcon(icon("folder-open"))
            b.clicked.connect(do)
        self.pixel, self.vessels = self._number(0.0, 0), QtWidgets.QCheckBox("Vessels")
        self.pixel.setSuffix(" µm")
        theme.word_at_lowest(self.pixel, "not known")
        self.pixel.setToolTip("How large a pixel of the recording is on the brain. With it, all that you draw has its real size")
        self.pixel.valueChanged.connect(self._new_scale)
        self.vessels.setToolTip("Each place compared with its surroundings, so that hazy blood vessels are seen too")
        self.vessels.toggled.connect(self._draw_image)
        self.see_image, self.see_reference = self._slider("recording", 100), self._slider("reference", 50)
        self.of_image, self.of_reference = QtWidgets.QWidget(), QtWidgets.QWidget()
        self._column(self.of_image, theme.side_by_side(theme.form_field("A pixel (optional)", self.pixel), self.vessels), theme.form_field("Visibility of the recording", self.see_image))
        self.move_btn = QtWidgets.QRadioButton("Move reference")
        self.move_btn.setToolTip(OF_REFERENCE)
        self._column(self.of_reference, theme.side_by_side((theme.form_field("Visibility of the reference", self.see_reference), 1), (self.move_btn, 0)))
        for w in (self.of_image, self.of_reference):
            w.hide()
        self.tools, grid = {}, QtWidgets.QGridLayout()
        grid.setSpacing(SIZE["gap"])
        group = QtWidgets.QButtonGroup(self)
        for k, (key, (words, tip)) in enumerate(TOOLS.items()):
            b = self.tools[key] = QtWidgets.QRadioButton(words)
            b.setToolTip(tip)
            grid.addWidget(b, k // 3, k % 3)
        for key, b in {**self.tools, REFERENCE: self.move_btn}.items():
            b.toggled.connect(lambda on, key=key: on and self._use(key))
            group.addButton(b)
        self.list = QtWidgets.QListWidget()
        self.list.setMinimumHeight(4 * self.list.fontMetrics().lineSpacing())
        self.list.setToolTip("Double click: another name. Del: deletes it. Ctrl+Z takes back what you did last")
        self.list.setAccessibleName("Drawn ROIs")
        self.list.currentRowChanged.connect(self._choose)
        self.list.itemChanged.connect(self._renamed)
        QtGui.QShortcut(QtGui.QKeySequence.StandardKey.Delete, self.list, self._delete, context=QtCore.Qt.ShortcutContext.WidgetShortcut)
        w = self._column(QtWidgets.QWidget(), theme.side_by_side(self.image_btn, self.reference_btn), self.of_image, self.of_reference, theme.form_field("The mouse", grid),
                         theme.form_field("Drawn ROIs (double click: name)", self.list))
        w.layout().setStretch(w.layout().count() - 1, 1)
        return w

    @staticmethod
    def _column(w: QtWidgets.QWidget, *rows) -> QtWidgets.QWidget:
        """None: what is left of the height."""
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        for row in rows:
            if row is None:
                lay.addStretch(1)
            elif isinstance(row, QtWidgets.QLayout):
                lay.addLayout(row)
            else:
                lay.addWidget(row)
        return w

    def _slider(self, what: str, value: int) -> QtWidgets.QSlider:
        s = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        s.setRange(0, 100)
        s.setValue(value)
        s.setAccessibleName(f"How much of the {what} is seen")
        s.setToolTip(f"Left: the {what} cannot be seen. Right: nothing is seen through it")
        s.valueChanged.connect(self._see)
        return s

    def _see(self, *_) -> None:
        self.picture.image_seen, self.picture.reference_seen = self.see_image.value() / 100, self.see_reference.value() / 100
        self.picture.update()

    def _way(self, k: int) -> None:
        """A grid that nobody has worked on is only there to begin with."""
        self.pages.setCurrentIndex(k)
        if k and not self._touched and not self._filling:
            self.with_grid.setChecked(False)
        if not k and not self._touched and not self.places.toPlainText().strip() and not self._drawn:
            self.with_grid.setChecked(True)
        self.light.setVisible(k == DRAW and self._mean is not None)
        self.reference_light.setVisible(k == DRAW and self.picture.reference is not None)
        if k != DRAW:
            self.tools["change"].setChecked(True)
        self.hint.setVisible(k != PLACES)

    # ------------------------------------------------------------------ fields
    def _number(self, value: float, least: float) -> QtWidgets.QDoubleSpinBox:
        box = _Number()
        box.setDecimals(4)
        box.setRange(least, 1e6)
        box.setStepType(QtWidgets.QAbstractSpinBox.StepType.AdaptiveDecimalStepType)
        box.setValue(value)
        box.valueChanged.connect(self._later)
        return box

    def _combo(self, words: dict, tip: str = "") -> QtWidgets.QComboBox:
        box = QtWidgets.QComboBox()
        for key, text in words.items():
            box.addItem(text, key)
        box.setToolTip(tip)
        box.currentIndexChanged.connect(self._later)
        return box

    def _lines(self, example: str, tip: str, high: int = 5) -> QtWidgets.QPlainTextEdit:
        edit = QtWidgets.QPlainTextEdit()
        edit.setPlaceholderText(example)
        edit.setToolTip(tip)
        edit.setTabChangesFocus(True)
        edit.setFixedHeight((high + 1) * edit.fontMetrics().lineSpacing())
        edit.textChanged.connect(self._later)
        return edit

    def _later(self, *_) -> None:
        if not self._filling:
            self._touched |= self.sender() in (self.width_, self.height_, self.size, self.gap, self.shape, self.area)
            self.timer.start()

    # ------------------------------------------------------------------ what is made
    def entered(self) -> recipe.Recipe:
        """ValueError: what is wrong."""
        grid = places = None
        if self.with_grid.isChecked():
            grid = recipe.moved_to(self._cut, recipe.Grid(self.width_.value(), self.height_.value(), self.size.value(), self.gap.value(), self.shape.currentData(),
                                                          self.area.currentData()))
        if at := recipe.places_in(self.places.toPlainText()):
            places = recipe.Places(at, self.p_size.value(), self.p_shape.currentData(), self.p_inner.value(), self.p_parts.value())
        if grid is None and places is None and not self._drawn:
            raise ValueError(("Tick the grid", "Enter at least one place", "Draw a ROI")[self.ways.currentIndex()])
        try:
            marks = recipe.places_in(self.marks.toPlainText())
        except ValueError as error:
            raise ValueError(f"Marks: {error}") from None
        r = recipe.checked(recipe.Recipe(self.name.text(), self.recipe.about if self.recipe else "", grid, places, marks, self.unit.currentData(), tuple(self._drawn)))
        if not any(len(c) > 1 for _, c in recipe.rois(r)):
            raise ValueError("There is no ROI: they are too large for the area, or all are taken out")
        return r

    def _make(self) -> None:
        self.timer.stop()
        try:
            made = self.entered()
        except ValueError as error:
            self.state.set("warning", str(error))
            self.save_btn.setEnabled(False)
            if not (self.with_grid.isChecked() or self.places.toPlainText().strip() or self._drawn):
                self.picture.show_recipe(None)
            return
        self.recipe = made
        self.picture.show_recipe(made)
        n = sum(len(c) > 1 for _, c in self.picture.shapes)
        self.all_btn.setEnabled(bool(made.grid and made.grid.without))
        self.state.set("ok", f"{n:,} ROI{'s' * (n != 1)}")
        self.save_btn.setEnabled(True)

    def _take(self, names: list, out: bool) -> None:
        if self.timer.isActive():
            self._make()
        if self.recipe is None or self.recipe.grid is None:
            return
        names = set(names)
        if self.both_sides.isChecked():
            names |= {recipe.partner(n) for n in names}
        gone = set(self.recipe.grid.without)
        gone = gone | names if out else gone - names
        self._touched = True
        self._cut = replace(self.recipe.grid, without=tuple(n for n in recipe.cells(self.recipe.grid) if n in gone))
        self._make()

    # ------------------------------------------------------------------ drawn ROIs
    def _use(self, tool: str) -> None:
        self.picture.use(tool)
        self.hint.setText(OF_REFERENCE if tool == REFERENCE else TOOLS[tool][1])

    def _list_drawn(self, row: int) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        for name, _ in self._drawn:
            item = QtWidgets.QListWidgetItem(name)
            item.setFlags(item.flags() | QtCore.Qt.ItemFlag.ItemIsEditable)
            self.list.addItem(item)
        self.list.setCurrentRow(row)
        self.list.blockSignals(False)
        self.picture.which = row
        self._make()

    def _keep(self) -> None:
        """What is there now, to take back what comes next."""
        self._before = [*self._before[-49:], list(self._drawn)]

    def _take_back(self) -> None:
        if self._before:
            self._drawn = self._before.pop()
            self._list_drawn(-1)

    def _picked(self, row: int) -> None:
        self._keep()  # it may be moved now
        self.list.setCurrentRow(row)
        self._choose(row)

    def _choose(self, row: int) -> None:
        self.picture.which = row
        self.picture.update()

    def _renamed(self, item) -> None:
        row = self.list.row(item)
        self._keep()
        self._drawn[row] = " ".join(item.text().split()) or f"ROI {row + 1}", self._drawn[row][1]
        self._make()

    def _new_roi(self, corners) -> None:
        taken, n = {name for name, _ in self._drawn}, len(self._drawn) + 1
        while f"ROI {n}" in taken:
            n += 1
        self._keep()
        self._drawn.append((f"ROI {n}", tuple((float(z.real), float(-z.imag)) for z in corners)))
        self._list_drawn(len(self._drawn) - 1)

    def _moved(self, k: int, corners) -> None:
        self._drawn[k] = self._drawn[k][0], tuple((float(z.real), float(-z.imag)) for z in corners)
        self._make()

    def _delete(self) -> None:
        if 0 <= self.picture.which < len(self._drawn):
            self._keep()
            del self._drawn[self.picture.which]
            self._list_drawn(-1)

    def _new_mark(self, at: complex) -> None:
        text = self.marks.toPlainText().rstrip()
        n = 1 + len(text.splitlines())
        self.marks.setPlainText("\n".join(filter(None, (text, f"Mark {n}, {at.real:.4g}, {-at.imag + 0.0:.4g}"))))
        self._make()

    # ------------------------------------------------------------------ the image behind them
    def _choose_image(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Draw on a recording", "", "Recordings and pictures (*.wid *.bin *.tif *.tiff *.nwb *.png *.jpg *.jpeg);;All files (*)")
        if path:
            self.read(Path(path), _of_recording, self.show_image)

    def _choose_reference(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "A picture to trace", "", "Pictures (*.png *.jpg *.jpeg *.svg *.tif *.tiff);;All files (*)")
        if path:
            self.read(Path(path), _of_reference, self.show_reference)

    def read(self, path: Path, how, then) -> None:
        """In a thread. Not while something is recorded: the files may be on the same disk."""
        if helpers.recording():
            self.state.set("warning", "This computer records: open it when the recording has ended")
            return
        self._reads = got = []

        def read():
            try:
                got.append(how(path))
            except Exception as error:  # whatever the libraries say about a damaged file
                got.append(f"{path.name} cannot be read: {' '.join(str(error).split())[:200] or repr(error)}")
        threading.Thread(target=read, name="image for a template", daemon=True).start()
        self.state.set("busy", f"Reading {path.name}")
        self._look_at_image(got, then)

    def _look_at_image(self, got: list, then) -> None:
        if got is not self._reads:  # another one was chosen meanwhile
            return
        if not got:
            QtCore.QTimer.singleShot(WAIT_MS, self, lambda: self._look_at_image(got, then))
            return
        self._reads = None
        if isinstance(got[0], str):
            self.state.set("warning", got[0])
            return
        then(got[0])

    def show_reference(self, image: QtGui.QImage) -> None:
        self.ways.setCurrentIndex(DRAW)
        self.of_reference.show()
        self._see()
        self.picture.show_reference(image)
        self.reference_light.take(image)
        self.reference_light.show()
        self._draw_reference()
        self.move_btn.setChecked(True)
        self._make()

    def _draw_reference(self, *_) -> None:
        if self.picture.reference is not None:
            self.picture.reference = self.reference_light.painted()  # as large as before, so it stays where it lies
            self.picture.update()

    def show_image(self, mean: np.ndarray, um: float = 0.0) -> None:
        """um: of a pixel, if it is known."""
        self.ways.setCurrentIndex(DRAW)
        self._mean, self._scaled = np.asarray(mean, np.float32), {}
        self.of_image.show()
        self.light.show()
        if um > 0 and um != self.pixel.value():
            self.pixel.setValue(um)
        self._draw_image()
        self._make()

    def _draw_image(self, *_) -> None:
        if self._mean is None:
            return
        as_vessels = self.vessels.isChecked()
        if as_vessels not in self._scaled:
            small, _by = own_making.small_enough(self._mean)
            self._scaled[as_vessels] = one = look.of_vessels(small) if as_vessels else look.on_scale(small[None], np.percentile(small, look.VESSELS)[None] + [0, 1e-6])[0]
        one = self._scaled[as_vessels]
        if self._shown is not one:
            self._shown = one
            h, w = one.shape
            self.light.sensor_size = w, h
            self.light.show_frame(one, (0, 0, w, h), 1)
        self.picture.show_image(self.light.painted(one), *self._size())

    def _size(self) -> tuple[float, float]:
        """Width and height of the image in the unit of the template."""
        h, w = self._mean.shape
        unit = recipe.UNITS[self.unit.currentData()]
        one = self.pixel.value() / 1000 / unit if self.pixel.value() and unit else EMPTY / max(w, h)
        return w * one, h * one

    def _new_scale(self, *_) -> None:
        """What was drawn stays where it is on the image."""
        if self._mean is None or self.picture.image is None:
            return
        before = self.picture.of_image.width()
        if self.pixel.value() and self.unit.currentData() == "any":
            self.unit.setCurrentIndex(self.unit.findData("mm"))
        elif not self.pixel.value():
            self.unit.setCurrentIndex(self.unit.findData("any"))
        by = self._size()[0] / before
        self._drawn = [(name, tuple((x * by, y * by) for x, y in corners)) for name, corners in self._drawn]
        try:
            self.marks.setPlainText(recipe.in_lines((name, x * by, y * by) for name, x, y in recipe.places_in(self.marks.toPlainText())))
        except ValueError:
            pass  # somebody is writing there; the line under the picture says what is wrong
        self._draw_image()
        self._make()

    # ------------------------------------------------------------------ the grid
    def _all_back(self) -> None:
        self._cut = recipe.Grid()
        self._make()

    # ------------------------------------------------------------------ files
    def _open(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open a template", str(recipe.REPO_ROOT / recipe.FOLDER), "Templates (*.yaml)")
        if path:
            self.open(Path(path))

    def open(self, path: Path) -> None:
        try:
            r = recipe.read(path)
        except (OSError, ValueError) as error:
            self.state.set("warning", f"{Path(path).name}: {error}")
            return
        self._filling = True
        self.name.setText(r.title)
        self.unit.setCurrentIndex(self.unit.findData(r.unit))
        self.with_grid.setChecked(r.grid is not None)
        self.places.clear()
        if g := r.grid:
            for box, value in ((self.width_, g.width), (self.height_, g.height), (self.size, g.size), (self.gap, g.gap)):
                box.setValue(value)
            self.shape.setCurrentIndex(self.shape.findData(g.shape))
            self.area.setCurrentIndex(self.area.findData(g.area))
        self._cut = r.grid or recipe.Grid()
        if p := r.places:
            self.places.setPlainText(recipe.in_lines(p.at))
            self.p_size.setValue(p.size)
            self.p_inner.setValue(p.inner)
            self.p_parts.setValue(p.parts)
            self.p_shape.setCurrentIndex(self.p_shape.findData(p.shape))
        self.marks.setPlainText(recipe.in_lines(r.marks))
        self.recipe, self._drawn, self._before, self._touched = r, list(r.drawn), [], True
        self.ways.setCurrentIndex(0 if r.grid else PLACES if r.places else DRAW)
        self._filling = False
        self._list_drawn(-1)

    def _save(self) -> None:
        self._make()
        if not self.save_btn.isEnabled():
            return
        name = "".join(c if c.isalnum() else "_" for c in self.recipe.title.lower()).strip("_") or "template"
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save the template", str(Path.home() / f"{name}.yaml"), "Templates (*.yaml)")
        if not path:
            return
        path = Path(path) if path.lower().endswith(".yaml") else Path(path + ".yaml")
        try:
            recipe.write(path, self.recipe)
        except (OSError, ValueError) as error:
            self.state.set("error", f"It could not be saved: {error}")
            return
        self.saved = path
        self.accept()
