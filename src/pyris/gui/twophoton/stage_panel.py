"""Position of the stage, moving it by hand, its origin, and the map of the saved locations (locations_panel.py).

Shown positions count from the origin. z is depth: larger is deeper.
"""

from __future__ import annotations

import math

import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE

from ...engine.follows import SHORT
from ...engine.twophoton import lens
from ...engine.twophoton.devices import LOCKED
from ...engine.twophoton.engine import TYPED
from ...engine.twophoton.stage import ABOVE, BELOW, StageMap, depth
from .. import theme
from ..image_panel import view_flip
from .pixel_size import PixelSizePart

NAMES = {"x": "x", "y": "y", "z_fine": "Fine z", "z_coarse": "Coarse z", "rotation": "Rotation"}


TOGETHER = "Fine and coarse z together. Saved locations and the depths of a z series are counted in this z."
ONE_Z = ("One of the two z gives no number, so their sum is not known. Relative z, the kept z and saved locations count the other one alone: they are "
         "wrong after a move of the one that is missing.")


def number(v: float | None, axis: str = "x") -> str:
    return "–" if v is None else f"{v:,.1f}°" if axis == "rotation" else f"{v:,.1f} µm"


class StageMapView(QtWidgets.QWidget):
    """The saved locations around the field of view, seen from above: x to the right, y down as in the images, and flipped
    like these (Settings, Image view). A small arrow
    beside a location says that it is above or below the plane that is in focus now."""

    chosen = QtCore.Signal(int)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(84)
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
            f", subject {s.mouse}" if s.mouse else ""))


class StagePanel(theme.Panel):
    """problem(text) is called with what the stage refuses."""

    origin_changed = QtCore.Signal()

    def __init__(self, engine, problem, with_image=None):
        """with_image(do): do(images) with an image of this place, for the origin of a mouse. Without it that origin is not set here."""
        super().__init__("Stage")
        self.engine, self.problem, self.with_image = engine, problem, with_image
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
                    grid.addWidget(theme.form_field("z" if a == "z_fine" else NAMES[a], value), r, c)
        for c in range(3):
            grid.setColumnStretch(c, 1)
        fine = QtWidgets.QVBoxLayout()  # x, y and z of the first row are the fine motors: said once above them
        fine.setSpacing(4)
        self.fine = theme.label("Fine", "")
        self.fine.setToolTip("The fine motors of x, y and z")
        if not rows[0]:
            self.fine.hide()
        fine.addWidget(self.fine)
        fine.addLayout(grid)
        v.addLayout(fine)
        self.depth = theme.ElidedLabel()  # how far the kept z is from here; or that there is no stage
        self.connecting = theme.Spinner(12)
        self.connecting.hide()
        beside = QtWidgets.QHBoxLayout()
        beside.setSpacing(SIZE["gap"])
        beside.addWidget(self.connecting)
        beside.addWidget(self.depth, 1)
        grid.addLayout(beside, 2, 2 if at_z else 1)
        if at_z:
            self.relative = theme.label("-999.9 µm", "numbers")
            self.relative.setMinimumWidth(self.relative.sizeHint().width())  # so the button close to it rarely moves
            self.relative.setText("– µm")
            self.relative.setToolTip("Fine + coarse z from where it was last set to 0")
            self.zero = theme.icon_button("arrow-clockwise", "Set the relative z to 0: count it from the present position. The stage does not "
                                          "move; the origin, saved locations and the kept z stay as they are.",
                                          lambda: self._try(engine.zero_z), own=False)
            self.values["z"].setToolTip(TOGETHER)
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
        self.origin.setToolTip("Count from here: x, y, z and rotation show 0 at the present location. The stage does not move, its controller "
                               "keeps its own count, and saved locations stay where they are")
        self.origin.clicked.connect(self._set_origin)
        if at_z:
            v.addLayout(theme.side_by_side((theme.form_field("Relative z", self.relative), 0), (self.zero, 0), (self.origin, 1)))  # one row for both
        else:
            v.addWidget(self.origin)

        self.fold = theme.Fold("Move with pyRIS")
        self.fold.caret.setChecked(lens.present(engine.cfg))  # the only way to move it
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
        flat = any(a in self.axes for a in ("x", "y", "rotation"))
        for words, c, span in (*([("x, y, rotation", 0, 3)] if flat else []), ("Fine z", 4, 1)):
            keys.addWidget(theme.label(words), 0, c, 1, span, QtCore.Qt.AlignmentFlag.AlignHCenter)
        keys.setColumnMinimumWidth(3, 2 * SIZE["padding"])
        keys.setColumnStretch(5, 1)
        self.fold.body.addLayout(keys)
        self.step = QtWidgets.QComboBox()
        self.step.setToolTip("How far one press of an arrow moves the stage")
        for s in engine.cfg["stage"]["steps_um"]:
            self.step.addItem(f"{s:g} µm", float(s))
        self.step.setCurrentIndex(max(0, self.step.findData(float(engine.cfg["stage"]["step_um"]))))
        self.step.setAccessibleName("Step")
        self.turn = QtWidgets.QDoubleSpinBox()
        self.turn.setToolTip("How far one press of a turn arrow turns the stage")
        self.turn.setRange(0.1, 45)
        self.turn.setDecimals(1)
        self.turn.setSingleStep(0.1)
        self.turn.setValue(float(engine.cfg["stage"]["turn_deg"]))
        self.turn.setSuffix(" °")
        self.turn.setAccessibleName("Turn by")
        self.stop = theme.stop_motion_button("Stop stage", "Stop every axis of the stage now")
        self.stop.clicked.connect(lambda: self._try(engine.stop_stage))
        turn = theme.form_field("Turn by", self.turn)
        self.fold.body.addLayout(theme.side_by_side(theme.form_field("Step", self.step), turn))
        turn.setVisible("rotation" in self.axes)
        # a typed place. Only the button moves the stage: neither Enter nor the wheel does
        self.typed = QtWidgets.QComboBox()
        self.typed.setToolTip("Which axis goes to the number beside it")
        self.typed.setAccessibleName("Axis")
        for a in reversed([a for a in TYPED if a in self.axes]):
            self.typed.addItem(NAMES[a], a)
        self.place = QtWidgets.QDoubleSpinBox()
        self.place.setRange(-1e6, 1e6)
        self.place.setDecimals(1)
        self.place.setSuffix(" µm")
        self.place.setAccessibleName("Position")
        self.place.setToolTip("Counted as the numbers above, from the origin")
        self.typed.currentIndexChanged.connect(lambda: self._follow(anew=True))
        self.go = theme.icon_button("go-to", "", self._go_to_place)
        self.by = theme.ElidedLabel()  # how far and which way that is, before anything moves
        self._followed = self.place.value()  # the number that the program wrote; another one was typed
        typed = theme.side_by_side((theme.form_field("Go to", self.typed), 1), (theme.form_field("Position", self.place), 1), (self.go, 0))
        if self.typed.count():
            self.fold.body.addLayout(typed)
            self.fold.body.addWidget(self.by)
        self.pixel = PixelSizePart(engine, problem) if with_image is not None else None  # not on the page PSF: it measures at a zoom of its own
        if self.pixel is not None:
            v.addWidget(self.pixel)
        self.control = QtWidgets.QPushButton("Take control")
        self.control.clicked.connect(self._change_control)
        self.who = theme.ElidedLabel()
        self.unseen = theme.ElidedLabel()
        self.unseen.hide()
        v.addWidget(self.who)
        v.addWidget(self.unseen)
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

    def _follow(self, anew=False):
        """Until somebody types a number it is that of the present position: a press of the button by mistake then moves nothing."""
        now = self.engine.shown_position().get(self.typed.currentData())
        if now is not None and (anew or self.place.value() == self._followed and not self.place.hasFocus()):
            self.place.setValue(now)
            self._followed = self.place.value()

    def _go_to_place(self):
        self.place.interpretText()  # also what is typed and not left yet
        self._try(lambda: self.engine.go_shown(self.typed.currentData(), self.place.value()))

    def _far(self, shown) -> str:
        now = shown.get(self.typed.currentData())
        if now is None:
            return ""
        by = self.place.value() - now
        if abs(by) < 0.1:
            return "Here"
        way = {"z_fine": "deeper" if by > 0 else "higher"}.get(self.typed.currentData(), "from here")
        return f"{abs(by):,.1f} µm {way}"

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
        m = self.engine.mouse
        old, words, options = m.origin, "", []
        if m.hold:
            words = f"The places of {m.mouse} were not found yet since it was mounted. What is here?"
            options = [("The old origin", m.origin_as_before)] if old is not None and not m._convert_first else []
            options.append(("A new origin", m.start_again))
            tip = "The old origin: all places move with it. A new origin: the list starts again, the old one stays in its file."
        elif old is not None:
            words = f"{m.mouse} has an origin, set {old.saved}. Move it here, with a new image?"
            options, tip = [("Move it here", self.engine.set_origin)], "The other locations stay where they are."
        do = self.engine.set_origin
        if words:
            box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Question, "Set origin", words, parent=self)
            box.setInformativeText(tip)
            buttons = {box.addButton(t, QtWidgets.QMessageBox.ButtonRole.AcceptRole): f for t, f in options}
            box.addButton(QtWidgets.QMessageBox.StandardButton.Cancel)
            box.exec()
            do = next((f for b, f in buttons.items() if b is box.clickedButton()), None)
            if do is None:
                return
        if do == m.origin_as_before:
            do()
            return self.origin_changed.emit()
        if not self.engine.place_image.possible:
            raise RuntimeError("Start Live first: the origin of a subject is saved with its image.")

        def set_it(images):
            do(images)
            self.origin_changed.emit()
        self.with_image(set_it)

    def update_values(self) -> dict:
        """Only the numbers: they follow the stage at the rate of the screen, see TwoPhotonWindow._tick."""
        shown = self.engine.shown_position()
        if shown and "z" in self.values:
            shown["z"] = depth(shown) if all(a in shown for a in self.axes if a.startswith("z")) else None
        for a, w in self.values.items():
            text = number(shown.get(a), a)
            if w.text() != text:
                w.setText(text)
        if "z" in self.values:
            text = "– µm" if self.engine.relative_z is None else number(self.engine.relative_z)
            if self.relative.text() != text:
                self.relative.setText(text)
        return shown

    def update_state(self):
        link = self.engine.links["stage"]
        shown = self.update_values()
        if "z" in self.values:
            some = any(a.startswith("z") for a in shown)
            self.zero.setEnabled(link.connected and some)
            self.values["z"].setToolTip(TOGETHER if shown.get("z") is not None or not some else ONE_Z)
        self.connecting.setVisible(not shown and not link.answered)
        if shown:
            kept = self.engine.map.kept_z
            by = 0.0 if kept is None else kept - depth(self.engine.position())
            self.depth.setText("" if kept is None or "z" not in self.values or not some else "Here" if abs(by) < 0.1 else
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
        self.stop.setVisible(not locked)
        self.control.setVisible(not locked and (bool(released) or not lens.present(self.engine.cfg)))  # a lens has no control box, but pyRIS lets go of it after a fault
        self.who.setVisible(bool(released) and not locked)
        self.who.setText("Moved by the control box", detail=released)
        unseen = self.engine.stage_unseen
        ends = ", ".join(NAMES[a] for a in self.engine.links["stage"].state.get("at_end", ()))
        self.unseen.setVisible(bool(unseen or ends))
        if ends:
            self.unseen.setText(f"{ends}: end of travel", detail="There the controller gives no number: what is shown is the last one before it")
        else:
            self.unseen.setText(SHORT if unseen else "", detail=unseen)
        s, room = self.engine.cfg["stage"], self.engine.stage_room
        left = ", ".join(f"{NAMES[a]} by -{back:,.0f} to +{on:,.0f}{'°' if a == 'rotation' else ' µm'}" for a, (back, on) in room.items())
        self.control.setText("Take control" if released else "Leave to box")
        self.control.setToolTip(f"Let pyRIS move the stage. Look at the microscope first: it may move {s['room_xy_um']:,.0f} µm in x and y, "
                                f"{s['room_up_um']:,.0f} µm up, {s['room_down_um']:,.0f} µm down, turn {s['room_deg']:g}° (Settings)" if released else
                                "Stops the stage and leaves it to the control box." +
                                (f" From here pyRIS may still move {left}" if left else ""))
        self.control.setEnabled(link.connected)
        can_move = free and not released  # the origin and the kept z are only noted: the control box may have moved there
        for b in self.buttons:
            b.setEnabled(can_move)
        self.origin.setEnabled(free and (not mouse.mouse or self.with_image is not None))
        if "z" in self.values:
            self.keep.setEnabled(free and not mouse.hold)
            self.back.setEnabled(can_move and not mouse.hold and self.engine.map.kept_z is not None)
        self.stop.setEnabled(link.connected)
        for w in (self.step, self.turn, self.typed, self.place):
            w.setEnabled(not locked)
        self._follow()
        far = self._far(shown)
        self.by.setText("" if locked else far)
        self.by.setHidden(locked)
        self.go.setEnabled(can_move and bool(far) and far != "Here")
        self.go.setToolTip(f"{self.typed.currentText()} goes to this position: {far}" if far else "Go to this position")
        theme.lock([*self.buttons, self.step, self.turn, self.typed, self.place, self.go, *((self.back,) if "z" in self.values else ())], LOCKED if locked else "")
        self.fold.setToolTip(LOCKED if locked else "")
        if self.pixel is not None:
            self.pixel.update_state()
