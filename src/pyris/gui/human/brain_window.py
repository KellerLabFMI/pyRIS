"""The brain of a person as a solid surface: the map of the fMRI, the voltages at the electrodes, or the sources of the EEG; areas that are chosen on it with the mouse, their
time course and mean response; and three planes through the images of the scanner (engine/human/). Opened from the data viewer."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, icon

from ...engine import formats
from ...engine.human import eeg as eegs
from ...engine.human import fmri, movement, sources, surface, template, together
from .. import tables, theme
from ..borders import SIDE, UP, Borders
from ..reset_view import ResetView
from ..twophoton.stack_window import _Painter
from .brain_view import SIDE_TIP, SIDES, BrainView, Plane
from .eeg_window import POWER, SIGNED, plot
from .work import Worker

Qt = QtCore.Qt
SHOWN = {"fmri": ("fMRI map", "How well each place follows what is chosen below"),
         "quality": ("fMRI signal quality", "The mean of each voxel over how much it changes from volume to volume. Below, how the head has moved"),
         "voltage": ("EEG voltage", "The voltage at the electrodes, spread over the brain below them. This is not where it comes from"),
         "sources": ("EEG sources", "Where in the brain the EEG comes from, calculated with the template head. Right to about 2 cm for one strong source")}
OF_SCAN = "fmri", "quality"
FEW = 5  # fewer events make no mean of the EEG
FROM, TO = 0.2, 0.6  # s around an event, of the EEG
REST = re.compile(r"rest|baseline|fix", re.I)  # no task
SMALL = 0.5  # of its size is a picture while it is turned
AREAS = 8


def table_of(name: str) -> np.ndarray:
    return pg.colormap.get(name).getLookupTable(0, 1, 256)[:, :3]


class BrainWindow(QtWidgets.QWidget):
    def __init__(self, page):
        super().__init__(page, Qt.WindowType.Window)
        self.resize(1400, 900)
        self.page, self.cfg = page, page.engine.cfg
        self.choices = self.cfg["human"]
        self.worker = Worker(page.ephys.waits)
        self.painter = _Painter(draws=lambda mesh, turn, **how: surface.draw(mesh, turn, **how, stop=self.painter.not_needed))
        self._rec = self._seen = None
        self._forget()
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(*[SIZE["padding"]] * 4)
        lay.setSpacing(SIZE["gap"])
        self.status = theme.Status()
        self.stop_btn = QtWidgets.QPushButton("Stop")
        self.stop_btn.setIcon(icon("stop"))
        self.stop_btn.setToolTip("Ends this calculation. What is shown stays")
        self.stop_btn.clicked.connect(self._stop)
        self.stop_btn.hide()
        row = theme.side_by_side((self.status, 1), (self.stop_btn, 0))
        row.addStrut(SIZE["control_height"])
        lay.addLayout(row)
        columns = Borders(SIDE, "columns")
        lay.addWidget(columns, 1)
        left = QtWidgets.QWidget()
        col = QtWidgets.QVBoxLayout(left)
        col.setContentsMargins(0, 0, 4, 0)
        col.setSpacing(SIZE["gap"])
        for p in (self._build_shown(), self._build_fmri(), self._build_eeg(), self._build_areas()):
            col.addWidget(p)
        col.addStretch(1)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(left)
        columns.add(scroll, 350)
        rows = Borders(UP, "rows")
        columns.add(rows, share=1)
        upper = Borders(SIDE, "images")
        rows.add(upper, share=5)
        brain = QtWidgets.QWidget()
        col = QtWidgets.QVBoxLayout(brain)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(SIZE["gap"])
        self.view = BrainView()
        self.view.turned.connect(self._stale)
        self.view.clicked.connect(self._clicked)
        self.view.drew.connect(self._drew)
        col.addWidget(self.view, 1)
        sides = QtWidgets.QHBoxLayout()
        sides.setSpacing(SIZE["gap"])
        for words, (around, tilt) in SIDES.items():
            b = QtWidgets.QPushButton(words)
            b.setToolTip(SIDE_TIP)
            b.clicked.connect(lambda _=False, a=around, t=tilt: self.view.look(a, t))
            sides.addWidget(b)
        sides.addStretch(1)
        self.save_btn = QtWidgets.QPushButton("Save picture")
        self.save_btn.setIcon(icon("floppy-disk"))
        self.save_btn.setToolTip("The brain as you see it here, as a .png file")
        self.save_btn.clicked.connect(self._save)
        sides.addWidget(self.save_btn)
        col.addLayout(sides)
        upper.add(brain, share=3)
        self.planes_box = QtWidgets.QWidget()
        col = QtWidgets.QVBoxLayout(self.planes_box)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(4)
        self.planes = [Plane(axis) for axis in range(3)]
        for p in self.planes:
            p.moved.connect(self._plane_moved)
            col.addWidget(p, 1)
        self.anatomy_btn = QtWidgets.QPushButton("Anatomical image")
        self.anatomy_btn.setIcon(icon("folder-open"))
        self.anatomy_btn.setToolTip("Shows an anatomical image of the same participant and session (T1) below the map. It is placed by the numbers in both files")
        self.anatomy_btn.clicked.connect(self._choose_anatomy)
        col.addWidget(self.anatomy_btn)
        upper.add(self.planes_box, share=1)
        lower = QtWidgets.QWidget()
        both = QtWidgets.QHBoxLayout(lower)
        both.setContentsMargins(0, 0, 0, 0)
        both.setSpacing(SIZE["gap"])
        self.course = plot("Time (s)", "BOLD (% of the mean)", "Areas over time")
        self.mean = plot("From the event (s)", "Change (%)", "Mean response of the areas")
        both.addWidget(self.course, 3)
        both.addWidget(self.mean, 2)
        self.resets = [ResetView(self.course.getPlotItem().vb.autoRange), ResetView(self.mean.getPlotItem().vb.autoRange)]
        for r, p in zip(self.resets, (self.course, self.mean)):
            r.add(p)
        rows.add(lower, share=2)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)

    # ------------------------------------------------------------------ building
    def _combo(self, tip, changed):
        w = QtWidgets.QComboBox()
        w.setToolTip(tip)
        w.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        w.currentIndexChanged.connect(changed)
        return w

    def _box(self, low, high, value, unit, tip, changed, decimals=1):
        w = QtWidgets.QDoubleSpinBox()
        w.setRange(low, high)
        w.setDecimals(decimals)
        w.setValue(value)
        w.setSuffix(unit)
        w.setKeyboardTracking(False)
        w.setToolTip(tip)
        w.valueChanged.connect(changed)
        return w

    def _build_shown(self):
        p = theme.Panel("On the brain")
        form = theme.body_layout(p, QtWidgets.QFormLayout)
        self.shown = self._combo("What the colours are", self._shown_chosen)
        form.addRow("Show", self.shown)
        self.limit = self._box(0, 1e6, 0, "", "What is weaker than this is not coloured", self._limits_changed, 2)
        self.top = self._box(0, 1e6, 1, "", "What is this strong or stronger has the last colour", self._limits_changed, 2)
        form.addRow(theme.side_by_side(theme.form_field("From", self.limit), theme.form_field("To", self.top)))
        self.edge = QtWidgets.QCheckBox("Outline of the fMRI map")
        self.edge.setToolTip("Draws the border of what the fMRI map shows above its limit over the EEG, to compare both")
        self.edge.toggled.connect(self._stale)
        form.addRow(self.edge)
        self.head_words = theme.label("", wrap=True)
        self.head_btn = QtWidgets.QPushButton("Load the template head")
        self.head_btn.setToolTip(f"Loads the head fsaverage once from osf.io, about {template.MB} MB. Nothing about your recording is sent")
        self.head_btn.clicked.connect(self._fetch)
        form.addRow(self.head_words)
        form.addRow(self.head_btn)
        return p

    def _build_fmri(self):
        self.fmri_panel = p = theme.Panel("fMRI map")
        form = theme.body_layout(p, QtWidgets.QFormLayout)
        self.follows = self._combo("The events, or the signal, that the map looks for in each voxel: a task, the power of an EEG band, an area", self._follow_chosen)
        form.addRow("Follows", self.follows)
        self.long = self._box(0, 3600, 0, " s", "How long the task lasts from each event on. 0: as the file says, or a short event", lambda: None)
        theme.word_at_lowest(self.long, "as the file says")
        form.addRow("Lasts", self.long)
        self.smooth = self._box(0, 30, float(self.choices["smooth_mm"]), " mm", "Width of the smoothing before the map is calculated. The traces of the areas are not smoothed", self._smooth_changed)
        form.addRow("Smoothing", self.smooth)
        self.still_box = QtWidgets.QCheckBox("Leave out head movement")
        self.still_box.setToolTip("What goes along with the movement of the head is not counted for the task. The images are not moved. The first time, the movement has to be found")
        form.addRow(self.still_box)
        self.map_btn = QtWidgets.QPushButton("Calculate")
        self.map_btn.setToolTip("Makes the map anew. Drift slower than 128 s is taken out")
        self.map_btn.clicked.connect(lambda: self._calculate_map())
        form.addRow(self.map_btn)
        self.map_words = theme.label("", wrap=True)
        p.body.addWidget(self.map_words)
        return p

    def _build_eeg(self):
        self.eeg_panel = p = theme.Panel("EEG")
        form = theme.body_layout(p, QtWidgets.QFormLayout)
        self.around = self._combo("The mean of the EEG around these events is shown", self._eeg_wanted)
        form.addRow("Mean around", self.around)
        self.low = self._box(0.1, 200, 1, " Hz", "What is slower is taken out of the EEG before the mean", self._eeg_wanted)
        self.high = self._box(1, 500, 40, " Hz", "What is quicker is taken out of the EEG before the mean", self._eeg_wanted)
        form.addRow(theme.side_by_side(theme.form_field("From", self.low), theme.form_field("To", self.high)))
        self.method = self._combo("How the sources are calculated. dSPM was the nearest in a trial with this template", self._method_chosen)
        for key, words in sources.METHODS.items():
            self.method.addItem(words, key)
        self.method.setCurrentIndex(max(0, self.method.findData(self.choices["method"])))
        form.addRow("Sources", self.method)
        self.when = QtWidgets.QSlider(Qt.Orientation.Horizontal)
        self.when.setToolTip("The moment after the event that is shown")
        self.when.setAccessibleName("Moment after the event")
        self.when.valueChanged.connect(self._moment_moved)
        self.when_words = theme.label("", "numbers")
        form.addRow("Moment", self.when)
        form.addRow(self.when_words)
        self.peak_btn = QtWidgets.QPushButton("Strongest moment")
        self.peak_btn.setToolTip("Goes to the moment at which the electrodes differ most from each other")
        self.peak_btn.clicked.connect(self._to_peak)
        form.addRow(self.peak_btn)
        self.eeg_words = theme.label("", wrap=True)
        p.body.addWidget(self.eeg_words)  # not in the form, which does not see that it became taller
        return p

    def _build_areas(self):
        p = theme.Panel("Areas")
        body = theme.body_layout(p)
        self.draw_btn = QtWidgets.QPushButton("Draw around an area")
        self.draw_btn.setCheckable(True)
        self.draw_btn.setToolTip("On: drag draws a line, and what is coloured inside it is taken. Off: drag turns, and a click takes the coloured area there")
        self.draw_btn.toggled.connect(self._draw_switched)
        self.none_btn = QtWidgets.QPushButton("Take all out")
        self.none_btn.setToolTip("Forgets all areas")
        self.none_btn.clicked.connect(self._no_areas)
        body.addLayout(theme.side_by_side(self.draw_btn, self.none_btn))
        self.table = QtWidgets.QTableWidget()
        tables.set_up(self.table, ("Area", "Size", "Strongest", "At x, y, z (mm)"), numbers=("Size", "Strongest"), read_only=True)
        self.table.setAccessibleName("Areas")
        self.table.setMinimumHeight(150)
        self.table.setToolTip("Size: voxels of the fMRI, or cm² of the surface")
        body.addWidget(self.table)
        return p

    # ------------------------------------------------------------------ the recording
    def _forget(self):
        self.bold = self.volumes = self.anatomy = self.map = self.eeg = self.head = None
        self.moved = self.quality = None  # movement.Movement; signal to noise of each voxel
        self._volume_of = None  # whose values lie in the volume for the slices
        self.mesh = self.move = None  # what is drawn; from the template to the images of the scanner, None: the surface is that of the images
        self.values = {}  # what is shown: value of each corner (fMRI), or [times x ...]
        self.which = None  # the voxel below each corner
        self.evoked = None  # (s, [times x electrodes], how many, noise, names)
        self.areas: list[dict] = []
        self.at = np.zeros(3)  # mm, where the planes are
        self._own_limits: dict[str, tuple] = {}
        self._dirty, self._drawn, self._small, self._first = True, None, False, True

    def open(self, rec) -> None:
        self.show()
        self.raise_()
        self.timer.start(40)
        if self._rec is not rec:
            self.worker.stop()
            self._forget()
            self._rec, self._seen = rec, None
            self.setWindowTitle(f"{rec.base}: brain")
            kind = formats.kind_of(rec.other) if rec.other else None
            self.scan = bool(kind and kind[1] in formats.SCANS and rec.movies and rec.movies[0].file.data.shape[3] > 1)
            self.view.picture = None
            self.view.update()
            self._load()
        elif self.mesh is None and not self.worker.doing:  # it was closed or stopped before the brain was there
            self._load()
        self._sources()

    def _load(self) -> None:
        """The brain, and the surface on which it is shown."""
        rec, scan = self._rec, self.scan
        there = template.folder() is not None
        self.head_btn.setVisible(not there)
        self.head_words.setVisible(not there)
        self.head_words.setText("The template head is not on this computer. The brain is shown as the scanner has seen it, without folds, and the EEG needs the template."
                                if scan else "The EEG on the brain needs a template head, which is not on this computer yet.")
        self.fmri_panel.setVisible(scan)
        self.planes_box.setVisible(scan)
        if not scan and not there:
            return self.status.set("idle", "Load the template head to see the EEG on the brain.")

        def call(wait):
            volumes = bold = None
            mesh, move, words = (template.brain() if there else None), None, ""
            if scan:
                volumes = formats.open_file(rec.other)
                bold = fmri.Bold(volumes, wait)
                if mesh is None:
                    mesh = surface.of_mask(bold.mask, bold.affine)
                elif volumes.in_mni:
                    move, words = template.TO_MNI, "The images are in MNI space, and so is the template."
                else:
                    wait()
                    inverse, shape = np.linalg.inv(bold.affine), np.array(bold.mask.shape)

                    def seen(p):
                        at = template.moved(p, inverse)
                        return ((at > 1) & (at < shape - 2)).all(1)
                    move, far = template.fit(mesh, surface.of_mask(bold.mask, bold.affine), seen)
                    words = f"The template was fitted to the outline of this brain ({far:.1f} mm apart at the median). Folds are those of the template: places are right to 1 to 2 cm."
            return volumes, bold, mesh, move, words
        self.worker.ask("load", "Finding the brain in the images" if scan else "Reading the template head", call)

    def _sources(self) -> None:
        """What the recording has beside the images: more of it comes while it is looked for."""
        self._seen = self.page.ephys.sources
        rows = list(self.page.responses.rows)
        self._rows_seen = len(rows)
        names = list(dict.fromkeys(r.name for r in rows))
        eegs_ = [s for s in self._seen if s.kind == "EEG"]
        for combo, more in ((self.follows, True), (self.around, False)):
            before = combo.currentText()
            combo.blockSignals(True)
            combo.clear()
            for n in names:
                combo.addItem(n, ("events", n))
            if more:
                for k, s in enumerate(self._seen):
                    for c, (name, _) in enumerate(s.channels if s.kind != "EEG" else ()):
                        combo.addItem(f"{s.kind}: {name}", ("signal", k, c))
                for k, a in enumerate(self.areas):
                    if a.get("voxels") is not None:
                        combo.addItem(a["name"], ("area", k))
            usual = next((k for k in range(combo.count()) if combo.itemText(k) == before), None)
            if usual is None:  # not the pulses of the scanner
                of = {r.name: r for r in reversed(rows)}
                tasks = [n for n in names if not together.SCANNER.search(n)]
                best = sorted(tasks, key=lambda n: (bool(REST.search(n)), not more and len(of[n].on) < FEW, not more or not np.median(np.subtract(of[n].off, of[n].on)) > 0.1))  # a task with its length
                usual = names.index(best[0]) if best else 0
            combo.setCurrentIndex(usual)
            combo.blockSignals(False)
        self.eeg_panel.setVisible(bool(eegs_))
        self._offer(bool(eegs_) and template.folder() is not None)
        self.edge.setVisible(self.scan and bool(eegs_))
        self._follow_chosen()
        source = eegs_[0] if eegs_ else None
        if source is not None and (self.eeg is None or self.eeg.path != source.path or self._eeg_of is not source) and template.folder() is not None:
            folders = self.page.ephys.searched
            self._eeg_of, self.eeg = source, None

            def call(wait):
                eeg = eegs.Eeg.of(source, folders)
                some = eeg.electrodes()
                bad = {eeg.channels[some[k]][0] for k in eegs.bad_electrodes(eeg.data()[:, some], eeg.rate)} | eeg.bads
                places, how = template.electrodes([eeg.channels[k][0] for k in some if eeg.channels[k][0] not in bad], {n: p for n, p in eeg.positions.items() if n not in bad}, eeg.fiducials)
                return eeg, places, how, bad
            self.worker.ask("eeg", "Placing the electrodes on the head", call)
        if self.scan and self.bold is not None and "fmri" not in self.values and names:
            self._calculate_map()

    def _offer(self, eeg: bool) -> None:
        wanted = [k for k in SHOWN if (self.scan if k in OF_SCAN else eeg)]
        if [self.shown.itemData(k) for k in range(self.shown.count())] == wanted:
            return
        before = self.shown.currentData()
        self.shown.blockSignals(True)
        self.shown.clear()
        for k in wanted:
            self.shown.addItem(SHOWN[k][0], k)
            self.shown.setItemData(self.shown.count() - 1, SHOWN[k][1], Qt.ItemDataRole.ToolTipRole)
        self.shown.setCurrentIndex(max(0, self.shown.findData(before)))
        self.shown.blockSignals(False)
        self._shown_chosen()

    # ------------------------------------------------------------------ calculations
    def _fetch(self) -> None:
        self.head_btn.setEnabled(False)
        self.worker.ask("head", f"Loading the template head, about {template.MB} MB", lambda wait: template.fetch())

    def _regressor(self):
        """What the map follows, as a function of the brain, and in words."""
        wanted = self.follows.currentData()
        if wanted is None:
            return None
        if wanted[0] == "events":
            row = next(r for r in self.page.responses.rows if r.name == wanted[1])
            on = np.asarray(row.on, float)
            off = on + self.long.value() if self.long.value() else np.asarray(row.off, float)
            return lambda bold: bold.expected(on, off)
        if wanted[0] == "signal":
            source, c = self.page.ephys.sources[wanted[1]], wanted[2]
            t, v = np.asarray(source.time(np.arange(source.samples), c), float), np.asarray(source.data()[:, c], float)
            return lambda bold: bold.of_signal(t, v)
        voxels = self.areas[wanted[1]]["voxels"]
        return lambda bold: bold.changes(voxels)

    def _calculate_map(self) -> None:
        make, bold, smooth = self._regressor(), self.bold, self.smooth.value()
        if make is None or bold is None:
            return
        mesh, words, still, known = self.on_images, self.follows.currentText(), self.still_box.isChecked(), self.moved

        def call(wait):
            moved = known or (movement.find(bold, wait) if still else None)
            found = bold.follow(make(bold), smooth, moved.regressors if still else None)
            return found, *surface.from_voxels(mesh, bold.voxels, found.t, bold.mask.shape, bold.affine), words + (", without head movement" if still else ""), moved
        self.worker.ask("map", "Finding the movement of the head, then the map" if still and known is None else "Calculating the map", call)

    def _calculate_quality(self) -> None:
        bold, mesh, known = self.bold, self.on_images, self.moved

        def call(wait):
            values = bold.signal_to_noise()
            wait()
            return values, surface.from_voxels(mesh, bold.voxels, values, bold.mask.shape, bold.affine)[0], known or movement.find(bold, wait)
        self.worker.ask("quality", "Finding the movement of the head", call)

    def _eeg_wanted(self, *_) -> None:
        eeg, wanted = self.eeg, self.around.currentData()
        if eeg is None or wanted is None or self.shown.currentData() in OF_SCAN or self.mesh is None:
            return
        row = next((r for r in self.page.responses.rows if r.name == wanted[1]), None)
        if row is None:
            return
        at = (np.asarray(row.on, float) - eeg.offset_s) / eeg.stretch
        low, high, names, mesh = self.low.value(), self.high.value(), list(self.electrodes), self.mesh
        places, weights = np.array(list(self.electrodes.values())), self.weights
        sources_too, method = self.shown.currentData() == "sources", self.method.currentData()

        def call(wait):
            if low >= high:
                raise ValueError("the lower frequency has to be below the higher one")
            columns = [[n for n, _ in eeg.channels].index(n) for n in names]
            t, mean, n, noise = eegs.evoked(eeg.data()[:, columns], eeg.rate, at, FROM, TO, low, high)
            mean = mean - mean.mean(1, keepdims=True)  # the mean of all electrodes is the reference
            wait()
            w = weights if weights is not None else surface.spread(places, mesh.places)
            strength = near = None
            if sources_too:
                head = self.head if self.head is not None and self.head.names == names else sources.Head.load_or_make(self.electrodes, None, wait, self.worker.stopped)
                self.head = head
                strength, near = head.sources(mean, noise, n, method), head.on_surface(mesh)
            return t, mean, n, w, strength, near
        self.worker.ask("evoked", "Calculating the sources. The first time for these electrodes this takes about a minute" if sources_too and self.head is None else "Calculating the mean of the EEG", call)

    # ------------------------------------------------------------------ answers
    def _take(self, kind, answer) -> None:
        if kind == "head":
            self.head_btn.setEnabled(True)
            self._load()
            self._offer(self.eeg_panel.isVisibleTo(self))
            self._sources()
        elif kind == "load":
            self.volumes, self.bold, self.mesh, self.move, words = answer
            self.on_images = self.mesh if self.move is None else surface.Mesh(template.moved(self.mesh.places, self.move).astype(np.float32), self.mesh.faces)
            self.view.wide = 1.02 * self.mesh.wide
            self.painter.scene = self.mesh
            self.values, self.areas = {}, []
            self.head_words.setVisible(bool(words) or template.folder() is None)
            if words:
                self.head_words.setText(words)
            if self.bold is not None:
                self.at = self.bold.place(self.bold.voxels.mean(0))
                self._show_planes()
                self._calculate_map()
            self._eeg_wanted()
        elif kind == "map":
            self.map, self.values["fmri"], self.which, follows, self.moved = answer
            limit = self.map.limit()
            self._own_limits["fmri"] = (round(limit, 2), round(max(float(np.abs(self.map.t).max()) * 0.6, limit + 1), 2))
            best = int(np.abs(self.map.t).argmax())
            self.at = self.bold.place(self.bold.voxels[best])
            self.map_words.setText(f"{follows}: strongest t = {self.map.t[best]:.1f} at {self._words_of(self.at)}. Above t = {limit:.1f} not even one voxel of the brain is expected by "
                                   f"chance (5 %, {self.map.dof} degrees of freedom).")
            self._put_limits()
            self._show_planes()
            self._traces()
        elif kind == "quality":
            self.quality, self.values["quality"], self.moved = answer
            values = self.quality
            self._own_limits["quality"] = (0.0, round(float(np.nanpercentile(self.values["quality"], 95)), 1))
            self._put_limits()
            self._show_planes()
            self._traces()
            m = self.moved
            much = f"{m.often} of {len(m.step)} volumes moved more than {movement.MUCH_MM:g} mm from the one before" if m.often else f"No volume moved more than {movement.MUCH_MM:g} mm from the one before"
            self.status.set("warning" if m.often else "ok", f"Signal quality {np.median(values):.0f} at the median. {much}, at most {m.step.max():.2f} mm.")
        elif kind == "eeg":
            self.eeg, self.electrodes, how, bad = answer
            self.weights = None
            self.eeg_words.setText(f"{len(self.electrodes)} electrodes, placed {how}." + (f" Left out, they look bad: {', '.join(sorted(bad))}." if bad else ""))
            self._eeg_wanted()
        elif kind == "evoked":
            t, mean, n, self.weights, strength, near = answer
            self.evoked = t, mean, n
            self.values["voltage"] = mean
            if strength is not None:
                self.values["sources"], self.near = strength.T, near
                self._own_limits["sources"] = (round(0.4 * float(strength.max()), 2), round(0.9 * float(strength.max()), 2))
            self._own_limits["voltage"] = (0.0, round(max(float(np.abs(mean).max()) * 0.8, 1e-3), 2))
            self.when.blockSignals(True)
            self.when.setRange(0, len(t) - 1)
            self.when.blockSignals(False)
            if self._first:
                self._first = False
                self._to_peak()
            self._put_limits()
            self._moment_moved()
            self._traces()
        self._stale()

    def _words_of(self, mm) -> str:
        """A place in the images, in MNI if that is known."""
        x = np.asarray(mm, float)
        if self.move is not None:
            x = template.mni(template.moved(x[None], np.linalg.inv(self.move)))[0]
        return f"{x[0]:.0f}, {x[1]:.0f}, {x[2]:.0f} mm" + (" (MNI, roughly)" if self.move is not None else "")

    def _now(self) -> np.ndarray | None:
        """The value of each corner that is shown."""
        key = self.shown.currentData()
        v = self.values.get(key)
        if v is None or key in OF_SCAN:
            return v
        k = min(self.when.value(), len(v) - 1)
        return v[k][self.near] if key == "sources" else self.weights @ v[k].astype(np.float32)

    # ------------------------------------------------------------------ choices
    def _shown_chosen(self, *_) -> None:
        self.shown.setToolTip(SHOWN.get(self.shown.currentData(), ("", "What the colours are"))[1])
        self._put_limits()
        if self.shown.currentData() == "quality":
            if "quality" not in self.values and self.bold is not None:
                self._calculate_quality()
        elif self.shown.currentData() not in (None, "fmri") and self.shown.currentData() not in self.values:
            self._eeg_wanted()
        self._show_planes()
        self._traces()
        self._stale()

    def _put_limits(self) -> None:
        for w, v in zip((self.limit, self.top), self._own_limits.get(self.shown.currentData(), ())):
            w.blockSignals(True)
            w.setValue(v)
            w.blockSignals(False)

    def _limits_changed(self, *_) -> None:
        self._own_limits[self.shown.currentData()] = self.limit.value(), self.top.value()
        self._show_planes()
        self._stale()

    def _follow_chosen(self, *_) -> None:
        events = (self.follows.currentData() or ("",))[0] == "events"
        self.long.setEnabled(events)
        self.map_btn.setEnabled(self.follows.count() > 0)

    def _smooth_changed(self, v) -> None:
        self.choices["smooth_mm"] = float(v)

    def _method_chosen(self, *_) -> None:
        self.choices["method"] = self.method.currentData()
        self._eeg_wanted()

    def _moment_moved(self, *_) -> None:
        if self.evoked is not None:
            self.when_words.setText(f"{1000 * self.evoked[0][self.when.value()]:.0f} ms after the event, mean of {self.evoked[2]}")
            if hasattr(self, "line") and self.shown.currentData() not in OF_SCAN:
                self.line.setValue(self.evoked[0][self.when.value()])
        self._stale()

    def _to_peak(self) -> None:
        if self.evoked is not None:
            t, mean, _ = self.evoked
            self.when.setValue(int(np.where(t > 0.02, mean.std(1), 0).argmax()))

    def _choose_anatomy(self) -> None:
        start = str(Path(self.choices["anatomy"]).parent) if self.choices["anatomy"] else str(self._rec.folder)
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Anatomical image", start, "Images of a scanner (*.nii *.nii.gz *.mgz *.mgh *.hdr *.mnc *.head *.par)")
        if path:
            self.choices["anatomy"] = path

            def call(wait):
                volumes = formats.open_file(path)
                image = volumes.data[..., 0].astype(np.float32)
                return image, volumes.affine, float(np.percentile(image, 99.7)), Path(path).name
            self.worker.ask("anatomy", "Reading the anatomical image", call)

    # ------------------------------------------------------------------ areas
    def _draw_switched(self, on: bool) -> None:
        self.view.still = on
        self.view.setCursor(Qt.CursorShape.CrossCursor if on else Qt.CursorShape.OpenHandCursor)

    def _strong(self) -> np.ndarray | None:
        v = self._now()
        if v is None:
            return None
        v = np.nan_to_num(v)
        return (np.abs(v) if self.shown.currentData() != "sources" else v) >= max(self.limit.value(), 1e-9)

    def _clicked(self, corner: int) -> None:
        on = self._strong()
        if self.bold is not None:
            self.at = self.on_images.places[corner].astype(float)
            self._show_planes()
        if on is None:
            return
        if not on[corner]:
            return self.status.set("idle", "Nothing is coloured there. Click on a coloured area, or lower the limit.")
        self._add(self.mesh.connected(on, corner))

    def _drew(self, corners) -> None:
        on = self._strong()
        if on is not None:
            corners = corners[on[corners]]
        if not len(corners):
            return self.status.set("idle", "Nothing is coloured inside this line.")
        # what is seen at each pixel are single corners: those between them belong to the area too
        near = self.mesh.neighbours()
        flag = np.zeros(len(self.mesh.places), bool)
        flag[corners] = True
        for _ in range(2):
            flag |= np.asarray(near[flag].sum(0)).ravel() > 0
        self._add(np.flatnonzero(flag & on) if on is not None else np.flatnonzero(flag))

    def _add(self, corners) -> None:
        if len(self.areas) >= AREAS:
            return self.status.set("warning", f"There are {AREAS} areas already. Take some out first.")
        key, v = self.shown.currentData(), np.nan_to_num(self._now())
        used = {a["number"] for a in self.areas}
        k = next(n for n in range(1, AREAS + 1) if n not in used)
        best = int(corners[np.abs(v[corners]).argmax()])
        area = {"name": f"Area {k}", "number": k, "color": theme.SET2[(k - 1) % len(theme.SET2)], "corners": corners, "best": float(v[best]), "corner": best, "of": key, "voxels": None}
        if self.bold is not None and self.which is not None:
            below = self.which[corners]
            voxels = np.unique(below[below >= 0])
            if key == "fmri":  # what lies below the limit inside the folds is not of it
                voxels = voxels[np.abs(self.map.t[voxels]) >= self.limit.value()]
            area["voxels"] = voxels if len(voxels) else None
        a, b, c = (self.mesh.places[self.mesh.faces[np.isin(self.mesh.faces, corners).all(1)][:, j]] for j in range(3))
        area["cm2"] = float(np.linalg.norm(np.cross(b - a, c - a), axis=1).sum() / 200)
        self.areas.append(area)
        self.status.set("ok", f"{area['name']} taken.")
        self._fill_areas()

    def _no_areas(self) -> None:
        self.areas.clear()
        self._fill_areas()

    def _fill_areas(self) -> None:
        self.table.setRowCount(len(self.areas))
        for r, a in enumerate(self.areas):
            if a["of"] == "fmri" and a["voxels"] is not None:
                size, place = f"{len(a['voxels'])}", self._words_of(self.bold.place(self.bold.voxels[self.which[a["corner"]]]))
            else:
                size = f"{a['cm2']:.1f} cm²"
                at = self.mesh.places[a["corner"]]
                x = template.mni(at) if self.mesh.halves else at
                place = f"{x[0]:.0f}, {x[1]:.0f}, {x[2]:.0f} mm"
            for c, text in enumerate((a["name"], size, f"{a['best']:.3g}", place.replace(" mm", "").replace(" (MNI, roughly)", ""))):
                item = QtWidgets.QTableWidgetItem(text)
                if not c:
                    pix = QtGui.QPixmap(12, 12)
                    pix.fill(QtGui.QColor(a["color"]))
                    item.setIcon(QtGui.QIcon(pix))
                self.table.setItem(r, c, item)
        self.table.resizeColumnsToContents()
        self._traces()
        self._sources()
        self._stale()

    def _traces(self) -> None:
        """Of the areas: the fMRI over time and around the events, or the EEG after the event."""
        self.course.clear()
        self.mean.clear()
        quiet = theme.current()
        with_bold = self.bold is not None and self.shown.currentData() == "fmri"
        quality = self.shown.currentData() == "quality"
        self.course.setVisible(with_bold or quality)
        for p, words in ((self.course, "Movement (mm, degrees)" if quality else "BOLD (% of the mean)"),):
            p.setLabel("left", words)
        if (old := self.course.getPlotItem().legend) is not None:
            old.scene().removeItem(old)
            self.course.getPlotItem().legend = None
        if quality:
            if self.moved is not None and "quality" in self.values:
                self._show_movement()
        elif with_bold:
            wanted = self.follows.currentData()
            row = next((r for r in self.page.responses.rows if wanted and wanted[0] == "events" and r.name == wanted[1]), None)
            long = self.long.value()
            for a, b in zip(row.on, row.off) if row is not None and len(row.on) <= 200 else ():
                region = pg.LinearRegionItem((a, a + long if long else max(b, a + 0.2)), movable=False, brush=pg.mkBrush(quiet.control), pen=pg.mkPen(None))
                region.setZValue(-20)
                self.course.addItem(region, ignoreBounds=True)
            self.mean.setLabel("bottom", f"From {row.name if row is not None else 'the event'} (s)")
            self.mean.setLabel("left", "Change (%)")
            for a in self.areas:
                if a["voxels"] is None:
                    continue
                trace, pen = self.bold.changes(a["voxels"]), pg.mkPen(a["color"], width=2)
                self.course.plot(self.bold.t, trace, pen=pen)
                if row is None or not len(row.on):
                    continue
                gap = float(np.median(np.diff(np.sort(row.on)))) if len(row.on) > 1 else 30.0
                self._mean_of(trace, np.asarray(row.on, float), min(10.0, gap / 3), min(max(long + 15, 20.0), max(gap * 0.8, 10.0)), a["color"], pen)
        elif self.evoked is not None:
            t, voltages, _ = self.evoked
            key = self.shown.currentData()
            v = self.values.get(key)
            self.mean.setLabel("bottom", f"From {self.around.currentText()} (s)")
            self.mean.setLabel("left", "Strength (times the noise)" if key == "sources" else "Voltage (µV)")
            if v is not None and not self.areas:  # all electrodes, as a butterfly
                for c in range(voltages.shape[1]):
                    self.mean.plot(t, voltages[:, c], pen=pg.mkPen(quiet.text2, width=1))
                self.mean.setLabel("left", "Voltage of all electrodes (µV)")
            for a in self.areas if v is not None else ():
                trace = v[:, np.unique(self.near[a["corners"]])].mean(1) if key == "sources" else v @ np.nan_to_num(self.weights[a["corners"]]).mean(0)
                self.mean.plot(t, trace, pen=pg.mkPen(a["color"], width=2))
            self.line = pg.InfiniteLine(t[min(self.when.value(), len(t) - 1)], angle=90, pen=pg.mkPen(quiet.text, width=1))
            self.mean.addItem(self.line, ignoreBounds=True)
        for r in self.resets:
            r.reset()

    def _show_movement(self) -> None:
        t, m = self.bold.t, self.moved
        self.course.addLegend(offset=(10, 5), colCount=6)
        for k, name in enumerate(("Right", "Front", "Up")):
            self.course.plot(t, m.shift[:, k], pen=pg.mkPen(theme.SET2[k], width=2), name=f"{name} (mm)")
        for k, name in enumerate(("Nod", "Tilt", "Turn")):
            self.course.plot(t, m.turn[:, k], pen=pg.mkPen(theme.SET2[k], width=2, style=Qt.PenStyle.DashLine), name=f"{name} (°)")
        self.mean.setLabel("bottom", "Time (s)")
        self.mean.setLabel("left", "From the volume before (mm)")
        self.mean.plot(t, m.step, pen=pg.mkPen(theme.current().text, width=1.5))
        self.mean.addItem(pg.InfiniteLine(movement.MUCH_MM, angle=0, pen=pg.mkPen(theme.current().text2, width=1, style=Qt.PenStyle.DashLine)))

    def _mean_of(self, trace, on, before: float, after: float, color, pen) -> None:
        """Mean and standard error around the events, from the mean before them; between the volumes along a line, because events are not at the same moment of a volume."""
        t = np.arange(-before, after + 0.01, 0.5)
        some = np.stack([np.interp(a + t, self.bold.t, trace, left=np.nan, right=np.nan) for a in on])
        some = some[np.isfinite(some).all(1)]
        if not len(some):
            return
        some = some - some[:, t < 0].mean(1, keepdims=True)
        mean, error = some.mean(0), some.std(0, ddof=1) / np.sqrt(len(some)) if len(some) > 1 else np.zeros(len(t))
        shade = QtGui.QColor(color)
        shade.setAlpha(60)
        band = pg.FillBetweenItem(pg.PlotCurveItem(t, mean - error), pg.PlotCurveItem(t, mean + error), brush=shade)
        band.setZValue(-10)
        self.mean.addItem(band)
        self.mean.plot(t, mean, pen=pen)

    # ------------------------------------------------------------------ the planes
    def _plane_moved(self, axis: int, across: float, up: float) -> None:
        for k, v in zip([(1, 2), (0, 2), (0, 1)][axis], (across, up)):
            self.at[k] = v
        self._show_planes()

    def _show_planes(self) -> None:
        if self.bold is None:
            return
        image, affine, top = self.anatomy or (self.bold.mean, self.bold.affine, float(np.percentile(self.bold.mean, 99.7)))
        low, high = fmri.box_of(self.bold.mask.shape, self.bold.affine)
        key = "quality" if self.shown.currentData() == "quality" else "fmri"  # the map stays there while the EEG is on the brain
        shown = self.quality if key == "quality" else self.map.t if self.map is not None else None
        if shown is not None and self._volume_of is not shown:
            self._volume = np.zeros(self.bold.mask.shape, np.float32)
            self._volume[self.bold.mask], self._volume_of = shown, shown
        limit, most = self._own_limits.get(key, (np.inf, np.inf))
        for axis, plane in enumerate(self.planes):
            grey = np.clip(np.nan_to_num(fmri.slice_at(image, affine, axis, self.at[axis], low, high)) / max(top, 1e-9), 0, 1)
            rgb = np.repeat((235 * grey)[..., None], 3, 2)
            if shown is not None:
                t = fmri.slice_at(self._volume, self.bold.affine, axis, self.at[axis], low, high, fill=0.0)
                color, much = surface.colored(t.ravel(), limit, most, table_of(SIGNED if key == "fmri" else POWER), key == "fmri")
                rgb += (color.reshape(rgb.shape) - rgb) * (much.reshape(t.shape) * (t != 0))[..., None]  # 0: outside of the brain
            a, b = [(1, 2), (0, 2), (0, 1)][axis]
            plane.set_picture(np.clip(rgb, 0, 255).astype(np.uint8), (low[a], low[b]), (high[a], high[b]), (self.at[a], self.at[b]))

    # ------------------------------------------------------------------ in the timer
    def _stale(self, *_) -> None:
        self._dirty = True

    def _stop(self) -> None:
        self.worker.stop()
        self.head_btn.setEnabled(True)
        self.status.set("idle", "Stopped.")

    def _draw(self) -> None:
        self._dirty, self._small = False, self.view.held
        k = (SMALL if self._small else 1.0) * min(self.view.devicePixelRatioF(), surface.LARGEST / max(self.view.width(), self.view.height(), 1))
        key, values = self.shown.currentData(), self._now()
        signed = key not in ("sources", "quality")
        colors = table_of(SIGNED if signed else POWER)
        how = {"size": (max(8, int(self.view.width() * k)), max(8, int(self.view.height() * k))), "px_mm": self.view.px_mm() * k,
               "background": QtGui.QColor(theme.COLOR["image_background"]).getRgb()[:3], "areas": [(QtGui.QColor(a["color"]).getRgb()[:3], a["corners"]) for a in self.areas]}
        self.view.scale = None
        if values is not None:
            low, high = self.limit.value(), self.top.value()
            how.update(values=values, limit=low, top=high, table=colors, signed=signed)
            unit = {"fmri": "t = ", "voltage": "", "sources": "", "quality": ""}[key]
            after = " µV" if key == "voltage" else " x noise" if key == "sources" else ""
            ramp = np.linspace(-high, high, 256) if signed else np.linspace(low, high, 256)
            shades, much = surface.colored(ramp, low, high, colors, signed)
            shades = surface.SKIN * 0.8 + (shades - surface.SKIN * 0.8) * much[:, None]
            self.view.scale = shades, f"{unit}{high:g}{after}", f"{unit}{-high if signed else low:g}{after}"
        if key != "fmri" and self.edge.isChecked() and self.values.get("fmri") is not None:
            strong = np.abs(np.nan_to_num(self.values["fmri"])) >= self._own_limits["fmri"][0]
            how["outline"] = QtGui.QColor(theme.current().accent).getRgb()[:3], np.flatnonzero(strong)
        self.painter.draw(self.view.turn(), **how)

    def _tick(self) -> None:
        page = self.page
        if page._rec is None or not self.isVisible():
            return
        if page._rec is not self._rec:
            if page._rec.base != self._rec.base:
                return self.close()
            self._rec = page._rec  # another slice of the same file
        if page.ephys.sources is not self._seen or len(page.responses.rows) != self._rows_seen:
            self._sources()
        for kind, answer, wrong in self.worker.take():
            if wrong:
                self.head_btn.setEnabled(True)
                self.status.set("error", wrong)
            elif kind == "anatomy":
                self.anatomy = answer[:3]
                self.anatomy_btn.setText(answer[3])
                self._show_planes()
            else:
                self._take(kind, answer)
        waits, doing = self.worker.busy(), self.worker.doing
        self.stop_btn.setVisible(bool(doing))
        if doing:
            self.status.set("active", "Waits: something is being recorded. It goes on by itself afterwards." if waits else doing, busy=not waits)
        elif self.status.busy():
            self.status.set("ok", "Drag: turn. Click on a coloured area, or draw around one, to see its time course.")
        if self.mesh is None or waits:
            return
        if self._small and not self.view.held:
            self._dirty = True  # the fine picture, once it is let go
        if self._dirty and self.painter.since is None:
            self._draw()
        if (got := self.painter.take()) is not None:
            self.view.set_picture(got[0])
        if self.painter.error:
            self.status.set("error", f"The brain cannot be drawn: {self.painter.error}")
            self.painter.error = ""

    def _save(self) -> None:
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save picture", f"{self._rec.base}_brain.png", "Picture (*.png)")
        if path and not self.view.grab().save(path):
            self.status.set("error", f"{Path(path).name} could not be saved.")

    def closeEvent(self, ev) -> None:
        self.timer.stop()
        self.worker.stop()
        self.head_btn.setEnabled(True)
        super().closeEvent(ev)
