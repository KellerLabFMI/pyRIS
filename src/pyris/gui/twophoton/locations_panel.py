"""The saved locations of the stage: whose they are (mouse_field.py), a map, a list that opens to choose one, and, for the chosen one, how to find it again (find_panel.py).

The chosen location is the reference: its image is what Find reference compares with. The list shows the locations of the mouse or,
without one, of this setup; after Load everything that was saved with a recording. ROIs drawn on the images have nothing to do with this
(roi_bar.py)."""

from __future__ import annotations

from pathlib import Path

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon

from ...engine.files import records_folder
from ...engine.twophoton.devices import LOCKED
from ...engine.twophoton.rois import load_rois, mouse_doubt
from ...engine.twophoton.stage import StageMap, depth
from .. import tables, theme
from ..image_panel import view_flip
from ..regions import go_on
from .find_panel import FindPanel
from .mouse_field import MouseId
from .stage_panel import StageMapView

SAVE_TIP = ("Save the present location of the stage (all axes) with an image taken now, to find it again, and with the present "
            "settings for a recording there")
GO_TIP = ("Move the stage to the chosen location. Its z is reached with fine z alone; coarse z and the rotation never move by themselves. "
          "Upward moves come first and downward moves last.")


class LocationList(QtWidgets.QWidget):
    """A table that is as high as its chosen row. It opens to choose another one and closes again."""

    MOST = 8  # rows in view while it is open; the others can be scrolled to

    def __init__(self):
        super().__init__()
        self.table = t = QtWidgets.QTableWidget()
        tables.set_up(t, ("Name", "x", "y", "Depth"), ("x", "y", "Depth"))
        t.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        t.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.DoubleClicked)
        t.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch)
        t.setToolTip("Click to open the list and to choose a location. Double click a name to change it")
        self.none = theme.label()
        self.caret = QtWidgets.QPushButton()
        self.caret.setCheckable(True)
        self.caret.setFixedWidth(40)
        self.caret.setAccessibleName("Open the list of locations")
        self.caret.toggled.connect(lambda _: self.update_rows())
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SIZE["gap"])
        row.addWidget(self.none, 1)
        row.addWidget(t, 1)
        row.addWidget(self.caret, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        # not at once: the second click of a double click must not hit what comes in its place
        self._later = QtCore.QTimer(self, singleShot=True, interval=QtWidgets.QApplication.doubleClickInterval())
        self._later.timeout.connect(self.caret.toggle)
        t.cellClicked.connect(lambda *_: self._later.start())
        t.cellDoubleClicked.connect(lambda *_: self._later.stop())
        self.update_rows()

    def chosen(self) -> int | None:
        rows = self.table.selectionModel().selectedRows()
        return rows[0].row() if rows else None

    def update_rows(self):
        t, i, n = self.table, self.chosen(), self.table.rowCount()
        open_ = self.caret.isChecked() and n > 0
        shown = n if open_ else int(i is not None)
        for k in range(n):
            t.setRowHidden(k, not open_ and k != i)
        t.setVisible(bool(shown))
        self.none.setVisible(not shown)
        self.none.setText(f"Choose one of {n} locations" if n else "Nothing saved yet")
        t.setFixedHeight(t.horizontalHeader().sizeHint().height() + 2 * t.frameWidth()
                         + sum([t.rowHeight(k) for k in range(n) if not t.isRowHidden(k)][:self.MOST]))
        self.caret.setEnabled(n > 0)
        self.caret.setIcon(icon("caret-up" if open_ else "caret-down"))
        self.caret.setToolTip("Close the list" if open_ else "Open the list, to choose a location")
        if open_ and i is not None:
            t.scrollToItem(t.item(i, 0))


class LocationsPanel(theme.Panel):
    edited = QtCore.Signal()  # a location is new, renamed or gone

    def __init__(self, engine, flash, problem):
        super().__init__("Saved locations")
        self.engine, self.flash, self.problem = engine, flash, problem
        self._then = None  # what is done with the image that is being taken
        v = self.body
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.mouse = MouseId(engine, problem)
        v.addWidget(self.mouse)
        self.own = True  # else everything that was saved with the loaded file
        self.source = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(self.source)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SIZE["gap"])
        self.file = theme.ElidedLabel()
        row.addWidget(self.file, 1)
        self.close_file = theme.icon_button("x", "Close this file: back to the own saved locations", self.show_own, own=False)
        row.addWidget(self.close_file)
        v.addWidget(self.source)
        self.hint = theme.Status(short=True)
        self.hint.setVisible(False)
        v.addWidget(self.hint)
        self.view = StageMapView()
        self.view.chosen.connect(lambda i: self.table.selectRow(i))
        v.addWidget(self.view, 1)
        self.list = LocationList()
        self.table = self.list.table
        self.table.itemChanged.connect(self._renamed)
        self.table.itemSelectionChanged.connect(self._chosen)
        v.addWidget(self.list)
        self.go = QtWidgets.QPushButton("Go to")
        self.go.setIcon(theme.own_icon("go-to"))
        self.go.setToolTip(GO_TIP)
        self.go.clicked.connect(self._go)
        self.go_z = QtWidgets.QPushButton("Only z")
        self.go_z.setToolTip("Go to the z of the chosen location (fine + coarse), with fine z alone. x, y and rotation stay.")
        self.go_z.clicked.connect(lambda: self._go(only_z=True))
        self.check = QtWidgets.QCheckBox("Then check")
        self.check.setToolTip("After Go to, compare the live image with the reference, as Measure shift does, and show how far it is off. "
                              "The stage moves in fine z during this and returns. Starts Live if it is off.")
        self.check.setChecked(bool(engine.cfg["display"]["check_after_go_to"]))
        self.check.toggled.connect(lambda on: engine.cfg["display"].update(check_after_go_to=on))
        self.check.setMinimumHeight(self.go.sizeHint().height())  # its text beside theirs
        v.addLayout(theme.side_by_side((self.go, 1), (self.go_z, 1), (self.check, 0)))
        self.delete = QtWidgets.QPushButton()
        self.delete.setIcon(icon("trash"))
        self.delete.setFixedWidth(40)
        self.delete.setToolTip("Delete the chosen location from the list")
        self.delete.setAccessibleName("Delete location")
        self.delete.clicked.connect(self._delete)
        self.save = QtWidgets.QPushButton("Save here")
        self.save.setIcon(theme.own_icon("pin-plus"))
        self.save.clicked.connect(self._save)
        self.load_btn = QtWidgets.QPushButton("Load")
        self.load_btn.setIcon(icon("folder-open"))
        self.load_btn.setToolTip("Load what was saved with a recording (_rois.json): where it was, its reference image and its saved locations")
        self.load_btn.clicked.connect(self._choose_file)
        v.addLayout(theme.side_by_side((self.save, 1), (self.load_btn, 1), (self.delete, 0)))
        self.find = FindPanel(engine, problem)
        self.find.found.connect(self._found)
        v.addWidget(self.find)
        self._going = None  # the place it is on the way to, to be checked there
        self.fill()

    # ------------------------------------------------------------------ the list
    def place(self):
        """The chosen one."""
        i = self.selected()
        return self.map.locations[i] if i is not None and i < len(self.map.locations) else None

    def selected(self):
        return self.list.chosen()

    def fill(self, select=None):
        """select: number of the location to choose; None: the one that is chosen stays."""
        before = self.place() if select is None and hasattr(self, "map") else None
        self.map = m = self._map()
        if before is not None:
            select = next((i for i, x in enumerate(m.locations) if x is before), None)
            if select is None:
                select = next((i for i, x in enumerate(m.locations) if x.name == before.name), None)
        self.table.blockSignals(True)
        self.table.setRowCount(len(m.locations))
        for i, s in enumerate(m.locations):
            at = m.relative(s.at)
            for c, text in enumerate((s.name, f"{at.get('x', 0):,.0f}", f"{at.get('y', 0):,.0f}", f"{depth(at):,.0f}")):
                item = QtWidgets.QTableWidgetItem(text)
                if c or not self.own or s.kept.get("origin"):
                    item.setFlags(item.flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(i, c, item)
        self.table.clearSelection()  # Qt chooses another row when the current one goes
        if select is not None and select < len(m.locations):
            self.table.selectRow(select)
        self.table.blockSignals(False)
        self._chosen()

    def _map(self) -> StageMap:
        """What the list and the map show."""
        e = self.engine
        return e.map if self.own else StageMap(None, e.map.origin, e.finder.places())

    def _chosen(self):
        self.list.update_rows()
        place = self.place()
        if place is not None or self.own:
            self._refer_to(place)
        self.update_state()

    def _renamed(self, item):
        if item.column() == 0:
            try:
                self.engine.map.rename(item.row(), item.text())
            except (ValueError, OSError) as error:
                self.problem(str(error))
            self.list.caret.setChecked(False)
            self.fill(select=item.row())
            self.edited.emit()

    def _delete(self):
        i = self.selected()
        if i is not None and self.own and self._may_delete(self.map.locations[i]):
            try:
                self.engine.map.remove(i)
            except OSError as error:
                self.problem(f"The list of locations could not be saved: {error}")
            except ValueError as error:
                self.problem(str(error))
            self.table.clearSelection()
            self.fill()
            self.edited.emit()

    def _may_delete(self, place) -> bool:
        words = (f"pyRIS recommends: delete {place.name} only if nobody needs it any more.\n\nWhy: its position is then gone from the list, "
                 "and this cannot be undone.")
        if self.engine.mouse.mouse:
            words += " Files of earlier sessions stay as they are."
        return go_on(self, "Delete saved location?", f"{words}\n\nCancel: {place.name} stays.", "Delete")

    @staticmethod
    def _has_image(place) -> bool:
        return bool(place.kept.get("reference") or place.kept.get("file"))

    def _may_replace(self, place) -> bool:
        name = place.name
        if self._has_image(place):
            words = (f"pyRIS recommends: keep the original reference image of {name}.\n\nWhy: every search compares with it. If the live image is not exactly {name}, "
                     f"the wrong place is found from then on.\n\nReplace reference: the live image becomes the reference of {name}, and the present position of the "
                     "stage its saved position. The old image file stays on the disk.")
        else:
            words = (f"pyRIS recommends: do this only if the live image clearly shows {name}.\n\nWhy: {name} has no reference image yet, and every search compares with "
                     "it.\n\nAdd reference: the live image becomes the reference, and the present position of the stage the saved position.")
        return go_on(self, "Reference image of the saved location", f"{words}\n\nCancel: {name} stays as it is.",
                     "Replace reference" if self._has_image(place) else "Add reference")

    # ------------------------------------------------------------------ the reference
    def _refer_to(self, place, again: bool = False):
        """Its image is the reference from now on, for Find reference. In a loaded file only recordings have an image of their own:
        for the other places that of the file stays."""
        e = self.engine
        now, file = e.finder.file, place.kept.get("file") if place is not None else None
        if place is None:
            if now is not None:
                e.mouse.at = e.reference = e.finder.file = e.finder.anchor = e.finder.result = None
                self.find.alone.setChecked(False)
            return
        if self.own:
            same = now is not None and now.get("place") is place
        else:
            same = not file or now is not None and now.get("place") is None and now["path"] == Path(file)
        if same and not again:
            if self.own and e.reference:
                e.reference["name"] = place.name  # it may have a new one
            return
        try:
            if e.mouse.mouse and self.own:
                e.mouse.at, found = place, e.mouse.shown(place)
            elif file:
                found = self._read(file)
            else:
                found = {"roi": (0, 0, 0, 0), "full": (e.sensor.width, e.sensor.height), "saved": place.saved, "images": {}}
            if self.own:
                found = {**found, "place": place, "stage": {"position": dict(place.at), "mouse": e.mouse.mouse}}
        except Exception as error:
            self.problem(f"The reference image of {place.name} cannot be used: {error}")
            found = {"roi": (0, 0, 0, 0), "full": (e.sensor.width, e.sensor.height), "saved": place.saved, "images": {}, "place": place,
                     "stage": {"position": dict(place.at), "mouse": e.mouse.mouse}}
            if not self.own:
                return
        self._use(found, place.name if self.own else file, place.name)

    def _read(self, path) -> dict:
        found, full = load_rois(path), (self.engine.sensor.width, self.engine.sensor.height)
        if tuple(found["full"]) != full:
            raise ValueError(f"{Path(path).name}: its field has {found['full'][0]} x {found['full'][1]} pixels, this setup {full[0]} x {full[1]}.")
        return found

    def _use(self, found, path, name):
        self.find.alone.setChecked(False)
        self.engine.reference = {"images": found["images"], "roi": found["roi"], "name": name, "place": found.get("place")}
        self.engine.finder.set_file(path, found)
        if not self.own:
            QtCore.QTimer.singleShot(0, self.fill)  # the other recordings are listed from this one now

    def _found(self):
        """The reference was found: the places of its file, or of the mouse, are known now."""
        self.fill()
        self.edited.emit()

    # ------------------------------------------------------------------ files
    def _choose_file(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Load the locations of a recording", str(records_folder(self.engine.cfg)),
                                                        "Recordings (*_rois.json)")
        if path:
            self.load(path)

    def load(self, path):
        """Everything that was saved with a recording; the recording itself is chosen."""
        path = Path(path)
        try:
            found = self._read(path)
            if not found["stage"].get("position") and not found["images"]:
                raise ValueError(f"{path.name} has neither a position of the stage nor a reference image.")
        except ValueError as error:
            return self.problem(str(error))
        doubt = mouse_doubt(path.name, found["stage"].get("mouse", ""), self.engine.session.get("mouse_id", ""))
        if doubt and not go_on(self, "Mouse of the recording", f"{doubt}\n\nIts reference image and stage positions may be of another animal. "
                               "Load them anyway?", "Load anyway"):
            return
        self.own = False
        self._use(found, path, path.name.removesuffix("_rois.json"))
        self.file.setText(path.name)
        self.find.caret.setChecked(True)
        self.fill(select=0)
        self.flash(f"{path.name}: {len(self.map.locations)} locations")

    def show_own(self, select=None):
        """The list of the mouse or of the setup."""
        self.table.blockSignals(True)
        self.table.clearSelection()
        self.table.blockSignals(False)
        self.own = True
        self.fill(select)

    # ------------------------------------------------------------------ saving
    def with_image(self, do):
        """do(images), with an image of this place. It takes a moment, because its frames are all from after the stage came to rest.
        Without Live at once, and without images: none is taken then."""
        job = self.engine.place_image
        if not job.possible:
            return do({})
        job.take()
        self._then = do
        self.flash("Taking the image of this place")
        self.update_state()

    def image_taken(self):
        """Asked for with every image on screen."""
        job, do = self.engine.place_image, self._then
        if do is None or job.busy:
            return
        self._then = None
        try:
            if job.images is None:
                raise RuntimeError(f"No image was taken: {job.error}")
            do(job.images)
        except Exception as error:
            self.problem(f"Not saved: {error}")

    def _at_chosen(self) -> bool:
        """The stage is at the chosen location: saving replaces its reference image."""
        place = self.place()
        return self.own and place is not None and self.engine.mouse.here() is place

    def _save(self):
        """In the list of a file: its chosen place, or all of them, become locations of the mouse or of this setup."""
        e, place = self.engine, self.place()
        try:
            if not self.own:
                for p in self.map.locations if place is None else [place]:
                    e.keep_location(p)
                self._saved()
            elif self._at_chosen():
                if not e.place_image.possible:
                    raise RuntimeError(f"Start Live first: {place.name} gets an image of what is there now.")
                if self._may_replace(place):
                    self.with_image(lambda images: self._new_image(place, images))
            else:
                if e.mouse.mouse and not e.place_image.possible:
                    raise RuntimeError("Start Live first: a location of a mouse is saved with its image.")
                self.with_image(self._new_place)
        except Exception as error:
            self.problem(f"Not saved: {error}")

    def _new_image(self, place, images):
        self.engine.save_image(place, images)
        self.flash(f"{place.name} has a new reference image.")
        self._saved(place)

    def _new_place(self, images):
        new = self.engine.save_location(images=images)
        self.flash(f"{new.name} saved" + (" with its reference image." if images else ", without an image: Live is off."))
        self._saved()

    def _saved(self, place=None):
        """place: one that was there before."""
        if self.own and place is not None:
            self._refer_to(place, again=True)
            self.fill()
        else:
            self.show_own(select=len(self.engine.map.locations) - 1)
        self.edited.emit()

    # ------------------------------------------------------------------ going there
    def _go(self, _checked=False, only_z=False):
        place, e = self.place(), self.engine
        if place is None:
            return
        try:
            e.go_to(place.at, only_z)
        except Exception as error:
            return self.problem(str(error))
        image = e.reference and e.reference["images"] and (self.own or place.kept.get("file"))
        self._going = place if self.check.isChecked() and not only_z and image else None

    def _look_after_go_to(self):
        """Has it arrived? If the way ended elsewhere (Stop, another order) or another one was chosen, nothing is compared."""
        place, now = self._going, self.engine.position()
        if place is None or self.engine.on_the_way:
            return
        self._going = None
        chosen = self.place()
        if chosen is not None and chosen.name == place.name and all(
                abs(place.at[a] - now[a]) < 2 for a in ("x", "y") if a in place.at and a in now) and abs(depth(place.at) - depth(now)) < 2:
            self.find.check()

    # ------------------------------------------------------------------ state
    def update_state(self):
        e = self.engine
        self.mouse.update_state()
        self._look_after_go_to()
        self.source.setVisible(not self.own)
        scan = e.cfg["scan"]
        um = e.finder.um_per_px() or scan["um_per_px"]
        field = (round(scan["pixels"] * um[0]), round(scan["lines"] * um[1]))
        known = not e.mouse.hold if self.own else e.finder.anchor is not None
        self.hint.setVisible(not known and not self.own)  # of a mouse its field says it
        self.hint.set("warning", "As saved. First find the reference")
        i, place = self.selected(), self.place()
        self.view.show_map(self.map, e.position(), field, i, float(e.cfg["stage"]["plane_um"]), view_flip(e.cfg))
        connected, free = e.links["stage"].connected, not e.busy_with
        self.list.setEnabled(free)  # another choice would stop what is running
        self.view.setEnabled(free)
        for b in (self.load_btn, self.close_file):
            b.setEnabled(free)
        here = connected and known and self._at_chosen()
        self.save.setText(("Replace reference" if self._has_image(place) else "Add reference") if here else "Save here" if self.own else "Keep" if i is not None else "Keep all")
        self.save.setToolTip(f"The stage is at {place.name}: give it an image taken now as its new reference" if here else
                             SAVE_TIP if self.own else "Add the chosen place (or all of them) to the own saved locations, for example to "
                             "record at them again")
        self.save.setEnabled(connected and free and known)
        for b in (self.go, self.go_z):
            b.setEnabled(connected and free and known and not e.stage_released and i is not None and e.state != "recording")
        theme.lock([self.go, self.go_z], LOCKED if e.stage_locked else "")
        self.delete.setEnabled(known and place is not None and not place.kept.get("origin") and self.own and not e.tour.busy)
        self.find.update_state()
