"""ROIs on the Acquire page and their live traces. They are only for the screen: places to come back to are in Saved locations."""

from __future__ import annotations

import time

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, plot_pen

from ...engine.playback import Region
from ...engine.stim.rows import rows_of_run
from ...engine.twophoton.rois import WINDOW_S
from ...engine.twophoton.scan import layer_names
from .. import theme
from ..regions import RoiHands, delete_buttons, dragged, next_name, reshaped, shape_buttons
from ..stim_trace import StimStrip, StimSwitch


class RoiBar(QtWidgets.QWidget):
    """One row between images and traces. The ROIs are engine.regions, in pixels of the full field like the images. The fields average, kind and layer stand
    elsewhere on the page."""

    traces_shown = QtCore.Signal(bool)

    def __init__(self, engine, panels, flash):
        super().__init__()
        self.engine, self.panels, self.flash = engine, panels, flash
        self.drawing = None
        self.chosen = ""  # name of the selected one
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        lay.addWidget(theme.label("ΔF/F", ""))
        self.words = theme.ElidedLabel()
        lay.addWidget(self.words, 1)
        self.tools = QtWidgets.QWidget()  # only while they are needed
        tools = QtWidgets.QHBoxLayout(self.tools)
        tools.setContentsMargins(0, 0, 0, 0)
        tools.setSpacing(SIZE["gap"])
        self.shapes = shape_buttons(self.draw)
        for b in self.shapes.values():
            tools.addWidget(b)
        self.delete, self.delete_all = delete_buttons(self._delete, lambda: self.set_regions([]))
        tools.addWidget(self.delete)
        tools.addWidget(self.delete_all)
        lay.addWidget(self.tools)
        self.tools.hide()
        self.draw_btn = QtWidgets.QPushButton("Draw ROI")
        self.draw_btn.setCheckable(True)
        self.draw_btn.setToolTip("Draw circles on an image, and shows the buttons for other shapes and to delete ROIs. Pressed again: done")
        self.draw_btn.toggled.connect(self._drawing)
        lay.addWidget(self.draw_btn)
        self.hide_btn = QtWidgets.QPushButton("Hide traces")
        self.hide_btn.setToolTip("The images get the room of the traces. The ROIs stay, and so do their values")
        self.hide_btn.setCheckable(True)
        self.hide_btn.setChecked(not engine.cfg["display"]["traces"])
        self.hide_btn.toggled.connect(self._hide)
        lay.addWidget(self.hide_btn)
        # in the settings and in the panel of the next recording
        self.layer = QtWidgets.QComboBox()
        self.layer.setToolTip("The piezo layer in which ROIs are drawn and shown")
        self.layer.currentIndexChanged.connect(self._layer_chosen)
        self.layer_cell = theme.form_field("Layer shown", self.layer)
        self.average = QtWidgets.QSpinBox()
        self.average.setRange(1, 200)
        self.average.setValue(int(engine.cfg["acquisition"]["average"]))
        self.average.setToolTip("Running average of the images on screen, in frames. Files and traces keep every frame.")
        self.average.valueChanged.connect(self._average)
        self.kind = QtWidgets.QComboBox()
        self.kind.addItem("ΔF/F", "dff")
        self.kind.addItem("Mean", "mean")
        self.kind.setCurrentIndex(max(0, self.kind.findData(engine.cfg["display"]["trace"])))
        self.kind.setToolTip("ΔF/F: the mean of the ROI divided by its median over the time shown (baseline is 1)")
        self.kind.currentIndexChanged.connect(lambda: engine.cfg["display"].update(trace=self.kind.currentData()))
        theme.set_aside(self, self.layer_cell, self.average, self.kind)
        self.hands = RoiHands(self, lambda: [engine.regions[i] for i in self._here()], self._chosen_here, self._select_here, self._change,
                              self._delete)
        for p in panels:
            self.hands.add(p)
            p.roi_drawn.connect(self._drawn)
            p.polygon_drawn.connect(self._polygon)
        self.set_layers(1)
        self.set_regions([])
        self._hide(self.hide_btn.isChecked())

    def _drawing(self, on: bool) -> None:
        self.tools.setVisible(on)
        self.draw_btn.setText("Done" if on else "Draw ROI")
        self.draw("circle" if on else None)

    def _hide(self, on: bool) -> None:
        self.engine.cfg["display"]["traces"] = not on
        self.hide_btn.setText("Show traces" if on else "Hide traces")
        self.traces_shown.emit(not on)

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
        self.select(select or self.chosen)

    def select(self, name: str):
        self.chosen = name if any(r.name == name for r in self.engine.regions) else ""
        self.delete.setEnabled(bool(self.chosen))
        n = len(self.engine.regions)
        self.delete_all.setEnabled(n > 0)
        self.words.setText(f"{n} ROI{'' if n == 1 else 's'}" if n else "Mean of the whole image. Draw an ROI for its own trace")
        self._draw_regions()

    def _chosen_here(self) -> int | None:
        """Of those on the layer that is shown."""
        return next((k for k, i in enumerate(self._here()) if self.engine.regions[i].name == self.chosen), None)

    def _select_here(self, k):
        here = self._here()
        self.select(self.engine.regions[here[k]].name if k is not None and k < len(here) else "")

    def _here(self) -> list[int]:
        """Numbers of the ROIs on the layer that is shown."""
        return [i for i, r in enumerate(self.engine.regions) if r.layer == self.engine.layer]

    def _draw_regions(self, *_):
        here = self._here()
        for p in self.panels:
            p.set_targets([self.engine.regions[i] for i in here], self._chosen_here(), editable=self.drawing is None, on_moved=self._moved)

    def _moved(self, k, x, y, size):
        # after the mouse handler of the moved item has returned, because its item is replaced
        i = self._here()[k]
        region = reshaped(self.engine.regions[i], x, y, size)
        QtCore.QTimer.singleShot(0, self, lambda: self._change(i, region))

    def _change(self, i, region):
        if not region.mask(self.engine.sensor.height, self.engine.sensor.width, 0)[2].any():
            return self._draw_regions()  # it would be off the image
        regions = list(self.engine.regions)
        regions[i] = region
        self.set_regions(regions, select=region.name)

    def _delete(self):
        self.set_regions([r for r in self.engine.regions if r.name != self.chosen])

    # ------------------------------------------------------------------ display
    def set_layers(self, n, names=None):
        names = names or layer_names(n)
        if [self.layer.itemText(k) for k in range(self.layer.count())] != names:
            self.layer.blockSignals(True)
            self.layer.clear()
            self.layer.addItems(names)
            self.engine.layer = min(self.engine.layer, n - 1)
            self.layer.setCurrentIndex(self.engine.layer)
            self.layer.blockSignals(False)
            self._draw_regions()
        self.layer_cell.setVisible(n > 1)

    def _layer_chosen(self, k):
        self.engine.layer = max(0, k)
        self.engine.update_display()
        if self.drawing != "polygon":
            self._draw_regions()

    def _average(self, n):
        self.engine.cfg["acquisition"]["average"] = n
        self.engine.update_display()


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


def with_gaps(t, at, lines):
    """at, lines: what is drawn of the values at the times t. Where values are missing in t the lines [ROI, time] get a NaN, so that no line is drawn over it."""
    if len(t) < 3:
        return at, lines
    steps = np.diff(t)
    before = np.flatnonzero(steps > 2.5 * np.median(steps))
    where = np.searchsorted(at, t[before], side="right")
    inside = (where > 0) & (where < len(at))
    where, middle = where[inside], ((t[before] + t[before + 1]) / 2)[inside]
    return np.insert(at, where, middle), np.insert(lines, where, np.nan, axis=1)


class LiveTraces(QtWidgets.QWidget):
    """One plot per channel with a line for each ROI; without ROIs the mean of the whole image."""

    def __init__(self, engine):
        super().__init__()
        self.engine = engine
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        self.plots, self.curves, self.strips, self._run = [], [], [], None
        self.switch = StimSwitch(engine.cfg, self)
        for name in engine.channels:
            p = TracePlot()
            p.setMinimumHeight(80)
            p.setLabel("left", name)
            p.setLabel("bottom", "Time (s)")
            p.getPlotItem().getAxis("left").setWidth(62)
            p.setMouseEnabled(x=False, y=False)
            p.setMenuEnabled(False)
            p.hideButtons()
            col = QtWidgets.QVBoxLayout()
            col.setSpacing(2)
            col.addWidget(p)
            col.addWidget(strip := StimStrip(p, self.switch))
            col.addStretch(1)
            lay.addLayout(col, 1)
            self.strips.append(strip)
            self.plots.append(p)
            self.curves.append([])
        lay.addWidget(self.switch.button(), 0, QtCore.Qt.AlignmentFlag.AlignTop)
        self._drawn, self._next = None, 0.0

    def draw(self, kind, shown):
        """shown: for each channel, whether it has an image; without one it has no trace either.
        A few times per second, and less often when it takes long (many ROIs, a busy PC): the window stays quick."""
        traces = self.engine.traces
        run = (self.engine.job or {}).get("run")
        if run is not None and run != self._run:  # kept after the recording, as the traces are
            self._run = run
            rows = rows_of_run(self.engine)
            for strip in self.strips:
                strip.set_rows(rows)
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
            at, lines = with_gaps(t, *thinned(t, lines, 2 * max(100, plot.width() - 70)))
            for i, curve in enumerate(curves):
                if i < len(lines):
                    curve.setData(at, lines[i])
                else:
                    curve.setData([], [])
            if len(t):
                plot.setXRange(max(0.0, t[-1] - WINDOW_S), max(t[-1], 10.0), padding=0.01)
