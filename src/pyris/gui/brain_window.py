"""Brain areas on the widefield image: the map of the cortex and the regions, placed by two points, and found again on later days with the image of
the first day. Engine: brainmap.py, brainalign.py. The window is not modal: the live view goes on, and so does a recording."""

from __future__ import annotations

import threading

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE

from ..engine import brainmap
from ..engine.brainalign import Shot
from ..engine.brainmap import SECOND, Placement
from ..engine.config import top_count
from . import theme
from .image_panel import MANY, ImagePanel
from .regions import go_on

SIDES = (("On the right, as seen from above", False), ("On the left: the image is mirrored", True))
NO_FRAME = "No image yet: start Live."


class BrainOverlay:
    """The outlines and the regions on one image. They are drawn once, in mm; where they are is a transform, so moving them costs nothing."""

    def __init__(self, panel: ImagePanel):
        self.panel = panel
        self.lines, self.regions = QtWidgets.QGraphicsPathItem(), QtWidgets.QGraphicsPathItem()
        for item in (self.lines, self.regions):
            item.setZValue(5)
            item.setAcceptedMouseButtons(QtCore.Qt.MouseButton.NoButton)
            item.hide()
            panel.vb.addItem(item, ignoreBounds=True)
        self.names: list[tuple] = []  # (item, ml, ap)
        self._drawn = (None, None)

    def show(self, placement: Placement | None, outlines=(), places=(), names: bool = True) -> None:
        t, on = theme.current(), placement is not None
        if on and self._drawn[0] is not outlines:
            path = QtGui.QPainterPath()
            for ml, ap in outlines:
                path.addPolygon(QtGui.QPolygonF([QtCore.QPointF(x, -y) for x, y in zip(ml, ap)]))
            self.lines.setPath(path)
        if on and self._drawn[1] != (places, names):
            path = QtGui.QPainterPath()
            for p in places:
                box = QtCore.QRectF(p.ml - p.size / 2, -p.ap - p.size / 2, p.size, p.size)
                path.addEllipse(box) if p.shape == "circle" else path.addRect(box)
            self.regions.setPath(path)
            for item, *_ in self.names:
                self.panel.vb.removeItem(item)
            self.names = []
            if names and len(places) <= MANY:
                for p in places:
                    item = pg.TextItem(p.name, color=t.accent, anchor=(0.5, 0))
                    item.setZValue(6)
                    self.panel.vb.addItem(item, ignoreBounds=True)
                    self.names.append((item, p.ml, p.ap - p.size / 2))
        if on:
            self._drawn = outlines, (places, names)
            k, z = placement.per_mm, placement.lam
            side = -1 if placement.mirrored else 1
            where = QtGui.QTransform(side * k.real, side * k.imag, -k.imag, k.real, z.real, z.imag)  # (ml, -ap) in mm to pixels of the sensor
            self.lines.setPen(pg.mkPen(t.text, width=1))
            self.regions.setPen(pg.mkPen(t.accent, width=2 if len(places) <= MANY else 1))
            for item in (self.lines, self.regions):
                item.setTransform(where)
            for item, ml, ap in self.names:
                x, y = placement.on_sensor(ml, ap)
                item.setPos(float(x), float(y))
                item.setAnchor((0.85 if x < placement.on_sensor(0, ap)[0] else 0.15, 0))  # away from the midline, or the names of both sides are over each other
        for item in (self.lines, self.regions, *(n for n, *_ in self.names)):
            item.setVisible(on)


class BrainWindow(QtWidgets.QDialog):
    changed = QtCore.Signal()  # what is shown on the images of the main window

    def __init__(self, window):
        """window: the MainWindow, whose newest images are shown here."""
        super().__init__(window)
        self.setWindowTitle("Brain areas")
        self.w, self.engine, self.brain = window, window.engine, window.engine.brain
        self.kept = self.engine.cfg["brain"]
        self.shot: Shot | None = None
        self._frame = None
        self._work = None
        self._outlines, self._no_map = (), ""
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(*[SIZE["padding"]] * 4)
        lay.setSpacing(SIZE["gap"])
        self.image = ImagePanel("", (self.engine.sensor.width, self.engine.sensor.height))
        self.image.set_top_count(top_count(self.engine.cfg))
        lay.addWidget(self.image, 1)
        self.overlay = BrainOverlay(self.image)
        self.points = [pg.TargetItem(movable=True, size=14) for _ in range(2)]
        for item in self.points:
            item.setZValue(10)
            item.hide()
            item.sigPositionChanged.connect(self._show)
            self.image.vb.addItem(item, ignoreBounds=True)
        side = QtWidgets.QWidget()
        side.setFixedWidth(400)
        col = QtWidgets.QVBoxLayout(side)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(SIZE["gap"])
        lay.addWidget(side)
        for part in (self._build_place(), self._build_show(), self._build_days()):
            col.addWidget(part)
        self.used, self.status = theme.Status(), theme.Status()  # whether recordings get the regions; what was done last
        col.addWidget(self.used)
        col.addWidget(self.status)
        col.addStretch(1)
        self.use = QtWidgets.QPushButton("Use")
        self.use.setToolTip("Save these regions with every recording of this subject that starts from now on, and show them on the Imaging page")
        theme.set_kind(self.use, "primary")
        self.use.clicked.connect(self._use)
        self.remove = QtWidgets.QPushButton("Remove")
        self.remove.setToolTip("No areas on the images, and none with the next recordings. What is saved stays")
        self.remove.clicked.connect(self._remove)
        close = QtWidgets.QPushButton("Close")
        close.setToolTip(theme.CLOSE)
        close.clicked.connect(self.close)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        for b in (self.use, self.remove, close):
            row.addWidget(b)
        col.addLayout(row)
        for b in self.findChildren(QtWidgets.QPushButton):
            b.setAutoDefault(False)
        self._read_map()
        self._sets_changed()
        self._names_of_points()
        self.resize(1250, 780)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(100)
        self.take_over()
        self._tick()

    # ------------------------------------------------------------------ parts
    def _build_place(self):
        p = theme.Panel("Two points on the brain")
        self.channel = theme.ShortCombo()
        self.channel.help = "The camera on whose image you mark the two points"
        self.channel.setAccessibleName("Image")
        self.channel.currentIndexChanged.connect(self._other_channel)
        self.second = QtWidgets.QComboBox()
        for key, (name, mm) in SECOND.items():
            self.second.addItem(f"{name}, {mm:g} mm", key)
            tip = "inferior cerebral vein" if key == "icv" else "where the sutures cross"
            self.second.setItemData(self.second.count() - 1, tip, QtCore.Qt.ItemDataRole.ToolTipRole)
        self.second.setCurrentIndex(max(0, self.second.findData(self.kept["second"])))
        self.second.setToolTip("The point in front of lambda that is easier to see. ICV: inferior cerebral vein")
        self.second.currentIndexChanged.connect(self._second_changed)
        self.sides = QtWidgets.QComboBox()
        self.sides.setPlaceholderText("Choose")
        for words, mirrored in SIDES:
            self.sides.addItem(words, mirrored)
        self.sides.setCurrentIndex(-1 if self.kept["mirrored"] is None else self.sides.findData(bool(self.kept["mirrored"])))
        self.sides.setToolTip("Two points cannot tell whether an image is mirrored. With the front of the brain up: on which side is its right "
                              "hemisphere? Asked once for a setup")
        self.sides.currentIndexChanged.connect(self._side_changed)
        p.body.addLayout(theme.side_by_side(theme.form_field("Image", self.channel), theme.form_field("In front of lambda", self.second)))
        p.body.addWidget(theme.form_field("Right hemisphere, with the front up", self.sides))
        self.mark_btn = QtWidgets.QPushButton("Mark the points")
        self.mark_btn.setToolTip("Puts both points on the image. Drag them to their places")
        self.mark_btn.clicked.connect(self._mark)
        p.body.addWidget(self.mark_btn)
        self.length = theme.label("", "numbers")
        p.body.addWidget(self.length)
        return p

    def _build_show(self):
        p = theme.Panel("Regions")
        self.set = theme.ShortCombo()
        self.set.help = "Which brain areas get a region with a trace"
        self.set.setAccessibleName("Regions")
        self.set.addItems(brainmap.region_sets())
        self.set.setCurrentIndex(max(0, self.set.findText(self.kept["regions"])))
        self.set.currentIndexChanged.connect(self._sets_changed)
        self.size_mm = QtWidgets.QDoubleSpinBox()
        self.size_mm.setToolTip("How wide each round region is. Larger gives a smoother trace, but mixes neighbouring areas")
        self.size_mm.setRange(0.05, 2)
        self.size_mm.setSingleStep(0.05)
        self.size_mm.setSuffix(" mm")
        self.size_mm.setValue(float(self.kept["region_mm"]))
        self.size_mm.valueChanged.connect(self._sets_changed)
        self.size_cell = theme.form_field("Diameter", self.size_mm)
        p.body.addLayout(theme.side_by_side((theme.form_field("Set", self.set), 3), (self.size_cell, 2)))
        self.show_outlines, self.show_regions, self.show_names = (QtWidgets.QCheckBox(x) for x in ("Outlines", "Regions", "Names"))
        self.show_outlines.setToolTip("Draws the borders of the brain areas on the image")
        self.show_regions.setToolTip("Draws the circles from which the traces of the regions are made")
        self.show_names.setToolTip("Writes the names of the areas on the image")
        row = QtWidgets.QHBoxLayout()
        for box in (self.show_outlines, self.show_regions, self.show_names):
            box.setChecked(True)
            box.toggled.connect(self._show)
            row.addWidget(box)
        row.addStretch(1)
        p.body.addLayout(row)
        self.map_note = theme.Status()
        self.map_note.hide()
        p.body.addWidget(self.map_note)
        return p

    def _build_days(self):
        p = theme.Panel("First day")
        self.mouse_words = theme.label("", wrap=True)
        p.body.addWidget(self.mouse_words)
        self.align_btn = QtWidgets.QPushButton("Align with the first day")
        self.align_btn.setToolTip("Finds the shift, turn and zoom between the image of the first day and this one, and moves the points with it")
        self.align_btn.clicked.connect(self._align)
        self.save_btn = QtWidgets.QPushButton("Save as the first day")
        self.save_btn.setToolTip("Later days are compared with this image, and its points are kept")
        self.save_btn.clicked.connect(self._save)
        p.body.addLayout(theme.side_by_side(self.align_btn, self.save_btn))
        return p

    # ------------------------------------------------------------------ what is entered
    def _read_map(self):
        try:
            self._outlines = brainmap.outlines()
        except FileNotFoundError:
            self._no_map = ("The outlines of the areas are not on this computer: cortex_outlines.csv in the folder pyris/brain-map of the private "
                            "settings. The regions work without them.")
        except (OSError, ValueError) as error:
            self._no_map = f"The outlines cannot be read: {error}"
        self.map_note.set("warning" if self._no_map else "", self._no_map)
        self.map_note.setVisible(bool(self._no_map))
        self.show_outlines.setEnabled(not self._no_map)

    def _sets_changed(self, *_):
        name = self.set.currentText()
        try:
            self.size_cell.setVisible(not brainmap.has_sizes(name))
            self._places = tuple(brainmap.places_of(name, self.size_mm.value()))
            self.brain.choose(name, self.size_mm.value())
        except (OSError, ValueError) as error:
            self._places = ()
            self.status.set("error", str(error))
        self.show_names.setEnabled(len(self._places) <= MANY)
        self.kept.update(regions=name, region_mm=self.size_mm.value())
        self._show()

    def _side_changed(self, *_):
        if self.sides.currentIndex() >= 0:
            self.kept["mirrored"] = self.sides.currentData()
        self._show()

    def _second_changed(self, *_):
        self.kept["second"] = self.second.currentData()
        self._names_of_points()
        self._show()

    def _names_of_points(self):
        c = theme.current()
        for item, name in zip(self.points, ("Lambda", SECOND[self.second.currentData()][0])):
            item.setPen(pg.mkPen(c.text, width=2))
            item.setLabel(name, {"color": c.text, "anchor": (0.5, 1), "offset": (0, -8)})

    def placement(self) -> Placement | None:
        """As the points are now. None: not marked, or it is not said whether the image is mirrored."""
        if not self.points[0].isVisible() or self.sides.currentIndex() < 0:
            return None
        lam, other = (complex(q.pos().x(), q.pos().y()) for q in self.points)
        try:
            return Placement(lam, other, self.second.currentData(), self.kept["mirrored"])
        except ValueError:
            return None

    def _put(self, lam: complex, other: complex):
        for item, z in zip(self.points, (lam, other)):
            item.blockSignals(True)
            item.setPos(z.real, z.imag)
            item.blockSignals(False)
            item.show()

    def _mark(self):
        x, y, w, h = self.shot.roi
        self._put(complex(x + w / 2, y + 0.75 * h), complex(x + w / 2, y + 0.25 * h))
        self.status.set("idle", "Drag both points to their places, then press Use.")
        self._show()

    def take_over(self):
        """What is in use now."""
        at = self.brain.placement
        if at is None:
            return
        for box, data in ((self.second, at.second), (self.sides, at.mirrored)):
            box.blockSignals(True)
            box.setCurrentIndex(box.findData(data))
            box.blockSignals(False)
        self.kept.update(second=at.second, mirrored=at.mirrored)
        self._names_of_points()
        self._put(at.lam, at.other)
        self._show()

    def shown(self) -> tuple:
        """For BrainOverlay.show: what is ticked."""
        return (self._outlines if self.show_outlines.isChecked() else (), self._places if self.show_regions.isChecked() else (),
                self.show_names.isChecked())

    def _show(self, *_):
        at = self.placement()
        self.overlay.show(at, *self.shown())
        self.length.setText("" if at is None else f"{1000 / at.px_per_mm:.2f} µm per pixel of the sensor")
        self.changed.emit()

    # ------------------------------------------------------------------ the image
    def _other_channel(self, *_):
        self._frame = None

    def _tick(self):
        names = {i: self.w._slot_names[i] for i in sorted(self.w._last_frames) if i in self.w._slot_names}
        have = {self.channel.itemData(k): self.channel.itemText(k) for k in range(self.channel.count())}
        if names and names != have:
            before = self.channel.currentData()
            self.channel.clear()
            for i, name in names.items():
                self.channel.addItem(name, i)
            self.channel.setCurrentIndex(max(0, self.channel.findData(before)))
        frame = self.w._last_frames.get(self.channel.currentData())
        if frame is not None and frame is not self._frame:
            roi, binning = self.w._live_region()
            if frame.shape == (roi[3] // binning, roi[2] // binning):
                self._frame, self.shot = frame, Shot(frame, tuple(roi), binning)
                name = self.channel.currentText()
                self.image.set_channel(name, theme.channel_color(self.engine.cfg, name))
                self.image.set_region(roi, keep_view=True)
                self.image.show_frame(frame, roi, binning)
        self._finish()
        self.update_state()

    def update_state(self):
        mouse, busy = self.engine.session.get("subject_id", ""), self._work is not None
        free = self.engine.state in ("idle", "live") and not busy
        at = self.placement()
        self.mark_btn.setEnabled(free and self.shot is not None)
        for point in self.points:
            point.movable = free
        for w in (self.second, self.sides, self.set, self.size_mm):
            w.setEnabled(free)
        self.align_btn.setEnabled(free and bool(mouse) and self.shot is not None)
        self.save_btn.setEnabled(free and bool(mouse) and self.shot is not None and at is not None)
        used = at is not None and at == self.brain.placement and self.brain.applies
        self.use.setEnabled(free and at is not None and not used)
        self.remove.setEnabled(free and self.brain.placement is not None)
        self.mouse_words.setText(f"Subject {mouse}. The first day is kept {'in its folder' if self.brain.on_server else 'on this computer only'}." if mouse else
                                 "Enter the subject ID on the Imaging page to save a first day, or to align with it.")
        if self.shot is None:
            state = "idle", NO_FRAME
        elif used:
            state = "ok", "In use: saved with every recording" + (f" of {self.brain.mouse}" if self.brain.mouse else "")
        elif self.brain.placement is not None and not self.brain.applies:
            state = "warning", f"In use for {self.brain.mouse}, which is not the subject now: not saved with recordings"
        elif self.brain.placement is not None and at is not None:
            state = "warning", "The points were moved: recordings get the regions as they were. Press Use for the new ones"
        elif at is not None:
            state = "idle", "Not in use: recordings get no regions"
        elif self.points[0].isVisible():
            state = "idle", "Choose on which side the right hemisphere is"
        else:
            state = "idle", "Mark the points, or align with the first day"
        if state[1] != self.used.text():
            self.used.set(*state)

    # ------------------------------------------------------------------ in use
    def _use(self):
        self.brain.place(self.placement(), self.engine.session.get("subject_id", ""), self.channel.currentText())
        self.status.set("", "")
        self.changed.emit()
        self.update_state()

    def _remove(self):
        self.brain.clear()
        for item in self.points:
            item.hide()
        self.status.set("idle", "No areas are saved with the recordings.")
        self._show()

    # ------------------------------------------------------------------ the first day, in a thread
    def _do(self, words, do, then):
        work = self._work = {"then": then}

        def run():
            try:
                work["value"] = do()
            except Exception as error:
                work["error"] = error
        work["thread"] = threading.Thread(target=run, name="brain areas", daemon=True)
        work["thread"].start()
        self.status.set("busy", words)
        self.update_state()

    def _finish(self):
        work = self._work
        if work is None or work["thread"].is_alive():
            return
        self._work = None
        if "error" in work:
            self.status.set("error", f"{work['error'] or type(work['error']).__name__}")
        else:
            work["then"](work["value"])

    def _copy(self) -> Shot:
        """The display writes the next image into the same memory."""
        return Shot(np.array(self.shot.image), self.shot.roi, self.shot.binning)

    def _shot_of(self, channel: str) -> Shot:
        """The present image of this channel, or of the one that is shown."""
        if channel and (k := self.channel.findText(channel)) >= 0 and k != self.channel.currentIndex():
            self.channel.setCurrentIndex(k)
            self._work, work = None, self._work
            self._tick()
            self._work = work
        return self._copy()

    def _whose(self, found) -> str | None:
        if len(found.owners) == 1:
            return found.owners[0]
        from .twophoton.mouse_field import OwnerDialog
        dialog = OwnerDialog(found, self)
        return dialog.chosen() if dialog.exec() == QtWidgets.QDialog.DialogCode.Accepted else None

    def _align(self):
        mouse = self.engine.session["subject_id"]

        def looked(found):
            if not found.owners:
                self.status.set("warning", f"{found.mouse} has no first day yet. Mark the points, then press Save as the first day.")
                return
            if (user := self._whose(found)) is not None:
                self._do("Reading the first day", lambda: self.brain.read(found, user), read)
            else:
                self.status.set("idle", "Not aligned.")

        def read(day):
            if not day.name:
                self.status.set("warning", f"{day.mouse} has no first day on this setup" + (
                    "." if day.server else " on this computer, and the server does not answer."))
                return
            shot = self._shot_of(day.channel)
            self._do("Comparing the images", lambda: (day, self.brain.compare(day, shot)), compared)

        def compared(result):
            day, fit = result
            if not fit.good:
                self.status.set("warning", f"The image of the first day ({day.saved}) was not found in this one: {fit.words()}. Check the subject, the focus "
                                           "and the light, or mark the points by hand. Nothing was changed.")
                return
            if self.engine.session.get("subject_id", "") != mouse:
                self.status.set("warning", "The subject ID was changed meanwhile. Nothing was changed.")
                return
            self.brain.found(day, fit, self.channel.currentText())
            self.take_over()
            self.status.set("ok", f"Found, and in use: {fit.words()}. First day {day.saved}. Look whether the vessels fit.")
        self._do("Looking for the folder of the subject", lambda: self.brain.look(mouse), looked)

    def _save(self):
        mouse, at, shot, channel = self.engine.session["subject_id"], self.placement(), self._copy(), self.channel.currentText()

        def looked(found):
            if (user := self._whose(found)) is None:
                self.status.set("idle", "Not saved.")
            elif found.owners:
                self._do("Looking for an earlier first day", lambda: self.brain.read(found, user), lambda day: read(found, user, day))
            else:
                write(found, user)

        def read(found, user, day):
            if day.name and not go_on(self, "First day", f"{day.mouse} has a first day already, of {day.saved}. Later days are then compared with the present "
                                                       "image instead. The earlier one stays in the folder.", "Use the present image"):
                self.status.set("idle", "Not saved: the earlier first day counts.")
                return
            write(found, user)

        def write(found, user):
            self._do("Saving", lambda: self.brain.save_first(found, user, at, shot, channel), saved)

        def saved(day):
            self.brain.place(at, mouse, channel)
            self.changed.emit()
            self.status.set("ok", f"Saved as the first day of {day.mouse}, and in use.")
        self._do("Looking for the folder of the subject", lambda: self.brain.look(mouse), looked)

    def hideEvent(self, ev):
        """Also with Esc, which gives no closeEvent."""
        self.timer.stop()
        super().hideEvent(ev)

    def showEvent(self, ev):
        self.timer.start(100)
        super().showEvent(ev)
