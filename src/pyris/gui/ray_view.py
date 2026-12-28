"""Ray diagram on the Optics page: a small optics simulator. Elements stand in space and are seen laid out flat, from the side or from above; they
are dragged, and latch onto an optical axis, a focus or the table grid when they come close. All numbers come from engine/rays.py; no hardware is touched.

Rays have the colour of their wavelength (guidelines: data, not style). Everything else is painted with the colours of labstyle."""

from __future__ import annotations

import copy
import math

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE

from ..engine import rays as rm
from ..engine.optics import parse_bands, wavelength_color
from . import theme
from .reset_view import ResetView

VIEWS = {  # name: (coordinates across and up, from where it is seen, name of the vertical axis, matrix from space to the drawing)
    # as from the side, with the depth laid out to the right: every turn of the light by 90° is seen as one
    "Laid out flat": ((0, 2), (0, -1, 0), "height", np.array([(1, 1, 0), (0, 0, 1)])),
    "From the side": ((0, 2), (0, -1, 0), "height", np.eye(3)[[0, 2]]),
    "From above": ((0, 1), (0, 0, 1), "y", np.eye(3)[[0, 1]]),
}
BODY = {"led": 16, "laser": 40, "camera": 18, "detector": 14}  # how deep they are, in pixels
AXES = ("x", "y", "height")
LATCH_PX = 10
UNDO = 50


class RayDiagram(QtWidgets.QWidget):
    changed = QtCore.Signal(object)  # the elements to keep, None: the light path of the setup again

    def __init__(self, parent=None):
        super().__init__(parent)
        self.elements, self._start, self._notes = [], [], []  # _start: made from the light path of this setup, _notes: what is missing there
        self.selected = 0
        self._undo = []
        self._busy = False
        self._placing = ""  # kind of the element that the next click puts down
        self._latches = None
        self._latched = None
        self._stale = True

        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        lay.addWidget(self._make_column())
        right = QtWidgets.QVBoxLayout()
        right.setSpacing(4)
        lay.addLayout(right, 1)

        row = QtWidgets.QHBoxLayout()
        self.view_box = QtWidgets.QComboBox()
        self.view_box.addItems(list(VIEWS))
        self.view_box.setAccessibleName("View")
        self.view_box.setToolTip("The same microscope from the side, from above as it stands on the table, or laid out flat: there light that goes "
                                 "away from you is drawn to the right")
        self.view_box.currentIndexChanged.connect(self._view_changed)
        row.addWidget(self.view_box)
        self.show_planes = {}
        for kind, text, tip in (("image", "Image planes", "Conjugate to the sample, which is sharp there: places for a camera or a field iris"),
                                ("pupil", "Pupil planes", ("Conjugate to the pupil of the objective: places for a scan mirror, and for the image of the LED "
                                                           "if its light shall be even"))):
            box = QtWidgets.QCheckBox(text)
            box.setChecked(True)
            box.setToolTip(tip)
            box.toggled.connect(self._draw)
            row.addWidget(box)
            self.show_planes[kind] = box
        self.note = theme.ElidedLabel()
        row.addWidget(self.note, 1)
        right.addLayout(row)

        self.plot = pg.PlotWidget()
        box = self.plot.getPlotItem().vb
        box.setAspectLocked(True)
        self.plot.setLabel("bottom", "x (mm)")
        self.drawing = _Drawing(self)
        self.plot.addItem(self.drawing, ignoreBounds=True)
        self.reset_view = ResetView(self._whole)
        self.reset_view.add(self.plot)
        right.addWidget(self.plot, 1)
        self._words()

    def _make_column(self):
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFixedWidth(330)
        holder = QtWidgets.QWidget()
        scroll.setWidget(holder)
        col = QtWidgets.QVBoxLayout(holder)
        col.setContentsMargins(0, 0, 4, 0)
        col.setSpacing(SIZE["gap"])
        self.add_button = QtWidgets.QPushButton("Add")
        self.add_button.setToolTip("Choose an element, then click where it should stand")
        menu = QtWidgets.QMenu(self.add_button)
        for kind, (name, _) in rm.KINDS.items():
            if kind == "lens":
                menu.addSeparator()
            menu.addAction(name).triggered.connect(lambda _=False, k=kind: self.place(k))
        menu.addSeparator()
        for what, (name, *_) in rm.ASSEMBLIES.items():
            menu.addAction(name).triggered.connect(lambda _=False, k=what: self.place(k))
        self.add_button.setMenu(menu)
        self.delete_button = QtWidgets.QPushButton("Delete")
        self.delete_button.setToolTip("Delete the chosen element, of a scan head or beam expander both parts")
        self.delete_button.clicked.connect(self._delete)
        self.undo_button = QtWidgets.QPushButton("Undo")
        self.undo_button.setToolTip("Takes back the last change")
        self.undo_button.clicked.connect(self.undo)
        self.again_button = QtWidgets.QPushButton("Start again")
        self.again_button.setToolTip("Start again from the light path of this setup. Undo brings yours back")
        self.again_button.clicked.connect(self._start_again)
        col.addLayout(theme.side_by_side(self.add_button, self.delete_button))
        col.addLayout(theme.side_by_side(self.undo_button, self.again_button))
        self.which = QtWidgets.QComboBox()
        self.which.setToolTip("The element whose settings are shown below. A click in the picture chooses it too")
        self.which.setAccessibleName("Element")
        self.which.currentIndexChanged.connect(self._which_changed)
        col.addWidget(self.which)
        self.form = QtWidgets.QVBoxLayout()
        self.form.setSpacing(SIZE["gap"])
        col.addLayout(self.form)
        self.report = theme.StatusList()
        col.addWidget(self.report)
        col.addStretch(1)
        return scroll

    # ------------------------------------------------------------------ content
    def show_setup(self, saved, start: list[dict], notes=()):
        """saved: what was kept for this microscope, None: nothing yet. start: shown until then. notes: what is not known about it."""
        elements = copy.deepcopy(start) if saved is None else rm.read(saved)
        self._start = copy.deepcopy(start)
        notes, self._notes = self._notes, list(notes)
        if elements == self.elements:
            if notes != self._notes and self.isVisible():
                self._assess()
            return
        self._undo, self.selected = [], 0
        self._placing = ""
        self._put(elements)
        if self.isVisible():
            self._whole()

    def _put(self, elements):
        self.elements = elements
        self.selected = max(min(self.selected, len(elements) - 1), 0)
        self._stale = True
        if self.isVisible():
            self.refresh()

    def showEvent(self, ev):
        super().showEvent(ev)
        if self._stale:  # nothing is calculated before it is looked at
            self.refresh()
            self._whole()

    def refresh(self):
        """All of it: list, fields, drawing and words."""
        self._stale = False
        self._fill_which()
        self._fill_form()
        self._draw()
        self._assess()
        self.undo_button.setEnabled(bool(self._undo))
        self.delete_button.setEnabled(bool(self.elements))

    @property
    def view(self):
        return VIEWS[self.view_box.currentText()]

    def _step(self, change):
        """One change by the user, which Undo takes back."""
        before = copy.deepcopy(self.elements)
        change()
        self._done(before)

    def _done(self, before):
        if before == self.elements:
            return
        self._undo = [*self._undo[1 - UNDO:], before]
        self.refresh()
        self._keep()

    def _keep(self):
        self.changed.emit(None if self.elements == self._start else copy.deepcopy(self.elements))

    def undo(self):
        if self._undo:
            self.elements = self._undo.pop()
            self.selected = max(min(self.selected, len(self.elements) - 1), 0)
            self.refresh()
            self._keep()

    def _start_again(self):
        self._step(lambda: setattr(self, "elements", copy.deepcopy(self._start)))
        self._whole()

    def _delete(self):
        if self.elements:
            self._step(self._take_away)

    def _take_away(self):
        gone = rm.together(self.elements, self.selected)
        self.elements[:] = [e for k, e in enumerate(self.elements) if k not in gone]
        self.selected = max(min(self.selected, len(self.elements) - 1), 0)

    # ------------------------------------------------------------------ add and move
    def place(self, kind: str):
        """The next click in the drawing puts it there."""
        self._placing = kind
        self.plot.setFocus()
        self._words()
        self.drawing.setCursor(QtCore.Qt.CursorShape.CrossCursor)

    def keyPressEvent(self, ev):
        if ev.key() == QtCore.Qt.Key.Key_Escape and self._placing:
            self._stop_placing()
        else:
            super().keyPressEvent(ev)

    def _stop_placing(self):
        self._placing = ""
        self.drawing.unsetCursor()
        self._words()

    def clicked(self, at, element):
        """at: (across, up) in mm. element: what stands there, None: nothing."""
        if self._placing:
            kind = self._placing
            self._stop_placing()
            self._step(lambda: self._add(kind, at))
        elif element is not None:
            self.which.setCurrentIndex(element)

    def _add(self, kind, at):
        axes = self.view[0]
        pos = np.zeros(3)
        if self.elements:  # at the height (or the depth) of what was chosen last
            pos[:] = self.elements[self.selected]["pos"]
        pos = self._in_space(pos, at)
        across, up = np.eye(3)[list(axes)]
        if kind in rm.ASSEMBLIES:
            self._add_assembly(kind, pos, axes, across)
            return
        towards = {"sample": up, "objective": -up}.get(kind, across - up if kind in rm.FOLDS else across)
        e = rm.new(kind, pos, towards, rm.free_name(self.elements, kind))
        self.elements.append(e)
        self.selected = len(self.elements) - 1
        self._latches = rm.Latches(self.elements, self.selected)
        self._began = np.array(e["pos"], float)
        self._move_to(at)
        self._latches = None

    def _add_assembly(self, what, pos, axes, across):
        """Turned to the light that it latches onto."""
        _name, make, light = rm.ASSEMBLIES[what]
        light = across if light is None else light
        probe = rm.new("scanner", pos)  # latches onto axes and planes, as nothing here has one focus
        latched = rm.Latches([*self.elements, probe], len(self.elements)).at(pos, axes, LATCH_PX * self.drawing.mm_per_px(), self.view[3])
        if latched is not None:
            pos = latched.pos
            if latched.axis is not None:
                light = latched.axis[1] - latched.axis[0]
        self.elements += make(self.elements, pos, light)
        self.selected = len(self.elements) - 2

    def take(self, i):
        """Called when the user begins to drag an element."""
        self._before = copy.deepcopy(self.elements)
        self.selected = i
        self._latches = rm.Latches(self.elements, i)
        self._began = np.array(self.elements[i]["pos"], float)

    def drag_to(self, at):
        self._move_to(at)
        self._draw()
        self._words()

    def drop(self):
        self._latches = self._latched = None
        before, self._before = self._before, None
        if before == self.elements:
            self.refresh()
        self._done(before)
        self._words()

    def _in_space(self, pos, at) -> np.ndarray:
        """The place that is drawn at (across, up), as far away as pos."""
        pos = np.array(pos, float)
        pos[list(self.view[0])] += np.asarray(at, float) - self.view[3] @ pos
        return pos

    def _move_to(self, at):
        axes = self.view[0]
        pos = self._in_space(self._began, at)
        self._latched = self._latches.at(pos, axes, LATCH_PX * self.drawing.mm_per_px(), self.view[3])
        if self._latched is not None:
            pos = self._latched.pos
            if self._latched.towards is not None:
                rm.turn_to(self.elements, self.selected, pos, self._latched.towards)
                return
        rm.move(self.elements, self.selected, pos)

    def _words(self):
        if self._placing:
            text = f"Click where the {(rm.ASSEMBLIES | rm.KINDS)[self._placing][0]} should stand. Esc: do not add it"
        elif self._latches is not None:
            text = f"Latched: {self._latched.words}" if self._latched is not None else "Free"
        else:
            text = "Drag an element. It latches onto an optical axis, a focus or the 25 mm grid when it comes close"
        self.note.setText(text)

    # ------------------------------------------------------------------ fields of the chosen element
    def _fill_which(self):
        self._busy = True
        self.which.clear()
        self.which.addItems([e["name"] for e in self.elements])
        self.which.setCurrentIndex(self.selected)
        self._busy = False

    def _which_changed(self, i):
        if not self._busy and i >= 0:
            self.selected = i
            self._fill_form()
            self.drawing.update()

    def _view_changed(self):
        self._fill_form()
        self._draw()
        self._whole()

    def _fill_form(self):
        while self.form.count():
            old = self.form.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        self.fields = {}
        if not self.elements:
            return
        e = self.elements[self.selected]
        name = QtWidgets.QLineEdit(e["name"])
        name.setCursorPosition(0)  # a long name shows its beginning
        name.setToolTip("What this element is called in the picture and in the list")
        name.setAccessibleName("Name")
        name.editingFinished.connect(lambda: self._edited("name", name.text().strip()))
        cells = [theme.form_field("Name", name)]
        if e.get("bands"):
            cells.append(self._bands(e))
        for key, ((label, unit, lo, hi, decimals), _default) in rm.KINDS[e["kind"]][1].items():
            if e.get("bands") and key in ("low", "high", "edge"):
                continue
            cells.append(self._number(key, self._said(e, key, label), unit, lo, hi, decimals, e[key]))
        for key, (label, choices, tip) in rm.CHOICES.get(e["kind"], {}).items():
            cells.append(self._choice(key, label, choices, tip, e[key]))
        cells += [self._number(k, self._said(e, "pos", AXES[k]), "mm", -5000, 5000, 2, e["pos"][k])
                  for k in range(3) if self.view[3][:, k].any()]
        angle = self._angle(e)
        if angle is None:
            cells.append(theme.form_field("Angle", theme.label(f"Along {AXES[int(np.argmax(np.abs(e['dir'])))]}")))
        else:
            cells.append(self._number("angle", "Angle", "°", -360, 360, 1, angle))
            self.fields["angle"].setSingleStep(45)
            self.fields["angle"].setToolTip("Of the way it looks, or sends its light: 0° is to the right, 90° is up. The arrows turn it by 45°")
        for k in range(0, len(cells), 2):  # two beside each other
            row = QtWidgets.QWidget()
            lay = theme.side_by_side(*cells[k:k + 2], *([QtWidgets.QWidget()] if k + 1 == len(cells) else []))
            lay.setContentsMargins(0, 0, 0, 0)
            row.setLayout(lay)
            self.form.addWidget(row)

    @staticmethod
    def _said(e, key, label) -> str:
        return f"{label} (assumed)" if key in (e.get("assumed") or ()) else label

    def _bands(self, e):
        box = QtWidgets.QLineEdit(", ".join(f"{low:g}-{high:g}" for low, high in e["bands"]))
        box.setToolTip("In nm, for example 500-550, 590-650. A dichroic reflects all others")
        box.setAccessibleName("Passes")
        box.editingFinished.connect(lambda: self._edited("bands", box.text()))
        self.fields["bands"] = box
        return theme.form_field("Passes (nm)", box)

    def _choice(self, key, label, choices, tip, value):
        box = QtWidgets.QComboBox()
        for v, name in choices.items():
            box.addItem(name, v)
        box.setCurrentIndex(box.findData(value))
        box.setToolTip(tip)
        box.setAccessibleName(label)
        box.currentIndexChanged.connect(lambda _i: self._edited(key, box.currentData()))
        self.fields[key] = box
        return theme.form_field(label, box)

    def _number(self, key, label, unit, lo, hi, decimals, value):
        box = QtWidgets.QDoubleSpinBox()
        box.setDecimals(decimals)
        box.setRange(lo, hi)
        box.setKeyboardTracking(False)
        if unit:
            box.setSuffix(unit if unit in "×°" else f" {unit}")
        box.setValue(value)
        box.setAccessibleName(label)
        box.setToolTip("Drawn at once. (assumed): not known, so pyRIS has taken a usual value. Enter the real one")
        box.valueChanged.connect(lambda v: self._edited(key, v))
        self.fields[key] = box
        return theme.form_field(label, box)

    def _across(self, e) -> np.ndarray:
        """The direction in space that is to the right for this element. Laid out flat it is x or y."""
        k = self.view[0][0]
        if self.view[3][0, 1] and k == 0 and abs(e["dir"][1]) > abs(e["dir"][0]):
            k = 1
        return np.eye(3)[k]

    def _angle(self, e):
        across, up = self._across(e) @ e["dir"], e["dir"][self.view[0][1]]
        return None if math.hypot(across, up) < 1e-3 else round(math.degrees(math.atan2(up, across)), 1)

    def _edited(self, key, value):
        # after the signal of the field: the fields are made anew
        QtCore.QTimer.singleShot(0, self, lambda: self._step(lambda: self._set(key, value)))

    def _set(self, key, value):
        if not self.elements:
            return
        e = self.elements[self.selected]
        if key == "name":
            e["name"] = value or e["name"]
        elif key == "angle":
            across, up = self._across(e), np.eye(3)[self.view[0][1]]
            rm.move(self.elements, self.selected, e["pos"], np.cross(across, up), math.radians(value - self._angle(e)))
        elif key == "bands":
            try:
                rm.set_bands(e, parse_bands(value))
            except ValueError:
                self._fill_form()  # as it was
        elif isinstance(key, int):
            e["pos"][key] = value
            if "pos" in (e.get("assumed") or ()):
                e["assumed"] = [k for k in e["assumed"] if k != "pos"]
        elif key != "f" or value:  # a lens without a focal length is none
            rm.edited(self.elements, self.selected, key, value)

    # ------------------------------------------------------------------ drawing
    def _draw(self, *_):
        _axes, seen_from, name, look = self.view
        self.plot.setLabel("left", f"{name} (mm)")
        self.plot.setLabel("bottom", "x + y (mm)" if look[0, 1] else "x (mm)")
        self.paths = rm.paths(self.elements)
        fans = []
        for path in self.paths:
            color = wavelength_color(path.source["nm"])
            for part, points in path.fans(seen_from):
                fans.append((color, part, points @ look.T))
        planes = [p for p in rm.planes(self.paths) if self.show_planes[p.kind].isChecked()]
        self.drawing.show_all(self.elements, look, fans, planes, self._latched)

    def _assess(self):
        rows = []
        if self.elements == self._start:
            rows += [("idle", note) for note in self._notes]
        if any(e.get("assumed") for e in self.elements):
            rows.insert(0, ("warning", "Not measured on this microscope: every value marked (assumed), so also the numbers below. Type in the real ones"))
        for path in self.paths:
            rows.append(("", f"<b>{path.source['name']}</b> " + theme.secondary(f"{path.source['nm']:.0f} nm")))
            rows += path.report()
        self.report.set_rows(rows or [("idle", "No light: add an LED, a laser or a sample")])
        for label in self.report.findChildren(QtWidgets.QLabel):
            label.setWordWrap(True)  # the column is narrow

    def _whole(self):
        """All elements in view."""
        look = self.view[3]
        spots = [look @ e["pos"] + s * rm.radii(e)[0] for e in self.elements for s in (-1, 1)] or [np.zeros(2), np.ones(2) * 100]
        spots += [look @ (np.array(e["pos"]) - 25 * np.array(e["dir"])) for e in self.elements if e["kind"] in ("led", "laser")]  # its body
        lo, hi = np.min(spots, axis=0), np.max(spots, axis=0)
        self.plot.getPlotItem().vb.setRange(QtCore.QRectF(*lo, *(hi - lo)), padding=0.08)


class _Drawing(pg.GraphicsObject):
    """Everything in the plot, painted in pixels: a lens keeps its thickness at every zoom. It hears the mouse first; what is not on an element
    goes on to the plot, which moves the view."""

    def __init__(self, page: RayDiagram):
        super().__init__()
        self.page = page
        self.elements, self.fans, self.planes, self.latched = [], [], [], None
        self._look(np.eye(3)[[0, 2]])
        self._over = None
        self._dragged = False

    def show_all(self, elements, look, fans, planes, latched):
        self._look(look)
        self.elements, self.fans, self.planes, self.latched = elements, fans, planes, latched
        self.update()

    def _look(self, look):
        self.look, self.seen_from = look, rm.unit(np.cross(*look))  # to where the viewer is

    def _edge_on(self, e) -> bool:
        """It looks along the drawing, so that a symbol shows it from its edge."""
        return float(np.linalg.norm(self._flat(e["dir"]))) > 0.998

    def boundingRect(self):
        box = self.getViewBox()
        return QtCore.QRectF() if box is None else QtCore.QRectF(box.viewRect())

    def viewTransformChanged(self):
        self.prepareGeometryChange()
        self.update()

    def mm_per_px(self) -> float:
        box = self.getViewBox()
        return box.viewRect().width() / max(box.width(), 1)

    # ---- mouse
    def _near(self, pos):
        """The element at a place of the plot; of several, the one whose middle is closest."""
        mm, best = self.mm_per_px(), (math.inf, None)
        for i, e in enumerate(self.elements):
            off = np.array([pos.x(), pos.y()]) - self._flat(e["pos"])
            towards = self._flat(e["dir"])
            towards = towards / max(float(np.linalg.norm(towards)), 1)
            r = max(rm.radii(e)[0], 8 * mm)
            if e["kind"] in BODY and (size := float(towards @ towards)) > 0.01:  # the body behind it counts, too
                off = off - towards * float(np.clip(off @ towards / size, -BODY[e["kind"]] * mm, 0))
            if self._edge_on(e):
                along = abs(off @ towards)
                hit = along <= 12 * mm and math.sqrt(max(off @ off - along ** 2, 0)) <= r + 3 * mm
            else:
                hit = math.hypot(*off) <= r + 3 * mm
            if hit:
                best = min(best, (float(np.hypot(*off)), i), key=lambda v: v[0])
        return best[1]

    def hoverEvent(self, ev):
        over = None if ev.isExit() else self._near(ev.pos())
        if not self.page._placing and (over is None) != (self._over is None):
            if over is None:
                self.unsetCursor()
            else:
                self.setCursor(QtCore.Qt.CursorShape.OpenHandCursor)
        self._over = over

    def mouseClickEvent(self, ev):
        near = self._near(ev.pos())
        if ev.button() != QtCore.Qt.MouseButton.LeftButton or (near is None and not self.page._placing):
            ev.ignore()
            return
        ev.accept()
        self.page.clicked((ev.pos().x(), ev.pos().y()), near)

    def mouseDragEvent(self, ev):
        if ev.isStart():
            near = self._near(ev.buttonDownPos()) if ev.button() == QtCore.Qt.MouseButton.LeftButton and not self.page._placing else None
            self._dragged = near is not None
            if self._dragged:
                self.page.take(near)
                self._offset = np.array(self._flat(self.elements[near]["pos"])) - (ev.buttonDownPos().x(), ev.buttonDownPos().y())
        if not self._dragged:
            ev.ignore()
            return
        ev.accept()
        self.page.drag_to(np.array([ev.pos().x(), ev.pos().y()]) + self._offset)
        if ev.isFinish():
            self._dragged = False
            self.page.drop()

    # ---- painting
    def _flat(self, v) -> np.ndarray:
        return self.look @ np.array(v, float)

    def paint(self, p, *_):
        t = theme.current()
        to_px = p.transform()
        p.save()
        p.resetTransform()
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        self._px = 1 / self.mm_per_px()

        def at(v):
            return to_px.map(QtCore.QPointF(float(v[0]), float(v[1])))
        clip = to_px.mapRect(self.boundingRect())
        p.setClipRect(clip)
        self._paint_grid(p, at, clip, t)
        if self.latched is not None and self.latched.axis is not None:
            p.setPen(QtGui.QPen(QtGui.QColor(t.accent), 1.5, QtCore.Qt.PenStyle.DashLine))
            p.drawLine(*(at(self._flat(v)) for v in self.latched.axis))
        for color, part, points in self.fans:
            c = QtGui.QColor(color)
            c.setAlpha(90 if part else 200)
            p.setPen(QtGui.QPen(c, 1))
            for ray in range(points.shape[1]):
                p.drawPolyline(QtGui.QPolygonF([at(v) for v in points[:, ray]]))
        words = []
        for e in self._in_order():
            p.save()
            c = at(self._flat(e["pos"]))
            chosen = self.elements[self.page.selected] is e
            box = self._paint_element(p, e, c, QtGui.QColor(t.accent if chosen else t.text), t)
            p.restore()
            words.append((e["name"], box, t.accent if chosen else t.text))
        self._paint_planes(p, at, t, words)
        self._paint_words(p, clip, words)
        p.restore()

    def _paint_grid(self, p, at, clip, t):
        step = rm.GRID * self._px
        if step < 8:
            return
        r = self.boundingRect()
        c = QtGui.QColor(t.border)
        c.setAlpha(110)
        p.setPen(QtGui.QPen(c, 1))
        for k in range(math.ceil(r.left() / rm.GRID), math.floor(r.right() / rm.GRID) + 1):
            x = at((k * rm.GRID, 0)).x()
            p.drawLine(QtCore.QPointF(x, clip.top()), QtCore.QPointF(x, clip.bottom()))
        for k in range(math.ceil(r.top() / rm.GRID), math.floor(r.bottom() / rm.GRID) + 1):
            y = at((0, k * rm.GRID)).y()
            p.drawLine(QtCore.QPointF(clip.left(), y), QtCore.QPointF(clip.right(), y))

    def _in_order(self):
        """From far to near. Of several that face the viewer at the same place only the nearest: the others are behind it."""
        toward = np.array(self.seen_from, float)
        out = []
        for e in sorted(self.elements, key=lambda e: -float(toward @ np.array(e["pos"]))):
            facing = np.linalg.norm(self._flat(e["dir"])) < 0.3
            if facing and any(np.linalg.norm(self._flat(o["pos"]) - self._flat(e["pos"])) * self._px < 6 for o in out):
                continue
            out.append(e)
        return out[::-1]

    def _paint_element(self, p, e, c, color, t) -> QtCore.QRectF:
        """Paints it around c; gives the room it takes on the screen."""
        kind, towards = e["kind"], self._flat(e["dir"])
        clear, outer = rm.radii(e)
        r, rim = max(clear * self._px, 5), max(outer * self._px, 8)
        body = QtGui.QColor(t.control)
        p.setPen(QtGui.QPen(color, 1.5))
        p.setBrush(body)
        p.translate(c)
        if not self._edge_on(e):
            return self._paint_in_space(p, e, r, color, body).translated(c)
        angle = math.atan2(towards[1], towards[0])
        p.rotate(-math.degrees(angle))  # x: where it looks
        path = QtGui.QPainterPath()
        front = 6.0  # how far it reaches where it looks, and depth to the other side
        depth = 6.0
        if kind == "lens":
            b = min(max(0.2 * r, 3), 10)
            hollow = e["f"] < 0
            inner = b + 1 if hollow else 1
            bulge = -2 * b if hollow else 2 * b
            flat = e["shape"] == "plano"
            path.moveTo(-inner, -r)
            path.lineTo(inner, -r)
            path.quadTo(inner + bulge, 0, inner, r)  # the curved side of a plano lens is where it looks
            path.lineTo(-inner, r)
            path.quadTo(-inner - (0 if flat else bulge), 0, -inner, -r)
            glass = QtGui.QColor(color)
            glass.setAlpha(50)
            p.setBrush(glass)
            p.drawPath(path)
        elif kind == "objective":
            front, depth = 2, min(max(rm.focal_length(e) * self._px, 14), 60)
            path.addPolygon(QtGui.QPolygonF([QtCore.QPointF(*v) for v in ((0, -0.6 * r), (-0.35 * depth, -rim), (-depth, -rim), (-depth, rim),
                                                                          (-0.35 * depth, rim), (0, 0.6 * r))]))
            path.closeSubpath()
            body.setAlpha(150)
            p.setBrush(body)
            p.drawPath(path)
            p.drawLine(QtCore.QPointF(0, -r), QtCore.QPointF(0, r))
        elif kind == "iris":
            p.setPen(QtGui.QPen(color, 3, QtCore.Qt.PenStyle.SolidLine, QtCore.Qt.PenCapStyle.FlatCap))
            hole = clear * self._px
            for s in (-1, 1):
                p.drawLine(QtCore.QPointF(0, s * hole), QtCore.QPointF(0, s * max(rim, hole + 6)))
        elif kind in ("mirror", "scanner"):
            p.setPen(QtGui.QPen(color, 3))
            p.drawLine(QtCore.QPointF(0, -r), QtCore.QPointF(0, r))
            p.setPen(QtGui.QPen(color, 1))
            for y in np.arange(-r + 3, r, 6):  # the back of a mirror
                p.drawLine(QtCore.QPointF(-1, y), QtCore.QPointF(-6, y + 5))
            if kind == "scanner":
                p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                p.setPen(QtGui.QPen(color, 1, QtCore.Qt.PenStyle.DashLine))
                for turn in (-10, 10):
                    p.save()
                    p.rotate(turn)
                    p.drawLine(QtCore.QPointF(0, -r - 4), QtCore.QPointF(0, r + 4))
                    p.restore()
        elif kind == "dichroic":
            p.drawRect(QtCore.QRectF(-2, -r, 4, 2 * r))
        elif kind == "filter":
            glass = QtGui.QColor(wavelength_color((e["low"] + e["high"]) / 2))
            glass.setAlpha(110)
            p.setBrush(glass)
            p.drawRect(QtCore.QRectF(-3, -r, 6, 2 * r))
        elif kind == "sample":
            p.setPen(QtGui.QPen(color, 3))
            p.drawLine(QtCore.QPointF(0, -r), QtCore.QPointF(0, r))
        elif kind == "camera":
            half = max(e["size"] / 2 * self._px, 5)
            front, depth = 2, 18
            p.drawRect(QtCore.QRectF(-18, -half - 5, 18, 2 * half + 10))
            p.setPen(QtGui.QPen(color, 3))
            p.drawLine(QtCore.QPointF(0, -half), QtCore.QPointF(0, half))
            r = half + 5
        elif kind == "detector":
            front, depth = 2, 14
            path.moveTo(0, -r)
            path.lineTo(0, r)
            path.quadTo(-28, 0, 0, -r)
            p.drawPath(path)
        else:  # led, laser: the light comes out at x = 0
            front = 2
            depth, half = (16, max(r, 7) + 3) if kind == "led" else (40, max(r, 5) + 3)
            p.drawRect(QtCore.QRectF(-depth, -half, depth, 2 * half))
            light = QtGui.QColor(wavelength_color(e["nm"]))
            p.setPen(QtGui.QPen(light, 3))
            p.drawLine(QtCore.QPointF(0, -r), QtCore.QPointF(0, r))
            r = half
        cos, sin = abs(math.cos(angle)), abs(math.sin(angle))
        r = max(r, rim) if kind in ("iris", "objective") else r
        along = (front + depth) / 2
        middle = c + QtCore.QPointF(math.cos(angle), -math.sin(angle)) * (front - along)
        return _around(middle, cos * along + sin * r, sin * along + cos * r)

    def _paint_in_space(self, p, e, r, color, body) -> QtCore.QRectF:
        """An element that does not look along the drawing: a disc seen at an angle, with its body behind it. r: in pixels."""
        kind, n = e["kind"], np.array(e["dir"], float)
        a, b = rm.across(n)
        front = float(n @ self.seen_from) > 0
        turn = np.linspace(0, 2 * math.pi, 49)[:-1]

        def shape(points):
            path = QtGui.QPainterPath()
            path.addPolygon(QtGui.QPolygonF([QtCore.QPointF(*v) for v in points @ self.look.T * (1, -1)]))
            path.closeSubpath()
            return path

        def ring(r, u=a, v=b):
            return r * (np.cos(turn)[:, None] * u + np.sin(turn)[:, None] * v)

        disc = shape(ring(r))
        room = disc.boundingRect()
        if kind in BODY:
            half = max(r, 5) + 4
            face = np.array([half * (s * a + t * b) for s, t in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
            far = face - BODY[kind] * n
            body.setAlpha(150)
            p.setBrush(body)
            sides = [shape(np.array([face[k - 1], face[k], far[k], far[k - 1]])) for k in range(4)]
            for side in [shape(far), *sides, shape(face)][::1 if front else -1]:
                p.drawPath(side)
                room = room.united(side.boundingRect())
            if kind in ("led", "laser"):
                p.setPen(QtCore.Qt.PenStyle.NoPen)
                light = QtGui.QColor(wavelength_color(e["nm"]))
                light.setAlpha(230 if front else 110)
                p.setBrush(light)
            p.drawPath(disc)
        elif kind in ("mirror", "scanner"):
            p.setPen(QtGui.QPen(color, 1))
            back = QtGui.QPainterPath()
            back.addRect(disc.boundingRect().adjusted(-20, -20, 20, 20))
            p.save()
            if front:  # its back is hatched as when seen from the edge
                p.setClipPath(back.subtracted(disc), QtCore.Qt.ClipOperation.IntersectClip)
            for v in ring(r)[::max(1, round(48 * 6 / (2 * math.pi * r)))]:
                one, other = self._flat(v), self._flat(v - 9 * n + 2.5 * a)
                p.drawLine(QtCore.QPointF(one[0], -one[1]), QtCore.QPointF(other[0], -other[1]))
            p.restore()
            body.setAlpha(120)
            p.setBrush(body)
            p.setPen(QtGui.QPen(color, 2.5))
            p.drawPath(disc)
            p.save()
            p.setClipPath(disc, QtCore.Qt.ClipOperation.IntersectClip)
            p.setPen(QtGui.QPen(color, 1))
            if front:  # a reflection
                for x in (-0.12 * r, 0.22 * r):
                    p.drawLine(QtCore.QPointF(x - 0.25 * r, 0.25 * r), QtCore.QPointF(x + 0.25 * r, -0.25 * r))
            else:
                for x in np.arange(-2 * r, 2 * r, 6):
                    p.drawLine(QtCore.QPointF(x - r, r), QtCore.QPointF(x + r, -r))
            p.restore()
        else:
            body.setAlpha(120)
            if kind == "filter":
                body = QtGui.QColor(wavelength_color((e["low"] + e["high"]) / 2))
                body.setAlpha(110)
            p.setBrush(body)
            p.drawPath(disc)
        return room

    def _paint_planes(self, p, at, t, words):
        for plane in self.planes:
            c, axis = at(self._flat(plane.point)), self._flat(plane.axis)
            if np.linalg.norm(axis) < 0.3:
                continue  # it faces the viewer
            axis = axis / np.linalg.norm(axis)
            side = QtCore.QPointF(axis[1], axis[0]) * 24  # across the axis; y goes down on the screen
            image = plane.kind == "image"
            color = QtGui.QColor(t.text if image else t.text2)
            p.setPen(QtGui.QPen(color, 1.5, QtCore.Qt.PenStyle.SolidLine if image else QtCore.Qt.PenStyle.DashLine))
            p.drawLine(c - side, c + side)
            if image:
                text = plane.of if plane.of == "focus" else f"image{f' of {plane.of}' if plane.of else ''} {plane.mag:.3g}×"
            else:
                text = plane.of if plane.of and plane.mag == 1 else f"image of {plane.of}" if plane.of else \
                    "pupil" if plane.mag == 1 else f"pupil {plane.mag:.3g}×"
            words.append((text, _around(c, abs(side.x()), abs(side.y())), color.name(), True))

    def _paint_words(self, p, clip, words):
        """Each name beside its element, where there is room."""
        font = QtWidgets.QApplication.font()
        font.setPixelSize(SIZE["font_small"])
        slanted = QtWidgets.QApplication.font()
        slanted.setPixelSize(SIZE["font_small"])
        slanted.setItalic(True)
        taken = [box for _, box, *_ in words]
        for name, box, color, *plane in words:
            c, w, h = box.center(), box.width() / 2, box.height() / 2
            f = slanted if plane else font
            size = QtGui.QFontMetricsF(f).size(0, name)
            tw, th = size.width() + 4, size.height()
            places = []
            for far in range(5):
                more = far * th
                below, above = c.y() + h + 2 + more, c.y() - h - 2 - th - more
                over = [(x, y) for x in (c.x() - tw / 2, c.x() - tw + w, c.x() - w) for y in (below, above)]
                beside = [(x, c.y() - th / 2 + y) for y in (more, -more, -more - 0.6 * th) for x in (c.x() + w + 4, c.x() - w - 4 - tw)]
                places += over + beside if h > w else beside + over
            rects = [QtCore.QRectF(x, y, tw, th) for x, y in places]
            free = [r for r in rects if clip.contains(r) and not any(r.intersects(o) for o in taken)]
            rect = free[0] if free else rects[0]
            taken.append(rect)
            p.setFont(f)
            p.setPen(QtGui.QColor(color))
            p.drawText(rect, QtCore.Qt.AlignmentFlag.AlignCenter, name)


def _around(c: QtCore.QPointF, w: float, h: float) -> QtCore.QRectF:
    return QtCore.QRectF(c.x() - w, c.y() - h, 2 * w, 2 * h)
