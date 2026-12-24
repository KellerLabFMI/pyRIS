"""ROIs on the Acquire page: draw, delete, save, load with the reference image, and their live traces."""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon, plot_pen

from ...engine.files import records_folder
from ...engine.playback import Region
from ...engine.twophoton.devices import LOCKED
from ...engine.twophoton.rois import WINDOW_S, load_rois, mouse_doubt, region_dict
from .. import theme
from ..regions import dragged, go_on, next_name, reshaped, shape_buttons


class RoiBar(QtWidgets.QWidget):
    """The buttons in one row. The ROIs are engine.regions, in pixels of the full field like the images."""

    reference_switched = QtCore.Signal(bool)
    loaded = QtCore.Signal()
    file_read = QtCore.Signal()  # chosen by the user
    placed = QtCore.Signal()  # a location of the mouse is new or changed

    def __init__(self, engine, panels, flash, problem):
        super().__init__()
        self.engine, self.panels, self.flash, self.problem = engine, panels, flash, problem
        self.drawing = None
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        lay.addWidget(theme.label("ROI"))
        self.shapes = shape_buttons(self.draw)
        for b in self.shapes.values():
            lay.addWidget(b)
        self.names = QtWidgets.QComboBox()
        self.names.setMinimumWidth(70)
        self.names.setAccessibleName("Selected ROI")
        self.names.setToolTip("Selected ROI")
        self.names.currentIndexChanged.connect(self._draw_regions)
        lay.addWidget(self.names)
        self.delete = QtWidgets.QPushButton()
        self.delete.setIcon(icon("trash"))
        self.delete.setAccessibleName("Delete ROI")
        menu = QtWidgets.QMenu(self.delete)
        self.delete_one = menu.addAction("Delete the selected ROI", self._delete)
        menu.addAction("Delete all ROIs", lambda: self.set_regions([]))
        self.delete.setMenu(menu)
        lay.addWidget(self.delete)
        self.load_btn = QtWidgets.QPushButton("Load")
        self.load_btn.setIcon(icon("folder-open"))
        self.load_btn.setToolTip("Load the ROIs that were saved with a recording, with their reference image")
        self.load_btn.clicked.connect(self._choose)
        self.save_btn = QtWidgets.QPushButton("Save")
        self.save_btn.setIcon(icon("floppy-disk"))
        self.save_btn.setToolTip("Save the ROIs now, with the images on screen as reference. With a mouse they belong to the "
                                 "saved location at which the stage is; if there is none, to a new one. Every recording saves its "
                                 "ROIs and reference images by itself.")
        self.save_btn.clicked.connect(self._save)
        self.ref_btn = QtWidgets.QPushButton("Reference")
        self.ref_btn.setCheckable(True)
        self.ref_btn.setToolTip("Show the reference image that was loaded with the ROIs instead of the live one, to find the "
                                "same place again")
        self.ref_btn.toggled.connect(self.reference_switched)
        self.there = theme.icon_button("go-to", "Go to the stage position that was saved with the loaded ROIs", self._go)
        for w in (self.load_btn, self.save_btn, self.ref_btn, self.there):
            lay.addWidget(w)
        lay.addStretch(1)
        self.layer_label = theme.label("Layer")
        self.layer = QtWidgets.QComboBox()
        self.layer.currentIndexChanged.connect(self._layer_chosen)
        lay.addWidget(self.layer_label)
        lay.addWidget(self.layer)
        lay.addWidget(theme.label("Average"))
        self.average = QtWidgets.QSpinBox()
        self.average.setRange(1, 200)
        self.average.setValue(int(engine.cfg["acquisition"]["average"]))
        self.average.setToolTip("Running average of the images on screen, in frames. Files and traces keep every frame.")
        self.average.valueChanged.connect(self._average)
        lay.addWidget(self.average)
        lay.addWidget(theme.label("Traces"))
        self.kind = QtWidgets.QComboBox()
        self.kind.addItem("ΔF/F", "dff")
        self.kind.addItem("Mean", "mean")
        self.kind.setCurrentIndex(max(0, self.kind.findData(engine.cfg["display"]["trace"])))
        self.kind.setToolTip("ΔF/F: the mean of the ROI divided by its median over the time shown (baseline is 1)")
        self.kind.currentIndexChanged.connect(lambda: engine.cfg["display"].update(trace=self.kind.currentData()))
        lay.addWidget(self.kind)
        self.stage_at = None
        for p in panels:
            p.roi_drawn.connect(self._drawn)
            p.polygon_drawn.connect(self._polygon)
        self.set_layers(1)
        self.set_regions([])

    # ------------------------------------------------------------------ drawing
    def draw(self, shape):
        self.drawing = shape
        for s, b in self.shapes.items():
            b.setChecked(s == shape)
        for p in self.panels:
            p.start_drawing(shape) if shape else p.stop_drawing()
        self._draw_regions()
        if shape == "polygon":
            self.flash("Click the corners, double click the last one. Right click takes back a corner.")
        elif shape:
            self.flash("Drag on an image, as often as you like. Click the button again to stop drawing.")

    def _drawn(self, shape, x0, y0, x1, y1):
        self._add(dragged(next_name(self.engine.regions), shape, x0, y0, x1, y1, self.engine.layer, self.panels[0].aspect))

    def _polygon(self, corners):
        if len(corners) >= 3:
            self._add(Region.polygon(next_name(self.engine.regions), corners, self.engine.layer))
        else:
            self.flash("A polygon needs at least 3 corners.")

    def _add(self, region):
        w, h = self.engine.sensor.width, self.engine.sensor.height
        if not region.mask(h, w, 0)[2].any():
            return self.flash("That ROI holds no pixels. Draw it on the image.")
        self.set_regions([*self.engine.regions, region], select=region.name)

    def set_regions(self, regions, select=None):
        self.engine.set_regions(regions)
        select = select or self.names.currentText()
        self.names.blockSignals(True)
        self.names.clear()
        self.names.addItems([r.name for r in regions])
        self.names.setCurrentIndex(max(0, self.names.findText(select)) if regions else -1)
        self.names.blockSignals(False)
        self.names.setEnabled(bool(regions))
        self.delete.setEnabled(bool(regions))
        self._draw_regions()

    def _here(self) -> list[int]:
        """Numbers of the ROIs on the layer that is shown."""
        return [i for i, r in enumerate(self.engine.regions) if r.layer == self.engine.layer]

    def _draw_regions(self, *_):
        here = self._here()
        chosen = self.names.currentIndex()
        for p in self.panels:
            p.set_targets([self.engine.regions[i] for i in here], here.index(chosen) if chosen in here else None,
                          editable=self.drawing is None, on_moved=self._moved)

    def _moved(self, k, x, y, size):
        i = self._here()[k]
        regions = list(self.engine.regions)
        regions[i] = reshaped(regions[i], x, y, size)
        # after the mouse handler of the moved item has returned, because its item is replaced
        QtCore.QTimer.singleShot(0, lambda: self.set_regions(regions, select=regions[i].name))

    def _delete(self):
        i = self.names.currentIndex()
        if i >= 0:
            self.set_regions([r for k, r in enumerate(self.engine.regions) if k != i])

    # ------------------------------------------------------------------ display
    def set_layers(self, n):
        if self.layer.count() != n:
            self.layer.blockSignals(True)
            self.layer.clear()
            self.layer.addItems([f"{k + 1} of {n}" for k in range(n)])
            self.engine.layer = min(self.engine.layer, n - 1)
            self.layer.setCurrentIndex(self.engine.layer)
            self.layer.blockSignals(False)
            self._draw_regions()
        for w in (self.layer, self.layer_label):
            w.setVisible(n > 1)

    def _layer_chosen(self, k):
        self.engine.layer = max(0, k)
        self.engine.update_display()
        if self.drawing != "polygon":
            self._draw_regions()

    def _average(self, n):
        self.engine.cfg["acquisition"]["average"] = n
        self.engine.update_display()

    # ------------------------------------------------------------------ files
    def _choose(self):
        folder = str(records_folder(self.engine.cfg))
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Load ROIs", folder, "ROIs (*_rois.json)")
        if path:
            self.load(path)

    def load(self, path):
        try:
            found = load_rois(path)
            full = (self.engine.sensor.width, self.engine.sensor.height)
            if tuple(found["full"]) != full:
                raise ValueError(f"{Path(path).name}: its field has {found['full'][0]} x {found['full'][1]} pixels, this setup "
                                 f"{full[0]} x {full[1]}. The ROIs were not loaded.")
        except ValueError as error:
            return self.problem(str(error))
        doubt = mouse_doubt(Path(path).name, found["stage"].get("mouse", ""), self.engine.session.get("mouse_id", ""))
        if doubt and not go_on(self, "Mouse of the ROIs", f"{doubt}\n\nIts ROIs, reference image and stage positions may be of another animal. "
                               "Load them anyway?", "Load anyway"):
            return
        self._use(found, path)
        self.stage_at = (found["stage"].get("position") or None)
        self.file_read.emit()
        self.flash(f"{len(found['regions'])} ROIs loaded from {Path(path).name}.")

    def _use(self, found, path, keep=False):
        self.engine.reference = {"images": found["images"], "roi": found["roi"], "name": Path(path).name, "place": found.get("place")}
        self.engine.finder.set_file(path, found)
        self.stage_at = None
        if not keep:
            self.set_regions(found["regions"])
        self.ref_btn.setChecked(False)
        self.loaded.emit()

    def on_screen(self) -> dict:
        """The images of the running live view, all channels. Without one there are none: the stage may have moved since."""
        job = self.engine.job
        if self.engine.state != "live" or job is None or job["scan"].zoom != 1 or any(p.live is None for p in self.panels):
            return {}
        return {p.channel: [p.live[0]] for p in self.panels}

    # ---- places of a mouse
    def _not_saved(self) -> bool:
        """ROIs are drawn that no place has."""
        drawn = [region_dict(r) for r in self.engine.regions]
        return bool(drawn) and not any(drawn == (p.kept.get("rois") or []) for p in self.engine.map.locations)

    def show_place(self, place):
        """The ROIs and the reference image of a place of the mouse. None: of no place."""
        mouse = self.engine.mouse
        if place is None:
            mouse.at = self.engine.reference = self.engine.finder.file = self.engine.finder.anchor = self.stage_at = None
            self.ref_btn.setChecked(False)
            return self.loaded.emit()
        try:
            found = mouse.shown(place)
        except Exception as error:
            return self.problem(str(error))
        keep = not place.kept.get("rois") and not found["images"]  # nothing was saved with it
        if not keep and self._not_saved():
            box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Question, "ROIs", "The drawn ROIs are not saved with any location. Replace "
                                        f"them by those of {place.name}?", parent=self)
            go = box.addButton("Replace", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
            box.addButton("Keep the drawn ones", QtWidgets.QMessageBox.ButtonRole.RejectRole)
            box.exec()
            keep = box.clickedButton() is not go
        mouse.at = place
        self._use(found, place.name, keep)

    def compare(self, place):
        """The reference image of a saved location, or of a recording in the list of the loaded file. The drawn ROIs stay."""
        try:
            path = place.kept.get("file")
            found = load_rois(path) if path else self.engine.mouse.shown(place)
            if not found["images"]:
                raise ValueError(f"{place.name} has no reference image that can be read.")
        except Exception as error:
            return self.problem(str(error))
        at = found["stage"].get("position") if path else self.stage_at
        self._use(found, path or place.name, keep=True)
        self.stage_at = at

    def _save_place(self):
        e, images = self.engine, self.on_screen()
        try:
            if not images and e.mouse.here() is None:
                raise RuntimeError("Start Live first: a new location of the mouse is saved with its image.")
            place, new = e.save_here(images)
        except Exception as error:
            return self.problem(f"The ROIs could not be saved: {error}")
        self.placed.emit()
        if images and (e.finder.file or {}).get("place") is place:
            self.compare(place)  # with the new image from now on
        self.flash(f"{'New location ' if new else 'Saved with '}{place.name}: {len(e.regions)} ROIs" + (
            "" if images else ". Its image is the one from before: Live is off"))

    def _save(self):
        if self.engine.mouse.mouse:
            return self._save_place()
        if not self.engine.session.get("mouse_id") and not go_on(
                self, "No mouse", "No mouse is chosen, so the file will not say of which mouse these ROIs are. Save them anyway?", "Save anyway"):
            return
        images = {}
        for p in self.panels:
            if p.live is not None:
                images[p.channel] = [p.live[0]]
        folder = records_folder(self.engine.cfg)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            saved = self.engine.save_rois(folder / time.strftime("%Y%m%d_%H%M%S_rois.json"), images)
            self.flash(f"ROIs saved: {saved[0].name}")
        except Exception as error:
            self.problem(f"The ROIs could not be saved: {error}")

    def _go(self):
        try:
            self.engine.go_to(self.stage_at)
        except Exception as error:
            self.problem(str(error))

    def update_state(self):
        ref = self.engine.reference
        self.save_btn.setEnabled(bool(self.engine.regions) or bool(self.engine.mouse.mouse and not self.engine.mouse.hold))
        self.ref_btn.setEnabled(bool(ref and ref["images"]))
        self.there.setEnabled(bool(self.stage_at) and self.engine.links["stage"].connected and self.engine.state != "recording" and not self.engine.busy_with)
        theme.lock([self.there], LOCKED if self.engine.stage_locked else "")


class TracePlot(pg.PlotWidget):
    """Knows how long it took to paint."""

    def __init__(self):
        super().__init__()
        self.took = 0.0

    def paintEvent(self, ev):
        start = time.perf_counter()
        super().paintEvent(ev)
        self.took = time.perf_counter() - start


def thinned(t, lines, points: int):
    """Lines [ROI, time] with about so many points: of every few neighbours the lowest and the highest, so that no peak is lost."""
    n = 2 * len(t) // points
    if n < 3:
        return t, lines
    n += n % 2
    first = -round(t[0] / max(t[1] - t[0], 1e-9)) % n  # the groups stay the same while the window of time moves on
    k = (len(t) - first) // n
    if not k:
        return t, lines
    groups = lines[:, first:first + k * n].reshape(len(lines), k, n)
    out = np.stack([np.fmin.reduce(groups, axis=2), np.fmax.reduce(groups, axis=2)], axis=2).reshape(len(lines), 2 * k)
    return t[first:first + k * n:n // 2], out


class LiveTraces(QtWidgets.QWidget):
    """One plot per channel with a line for each ROI; without ROIs the mean of the whole image."""

    def __init__(self, engine):
        super().__init__()
        self.engine = engine
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        self.plots, self.curves = [], []
        for name in engine.channels:
            p = TracePlot()
            p.setFixedHeight(172)
            p.setLabel("left", name)
            p.setLabel("bottom", "Time (s)")
            p.getPlotItem().getAxis("left").setWidth(62)
            p.setMouseEnabled(x=False, y=False)
            p.setMenuEnabled(False)
            p.hideButtons()
            lay.addWidget(p, 1)
            self.plots.append(p)
            self.curves.append([])
        self._drawn, self._next = None, 0.0

    def draw(self, kind, shown):
        """shown: for each channel, whether it has an image; without one it has no trace either.
        A few times per second, and less often when it takes long (many ROIs, a busy PC): the window stays quick."""
        traces = self.engine.traces
        state = (traces.key, len(traces.t), traces.t[-1] if traces.t else 0, (kind, tuple(shown)))
        now = time.perf_counter()
        if state == self._drawn or (now < self._next and self._drawn is not None and self._drawn[::3] == state[::3]):
            return
        self._drawn, self._next = state, now + 8 * sum(p.took for p in self.plots)
        t, v = traces.get(kind)
        words = "ΔF/F" if kind == "dff" else "mean"
        for c, (plot, curves) in enumerate(zip(self.plots, self.curves)):
            plot.setLabel("left", f"{self.engine.channels[c]} {words}")
            lines = v[c] if len(t) and shown[c] else np.zeros((0, 0))
            while len(curves) < len(lines):
                curves.append(theme.add_trace(plot, plot_pen(len(curves))))
            at, lines = thinned(t, lines, 2 * max(100, plot.width() - 70))
            for i, curve in enumerate(curves):
                if i < len(lines):
                    curve.setData(at, lines[i])
                else:
                    curve.setData([], [])
            if len(t):
                plot.setXRange(max(0.0, t[-1] - WINDOW_S), max(t[-1], 10.0), padding=0.01)
