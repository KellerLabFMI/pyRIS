"""Playback page: play a finished recording and plot the mean activity of drawn regions.

All reading is done by engine.player (engine/playback.py) in background threads; this page asks
for frames and traces on a timer. While a recording runs, playback waits.
"""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PyQt6 import QtCore, QtWidgets

from ..engine.config import resolve_path
from ..engine.playback import Region, find_recordings
from labstyle import SIZE, icon, plot_pen

from . import theme
from .image_panel import ImagePanel

SPEEDS = (0.1, 0.25, 0.5, 1, 2, 5, 10, 20)


class PlaybackPage(QtWidgets.QWidget):
    problem = QtCore.pyqtSignal(str)

    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.player = engine.player
        self.regions: list[Region] = []
        self._n_regions = 0
        self._rec = None  # the recording on screen
        self._entries: list[dict] = []
        self._newest = None
        self._index = 0
        self._play_from = None  # (time, frame) while playing
        self._was_busy = None
        self._cmap = None
        self._drawn_state = None
        self._plot_t = 0.0
        gap = SIZE["gap"]
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(gap)

        # ---- left: recordings and regions
        left = QtWidgets.QWidget()
        left.setFixedWidth(400)
        ll = QtWidgets.QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(gap)
        lay.addWidget(left)
        p = theme.Panel("Recent recordings")
        body = theme.body_layout(p)
        self.table = self._table(["Recording", "Saved", "Channels"])
        self.table.itemSelectionChanged.connect(self._row_chosen)
        body.addWidget(self.table)
        row = QtWidgets.QHBoxLayout()
        self.refresh_btn = QtWidgets.QPushButton("Refresh list")
        self.refresh_btn.setIcon(icon("arrow-clockwise"))
        self.refresh_btn.clicked.connect(self.refresh)
        self.file_btn = QtWidgets.QPushButton("Open file")
        self.file_btn.setIcon(icon("folder-open"))
        self.file_btn.clicked.connect(self._choose_file)
        row.addWidget(self.refresh_btn)
        row.addWidget(self.file_btn)
        row.addStretch(1)
        body.addLayout(row)
        ll.addWidget(p, 3)

        p = theme.Panel("Regions")
        body = theme.body_layout(p)
        row = QtWidgets.QHBoxLayout()
        self.rect_btn = QtWidgets.QPushButton("Draw rectangle")
        self.circle_btn = QtWidgets.QPushButton("Draw circle")
        self.delete_btn = QtWidgets.QPushButton("Delete region")
        self.rect_btn.clicked.connect(lambda: self._start_drawing("rect"))
        self.circle_btn.clicked.connect(lambda: self._start_drawing("circle"))
        self.delete_btn.clicked.connect(self._delete_region)
        for b in (self.rect_btn, self.circle_btn, self.delete_btn):
            row.addWidget(b)
        body.addLayout(row)
        self.hint = theme.label("", "secondary", wrap=True)
        body.addWidget(self.hint)
        self.region_table = self._table(["Name", "Shape", "Centre x, y (px)", "Pixels"])
        self.region_table.itemSelectionChanged.connect(self._draw_regions)
        body.addWidget(self.region_table)
        ll.addWidget(p, 2)

        # ---- right: status, images, transport, traces
        right = QtWidgets.QVBoxLayout()
        right.setSpacing(gap)
        lay.addLayout(right, 1)
        self.status = theme.Status()
        self.status.set("idle", "No recording open. Choose one in the list, or use Open file.")
        right.addWidget(self.status)
        self.images = QtWidgets.QHBoxLayout()
        self.images.setSpacing(gap)
        right.addLayout(self.images, 3)
        self.panels: list[ImagePanel] = []

        bar = QtWidgets.QHBoxLayout()
        bar.setSpacing(gap)
        self.play_btn = QtWidgets.QPushButton("Play")
        self.play_btn.setIcon(icon("play"))
        self.play_btn.clicked.connect(self._toggle_play)
        bar.addWidget(self.play_btn)
        # slider plus number box; the range changes with every recording and both follow playback
        self.slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.slider.valueChanged.connect(lambda v: self._go(v, by_hand=True))
        bar.addWidget(self.slider, 1)
        bar.addWidget(theme.label("Frame"))
        self.frame_box = QtWidgets.QSpinBox()
        self.frame_box.setKeyboardTracking(False)
        self.frame_box.setMinimumWidth(90)
        self.frame_box.valueChanged.connect(lambda v: self._go(v - 1, by_hand=True))
        bar.addWidget(self.frame_box)
        self.time_label = theme.label("", "numbers")
        self.time_label.setMinimumWidth(170)
        bar.addWidget(self.time_label)
        bar.addWidget(theme.label("Speed"))
        self.speed = QtWidgets.QComboBox()
        for s in SPEEDS:
            self.speed.addItem(f"{s:g} x", float(s))
        self.speed.setCurrentIndex(SPEEDS.index(1))
        self.speed.currentIndexChanged.connect(self._speed_changed)
        bar.addWidget(self.speed)
        right.addLayout(bar)

        self.trace_status = theme.Status()
        self.trace_status.set("idle", "Draw a region on the image to plot its mean activity.")
        right.addWidget(self.trace_status)
        self.plots_box = QtWidgets.QVBoxLayout()
        self.plots_box.setSpacing(4)
        right.addLayout(self.plots_box, 2)
        self.plots: list[pg.PlotWidget] = []
        self.cursors: list[pg.InfiniteLine] = []
        self.curves: dict = {}

        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)
        self._set_enabled()

    @staticmethod
    def _table(headers):
        t = QtWidgets.QTableWidget(0, len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.verticalHeader().setVisible(False)
        t.setShowGrid(False)
        t.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        t.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        t.horizontalHeader().setStretchLastSection(True)
        return t

    def set_colormap(self, cmap):
        self._cmap = cmap
        for p in self.panels:
            p.set_colormap(cmap)

    # ------------------------------------------------------------------ recordings
    def showEvent(self, ev):
        super().showEvent(ev)
        self.timer.start(33)
        if not self.player.busy():
            self.refresh()
            self._open_newest()

    def hideEvent(self, ev):
        super().hideEvent(ev)
        self._pause()
        self.timer.stop()

    @staticmethod
    def _entry_key(e):
        return e["folder"], e["base"]

    def _open_newest(self):
        """A new recording since the last visit is opened by itself."""
        if self._entries and self._entry_key(self._entries[0]) != self._newest:
            self._newest = self._entry_key(self._entries[0])
            self.table.selectRow(0)

    def refresh(self):
        folder = resolve_path(self.engine.cfg, self.engine.cfg["save_folder"])
        self._entries = find_recordings(folder)
        shown = (str(self._rec.folder), self._rec.base) if self._rec else None
        self.table.blockSignals(True)
        self.table.setRowCount(len(self._entries))
        self.table.clearSelection()
        for i, e in enumerate(self._entries):
            when = time.strftime("%d.%m. %H:%M", time.localtime(e["modified"]))
            for c, text in enumerate((e["base"], when, ", ".join(e["channels"]))):
                self.table.setItem(i, c, QtWidgets.QTableWidgetItem(text))
            if self._entry_key(e) == shown:
                self.table.selectRow(i)
        self.table.blockSignals(False)
        if not self._entries and self._rec is None:
            self.status.set("idle", f"No recordings in {folder}. Use Open file for another folder.")

    def _row_chosen(self):
        rows = self.table.selectionModel().selectedRows()
        if rows:
            self.open(self._entries[rows[0].row()])

    def _choose_file(self):
        folder = str(resolve_path(self.engine.cfg, self.engine.cfg["save_folder"]))
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open recording", folder, "Recordings (*.wid *.h5)")
        if path:
            self.table.clearSelection()
            self.open(path)

    def open(self, source):
        self._pause()
        try:
            self.player.open(source)
        except RuntimeError as error:
            self.status.set("idle", str(error))
            return
        self._rec = None
        name = source["base"] if isinstance(source, dict) else Path(source).name
        self.status.set("idle", f"Opening {name}")
        self._set_enabled()

    def _opened(self, rec):
        self._rec = rec
        n = len(rec.movies)
        w, h = rec.movies[0].width, rec.movies[0].height
        while len(self.panels) < n:
            panel = ImagePanel("", (w, h))
            panel.roi_drawn.connect(self._region_drawn)
            if self._cmap is not None:
                panel.set_colormap(self._cmap)
            self.panels.append(panel)
            self.images.addWidget(panel, 1)
        while len(self.plots) < n:
            self._add_plot()
        for k, panel in enumerate(self.panels):
            panel.setVisible(k < n)
            self.plots[k].setVisible(k < n)
            if k < n:
                m = rec.movies[k]
                panel.title.setText(m.suffix)
                panel.set_sensor_size(m.width, m.height)
                self.plots[k].setLabel("left", m.suffix)
                self.plots[k].showAxis("bottom", k == n - 1)
        if any(not (0 <= r.x < w and 0 <= r.y < h) for r in self.regions):
            self.regions = []  # drawn on a recording with a larger frame
        for box, lo, hi in ((self.slider, 0, rec.n - 1), (self.frame_box, 1, rec.n)):
            box.blockSignals(True)
            box.setRange(lo, hi)
            box.blockSignals(False)
        self._index = -1
        self._go(0)
        for plot in self.plots[:n]:
            plot.setXRange(0, rec.n / rec.fps, padding=0.01)
        rate = f"{rec.fps:.5g} Hz" if rec.rate_known else "frame rate unknown, times are frame numbers"
        text = f"{rec.base}: {rec.n:,} frames, {rec.n / rec.fps:.1f} s, {rate}, {w} x {h} px"
        mouse = (rec.meta.get("session") or {}).get("mouse_id")
        if mouse:
            text += f", mouse {mouse}"
        if rec.problems:
            self.status.set("error", text + ". Problems in this recording: " + "; ".join(rec.problems))
        else:
            self.status.set("ok", text)
        self._regions_changed()

    def _add_plot(self):
        plot = pg.PlotWidget()
        plot.setMinimumHeight(90)
        plot.setLabel("bottom", "Time (s)")
        plot.getPlotItem().getAxis("left").setWidth(70)
        plot.setClipToView(True)
        plot.setDownsampling(auto=True, mode="peak")
        plot.setMenuEnabled(False)
        plot.setMouseEnabled(x=True, y=False)
        cursor = pg.InfiniteLine(0, angle=90, movable=True, pen=pg.mkPen(theme.current().text2, width=1))
        cursor.sigDragged.connect(lambda line: self._go_time(line.value()))
        plot.addItem(cursor, ignoreBounds=True)
        plot.scene().sigMouseClicked.connect(lambda ev, p=plot: self._plot_clicked(ev, p))
        if self.plots:
            plot.setXLink(self.plots[0])
        self.plots.append(plot)
        self.cursors.append(cursor)
        self.plots_box.addWidget(plot, 1)

    # ------------------------------------------------------------------ position
    def _go(self, index: int, by_hand: bool = False):
        rec = self._rec
        if rec is None:
            return
        index = int(np.clip(index, 0, rec.n - 1))
        if by_hand and self._play_from is not None:
            self._play_from = (time.perf_counter(), index)
        if index == self._index:
            return
        self._index = index
        for w, v in ((self.slider, index), (self.frame_box, index + 1)):
            w.blockSignals(True)
            w.setValue(v)
            w.blockSignals(False)
        t = index / rec.fps
        self.time_label.setText(f"{t:.2f} / {rec.n / rec.fps:.2f} s")
        for c in self.cursors:
            c.setValue(t)
        self.player.request(index)

    def _go_time(self, t: float):
        if self._rec is not None:
            self._go(int(round(t * self._rec.fps)), by_hand=True)

    def _plot_clicked(self, ev, plot):
        vb = plot.getPlotItem().vb
        if ev.button() == QtCore.Qt.MouseButton.LeftButton and vb.sceneBoundingRect().contains(ev.scenePos()):
            self._go_time(vb.mapSceneToView(ev.scenePos()).x())

    def _toggle_play(self):
        if self._play_from is not None:
            self._pause()
            return
        if self._rec is None:
            return
        if self._index >= self._rec.n - 1:
            self._go(0)
        self._play_from = (time.perf_counter(), self._index)
        self.play_btn.setText("Pause")
        self.play_btn.setIcon(icon("pause"))

    def _pause(self):
        self._play_from = None
        self.play_btn.setText("Play")
        self.play_btn.setIcon(icon("play"))

    def _speed_changed(self):
        if self._play_from is not None:
            self._play_from = (time.perf_counter(), self._index)

    # ------------------------------------------------------------------ regions
    def _start_drawing(self, shape):
        for p in self.panels:
            p.start_drawing(shape)
        self.hint.setText("Drag on an image " + ("from corner to corner." if shape == "rect"
                                                 else "from the centre outwards."))

    def _region_drawn(self, shape, x0, y0, x1, y1):
        for p in self.panels:
            p.stop_drawing()
        if shape == "circle":
            r = float(np.hypot(x1 - x0, y1 - y0))
            geometry = {"x": x0, "y": y0, "radius": r}
        else:
            geometry = {"x": (x0 + x1) / 2, "y": (y0 + y1) / 2, "width": abs(x1 - x0), "height": abs(y1 - y0)}
        region = Region(f"R{self._n_regions + 1}", shape, **geometry)
        if not self._n_pixels(region):
            self.hint.setText("That region holds no pixels. Draw it again on the image.")
            return
        self._n_regions += 1
        self.regions.append(region)
        self._regions_changed(select=len(self.regions) - 1)

    def _n_pixels(self, region) -> int:
        m = self._rec.movies[0]
        return int(region.mask(m.height, m.width)[2].sum())

    def _region_moved(self, i, x, y, size):
        r = self.regions[i]
        r.x, r.y = float(x), float(y)
        if r.shape == "circle":
            r.radius = abs(float(size[0])) / 2
        else:
            r.width, r.height = abs(float(size[0])), abs(float(size[1]))
        # after the mouse handler of the moved item has returned, because its item is replaced
        QtCore.QTimer.singleShot(0, lambda: self._regions_changed(select=i))

    def _selected(self):
        rows = self.region_table.selectionModel().selectedRows()
        return rows[0].row() if rows else None

    def _delete_region(self):
        i = self._selected()
        if i is None and len(self.regions) == 1:
            i = 0
        if i is None:
            self.hint.setText("Select a region in the list first.")
            return
        del self.regions[i]
        self._regions_changed()

    def _regions_changed(self, select=None):
        self.region_table.blockSignals(True)
        self.region_table.setRowCount(len(self.regions))
        self.region_table.clearSelection()
        for i, r in enumerate(self.regions):
            n = self._n_pixels(r) if self._rec else 0
            shape = {"rect": "Rectangle", "circle": "Circle"}[r.shape]
            for c, text in enumerate((r.name, shape, f"{r.x:.0f}, {r.y:.0f}", f"{n:,}")):
                self.region_table.setItem(i, c, QtWidgets.QTableWidgetItem(text))
        if select is not None and select < len(self.regions):
            self.region_table.selectRow(select)
        self.region_table.blockSignals(False)
        self.hint.setText("Drag a region to move it, or its handle to resize it. Regions apply to every channel."
                          if self.regions else "Draw a region on an image. It applies to every channel.")
        self.player.set_regions([Region(**vars(r)) for r in self.regions])
        self._drawn_state = None
        self._draw_regions()
        self._draw_traces()
        self._set_enabled()

    def _draw_regions(self):
        for p in self.panels:
            p.set_targets(self.regions, self._selected(), editable=True, on_moved=self._region_moved)

    # ------------------------------------------------------------------ traces
    def _draw_traces(self):
        rec = self._rec
        if rec is None:
            return
        traces = {(k, i): self.player.trace(k, r) for k in range(len(rec.movies)) for i, r in enumerate(self.regions)}
        state = tuple((key, None if t is None else (t.count, t.error)) for key, t in traces.items())
        if state == self._drawn_state:
            return
        self._drawn_state = state
        for key in [key for key in self.curves if key not in traces]:
            self.plots[key[0]].removeItem(self.curves.pop(key))
        for (k, i), t in traces.items():
            curve = self.curves.get((k, i))
            if curve is None:
                curve = self.curves[(k, i)] = self.plots[k].plot(pen=plot_pen(i), connect="finite")
            if t is None or not t.count:
                curve.setData([], [])
                continue
            at = np.flatnonzero(t.done)
            curve.setData(at / rec.fps, t.values[at])
        for plot in self.plots:
            plot.enableAutoRange(axis="y")
        known = [t for t in traces.values() if t is not None]
        if not self.regions:
            self.trace_status.set("idle", "Draw a region on the image to plot its mean activity.")
        elif any(t.error for t in known):
            self.trace_status.set("error", next(t.error for t in known if t.error))
        elif len(known) == len(traces) and all(t.complete for t in known):
            blank = sum(int(m.blank.sum()) for m in rec.movies)
            text = "Mean raw pixel value (counts) in each region, every frame."
            if blank:
                text += f" {blank} blank frames (triggers without a frame) are left out."
            self.trace_status.set("ok", text)
        else:
            total = sum(rec.movies[k].n for k, _i in traces)
            self.trace_status.set("active", f"Reading the traces: {sum(t.count for t in known):,} of {total:,} "
                                            "frames. The curves fill in as they are read.")

    # ------------------------------------------------------------------ timer
    def _set_enabled(self):
        busy = self.player.busy()
        ready = self._rec is not None and not busy
        for w in (self.play_btn, self.slider, self.frame_box, self.speed, self.rect_btn, self.circle_btn):
            w.setEnabled(ready)
        self.delete_btn.setEnabled(ready and bool(self.regions))
        for w in (self.table, self.file_btn, self.refresh_btn):
            w.setEnabled(not busy)

    def _tick(self):
        for text in self.player.take_errors():
            self.problem.emit(text)
            if self._rec is None and not self.player.opening:
                self.status.set("error", text)
        busy = self.player.busy()
        if busy != self._was_busy:
            was, self._was_busy = self._was_busy, busy
            self._set_enabled()
            if busy:
                self._pause()
                self.trace_status.set("idle", "A recording is running. Playback waits, so that the disk is free "
                                              "for it.")
            elif was:
                self._drawn_state = None
                self.refresh()
                self._open_newest()
        rec = self.player.recording
        if rec is not None and rec is not self._rec:
            self._opened(rec)
        if self._rec is None or busy:
            return
        if self._play_from is not None:
            t0, i0 = self._play_from
            target = i0 + int((time.perf_counter() - t0) * self._rec.fps * self.speed.currentData())
            self._go(target)
            if target >= self._rec.n - 1:
                self._pause()
        got = self.player.take_frames()
        if got is not None:
            index, frames = got
            for k, frame in frames.items():
                m = self._rec.movies[k]
                self.panels[k].show_frame(frame, [0, 0, m.width, m.height], 1)
                self.panels[k].info.setText(f"frame {index + 1}" + ("  blank" if m.blank[index] else ""))
        now = time.perf_counter()
        if now - self._plot_t > 0.25:
            self._plot_t = now
            self._draw_traces()
