"""A z series in 3D, with its dendrites and spines (engine: reconstruct.py, render.py). Opened from the data viewer. Experimental.

The pictures are calculated in a thread and the reconstruction in a process, so nothing slow runs in the thread of the window. Both wait
while anything is recorded.

Everything is shown, or some dendrites: they are chosen by clicks along them in the view from above (engine: dendrite.py) and have a job of their own, which cuts
them out of the images that are there. So it takes a second or two.

First come the images. Then dendrites and spines are looked for by themselves, if that is ticked and there is a network: the one that was chosen, or
the newest one that was trained with the answers of the page Quests.
"""

from __future__ import annotations

import threading
import time
from dataclasses import replace
from pathlib import Path

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, icon

from ...engine import profiles
from ...engine.config import resolve_path, rig_name
from ...engine.files import record_folder
from ...engine.formats import stem_of
from ...engine.quests.newest import Newest
from ...engine.twophoton import corrected, dendrite, headset, reconstruct, render, secondlook, sharpen, solid, spines, stackcheck, zlayout
from ...engine.twophoton.hologram import Look
from ...engine.twophoton.psf import log_for, offered, remarks
from ...engine.twophoton.settings import channel_words
from .. import tables, theme
from ..borders import SIDE, UP, Borders
from ..detach import fit, mark
from ..lut_strip import SceneLut
from . import headset_window, scale_window

Qt = QtCore.Qt
OVER = 0.5  # of their colour have dendrites and spines over the images in the headset: what is below them is still seen
COLUMNS = {"No.": "number", "z (µm)": "z_um", "y (µm)": "y_um", "x (µm)": "x_um", "Length (µm)": "length_um", "Volume (µm³)": "volume_um3",
           "Probability": "probability", "Dendrite": "dendrite"}
SHORT_Z = "Control the z-spread"
SHORT_Z_TIP = (f"Only for viewing: z is drawn at {100 * render.Z_DRAWN:.3g} % of its length, so that dendrites look round. The data really have a larger spread in z, "
               "from the blur of the microscope, and are not changed")
LOOK_TIP = "Turns the stack to this side. Only the view changes"
STOP_TIP = "Stops this calculation. The recording is not changed"
# rotations of (x, y, z): the depth goes down on the screen in the two from the edge
SEEN = {"Look from above": render.turned(0, 0), "Look from the front": render.turned(0, -90),
        "Look from the side": np.array([[0, 1, 0], [0, 0, 1], [1, 0, 0]], float)}
ABOVE, TILTED = (render.turned(0, 0), 1.0), (render.turned(0, -50) @ render.around(20), 0.9)  # first view, turn and zoom; of a model, so that its flat picture is seen below it
CLICKS = "Click on a dendrite to choose all of it, or draw over a part of it. Right button: move, wheel: zoom."
EDIT = "Drag a point to correct a line, click on a line to add one, right click to remove."
HIT = 9  # pixels of the screen around a point or a line
QUIET_S = 0.25  # after this the model is drawn finely; while it is turned, quickly
SOON_S = 0.5  # a picture that takes longer is told
ROUGH = 250_000  # pixels of a picture that is drawn quickly
INFERRED = "inferred"  # the PSF, from the images
BARS = (0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500)  # µm


def layout_of(movie, cfg) -> zlayout.Layout | None:
    return zlayout.layout_of(movie, zlayout.um_for(cfg.get("stack3d") or {}, movie))


class _Painter:
    """Draws the newest view that was asked for, in a thread. Also for hologram_window.py, with functions of its own."""

    def __init__(self, loads=reconstruct.load_scene, draws=render.draw):
        self._loads, self._draws = loads, draws
        self._wake, self._lock = threading.Event(), threading.Lock()
        self._load = self._want = self._got = None
        self.scene = None  # used by the window only to find places in the picture
        self.error = ""
        self.since = None  # it draws since then
        self._closing = False
        threading.Thread(target=self._run, name="3D view", daemon=True).start()

    def load(self, *what):
        with self._lock:
            self._load = what
        self._wake.set()

    def draw(self, turn, **how):
        with self._lock:
            self._want = (turn, how)
        self._wake.set()

    def not_needed(self) -> bool:
        """Another view was asked for, while this one is still drawn."""
        return self._want is not None or self._load is not None or self._closing

    def take(self):
        with self._lock:
            got, self._got = self._got, None
        return got

    def close(self):
        self._closing = True
        self._wake.set()

    def _run(self):
        while not self._closing:
            self._wake.wait()
            self._wake.clear()
            with self._lock:
                load, self._load = self._load, None
                want, self._want = self._want, None
            try:
                if load is not None:
                    self.scene = self._loads(*load)
                if want is not None and self.scene is not None:
                    self.since = time.monotonic()
                    picture = self._draws(self.scene, want[0], **want[1])
                    if picture is not None:
                        with self._lock:
                            self._got = (picture, *want, self.scene)
                self.error = ""
            except Exception as error:  # a file that another start has just replaced
                self.error = str(error)
            self.since = None


def _draw(scene, turn, model, short, **how):
    """model: of what and how finely, for solid.draw; it gives (picture, what is seen at each pixel). None: the images."""
    if model is None or scene.solid is None:
        return render.draw(scene.seen(short), turn, **how)
    return solid.draw(scene.solid, turn, {k: c for k, c in how["colors"].items() if k in render.SURFACES}, **model, flat=how["volume"], table=how["table"],
                      chosen=how["chosen"], chosen_color=how["chosen_color"])


class _Ways:
    """Follows the chosen dendrites, in a thread. Only the newest choice counts. Each dendrite is chosen as (how, places): "whole" from one place (y, x), "along" a
    line that was drawn over it, or "points" of it, which is what the others become."""

    def __init__(self):
        self._wake, self._lock = threading.Event(), threading.Lock()
        self._want = self._got = self._key = self._finder = None
        self.error, self._closing = "", False
        threading.Thread(target=self._run, name="follow dendrite", daemon=True).start()

    def ask(self, folder, images, picked):
        """images: which ones lie in this folder (Plan.images). picked: none: only gets ready."""
        with self._lock:
            self._want, self._got = (folder, images, tuple(picked)), None
        self._wake.set()

    def take(self):
        """(what was asked, the same as points, ways)"""
        with self._lock:
            got, self._got = self._got, None
        return got

    def close(self):
        self._closing = True
        self._wake.set()

    def _run(self):
        done = {}  # of what was chosen: its points, its way
        while not self._closing:
            self._wake.wait()
            self._wake.clear()
            with self._lock:
                want, self._want = self._want, None
            if want is None:
                continue
            folder, images, picked = want
            try:
                if images != self._key:
                    self._finder, done = None, {}  # its memory first
                    with np.load(Path(folder) / "images.npz") as f:
                        self._finder = dendrite.Finder(f["images"], f["size_um"])
                    self._key = images
                found = [done.get(one) or self._follow(*one) for one in picked]
                done = {**dict(zip(picked, found)), **{("points", points): (points, way) for points, way in found}}
                self.error = ""
                with self._lock:
                    self._got = picked, [("points", points) for points, _ in found], [way for _, way in found]
            except Exception as error:
                self.error = f"The dendrite could not be followed: {error}"

    def _follow(self, how, places):
        if how == "whole":
            places = self._finder.whole(*places[0])
        elif how == "along":
            places = self._finder.along(places)
        points = tuple(self._finder.place(*p) for p in places)
        return points, self._finder.way(points)


class View(QtWidgets.QWidget):
    """Drag: turn. Drag with the right button: move. Wheel: zoom. Double click: as at first."""

    turned = QtCore.Signal()
    clicked = QtCore.Signal(float, float)  # place in the picture
    shifted = QtCore.Signal()  # moved, zoomed or of another size: only pictures that are drawn for one place on the screen need it
    dragged = QtCore.Signal(int, float, float)  # while it is still: one of the dots, to this place in the picture
    drew = QtCore.Signal(object)  # while it is still: places in the picture along a line that was drawn with the mouse
    taken = QtCore.Signal(float, float)  # while it is still: a right click

    def __init__(self):
        super().__init__()
        self.setMinimumSize(320, 280)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("Drag: turn. Right button: move. Wheel: zoom. Double click: back to the first view")
        self.setAccessibleName("3D view")
        self._image = None
        self._fine, self._middle = 1.0, (0.0, 0.0)  # pixels of the picture for each of um_per_px; what its middle shows, in those from the middle of the stack
        self.um_per_px, self.extent = 1.0, (1.0, 1.0)  # µm of a pixel of the picture; width and height of the stack
        self.z_drawn = 1.0  # part of its length with which z is drawn
        self.first = lambda: ABOVE  # turn and zoom of the first view
        self.lines, self.dots = [], np.zeros((0, 3))  # places like this one: lines, and points on them
        self.still = False  # dragging draws a line or moves a dot, and does not turn it
        self._line, self._dot = [], None  # places on the screen of the line that is being drawn; which dot is being moved
        self.place = None  # (x, y, z) in cubes from the middle: four lines point at it from every side
        self._press = None
        self._numbers = theme.label("", "numbers")  # never seen: what is painted here has its font
        self._numbers.setParent(self)
        self._numbers.hide()
        self.reset()

    def reset(self):
        (self.turn, self.zoom), self.moved = self.first(), QtCore.QPointF(0, 0)
        self.turned.emit()
        self.update()

    def look(self, turn):
        self.turn = turn
        self.turned.emit()

    def set_picture(self, rgb, turn=None, fine=1.0, middle=(0.0, 0.0)):
        self._data = np.ascontiguousarray(rgb)  # QImage does not keep it
        self._drawn = self.turn if turn is None else turn  # this picture, while the next one is on its way
        self._fine, self._middle = fine, middle
        h, w = rgb.shape[:2]
        self._image = QtGui.QImage(self._data.data, w, h, 3 * w, QtGui.QImage.Format.Format_RGB888)
        self.update()

    def clear(self):
        self._image = None
        self.update()

    def _scale(self) -> float:
        """Pixels of the screen for one of um_per_px, as a picture of the whole stack has them."""
        return self.zoom * self.um_per_px * 0.92 * min(self.width() / self.extent[0], self.height() / self.extent[1])

    def _corner(self) -> QtCore.QPointF:
        s, size = self._scale(), self._image.size()
        return self._on_screen(self._middle) - QtCore.QPointF(size.width(), size.height()) * (s / self._fine / 2)

    def _on_screen(self, at) -> QtCore.QPointF:
        """at: to the right and down from the middle of the stack, in um_per_px."""
        return QtCore.QPointF(self.width() / 2, self.height() / 2) + self.moved + QtCore.QPointF(*(float(v) for v in at)) * self._scale()

    def asked(self) -> tuple[tuple, float, tuple]:
        """What this view shows just now, for a picture that is drawn as finely as the screen shows it: (width, height), µm of a pixel, µm in its middle."""
        px, ratio = self._scale() / self.um_per_px, self.devicePixelRatioF()
        return (round(self.width() * ratio), round(self.height() * ratio)), 1 / (px * ratio), (-self.moved.x() / px, -self.moved.y() / px)

    def paintEvent(self, _ev):
        p, t = QtGui.QPainter(self), theme.current()
        p.fillRect(self.rect(), QtGui.QColor(theme.COLOR["image_background"]))
        if self._image is None:
            return
        p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        s = self._scale()
        p.drawImage(QtCore.QRectF(self._corner(), QtCore.QSizeF(self._image.size()) * (s / self._fine)), self._image)
        px = s / self.um_per_px  # of the screen, for 1 µm
        if len(self.dots) or self._line:
            self._draw_lines(p)
        if self.place is not None:
            self._draw_place(p, self._on_screen(self._drawn[:2] @ self.place), px)
        bar = max((v for v in BARS if v * px <= self.width() / 4), default=BARS[0])
        x, y = SIZE["padding"], self.height() - SIZE["padding"]
        p.fillRect(QtCore.QRectF(x, y - 3, bar * px, 3), QtGui.QColor(t.text))
        p.setPen(QtGui.QColor(t.text))
        self._numbers.ensurePolished()
        p.setFont(self._numbers.font())
        p.drawText(QtCore.QPointF(x, y - 8), f"{bar:g} µm")
        p.setFont(self.font())
        if self.z_drawn != 1:
            self._draw_z(p, QtCore.QPointF(x + max(bar * px, 60) + 3 * SIZE["padding"], y), px)
        axes = QtCore.QPointF(self.width() - 40, self.height() - 40)
        for k, name in enumerate("xyz"):
            way = QtCore.QPointF(float(self.turn[0, k]), float(self.turn[1, k])) * 24
            p.drawLine(axes, axes + way)
            if np.hypot(way.x(), way.y()) > 6:
                p.drawText(axes + way * 1.4 + QtCore.QPointF(-3, 4), name)

    def _draw_lines(self, p):
        def seen(places):
            return [self._on_screen(self._drawn[:2] @ at) for at in places]
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        lines, dots = [QtGui.QPolygonF(seen(line)) for line in self.lines], seen(self.dots)
        if self._dot is not None:
            dots[self._dot] = self._press
        if self._line:
            lines.append(QtGui.QPolygonF(self._line))
        for color, more in ((theme.current().window, 2), (theme.current().accent, 0)):  # with a dark edge
            p.setPen(QtGui.QPen(QtGui.QColor(color), 1.5 + more))
            p.setBrush(Qt.BrushStyle.NoBrush)
            for line in lines:
                p.drawPolyline(line)
            p.setBrush(QtGui.QColor(color))
            for at in dots:
                p.drawEllipse(at, 3 + more / 2, 3 + more / 2)
        p.setBrush(Qt.BrushStyle.NoBrush)

    @staticmethod
    def _draw_place(p, at, px):
        inner, outer = max(8.0, 0.9 * px), max(16.0, 1.6 * px)  # µm, but never so short that they are not seen
        for color, width in ((theme.current().window, 4), (theme.current().accent, 2)):  # with a dark edge
            p.setPen(QtGui.QPen(QtGui.QColor(color), width))
            for way in (QtCore.QPointF(1, 0), QtCore.QPointF(-1, 0), QtCore.QPointF(0, 1), QtCore.QPointF(0, -1)):
                p.drawLine(at + way * inner, at + way * outer)

    def _draw_z(self, p, at, px):
        """That it is drawn shorter, and a bar in real µm along it if it is seen from the side."""
        words, way = f"z is drawn at {100 * self.z_drawn:.3g} % of its length", self.turn[:2, 2]
        if np.hypot(*way) > 0.3:
            long = [v * px * self.z_drawn * np.hypot(*way) for v in BARS]
            k = next((k for k, v in enumerate(long) if v >= 24), len(BARS) - 1)
            end = QtCore.QPointF(*(-np.sign(way[1] or 1) * way * BARS[k] * px * self.z_drawn))  # upwards
            p.setPen(QtGui.QPen(p.pen().color(), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
            p.drawLine(at - QtCore.QPointF(min(0.0, end.x()), 0), at - QtCore.QPointF(min(0.0, end.x()), 0) + end)
            p.setPen(QtGui.QPen(p.pen().color()))
            at, words = at + QtCore.QPointF(abs(end.x()) + SIZE["gap"], 0), f"{BARS[k]:g} µm in z, which{words[1:]}"
        if at.x() + p.fontMetrics().horizontalAdvance(words) > self.width() - 80:  # the axes are there
            words = words.replace("which is drawn at", "at").replace("is drawn at", "at").replace(" of its length", "")
        p.drawText(at, words)

    def mousePressEvent(self, ev):
        self._press = self._start = ev.position()
        self._line, self._dot = [], None
        if self.still and self._image is not None and ev.button() == Qt.MouseButton.LeftButton and len(self.dots):
            far = [(self._on_screen(self._drawn[:2] @ at) - self._press).manhattanLength() for at in self.dots]
            self._dot = int(np.argmin(far)) if min(far) < 1.4 * HIT else None

    def mouseMoveEvent(self, ev):
        if self._press is None:
            return
        way, self._press = ev.position() - self._press, ev.position()
        if ev.buttons() & Qt.MouseButton.LeftButton and not self.still:
            self.turn = render.turned(-way.x() * 0.4, way.y() * 0.4) @ self.turn
            self.turned.emit()
        elif ev.buttons() & Qt.MouseButton.LeftButton:
            if self._dot is None:
                self._line = [*(self._line or [self._start]), self._press]
            self.update()
        else:
            self.moved += way
            self.shifted.emit()
            self.update()

    def mouseReleaseEvent(self, ev):
        if self._press is None:
            return
        self._press, line, dot, left = None, self._line, self._dot, ev.button() == Qt.MouseButton.LeftButton
        self._line, self._dot = [], None
        if self._image is None:
            return

        def there(at):
            at = (at - self._corner()) * (self._fine / self._scale())
            return at.x(), at.y()
        stayed = max([(at - self._start).manhattanLength() for at in (*line, ev.position())]) < 4
        if stayed and left:
            self.clicked.emit(*there(ev.position()))
        elif stayed and self.still:
            self.taken.emit(*there(ev.position()))
        elif left and dot is not None:
            self.dragged.emit(dot, *there(ev.position()))
        elif left and line:
            self.drew.emit([there(at) for at in line])
        self.update()

    def mouseDoubleClickEvent(self, ev):
        if self.still:
            return
        self._press = None
        self.reset()

    def wheelEvent(self, ev):
        before, middle = self.zoom, QtCore.QPointF(self.width() / 2, self.height() / 2)
        self.zoom = float(np.clip(self.zoom * 1.0015 ** ev.angleDelta().y(), 0.3, 30))
        at = ev.position() - middle
        self.moved = at - (at - self.moved) * (self.zoom / before)  # what is under the mouse stays there
        self.shifted.emit()
        self.update()
        ev.accept()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self.shifted.emit()


class StackWindow(QtWidgets.QWidget):
    def __init__(self, page):
        super().__init__(page, Qt.WindowType.Window)
        self.setWindowTitle("Spine3D")
        self.resize(fit(QtCore.QRect(0, 0, 1280, 900), [page.screen().availableGeometry()]).size())  # not larger than the screen
        self.page, self.engine, self.player = page, page.engine, page.player
        self.cfg = self.engine.cfg["stack3d"]
        self.whole, self.one = reconstruct.Reconstruction(self.waits), reconstruct.Reconstruction(self.waits)  # everything, the chosen dendrites
        self._alone = False  # these are shown
        self._picked, self._way, self._before = [], {}, []  # chosen dendrites, see _Ways; the way of each; what was chosen before each change
        self._follows = False  # their ways are being looked for
        self._begun = {}  # points of a dendrite: how it was chosen, what was proposed, see corrected.lines_of
        self.ways = None
        self._seen = self._lut_of = None  # scene of the picture that is seen; that of the histogram
        self._there = None  # what is seen at each pixel of a picture of the model
        self._coarse = False  # it was drawn quickly, because the view was turning
        self._again = False  # it is to be shown in another way
        self.player.beside.append(self)
        self.painter = None
        self.newest = Newest("spines", self.waits)
        self.keeper = corrected.Keeper(self.waits, self.engine._msg)
        self._rec, self._shown, self._stale = None, None, False
        self._next = False  # dendrites and spines come next, by themselves
        self._chosen, self._rows, self._saving, self._note = 0, [], None, ("", "")
        self._ends = False  # the program
        self.scale_window = self.headset_window = None
        self._shapes = (None, None)  # a scene, dendrites and spines of it as the headset gets them: None while they are made
        self._told, self._done = (), 0  # what the headset has been told of; the last wish from there
        self._asked = self._opened = self._answer = None  # path of the network that is being opened, of the last one that could be used, what came out
        self._drawn = None  # ROIs in the list
        self._turned = 0.0  # when the view was changed
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(*[SIZE["padding"]] * 4)
        columns = Borders(SIDE, "columns")
        outer.addWidget(columns)
        left = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(left)
        lay.setContentsMargins(0, 0, 4, 0)
        lay.setSpacing(SIZE["gap"])
        lay.addWidget(self._build_what())
        lay.addWidget(self._build_images())
        lay.addWidget(self._build_psf())
        lay.addWidget(self._build_network())
        lay.addStretch(1)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(left)
        columns.add(scroll, 360)
        right = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(right)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        self.status, self.working = theme.Status(), theme.Working()
        self.working.stop_btn.setToolTip(STOP_TIP)
        self.working.stopped.connect(self.job_stop)
        lay.addLayout(self.working.beside(self.status))
        rows = Borders(UP, "rows")
        lay.addWidget(rows, 1)
        self.view = View()
        self.view.first = lambda: TILTED if self.as_model.isChecked() and not self.picking else ABOVE
        self.view.turned.connect(self._stale_now)
        self.view.shifted.connect(lambda: self.solid and self._stale_now())
        self.view.clicked.connect(self._clicked)
        self.view.dragged.connect(self._dragged)
        self.view.drew.connect(self._drew)
        self.view.taken.connect(self._taken)
        upper = mark(QtWidgets.QWidget(), "3D view")
        up = QtWidgets.QVBoxLayout(upper)
        up.setContentsMargins(0, 0, 0, 0)
        up.setSpacing(SIZE["gap"])
        up.addWidget(self.view, 1)
        up.addLayout(self._build_bar())
        rows.add(upper, share=3)
        self.table = mark(QtWidgets.QTableWidget(), "Table")
        tables.set_up(self.table, COLUMNS, numbers=tuple(COLUMNS), read_only=True)
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._row_chosen)
        self.table.setMinimumHeight(120)
        self.table.hide()
        rows.add(self.table, share=1)
        columns.add(right, share=1)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)

    # ------------------------------------------------------------------ building
    @staticmethod
    def _spin(low, high, decimals, step, unit, tip, unknown="enter it"):
        w = QtWidgets.QDoubleSpinBox() if decimals else QtWidgets.QSpinBox()
        w.setRange(low, high)
        if decimals:
            w.setDecimals(decimals)
            theme.word_at_lowest(w, unknown)
        w.setSingleStep(step)
        w.setSuffix(unit)
        w.setToolTip(tip)
        w.setKeyboardTracking(False)
        return w

    def _tick_box(self, words, key, tip):
        w = QtWidgets.QCheckBox(words)
        w.setToolTip(tip)
        w.setChecked(bool(self.cfg[key]))
        w.toggled.connect(lambda on: self.cfg.__setitem__(key, on))
        return w

    def _build_what(self):
        p = theme.Panel("What to show")
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(2 * SIZE["gap"])
        self.as_images, self.as_model = QtWidgets.QRadioButton("Images"), QtWidgets.QRadioButton("Model")
        (self.as_model if self.cfg["solid"] else self.as_images).setChecked(True)
        self.as_images.setToolTip("The images themselves in 3D, with what was found over them")
        self.as_model.setToolTip("What was found, as solid shapes at their real depths. They are drawn as thick in z as they are wide, because the blur hides "
                                 "their thickness in z")
        ways = QtWidgets.QButtonGroup(p)
        for w in (self.as_images, self.as_model):
            ways.addButton(w)
            row.addWidget(w)
        row.addStretch(1)
        self.as_model.toggled.connect(self._way_changed)
        p.body.addLayout(row)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(2 * SIZE["gap"])
        self.everything, self.only = QtWidgets.QRadioButton("Everything"), QtWidgets.QRadioButton("Chosen dendrites")
        ways = QtWidgets.QButtonGroup(p)
        ways.addButton(self.everything)
        ways.addButton(self.only)
        self.everything.setChecked(True)
        self.everything.setToolTip("The whole stack, or the whole chosen region")
        self.only.setToolTip("Click the dendrites that you want. Only these are sharpened and searched for spines, which is much quicker")
        for w in (self.everything, self.only):
            row.addWidget(w)
        row.addStretch(1)
        p.body.addLayout(row)
        self.only.toggled.connect(self._what_changed)
        self.around = self._spin(1, 20, 1, 0.5, " µm", "What is farther from the middle of the dendrite is not shown. Spines are up to about 2 µm long", unknown="")
        self.around.setValue(float(self.cfg["around_um"]))
        self.around.valueChanged.connect(self._around_changed)
        self.take_back = QtWidgets.QPushButton("Take back")
        self.take_back.setToolTip("Takes the last change back")
        self.take_back.clicked.connect(self._take_back)
        self.clear_btn = QtWidgets.QPushButton("Clear")
        self.clear_btn.setToolTip("Takes all dendrites away again")
        self.clear_btn.clicked.connect(self._clear)
        self.alone_btn = QtWidgets.QPushButton("Show them")
        self.alone_btn.setToolTip("Shows only these dendrites. Their lines, with your corrections, are kept in the folder of Quests, so that a network can learn from them")
        self.alone_btn.clicked.connect(self._show_alone)
        self.change = QtWidgets.QPushButton("Change the choice")
        self.change.setToolTip("Back to everything seen from above, to add dendrites or to take them away")
        self.change.clicked.connect(self._change)
        self.one_box = QtWidgets.QWidget()
        form = QtWidgets.QFormLayout(self.one_box)
        form.setContentsMargins(0, 0, 0, 0)
        form.addRow("To each side", self.around)
        form.addRow(theme.side_by_side(self.take_back, self.clear_btn))
        form.addRow(theme.side_by_side(self.alone_btn, self.change))
        self.one_box.hide()
        p.body.addWidget(self.one_box)
        self.flat = self._tick_box("Background removed", "flat", "Takes away the light between the dendrites, which comes from other depths. Only the picture changes: "
                                   "dendrites and spines are looked for in the images as they are")
        self.flat.toggled.connect(lambda _on: setattr(self, "_again", True))
        p.body.addWidget(self.flat)
        return p

    def _build_images(self):
        p = theme.Panel("Images")
        form = theme.body_layout(p, QtWidgets.QFormLayout)
        self.channel, self.stack, self.region = (QtWidgets.QComboBox() for _ in range(3))
        self.channel.setToolTip("The channel that is shown and searched for dendrites and spines")
        self.stack.setToolTip("Which z series of this recording, if it holds several")
        self.region.setToolTip("A small region is quicker and is shown finer. Draw an ROI in the data viewer to get it in this list; its surrounding "
                               "rectangle is used.")
        self.channel.currentIndexChanged.connect(self._channel_chosen)
        self.frames = self._spin(1, 100000, 0, 1, "", "Frames that were recorded at each depth and layer")
        self.step = self._spin(0, 1000, 3, 0.5, " µm", "From one depth to the next")
        um = "Size of a pixel. That of the setup may be an estimate: volumes and lengths can only be as right as this"
        self.um_x, self.um_y = (self._spin(0, 100, 4, 0.01, " µm", um) for _ in range(2))
        for w in (self.step, self.um_x, self.um_y):
            w.valueChanged.connect(lambda _v: self._say_psf())
        for w in (self.um_x, self.um_y):
            w.valueChanged.connect(self._keep_um)
        form.addRow("Channel", self.channel)
        form.addRow("Stack", self.stack)
        form.addRow("Region", self.region)
        cells = theme.side_by_side(theme.form_field("Frames per depth", self.frames), theme.form_field("Step in z", self.step))
        form.addRow(cells)
        form.addRow(theme.side_by_side(theme.form_field("Pixel x", self.um_x), theme.form_field("Pixel y", self.um_y)))
        self.scale_btn = QtWidgets.QPushButton(scale_window.BUTTON)
        self.scale_btn.setToolTip(scale_window.TIP)
        self.scale_btn.clicked.connect(self._find_scale)
        form.addRow(self.scale_btn)
        self.frames_line = self._tick_box("Move the frames of a depth into line", "frames_in_line",
                                          "Takes out the movement of the animal in the plane before the frames are averaged")
        self.depths_line = self._tick_box("Move the depths into line", "depths_in_line",
                                          "Takes out what the check of the z series has found: jumps in x and y from one depth to the next")
        self.even_shift = self._tick_box("Also an even shift", "even_shift",
                                         "Takes out a small shift to one side with every step in z, from a tilted stage. "
                                         "Untick it if most dendrites run obliquely the same way: they would be made upright")
        self.depths_line.toggled.connect(self.even_shift.setEnabled)
        self.even_shift.setEnabled(self.depths_line.isChecked())
        form.addRow(self.frames_line)
        form.addRow(self.depths_line)
        form.addRow(self.even_shift)
        self.show_btn = QtWidgets.QPushButton("Show in 3D")
        self.show_btn.setToolTip("Prepares the images with these choices and shows them. The recording is not changed")
        self.show_btn.clicked.connect(lambda: self._start(False))
        form.addRow(self.show_btn)
        self.checked = theme.Status()  # what the check has found
        self.checked.hide()
        p.body.addWidget(self.checked)
        return p

    def _build_psf(self):
        p = theme.Panel("Sharpen with the PSF")
        form = theme.body_layout(p, QtWidgets.QFormLayout)
        self.psf = QtWidgets.QComboBox()
        self.psf.setToolTip("Takes blur out, with the point spread function measured with beads (Settings, PSF) or one inferred from the finest structures. "
                            "The recording is not changed")
        self.psf.activated.connect(lambda _k: self.cfg.__setitem__("sharpen", self.psf.currentData() is not None))
        self.psf.currentIndexChanged.connect(self._psf_chosen)
        form.addRow("PSF", self.psf)
        self.psf_um = [self._spin(0, 50, 2, 0.05, " µm", "Full width of the PSF at half of its height, without the size of the beads. A value that is too "
                                  "large makes structures that are not there") for _ in range(3)]
        for w in self.psf_um:
            w.valueChanged.connect(self._say_psf)
        form.addRow(theme.side_by_side(*(theme.form_field(f"Width {k}", w) for k, w in zip("xyz", self.psf_um))))
        self.sharp_network = self._tick_box("Also for the network", "sharp_network", "Dendrites and spines are looked for in the sharpened images. Only for a network "
                                            "that was trained with such images; others can take the changed noise for spines")
        form.addRow(self.sharp_network)
        self.psf_words = theme.label("", wrap=True)
        p.body.addWidget(self.psf_words)
        return p

    def _build_network(self):
        p = theme.Panel("Dendrites and spines")
        form = theme.body_layout(p, QtWidgets.QFormLayout)
        self.network = theme.PathEdit(self.cfg["network"])
        self.network.explain("File of the network that finds dendrites and spines")
        self.network.textChanged.connect(lambda t: self.cfg.__setitem__("network", t.strip()))
        self.network.editingFinished.connect(self._network_chosen)
        form.addRow("Network", theme.folder_row(self.network, self._choose_network))
        self.network.browse.setToolTip("Choose the network. tools/deepd3/export_model.py makes the file from a network of DeepD3 (.h5)")
        self.network.browse.setAccessibleName("Choose the network")
        self.network_um = [self._spin(0, 10, 4, 0.01, " µm", "The network gets the images in pixels of this size, usually told by its file. "
                                      "As recorded: it gets them as they are", "as recorded")
                           for _ in "xy"]
        for w, v in zip(self.network_um, self.cfg["network_um"]):
            w.setValue(float(v))
            w.valueChanged.connect(lambda _v: self.cfg.__setitem__("network_um", [w.value() for w in self.network_um]))
        form.addRow(theme.side_by_side(*(theme.form_field(f"Pixel {k} for it", w) for k, w in zip("xy", self.network_um))))
        self.limits, self._limit = {}, "spine_peak"
        for key, words, tip in (("dendrite", "Dendrites from probability", "Lower: more and thicker dendrites"),
                                ("spine_peak", "Spines from probability", "Of the brightest point of a spine, or of the second look at each mark if it comes with "
                                 "the network. Lower: more spines, and more that are none")):
            w = self.limits[key] = self._spin(0.05, 0.99, 2, 0.05, "", tip, unknown="")
            w.setValue(float(self.cfg[key]))
            w.valueChanged.connect(lambda v, k=key: self.cfg.__setitem__(self._limit if k == "spine_peak" else k, v))
            form.addRow(words, w)
        w = self.limits["max_spine_um3"] = self._spin(0.5, 500, 1, 5, " µm³", "Of the image of a spine, which is several times longer in z than the spine. Larger "
                                                      "ones are left out and counted", unknown="")
        w.setValue(float(self.cfg["max_spine_um3"]))
        w.valueChanged.connect(lambda v: self.cfg.__setitem__("max_spine_um3", v))
        form.addRow("Largest spine", w)
        self.auto = self._tick_box("By itself, when a z series is shown", "auto", "As soon as its images are there. It waits while something is recorded")
        self.auto.toggled.connect(self._auto_changed)
        form.addRow(self.auto)
        self.find_btn = QtWidgets.QPushButton("Find dendrites and spines")
        self.find_btn.setToolTip("The network looks for dendrites and spines in these images and lists them in the table")
        self.find_btn.clicked.connect(lambda: self._start(True))
        form.addRow(self.find_btn)
        self.numbers = theme.label("", "numbers", wrap=True)  # of the dendrites
        self.remarks = theme.label("", wrap=True)
        for w in (self.numbers, self.remarks):  # not in the form: there a text that wraps gets too few lines (Qt), and is cut off
            p.body.addWidget(w)
        return p

    def _build_bar(self):
        rows, row = QtWidgets.QVBoxLayout(), QtWidgets.QHBoxLayout()
        rows.setSpacing(SIZE["gap"])
        row.setSpacing(SIZE["gap"])
        self.show_parts = {}
        for key, words, tip in (("volume", "Images", "Shows or hides the images themselves"),
                                ("dendrites", "Dendrites", "Shows or hides the dendrites that were found"),
                                ("spines", "Spines", "Shows or hides the spines that were found. The table keeps them")):
            w = self.show_parts[key] = QtWidgets.QCheckBox(words)
            w.setToolTip(tip)
            w.setChecked(True)
            w.toggled.connect(self._stale_now)
            row.addWidget(w)
        row.addStretch(1)
        rows.addLayout(row)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        rows.addLayout(row)
        self.from_sides = []
        for words, turn in SEEN.items():
            b = QtWidgets.QPushButton(words)
            b.setToolTip(LOOK_TIP)
            self.from_sides.append(b)
            b.clicked.connect(lambda _on=False, t=turn: self.view.look(t))
            row.addWidget(b)
        self.short_z = self._tick_box(SHORT_Z, "short_z", SHORT_Z_TIP)
        self.short_z.toggled.connect(self._stale_now)
        row.addWidget(self.short_z)
        row.addStretch(1)
        self.headset_btn = QtWidgets.QPushButton(headset_window.BUTTON)
        self.headset_btn.setToolTip(headset_window.TIP)
        self.headset_btn.clicked.connect(self._to_headset)
        row.addWidget(self.headset_btn)
        self.save_btn = QtWidgets.QPushButton("Save results")
        self.save_btn.setIcon(icon("floppy-disk"))
        self.save_btn.setToolTip("Stack, masks for more training in DeepD3 and tables, in a new folder beside the other records of this recording")
        self.save_btn.clicked.connect(self._save)
        row.addWidget(self.save_btn)
        rows.addStretch(1)
        self.lut = SceneLut(limits=(0.0, 204.0))  # contrast and colours of the images; a little brighter than they are
        self.lut.setFixedWidth(320)
        self.lut.changed.connect(self._stale_now)
        self.lut.color_chosen.connect(self._color_chosen)
        self._own_color = None  # chosen here
        both = QtWidgets.QHBoxLayout()
        both.setSpacing(SIZE["padding"])
        both.addLayout(rows, 1)
        both.addWidget(self.lut)
        return both

    def _color_chosen(self, _channel, name):
        """Only here: beside the green dendrites and the pink spines the images are often better in another colour than that of their channel."""
        self._own_color = name
        self.lut.set_color(name)

    # ------------------------------------------------------------------ the recording
    def waits(self) -> bool:
        """Raw data come first: nothing is calculated while anything is recorded on this computer."""
        return self.player.busy() or self.player.gentle()

    def open(self, rec):
        """A finished recording, as the data viewer shows it."""
        if self.painter is None:
            self.ways = _Ways()
            self.painter = _Painter(draws=_draw)
        new = self._rec is not rec
        self._rec = rec
        self.show()
        self.raise_()
        self.activateWindow()
        self.timer.start(33)
        if new:
            self._forget()
            self.setWindowTitle(f"{rec.base}: Spine3D")
            self.movies = [m for m in rec.movies if layout_of(m, self.engine.cfg) is not None]
            self.channel.blockSignals(True)
            self.channel.clear()
            self.channel.addItems([channel_words(self.engine.cfg, m.suffix) for m in self.movies])
            self.channel.blockSignals(False)
            self._channel_chosen()
            self._drawn = None
        if new:
            self._fill_psf()
        self._fill_regions()
        if new:
            self.newest.look()
            self._network_chosen()
            if self.missing():
                self._note = "idle", self.missing()
            else:
                self._start(False)

    def _forget(self):
        self.whole.close(self._saving)
        self._forget_one()
        self.everything.setChecked(True)
        self._shown, self._seen, self._chosen, self._note, self._again = None, None, 0, ("", ""), False
        self.view.clear()
        self.view.reset()
        self._fill_table()

    # ------------------------------------------------------------------ everything, or chosen dendrites
    @property
    def job(self) -> reconstruct.Reconstruction:
        """Of what is shown."""
        return self.one if self._alone else self.whole

    @property
    def picking(self) -> bool:
        return self.only.isChecked() and not self._alone

    def _forget_one(self):
        self.one.close(self._saving)
        self._alone, self._picked, self._way, self._before, self._follows, self._begun = False, [], {}, [], False, {}
        self._mark()

    def _what_changed(self, only: bool):
        self._alone = only and self.one.has("read")  # chosen before
        self.view.reset()
        self._chosen, self._note = 0, ("", "")
        if only:
            if self.whole.step in ("network", "find") or self._alone:
                self.whole.stop()  # it goes on when everything is shown again
            self._ask_way()
        else:
            self.one.stop()
        self._next = (self.auto.isChecked() or self.as_model.isChecked()) and not self.job.has("find")
        self._fill_table()
        self._mark()

    def _ask_way(self):
        if self.picking and self.whole.has("read") and not self.waits():
            self.ways.ask(self.whole.folder, self.whole.plan.images, self._picked)

    @property
    def solid(self) -> bool:
        """The model is seen, or will be as soon as it is there."""
        return self.as_model.isChecked() and not self.picking and self.job.has("find")

    def _way_changed(self, model: bool):
        self.cfg["solid"] = model
        self._stale = True
        if model:
            if np.allclose(self.view.turn, ABOVE[0]) and not self.picking:
                self.view.reset()
            if self._rec is not None and not self.picking and not self.job.has("find"):
                if self.job.state == "idle" and self.job.has("view"):
                    self._start(True)  # it says what is missing
                self._next = self.job.state != "idle" and self.job.step not in ("network", "find")

    def _around_changed(self, um):
        self.cfg["around_um"] = um
        self._again = self._again or self._alone

    def _take_back(self):
        if self._before:
            self._pick(self._before.pop(), keep=False)

    def _clear(self):
        self._pick([])

    def _pick(self, picked, keep=True):
        """picked: of each dendrite how it was chosen, see _Ways."""
        if keep:
            self._before.append(self._picked)
        self._picked, self._note = picked, ("", "")
        self._follows = bool(picked)
        self.alone_btn.setEnabled(False)  # until their ways were found
        self._ask_way()
        self._mark()

    def _followed(self, asked, picked, ways):
        """The ways were found. A click on nothing that could be followed is forgotten."""
        self._follows = False
        for (how, places), (_, points), way in zip(asked, picked, ways):
            self._begun[points] = self._begun[places] if how == "points" else (how, places, points, way)
        self._way = {one: way for one, way in zip(picked, ways) if len(way) > 1}
        self._picked = list(self._way)
        if len(self._way) < len(picked):
            self._before = self._before[:-1]
            self._note = "warning", "No dendrite could be followed there. Draw over it instead."
        self._mark()

    @property
    def _found(self) -> list:
        return [self._way[one] for one in self._picked if one in self._way]

    def _place(self, x, y) -> tuple | None:
        """(y, x) in µm at a place in the picture from above, or None outside the images."""
        scene, middle = self._seen, self.view._image.width() / 2
        at = render.from_above(scene, x - middle, y - middle)
        return at if all(0 < v < end for v, end in zip(at, scene.extent_um[1:])) else None

    def _hit(self, at) -> tuple:
        """(dendrite or None, its point or None) at (y, x) in µm."""
        reach = HIT * self._seen.cube_um / self.view._scale()
        for n, (how, points) in enumerate(self._picked):
            if how != "points":
                continue
            far = [np.hypot(*np.subtract(p[-2:], at)) for p in points]
            if min(far) < reach:
                return n, int(np.argmin(far))
        for n, one in enumerate(self._picked):
            if (way := self._way.get(one)) is not None and np.hypot(*(way[:, 1:] - at).T).min() < reach:
                return n, None
        return None, None

    def _with(self, n, points) -> list:
        """What was chosen, with other points of dendrite n; with fewer than two it is gone."""
        points = tuple(points)
        self._begun.setdefault(points, self._begun.get(self._picked[n][1]))
        return [*self._picked[:n], *([("points", points)] if len(points) > 1 else []), *self._picked[n + 1:]]

    def _can_pick(self) -> bool:
        return self.picking and self._seen is not None and self._seen.folder == self.whole.folder

    def _pick_at(self, x, y):
        at = self._place(x, y) if self._can_pick() else None
        if at is None:
            return
        n, k = self._hit(at)
        if n is None:
            self._pick([*self._picked, ("whole", (at,))])
        elif k is None:  # one more point of this line
            way, points = self._way[self._picked[n]], self._picked[n][1]
            new = int(np.hypot(*(way[:, 1:] - at).T).argmin())
            order = [int(np.hypot(*(way[:, 1:] - p[-2:]).T).argmin()) for p in points]
            k = sum(o < new for o in order[:-1]) or 1
            self._pick(self._with(n, [*points[:k], tuple(float(v) for v in way[new]), *points[k:]]))

    def _dragged(self, k, x, y):
        at = self._place(x, y) if self._can_pick() else None
        if at is None:
            return self._mark()  # back to where it was
        for n, (how, points) in enumerate(self._picked):
            if how != "points":
                continue
            if k < len(points):
                return self._pick(self._with(n, [*points[:k], at, *points[k + 1:]]))
            k -= len(points)

    def _drew(self, line):
        if self._can_pick():
            line = [at for at in (self._place(x, y) for x, y in line) if at is not None]
            if len(line) > 1:
                self._pick([*self._picked, ("along", tuple(line))])

    def _taken(self, x, y):
        at = self._place(x, y) if self._can_pick() else None
        n, k = self._hit(at) if at is not None else (None, None)
        if n is not None:
            points = self._picked[n][1]
            self._pick(self._with(n, [p for i, p in enumerate(points) if i != k] if k is not None else []))

    def _change(self):
        self.one.close()
        self._alone, self._note, self._next = False, ("", ""), False
        self.view.reset()
        self._fill_table()
        self._pick(self._picked, keep=False)

    def _show_alone(self):
        self.whole.stop()
        self.keeper.add(self._rec.meta.get("setup") or rig_name(self.engine.cfg), profiles.split(self.engine.cfg.get("_profile") or "")[0], self.whole.plan, self.whole.folder,
                        corrected.lines_of({points: self._way["points", points] for _, points in self._picked}, self._begun))
        self._alone = True
        self.view.reset()
        self._start(False)
        self._fill_table()
        self._mark()

    def _mark(self):
        """The lines along the dendrites that are being chosen, in the view."""
        view, scene = self.view, self._seen
        view.still = self.picking
        view.lines, view.dots = [], np.zeros((0, 3))
        if self.picking and scene is not None and scene.folder == self.whole.folder:
            view.dots = np.array([render.place_of(scene, 0, *p[-2:]) for how, points in self._picked if how == "points" for p in points]).reshape(-1, 3)
            view.lines = [np.array([render.place_of(scene, *at) for at in way[::2]]).reshape(-1, 3) for way in self._found]
        view.update()

    def _channel_chosen(self, *_):
        m = self.movies[max(0, self.channel.currentIndex())]
        self.layout_ = lay = layout_of(m, self.engine.cfg)
        self.stack.clear()
        for s in lay.stacks_in(m.n):
            self.stack.addItem(f"{s + 1} of {lay.stacks}", s)
        self.frames.setValue(lay.frames)
        self.frames.setEnabled(not lay.known)
        self.step.setValue(lay.step_um)
        for w, v in zip((self.um_x, self.um_y), lay.um_per_px):
            w.blockSignals(True)  # what follows from another zoom is not kept as if somebody had entered it
            w.setValue(v)
            w.blockSignals(False)
        self._say_psf()

    def _fill_regions(self):
        """The ROIs that are drawn in the data viewer just now, as long as it shows the same recording."""
        drawn = [(r.name, r.key) for r in self.page.regions]
        if drawn == self._drawn or self.page._rec is not self._rec or self.region.view().isVisible():
            return
        self._drawn = drawn
        before = self.region.currentText()
        self.region.clear()
        self.region.addItem("Whole image", None)
        for r in self.page.regions:
            hx, hy = (r.radius, r.radius * r.aspect) if r.shape == "circle" else (r.width / 2, r.height / 2)
            self.region.addItem(f"Around {r.name}", tuple(int(round(v)) for v in (r.x - hx, r.y - hy, r.x + hx, r.y + hy)))
        self.region.setCurrentIndex(max(0, self.region.findText(before)))

    def _find_scale(self):
        if self.stack.count() == 0:
            return
        m = self.movies[self.channel.currentIndex()]
        lay = self.layout_.changed(m.n, self.frames.value(), self.step.value(), (self.um_x.value(), self.um_y.value()))
        self.scale_window = scale_window.show(self, self.scale_window, m, self._rec.layer, lay, int(self.stack.currentData()), self.waits, self.psf.count() > 3)
        self.scale_window.found.connect(self._scale_found)

    def _scale_found(self, x, y):
        self.um_x.setValue(x)
        self.um_y.setValue(y)
        if self.job.state == "idle" and not self.missing():
            self._start(self.job.has("find"))

    def _keep_um(self, *_):
        """For the next file that does not say it."""
        if not self.layout_.known:
            zlayout.keep_um(self.cfg, self.movies[max(0, self.channel.currentIndex())], (self.um_x.value(), self.um_y.value()))

    def missing(self) -> str:
        if self.stack.count() == 0:
            return "This file has no whole stack."
        if min(self.um_x.value(), self.um_y.value(), self.step.value()) <= 0:
            return "This file does not say its scale. Enter the size of a pixel and the step in z."
        return ""

    # ------------------------------------------------------------------ the PSF
    def _fill_psf(self):
        """The one that the recording names, then those of this setup, the one before the recording first."""
        own = self._rec.meta.get("psf") or None
        self.psf.blockSignals(True)
        self.psf.clear()
        self.psf.addItem("Not sharpened", None)
        for d in offered(log_for(self.engine, self._rec), self._rec):
            if d is own:
                self.psf.addItem(f"Of this recording, {d['measured'][:10]}", d)
            else:
                self.psf.addItem(f"{d['measured'][:16]}, {d['wavelength_nm']:.0f} nm" if d["wavelength_nm"] else d["measured"][:16], d)
        self.psf.addItem("Inferred from the images", INFERRED)
        self.psf.addItem("Enter the widths", {})
        self.psf.setCurrentIndex(1 if self.cfg["sharpen"] else 0)
        self.psf.blockSignals(False)
        self._psf_chosen()

    def _psf_chosen(self, *_):
        d = self.psf.currentData()
        for w, v in zip(self.psf_um, (d if isinstance(d, dict) else {}).get("fwhm_um") or [None] * 3):
            if v is not None:
                w.setValue(v)
            w.setEnabled(d == {})
        self.sharp_network.setEnabled(d is not None)
        self._say_psf()

    def _psf_plan(self) -> tuple[tuple, str]:
        """(widths in z, y, x, or zeros; name) for the calculation."""
        d, size = self.psf.currentData(), (self.step.value(), self.um_y.value(), self.um_x.value())
        if d == INFERRED:
            return (0.0, 0.0, 0.0), INFERRED
        widths = tuple(w.value() for w in reversed(self.psf_um))
        if d is None or min(size) <= 0 or not any(sharpen.axes(size, widths)):
            return (0.0, 0.0, 0.0), ""
        return widths, d.get("id") or "entered"

    def _say_psf(self, *_):
        d, words = self.psf.currentData(), []
        size = (self.step.value(), self.um_y.value(), self.um_x.value())
        widths = [w.value() for w in reversed(self.psf_um)]
        if d is None:
            words.append("" if self.psf.count() > 3 else "No PSF was measured on this setup yet.")
        elif d == INFERRED:
            words.append("From the thinnest structures, so it is rather too wide. Better: measure the PSF with beads (Settings, PSF).")
        elif min(widths) <= 0:
            words.append("Enter all three widths.")
        elif min(size) > 0:
            words += sharpen.too_coarse(size, widths)
        if d and d != INFERRED:
            words += remarks(d, self._rec)
        self.psf_words.setText("\n".join(w for w in words if w))
        self.psf_words.setVisible(bool(self.psf_words.text()))

    # ------------------------------------------------------------------ the network
    def _choose_network(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Choose the network", str(Path(self._path()).parent), "DeepD3 for pyRIS (*.onnx)")
        if path:
            self.network.setText(path)
            self._network_chosen()

    def _path(self) -> str:
        """Of the network that was chosen, or of the newest one. Empty: there is none."""
        return self.network.text().strip() or str(self.newest.file or "")

    def _network_chosen(self):
        """The size of a pixel comes with the file. Loading a large network takes a second or more, so it is done in a thread."""
        self.network.setPlaceholderText("The newest one of Quests" if self.newest.file else "DeepD3 network (.onnx)")
        path = self._path()
        if path == self._asked or not path or self.waits():
            return
        self._asked = path

        def run():
            try:
                if not (found := spines.missing()):
                    network = spines.Network(path, 1)
                    found = network.um_per_px, secondlook.KEY in network.about
                self._answer = path, found
            except Exception as error:
                self._answer = path, f"The network cannot be used: {error}"
        threading.Thread(target=run, name="open network", daemon=True).start()

    def _network_opened(self, path, found):
        if path != self._path():
            return
        if isinstance(found, str):
            self._note = "error" if self.network.text().strip() else "idle", found
        else:
            self._opened, (um, looks_again) = path, found
            for w, v in zip(self.network_um, um):
                w.setValue(v or w.value())  # a file that does not say it changes nothing
            self._limit = "spine_likely" if looks_again else "spine_peak"  # each is kept, and comes back with such a network
            self.limits["spine_peak"].setValue(float(self.cfg[self._limit]))

    # ------------------------------------------------------------------ calculating
    def _start(self, find: bool):
        if self.waits():
            self._note = "idle", "Something is being recorded. Start this when it has ended."
            return
        if text := self.missing():
            self._note = "warning", text
            return
        if find:
            if text := spines.missing() or ("" if self._path() else "Choose a network first."):
                self._note = "warning", text
                return
            if not Path(self._path()).is_file():
                self._note = "error", "The file of the network was not found."
                return
        m = self.movies[self.channel.currentIndex()]
        lay = self.layout_.changed(m.n, self.frames.value(), self.step.value(), (self.um_x.value(), self.um_y.value()))
        (psf_um, psf_name), way = self._psf_plan(), {}
        same = self.page._rec is self._rec and lay == self.page._layout
        plan = reconstruct.Plan(
            m.source, str(m.records or ""), lay, self._rec.layer, int(self.stack.currentData()), self.region.currentData(),
            self.frames_line.isChecked(), self.depths_line.isChecked(), self.even_shift.isChecked(), psf_um, psf_name, self.sharp_network.isChecked(),
            self._path(), tuple(w.value() for w in self.network_um),
            spines.Settings(**{key: float(self.cfg[key]) for key in ("dendrite", "spine_peak", "spine_likely", "max_spine_um3")}),
            self.page._checked.get(int(self.stack.currentData())) if same else None, guess_psf=psf_name == INFERRED, flat=self.flat.isChecked())
        if self.whole.plan is not None and not plan.same_images(self.whole.plan):  # others than those in which the dendrite was chosen
            self._forget_one()
            self.view.reset()
            self.everything.setChecked(True)
        self._note, self._next, self._again = ("", ""), not find, False
        if not find:
            self._chosen = 0
        if self._alone:
            way = {"ways": tuple(tuple(tuple(float(v) for v in at) for at in way) for way in self._found), "around_um": self.around.value(), "source": str(self.whole.folder), "found": self.whole.plan.found}
        self.job.start(replace(plan, **way), find)

    def job_stop(self):
        self.job.stop()
        self._note, self._next, self._again = ("idle", "Stopped."), False, False

    def _auto_changed(self, on):
        self._next = on and not self.job.has("find")

    def _go_on(self):
        """Dendrites and spines, once the images are there and the network was opened: its file says which pixels it wants."""
        path = self._path()
        if path != self._asked:
            self._network_chosen()  # a newer one has come meanwhile, or something was recorded when it should have been opened
        elif path and path == self._opened and (self.auto.isChecked() or self.as_model.isChecked()) and self.job.has("view") and not self.job.error:
            self._start(True)

    def _stale_now(self, *_):
        self._stale = True
        self._turned = time.monotonic()

    def _tick(self):
        self.whole.poll()
        self.one.poll()
        if self._answer is not None:
            answer, self._answer = self._answer, None
            self._network_opened(*answer)
        self._fill_regions()
        waits = self.waits()
        if (self.job, self.job.scene_number) != self._shown and self.job.has("shown") and not waits:
            self._shown = self.job, self.job.scene_number
            self.painter.load(self.job.folder, self.job.has("find"))
            self._stale = True
            self._fill_table()
        if self._again and not waits and self.job.has("read"):
            self._start(self.job.has("find") or self.job.state != "idle" and not self._next)
        if self._next and self.job.state == "idle" and not waits and not self.picking:
            self._go_on()
        if self.ways is not None and (got := self.ways.take()) is not None and got[0] == tuple(self._picked):
            self._followed(*got)
        if self._coarse and time.monotonic() - self._turned > QUIET_S:
            self._stale, self._coarse = True, False
        if self._stale and not waits and self.job.has("shown"):
            self._stale = False
            colors = {k: QtGui.QColor(c).getRgb()[:3] for k, c in zip(render.SURFACES, (theme.SET2[0], theme.SET2[3])) if self.show_parts[k].isChecked()}
            channel = theme.channel_color(self.engine.cfg, self.movies[self.channel.currentIndex()].suffix)
            self.lut.set_color(self._own_color or (theme.IMAGE_COLORMAP_DEFAULT if self.job.has("find") else channel))  # beside the colours of the surfaces: grey
            self._stale = False  # the strip has said that it changed
            model = None
            if self.solid:
                size, px_um, middle = self.view.asked()
                self._coarse = time.monotonic() - self._turned < QUIET_S
                rough = max(1.0, np.sqrt(size[0] * size[1] / ROUGH)) if self._coarse else 1.0
                model = {"size": tuple(max(1, round(v / rough)) for v in size), "px_um": px_um * rough, "middle_um": middle}
                if not self._coarse:  # it can take seconds: a view that is turned again does not wait for it
                    model["stop"] = self.painter.not_needed
            self.painter.draw(self.view.turn.copy(), model=model, short=self.short_z.isChecked(), colors=colors, volume=self.show_parts["volume"].isChecked(), table=self.lut.table(),
                              chosen=self._chosen, chosen_color=QtGui.QColor(theme.current().text).getRgb()[:3])
        got = self.painter.take()
        if got is not None and self.job.has("shown") and got[3].folder == self.job.folder:
            if self._lut_of is not got[3]:
                self._lut_of = got[3]
                self.lut.show_values(got[3].values)
            scene = self._seen = got[3].seen(got[2]["short"])
            self.view.um_per_px, self.view.extent, self.view.z_drawn = scene.cube_um, (scene.extent_um[2], scene.extent_um[1]), scene.z_drawn
            model, self._there = got[2]["model"], None
            if model is None:
                self.view.set_picture(got[0], got[1])
            else:
                picture, self._there = got[0]
                self.view.z_drawn = 1.0
                self.view.set_picture(picture, got[1], scene.cube_um / model["px_um"], tuple(v / scene.cube_um for v in model["middle_um"]))
            self._mark()
        if self._saving is not None and not self._saving.is_alive():
            self._saving = None
        self._say(waits)
        self._tell_headset(waits)

    def _say(self, waits: bool):
        job, working = self.job, self.job.state != "idle"
        if job.state == "waits" or self._saving is not None and waits:
            self.status.set("idle", "Waits: something is being recorded. It goes on by itself afterwards.")
        elif working:
            self.status.set("busy", reconstruct.WORDS[job.step])
        elif job.error:
            self.status.set("error", job.error)
        elif self.painter.error:
            self.status.set("error", self.painter.error)
        elif self._note[1]:
            self.status.set(*self._note)
        elif self.solid and (since := self.painter.since) is not None and time.monotonic() - since > SOON_S:
            self.status.set("busy", "Drawing the model finely")
        elif self.picking and job.has("shown"):
            if self.ways.error:
                self.status.set("error", self.ways.error)
            elif self._follows:
                self.status.set("busy", "Following the dendrite")
            elif many := len(self._found):
                self.status.set("ok", f"{many} dendrite{'s' * (many > 1)}, {sum(dendrite.length_um(way) for way in self._found):.0f} µm. " +
                                EDIT)
            else:
                self.status.set("idle", CLICKS)
        elif job.has("find"):
            r = job.result
            self.status.set("ok", f"{len(r['spines'])} spine{'s' * (len(r['spines']) != 1)} on {len(r['dendrites'])} "
                            f"dendrite{'s' * (len(r['dendrites']) != 1)}. Found by a network: check them against the images.")
        elif job.has("view"):
            self.status.set("ok", f"Drag to turn, wheel to zoom.{self._sharpened()}")
        if job.has("read"):
            self.checked.set(*stackcheck.words(job.plan.found, job.plan.layout))
        self.checked.setVisible(job.has("read"))
        for w in (self.show_btn, self.find_btn):
            w.setEnabled(not working)
        self.find_btn.setEnabled(not working and not self.picking)
        self.only.setEnabled(self.whole.has("shown") or self.only.isChecked())
        self.one_box.setVisible(self.only.isChecked())
        self.change.setVisible(self._alone)
        for w in (self.take_back, self.clear_btn, self.alone_btn):
            w.setVisible(not self._alone)
        self.take_back.setEnabled(bool(self._before))
        self.clear_btn.setEnabled(bool(self._picked))
        self.alone_btn.setEnabled(bool(self._found) and not self._follows and not waits)
        for w in self.from_sides:
            w.setEnabled(not self.picking)
        self.short_z.setEnabled(not self.solid)
        self.working.set(job.part if working else None)
        self.save_btn.setEnabled(not working and job.has("view") and self._saving is None and not waits)
        for k in render.SURFACES:
            self.show_parts[k].setEnabled(job.has("find"))

    def _sharpened(self) -> str:
        sharp = self.job.sharp
        if not self.job.plan.sharpened:
            return ""
        if sharp["why"]:
            return f" Not sharpened, because no PSF could be inferred: {sharp['why']}."
        z, _y, x = sharp["psf_um"]
        return f" Sharpened with {'an inferred' if self.job.plan.guess_psf else 'the'} PSF, {x:.2g} µm wide and {z:.2g} µm long in z."

    # ------------------------------------------------------------------ spines
    def _fill_table(self):
        r = self.job.result if self.job.has("find") else None
        self._rows = r["spines"] if r else []
        self.table.blockSignals(True)
        self.table.setRowCount(len(self._rows))
        for i, s in enumerate(self._rows):
            for c, key in enumerate(COLUMNS.values()):
                v = getattr(s, key)
                self.table.setItem(i, c, QtWidgets.QTableWidgetItem(str(v) if isinstance(v, int) else f"{v:.2f}"))
        self.table.clearSelection()
        self.table.blockSignals(False)
        self.table.setVisible(r is not None)
        self.numbers.setText("\n".join(f"Dendrite {d.number}: {d.length_um:.0f} µm, {d.spines} spines, {d.spines_per_um:.2f}/µm"
                                       for d in (r["dendrites"][:5] if r else ())))
        words = []
        if r and len(r["dendrites"]) > 5:
            words.append(f"and {len(r['dendrites']) - 5} more, in the saved table")
        if r and r["answers"]:
            words.append(f"The probability of a spine is that of a second look at each mark, learned from {r['answers']:,} answers of people.")
        if r and r["left_out"]:
            words.append("Left out: " + ", ".join(f"{n} x {why}" for why, n in r["left_out"].items()))
        if r:
            words.append("Volumes and lengths are those of the image, which is longer in z than the spine.")
        self.remarks.setText("\n".join(words))
        for w in (self.numbers, self.remarks):
            w.setVisible(bool(w.text()))

    def _row_chosen(self):
        rows = self.table.selectionModel().selectedRows()
        self._chosen = self._rows[rows[0].row()].number if rows else 0
        self._stale = True

    def _clicked(self, x, y):
        if self.picking:
            self._pick_at(x, y)
        elif self.job.has("find") and self._seen is not None and self._seen.surfaces and self.show_parts["spines"].isChecked():
            if self._there is not None:
                around = self._there[max(0, int(y) - 3):int(y) + 4, max(0, int(x) - 3):int(x) + 4]
                number = -int(around.min(initial=0))
            else:
                number = render.spine_at(self._seen, self.view.turn, x, y)
            if number:
                self.table.selectRow(number - 1)
            else:
                self.table.clearSelection()

    # ------------------------------------------------------------------ in a VR headset
    def _to_headset(self):
        if self.headset_window is None:
            self.headset_window = headset_window.HeadsetWindow(self, "Spine3D in a VR headset")
        self.headset_window.open()

    def _tell_headset(self, waits: bool):
        """What is seen here: everything or the chosen dendrites, as images or as a model."""
        w = self.headset_window
        if w is None or not w.isVisible():
            return
        shown, scene = None, self._seen
        if w.offer is not None and not waits and scene is not None and self.job.has("shown") and scene.folder == self.job.folder:
            wishes = w.offer.take_wishes()
            if wishes is not None:
                self._from_headset(wishes)
            shapes = self._shapes_of(scene) if self.job.has("find") and scene.solid is not None and not self.picking else ()
            if shapes is not None:  # else they are being made, and the headset keeps what it has
                shown = self._for_headset(w.offer, scene, shapes)
        w.follow(waits, shown)

    def _shapes_of(self, scene) -> tuple | None:
        if self._shapes[0] is not scene:
            self._shapes = scene, None

            def make():
                made = solid.scenes(scene.solid, scene)
                if self._shapes[0] is scene:
                    self._shapes = scene, made
            threading.Thread(target=make, name="shapes for the headset", daemon=True).start()
        return self._shapes[1]

    def _for_headset(self, offer, scene, shapes) -> headset.Shown | None:
        """Only if there is something new."""
        model, ticked, lut = self.solid and bool(shapes), {k: w.isChecked() for k, w in self.show_parts.items()}, self.lut
        limits, colors = tuple(v / 255 for v in lut.levels()), lut.colors()
        news = offer, scene, shapes, model, tuple(ticked.values()), limits, lut.curve.gamma, lut.auto.isChecked(), colors.tobytes(), self.view.turn.tobytes(), self._done
        if news == self._told:
            return None
        self._told = news
        channels = [headset.Channel("volume", "Images", scene, colors, limits, lut.curve.gamma, lut.auto.isChecked())] if ticked["volume"] else []
        for key, part, color in zip(render.SURFACES, shapes, (theme.SET2[0], theme.SET2[3])):
            if ticked[key]:
                rgb = np.array(QtGui.QColor(color).getRgb()[:3]) * (1 if model else OVER)
                channels.append(headset.Channel(key, self.show_parts[key].text(), part, rgb, solid.LIMITS, shape=True))
        return headset.Shown(tuple(channels), Look("solid" if model else "brightest"), None, self.view.turn.copy(), self._rec.base, self._done,
                             ways=(("brightest", "Images"), ("solid", "Model"))[:2 if shapes else 1])

    def _from_headset(self, wishes: dict):
        """What was set there, as if it had been set here."""
        if "way" in wishes:
            (self.as_model if wishes["way"] == "solid" else self.as_images).setChecked(True)
        if "volume" in wishes["channels"]:
            limits = wishes["channels"]["volume"]
            self.lut.put(None if limits is None else [False, 255 * limits[0], 255 * limits[1], limits[2]])
        self._done = wishes["done"]

    # ------------------------------------------------------------------ saving, the end
    def _save(self):
        job, rec = self.job, self._rec
        suffix = stem_of(job.plan.movie)
        to = record_folder(resolve_path(self.engine.cfg, self.engine.cfg["records_folder"]), rec.base) / f"{suffix}_3d{'_dendrites' if self._alone else ''}"
        folder, plan, result = job.folder, job.plan, job.result if job.has("find") else None

        def run():
            try:
                self._note = "ok", f"Saved in {reconstruct.save(folder, to, plan, result, lambda: self.waits() and not self._ends)}"
            except Exception as error:
                self._note = "error", f"Not saved: {error}"
                self.engine._msg(f"3D view of {rec.base} not saved: {error}", "ERROR")  # the window may be closed, or show another recording
        self._note = "busy", "Saving"
        self._saving = threading.Thread(target=run, name="save 3D", daemon=True)
        self._saving.start()

    def closeEvent(self, ev):
        super().closeEvent(ev)
        self.timer.stop()
        for w in (self.scale_window, self.headset_window):
            if w is not None:
                w.close()
        self._rec, self._shapes, self._told = None, (None, None), ()
        self._forget()

    def shutdown(self):
        """With the program: no process and no folder is left behind. Called from another thread: nothing of the window is touched."""
        self._ends = True
        self.keeper.close()
        if self.scale_window is not None:
            self.scale_window.job.stop()
        if self.headset_window is not None:
            self.headset_window.stop()
        if self._saving is not None:
            self._saving.join(timeout=20)
        self.whole.close()
        self.one.close()
        if self.painter is not None:
            self.painter.close()
            self.ways.close()
