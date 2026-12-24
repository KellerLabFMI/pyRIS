"""The fibers on the image of the Acquire page: circles to drag, their list, and the saved fiber sets.

Places are in sensor pixels. A fiber at x = 10 is centred on column 10 of the sensor, whose middle the image shows at 10.5.
"""

from __future__ import annotations

from dataclasses import replace

import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from ...engine.fiber import fiber_sets
from ...engine.fiber.traces import Roi
from labstyle import icon, set_kind

from .. import theme
from ..regions import go_on
from .roi_table import RoiTable, color_of

RADIUS = 20.0  # px of a new one
NO_SET = "(none)"


class _Circle(pg.CircleROI):
    """A fiber on the image, with its number and name."""

    def __init__(self, roi, color, shift: float):
        super().__init__((roi.x - roi.radius + shift, roi.y - roi.radius + shift), (2 * roi.radius, 2 * roi.radius))
        self.roi, self.color, self.shift = roi, color, shift
        self.setAcceptedMouseButtons(QtCore.Qt.MouseButton.LeftButton)  # a click selects it
        self.label = pg.TextItem(f"{roi.number} {roi.name}", color=color, anchor=(0, 1))
        self.label.setParentItem(self)
        self.choose(False)

    def choose(self, on: bool) -> None:
        self.setPen(pg.mkPen(self.color, width=4 if on else 2))

    def lock(self, on: bool) -> None:
        self.translatable = self.resizable = not on
        for handle in self.getHandles():
            handle.setVisible(not on)

    def now(self) -> Roi:
        """The fiber where the circle is."""
        r = self.size().x() / 2
        return replace(self.roi, x=float(self.pos().x() + r - self.shift), y=float(self.pos().y() + r - self.shift), radius=float(r))


class FibersPanel(theme.Panel):
    changed = QtCore.Signal()  # other fibers, or at other places
    colors_changed = QtCore.Signal()
    problem = QtCore.Signal(str)

    def __init__(self, engine, image):
        """image: the ImagePanel on which the circles are drawn."""
        super().__init__("Fibers")
        self.engine, self.image = engine, image
        self.set_name = engine.cfg["fiber"]["set"] if engine.fiber_set else ""  # the saved set in use
        self.modified = False
        self.locked = self.scan_locked = self._running = False
        self.circles: list[_Circle] = []
        self.chosen = None  # number of the selected fiber
        self._start = {}  # places of all circles when one began to move
        self._moving = False
        self.setFixedWidth(310)

        def button(words, name, tip, clicked, own=True):
            b = QtWidgets.QPushButton(words)
            if name:
                b.setIcon(theme.own_icon(name) if own else icon(name))
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False: clicked())
            return b
        self.sets = theme.ShortCombo()
        self.sets.setToolTip("A saved set of fibers, for example those of one patch cable")
        self.sets.activated.connect(self._set_chosen)
        self.body.addWidget(theme.form_field("Fiber set", self.sets))
        self.new_btn = button("New", "plus", "Save the fibers on the image as a new set", self.save_as)
        self.save_btn = button("Save", "floppy-disk", "Save the fibers to this set", self.save, own=False)
        self.delete_set_btn = button("Delete", "", "Delete this fiber set", self.delete_set)
        set_kind(self.delete_set_btn, "danger")
        self.body.addLayout(theme.side_by_side(self.new_btn, self.save_btn, self.delete_set_btn))
        self.not_saved = theme.Status("warning", "Changed, not saved")
        self.together = QtWidgets.QCheckBox("Move together")
        self.together.setToolTip("Dragging one circle moves all of them by the same amount")
        self.body.addWidget(self.together)
        self.body.addWidget(self.not_saved)
        self.table = RoiTable()
        self.table.row_chosen.connect(lambda row: self.choose(self.circles[row].roi.number if 0 <= row < len(self.circles) else None))
        self.table.name_typed.connect(self._rename)
        self.table.color_picked.connect(lambda row, color: self.set_color(self.circles[row].roi.number, color))
        self.body.addWidget(self.table, 1)
        self.add_btn = button("Add", "plus", "Add a fiber at the middle of the image", self.add)
        self.rename_btn = button("Rename", "pencil-simple", "Type a new name for the selected fiber", self._type_name)
        self.remove_btn = button("Remove", "trash", "Take the selected fiber off the image", self.remove, own=False)
        self.body.addLayout(theme.side_by_side(self.add_btn, self.rename_btn, self.remove_btn))
        self.unlock_btn = button("Unlock the fibers", "lock-open", "They are locked because the fiber scan was made with them. A fiber that "
                                 "is moved afterwards needs Find fibers again before a protocol can start.", self._unlock)
        self.body.addWidget(self.unlock_btn)
        self.show_fibers()
        self._show_sets()

    # ------------------------------------------------------------------ circles
    def show_fibers(self) -> None:
        """The fibers as the engine has them."""
        rois = self.engine.fibers
        for c in self.circles:
            self.image.vb.removeItem(c)
        shift = 0.5 * int(self.engine.cfg["acquisition"]["binning"])
        self.circles = [_Circle(r, color_of(r, i), shift) for i, r in enumerate(rois)]
        for c in self.circles:
            c.sigClicked.connect(self._clicked)
            c.sigRegionChangeStarted.connect(self._drag_begins)
            c.sigRegionChanged.connect(self._dragged)
            c.sigRegionChangeFinished.connect(self._dropped)
            self.image.vb.addItem(c, ignoreBounds=True)
        if self.chosen not in {r.number for r in rois}:
            self.chosen = None
        self.table.set_rois(rois)
        self.choose(self.chosen)
        self._show_locks()

    def _use(self, rois, modified: bool = True) -> None:
        self.modified = modified
        try:
            self.engine.set_fibers(rois, f"{self.set_name} (changed, not saved)" if self.set_name and modified else self.set_name)
        except RuntimeError as error:
            self.problem.emit(str(error))
        self.show_fibers()
        self.changed.emit()

    def choose(self, number) -> None:
        self.chosen = number
        for i, c in enumerate(self.circles):
            c.choose(c.roi.number == number)
            if c.roi.number == number:
                self.table.choose(i)
        if number is None:
            self.table.choose(-1)
        self._show_locks()

    def _clicked(self, circle, ev):
        self.choose(circle.roi.number)
        if ev.double():
            self._type_name()

    def _drag_begins(self, circle):
        self.choose(circle.roi.number)
        self._start = {c: (c.pos(), c.size()) for c in self.circles}

    def _dragged(self, circle):
        if self._moving or not self.together.isChecked() or circle not in self._start or circle.size() != self._start[circle][1]:
            return
        self._moving = True
        by = circle.pos() - self._start[circle][0]
        for c in self.circles:
            if c is not circle:
                c.setPos(self._start[c][0] + by, finish=False)
        self._moving = False

    def _dropped(self, *_):
        # after the event: the circles are made anew, and this one still handles its own
        QtCore.QTimer.singleShot(0, self, self._take_places)

    def _take_places(self):
        rois = [c.now() for c in self.circles]
        if [r.number for r in rois] == [r.number for r in self.engine.fibers] and rois != self.engine.fibers:
            self._use(rois)

    def add(self) -> None:
        rois = self.engine.fibers
        number = next(n for n in range(1, len(rois) + 2) if n not in {r.number for r in rois})
        k, names = number, {r.name for r in rois}
        while f"fiber{k}" in names:
            k += 1
        used = [color_of(r, i) for i, r in enumerate(rois)]
        color = next((c for c in theme.SET2 if c not in used), theme.SET2[len(rois) % len(theme.SET2)])
        x, y, w, h = self.image.region or (0, 0, *self.image.sensor_size)
        self.chosen = number
        self._use([*rois, Roi(f"fiber{k}", x + w / 2, y + h / 2, min(RADIUS, h / 4), color=color, number=number)])

    def remove(self) -> None:
        if self.chosen is not None:
            self._use([r for r in self.engine.fibers if r.number != self.chosen])

    def _type_name(self) -> None:
        self.table.type_name(next((i for i, c in enumerate(self.circles) if c.roi.number == self.chosen), -1))

    def _rename(self, row: int, name: str) -> None:
        rois = list(self.engine.fibers)
        if name == rois[row].name:
            return
        if not name or name in {r.name for r in rois}:
            QtWidgets.QMessageBox.warning(self, "Rename", "The name must not be empty or already used.")
        else:
            rois[row] = replace(rois[row], name=name)
        # after the event: the table is filled anew, and its editor is just closing
        QtCore.QTimer.singleShot(0, self, (lambda: self._use(rois)) if rois != self.engine.fibers else self.show_fibers)

    def set_color(self, number: int, color: str) -> None:
        self.engine.color_fiber(number, color)
        self.modified = True
        self.show_fibers()
        self.colors_changed.emit()

    # ------------------------------------------------------------------ locks
    def set_running(self, on: bool) -> None:
        """No changes during a recording or a fiber scan."""
        if on != self._running:
            self._running = on
            self._show_locks()

    def lock_for_scan(self) -> None:
        self.scan_locked = True
        self._show_locks()

    def _unlock(self) -> None:
        self.scan_locked = False
        self._show_locks()

    def _show_locks(self):
        self.locked = locked = self._running or self.scan_locked
        for c in self.circles:
            c.lock(locked)
        self.table.set_editable(not locked)
        for w in (self.sets, self.new_btn, self.add_btn, self.together):
            w.setEnabled(not locked)
        self.save_btn.setEnabled(not self._running)
        self.delete_set_btn.setEnabled(not locked and bool(self.set_name))
        for w in (self.rename_btn, self.remove_btn):
            w.setEnabled(not locked and self.chosen is not None)
        self.unlock_btn.setVisible(self.scan_locked)
        self.unlock_btn.setEnabled(not self._running)
        self.not_saved.setVisible(self.modified)

    # ------------------------------------------------------------------ saved sets
    def _folder(self):
        return self.engine._folder("sets_folder")

    def _show_sets(self):
        self.sets.blockSignals(True)
        self.sets.clear()
        self.sets.addItem(NO_SET, "")
        for name in fiber_sets.list_fiber_sets(self._folder()):
            self.sets.addItem(name, name)
        self.sets.setCurrentIndex(max(0, self.sets.findData(self.set_name)))
        self.sets.blockSignals(False)
        self._show_locks()

    def folder_changed(self) -> None:
        if self.set_name not in fiber_sets.list_fiber_sets(self._folder()):
            self.set_name = self.engine.cfg["fiber"]["set"] = ""
            self.modified = bool(self.engine.fibers)
        self._show_sets()

    def _set_chosen(self, _i):
        name = self.sets.currentData()
        if name == self.set_name:
            return
        if self.modified and self.set_name and not go_on(self, "Fiber set", f"The changes of the fiber set {self.set_name} are not saved.",
                                                         "Drop them"):
            self._show_sets()
            return
        if name:
            self.load(name)
        else:  # the circles stay, as a set that has no name yet
            self.set_name = self.engine.cfg["fiber"]["set"] = ""
            self._use(self.engine.fibers, modified=False)
        self._show_sets()

    def load(self, name: str) -> None:
        try:
            self.engine.load_fiber_set(name)
        except (OSError, ValueError, KeyError, RuntimeError) as error:
            QtWidgets.QMessageBox.warning(self, "Fiber set", f"The fiber set {name} could not be loaded: {error}")
            return
        self.set_name, self.modified, self.chosen = name, False, None
        self.show_fibers()
        self.changed.emit()

    def save(self) -> None:
        if self.set_name:
            self._write(self.set_name)
        else:
            self.save_as()

    def save_as(self) -> None:
        name, ok = QtWidgets.QInputDialog.getText(self, "New fiber set", "Name of the new set")
        if not ok:
            return
        try:
            name = fiber_sets.check_name(name)
            if name in fiber_sets.list_fiber_sets(self._folder()):
                raise ValueError(f"There is a fiber set {name} already.")
        except ValueError as error:
            QtWidgets.QMessageBox.warning(self, "New fiber set", str(error))
            return
        self._write(name)

    def _write(self, name):
        try:
            self.engine.save_fiber_set(name)
        except (OSError, ValueError) as error:
            QtWidgets.QMessageBox.warning(self, "Fiber set", f"The fiber set {name} could not be saved: {error}")
            return
        self.set_name, self.modified = name, False
        self._show_sets()

    def delete_set(self) -> None:
        if not go_on(self, "Delete fiber set", f"Delete the fiber set {self.set_name}? This cannot be undone. The circles stay on the image, "
                     "and recordings keep their own copy.", "Delete"):
            return
        try:
            self.engine.delete_fiber_set(self.set_name)
        except OSError as error:
            QtWidgets.QMessageBox.warning(self, "Delete fiber set", str(error))
            return
        self.set_name = ""
        self._show_sets()
        if self.engine.fibers:
            self._use(self.engine.fibers)
