"""Traces page: the mean of every fiber, live, and under it the averages around the stimulations as ΔF/F.

The values are those of the _aux.h5: raw means, one per frame. This page only shows them.
"""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from ...engine.fiber.aligned import TrialStore, trial_dff
from labstyle import SIZE

from .. import theme
from ..borders import SIDE, UP, Borders
from ..detach import mark, seen
from ..reset_view import ResetView
from .roi_table import RoiTable, color_of

KEPT = 20000  # frames


def _line(role: str = "text2"):
    return pg.mkPen(getattr(theme.current(), role), width=1)


class _SidewaysBox(pg.ViewBox):
    """The mouse only drags left and right: the height follows the settings."""

    def __init__(self):
        super().__init__(enableMenu=False)
        self.setMouseEnabled(x=True, y=False)

    def wheelEvent(self, ev, axis=None):
        ev.ignore()

    def mouseDragEvent(self, ev, axis=None):
        if ev.button() == QtCore.Qt.MouseButton.LeftButton:
            super().mouseDragEvent(ev, axis)
        else:
            ev.ignore()


class AlignedPanel(theme.Panel):
    """The traces cut around each stimulation: one plot per power with the mean of every fiber. ΔF/F: the offset of the camera is
    subtracted, F0 is the mean of the frames before the stimulation."""

    def __init__(self, engine):
        super().__init__("Around the stimulations")
        self.engine = engine
        self.plots: dict[float, pg.PlotWidget] = {}
        self.rois, self.hidden = [], set()
        self.single = QtWidgets.QCheckBox("Show single trials")
        self.single.setToolTip("Draws each trial as a thin line behind the mean")
        self.single.toggled.connect(self.redraw)
        self.note = theme.ElidedLabel()
        self.on = QtWidgets.QCheckBox("On")
        self.on.setToolTip("Off: nothing is computed, and the trials so far are forgotten. They are in the files all the same.")
        self.on.setChecked(bool(engine.cfg["fiber"]["aligned"]["on"]))
        self.on.toggled.connect(self._switched)
        self.body.addLayout(theme.side_by_side((self.on, 0), (self.single, 0), (self.note, 1)))
        self.row = QtWidgets.QHBoxLayout()
        self.body.addLayout(self.row, 1)
        self.use_settings()

    def use_settings(self) -> None:
        """Another window, or another number of trials: the trials so far are forgotten."""
        a = self.engine.cfg["fiber"]["aligned"]
        self.store = TrialStore(int(a["frames_before"]), int(a["frames_after"]), int(a["max_trials"]))
        self.reset(self.rois)

    def _switched(self, on):
        self.engine.cfg["fiber"]["aligned"]["on"] = on
        self.reset(self.rois)

    def reset(self, rois) -> None:
        self.rois = list(rois)
        self.store.reset(len(self.rois))
        self.redraw()

    def add(self, numbers, means, events) -> None:
        if not self.on.isChecked():
            return
        new = self.store.add_samples(numbers, means) if len(numbers) else 0
        new += sum(self.store.add_trigger(*e) for e in events)
        if new:
            self.redraw()

    def _plot(self) -> pg.PlotWidget:
        p = pg.PlotWidget()
        p.setMouseEnabled(x=False, y=False)
        p.setMenuEnabled(False)
        p.hideButtons()
        p.setLabel("bottom", "Frames from the first pulse")
        p.getAxis("left").enableAutoSIPrefix(False)
        p.addItem(pg.InfiniteLine(0, pen=_line()))
        return p

    def redraw(self, *_) -> None:
        powers = self.store.powers()
        if list(self.plots) != powers:
            for p in self.plots.values():
                self.row.removeWidget(p)
                p.hide()
                p.deleteLater()
            self.plots = {mw: self._plot() for mw in powers}
            for k, p in enumerate(self.plots.values()):
                self.row.addWidget(p)
                if k:
                    p.setYLink(next(iter(self.plots.values())))
                else:
                    p.setLabel("left", "ΔF/F")
        offset = self.engine.offset_counts
        self.note.setText("Switched off." if not self.on.isChecked() else "No stimulation yet." if not powers else
                          f"Mean of each fiber. {offset:g} counts of the camera are subtracted.")
        x = self.store.time_axis()
        for mw, p in self.plots.items():
            trials = trial_dff(self.store.trials(mw), self.store.n_before, offset)
            p.setTitle(f"{mw:g} mW, {len(trials)} trial{'s' if len(trials) != 1 else ''}")
            for item in p.listDataItems():
                p.removeItem(item)
            for i, roi in enumerate(self.rois):
                if roi.name in self.hidden:
                    continue
                color = pg.mkColor(color_of(roi, i))
                if self.single.isChecked():
                    faint = pg.mkColor(color)
                    faint.setAlpha(70)
                    for trial in trials:
                        p.plot(x, trial[:, i], pen=pg.mkPen(faint, width=1), antialias=False)
                p.plot(x, trials[:, :, i].mean(axis=0), pen=pg.mkPen(color, width=2))
            p.setXRange(x[0], x[-1], padding=0)


class TracesPage(QtWidgets.QWidget):
    color_picked = QtCore.Signal(int, str)  # number of the fiber
    fibers_wanted = QtCore.Signal()  # to the page where they are drawn

    def __init__(self, engine):
        super().__init__()
        self.engine = engine
        self.rois, self.hidden = [], set()
        self.curves: list = []
        self.numbers, self.means = np.zeros(0, dtype=np.int64), np.zeros((0, 0))
        self._dragged = self._stale = False
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])

        self.plot = pg.PlotWidget(viewBox=_SidewaysBox())
        self.plot.setLabel("bottom", "Frame")
        self.reset = ResetView(self._follow)
        self.reset.add(self.plot)
        self.plot.setToolTip("Drag to look at earlier frames, double click to come back")
        self.plot.getViewBox().sigRangeChangedManually.connect(self._drag)
        self.plot.scene().sigMouseClicked.connect(self._clicked)
        none = QtWidgets.QWidget()
        nl = QtWidgets.QVBoxLayout(none)
        nl.addStretch(1)
        nl.addWidget(theme.label("No fibers yet. Their traces are shown here once they are drawn on the image."), 0,
                     QtCore.Qt.AlignmentFlag.AlignHCenter)
        go = QtWidgets.QPushButton("Draw the fibers")
        go.setToolTip("Goes to the page Imaging, where you draw the fibers on the image")
        go.clicked.connect(self.fibers_wanted)
        nl.addWidget(go, 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        nl.addStretch(1)
        self.stack = QtWidgets.QStackedWidget()
        self.stack.addWidget(none)
        self.stack.addWidget(mark(self.plot, "Fiber traces"))
        self.aligned = AlignedPanel(engine)
        columns, rows = Borders(SIDE, "columns"), Borders(UP, "rows")
        rows.add(self.stack, share=2)
        rows.add(self.aligned, share=1)
        columns.add(rows, share=1)
        columns.add(self._build_side(), 310)
        lay.addWidget(columns)
        self.set_rois(engine.fibers)

    def _build_side(self):
        side = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(side)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        t = self.engine.cfg["fiber"]["traces"]
        p = theme.Panel("Display")
        self.layout_box = QtWidgets.QComboBox()
        self.layout_box.setToolTip("Overlaid: all in one graph. Stacked: one above the other, so that none hides another")
        self.layout_box.addItem("Overlaid", False)
        self.layout_box.addItem("Stacked", True)
        self.layout_box.setCurrentIndex(int(bool(t["stacked"])))
        self.samples = QtWidgets.QSpinBox()
        self.samples.setToolTip("How many of the last frames the traces show")
        self.samples.setRange(10, KEPT)
        self.samples.setSingleStep(100)
        self.samples.setSuffix(" frames")
        self.samples.setValue(int(t["samples"]))
        p.body.addLayout(theme.side_by_side(theme.form_field("Traces", self.layout_box), theme.form_field("Shown", self.samples)))
        self.auto_y = QtWidgets.QCheckBox("Height follows the traces")
        self.auto_y.setToolTip("The scale changes by itself, so that all traces fit. Off: it stays from the lowest to the highest value below")
        self.auto_y.setChecked(True)
        p.body.addWidget(self.auto_y)
        self.y_min, self.y_max = QtWidgets.QDoubleSpinBox(), QtWidgets.QDoubleSpinBox()
        for w, value in ((self.y_min, 0), (self.y_max, 3000)):
            w.setRange(-1e6, 1e6)
            w.setToolTip("End of the scale, used while Height follows the traces is off")
            w.setDecimals(1)
            w.setValue(value)
            w.setEnabled(False)
            w.valueChanged.connect(self.redraw)
        p.body.addLayout(theme.side_by_side(theme.form_field("From (counts)", self.y_min), theme.form_field("To (counts)", self.y_max)))
        lay.addWidget(p)
        self.auto_y.toggled.connect(lambda on: [w.setEnabled(not on) for w in (self.y_min, self.y_max)] and self.redraw())
        self.layout_box.currentIndexChanged.connect(self._display_changed)
        self.samples.valueChanged.connect(self._display_changed)
        p = theme.Panel("Fibers")
        self.table = RoiTable(with_shown=True)
        self.table.color_picked.connect(lambda row, color: self.color_picked.emit(self.rois[row].number, color))
        self.table.shown_changed.connect(self._show_one)
        p.body.addWidget(self.table)
        lay.addWidget(p, 1)
        return side

    # ------------------------------------------------------------------ fibers and samples
    def set_rois(self, rois) -> None:
        """Other fibers: the traces begin anew."""
        for c in self.curves:
            self.plot.removeItem(c)
        self.rois = list(rois)
        self.hidden &= {r.name for r in rois}
        self.curves = []
        for r in rois:
            # thin and not smoothed: anything else takes pyqtgraph too long
            c = self.plot.plot(antialias=False)
            c.setClipToView(True)
            c.setVisible(r.name not in self.hidden)
            self.curves.append(c)
        self._forget()
        self.set_colors(rois)
        self.stack.setCurrentIndex(int(bool(rois)))

    def set_colors(self, rois) -> None:
        self.rois = list(rois)
        for i, (c, r) in enumerate(zip(self.curves, self.rois)):
            c.setPen(pg.mkPen(color_of(r, i), width=1, style=QtCore.Qt.PenStyle.DashLine if r.is_background else QtCore.Qt.PenStyle.SolidLine))
        self.table.set_rois(self.rois, self.hidden)
        self.aligned.rois, self.aligned.hidden = self.rois, self.hidden
        self.aligned.redraw()
        self.redraw()

    def _forget(self):
        self.numbers, self.means = np.zeros(0, dtype=np.int64), np.zeros((0, len(self.rois)))
        self.aligned.reset(self.rois)
        self._dragged = False
        self.reset.clear()

    def add(self, numbers, means, events, draw: bool = True) -> None:
        """What came since the last time (FiberEngine.new_samples, new_stim_events). draw: False keeps it for the next picture."""
        if len(numbers) and means.shape[1] == len(self.rois):
            if len(self.numbers) and numbers[0] <= self.numbers[-1]:  # the camera was started again
                self._forget()
            self.numbers = np.concatenate([self.numbers, numbers])[-KEPT:]
            self.means = np.concatenate([self.means, means])[-KEPT:]
            self._stale = True
        self.aligned.add(numbers, means, events)
        if self._stale and draw and seen(self):
            self.redraw()

    # ------------------------------------------------------------------ plot
    def _display_changed(self, *_):
        self.engine.cfg["fiber"]["traces"].update(samples=self.samples.value(), stacked=self.layout_box.currentData())
        self.redraw()

    def _show_one(self, row, on):
        name = self.rois[row].name
        (self.hidden.discard if on else self.hidden.add)(name)
        self.curves[row].setVisible(on)
        self.aligned.redraw()
        self.redraw()

    def _drag(self, *_):
        if not self._dragged:
            self._dragged = True
            self.redraw()

    def _clicked(self, ev):
        if ev.double():
            self.reset.reset()

    def _follow(self):
        self._dragged = False
        self.redraw()

    def redraw(self, *_) -> None:
        self._stale = False
        stacked, n = self.layout_box.currentData(), self.samples.value()
        first = 0 if self._dragged else max(0, len(self.numbers) - n)
        x, y = self.numbers[first:], self.means[first:]
        shown = [i for i, r in enumerate(self.rois) if r.name not in self.hidden]
        step = 0.0
        if stacked and shown and np.isfinite(y[:, shown]).any():  # the first one on top
            step = 1.1 * float(np.nanmax(np.nanmax(y[:, shown], axis=0) - np.nanmin(y[:, shown], axis=0)))
        for k, i in enumerate(shown):
            self.curves[i].setData(x, y[:, i] + (len(shown) - 1 - k) * step)
        self.plot.setLabel("left", "Mean of the fiber (counts)" + (", one above the other" if stacked else ""))
        if not self._dragged:  # always as wide as chosen: filled from the left, then it moves on
            end = x[-1] if len(x) >= n else (x[0] if len(x) else 1) + n - 1
            self.plot.setXRange(end - n + 1, end, padding=0)
        if self.auto_y.isChecked():
            self.plot.enableAutoRange(axis="y")
        else:
            self.plot.setYRange(self.y_min.value(), self.y_max.value(), padding=0)
