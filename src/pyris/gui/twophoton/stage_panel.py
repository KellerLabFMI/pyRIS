"""Position of the stage, moving it by hand, its origin, and the saved locations with a map.

Shown positions count from the origin. z is depth: larger is deeper.
"""

from __future__ import annotations

import math

import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, icon

from ...engine.twophoton.devices import LOCKED
from ...engine.twophoton.stage import ABOVE, BELOW, StageMap, depth
from .. import theme
from ..image_panel import view_flip

SAVE_TIP = "Save the present location of the stage (all axes), with the present settings for a recording there"
GO_TIP = ("Move the stage to the selected location. Its z is reached with fine z alone; coarse z and the rotation never move by "
          "themselves. Upward moves come first and downward moves last. With a mouse its ROIs and reference image are shown.")
NAMES = {"x": "x", "y": "y", "z_fine": "Fine z", "z_coarse": "Coarse z", "rotation": "Rotation"}


def number(v: float | None, axis: str = "x") -> str:
    return "–" if v is None else f"{v:,.1f}°" if axis == "rotation" else f"{v:,.1f} µm"


class StageMapView(QtWidgets.QWidget):
    """The saved locations around the field of view, seen from above: x to the right, y down as in the images, and flipped
    like these (Settings, Image view). A small arrow
    beside a location says that it is above or below the plane that is in focus now."""

    chosen = QtCore.Signal(int)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(100)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Expanding)
        self.map, self.now, self.field, self.selected, self.plane = StageMap(), {}, (100.0, 100.0), None, 5.0
        self.flip = (False, False)
        self._places = []
        self.setMouseTracking(True)

    def show_map(self, stage_map, now, field_um, selected, plane_um, flip=(False, False)):
        key = (repr(stage_map.to_dict()), tuple(round(v, 1) for v in now.values()), field_um, selected, plane_um, flip)
        if key != getattr(self, "_key", None):
            self._key, self.flip = key, flip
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
        sx, sy = (-1 if on else 1 for on in self.flip)

        def at(x, y):
            return QtCore.QPointF(self.width() / 2 + sx * (x - cx) / k, self.height() / 2 + sy * (y - cy) / k)
        o = at(self.map.origin.get("x", 0.0), self.map.origin.get("y", 0.0))  # origin: a thin cross
        p.setPen(pg.mkPen(t.idle, width=1, style=QtCore.Qt.PenStyle.DashLine))
        p.drawLine(QtCore.QPointF(o.x(), 0), QtCore.QPointF(o.x(), self.height()))
        p.drawLine(QtCore.QPointF(0, o.y()), QtCore.QPointF(self.width(), o.y()))
        here = at(self.now.get("x", 0.0), self.now.get("y", 0.0))
        p.save()  # the field of view
        p.translate(here)
        p.rotate(sx * sy * self.now.get("rotation", 0.0))
        w, h = self.field[0] / k, self.field[1] / k
        p.setPen(pg.mkPen(t.accent, width=2))
        p.drawRect(QtCore.QRectF(-w / 2, -h / 2, w, h))
        p.restore()
        names = []  # (point, names) of places that are drawn at the same point
        for s in self.map.locations:
            c = at(s.at.get("x", 0.0), s.at.get("y", 0.0))
            same = next((n for n in names if math.hypot(n[0].x() - c.x(), n[0].y() - c.y()) < 9), None)
            same[1].append(s.name) if same else names.append((c, [s.name]))
        words, order = [], list(enumerate(self.map.locations))
        if self.selected is not None and self.selected < len(order):
            order.insert(0, order.pop(self.selected))  # its name comes first
        self._places = [None] * len(order)
        for i, s in order:
            c = at(s.at.get("x", 0.0), s.at.get("y", 0.0))
            self._places[i] = c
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
            group = next(n for _, n in names if s.name in n)
            if on or (group[0] == s.name and self._name(self.selected) not in group):
                text = s.name + (f" +{len(group) - 1}" if len(group) > 1 else "")
                p.setPen(pg.mkPen(t.accent if on else t.text2))
                m = p.fontMetrics()
                if x + m.horizontalAdvance(text) > self.width() - 4:
                    x = c.x() - 9 - m.horizontalAdvance(text)
                room = QtCore.QRectF(x, c.y() - m.height() / 2, m.horizontalAdvance(text), m.height())
                if not any(room.intersects(w) for w in words):  # else the name is in the list and in the tooltip
                    words.append(room)
                    p.drawText(QtCore.QPointF(x, c.y() + m.ascent() / 2 - 1), text)
        bar = next(b for e in range(7) for b in (10 ** e, 2 * 10 ** e, 5 * 10 ** e) if b / k > 36)
        y = self.height() - 10
        p.setPen(pg.mkPen(t.text2, width=2))
        p.drawLine(QtCore.QPointF(10, y), QtCore.QPointF(10 + bar / k, y))
        p.drawText(QtCore.QPointF(10, y - 6), f"{bar:,} µm")

    def _name(self, i) -> str | None:
        return self.map.locations[i].name if i is not None and i < len(self.map.locations) else None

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

    origin_changed = QtCore.Signal()

    def __init__(self, engine, problem, images=None):
        """images(): those of the running live view, for the origin of a mouse. Without it that origin is not set here."""
        super().__init__("Stage")
        self.engine, self.problem, self.images = engine, problem, images
        v = self.body
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.axes = [a for a in NAMES if a in engine.cfg["stage"]["axes"]]
        self.values, self.buttons = {}, []
        at_z = any(a.startswith("z") for a in self.axes)
        rows = [[a for a in ("x", "y", "z_fine") if a in self.axes],
                [*(a for a in ("z_coarse",) if a in self.axes), *(["z"] if at_z else [])],
                [a for a in ("rotation",) if a in self.axes]]
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(SIZE["gap"])
        grid.setVerticalSpacing(SIZE["gap"])
        for r, row in enumerate(rows):
            for c, a in enumerate(row):
                value = self.values[a] = theme.label("–", "numbers")
                if a != "z":
                    grid.addWidget(theme.form_field(NAMES[a], value), r, c)
        for c in range(3):
            grid.setColumnStretch(c, 1)
        v.addLayout(grid)
        self.depth = theme.ElidedLabel()  # how far the kept z is from here; or that there is no stage
        grid.addWidget(self.depth, 2, 2 if at_z else 1)
        if at_z:
            self.relative = theme.label("-999.9 µm", "numbers")
            self.relative.setMinimumWidth(self.relative.sizeHint().width())  # so the button close to it rarely moves
            self.relative.setText("– µm")
            self.relative.setToolTip("Fine + coarse z from where it was last set to 0")
            self.zero = theme.icon_button("arrow-clockwise", "Set the relative z to 0: count it from the present position. The stage does not "
                                          "move; the origin, saved locations and the kept z stay as they are.",
                                          lambda: self._try(engine.zero_z), own=False)
            self.values["z"].setToolTip("Fine and coarse z together. Saved locations and the depths of a z series are counted "
                                        "in this z.")
            self.keep = theme.icon_button("set-here", "Keep this z, to come back to it exactly: for example before the objective "
                                          "is lifted for water", lambda: self._try(engine.keep_z))
            self.back = theme.icon_button("go-to", "Go to the kept z, with fine z alone", lambda: self._try(engine.go_to_z))
            self.kept = theme.label("–", "numbers")
            self.kept.setToolTip("The z that was kept (fine + coarse)")
            fields = [theme.form_field(words, w) for words, w in (("z (fine + coarse)", self.values["z"]), ("Kept z", self.kept))]
            width = max(self.relative.minimumWidth(), fields[0].sizeHint().width())
            for r, (f, b) in enumerate(zip(fields, (self.keep, self.back)), 1):  # each button close to the z that it is about
                f.setMinimumWidth(width)
                grid.addLayout(theme.side_by_side((f, 0), (b, 0), (QtWidgets.QWidget(), 1)), r, rows[1].index("z"))
        self.origin = QtWidgets.QPushButton("Set origin")
        self.origin.setIcon(theme.own_icon("origin"))
        self.origin.setToolTip("Count from here: x, y, z and rotation show 0 at the present location, and every position is shown from there. "
                               "The stage does not move and its controller keeps its own count; saved locations stay where they are.")
        self.origin.clicked.connect(self._set_origin)
        if at_z:
            v.addLayout(theme.side_by_side((theme.form_field("Relative z", self.relative), 0), (self.zero, 0), (QtWidgets.QWidget(), 1)))
        v.addWidget(self.origin)

        self.fold = theme.Fold("Move with pyRIS")
        v.addWidget(self.fold)
        # arrows as on a keyboard, with the turns at the sides of "up"; then a pair for fine z. None for coarse z: it is only shown
        keys = QtWidgets.QGridLayout()
        keys.setHorizontalSpacing(4)
        keys.setVerticalSpacing(4)
        for name, axis, words, sign, r, c in (
                ("rotate-left", "rotation", "to the left", -1, 1, 0), ("arrow-up", "y", "up", -1, 1, 1),
                ("rotate-right", "rotation", "to the right", 1, 1, 2), ("arrow-left", "x", "left", -1, 2, 0),
                ("arrow-down", "y", "down", 1, 2, 1), ("arrow-right", "x", "right", 1, 2, 2),
                ("arrow-up", "z_fine", "up, away from the tissue", -1, 1, 4), ("arrow-down", "z_fine", "down, deeper", 1, 2, 4)):
            if axis not in self.axes:
                continue
            b = theme.icon_button(name, f"{NAMES[axis]} {words}. One step", lambda a=axis, s=sign: self._step(a, s))
            b.setAutoRepeat(True)
            b.setAutoRepeatDelay(500)
            b.setAutoRepeatInterval(200)
            keys.addWidget(b, r, c, QtCore.Qt.AlignmentFlag.AlignHCenter)
            self.buttons.append(b)
        for words, c, span in (("x, y, rotation", 0, 3), ("Fine z", 4, 1)):
            keys.addWidget(theme.label(words), 0, c, 1, span, QtCore.Qt.AlignmentFlag.AlignHCenter)
        keys.setColumnMinimumWidth(3, 2 * SIZE["padding"])
        keys.setColumnStretch(5, 1)
        self.fold.body.addLayout(keys)
        self.step = QtWidgets.QComboBox()
        for s in engine.cfg["stage"]["steps_um"]:
            self.step.addItem(f"{s:g} µm", float(s))
        self.step.setCurrentIndex(max(0, self.step.findData(float(engine.cfg["stage"]["step_um"]))))
        self.step.setAccessibleName("Step")
        self.turn = QtWidgets.QDoubleSpinBox()
        self.turn.setRange(0.1, 45)
        self.turn.setDecimals(1)
        self.turn.setSingleStep(0.1)
        self.turn.setValue(float(engine.cfg["stage"]["turn_deg"]))
        self.turn.setSuffix(" °")
        self.turn.setAccessibleName("Turn by")
        self.stop = QtWidgets.QPushButton("Stop stage")
        self.stop.setIcon(icon("stop"))
        self.stop.setToolTip("Stop every axis of the stage now")
        self.stop.clicked.connect(lambda: self._try(engine.stop_stage))
        self.fold.body.addLayout(theme.side_by_side(theme.form_field("Step", self.step), theme.form_field("Turn by", self.turn)))
        self.control = QtWidgets.QPushButton("Take control")
        self.control.clicked.connect(self._change_control)
        self.who = theme.ElidedLabel()
        v.addWidget(self.who)
        v.addLayout(theme.side_by_side(self.stop, self.control))  # in view also while the rest is closed: Go to moves the stage too

    def _try(self, do):
        try:
            return do()
        except Exception as error:
            self.problem(str(error))

    def _step(self, axis, sign):
        by = self.turn.value() if axis == "rotation" else self.step.currentData()
        x, y = view_flip(self.engine.cfg)  # the arrows point as in the images, also in a flipped view
        if {"x": x, "y": y, "rotation": x != y}.get(axis):
            sign = -sign
        self._try(lambda: self.engine.step_stage(axis, sign * by))

    def _change_control(self):
        self._try(self.engine.take_stage if self.engine.stage_released else self.engine.leave_stage)

    def _set_origin(self):
        if self.engine.mouse.mouse:
            self._try(self._set_mouse_origin)
        else:
            self._try(self.engine.set_origin)
        self.origin_changed.emit()

    def _set_mouse_origin(self):
        """Its image is saved with it, and other places are counted from it: never by a wrong click."""
        m, images = self.engine.mouse, self.images()
        old, words, options = m.origin, "", []
        if m.hold:
            words = f"The places of {m.mouse} were not found yet since it was mounted. What is here?"
            options = [("The old origin", m.origin_as_before)] if old is not None and not m._convert_first else []
            options.append(("A new origin", lambda: m.start_again(images)))
            tip = "The old origin: all places move with it. A new origin: the list starts again, the old one stays in its file."
        elif old is not None:
            words = f"{m.mouse} has an origin, set {old.saved}. Move it here, with a new image?"
            options, tip = [("Move it here", lambda: self.engine.set_origin(images))], "The other locations stay where they are."
        do = lambda: self.engine.set_origin(images)  # noqa: E731
        if words:
            box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Question, "Set origin", words, parent=self)
            box.setInformativeText(tip)
            buttons = {box.addButton(t, QtWidgets.QMessageBox.ButtonRole.AcceptRole): f for t, f in options}
            box.addButton(QtWidgets.QMessageBox.StandardButton.Cancel)
            box.exec()
            do = next((f for b, f in buttons.items() if b is box.clickedButton()), None)
            if do is None:
                return
        if not images and do != m.origin_as_before:
            raise RuntimeError("Start Live first: the origin of a mouse is saved with its image.")
        do()

    def update_state(self):
        link = self.engine.links["stage"]
        shown = self.engine.shown_position()
        if shown and "z" in self.values:
            shown["z"] = depth(shown)
        for a, w in self.values.items():
            text = number(shown.get(a), a)
            if w.text() != text:
                w.setText(text)
        if "z" in self.values:
            text = "– µm" if self.engine.relative_z is None else number(self.engine.relative_z)
            if self.relative.text() != text:
                self.relative.setText(text)
            self.zero.setEnabled(link.connected)
        if shown:
            kept = self.engine.map.kept_z
            by = 0.0 if kept is None else kept - depth(self.engine.position())
            self.depth.setText("" if kept is None or "z" not in self.values else "Here" if abs(by) < 0.1 else
                               f"{abs(by):,.{int(abs(by) < 100)}f} µm {'deeper' if by > 0 else 'higher'}")
            if "z" in self.values:
                self.kept.setText("–" if kept is None else number(kept - depth(self.engine.map.origin)))
        else:
            self.depth.setText("Not connected" if link.answered else "Connecting", detail=link.error)
        free = link.connected and self.engine.state != "recording" and not self.engine.busy_with
        mouse = self.engine.mouse
        released = self.engine.stage_released
        locked = self.engine.stage_locked
        self.fold.set_mark("lock" if locked else "")
        for w in (self.stop, self.control):
            w.setVisible(not locked)
        self.who.setVisible(bool(released) and not locked)
        self.who.setText("Moved by the control box", detail=released)
        self.control.setText("Take control" if released else "Leave to box")
        self.control.setToolTip("Let pyRIS move the stage again. Look at the microscope first" if released else
                                "Stop the stage and leave it to the control box: pyRIS moves nothing until you take control again")
        self.control.setEnabled(link.connected)
        can_move = free and not released  # the origin and the kept z are only noted: the control box may have moved there
        for b in self.buttons:
            b.setEnabled(can_move)
        self.origin.setEnabled(free and (not mouse.mouse or self.images is not None))
        if "z" in self.values:
            self.keep.setEnabled(free and not mouse.hold)
            self.back.setEnabled(can_move and not mouse.hold and self.engine.map.kept_z is not None)
        self.stop.setEnabled(link.connected)
        for w in (self.step, self.turn):
            w.setEnabled(not locked)
        theme.lock([*self.buttons, self.step, self.turn, *((self.back,) if "z" in self.values else ())], LOCKED if locked else "")
        self.fold.setToolTip(LOCKED if locked else "")


class LocationsPanel(theme.Panel):
    edited = QtCore.Signal()  # a location of this setup is new, renamed or gone
    show_place = QtCore.Signal(object)  # ROIs and reference image of a place of the mouse
    compare = QtCore.Signal(object)  # only the reference image of a place, to compare it with the live one
    arrived = QtCore.Signal()  # at the place of a go-to, where the images are to be compared

    def __init__(self, engine, problem, images=dict):
        super().__init__("Saved locations")
        self.engine, self.problem, self.images = engine, problem, images
        v = self.body
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.source = QtWidgets.QComboBox()
        self.source.addItem("Of this setup", "own")
        self.source.addItem("Of the loaded file", "file")
        self.source.setToolTip("The locations saved here, or everything that was saved with the loaded ROIs: its reference, "
                               "its locations and ROIs, and the other recordings of the same mouse and day")
        self.source.currentIndexChanged.connect(lambda: self.fill())
        self.source.setVisible(False)
        v.addWidget(self.source)
        self.hint = theme.Status(short=True)
        self.hint.setVisible(False)
        v.addWidget(self.hint)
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
        self.save.clicked.connect(self._save)
        self.go = QtWidgets.QPushButton("Go to")
        self.go.setIcon(theme.own_icon("go-to"))
        self.go.setToolTip(GO_TIP)
        self.go.clicked.connect(self._go)
        self.go_z = QtWidgets.QPushButton("Only z")
        self.go_z.setToolTip("Go to the z of the selected location (fine + coarse), with fine z alone. x, y and rotation stay.")
        self.go_z.clicked.connect(lambda: self._go(only_z=True))
        self.delete = QtWidgets.QPushButton()
        self.delete.setIcon(icon("trash"))
        self.delete.setFixedWidth(40)
        self.delete.setToolTip("Delete the selected location from the list")
        self.delete.setAccessibleName("Delete location")
        self.delete.clicked.connect(self._delete)
        v.addLayout(theme.side_by_side((self.save, 1), (self.go, 1), (self.go_z, 1), (self.delete, 0)))
        self.look = QtWidgets.QPushButton("Compare")
        self.look.setIcon(theme.own_icon("overlay"))
        self.look.clicked.connect(lambda: self.compare.emit(self.place()))
        self.check = QtWidgets.QCheckBox("Check after Go to")
        self.check.setToolTip("After Go to, compare the live image with the reference image of that location, as Measure shift does, and show how "
                              "far it is off. The stage moves in fine z during this and returns. Starts Live if it is off.")
        self.check.setChecked(bool(engine.cfg["display"]["check_after_go_to"]))
        self.check.toggled.connect(lambda on: engine.cfg["display"].update(check_after_go_to=on))
        self._going = None  # the place it is on the way to, to be checked there
        v.addLayout(theme.side_by_side((self.look, 1), (self.check, 2)))
        self.fill()

    def place(self):
        """The selected one."""
        i = self.selected()
        return self.map.locations[i] if i is not None and i < len(self.map.locations) else None

    @staticmethod
    def has_image(place) -> bool:
        return bool(place is not None and (place.kept.get("reference") or place.kept.get("file")))

    def selected(self):
        rows = self.table.selectionModel().selectedRows()
        return rows[0].row() if rows else None

    def fill(self, select=None):
        self.map = self._map()
        m, own = self.map, self.own
        self.table.blockSignals(True)
        if select is None:
            self.table.clearSelection()
        self.table.setRowCount(len(m.locations))
        for i, s in enumerate(m.locations):
            at = m.relative(s.at)
            for c, text in enumerate((s.name, f"{at.get('x', 0):,.0f}", f"{at.get('y', 0):,.0f}", f"{depth(at):,.0f}")):
                item = QtWidgets.QTableWidgetItem(text)
                if c or not own or s.kept.get("origin"):
                    item.setFlags(item.flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable)
                if c:
                    item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(i, c, item)
        self.table.blockSignals(False)
        if select is not None:
            self.table.selectRow(select)
        self.update_state()

    @property
    def own(self) -> bool:
        return self.source.currentData() == "own"

    def _map(self) -> StageMap:
        """What the list and the map show."""
        e = self.engine
        return e.map if self.own else StageMap(None, e.map.origin, e.finder.places())

    def file_loaded(self):
        """Another file or reference, or it was found. The selected location stays selected."""
        before = self.place()
        self.source.setItemText(0, f"Of {self.engine.mouse.mouse or 'this setup'}")
        there = bool(self.engine.finder.places())
        self.source.setVisible(there)
        self.source.setCurrentIndex(1 if there else 0)
        names = [x.name for x in self._map().locations]
        self.fill(select=names.index(before.name) if before is not None and before.name in names else None)

    def _save(self):
        """In the list of a file: its selected place, or all of them, become locations of this setup."""
        i, mouse = self.selected(), self.engine.mouse.mouse
        try:
            if self.own:
                images = self.images() if mouse else None
                if mouse and not images:
                    raise RuntimeError("Start Live first: a location of a mouse is saved with its image.")
                self.engine.save_location(images=images)
            else:
                for p in self.map.locations if i is None else [self.map.locations[i]]:
                    self.engine.keep_location(p)
        except Exception as error:
            return self.problem(str(error))
        self.source.setCurrentIndex(0)
        self.fill(select=len(self.engine.map.locations) - 1)
        self.edited.emit()

    def _renamed(self, item):
        if item.column() == 0:
            try:
                self.engine.map.rename(item.row(), item.text())
            except (ValueError, OSError) as error:
                self.problem(str(error))
            self.fill(select=item.row())
            self.edited.emit()

    def _go(self, _checked=False, only_z=False):
        i = self.selected()
        if i is None:
            return
        place, mouse = self.map.locations[i], self.engine.mouse
        if not self._held():
            try:
                self.engine.go_to(place.at, only_z)
            except Exception as error:
                return self.problem(str(error))
        if self.own and mouse.mouse and not only_z:
            self.show_place.emit(place)
        self._going = None
        if self.check.isChecked() and not only_z and not self._held() and self.has_image(place):
            if not self.own:
                self.compare.emit(place)
            self._going = place

    def _look_after_go_to(self):
        """Has it arrived? If the way ended elsewhere (Stop, another order), nothing is compared."""
        place, now = self._going, self.engine.position()
        if place is None or self.engine.on_the_way:
            return
        self._going = None
        if all(abs(place.at[a] - now[a]) < 2 for a in ("x", "y") if a in place.at and a in now) and abs(depth(place.at) - depth(now)) < 2:
            self.arrived.emit()

    def _held(self) -> bool:
        """The positions of the mouse's places are not known yet: only their images can be shown."""
        return self.own and bool(self.engine.mouse.hold)

    def _delete(self):
        i = self.selected()
        if i is not None and self.own:
            try:
                self.engine.map.remove(i)
            except OSError as error:
                self.problem(f"The list of locations could not be saved: {error}")
            except ValueError as error:
                self.problem(str(error))
            self.table.clearSelection()
            self.fill()
            self.edited.emit()

    def update_state(self):
        e = self.engine
        self._look_after_go_to()
        scan = e.cfg["scan"]
        um = e.finder.um_per_px() or scan["um_per_px"]
        field = (round(scan["pixels"] * um[0]), round(scan["lines"] * um[1]))
        held = self._held()
        known = not held if self.own else e.finder.anchor is not None
        self.hint.setVisible(not known)
        if not known:
            self.hint.set("warning", "Not found yet: select one and show its image" if held else "As saved. First find the reference")
        i = self.selected()
        self.view.show_map(self.map, e.position(), field, i, float(e.cfg["stage"]["plane_um"]), view_flip(e.cfg))
        ready = e.links["stage"].connected and not e.busy_with
        self.save.setText("Save here" if self.own else "Keep" if i is not None else "Keep all")
        self.save.setToolTip(SAVE_TIP if self.own else "Add the selected place (or all of them) to the locations of this setup, for example to record "
                             "at them again")
        self.save.setEnabled(ready and known)
        for b in (self.go, self.go_z):
            b.setEnabled(ready and not e.stage_released and known and i is not None and e.state != "recording")
        theme.lock([self.go_z], LOCKED if e.stage_locked else "")
        self.go.setText("Show" if held else "Go to")
        self.go.setToolTip("Show the ROIs and the reference image of the selected location, to find it" if held else LOCKED if e.stage_locked else GO_TIP)
        if held:
            self.go.setEnabled(i is not None and not e.busy_with and e.state != "recording")
        place = self.place()
        image = self.has_image(place)
        self.look.setVisible(not held)  # Show does it
        self.look.setEnabled(image and not e.busy_with)
        self.look.setToolTip("Show the reference image of the selected location beside the live image and over it, and measure how far it is from "
                             "here (Find reference). Neither the stage nor your ROIs change" if image or place is None else
                             "This location was saved without an image. Locations get one when a mouse is chosen")
        self.delete.setEnabled(known and place is not None and not place.kept.get("origin") and self.own and not e.tour.busy)
