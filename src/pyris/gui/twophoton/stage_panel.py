"""Position of the stage, moving it by hand, its origin, and the saved locations with a map.

Shown positions count from the origin. z is depth: larger is deeper.
"""

from __future__ import annotations

import math

import pyqtgraph as pg
from PyQt6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, icon

from ...engine.twophoton.stage import ABOVE, BELOW, StageMap, depth
from .. import theme

NAMES = {"x": "x", "y": "y", "z_fine": "Fine z", "z_coarse": "Coarse z", "rotation": "Rotation"}


def number(v: float | None, axis: str = "x") -> str:
    return "–" if v is None else f"{v:,.1f}°" if axis == "rotation" else f"{v:,.1f} µm"


class StageMapView(QtWidgets.QWidget):
    """The saved locations around the field of view, seen from above: x to the right, y down as in the images. A small arrow
    beside a location says that it is above or below the plane that is in focus now."""

    chosen = QtCore.pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(170)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Expanding)
        self.map, self.now, self.field, self.selected, self.plane = StageMap(), {}, (100.0, 100.0), None, 5.0
        self._places = []
        self.setMouseTracking(True)

    def show_map(self, stage_map, now, field_um, selected, plane_um):
        key = (repr(stage_map.to_dict()), tuple(round(v, 1) for v in now.values()), field_um, selected, plane_um)
        if key != getattr(self, "_key", None):
            self._key = key
            self.map, self.now, self.field, self.selected, self.plane = stage_map, dict(now), field_um, selected, plane_um
            self.update()

    def _view(self):
        """µm per screen pixel and the centre, so that everything is in view."""
        x, y = self.now.get("x", 0.0), self.now.get("y", 0.0)
        w, h = self.field
        xs = [x - w / 2, x + w / 2, *(s.at.get("x", 0.0) for s in self.map.locations)]
        ys = [y - h / 2, y + h / 2, *(s.at.get("y", 0.0) for s in self.map.locations)]
        room_x, room_y = max(1, self.width() - 90), max(1, self.height() - 50)
        k = max((max(xs) - min(xs)) / room_x, (max(ys) - min(ys)) / room_y, 1.6 * w / room_x)
        return k, (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2

    def paintEvent(self, _ev):
        t = theme.current()
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), pg.mkColor(t.window))
        p.setPen(pg.mkPen(t.border, width=1))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        self._places = []
        if not self.now:
            p.setPen(pg.mkPen(t.text2))
            p.drawText(self.rect(), QtCore.Qt.AlignmentFlag.AlignCenter, "The stage gives no position")
            return
        k, cx, cy = self._view()

        def at(x, y):
            return QtCore.QPointF(self.width() / 2 + (x - cx) / k, self.height() / 2 + (y - cy) / k)
        o = at(self.map.origin.get("x", 0.0), self.map.origin.get("y", 0.0))  # origin: a thin cross
        p.setPen(pg.mkPen(t.idle, width=1, style=QtCore.Qt.PenStyle.DashLine))
        p.drawLine(QtCore.QPointF(o.x(), 0), QtCore.QPointF(o.x(), self.height()))
        p.drawLine(QtCore.QPointF(0, o.y()), QtCore.QPointF(self.width(), o.y()))
        here = at(self.now.get("x", 0.0), self.now.get("y", 0.0))
        p.save()  # the field of view
        p.translate(here)
        p.rotate(self.now.get("rotation", 0.0))
        w, h = self.field[0] / k, self.field[1] / k
        p.setPen(pg.mkPen(t.accent, width=2))
        p.drawRect(QtCore.QRectF(-w / 2, -h / 2, w, h))
        p.restore()
        for i, s in enumerate(self.map.locations):
            c = at(s.at.get("x", 0.0), s.at.get("y", 0.0))
            self._places.append(c)
            where = StageMap.direction(s, self.now, self.plane)
            on = i == self.selected
            p.setPen(pg.mkPen(t.accent if on else t.text, width=2))
            p.setBrush(pg.mkBrush(t.accent if on else t.text) if where == 0 else pg.mkBrush(None))
            p.drawEllipse(c, 4.5, 4.5)
            x = c.x() + 9
            if where:  # the arrow
                tip, foot = (c.y() - 5, c.y() + 5) if where == ABOVE else (c.y() + 5, c.y() - 5)
                back = 4 if where == ABOVE else -4
                p.setPen(pg.mkPen(t.accent if on else t.text, width=1.5))
                p.drawLine(QtCore.QPointF(x + 3, foot), QtCore.QPointF(x + 3, tip))
                p.drawLine(QtCore.QPointF(x, tip + back), QtCore.QPointF(x + 3, tip))
                p.drawLine(QtCore.QPointF(x + 6, tip + back), QtCore.QPointF(x + 3, tip))
                x += 11
            p.setPen(pg.mkPen(t.accent if on else t.text2))
            m = p.fontMetrics()
            if x + m.horizontalAdvance(s.name) > self.width() - 4:
                x = c.x() - 9 - m.horizontalAdvance(s.name)
            p.drawText(QtCore.QPointF(x, c.y() + m.ascent() / 2 - 1), s.name)
        bar = next(b for e in range(7) for b in (10 ** e, 2 * 10 ** e, 5 * 10 ** e) if b / k > 36)
        y = self.height() - 10
        p.setPen(pg.mkPen(t.text2, width=2))
        p.drawLine(QtCore.QPointF(10, y), QtCore.QPointF(10 + bar / k, y))
        p.drawText(QtCore.QPointF(10, y - 6), f"{bar:,} µm")

    def _near(self, pos):
        d = [(math.hypot(c.x() - pos.x(), c.y() - pos.y()), i) for i, c in enumerate(self._places)]
        return min(d)[1] if d and min(d)[0] < 14 else None

    def mousePressEvent(self, ev):
        i = self._near(ev.position())
        if i is not None:
            self.chosen.emit(i)

    def mouseMoveEvent(self, ev):
        i = self._near(ev.position())
        if i is None:
            self.setToolTip("")
            return
        s = self.map.locations[i]
        d = depth(s.at) - depth(self.now)
        side = StageMap.direction(s, self.now, self.plane)
        words = {ABOVE: f"{-d:,.1f} µm above the present plane", BELOW: f"{d:,.1f} µm below the present plane"}
        self.setToolTip(f"{s.name}: {words.get(side, 'in the present plane')}. Saved {s.saved}" + (
            f", mouse {s.mouse}" if s.mouse else ""))


class StagePanel(theme.Panel):
    """problem(text) is called with what the stage refuses."""

    origin_changed = QtCore.pyqtSignal()

    def __init__(self, engine, problem):
        super().__init__("Stage")
        self.engine, self.problem = engine, problem
        v = self.body
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.axes = [a for a in NAMES if a in engine.cfg["stage"]["axes"]]
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(SIZE["gap"])
        grid.setVerticalSpacing(2)
        grid.setColumnStretch(1, 1)
        self.values, self.buttons = {}, []
        arrows = {"x": ("arrow-left", "arrow-right", "left", "right"), "y": ("arrow-up", "arrow-down", "up", "down"),
                  "z_fine": ("arrow-up", "arrow-down", "up, away from the tissue", "down, deeper"),
                  "z_coarse": ("arrow-up", "arrow-down", "up, away from the tissue", "down, deeper"),
                  "rotation": ("rotate-left", "rotate-right", "to the left", "to the right")}
        for r, a in enumerate(self.axes):
            less, more, words_less, words_more = arrows[a]
            value = self.values[a] = theme.label("–", "numbers")
            value.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
            grid.addWidget(theme.label(NAMES[a]), r, 0)
            grid.addWidget(value, r, 1)
            for c, name, words, sign in ((2, less, words_less, -1), (3, more, words_more, 1)):
                b = theme.icon_button(name, f"{NAMES[a]} {words}. One step", lambda a=a, s=sign: self._step(a, s))
                b.setAutoRepeat(True)
                b.setAutoRepeatDelay(500)
                b.setAutoRepeatInterval(200)
                grid.addWidget(b, r, c)
                self.buttons.append(b)
        v.addLayout(grid)
        self.depth = theme.ElidedLabel()
        v.addWidget(self.depth)
        self.step = QtWidgets.QComboBox()
        for s in engine.cfg["stage"]["steps_um"]:
            self.step.addItem(f"{s:g} µm", float(s))
        self.step.setCurrentIndex(min(2, self.step.count() - 1))
        self.step.setAccessibleName("Step")
        self.turn = QtWidgets.QDoubleSpinBox()
        self.turn.setRange(0.1, 45)
        self.turn.setDecimals(1)
        self.turn.setValue(1)
        self.turn.setSuffix(" °")
        self.origin = QtWidgets.QPushButton("Set origin")
        self.origin.setIcon(theme.own_icon("origin"))
        self.origin.setToolTip("Count from here: all axes show 0 at the present location. The stage does not move, and saved "
                               "locations stay where they are.")
        self.origin.clicked.connect(self._set_origin)
        self.stop = QtWidgets.QPushButton("Stop stage")
        self.stop.setIcon(icon("stop"))
        self.stop.setToolTip("Stop every axis of the stage now")
        self.stop.clicked.connect(lambda: self._try(engine.stop_stage))
        v.addLayout(theme.side_by_side(theme.form_field("Step", self.step), theme.form_field("Turn by", self.turn)))
        v.addLayout(theme.side_by_side(self.origin, self.stop))

    def _try(self, do):
        try:
            return do()
        except Exception as error:
            self.problem(str(error))

    def _step(self, axis, sign):
        by = self.turn.value() if axis == "rotation" else self.step.currentData()
        self._try(lambda: self.engine.step_stage(axis, sign * by))

    def _set_origin(self):
        self._try(self.engine.set_origin)
        self.origin_changed.emit()

    def update_state(self):
        link = self.engine.links["stage"]
        shown = self.engine.shown_position()
        for a, w in self.values.items():
            text = number(shown.get(a), a)
            if w.text() != text:
                w.setText(text)
        if shown:
            self.depth.setText(f"Depth (fine + coarse z) {depth(shown):,.1f} µm")
        else:
            self.depth.setText("Not connected" if link.answered else "Connecting", detail=link.error)
        free = link.connected and self.engine.state != "recording"
        for b in (*self.buttons, self.origin):
            b.setEnabled(free)
        self.stop.setEnabled(link.connected)


class LocationsPanel(theme.Panel):
    def __init__(self, engine, problem):
        super().__init__("Saved locations")
        self.engine, self.problem = engine, problem
        v = self.body
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.view = StageMapView()
        self.view.chosen.connect(lambda i: self.table.selectRow(i))
        v.addWidget(self.view, 2)
        self.table = QtWidgets.QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Name", "x", "y", "Depth"])
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.DoubleClicked)
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.table.setToolTip("Double click a name to change it")
        self.table.setMinimumHeight(110)
        self.table.itemChanged.connect(self._renamed)
        self.table.itemSelectionChanged.connect(self.update_state)
        v.addWidget(self.table, 1)
        self.save = QtWidgets.QPushButton("Save here")
        self.save.setIcon(theme.own_icon("pin-plus"))
        self.save.setToolTip("Save the present location of the stage (all axes), with the imaging region")
        self.save.clicked.connect(self._save)
        self.go = QtWidgets.QPushButton("Go to")
        self.go.setIcon(theme.own_icon("go-to"))
        self.go.setToolTip("Move the stage to the selected location. Upward moves come first and downward moves last.")
        self.go.clicked.connect(self._go)
        self.delete = QtWidgets.QPushButton()
        self.delete.setIcon(icon("trash"))
        self.delete.setFixedWidth(40)
        self.delete.setToolTip("Delete the selected location from the list")
        self.delete.setAccessibleName("Delete location")
        self.delete.clicked.connect(self._delete)
        v.addLayout(theme.side_by_side((self.save, 1), (self.go, 1), (self.delete, 0)))
        self.fill()

    def selected(self):
        rows = self.table.selectionModel().selectedRows()
        return rows[0].row() if rows else None

    def fill(self, select=None):
        m = self.engine.map
        self.table.blockSignals(True)
        self.table.setRowCount(len(m.locations))
        for i, s in enumerate(m.locations):
            at = m.relative(s.at)
            for c, text in enumerate((s.name, f"{at.get('x', 0):,.0f}", f"{at.get('y', 0):,.0f}", f"{depth(at):,.0f}")):
                item = QtWidgets.QTableWidgetItem(text)
                if c:
                    item.setFlags(item.flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable)
                    item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(i, c, item)
        self.table.blockSignals(False)
        if select is not None:
            self.table.selectRow(select)
        self.update_state()

    def _save(self):
        try:
            self.engine.save_location()
        except Exception as error:
            return self.problem(str(error))
        self.fill(select=len(self.engine.map.locations) - 1)

    def _renamed(self, item):
        if item.column() == 0:
            try:
                self.engine.map.rename(item.row(), item.text())
            except ValueError as error:
                self.problem(str(error))
            self.fill(select=item.row())

    def _go(self):
        i = self.selected()
        if i is not None:
            try:
                self.engine.go(self.engine.map.locations[i].at)
            except Exception as error:
                self.problem(str(error))

    def _delete(self):
        i = self.selected()
        if i is not None:
            self.engine.map.remove(i)
            self.table.clearSelection()
            self.fill()

    def update_state(self):
        e = self.engine
        scan = e.cfg["scan"]
        field = (scan["pixels"] * scan["um_per_px"][0], scan["lines"] * scan["um_per_px"][1])
        i = self.selected()
        self.view.show_map(e.map, e.position(), field, i, float(e.cfg["stage"]["plane_um"]))
        ready = e.links["stage"].connected
        self.save.setEnabled(ready)
        self.go.setEnabled(ready and i is not None and e.state != "recording")
        self.delete.setEnabled(i is not None)
