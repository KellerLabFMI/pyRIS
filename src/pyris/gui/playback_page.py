"""Playback page: play a finished recording and plot the mean activity of drawn regions.

All reading is done by engine.player (engine/playback.py) in background threads; this page asks
for frames and traces on a timer. While a recording runs, playback waits.
"""

from __future__ import annotations

import time
from dataclasses import replace
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from ..engine.config import resolve_path
from ..engine.files import recording_folders
from ..engine.playback import MEDIAN_FRAMES, Region, divide_by_median, find_recordings
from ..engine.twophoton.rois import load_rois, moved, save_rois
from labstyle import SIZE, icon, plot_pen

from . import theme
from .detach import mark, seen
from .image_panel import ImagePanel, RoiThumbnail, view_flip
from .regions import SHAPES, dragged, next_name, reshaped, shape_buttons

SPEEDS = (0.1, 0.25, 0.5, 1, 2, 5, 10, 20, 50, 100)
KINDS = ("mean", "dff")  # the two plots of every channel
KEEP_PERCENT = (100, 50, 25, 10, 5, 2, 1)  # of the frames; 1 % is the default


class PlaybackPage(QtWidgets.QWidget):
    problem = QtCore.Signal(str)
    color_chosen = QtCore.Signal(str, str)  # channel, colour
    opened = QtCore.Signal()  # a recording is shown; there may be new images and plots

    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.player = engine.player
        self.regions: list[Region] = []
        self._other_layers: dict[int, list] = {}  # ROIs on the piezo layers that are not on screen
        self._step = 100  # every step-th frame is played and used for the traces
        self._drawing = None  # shape being drawn; stays on until switched off
        self._rec = None  # the recording on screen
        self._entries: list[dict] = []
        self._newest = None
        self._index = 0
        self._play_from = None  # (time, frame) while playing
        self._was_busy = None
        self._was_recording = False
        self._n_files = 0  # finished files of the running recording
        self._drawn_state = None
        self._plot_t = 0.0
        self._frames: dict = {}  # on screen
        self._shown = None  # ((folder, base), layer) of the ROIs
        self._hidden: set[str] = set()  # channels ticked off
        self._note = ""
        self._frame_text: dict[int, str] = {}  # panel number -> what its image is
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

        p = theme.Panel("ROI")
        body = theme.body_layout(p)
        row = QtWidgets.QHBoxLayout()
        self.shape_btns = shape_buttons(self._set_drawing)
        for b in self.shape_btns.values():
            row.addWidget(b)
        self.delete_btn = QtWidgets.QPushButton()
        self.delete_btn.setIcon(icon("trash"))
        self.delete_btn.setAccessibleName("Delete ROI")
        self.delete_btn.setToolTip("Delete the ROI selected in the list. The recording is not changed.")
        self.delete_btn.clicked.connect(self._delete_region)
        row.addStretch(1)
        self.load_rois_btn = QtWidgets.QPushButton("Load")
        self.load_rois_btn.setIcon(icon("folder-open"))
        self.load_rois_btn.setToolTip("Load ROIs from a _rois.json file. They replace the present ones.")
        self.load_rois_btn.clicked.connect(self._choose_rois)
        self.save_rois_btn = QtWidgets.QPushButton("Save")
        self.save_rois_btn.setIcon(icon("floppy-disk"))
        self.save_rois_btn.setToolTip("Save the ROIs with the images on screen as reference. The recording is not changed.")
        self.save_rois_btn.clicked.connect(self._save_rois)
        for b in (self.load_rois_btn, self.save_rois_btn):  # two-photon recordings only
            b.hide()
            row.addWidget(b)
        row.addWidget(self.delete_btn)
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
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(gap)
        row.addWidget(self.status, 1)
        self.show_row = QtWidgets.QHBoxLayout()  # a tick for each channel of a two-photon recording
        self.show_row.setSpacing(SIZE["padding"])
        self.show_boxes: list[QtWidgets.QCheckBox] = []
        row.addLayout(self.show_row)
        right.addLayout(row)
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
        self.slider.valueChanged.connect(lambda v: self._go(self._snap(v), by_hand=True))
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
        self.layer_label = theme.label("Layer")
        self.layer = QtWidgets.QComboBox()
        self.layer.setToolTip("Piezo layer. Each layer has its own ROIs.")
        self.layer.currentIndexChanged.connect(self._layer_chosen)
        for w in (self.layer_label, self.layer):
            w.hide()
            bar.addWidget(w)
        bar.addWidget(theme.label("Downsample to"))
        self.keep = QtWidgets.QComboBox()
        for pct in KEEP_PERCENT:
            self.keep.addItem("", int(round(100 / pct)))
        self.keep.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.keep.setToolTip("Share of the frame rate used for playback and for the traces. Frames in between are "
                             "skipped, not averaged. The files are not changed.")
        self.keep.currentIndexChanged.connect(self._keep_changed)
        bar.addWidget(self.keep)
        bar.addWidget(theme.label("Speed"))
        self.speed = QtWidgets.QComboBox()
        for s in SPEEDS:
            self.speed.addItem(f"{s:g} x", float(s))
        self.speed.setCurrentIndex(SPEEDS.index(1))
        self.speed.currentIndexChanged.connect(self._speed_changed)
        bar.addWidget(self.speed)
        right.addLayout(bar)

        self.trace_status = theme.Status()
        self.trace_status.set("idle", "Draw an ROI on the image to plot its activity.")
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(gap)
        row.addWidget(self.trace_status, 1)
        row.addWidget(theme.label("Images"))
        self.show_images = QtWidgets.QComboBox()
        self.show_images.addItem("Counts", False)
        self.show_images.addItem("ΔF/F", True)
        self.show_images.setAccessibleName("Images")
        self.show_images.setToolTip("ΔF/F: every pixel divided by its own median over the recording (baseline is 1), "
                                    f"from {MEDIAN_FRAMES} frames spread over it. The files are not changed.")
        self.show_images.currentIndexChanged.connect(
            lambda _i: self.player.show_dff(self.show_images.currentData()))
        row.addWidget(self.show_images)
        row.addWidget(theme.label("Traces"))
        self.show_kind = QtWidgets.QComboBox()
        for text, kinds in (("ΔF/F", ("dff",)), ("Mean", ("mean",)), ("Mean and ΔF/F", KINDS)):
            self.show_kind.addItem(text, kinds)
        self.show_kind.setToolTip("ΔF/F: the mean of the ROI divided by its own median over the recording "
                                  "(baseline is 1), as in the metafiles")
        self.show_kind.currentIndexChanged.connect(self._show_plots)
        row.addWidget(self.show_kind)
        right.addLayout(row)
        self.plots_box = QtWidgets.QGridLayout()  # one row per channel: mean, ΔF/F
        self.plots_box.setSpacing(4)
        lower = QtWidgets.QHBoxLayout()
        lower.setSpacing(gap)
        lower.addLayout(self.plots_box, 1)
        self.thumb = RoiThumbnail()  # one for all channels
        self.thumb.hide()
        lower.addWidget(self.thumb, 0, QtCore.Qt.AlignmentFlag.AlignBottom)
        right.addLayout(lower, 2)
        self.plots: dict[tuple, pg.PlotWidget] = {}  # (channel number, kind)
        self.cursors: list[pg.InfiniteLine] = []
        self.curves: dict = {}

        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)
        self._name_keep()
        self.keep.setCurrentIndex(KEEP_PERCENT.index(1))
        self._keep_changed()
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

    def update_colors(self):
        for p in self.panels:
            p.set_color(theme.channel_color(self.engine.cfg, p.channel))

    # ------------------------------------------------------------------ recordings
    def showEvent(self, ev):
        super().showEvent(ev)
        self.timer.start(33)
        self.look()

    def look(self):
        """The page was chosen: the list as it is now, and a new recording."""
        self.refresh()
        if self.engine.state not in ("recording", "calibrating"):
            self._open_newest()

    def hideEvent(self, ev):
        super().hideEvent(ev)
        if not seen(self):  # it goes on while a part of it is in its own window
            self._pause()
            self.timer.stop()

    def seen_outside(self):
        """A part went into its own window while another page is open."""
        self.timer.start(33)
        self.refresh()

    @staticmethod
    def _entry_key(e):
        return e["folder"], e["base"]

    def _open_newest(self):
        """A new recording since the last visit is opened by itself."""
        if self._entries and self._entry_key(self._entries[0]) != self._newest:
            self._newest = self._entry_key(self._entries[0])
            self.table.selectRow(0)

    def refresh(self):
        folders = recording_folders(self.engine.cfg)
        recording = self.engine.state == "recording"
        # while recording only its own finished files are offered, and no folder is searched
        self._entries = self.engine.finished_files() if recording else find_recordings(folders)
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
        if not self._entries and self._rec is None and not recording:
            self.status.set("idle", f"No recordings in {' or '.join(map(str, folders))}. Use Open file for another folder.")

    def _row_chosen(self):
        rows = self.table.selectionModel().selectedRows()
        if rows:
            self.open(self._entries[rows[0].row()])

    def _choose_file(self):
        folder = str(resolve_path(self.engine.cfg, self.engine.cfg["save_folder"]))
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open recording", folder, "Recordings (*.wid *.h5 *.bin)")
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

    def _layer_chosen(self, i):
        if self._rec is not None and i not in (-1, self._rec.layer):
            self.open({**self._rec.entry, "layer": i})

    def _show_layer(self, rec):
        """The ROIs of this piezo layer; those of the others wait."""
        same = self._shown is not None and self._shown[0] == (str(rec.folder), rec.base)
        if same and self._shown[1] != rec.layer:
            self._other_layers[self._shown[1]] = self.regions
            self.regions = self._other_layers.pop(rec.layer, [])
        elif not same:
            self._other_layers = {}
            self.regions = [replace(r, layer=rec.layer) for r in self.regions]
            # as on the Acquire page during the recording; older files do not say it, then all are shown
            names = {m.suffix for m in rec.movies}
            shown = names & set(rec.meta.get("shown_channels") or names)
            self._hidden = names - shown if shown else set()
        self._shown = ((str(rec.folder), rec.base), rec.layer)
        self.layer.blockSignals(True)
        self.layer.clear()
        self.layer.addItems([f"{k + 1} of {rec.layers}" for k in range(rec.layers)])
        self.layer.setCurrentIndex(rec.layer)
        self.layer.blockSignals(False)
        for w in (self.layer, self.layer_label):
            w.setVisible(rec.layers > 1)
        two_photon = rec.movies[0].full_field() is not None
        for b in (self.load_rois_btn, self.save_rois_btn):
            b.setVisible(two_photon)
        if two_photon and rec.n / self._step < 200:  # a short one is shown with more of its frames
            fits = [i for i in range(self.keep.count()) if rec.n / self.keep.itemData(i) >= 200]
            self.keep.setCurrentIndex(max(fits, default=0))
        own = Path(rec.folder) / f"{rec.base}_rois.json"
        if two_photon and not same and not self.regions and own.exists():  # drawn before it was recorded
            self._load_rois(own)

    def _opened(self, rec):
        self._rec = rec
        self._show_layer(rec)
        n = len(rec.movies)
        w, h = rec.movies[0].width, rec.movies[0].height
        while len(self.panels) < n:
            panel = ImagePanel("", (w, h))
            panel.roi_drawn.connect(self._region_drawn)
            panel.polygon_drawn.connect(self._polygon_drawn)
            panel.color_chosen.connect(self.color_chosen)
            self.panels.append(panel)
            self.images.addWidget(panel, 1)
        for k in range(n):
            for kind in KINDS:
                if (k, kind) not in self.plots:
                    self._add_plot(k, kind)
        for k, panel in enumerate(self.panels):
            if k < n:
                m = rec.movies[k]
                panel.title.setText(m.suffix)
                panel.set_channel(m.suffix, theme.channel_color(self.engine.cfg, m.suffix))
                panel.set_aspect(m.aspect)
                panel.set_sensor_size(m.width, m.height)
                panel.set_flip(*view_flip(self.engine.cfg))
                for kind, words in zip(KINDS, ("mean", "ΔF/F")):
                    self.plots[k, kind].setLabel("left", f"{m.suffix} {words}")
                    self.plots[k, kind].part_name = f"{m.suffix} {words}"
        self._name_ticks(rec)
        self._show_channels()
        place = rec.movies[0].sensor_region()
        full = rec.movies[0].full_field() or (self.engine.sensor.width, self.engine.sensor.height)
        skip = getattr(rec.movies[0], "skip", 0)  # the thumbnail begins below the flyback, too
        if place and skip:
            place, full = (place[0], place[1] - skip, *place[2:]), (full[0], full[1] - skip)
        self.thumb.set_flip(*view_flip(self.engine.cfg))
        self.thumb.clear()
        self.thumb.set_roi(place, full, rec.movies[0].aspect)
        self.thumb.setVisible(place is not None)  # older files do not say where the region was
        if any(not (0 <= r.x < w and 0 <= r.y < h) for r in self.regions):
            self.regions = []  # drawn on a recording with a larger frame
        for box, lo, hi in ((self.slider, 0, rec.n - 1), (self.frame_box, 1, rec.n)):
            box.blockSignals(True)
            box.setRange(lo, hi)
            box.blockSignals(False)
        self._set_drawing(self._drawing)  # also on new images; a polygon begun on the old ones is dropped
        self._name_keep()
        self._frames = {}
        self._index = -1
        self._go(0)
        for plot in self.plots.values():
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
        self.opened.emit()

    def _name_ticks(self, rec):
        two_photon = rec.movies[0].full_field() is not None
        names = [m.suffix for m in rec.movies] if two_photon and len(rec.movies) > 1 else []
        while len(self.show_boxes) < len(names):
            box = QtWidgets.QCheckBox()
            box.setToolTip("Show this channel (display only, the files keep every channel). A recording opens with the "
                           "channels that were shown while it was made.")
            box.toggled.connect(lambda on, k=len(self.show_boxes): self._channel_ticked(k, on))
            self.show_boxes.append(box)
            self.show_row.addWidget(box)
        for k, box in enumerate(self.show_boxes):
            box.setVisible(k < len(names))
            if k < len(names):
                box.blockSignals(True)
                box.setText(names[k])
                box.setChecked(names[k] not in self._hidden)
                box.blockSignals(False)

    def _channel_ticked(self, k, on):
        (self._hidden.discard if on else self._hidden.add)(self._rec.movies[k].suffix)
        self._show_channels()

    def _on_screen(self) -> list[int]:
        """Numbers of the channels that are shown."""
        return [k for k, m in enumerate(self._rec.movies) if m.suffix not in self._hidden] if self._rec else []

    def _show_channels(self):
        on = self._on_screen()
        for k, panel in enumerate(self.panels):
            panel.setVisible(k in on)
        self.thumb.feed_from(self.panels[on[0] if on else 0], self.panels)
        self._show_plots()

    def _show_plots(self):
        on = self._on_screen()
        for (k, kind), plot in self.plots.items():
            plot.setVisible(k in on and kind in self.show_kind.currentData())
            plot.showAxis("bottom", k == max(on, default=k))  # the time below the last one
        for c, kind in enumerate(KINDS):
            self.plots_box.setColumnStretch(c, int(kind in self.show_kind.currentData()))

    def _add_plot(self, k, kind):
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
            plot.setXLink(self.plots[0, KINDS[0]])
        self.plots[k, kind] = mark(plot, "Traces")
        self.cursors.append(cursor)
        self.plots_box.addWidget(plot, k, KINDS.index(kind))
        self.plots_box.setRowStretch(k, 1)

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

    def _snap(self, index: float) -> int:
        """The nearest frame that is kept with the chosen downsampling."""
        return min(int(round(index / self._step)) * self._step, self._last())

    def _last(self) -> int:
        return (self._rec.n - 1) // self._step * self._step if self._rec else 0

    def _name_keep(self):
        for i, pct in enumerate(KEEP_PERCENT):
            text = f"{pct}%" if pct < 100 else "100% (all frames"
            if self._rec is not None and self._rec.rate_known:
                rate = f"{self._rec.fps / self.keep.itemData(i):.3g} Hz"
                text = f"{pct}% ({rate})" if pct < 100 else f"{text}, {rate})"
            elif pct == 100:
                text += ")"
            self.keep.setItemText(i, text)

    def _keep_changed(self):
        self._step = int(self.keep.currentData())
        self.slider.setSingleStep(self._step)
        self.slider.setPageStep(10 * self._step)
        self.frame_box.setSingleStep(self._step)
        self.player.set_step(self._step)
        self._drawn_state = None
        if self._rec is not None:
            self._go(self._snap(self._index), by_hand=True)
            self._draw_traces()

    def _go_time(self, t: float):
        if self._rec is not None:
            self._go(self._snap(t * self._rec.fps), by_hand=True)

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
        if self._index >= self._last():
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
    def _set_drawing(self, shape):
        """Drawing stays on for any number of regions until it is switched off."""
        self._drawing = shape
        for s, b in self.shape_btns.items():
            b.setChecked(s == shape)
        for p in self.panels:
            p.start_drawing(shape) if shape else p.stop_drawing()
        self._draw_regions()
        self._show_hint()

    def _show_hint(self):
        if self._drawing == "polygon":
            text = ("Click the corners on an image, double click the last one to finish. Right click takes back a "
                    "corner. Click the button again to stop drawing.")
        elif self._drawing:
            how = "from corner to corner" if self._drawing == "rect" else "from the centre outwards"
            text = f"Drag on an image {how}, as often as you like. Click the button again to stop drawing."
        elif self.regions:
            text = "Drag an ROI to move it, or its handles to change it. ROIs apply to every channel."
            if any(r.shape == "polygon" for r in self.regions):
                text += " Click an edge of a polygon to add a corner."
        else:
            text = "Choose a shape and draw one or more ROIs on an image. They apply to every channel."
        self.hint.setText(f"{self._note} {text}".strip())
        self._note = ""

    def _region_drawn(self, shape, x0, y0, x1, y1):
        self._add_region(dragged(self._next_name(), shape, x0, y0, x1, y1, self._rec.layer, self._rec.movies[0].aspect))

    def _next_name(self):
        return next_name([*self.regions, *(r for rs in self._other_layers.values() for r in rs)])

    def _polygon_drawn(self, corners):
        if len(corners) < 3:
            self.hint.setText("A polygon needs at least 3 corners. Click them on the image, double click the last.")
            return
        self._add_region(Region.polygon(self._next_name(), corners, self._rec.layer))

    def _add_region(self, region):
        if not self._n_pixels(region):
            self.hint.setText("That ROI holds no pixels. Draw it again on the image.")
            return
        self.regions.append(region)
        self._regions_changed(select=len(self.regions) - 1)

    def _n_pixels(self, region) -> int:
        m = self._rec.movies[0]
        return int(region.mask(m.height, m.width, m.stamp)[2].sum())

    def _region_moved(self, i, x, y, size):
        self.regions[i] = reshaped(self.regions[i], x, y, size)
        # after the mouse handler of the moved item has returned, because its item is replaced
        QtCore.QTimer.singleShot(0, lambda: self._regions_changed(select=i))

    # ---- files with ROIs (two-photon): in pixels of the full field, here in those of the frame
    def _choose_rois(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Load ROIs", str(self._rec.folder), "ROIs (*_rois.json)")
        if path:
            self._load_rois(path)
            self._regions_changed()

    def _load_rois(self, path):
        try:
            found = load_rois(path)
        except ValueError as error:
            self.problem.emit(str(error))
            return
        x0, y0, w, h = self._rec.movies[0].sensor_region() or (0, 0, self._rec.movies[0].width, self._rec.movies[0].height)
        full = tuple(self._rec.movies[0].full_field() or found["full"])
        if tuple(found["full"]) != full:
            self.problem.emit(f"{Path(path).name}: its field has {found['full'][0]} x {found['full'][1]} pixels, this "
                              f"recording {full[0]} x {full[1]}. The ROIs were not loaded.")
            return
        here = [moved(r, -x0, -y0) for r in found["regions"]]
        inside = [r for r in here if 0 <= r.x < w and 0 <= r.y < h]
        layers = {k: [r for r in inside if min(r.layer, self._rec.layers - 1) == k] for k in range(self._rec.layers)}
        self.regions = layers.pop(self._rec.layer, [])
        self._other_layers = layers
        left_out = len(here) - len(inside)
        self._note = f"{len(inside)} ROIs loaded from {Path(path).name}." + (
            f" {left_out} lie outside the imaged region." if left_out else "")

    def _save_rois(self):
        rec = self._rec
        name = time.strftime(f"{rec.base}_%Y%m%d_%H%M%S_rois.json")
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save ROIs", str(Path(rec.folder) / name), "ROIs (*_rois.json)")
        if not path:
            return
        path = Path(path)
        if not path.name.endswith("_rois.json"):
            path = path.with_name(path.name.removesuffix(".json") + "_rois.json")
        m = rec.movies[0]
        x0, y0, *size = m.sensor_region() or (0, 0, m.width, m.height)
        regions = [moved(r, x0, y0) for r in [*self.regions, *(r for rs in self._other_layers.values() for r in rs)]]
        images = {rec.movies[k].suffix: [f] for k, f in self._frames.items() if f.dtype.kind == "i"}
        try:
            save_rois(path, regions, (x0, y0, *size), m.full_field() or size, images,
                      (rec.meta.get("at_start") or {}).get("stage"), f"Drawn on {rec.base}, layer {rec.layer + 1}.")
            self.hint.setText(f"Saved as {path.name}.")
        except OSError as error:
            self.problem.emit(f"The ROIs could not be saved: {error}")

    def _selected(self):
        rows = self.region_table.selectionModel().selectedRows()
        return rows[0].row() if rows else None

    def _delete_region(self):
        i = self._selected()
        if i is None and len(self.regions) == 1:
            i = 0
        if i is None:
            self.hint.setText("Select an ROI in the list first.")
            return
        del self.regions[i]
        self._regions_changed()

    def _regions_changed(self, select=None):
        self.region_table.blockSignals(True)
        self.region_table.setRowCount(len(self.regions))
        self.region_table.clearSelection()
        for i, r in enumerate(self.regions):
            n = self._n_pixels(r) if self._rec else 0
            for c, text in enumerate((r.name, SHAPES[r.shape], f"{r.x:.0f}, {r.y:.0f}", f"{n:,}")):
                self.region_table.setItem(i, c, QtWidgets.QTableWidgetItem(text))
        if select is not None and select < len(self.regions):
            self.region_table.selectRow(select)
        self.region_table.blockSignals(False)
        self._show_hint()
        self.player.set_regions([Region(**vars(r)) for r in self.regions])
        self._drawn_state = None
        self._draw_regions()
        self._draw_traces()
        self._set_enabled()

    def _draw_regions(self):
        for p in self.panels:
            # while drawing, regions stay where they are, so that a new one can start inside another
            p.set_targets(self.regions, self._selected(), editable=self._drawing is None, on_moved=self._region_moved)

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
        for key in [key for key in self.curves if key[:2] not in traces]:
            self.plots[key[0], key[2]].removeItem(self.curves.pop(key))
        for (k, i), t in traces.items():
            at = np.zeros(0, int) if t is None else np.flatnonzero(t.done[::self._step]) * self._step
            mean = t.values[at] if len(at) else np.zeros(0)
            for kind, y in zip(KINDS, (mean, divide_by_median(mean))):
                curve = self.curves.get((k, i, kind))
                if curve is None:
                    curve = self.curves[k, i, kind] = theme.add_trace(self.plots[k, kind], plot_pen(i))
                curve.setData(at / rec.fps, y)
        for plot in self.plots.values():
            plot.enableAutoRange(axis="y")
        known = [t for t in traces.values() if t is not None]
        if not self.regions:
            self.trace_status.set("idle", "Draw an ROI on the image to plot its activity.")
        elif any(t.error for t in known):
            self.trace_status.set("error", next(t.error for t in known if t.error))
        elif len(known) == len(traces) and not any(t.missing(self._step) for t in known):
            blank = sum(int(m.blank.sum()) for m in rec.movies)
            which = "every frame" if self._step == 1 else f"1 of every {self._step} frames"
            text = f"Mean raw pixel value (counts) of each ROI, {which}. ΔF/F: that mean divided by its median."
            if blank:
                text += f" {blank} blank frames (triggers without a frame) are left out."
            self.trace_status.set("ok", text)
        else:
            total = sum(len(range(0, rec.movies[k].n, self._step)) for k, _i in traces)
            read = sum(np.count_nonzero(t.done[::self._step]) for t in known)
            self.trace_status.set("active", f"Reading the traces: {read:,} of {total:,} "
                                            "frames. The curves fill in as they are read.")

    @staticmethod
    def _waiting_text(recording, n_files):
        if not recording:
            return "A calibration is running. Playback waits until it has finished."
        if n_files:
            return "Playback waits: the recording needs the disk and the computer now."
        return "A recording is running. Its files can be played as soon as each one is finished."

    # ------------------------------------------------------------------ timer
    def _set_enabled(self):
        busy = self.player.busy()
        ready = self._rec is not None and not busy
        for w in (self.load_rois_btn, self.save_rois_btn, self.layer, self.play_btn, self.slider, self.frame_box, self.speed, self.keep, self.show_images, *self.show_boxes, *self.shape_btns.values()):
            w.setEnabled(ready)
        self.delete_btn.setEnabled(ready and bool(self.regions))
        self.table.setEnabled(not busy)
        for w in (self.file_btn, self.refresh_btn):
            w.setEnabled(not busy and self.engine.state != "recording")

    def _tick(self):
        if not seen(self):  # its last part went back while another page is open
            self._pause()
            return self.timer.stop()
        for text in self.player.take_errors():
            self.problem.emit(text)
            if self._rec is None and not self.player.opening:
                self.status.set("error", text)
        busy = self.player.busy()
        recording = self.engine.state == "recording"
        n_files = len(self.engine.finished_files()) if recording else 0
        ended = self._was_recording and not recording
        if (busy, recording, n_files) != (self._was_busy, self._was_recording, self._n_files):
            was, self._was_busy = self._was_busy, busy
            if recording != self._was_recording or n_files != self._n_files:
                self._was_recording, self._n_files = recording, n_files
                self.refresh()  # a file finished in between is listed, never opened by itself
            self._set_enabled()
            self._drawn_state = None
            if busy:
                self._pause()
                self.trace_status.set("idle", self._waiting_text(recording, n_files))
            if ended or (was and not busy and not recording):
                self._open_newest()
        rec = self.player.recording
        if rec is not None and rec is not self._rec:
            self._opened(rec)
        if self._rec is None or busy:
            return
        if self._play_from is not None:
            t0, i0 = self._play_from
            target = i0 + int((time.perf_counter() - t0) * self._rec.fps * self.speed.currentData())
            self._go(min(target // self._step * self._step, self._last()))
            if target >= self._rec.n - 1:
                self._pause()
        got = self.player.take_frames()
        if got is not None:
            index, frames = got
            for k, frame in frames.items():
                m = self._rec.movies[k]
                self._frames[k] = frame
                self.panels[k].show_frame(frame, [0, 0, m.width, m.height], 1)
                self._frame_text[k] = f"frame {index + 1}" + ("  blank" if m.blank[index] else "")
        part = self.player.median_progress()
        waiting = "" if part is None else f"  ΔF/F: median image {100 * part:.0f}%"
        for k, text in self._frame_text.items():
            self.panels[k].info.setText(text + waiting)
        now = time.perf_counter()
        if now - self._plot_t > 0.25:
            self._plot_t = now
            self._draw_traces()
